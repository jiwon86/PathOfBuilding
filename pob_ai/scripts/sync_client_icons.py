"""Build a client artwork ZIP for missing icons in a published PoE DB bundle."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import time
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
from zipfile import ZIP_STORED, ZipFile, ZipInfo

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.engine.client import default_poe2_repo_root, default_repo_root
from pob_ai.scripts.ggpk_runtime import (
    DEFAULT_RUNTIME_DIR,
    GgpkRuntimeError,
    atomic_write,
    discover_client_archive,
    ensure_extractor_runtime,
    ensure_schema_file,
    json_bytes,
    read_json,
    write_json,
)

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "pob_ai/web/data"
GAMES = {"poe2": ("1.0.0", "1_0"), "poe1": ("3.30.0", "3_30")}
MAPS = ("bases", "uniques", "gems", "skills", "runes")


def _published(game, section, db_url):
    req = Request(
        f"{db_url.rstrip('/')}/api/db/{game}/{section}",
        headers={"User-Agent": "PoB-AI client icon builder", "Accept-Encoding": "gzip"},
    )
    with urlopen(req, timeout=30) as response:
        data = response.read()
        return json.loads(
            gzip.decompress(data)
            if response.headers.get("Content-Encoding") == "gzip"
            else data
        )


def _db_inputs(game, bundle_dir, db_url):
    def load(section):
        if bundle_dir is not None:
            return read_json(bundle_dir / game / (section + ".json.gz"))
        return _published(game, section, db_url)

    index, history = load("index"), load("history")
    if (
        index.get("game") != game
        or history.get("game") != game
        or index.get("treeVersion") != GAMES[game][1]
    ):
        raise ValueError("Expected a DB bundle for the selected game and release tree.")
    if not all(
        any(row.get("iconUrl") for row in index[category])
        for category in ("gems", "items")
    ):
        raise ValueError(
            "The input DB has no published icon URLs. Supply an icon-enabled bundle or --db-url."
        )
    return index, history


def _map_name(row, category):
    if category == "gems":
        return (
            "skills" if row.get("fromItem") or row.get("fromTree") else "gems"
        ), row["name"]
    if row.get("kind") == "base" or row["id"].startswith("base--"):
        return "bases", row.get("baseName") or row["name"]
    return "uniques", row["name"]


def collect_targets(index, history, previous):
    """Keep missing/blank DB rows, including rows already served by this client pack."""
    targets = []
    current = defaultdict(set)
    siblings = defaultdict(list)
    for row in index["gems"]:
        current[row["name"]].add(_map_name(row, "gems")[0])
        siblings[row["name"], bool(row.get("support"))].append(row["id"])

    def add(row, category, snapshot, historical=False):
        group, name = _map_name(row, category)
        if historical and category == "gems" and current[row["name"]] == {"skills"}:
            group = "skills"
        key = name.strip().casefold()
        url = unquote(urlsplit(row.get("iconUrl") or "").path)
        before = previous.get("byId", {}).get(category, {}).get(row["id"])
        if (
            url
            and not url.casefold().endswith("/blankgem.webp")
            and not (before and url.endswith("/" + before))
        ):
            return
        target = {
            "map": group,
            "id": row["id"],
            "key": key,
            "label": row["name"].strip().casefold(),
            "names": [name],
            "snapshot": snapshot,
            "historical": historical,
            "support": bool(row.get("support")),
            "baseIds": [],
            "effectIds": [],
        }
        if category == "gems" and not historical:
            group_ids = siblings[row["name"], target["support"]]
            target["ordinal"] = group_ids.index(row["id"])
            target["siblings"] = len(group_ids)
        targets.append(target)

    sid = history["currentSnapshotId"]
    for category in ("items", "gems"):
        for row in index[category]:
            add(row, category, sid)
    diff = history.get("latestDiff") or {}
    for row in diff.get("entries", []):
        if row["direction"] == "removed" and row["category"] in {"items", "gems"}:
            add(row, row["category"], diff["fromSnapshotId"], historical=True)
    return targets


@dataclass(frozen=True)
class Base:
    id: str
    level: int
    implicits: tuple[str, ...]
    hidden: bool


def _pob_identities(repo, revision):
    """Read the exact snapshot's generated item and gem identities, including named base variants."""
    from lupa import LuaRuntime

    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("The DB snapshot has no full PoB source revision.")
    data = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "archive",
            revision,
            "src/Data/Bases",
            "src/Data/Gems.lua",
        ],
        capture_output=True,
        check=True,
    ).stdout
    lua = LuaRuntime(register_eval=False, register_builtins=False)
    load_data = lua.eval(
        "function(s) return assert(load(s, 'PoB data', 't', {}))() end"
    )
    bases, gems = defaultdict(set), defaultdict(set)
    with tarfile.open(fileobj=BytesIO(data)) as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith(".lua"):
                continue
            source = archive.extractfile(member).read().decode("utf-8-sig")
            if member.name.endswith("/Gems.lua"):
                for key, row in load_data(source).items():
                    if not row.name or not row.grantedEffectId:
                        continue
                    support = row.gemType == "Support" or bool(
                        row.tags and row.tags["support"]
                    )
                    # PoB2's Data/Uniques/Special/Generated.lua names these bound-minion templates.
                    name = {
                        "Spectre: {0}": "Summon Spectre",
                        "Companion: {0}": "Tamed Companion",
                    }.get(row.name, row.name)
                    gems[name.casefold(), support].add(
                        (-(row.Tier or 0), key, row.gameId or key, row.grantedEffectId)
                    )
                continue
            entries = lua.table()
            load_data(source)(entries)
            for key, row in entries.items():
                native = row.baseId or key
                if native.lower().startswith("metadata/"):
                    base = Base(
                        native,
                        int(row.req.level or 0) if row.req else 0,
                        tuple((row.implicit or "").splitlines()),
                        bool(row.hidden),
                    )
                    bases[(row.name or key).casefold()].add(base)
                    bases[key.casefold()].add(base)
    return bases, gems


