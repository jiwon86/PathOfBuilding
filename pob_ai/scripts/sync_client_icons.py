"""Build a client artwork ZIP for missing icons in a published PoE DB bundle."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
import gzip
from hashlib import sha256
from io import BytesIO
from itertools import pairwise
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
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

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
from pob_ai.scripts.sync_client_gems import LUA_EFFECT
from pob_ai.web.build_db_bundle import slugify
from pob_ai.web.db_history import load_archive, read_snapshot
from pob_ai.web.item_assets import ItemAssets

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "pob_ai/web/data"
GAMES = ("poe1", "poe2")
MAPS = ("bases", "uniques", "gems", "skills", "runes")
CATEGORIES = ("items", "gems", "socketables")


def _release(tree):
    if not isinstance(tree, str) or not re.fullmatch(r"\d+(?:_\d+){1,2}", tree):
        raise ValueError(f"Invalid DB tree version: {tree!r}")
    parts = tree.split("_")
    return ".".join(parts if len(parts) == 3 else [*parts, "0"])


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
    _release(index.get("treeVersion"))
    if (
        index.get("game") != game
        or history.get("game") != game
        or not any(
            s["snapshotId"] == history["currentSnapshotId"]
            and s["treeVersion"] == index["treeVersion"]
            for s in history["snapshots"]
        )
    ):
        raise ValueError("Expected a DB bundle for the selected game and release tree.")
    if not all(isinstance(index.get(cat), list) and index[cat] for cat in CATEGORIES):
        raise ValueError(
            "Expected populated items, gems and socketables in the DB index."
        )
    return index, history


def _map_name(row, category):
    if category == "socketables" and row["id"].startswith("rune--"):
        return "runes", row["name"]
    if category == "gems":
        return (
            "skills" if row.get("fromItem") or row.get("fromTree") else "gems"
        ), row["name"]
    if row.get("kind") == "base" or row["id"].startswith(("base--", "jewel--base--")):
        return "bases", row.get("baseName") or row["name"]
    return "uniques", row["name"]


def _db_rows(index, history):
    for category in CATEGORIES:
        for row in index.get(category, ()):
            yield "index", category, row
    for source in ("latestDiff", "clientGemDiff"):
        for row in (history.get(source) or {}).get("entries", ()):
            if row["category"] in CATEGORIES:
                yield source, row["category"], row


def _missing(url):
    if not url:
        return "missing"
    return (
        "placeholder"
        if unquote(urlsplit(url).path).casefold().endswith("/blankgem.webp")
        else None
    )


def _resolve(assets, game, category, row):
    group, name = _map_name(row, category)
    if category == "gems":
        return assets.gem_icon_url(game, {**row, "dbId": row["id"]})
    if group == "runes":
        return assets.rune_icon_url(game, name, db_id=row["id"])
    return assets.icon_url(
        game,
        {
            "dbId": row["id"],
            "name": row["name"],
            "baseName": row.get("baseName") or name,
            "title": name if group == "uniques" else "",
            "craftBase": row["name"],
            "rarity": "UNIQUE" if group == "uniques" else "NORMAL",
        },
    )


def audit_coverage(index, history, assets):
    game = index["game"]
    catalogues = assets.catalogue_counts(game)
    if not all(catalogues.get(name, 0) > 0 for name in ("bases", "uniques")):
        raise GgpkRuntimeError(
            f"Fresh {game} RePoE catalogues are incomplete: {catalogues}"
        )
    resolved = {}
    published = defaultdict(list)
    for location, category, row in _db_rows(index, history):
        identity = category, row["id"]
        if identity not in resolved:
            resolved[identity] = _resolve(assets, game, category, row)
        if reason := _missing(row.get("iconUrl")):
            published[identity].append({"location": location, "reason": reason})
    cold = {k: reason for k, url in resolved.items() if (reason := _missing(url))}
    missing = [
        {
            "category": category,
            "id": db_id,
            "cold": cold.get((category, db_id)),
            "published": published.get((category, db_id), []),
        }
        for category, db_id in sorted(cold.keys() | published.keys())
    ]
    return {
        "game": game,
        "treeVersion": index["treeVersion"],
        "catalogues": catalogues,
        "checkedRows": len(resolved),
        "missingCount": len(missing),
        "coldMissingCount": len(cold),
        "publishedMissingCount": len(published),
        "missing": missing,
    }


def collect_targets(
    index, history, previous, reference_index=None, *, cold_missing=None
):
    """Keep gaps, variants with ambiguous catalogue artwork and previously served rows."""
    targets = []
    reference = {}
    if reference_index:
        if (reference_index["game"], reference_index["treeVersion"]) != (
            index["game"],
            index["treeVersion"],
        ):
            raise ValueError(
                "The artwork reference must be from the same game and tree version."
            )
        reference = {
            (category, row["id"]): row
            for category in CATEGORIES
            for row in reference_index.get(category, [])
        }
    current = defaultdict(set)
    siblings = defaultdict(list)
    previous_labels = {
        (f"base--{slugify(label)}", path): label
        for label, path in previous.get("bases", {}).items()
    }
    for row in index["gems"]:
        current[row["name"]].add(_map_name(row, "gems")[0])
        siblings[row["name"], bool(row.get("support"))].append(row["id"])

    def add(row, category, snapshot, historical=False):
        group, name = _map_name(row, category)
        key = name.strip().casefold()
        url = unquote(urlsplit(row.get("iconUrl") or "").path)
        before = previous.get("byId", {}).get(category, {}).get(row["id"])
        if (
            historical
            and category == "gems"
            and (
                current[row["name"]] == {"skills"}
                or (before and previous.get("skills", {}).get(key) == before)
            )
        ):
            group = "skills"
        missing = (
            (category, row["id"]) in cold_missing
            if cold_missing is not None
            else _missing(url)
        )
        # A shared catalogue name can return the wrong sibling's image. Resolve
        # PoE2 variant labels and same-kind gem siblings by their exact native IDs.
        group_ids = siblings.get((row["name"], bool(row.get("support"))), ())
        variant = index.get("game") == "poe2" and (
            (group == "bases" and row["name"] != name)
            or (category == "gems" and not historical and len(group_ids) > 1)
        )
        if not missing and not before and not variant:
            return
        label = row["name"].strip().casefold()
        if historical and group == "bases":
            label = previous_labels.get((row["id"], before), label)
        target = {
            "map": group,
            "category": category,
            "id": row["id"],
            "key": key,
            "label": label,
            "names": [name],
            "snapshot": snapshot,
            "historical": historical,
            "support": bool(row.get("support")),
            "baseIds": [],
            "effectIds": [],
        }
        prior_path = before
        earlier = reference.get((category, row["id"]))
        if not earlier and not _missing(url):
            earlier = row
        if (
            not prior_path
            and earlier
            and _map_name(earlier, category) == (group, name)
            and earlier["name"] == row["name"]
        ):
            url_path = unquote(urlsplit(earlier.get("iconUrl") or "").path)
            prefix = f"/api/item-assets/{index.get('game')}/image/"
            if url_path.startswith(prefix):
                prior_path = url_path[len(prefix) :]
        if (
            prior_path
            and prior_path.endswith(".webp")
            and not prior_path.casefold().endswith("/blankgem.webp")
        ):
            target["referenceFile"] = prior_path[:-5] + ".dds"
        if category == "gems" and not historical and row["id"] in group_ids:
            target["ordinal"] = group_ids.index(row["id"])
            target["siblings"] = len(group_ids)
        targets.append(target)

    sid = history["currentSnapshotId"]
    seen = set()
    for source, category, row in _db_rows(index, history):
        identity = category, row["id"]
        if identity in seen:
            continue
        seen.add(identity)
        removed = source == "latestDiff" and row.get("direction") == "removed"
        add(
            row,
            category,
            history[source]["fromSnapshotId"] if removed else sid,
            historical=removed,
        )

    # The public diff only lists the last transition. Keep older published IDs tied
    # to their most recent archived PoB identity when refreshing the same pack.
    retired = {
        (category, db_id)
        for category, ids in previous.get("byId", {}).items()
        for db_id in ids
    } - seen
    if retired:
        game = index["game"]
        revisions = {s["snapshotId"] for s in history["snapshots"]}
        for meta in reversed(load_archive(DATA / "db_history", game)):
            snapshot = meta["snapshotId"]
            if snapshot == sid or snapshot not in revisions:
                continue
            records = read_snapshot(DATA / "db_history" / game, meta, game)[
                "categories"
            ]
            for category, db_id in sorted(retired):
                if record := records[category].get(db_id):
                    add(
                        {"id": db_id, "name": record["name"]},
                        category,
                        snapshot,
                        historical=True,
                    )
                    retired.remove((category, db_id))
            if not retired:
                break
        if retired:
            raise ValueError(f"Missing archived artwork identities: {sorted(retired)}")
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
            "src/Data/Skills",
        ],
        capture_output=True,
        check=True,
    ).stdout
    lua = LuaRuntime(register_eval=False, register_builtins=False)
    load_data = lua.eval(
        "function(s) return assert(load(s, 'PoB data', 't', {}))() end"
    )
    bases, gems = defaultdict(set), defaultdict(set)
    granted = set()
    with tarfile.open(fileobj=BytesIO(data)) as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith(".lua"):
                continue
            source = archive.extractfile(member).read().decode("utf-8-sig")
            if member.name.startswith("src/Data/Skills/"):
                granted.update(
                    effect
                    for effect, body in LUA_EFFECT.findall(source.replace("\r\n", "\n"))
                    if re.search(r"^\tfrom(?:Tree|Item) = true,", body, re.M)
                )
                continue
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
    # db.export_gems omits same-name granted skills if a regular gem is offered.
    for key, variants in gems.items():
        regular = {v for v in variants if v[3] not in granted}
        gems[key] = regular or variants
    return bases, gems


def _historical_bases(matches, successor, record):
    if len(matches) == 1:
        return matches
    # A shared display name can denote several bases whose levels changed later.
    # For tables without native IDs, use the release that first removed this row.
    level = record["fields"].get("requirements.level")
    implicits = tuple(record["lines"].get("implicits", []))
    exact = {
        b for b in matches or successor if b.level == level and b.implicits == implicits
    }
    return exact or matches


def attach_identities(game, targets, history, repo, bundle_dir, db_url):
    snapshots = {s["snapshotId"]: s["sourceRevision"] for s in history["snapshots"]}
    current = history["currentSnapshotId"]
    revisions = {
        s: _pob_identities(repo, snapshots[s])
        for s in {current, *(t["snapshot"] for t in targets)}
    }
    successors = dict(pairwise(snapshots))
    historical_items = {}
    for sid in {
        t["snapshot"] for t in targets if t["historical"] and t["map"] == "bases"
    }:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", sid):
            raise ValueError("Invalid DB snapshot ID")
        snapshot = read_json(DATA / "db_history" / game / (sid + ".json.gz"))
        historical_items[sid] = snapshot["categories"]["items"]
    tree = next(
        s["treeVersion"] for s in history["snapshots"] if s["snapshotId"] == current
    )
    overlay = DATA / "db_history" / game / f"client_new_gems_{tree}.json.gz"
    additions = (
        read_json(overlay)["provenance"]["gemSources"] if overlay.is_file() else {}
    )
    items = None
    for target in targets:
        bases, gems = revisions[target["snapshot"]]
        group, key, db_id = target["map"], target["key"], target["id"]
        if group in ("gems", "skills"):
            native = additions.get(db_id) if not target["historical"] else None
            if native:
                # Native PoB 0.25 omits fromTree for some ascendancy skills.
                if native.get("grants"):
                    target["map"] = "skills"
                target.update(
                    baseIds=[native["gameId"]], effectIds=[native["effectId"]]
                )
                continue
            matches = sorted(gems.get((key, target["support"]), ()))
            # The DB exporter orders equal-name, equal-kind offers by descending tier and PoB gem ID.
            if len(matches) == target.get("siblings"):
                matches = [matches[target["ordinal"]]]
            target["baseIds"] = sorted(
                {
                    native
                    for m in matches
                    for native in (m[1], m[2])
                    if native.casefold().startswith("metadata/")
                }
            )
            target["effectIds"] = sorted({m[3] for m in matches})
            continue

        matches = bases.get(key, set())
        if target["historical"] and group == "bases":
            sid = target["snapshot"]
            successor = successors[sid]
            if not matches and successor not in revisions:
                revisions[successor] = _pob_identities(repo, snapshots[successor])
            matches = _historical_bases(
                matches,
                revisions[successor][0].get(key, ()) if not matches else (),
                historical_items[sid][db_id],
            )
        target["baseIds"] = sorted({b.id for b in matches})
        if game == "poe2" and group != "runes" and not target["historical"]:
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


def build_pack(extraction, stage, captured_at, tree):
    game = extraction["game"]
    manifest = {
        "schemaVersion": 1,
        "game": game,
        "targetGameVersion": _release(tree),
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
        category = row["category"]
        ids = manifest["byId"].setdefault(category, {})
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
        if row.get("via") == "published-path-in-client":
            manifest.setdefault("publishedPathIds", {}).setdefault(category, []).append(
                db_id
            )
        elif row.get("via") == "retained-gem-base-id":
            manifest.setdefault("retainedGemBases", {})[db_id] = row["nativeBases"]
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
    if manifest["runes"]:
        manifest["counts"]["runes"] = len(manifest["runes"])
    encoded = {
        digest: _encode_webp(stage, digest) for digest in sorted(set(digests.values()))
    }
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED) as archive:
        archive.writestr(ZipInfo("manifest.json"), json_bytes(manifest, sort_keys=True))
        for rel in sorted(digests):
            archive.writestr(ZipInfo(rel), encoded[digests[rel]])
    return out.getvalue(), manifest


def _read_pack(path, game):
    from PIL import Image

    with ZipFile(path) as pack:
        manifest = json.loads(pack.read("manifest.json"))
        if (
            manifest.get("game"),
            manifest.get("source"),
            manifest.get("schemaVersion"),
        ) != (game, "client_ggpk", 1):
            raise ValueError(f"Unexpected {game} icon pack manifest: {path}")
        expected = {rel for section in MAPS for rel in manifest[section].values()}
        expected.update(
            rel for ids in manifest["byId"].values() for rel in ids.values()
        )
        if (
            expected | {"manifest.json"} != set(pack.namelist())
            or len(pack.infolist()) != len(expected) + 1
        ):
            raise ValueError(f"ZIP members and artwork references differ: {path}")
        for rel in expected:
            if (
                _webp_path(rel[:-5] + ".dds") != rel
                or _missing(rel)
                or pack.getinfo(rel).compress_type != ZIP_STORED
            ):
                raise ValueError(f"Invalid packed WebP member: {rel}")
            with Image.open(BytesIO(pack.read(rel)), formats=["WEBP"]) as image:
                image.load()
                if max(image.size) > 256:
                    raise ValueError(f"Oversized icon: {rel}")
    return manifest


def run(args):
    game = args.game
    index, history = _db_inputs(game, args.bundle_dir, args.db_url)
    tree = index["treeVersion"]
    release_name = f"{game}_client_icons_{tree}.zip"
    release_pack = DATA / "item_assets" / release_name
    output = args.out or release_pack
    if output.suffix.lower() != ".zip":
        raise ValueError("The output must be a .zip file.")
    if args.check and args.out and not output.is_file():
        raise ValueError(f"Requested icon pack does not exist: {output}")
    prior_pack = output if output.is_file() else release_pack
    with TemporaryDirectory(prefix=f"{game}-icons-") as tmp:
        stage = Path(tmp)
        packs = stage / "packs"
        packs.mkdir()
        candidate = packs / release_name
        previous = {}
        if prior_pack.is_file():
            shutil.copyfile(prior_pack, candidate)
            previous = _read_pack(candidate, game)

        # Reuse fresh downloads within this invocation only. A new ItemAssets instance
        # after packing reopens the candidate ZIP through the web service's normal lookup.
        def scan():
            assets = ItemAssets(cache_dir=stage / "catalogue", bundled_dir=packs)
            return audit_coverage(index, history, assets)

        before = scan()
        if args.check:
            return {**before, "ok": before["missingCount"] == 0}
        cold_missing = {
            (r["category"], r["id"]) for r in before["missing"] if r["cold"]
        }
        reference = (
            read_json(args.reference_bundle_dir / game / "index.json.gz")
            if args.reference_bundle_dir
            else None
        )
        targets = collect_targets(
            index, history, previous, reference, cold_missing=cold_missing
        )
        if not targets:
            return {
                "game": game,
                "ok": True,
                "requestedRows": 0,
                "coldMissingCount": 0,
                "publishedMissingCount": before["publishedMissingCount"],
            }
        archive = discover_client_archive(game, args.archive)
        if not archive:
            raise GgpkRuntimeError("No installed client found; supply --archive.")
        repo = args.pob_repo or (
            default_poe2_repo_root() if game == "poe2" else default_repo_root()
        )
        attach_identities(game, targets, history, repo, args.bundle_dir, args.db_url)
        extraction = extract_raw(game, archive, args.runtime_dir, targets, stage)
        content, manifest = build_pack(extraction, stage, int(time.time()), tree)
        candidate.write_bytes(content)
        _read_pack(candidate, game)
        after = scan()
        if manifest["unresolved"] or after["coldMissingCount"]:
            return {
                "ok": False,
                "game": game,
                "unresolved": manifest["unresolved"],
                "coldMissing": [r for r in after["missing"] if r["cold"]],
            }
        atomic_write(output, content)
    return {
        "ok": True,
        "game": game,
        "zip": str(output),
        "bytes": len(content),
        "sha256": sha256(content).hexdigest(),
        "requestedRows": len(targets),
        **manifest["counts"],
        "coldMissingCount": 0,
        "publishedMissingCount": before["publishedMissingCount"],
        "unresolved": [],
    }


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
        "--reference-bundle-dir",
        type=Path,
        help="Prior published DB export for renamed or retired identities with no current art reference",
    )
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
    parser.add_argument(
        "--check",
        action="store_true",
        help="Audit stored DB URLs and cold artwork lookups, returning non-zero on any gap",
    )
    args = parser.parse_args()
    try:
        result = run(args)
    except (
        BadZipFile,
        GgpkRuntimeError,
        KeyError,
        OSError,
        ValueError,
        subprocess.SubprocessError,
    ) as error:
        result = {"ok": False, "game": args.game, "error": str(error)}
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
