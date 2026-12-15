"""Read-only public update sources and the deployed catalogue behind /api/admin."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
import gzip
from html import unescape
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
import json
import math
import os
from pathlib import Path
import re
import socket
import ssl
from tempfile import NamedTemporaryFile
import threading
import time
import unicodedata
from urllib.parse import quote, urlsplit
import zlib

from pob_ai.engine import default_poe2_repo_root
from .db_store import DbStore, DbUnavailableError
from .i18n_bundle import DEFAULT_BUNDLE_DIR
from .item_flavour import DEFAULT_FLAVOUR_BUNDLE
from .localization_io import fetch_json

_REPOS = {
    "poe1": "PathOfBuildingCommunity/PathOfBuilding",
    "poe2": "PathOfBuildingCommunity/PathOfBuilding-PoE2",
}
_GGG = "https://www.pathofexile.com"
_OVERLAY = Path(__file__).resolve().parents[1] / "engine/lua/poe2_1_0_uniques.lua"
_COMMANDS = {
    "i18nSync": "python pob_ai/scripts/sync_client_data.py sync --game poe2 --targets i18n --force-extract",
    "i18nSyncCdn": "python pob_ai/scripts/sync_client_data.py sync --game poe2 --targets i18n --from-cdn",
    "dbRebuild": "python -m pob_ai.web.build_db_bundle --out pob_ai/out/db --games poe2 --capture-history --fail-on-missing-icons",
    "iconCheck": "python -m pob_ai.scripts.sync_client_icons --game poe2 --bundle-dir pob_ai/out/db --check",
}
_COOLDOWN = 30
_INITIAL_DELAY = 45
_STOP_TIMEOUT = 10.0
_MAX_EVENTS = 50
_USER_AGENT = "PoB AI Web/1.0 (Path of Building companion)"


class WatchBusy(RuntimeError):
    """There is already a manual or scheduled check in flight."""


class WatchCooldown(RuntimeError):
    def __init__(self, retry_after: int):
        super().__init__("최근 점검 후 대기 중입니다.")
        self.retry_after = retry_after


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def declared_poe2_revision() -> str | None:
    """The Docker image pins its source before removing Git."""
    value = os.getenv("POE2_REVISION", "").strip()
    return value if re.fullmatch("[0-9a-f]{40}", value) else None


def _empty_exclusions() -> dict:
    return {
        "tradeExcludedCount": 0,
        "tradeExcludedSample": [],
        "repoeExcludedCount": 0,
        "repoeExcludedSample": [],
    }


def _empty_game(game: str) -> dict:
    return {
        "game": game,
        "deployedPobVersion": None,
        "deployedTreeVersion": None,
        "deployedRevision": None,
        "upstream": {
            "repo": _REPOS[game],
            "latestReleaseTag": None,
            "latestReleaseUrl": None,
            "latestReleaseAt": None,
            "devSha": None,
            "devCommittedAt": None,
            "devMessage": None,
            "updateAvailable": False,
            "error": None,
        },
        "cdnPatch": {"version": None, "url": None, "error": None},
        "patchNotes": [],
        "patchNotesError": None,
        "remoteUniques": {
            "dbUniqueCount": 0,
            "tradeUniqueCount": None,
            "tradeMissingCount": 0,
            "tradeMissingSample": [],
            "tradeError": None,
            "repoeUniqueCount": None,
            "repoeMissingCount": 0,
            "repoeMissingSample": [],
            "repoeError": None,
            **_empty_exclusions(),
        },
        "overlay": {"count": 0, "retiredCandidates": []},
        "health": dict.fromkeys(
            (
                "items",
                "gems",
                "socketables",
                "iconMissing",
                "iconBlank",
                "exportErrors",
                "i18nItems",
                "i18nGems",
                "flavourTotal",
                "flavourWithKo",
            ),
            0,
        ),
    }


def _get(host: str, path: str) -> bytes:
    # Fixed origins, no redirects. The optional token never travels to a second host.
    headers = {"User-Agent": _USER_AGENT}
    if host == "api.github.com":
        headers["Accept"] = "application/vnd.github+json"
        token = os.getenv("POB_UPDATE_WATCH_GITHUB_TOKEN") or os.getenv("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = "Bearer " + token
    with closing(HTTPSConnection(host, timeout=8)) as conn:
        conn.request("GET", path, headers=headers)
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError("원격 응답 오류")
            data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ValueError("원격 응답 크기 초과")
            return data


def _github(repo: str, endpoint: str) -> dict:
    payload = json.loads(_get("api.github.com", f"/repos/{repo}/{endpoint}"))
    if endpoint == "releases/latest":
        tag = payload["tag_name"]
        if not isinstance(tag, str) or not tag or len(tag) > 120:
            raise ValueError("릴리스 태그 오류")
        return {
            "latestReleaseTag": tag,
            "latestReleaseAt": payload.get("published_at"),
            "latestReleaseUrl": f"https://github.com/{repo}/releases/tag/{quote(tag, safe='')}",
        }
    sha = payload["sha"]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("커밋 ID 오류")
    commit = payload["commit"]
    return {
        "devSha": sha,
        "devCommittedAt": commit["committer"]["date"],
        "devMessage": commit["message"].split("\n", 1)[0][:200],
    }


def _patch_notes(game: str) -> list[dict]:
    forum = "2212" if game == "poe2" else "patch-notes"
    html = _get("www.pathofexile.com", f"/forum/view-forum/{forum}").decode("utf-8")
    notes = {}
    for key, body in re.findall(
        r"""<a\b[^>]*\bhref=["']/forum/view-thread/(\d+)["'][^>]*>(.*?)</a>""",
        html,
        re.I | re.S,
    ):
        title = " ".join(unescape(re.sub(r"<[^>]*>", "", body)).split())
        if title and key not in notes:
            notes[key] = {
                "id": key,
                "title": title[:240],
                "url": f"{_GGG}/forum/view-thread/{key}",
            }
        if len(notes) == 5:
            break
    if not notes:
        raise ValueError("패치 노트 목록이 없습니다.")
    return list(notes.values())