def attach_identities(game, targets, history, repo, bundle_dir, db_url):
    snapshots = {s["snapshotId"]: s["sourceRevision"] for s in history["snapshots"]}
    current = history["currentSnapshotId"]
    revisions = {
        s: _pob_identities(repo, snapshots[s])
        for s in {current, *(t["snapshot"] for t in targets)}
    }
    current_bases = revisions[current][0]
    historical_items = {}
    for sid in {
        t["snapshot"] for t in targets if t["historical"] and t["map"] == "bases"
    }:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", sid):
            raise ValueError("Invalid DB snapshot ID")
        snapshot = read_json(DATA / "db_history" / game / (sid + ".json.gz"))
        historical_items[sid] = snapshot["categories"]["items"]
    additions = (
        read_json(DATA / "db_history/poe2/client_new_gems_1_0.json.gz")["provenance"][
            "gemSources"
        ]
        if game == "poe2"
        else {}
    )
    items = None
    for target in targets:
        bases, gems = revisions[target["snapshot"]]
        group, key, db_id = target["map"], target["key"], target["id"]
        if group in ("gems", "skills"):
            native = additions.get(db_id) if not target["historical"] else None
            if native:
                target.update(
                    baseIds=[native["gameId"]], effectIds=[native["effectId"]]
                )
                continue
            matches = sorted(gems.get((key, target["support"]), ()))
            # The DB exporter orders equal-name, equal-kind offers by descending tier and PoB gem ID.
            if len(matches) == target.get("siblings"):
                matches = [matches[target["ordinal"]]]
            target["baseIds"] = sorted({m[2] for m in matches})
            target["effectIds"] = sorted({m[3] for m in matches})
            continue

        matches = bases.get(key, set())
        if target["historical"] and group == "bases" and not matches:
            # Older PoB item tables used display names as keys. Match their published level
            # and explicit implicit lines against today's native IDs before using an unqualified name.
            fields = historical_items[target["snapshot"]][db_id]
            level = fields["fields"].get("requirements.level")
            implicits = tuple(fields["lines"].get("implicits", []))
            matches = {
                b
                for b in current_bases.get(key, ())
                if b.level == level and b.implicits == implicits
            }
        target["baseIds"] = sorted({b.id for b in matches})
        if game == "poe2" and not target["historical"]:
            if bundle_dir is None:
                detail = _published(game, "items/" + db_id, db_url)
            else:
                if items is None:
                    items = read_json(bundle_dir / game / "items.json.gz")
                detail = items[db_id]
            if detail["id"] != db_id:
                raise ValueError(f"Item detail ID differs from index: {db_id}")
            item = detail["item"]
            if group == "uniques":
                target["variant"] = item.get("variant")
                target["variants"] = item.get("variants", [])
            else:
                # The native Item:BuildRaw writes the actual base even for duplicate display names.
                native_id = re.search(
                    r"^Base Type Id: (Metadata/[^\r\n]+)\r?$", item["raw"], re.M | re.I
                )
                if native_id:
                    target["baseIds"] = [native_id[1]]
                target["label"] = (
                    (item.get("craftBase") or target["label"]).strip().casefold()
                )
                if matches:
                    default = min(matches, key=lambda b: (b.hidden, b.level or 1, b.id))
                    target["default"] = target["baseIds"] == [default.id]


