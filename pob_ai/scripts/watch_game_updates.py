"""Read-only PoB and game change audit. Only reports and the last successful state are written."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.scripts import (  # noqa: E402
    ggpk_runtime as runtime,
    sync_client_gems as gems,
    sync_client_i18n as i18n,
    sync_client_icons as icons,
    sync_upstream as upstream,
)

APP = upstream.REPO_ROOT / "pob_ai"
OUTPUT = APP / "out/update_watch"
OVERLAY = APP / "engine/lua/poe2_1_0_uniques.lua"

# Use the same DAT definitions, layout checks and archive readers as the icon and
# gem extractors. Project just the fields needed for a live audit, without
# refreshing the schema, installing packages or materializing raw extracts.
_TABLES = """
import { DiskBundleLoader, GgpkBundleLoader, loadDatRuntime, readDatTable }
  from './pob_ai/scripts/ggpk/lib.mjs';
import { buildGemTableLayout } from './pob_ai/scripts/ggpk/gem_schema.mjs';
const [archive, dir] = process.argv.slice(1);
const {bundles, dat, schemaModule, schema} = await loadDatRuntime(dir, dir + '/schema.min.json');
if (schema.version !== schemaModule.SCHEMA_VERSION) throw Error('Unsupported DAT schema');
const source = await (archive.toLowerCase().endsWith('_.index.bin')
    ? DiskBundleLoader : GgpkBundleLoader).open(archive);