def _poe1_cdn_patch() -> dict:
    prefix = "https://poe.gdn.gamecdn.net/live/patch/"
    data = b""
    deadline = time.monotonic() + 5
    with socket.create_connection(("patch.pathofexile.com", 12995), timeout=5) as conn:
        conn.sendall(bytes((1, 7)))
        while len(data) < 4096 and time.monotonic() < deadline:
            part = conn.recv(1024)
            if not part:
                break
            data += part
            start = data.find(prefix.encode("utf-16-le"))
            if start >= 0:
                text = data[start:].decode("utf-16-le", errors="ignore")
                match = re.match(re.escape(prefix) + r"(\d+(?:\.\d+){2,6})/", text)
                if match:
                    return {"version": match[1], "url": match[0]}
    raise ValueError("CDN 패치 주소를 확인할 수 없습니다.")


def _poe2_cdn_patch() -> dict:
    prefix = "https://patch-poe2.poecdn.com/"
    version = r"[0-9]{1,6}(?:\.[0-9]{1,6}){2,6}"
    try:
        url = _get("ggpk.exposed", "/version?poe=2").decode("ascii").strip()
        match = re.fullmatch(re.escape(prefix) + f"({version})/", url)
        if not match:
            raise ValueError("PoE 2 CDN 패치 주소 오류")
        return {"version": match[1], "url": url}
    except (OSError, HTTPException, ValueError):
        # The mirror supplies only a version. Never fetch a URL from either response.
        tag = _get("repoe-fork.github.io", "/poe2/version.txt").decode("ascii").strip()
        if not re.fullmatch(version, tag):
            raise ValueError("PoE 2 CDN 패치 버전 오류")
        return {"version": tag, "url": f"{prefix}{tag}/"}


def _global(address: str) -> bool:
    ip = ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not (
        ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or ip.is_loopback
        or ip.is_link_local
    )


def _webhook_target(value: str) -> tuple[str, int, str]:
    url = urlsplit(value)
    host = url.hostname
    if (
        url.scheme != "https"
        or not host
        or url.username is not None
        or url.fragment
        or "\\" in value
        or "%" in host
        or url.port == 0
        or not value.isascii()
        or any(ord(c) <= 32 or ord(c) == 127 for c in value)
        or host.rstrip(".") == "localhost"
        or host.rstrip(".").endswith(".localhost")
    ):
        raise ValueError("웹훅 주소 오류")
    try:
        literal = ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", host):
            raise ValueError("웹훅 호스트 오류") from None
    else:
        if not _global(str(literal)):
            raise ValueError("웹훅 호스트 오류")
    return (
        host,
        url.port or 443,
        (url.path or "/") + ("?" + url.query if url.query else ""),
    )