def extract_raw(game, archive, runtime, targets, stage):
    ensure_extractor_runtime(runtime)
    schema, _ = ensure_schema_file(runtime, max_age_hours=float("inf"))
    node = shutil.which("node")
    if not node:
        raise GgpkRuntimeError("Node is required for client icon extraction.")
    stage.mkdir(parents=True, exist_ok=True)
    requests = stage / "targets.json"
    write_json(requests, {"schemaVersion": 1, "game": game, "targets": targets})
    subprocess.run(
        [
            node,
            str(Path(__file__).with_name("ggpk_icons_extract.mjs")),
            "--archive",
            str(archive),
            "--schema",
            str(schema),
            "--runtime-dir",
            str(runtime),
            "--targets",
            str(requests),
            "--out-dir",
            str(stage),
        ],
        check=True,
        timeout=900,
    )
    return read_json(stage / "extraction.json")


def _webp_path(file):
    parts = file.split("/")
    if (
        parts[0] != "Art"
        or len(parts) < 3
        or not file.lower().endswith(".dds")
        or any(
            not re.fullmatch(r"[A-Za-z0-9_.' -]+", p)
            or p.startswith((".", " "))
            or p.endswith((".", " "))
            for p in parts
        )
    ):
        raise ValueError(f"Invalid client DDS path: {file}")
    return file[:-4] + ".webp"


def _encode_webp(stage, digest):
    from PIL import Image

    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid extracted DDS digest")
    content = (stage / (digest + ".dds")).read_bytes()
    if sha256(content).hexdigest() != digest:
        raise ValueError(f"Extracted DDS failed SHA-256 verification: {digest}")
    with Image.open(BytesIO(content), formats=["DDS"]) as source:
        image = source.convert("RGBA")
    if not image.getchannel("A").getbbox():
        raise ValueError(f"Client DDS has no visible pixels: {digest}")
    image.thumbnail((256, 256), Image.Resampling.LANCZOS)
    out = BytesIO()
    image.save(out, format="WEBP", quality=82, method=6)
    return out.getvalue()