try {
  const loader = await bundles.FileLoader.create(source);
  const tables = {};
  const fields = {
    UniqueStashLayout: ['WordsKey', 'IsAlternateArt'],
    Words: ['Wordlist', 'Text', 'Text2'],
    BaseItemTypes: ['Id', 'Name', 'ItemClass', 'DropLevel'],
    ItemClasses: ['Id'],
    SkillGems: ['BaseItemType', 'GemEffects', 'CraftingLevel', 'CraftingTypes'],
    GemEffects: ['Id', 'GrantedEffect', 'SupportText'],
    GrantedEffects: ['Id', 'IsSupport', 'ActiveSkill'],
    ActiveSkills: ['DisplayedName', 'Description'],
    SupportGems: ['SkillGem', 'IsLineage'],
    UncutGemTiers: ['ItemClass', 'Tier', 'BaseItemTypes'],
    SkillCraftingData: ['Character'],
    Characters: ['Name'],
  };
  for (const [name, wanted] of Object.entries(fields)) {
    const defs = schema.tables.filter(t => t.name === name && (t.validFor & schemaModule.ValidFor.PoE2));
    const table = await readDatTable(loader, dat, 'poe2', name);
    if (defs.length !== 1 || !table?.dat.rowCount) throw Error('Missing PoE 2 data/schema for ' + name);
    const {headers} = buildGemTableLayout(name, table.dat, defs[0], wanted, dat.getHeaderLength);
    const rows = tables[name] = Array.from({length: table.dat.rowCount}, () => ({}));
    for (const [column, header] of headers) {
      const values = dat.readColumn(header, table.dat);
      rows.forEach((row, i) => row[column] = values[i]);
    }
  }
  process.stdout.write(JSON.stringify(tables));
} finally {
  await source.close();
}
"""


def read_inventory(archive: Path) -> dict:
    proc = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            _TABLES,
            str(archive),
            str(runtime.DEFAULT_RUNTIME_DIR),
        ],
        cwd=upstream.REPO_ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
    )
    if proc.returncode:
        detail = next(
            (s for s in proc.stderr.splitlines() if "Error:" in s), "DAT 읽기 실패"
        )
        raise runtime.GgpkRuntimeError(detail[:300])
    return json.loads(proc.stdout)


def _key(name: str) -> str:
    text = unicodedata.normalize(
        "NFD", " ".join(name.replace("’", "'").casefold().split())
    )
    return "".join(c for c in text if not unicodedata.combining(c))


def unique_gaps(tables: dict, items: list, overlay_titles: set[str]) -> dict:
    known = {_key(row["name"]) for row in items if row["kind"] == "unique"}
    names, missing, aliases = set(), set(), {}
    for slot in tables["UniqueStashLayout"]:
        if slot["IsAlternateArt"]:
            continue
        word = tables["Words"][slot["WordsKey"]]
        if word["Wordlist"] != 6:
            continue
        name = word["Text2"] or word["Text"]
        names.add(name)
        if _key(name) in known:
            if word["Text"] and word["Text"] != name:
                aliases[word["Text"]] = name
            continue
        if word["Text"] and _key(word["Text"]) in known:
            aliases[name] = word["Text"]
        else:
            missing.add(name)
    if not names or not known:
        raise ValueError("고유 아이템 목록이 비었습니다.")
    # Some verified additions (e.g. Caged Mammoth) have no stash slot.
    # Wordlist 6 alone also contains many unused names, so don't alert on it.
    stash_keys = {_key(s) for s in names | aliases.keys() | set(aliases.values())}
    outside = sorted(n for n in overlay_titles if _key(n) not in stash_keys)
    missing.update(n for n in outside if _key(n) not in known)
    return {
        "total": len(names),
        "aliases": aliases,
        "outsideStash": outside,
        "missing": sorted(missing),
    }


def overlay_entries(overlay: Path) -> list[tuple[str, str]]:
    source = overlay.read_text(encoding="utf-8-sig")
    entries = re.findall(
        r'\btitle\s*=\s*"([^"]+)"\s*,\s*base\s*=\s*"([^"]+)"',
        source,
    )
    if len(entries) != len(re.findall(r'\btitle\s*=\s*"', source)):
        raise ValueError("고유 오버레이의 이름과 베이스를 확인할 수 없습니다.")
    return entries


def retired_uniques(entries: list[tuple[str, str]], directory: Path) -> list[str]:
    """Match the overlay installer's (title, base) against upstream only."""
    official = set()
    for path in directory.rglob("*.lua"):
        source = path.read_text(encoding="utf-8-sig")
        for block in re.findall(r"\[\[(.*?)\]\]", source, re.S):
            lines = [
                s.strip()
                for s in block.splitlines()
                if s.strip() and not s.strip().startswith(("Rarity:", "Item Class:"))
            ]
            if len(lines) >= 2:
                official.add((lines[0].lower(), lines[1].lower()))
        if path.name == "Generated.lua":
            inserted = set(
                re.findall(
                    r"table\.insert\(\s*data\.uniques\.generated\s*,\s*table\.concat\(\s*(\w+)",
                    source,
                )
            )
            for var, title, base in re.findall(
                r'local\s+(\w+)\s*=\s*\{\s*"([^"]+)"\s*,\s*"([^"]+)"', source
            ):
                if var in inserted:
                    official.add((title.lower(), base.lower()))
    if not official:
        raise ValueError("업스트림 고유 원문을 읽을 수 없습니다.")
    return sorted(
        f"{name} / {base}"
        for name, base in entries
        if (name.lower(), base.lower()) in official
    )


# Equipment classes represented by the PoB base catalogue. Exclude currency,
# quest objects and monsters, even if they have a localized display name.
_EQUIPMENT = {
    "FishingRod",
    "Ring",
    "Belt",
    "TowerShield",
    "Helmet",
    "Body Armour",
    "Boots",
    "Jewel",
    "Dagger",
    "One Hand Sword",
    "Two Hand Sword",
    "One Hand Axe",
    "Two Hand Axe",
    "One Hand Mace",
    "Two Hand Mace",
    "Spear",
    "Claw",
    "Warstaff",
    "Flail",
    "Wand",
    "Staff",
    "Bow",
    "Crossbow",
    "Sceptre",
    "TrapTool",
    "Talisman",
    "Gloves",
    "Targe",
    "CrestShield",
    "Buckler",
    "Focus",
    "Quiver",
    "Amulet",
    "LifeFlask",
    "ManaFlask",
    "UtilityFlask",
    "IncursionArm",
    "IncursionLeg",
    "Shield",
    "Charm",
    "Quarterstaff",
}
_INTERNAL = re.compile(r"\bDNT\b|Unknown|Unusable|Playtest", re.I)