def _notification(checked: str, alerts: list[dict]) -> dict:
    lines = [f"PoB AI 업데이트 점검 · 신규 {len(alerts)}건"]
    for alert in alerts:
        detail = " ".join(alert["detail"].split())[:240]
        lines.append(f"[{alert['game'].upper()}] {alert['title']} — {detail}")
    # The plain-text summary includes third-party item names and commit titles.
    text = "\n".join(lines).translate(str.maketrans({"@": "＠", "<": "＜", ">": "＞"}))[
        :1900
    ]
    return {
        "detectedAt": checked,
        "newAlertCount": len(alerts),
        "alerts": alerts,
        "content": text,
        "text": text,
        "allowed_mentions": {"parse": []},
    }


def _notify(target: tuple[str, int, str], payload: dict) -> None:
    host, port, path = target
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not answers or any(not _global(addr[0]) for *_, addr in answers):
        raise ValueError("웹훅 호스트 거부")
    # Connect directly to the vetted address. TLS and Host still use the DNS name.
    family, kind, proto, _, addr = answers[0]
    with (
        socket.socket(family, kind, proto) as raw,
        closing(HTTPSConnection(host, port, timeout=5)) as conn,
    ):
        raw.settimeout(5)
        raw.connect(addr)
        conn.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        conn.request(
            "POST",
            path,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json", "User-Agent": _USER_AGENT},
        )
        with conn.getresponse() as response:
            if not 200 <= response.status < 300:
                raise ValueError("웹훅 응답 오류")


# Match localized aliases against the same DB row. Never merge the three
# Sekhema variants into a single key that could hide a missing variant.
_ALIASES = {
    "brynabas": "byrnabas",
    "splinter of loratta": "splinter of lorrata",
    "horns of brynden": "horns of bynden",
    "the immortan": "the road warrior",
    "husk of dreams": "reverie",
    "the biting gale": "kingsguard",
    "vow of naoma": "the dancing mirage",
    "pledge of absolution": "aerisvane's wings",
    "molten tenet": "infernoclasp",
    "sekhema's resolve fire": "safrin's resolve",
    "sekhema's resolve cold": "eshtera's path",
    "sekhema's resolve lightning": "zaida's longevity",
}
_EQUIPMENT = {"weapon", "armour", "accessory", "flask", "jewel", "tincture"}
_NON_EQUIPMENT = re.compile(
    r"relic|tablet|map|contract|blueprint|logbook|currency|divination|gem|memory|sanctum|invitation|waystone|watchstone",
    re.I,
)


def _key(name: str, game: str) -> str:
    text = unicodedata.normalize(
        "NFD", " ".join(name.casefold().replace("’", "'").split())
    )
    text = "".join(c for c in text if not unicodedata.combining(c))
    return _ALIASES.get(text, text) if game == "poe2" else text


def _exclusion_reason(game: str, source: str, name: str) -> str | None:
    if game == "poe1":
        if name.startswith("demigod's ") or name == "talisman of the victor":
            return "레이스 보상"
        if name in {"angler's plait", "the wellhook"}:
            return "낚시 이스터에그"
        if name in {"broadstroke", "deshret's vise", "hellbringer", "tipua kaikohuru"}:
            return "레거시·미출시"
    elif name == "demigod's virtue":
        return "레이스 보상"
    elif name == "the dancing dervish":
        return "PoE 1 레거시·미드랍"
    # A first appearance on the official trade site warrants a new review.
    elif source == "repoe" and name in {
        "echo of kalandra",
        "gatecrasher",
        "graveturn bell",
        "requiem",
        "silver wolves heirloom",
        "zalatl's ire",
    }:
        return "미공개·미드랍"
    return None


def _trade(game: str) -> tuple[int, dict]:
    endpoint = "trade2" if game == "poe2" else "trade"
    groups = fetch_json(f"{_GGG}/api/{endpoint}/data/items")["result"]
    count = 0
    items = {}
    for group in groups:
        category = group["id"]
        for entry in group["entries"]:
            if not entry.get("flags", {}).get("unique") or not entry.get("name"):
                continue
            count += 1
            name = entry["name"]
            if category not in _EQUIPMENT or name == "INCOMPLETE":
                continue
            items.setdefault(
                _key(name, game),
                {
                    "name": name,
                    "baseType": entry.get("type") or "",
                    "category": category,
                },
            )
    if not items:
        raise ValueError("거래소 고유 정보가 없습니다.")
    return count, items