def build_pack(extraction, stage, captured_at):
    game = extraction["game"]
    manifest = {
        "schemaVersion": 1,
        "game": game,
        "targetGameVersion": GAMES[game][0],
        "source": "client_ggpk",
        "capturedAt": captured_at,
        **{k: {} for k in MAPS},
        "byId": {"items": {}, "gems": {}},
        "unresolved": [],
        "sourceTables": extraction["sources"],
    }
    groups = defaultdict(list)
    digests = {}
    for row in extraction["records"]:
        section, db_id = row["map"], row["id"]
        ids = manifest["byId"]["gems" if section in ("gems", "skills") else "items"]
        if "file" not in row:
            manifest["unresolved"].append(
                {k: row[k] for k in ("map", "id", "key", "reason", "observed")}
            )
            continue
        rel = _webp_path(row["file"])
        if rel.casefold().endswith("/blankgem.webp"):
            raise ValueError(f"Placeholder in resolved artwork for {db_id}")
        if digests.setdefault(rel, row["digest"]) != row["digest"]:
            raise ValueError(f"Inconsistent client bytes for {rel}")
        if not row.get("variantOnly") and ids.setdefault(db_id, rel) != rel:
            raise ValueError(f"Inconsistent artwork for {db_id}: {rel}")
        for key in {row["key"], row["label"]}:
            groups[section, key.strip().casefold()].append((row, rel))
    for (section, key), choices in groups.items():
        current = [(r, rel) for r, rel in choices if not r["historical"]] or choices
        selected = {rel for r, rel in current if r["primary"]} or {
            rel for _, rel in current
        }
        if len(selected) == 1:
            manifest[section][key] = selected.pop()
    manifest["counts"] = {
        "files": len(digests),
        **{key: len(manifest[key]) for key in MAPS if key != "runes"},
    }
    encoded = {
        digest: _encode_webp(stage, digest) for digest in sorted(set(digests.values()))
    }
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED) as archive:
        archive.writestr(ZipInfo("manifest.json"), json_bytes(manifest, sort_keys=True))
        for rel in sorted(digests):
            archive.writestr(ZipInfo(rel), encoded[digests[rel]])
    return out.getvalue(), manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", choices=GAMES, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--bundle-dir",
        type=Path,
        help="Root of an icon-enabled DB export (with game subdirectories)",
    )
    source.add_argument("--db-url", help="Public DB origin, e.g. https://pobagent.com")
    parser.add_argument(
        "--archive",
        type=Path,
        help="Installed client folder, Content.ggpk, or Bundles2 index",
    )
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument(
        "--pob-repo",
        type=Path,
        help="PoB checkout containing the bundle's source revisions",
    )
    parser.add_argument("--out", type=Path, help="Destination ZIP")
    args = parser.parse_args()
    game = args.game
    release_pack = DATA / "item_assets" / f"{game}_client_icons_{GAMES[game][1]}.zip"
    output = args.out or release_pack
    if output.suffix.lower() != ".zip":
        parser.error("the output must be a .zip file")
    archive = discover_client_archive(game, args.archive)
    if not archive:
        parser.error("no installed client found; supply --archive")
    previous = {}
    # A published DB already returns URLs from the installed pack. Retain those
    # rows when rebuilding to another location as well as when updating in place.
    prior_pack = output if output.is_file() else release_pack
    if prior_pack.is_file():
        with ZipFile(prior_pack) as packed:
            previous = json.loads(packed.read("manifest.json"))
        if previous.get("game") != game or previous.get("source") != "client_ggpk":
            parser.error("existing ZIP is not a client icon pack for the selected game")
    index, history = _db_inputs(game, args.bundle_dir, args.db_url)
    targets = collect_targets(index, history, previous)
    repo = args.pob_repo or (
        default_poe2_repo_root() if game == "poe2" else default_repo_root()
    )
    attach_identities(game, targets, history, repo, args.bundle_dir, args.db_url)
    with TemporaryDirectory(prefix=f"{game}-icons-") as tmp:
        stage = Path(tmp)
        extraction = extract_raw(game, archive, args.runtime_dir, targets, stage)
        content, manifest = build_pack(extraction, stage, int(time.time()))
    atomic_write(output, content)
    print(
        json.dumps(
            {
                "game": game,
                "zip": str(output),
                "bytes": len(content),
                "sha256": sha256(content).hexdigest(),
                "requestedRows": len(targets),
                **manifest["counts"],
                "unresolved": manifest["unresolved"],
            },
            ensure_ascii=True,
        )
    )


if __name__ == "__main__":
    main()