def base_gaps(tables: dict, db: dict, hidden_ids: set[str]) -> dict:
    names = {_key(i["baseName"]) for i in db["items"] if i["kind"] == "base"}
    names.update(_key(i["baseName"]) for i in db["hiddenBases"])
    candidates = {
        row["Id"]: row["Name"]
        for row in tables["BaseItemTypes"]
        if row["Name"]
        and not _INTERNAL.search(row["Name"])
        and row["ItemClass"] is not None
        and tables["ItemClasses"][row["ItemClass"]]["Id"] in _EQUIPMENT
    }
    missing = [
        f"{name} ({item})"
        for item, name in candidates.items()
        if _key(name) not in names and item.casefold() not in hidden_ids
    ]
    return {"total": len(candidates), "missing": sorted(missing)}


def gem_gaps(
    tables: dict, db_gems: list, identities: list[gems.PobIdentity], classes: set[str]
) -> dict:
    """Physical gems with a released crafting route or a lineage drop route."""
    if not classes:
        raise ValueError("PoB 트리에서 플레이 가능한 직업을 확인할 수 없습니다.")
    items = tables["BaseItemTypes"]
    item_classes = tables["ItemClasses"]
    tiers = defaultdict(set)
    for row in tables["UncutGemTiers"]:
        if items[row["BaseItemTypes"]]["Id"].startswith("Metadata/Items/Gems/"):
            tiers[item_classes[row["ItemClass"]]["Id"]].add(row["Tier"])
    crafting = {
        True: tiers["UncutSupportGemStackable"],
        False: tiers["UncutSkillGemStackable"] | tiers["UncutReservationGemStackable"],
    }
    if not all(crafting.values()):
        raise ValueError("미가공 젬 등급을 확인할 수 없습니다.")
    released = {
        i
        for i, c in enumerate(tables["SkillCraftingData"])
        if c["Character"] is not None
        and tables["Characters"][c["Character"]]["Name"] in classes
    }
    lineage = {r["SkillGem"] for r in tables["SupportGems"] if r["IsLineage"]}
    counts = Counter(row["BaseItemType"] for row in tables["SkillGems"])
    known = {(_key(g["name"]), g["support"]) for g in db_gems}
    engine_ids = {(g.game_id, g.support) for g in identities}
    effects = {(g.effect_id, g.support) for g in identities}
    total = 0
    missing = []
    for i, row in enumerate(tables["SkillGems"]):
        ref = row["BaseItemType"]
        if ref is None or counts[ref] != 1 or len(row["GemEffects"]) != 1:
            continue
        item = items[ref]
        name, game_id = item["Name"], item["Id"]
        if not name or not game_id.startswith(
            ("Metadata/Items/Gem/", "Metadata/Items/Gems/")
        ):
            continue
        variant = tables["GemEffects"][row["GemEffects"][0]]
        effect = tables["GrantedEffects"][variant["GrantedEffect"]]
        support = effect["IsSupport"]
        if item_classes[item["ItemClass"]]["Id"] not in gems.GEM_CLASS[support]:
            continue
        if not (
            (
                row["CraftingLevel"] in crafting[support]
                and released.intersection(row["CraftingTypes"])
            )
            or (support and i in lineage and item["DropLevel"] > 0)
        ):
            continue
        active = (
            tables["ActiveSkills"][effect["ActiveSkill"]]
            if effect["ActiveSkill"] is not None
            else {}
        )
        description = variant["SupportText"] if support else active.get("Description")
        if any(
            _INTERNAL.search(v or "")
            for v in (name, variant["Id"], effect["Id"], active.get("DisplayedName"))
        ) or re.match(r"^\s*\[?DNT\b", description or "", re.I):
            continue
        total += 1
        if (
            (_key(name), support) not in known
            and (game_id, support) not in engine_ids
            and (effect["Id"], support) not in effects
        ):
            missing.append(f"{name} ({game_id})")
    if not total:
        raise ValueError("플레이 가능한 젬 후보가 없습니다.")
    return {"total": total, "missing": sorted(missing)}