def _repoe(game: str) -> tuple[int, dict]:
    root = "poe2/" if game == "poe2" else ""
    rows = fetch_json(f"https://repoe-fork.github.io/{root}uniques.min.json")
    items = {}
    for row in rows.values():
        name = row.get("name")
        category = row.get("item_class") or ""
        if (
            not name
            or name == "INCOMPLETE"
            or row.get("is_alternate_art")
            or _NON_EQUIPMENT.search(category)
        ):
            continue
        items.setdefault(_key(name, game), {"name": name, "itemClass": category})
    if not items:
        raise ValueError("RePoE 고유 정보가 없습니다.")
    return len(rows), items


def _overlay_status(overlay: Path, directory: Path) -> dict:
    source = overlay.read_text(encoding="utf-8-sig")
    pairs = re.findall(r'\btitle\s*=\s*"([^"]+)"\s*,\s*base\s*=\s*"([^"]+)"', source)
    if len(pairs) != len(re.findall(r'\btitle\s*=\s*"', source)):
        raise ValueError("고유 오버레이 형식 오류")
    # Compare to the official checkout only. The deployed DB includes our overlay.
    upstream = set()
    for path in directory.rglob("*.lua"):
        text = path.read_text(encoding="utf-8-sig")
        for block in re.findall(r"\[\[(.*?)\]\]", text, re.S):
            lines = [
                s.strip()
                for s in block.splitlines()
                if s.strip() and not s.strip().startswith(("Item Class:", "Rarity:"))
            ]
            if len(lines) >= 2:
                upstream.add((lines[0].lower(), lines[1].lower()))
        if path.name == "Generated.lua":
            added = set(
                re.findall(
                    r"table\.insert\(\s*data\.uniques\.generated\s*,\s*table\.concat\(\s*(\w+)",
                    text,
                )
            )
            for var, title, base in re.findall(
                r'local\s+(\w+)\s*=\s*\{\s*"([^"]+)"\s*,\s*"([^"]+)"', text
            ):
                if var in added:
                    upstream.add((title.lower(), base.lower()))
    if not upstream:
        raise ValueError("업스트림 고유 원문이 없습니다.")
    return {
        "count": len(pairs),
        "retiredCandidates": sorted(
            title for title, base in pairs if (title.lower(), base.lower()) in upstream
        ),
    }


# Each result has its own baseline. A temporary outage must not compare a
# recovered source to an empty list or suppress useful results from other sites.
_SOURCE_ERRORS = (
    OSError,
    HTTPException,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    IndexError,
    RecursionError,
    EOFError,
    zlib.error,
    DbUnavailableError,
)
_SOURCES = {
    "release": "GitHub 릴리스",
    "dev": "GitHub 개발 브랜치",
    "notes": "공식 패치 노트",
    "trade": "공식 거래소",
    "repoe": "RePoE",
    "cdn": "패치 CDN",
    "db": "배포 DB",
    "overlay": "고유 오버레이",
    "i18n": "한국어 사전",
    "flavour": "고유 서사",
}


def _remote_sources() -> dict:
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="update-source") as pool:
        tasks = {}
        for game, repo in _REPOS.items():
            tasks[game] = {
                "release": pool.submit(_github, repo, "releases/latest"),
                "dev": pool.submit(_github, repo, "commits/dev"),
                "notes": pool.submit(_patch_notes, game),
                "trade": pool.submit(_trade, game),
                "repoe": pool.submit(_repoe, game),
                "cdn": pool.submit(
                    _poe1_cdn_patch if game == "poe1" else _poe2_cdn_patch
                ),
            }
        results = {}
        for game, sources in tasks.items():
            results[game] = {}
            for key, future in sources.items():
                try:
                    results[game][key] = future.result()
                except _SOURCE_ERRORS:
                    results[game][key] = None
        return results


def _database(store: DbStore, game: str, row: dict) -> set[str]:
    manifest = store.manifest(game)
    index = json.loads(store.get_index_blob(game).raw)
    unique = [i["name"] for i in index["items"] if i.get("kind") == "unique"]
    if not unique:
        raise ValueError("고유 항목이 없습니다.")
    row.update(
        deployedPobVersion=manifest.get("pobVersion"),
        deployedTreeVersion=manifest.get("treeVersion"),
        deployedRevision=manifest.get("sourceRevision")
        or (declared_poe2_revision() if game == "poe2" else None),
    )
    health = row["health"]
    for key in ("items", "gems", "socketables"):
        health[key] = manifest["counts"][key]
    icons = manifest["iconCoverage"]
    health.update(
        iconMissing=icons["totalMissing"],
        iconBlank=icons["totalBlank"],
        exportErrors=len(manifest["exportErrors"]),
    )
    known = {_key(name, game) for name in unique}
    # Count deployed titles before folding old and new names into a lookup key.
    row["remoteUniques"]["dbUniqueCount"] = len(set(unique))
    if game == "poe2" and known.intersection(
        {"safrin's resolve", "eshtera's path", "zaida's longevity"}
    ):
        known.add("sekhema's resolve")
    if game == "poe1":
        if "titucius' span" in known:
            known.add("titucus span")
        if any(name.startswith("agnerod ") for name in known):
            known.add("agnerod")
    return known


def _version(tag: str) -> tuple[int, ...]:
    match = re.fullmatch(r"[vV]?(\d+(?:\.\d+){1,3})", tag)
    return tuple(map(int, match[1].split("."))) if match else ()