def upstream_status(repo: Path, remote: str, *, offline: bool) -> dict:
    tracking = f"{remote}/dev"
    head = upstream.validate_sha40(upstream._git(repo, "rev-parse", "HEAD"))
    tracked = upstream.validate_sha40(
        upstream._git(repo, "rev-parse", f"refs/remotes/{tracking}")
    )
    tip = tracked
    if not offline:
        # ls-remote leaves FETCH_HEAD, local tracking refs and the worktree untouched.
        try:
            result = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "ls-remote",
                    "--exit-code",
                    remote,
                    "refs/heads/dev",
                ],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
                env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never"),
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{tracking} 원격 조회 시간 초과") from None
        if result.returncode or not result.stdout.strip():
            raise RuntimeError(f"{tracking} 원격 조회 실패 (git {result.returncode})")
        tip = upstream.validate_sha40(result.stdout.split()[0], tracking)
    # PoB1 is a fork, so HEAD != tip does not imply pending upstream changes.
    available = tip == tracked or upstream._git(
        repo, "rev-parse", "--verify", "--quiet", tip + "^{commit}", check=False
    )
    behind = (
        int(upstream._git(repo, "rev-list", "--count", f"HEAD..{tip}"))
        if available
        else None
    )
    return {
        "ref": tracking,
        "head": head,
        "local": tracked,
        "remote": None if offline else tip,
        "behind": behind,
        "pending": behind != 0,
    }


def read_database(game: str) -> tuple[dict, dict]:
    directory = APP / "out/db" / game
    manifest = runtime.read_json(directory / "manifest.json")
    db, digest = runtime.read_json_with_digest(directory / "index.json.gz")
    if (
        db["game"] != game
        or manifest["game"] != game
        or digest != manifest["files"]["index"]["sha256"]
    ):
        raise ValueError("빌드 DB 인덱스와 manifest가 일치하지 않습니다.")
    return db, manifest


def coverage(game: str, db: dict, manifest: dict) -> dict:
    directory = i18n.DEFAULT_BUNDLE_DIR
    dictionaries = runtime.read_json(directory / "manifest.json")["games"][game][
        "dictionaries"
    ]
    for name, info in dictionaries.items():
        _, digest = runtime.read_json_with_digest(directory / f"{game}-{name}.json.gz")
        if digest != info["sha256"]:
            raise ValueError(f"{game}-{name} 번들과 manifest가 일치하지 않습니다.")
    translations = {k: v["coverage"] for k, v in dictionaries.items()}
    flavour = runtime.read_json(i18n.DEFAULT_FLAVOUR_BUNDLE)[game]
    missing = {k for k, v in flavour.items() if not v.get("ko")}
    lua = i18n._flavour_lua_path(game)
    if lua is None:
        raise ValueError("FlavourText.lua가 없습니다.")
    absent = set(i18n.parse_lua_flavour_file(lua)) - flavour.keys()
    icon = manifest["iconCoverage"]
    return {
        "iconMissing": icon["totalMissing"],
        "iconBlank": icon["totalBlank"],
        "icons": icon,
        "exportErrors": manifest["exportErrors"],
        "i18n": translations,
        "nameKoMissing": [
            f"{group}/{item['id']}"
            for group in ("items", "gems", "socketables")
            for item in db[group]
            if not item.get("nameKo")
        ],
        "flavour": {
            "total": len(flavour),
            "withKo": len(flavour) - len(missing),
            "missingKo": sorted(missing),
            "unregistered": sorted(absent),
        },
    }