class _GameAudit:
    def __init__(self, game: str, previous: dict):
        self.game = game
        self.row = _empty_game(game)
        self.previous = previous
        self.baseline = previous.copy()
        self.alerts = []
        self.failed = []

    def observe(self, key: str, values: list[str]) -> list[str]:
        self.baseline[key] = values
        old = set(self.previous.get(key, values))
        return [s for s in values if s not in old]

    def alert(
        self,
        kind: str,
        new: bool,
        title: str,
        detail: str,
        *,
        severity="warn",
        url=None,
        key="",
    ):
        self.alerts.append(
            {
                "id": f"{self.game}:{kind}:{key}",
                "game": self.game,
                "kind": kind,
                "severity": severity,
                "isNew": new,
                "title": title,
                "detail": detail,
                "url": url,
            }
        )

    def local(self, store: DbStore, bundle_dir: Path) -> set[str] | None:
        known = None
        try:
            known = _database(store, self.game, self.row)
        except _SOURCE_ERRORS:
            self.failed.append("db")
        health = self.row["health"]
        try:
            manifest = json.loads((bundle_dir / "manifest.json").read_bytes())
            ko = manifest["games"][self.game]["dictionaries"]["ko"]["coverage"]
            health.update(i18nItems=ko["items"], i18nGems=ko["gems"])
        except _SOURCE_ERRORS:
            self.failed.append("i18n")
        try:
            data = json.loads(gzip.decompress(DEFAULT_FLAVOUR_BUNDLE.read_bytes()))[
                self.game
            ]
            health.update(
                flavourTotal=len(data),
                flavourWithKo=sum(bool(r.get("ko")) for r in data.values()),
            )
        except _SOURCE_ERRORS:
            self.failed.append("flavour")
        if known is not None:
            problems = {
                key: health[key] for key in ("iconMissing", "iconBlank", "exportErrors")
            }
            increased = any(
                value > self.previous.get("health", problems)[k]
                for k, value in problems.items()
            )
            self.baseline["health"] = problems
            if any(problems.values()):
                self.alert(
                    "db_health",
                    increased,
                    "배포 DB 확인 필요",
                    f"아이콘 누락 {problems['iconMissing']}개, 빈 아이콘 {problems['iconBlank']}개, 내보내기 오류 {problems['exportErrors']}건",
                )
        if self.game == "poe2":
            try:
                overlay = _overlay_status(
                    _OVERLAY, default_poe2_repo_root() / "src/Data/Uniques"
                )
            except _SOURCE_ERRORS:
                self.failed.append("overlay")
            else:
                self.row["overlay"] = overlay
                names = overlay["retiredCandidates"]
                new = self.observe("retired", names)
                if names:
                    self.alert(
                        "overlay_retire",
                        bool(new),
                        "업스트림에 반영된 고유 오버레이",
                        f"{len(names)}종 중 확인 대상 " + ", ".join((new or names)[:6]),
                    )
        return known

    def versions(self, sources: dict):
        up = self.row["upstream"]
        for source in ("release", "dev"):
            if data := sources[source]:
                up.update(data)
            else:
                self.failed.append(source)
                up["error"] = "GitHub 정보를 모두 읽지 못했습니다."
        tag, sha = up["latestReleaseTag"], up["devSha"]
        if tag:
            changed = bool(self.observe("release", [tag]))
            deployed = self.row["deployedPobVersion"]
            ahead = bool(
                deployed and _version(deployed) and _version(tag) > _version(deployed)
            )
            up["updateAvailable"] = ahead
            if ahead or changed:
                self.alert(
                    "pob_release",
                    changed,
                    "PoB 공식 릴리스",
                    f"{deployed or '미확인'} 배포 중 · 최신 {tag}",
                    severity="warn" if ahead else "info",
                    url=up["latestReleaseUrl"],
                )
        # The deployed revision can be a fork's last src commit. SHA inequality
        # alone is not evidence that an upstream update has occurred.
        if sha:
            changed = bool(self.observe("dev", [sha]))
            deployed = self.row["deployedRevision"]
            version = self.row["deployedPobVersion"]
            pending = self.previous.get("pendingDev", [])
            if deployed == sha or (
                not deployed and version and pending != [sha, version]
            ):
                self.baseline.pop("pendingDev", None)
            if changed and deployed != sha:
                self.baseline["pendingDev"] = [sha, version or ""]
            if self.baseline.get("pendingDev"):
                up["updateAvailable"] = True
                self.alert(
                    "pob_commit",
                    changed,
                    "PoB 개발 브랜치 변경",
                    f"{sha[:9]} · {up['devMessage']}",
                    severity="info",
                    url=f"https://github.com/{up['repo']}/commit/{sha}",
                )
        if notes := sources["notes"]:
            self.row["patchNotes"] = notes
            added = self.observe("notes", [note["id"] for note in notes])
            for note in notes:
                if note["id"] in added:
                    self.alert(
                        "patch_note",
                        True,
                        "공식 패치 노트 추가",
                        note["title"],
                        severity="info",
                        url=note["url"],
                        key=note["id"],
                    )
        else:
            self.failed.append("notes")
            self.row["patchNotesError"] = "패치 노트를 읽지 못했습니다."
        if cdn := sources["cdn"]:
            self.row["cdnPatch"].update(cdn)
            if self.observe("cdn", [cdn["version"]]):
                self.alert(
                    "cdn_patch",
                    True,
                    f"PoE {self.game[-1]} 라이브 패치 변경",
                    cdn["version"],
                    severity="info",
                    url=cdn["url"],
                )
        else:
            self.row["cdnPatch"]["error"] = "패치 CDN을 확인할 수 없습니다."

    def compare(self, sources: dict, known: set[str] | None):
        remote = self.row["remoteUniques"]
        for key in ("trade", "repoe"):
            if sources[key] is None:
                self.failed.append(key)
                remote[key + "Error"] = f"{_SOURCES[key]} 목록을 읽지 못했습니다."
                continue
            count, items = sources[key]
            remote[key + "UniqueCount"] = count
            if known is None:
                remote[key + "Error"] = "배포 DB가 없어 대조할 수 없습니다."
                continue
            missing = []
            excluded = []
            for name in sorted(items.keys() - known):
                reason = _exclusion_reason(self.game, key, name)
                if reason:
                    excluded.append({**items[name], "reason": reason})
                else:
                    missing.append(name)
            remote[key + "ExcludedCount"] = len(excluded)
            remote[key + "ExcludedSample"] = excluded
            new = self.observe(key, missing)
            sample = [items[k] for k in (new or missing)[:12]]
            remote[key + "MissingCount"] = len(missing)
            remote[key + "MissingSample"] = sample
            if missing:
                detail = f"미일치 {len(missing)}종 · 신규 {len(new)}종 · " + ", ".join(
                    r["name"] for r in sample[:5]
                )
                self.alert(
                    "missing_uniques",
                    bool(new),
                    f"{_SOURCES[key]} 고유 대조 필요",
                    detail,
                    key=key,
                )
        failures = self.observe("failed", self.failed)
        for source in self.failed:
            self.alert(
                "source_error",
                source in failures,
                f"{_SOURCES[source]} 점검 오류",
                "이번 점검에서 해당 자료를 확인할 수 없습니다. 마지막 비교 기준을 유지합니다.",
                severity="error",
                key=source,
            )


def _initial_state() -> dict:
    return {
        "format": 1,
        "lastCheckedAt": None,
        "lastError": None,
        "games": {g: _empty_game(g) for g in _REPOS},
        "alerts": [],
        "recentEvents": [],
        "baseline": {},
    }


def _collect(previous: dict, store: DbStore, bundle_dir: Path) -> dict:
    sources = _remote_sources()
    state = _initial_state()
    for game in _REPOS:
        audit = _GameAudit(game, previous["baseline"].get(game, {}))
        known = audit.local(store, bundle_dir)
        audit.versions(sources[game])
        audit.compare(sources[game], known)
        state["games"][game] = audit.row
        state["alerts"].extend(audit.alerts)
        state["baseline"][game] = audit.baseline
    now = _iso(time.time())
    state["lastCheckedAt"] = now
    events = [
        {"detectedAt": now, **{k: v for k, v in a.items() if k not in {"id", "isNew"}}}
        for a in state["alerts"]
        if a["isNew"]
    ]
    state["recentEvents"] = (events + previous["recentEvents"])[:_MAX_EVENTS]
    errors = [a for a in state["alerts"] if a["severity"] == "error"]
    if errors:
        state["lastError"] = f"자료 {len(errors)}건을 확인하지 못했습니다."
    return state


def _save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, ensure_ascii=False, allow_nan=False).encode("utf-8")
    out = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(out.name)
    try:
        with out:
            out.write(payload)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _load(path: Path) -> dict:
    saved = json.loads(path.read_bytes())
    if (
        saved["format"] != 1
        or saved.keys() != _initial_state().keys()
        or set(saved["games"]) != set(_REPOS)
        or set(saved["baseline"]) != set(_REPOS)
        or not isinstance(saved["recentEvents"], list)
        or not isinstance(saved["alerts"], list)
        or not all(isinstance(a["isNew"], bool) for a in saved["alerts"])
    ):
        raise ValueError("상태 파일 형식 오류")
    for game in _REPOS:
        row = saved["games"][game]
        # Keep the previous comparison baseline when upgrading a pre-exclusion snapshot.
        remote = row["remoteUniques"]
        exclusions = _empty_exclusions()
        if exclusions.keys().isdisjoint(remote):
            remote.update(exclusions)
        for key, default in _empty_game(game).items():
            if key not in row or (
                isinstance(default, dict) and row[key].keys() != default.keys()
            ):
                raise ValueError("게임별 점검 상태 오류")
        for key, values in saved["baseline"][game].items():
            if key == "health":
                if not all(
                    isinstance(values[k], int)
                    for k in ("iconMissing", "iconBlank", "exportErrors")
                ):
                    raise ValueError("DB 상태 형식 오류")
            elif not isinstance(values, list) or not all(
                isinstance(v, str) for v in values
            ):
                raise ValueError("비교 기준 형식 오류")
    return saved