def inventory_status(archive: Path, db: dict, manifest: dict) -> dict:
    repo = upstream.POE2_DEFAULT_DIR
    bases, _ = icons._pob_identities(repo, manifest["sourceRevision"])
    hidden = {b.id.casefold() for group in bases.values() for b in group if b.hidden}
    data = repo / "src/Data"
    engine = gems.parse_pob_identities(
        (data / "Gems.lua").read_text(encoding="utf-8-sig")
    )
    classes = set(upstream.inspect_poe2_tree(repo).classes)
    tables = read_inventory(archive)
    entries = overlay_entries(OVERLAY)
    return {
        "uniques": unique_gaps(tables, db["items"], {title for title, _ in entries}),
        "bases": base_gaps(tables, db, hidden),
        "gems": gem_gaps(tables, db["gems"], engine, classes),
        "retire": retired_uniques(entries, data / "Uniques"),
    }


def current_gaps(result: dict) -> dict:
    client = result["client"]
    data = result["coverage"]
    gaps = {
        "exports": [k for k in ("exportStale", "keywordsExportStale") if client[k]],
        "nameKo": data["nameKoMissing"],
        "flavourKo": data["flavour"]["missingKo"],
        "flavourAbsent": data["flavour"]["unregistered"],
        "exportErrors": [
            json.dumps(v, ensure_ascii=False, sort_keys=True)
            for v in data["exportErrors"]
        ],
    }
    for key, total in (("missing", "iconMissing"), ("blank", "iconBlank")):
        ids = [
            f"{group}/{item}"
            for group, stats in data["icons"].items()
            if isinstance(stats, dict)
            for item in stats[key + "Ids"]
        ]
        # Some manifests cap the ID samples. Keep unlisted counts observable.
        if data[total] > len(ids):
            ids.append(f"기타 {data[total] - len(ids)}건")
        gaps[total] = ids
    if "inventory" in result:
        inventory = result["inventory"]
        gaps.update({k: inventory[k]["missing"] for k in ("uniques", "bases", "gems")})
        gaps["retire"] = inventory["retire"]
    return {k: sorted(set(v)) for k, v in gaps.items() if v}


def audit_game(game: str, *, offline: bool) -> dict:
    result = {}
    errors = {}

    def check(axis, operation):
        try:
            result[axis] = operation()
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            subprocess.SubprocessError,
        ) as exc:
            errors[axis] = (
                "점검 시간 초과"
                if isinstance(exc, subprocess.TimeoutExpired)
                else str(exc)
            )

    repo, remote = (
        (upstream.REPO_ROOT, "upstream")
        if game == "poe1"
        else (upstream.POE2_DEFAULT_DIR, "origin")
    )
    check("upstream", lambda: upstream_status(repo, remote, offline=offline))
    check("client", lambda: i18n.client_export_status(game))
    client = result.get("client")
    if client and not client["archivePresent"]:
        errors["client"] = "클라이언트 아카이브가 없습니다."
    elif client and client.get("fingerprintWarning"):
        errors["client"] = client["fingerprintWarning"]
    try:
        db, manifest = read_database(game)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        errors["database"] = str(exc)
    else:
        result["sourceRevision"] = manifest["sourceRevision"]
        check("coverage", lambda: coverage(game, db, manifest))
        if game == "poe2" and client and client["archivePresent"]:
            check(
                "inventory",
                lambda: inventory_status(
                    runtime.discover_client_archive(game), db, manifest
                ),
            )
    if not errors:
        check("gaps", lambda: current_gaps(result))
    result["errors"] = errors
    return result