class RemoteUpdateMonitor:
    """One check at a time. Only state swaps, never network calls, hold the lock."""

    def __init__(
        self,
        *,
        data_dir: Path,
        db_store: DbStore,
        public_mode: bool,
        i18n_bundle_dir: Path | None = None,
    ):
        self._path = data_dir / "update_watch_state.json"
        self._store = db_store
        self._bundle = i18n_bundle_dir or DEFAULT_BUNDLE_DIR
        switch = os.getenv("POB_UPDATE_WATCH_ENABLED")
        self._enabled = public_mode if switch is None else switch == "1"
        self._interval = int(os.getenv("POB_UPDATE_WATCH_INTERVAL_SEC", "21600"))
        if self._interval <= 0:
            raise ValueError("POB_UPDATE_WATCH_INTERVAL_SEC 값은 양수여야 합니다.")
        self._condition = threading.Condition()
        self._checking = False
        self._stopping = False
        self._abandoned = False
        self._thread = None
        self._next = None
        self._error = None
        self._target = None
        self._invalid_target = False
        url = os.getenv("POB_UPDATE_WATCH_WEBHOOK_URL", "")
        if url:
            try:
                self._target = _webhook_target(url)
            except ValueError:
                self._invalid_target = True
        self._state = _initial_state()
        self._last = 0.0
        if self._path.exists():
            try:
                saved = _load(self._path)
                self._last = datetime.fromisoformat(saved["lastCheckedAt"]).timestamp()
                self._state = saved
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                RecursionError,
            ):
                self._error = "직전 점검 상태를 읽지 못했습니다."

    def _remaining(self) -> int:
        return max(0, math.ceil(self._last + _COOLDOWN - time.time()))

    def _last_error(self) -> str | None:
        if self._invalid_target:
            return "웹훅 주소 설정을 확인해 주세요."
        return self._error or self._state["lastError"]

    def summary(self) -> dict:
        with self._condition:
            alerts = self._state["alerts"]
            checked = self._state["lastCheckedAt"]
            status = (
                "error"
                if self._last_error()
                else "never_run"
                if not checked
                else "attention"
                if alerts
                else "ok"
            )
            return {
                "status": status,
                "attentionCount": len(alerts),
                "newAlertCount": sum(a["isNew"] for a in alerts),
                "lastCheckedAt": checked,
                "checking": self._checking,
            }

    def snapshot(self) -> dict:
        with self._condition:
            summary = self.summary()
            return {
                "status": summary["status"],
                "checking": self._checking,
                "schedulerEnabled": self._enabled,
                "intervalSec": self._interval,
                "cooldownRemainingSec": self._remaining(),
                "webhookConfigured": self._target is not None,
                "lastCheckedAt": summary["lastCheckedAt"],
                "nextCheckAt": _iso(self._next) if self._next else None,
                "lastError": self._last_error(),
                "summary": summary,
                "recommendedCommands": _COMMANDS.copy(),
                **{
                    k: deepcopy(self._state[k])
                    for k in ("games", "alerts", "recentEvents")
                },
            }

    def check(self) -> dict:
        with self._condition:
            if self._checking or self._stopping:
                raise WatchBusy
            if remaining := self._remaining():
                raise WatchCooldown(remaining)
            self._checking = True
            self._next = None
            previous = self._state
        try:
            state = _collect(previous, self._store, self._bundle)
            with self._condition:
                if self._abandoned:
                    raise WatchBusy
            _save(self._path, state)
            new = [a for a in state["alerts"] if a["isNew"]]
            if self._target and new:
                try:
                    _notify(self._target, _notification(state["lastCheckedAt"], new))
                except (OSError, HTTPException, ValueError):
                    state["lastError"] = "신규 알림을 웹훅으로 전송하지 못했습니다."
                    _save(self._path, state)
            with self._condition:
                self._state = state
                self._error = None
        except _SOURCE_ERRORS:
            # Never propagate credentials, internal paths or raw remote exceptions.
            with self._condition:
                self._error = "업데이트 점검 또는 상태 저장에 실패했습니다. 직전 결과를 유지합니다."
        finally:
            with self._condition:
                self._last = time.time()
                self._checking = False
                if self._thread and not self._stopping:
                    self._next = self._last + max(self._interval, _COOLDOWN)
                self._condition.notify_all()
        return self.snapshot()

    def _run(self) -> None:
        while True:
            with self._condition:
                if self._stopping:
                    return
                if self._checking or self._next is None:
                    self._condition.wait()
                    continue
                delay = self._next - time.time()
                if delay > 0:
                    self._condition.wait(delay)
                    continue
            try:
                self.check()
            except WatchBusy:
                continue
            except WatchCooldown as exc:
                with self._condition:
                    self._next = time.time() + exc.retry_after

    def start(self) -> None:
        with self._condition:
            if self._abandoned and (
                self._checking or (self._thread and self._thread.is_alive())
            ):
                raise WatchBusy
            self._abandoned = False
            self._stopping = False
            if not self._enabled or (self._thread and self._thread.is_alive()):
                return
            self._next = time.time() + _INITIAL_DELAY
            self._thread = threading.Thread(
                name="admin-update-watch", target=self._run, daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        deadline = time.monotonic() + _STOP_TIMEOUT
        with self._condition:
            self._stopping = True
            self._next = None
            self._condition.notify_all()
            worker = self._thread
        if worker:
            worker.join(timeout=max(0, deadline - time.monotonic()))
        with self._condition:
            # Manual POSTs run outside the scheduler, in the ASGI thread pool.
            self._abandoned = not self._condition.wait_for(
                lambda: not self._checking, timeout=max(0, deadline - time.monotonic())
            )
            if worker is None or not worker.is_alive():
                self._thread = None