def delta(previous: dict, result: dict) -> tuple[dict, dict]:
    """Only new identities alert. A local check cannot clear a remote observation."""
    git = result["upstream"]
    fingerprint = result["client"]["clientFingerprint"]
    gaps = result["gaps"]
    before = previous.get("gaps", {})
    added = {
        key: sorted(set(values) - set(before.get(key, ())))
        for key, values in gaps.items()
    }
    resolved = {
        key: sorted(set(values) - set(gaps.get(key, ())))
        for key, values in before.items()
    }
    old = previous.get("clientFingerprint")
    fields = [key for key in fingerprint if old and old.get(key) != fingerprint[key]]
    tip = git["remote"] or git["local"]
    last_remote = previous.get("remote")
    pending = tip if git["pending"] else None
    new_tip = bool(
        pending
        and tip not in (previous.get("pending"), previous.get("local"), last_remote)
    )
    state = {
        "clientFingerprint": fingerprint,
        "gaps": gaps,
        "remote": git["remote"] or last_remote,
        "local": git["local"],
        "pending": pending,
    }
    changes = {
        "clientFields": fields,
        "upstream": new_tip,
        "added": {k: v for k, v in added.items() if v},
        "resolved": {k: v for k, v in resolved.items() if v},
    }
    return state, changes


def make_report(
    results: dict, previous: dict, *, offline: bool, delta_only: bool
) -> tuple[dict, dict]:
    state = previous.copy()
    alert = False
    failed = False
    for game, result in results.items():
        if result["errors"]:
            failed = True
            continue
        state[game], change = delta(previous.get(game, {}), result)
        result["delta"] = change
        if (
            change["added"]
            or change["clientFields"]
            or change["upstream"]
            or (not delta_only and (result["gaps"] or result["upstream"]["pending"]))
        ):
            alert = True
    report = {
        "checkedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "offline": offline,
        "deltaOnly": delta_only,
        "games": results,
        "exitCode": 1 if failed else 2 if alert else 0,
    }
    return report, state


_LABELS = {
    "exports": "추출 최신성",
    "nameKo": "한국어 이름 누락",
    "flavourKo": "한국어 서사 누락",
    "flavourAbsent": "미등록 서사",
    "exportErrors": "DB 내보내기 오류",
    "iconMissing": "아이콘 누락",
    "iconBlank": "빈 아이콘",
    "uniques": "고유 미일치",
    "bases": "베이스 미일치",
    "gems": "젬 미일치",
    "retire": "오버레이 은퇴 후보",
}

_FINGERPRINT_LABELS = {
    "missing_archive": "클라이언트 없음",
    "missing_export": "파일 누락",
    "unverified": "기록 미확인",
    "changed": "기록 불일치",
    "current": "최신",
}


def markdown(report: dict) -> str:
    outcome = {0: "새 경보 없음", 1: "점검 오류 · 직전 상태 유지", 2: "확인 필요"}[
        report["exitCode"]
    ]
    mode = "신규 변화만" if report["deltaOnly"] else "기존 누락 포함"
    source = "로컬 Git 참조" if report["offline"] else "원격 Git 조회"
    lines = [
        f"# 게임 업데이트 점검 · {outcome}",
        "",
        f"{report['checkedAt']} · {mode} · {source}",
    ]
    if "stateError" in report:
        lines.append(f"\n기준 상태 오류 — {report['stateError']}")
    for game, row in report["games"].items():
        lines.extend(["", f"## {game.upper()}", ""])
        for axis, error in row["errors"].items():
            lines.append(f"- 오류 ({axis}) — {error}")
        if client := row.get("client"):
            fp = client["clientFingerprint"] or {}
            lines.append(
                f"- 클라이언트 {fp.get('latestClient') or '버전 미확인'} · 추출 {_FINGERPRINT_LABELS[client['fingerprintStatus']]} · 인덱스 {(fp.get('indexSha256') or '미확인')[:12]}"
            )
        if git := row.get("upstream"):
            tip = git["remote"] or git["local"]
            status = "업데이트 대기" if git["pending"] else "반영됨"
            lines.append(
                f"- {git['ref']} {tip[:10]} · HEAD {git['head'][:10]} · {status}"
            )
        if info := row.get("inventory"):
            lines.append(
                f"- 고유 보관함 {info['uniques']['total']}종 · 보관함 외 오버레이 {len(info['uniques']['outsideStash'])}종 · 장비 베이스 {info['bases']['total']}개 · 제작·드롭 젬 후보 {info['gems']['total']}개"
            )
            lines.append(f"- 업스트림에 반영된 오버레이 {len(info['retire'])}종")
        if c := row.get("coverage"):
            ko = c["i18n"]["ko"]
            f = c["flavour"]
            lines.append(
                f"- 한국어 사전 아이템 {ko['items']}개 · 젬 {ko['gems']}개 · 서사 {f['withKo']}/{f['total']}개"
            )
            lines.append(
                f"- 아이콘 누락 {c['iconMissing']}개 · 빈 아이콘 {c['iconBlank']}개 · DB 오류 {len(c['exportErrors'])}건"
            )
        if change := row.get("delta"):
            if change["clientFields"]:
                lines.append("- 클라이언트 변경 — " + ", ".join(change["clientFields"]))
            if change["upstream"]:
                lines.append("- 새 업스트림 변경이 있습니다.")
            for label, groups in (
                ("신규", change["added"]),
                ("해소", change["resolved"]),
                ("현재", row["gaps"]),
            ):
                for key, values in groups.items():
                    if label == "현재" and change["added"].get(key) == values:
                        continue
                    if key == "exports":
                        values = [
                            "한국어 사전" if v == "exportStale" else "키워드"
                            for v in values
                        ]
                    sample = ", ".join(values[:4]) + (" 등" if len(values) > 4 else "")
                    lines.append(f"- {label} {_LABELS[key]} {len(values)}건 — {sample}")
    lines.extend(
        [
            "",
            "미일치 항목은 검토 후보입니다. 전체 목록과 비교 근거는 같은 폴더의 latest_report.json에 있습니다.",
        ]
    )
    return "\n".join(lines) + "\n"


def save_report(
    results: dict, output: Path, *, offline: bool, delta_only: bool
) -> dict:
    path = output / "last_state.json"
    try:
        previous = runtime.read_json(path) if path.exists() else {}
        if not isinstance(previous, dict) or any(
            game not in ("poe1", "poe2")
            or not isinstance(record, dict)
            or not isinstance(record.get("gaps"), dict)
            or any(
                key not in _LABELS
                or not isinstance(values, list)
                or not all(isinstance(v, str) for v in values)
                for key, values in record["gaps"].items()
            )
            or not isinstance(record.get("clientFingerprint"), dict)
            for game, record in previous.items()
        ):
            raise ValueError("잘못된 상태 파일 형식")
    except (RuntimeError, OSError, ValueError) as exc:
        report, _ = make_report({}, {}, offline=offline, delta_only=delta_only)
        report.update(exitCode=1, stateError=str(exc), games=results)
    else:
        report, state = make_report(
            results, previous, offline=offline, delta_only=delta_only
        )
    text = markdown(report)
    runtime.write_json(output / "latest_report.json", report, indent=2)
    runtime.atomic_write(output / "latest_report.md", text)
    if report["exitCode"] != 1:
        runtime.write_json(path, state, indent=2)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="클라이언트·PoB·DB 읽기 전용 점검. 정상 0, 점검 오류 1, 확인 필요 2."
    )
    parser.add_argument("--game", choices=("poe1", "poe2", "all"), default="all")
    parser.add_argument(
        "--no-network", action="store_true", help="원격 조회 없이 로컬 참조만 비교"
    )
    parser.add_argument(
        "--delta-only",
        action="store_true",
        help="계속 남아 있는 누락은 다시 알리지 않음. 첫 실행은 현재 누락을 신규로 기록",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        results = {
            game: audit_game(game, offline=args.no_network)
            for game in i18n._expand_games(args.game)
        }
        report = save_report(
            results, OUTPUT, offline=args.no_network, delta_only=args.delta_only
        )
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        print(f"업데이트 점검 실패 — {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(markdown(report))
    return report["exitCode"]


if __name__ == "__main__":
    raise SystemExit(main())
