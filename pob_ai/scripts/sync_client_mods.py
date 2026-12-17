"""Compare a local PoE 2 equipment and affix data pack with the PoB catalogue."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from math import floor
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.engine import default_poe2_repo_root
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

EXTRACTOR = Path(__file__).with_name("ggpk_mods_extract.mjs")
BASE_FILES = (
    "amulet",
    "axe",
    "belt",
    "body",
    "boots",
    "bow",
    "claw",
    "coin",
    "crossbow",
    "dagger",
    "flail",
    "flask",
    "focus",
    "gloves",
    "helmet",
    "jewel",
    "mace",
    "quiver",
    "ring",
    "sceptre",
    "shield",
    "spear",
    "staff",
    "sword",
    "talisman",
    "traptool",
    "wand",
)
MOD_FILES = {
    "item": "ModItem.lua",
    "desecrated": "ModVeiled.lua",
    "jewel": "ModJewel.lua",
    "flask": "ModFlask.lua",
    "charm": "ModCharm.lua",
    "coin": "ModAssassinCoin.lua",
}
OVERLAY_POLICY = {
    "basePobRevision": "54cf4ba6f1430d06678a56c94f56837f4b112da2",
    "basePobVersion": "0.24.0",
    "targetGameVersion": "1.0.0",
    "retiresAtPobVersion": "0.25.0",
}
CLIENT_SOURCES_SHA256_1_0 = (
    "e5988839532903a8eec6358cab2d6afd5d80c4a386a0b4ff43fee162f95b35af"
)
CLIENT_CAPTURED_AT_1_0 = datetime.fromisoformat("2026-12-12T01:28:05+00:00")

# Order agrees with the affix exporter's classification of a single base in db.lua.
DEFENCE_TAGS = {
    "str_dex_int_armour": "ar_ev_es",
    "str_dex_armour": "ar_ev",
    "str_int_armour": "ar_es",
    "dex_int_armour": "ev_es",
    "str_armour": "ar",
    "dex_armour": "ev",
    "int_armour": "es",
    "ward_armour": "ward",
    "str_dex_shield": "ar_ev",
    "str_int_shield": "ar_es",
    "dex_int_shield": "ev_es",
    "str_shield": "ar",
    "dex_shield": "ev",
    "int_shield": "es",
}
JEWEL_TAGS = {"strjewel": "ruby", "dexjewel": "emerald", "intjewel": "sapphire"}


def _lua_array(table) -> list:
    return [table[i] for i in range(1, len(table) + 1)] if table is not None else []


def _pob_weights(keys, values) -> list[dict]:
    return [
        {"tag": tag, "weight": weight}
        for tag, weight in zip(_lua_array(keys), _lua_array(values), strict=True)
    ]


def read_pob_catalogue(repo: Path) -> tuple[dict, dict, dict]:
    from lupa import LuaError, LuaRuntime

    git = ["git", "-C", str(repo), "rev-parse"]
    root, revision = subprocess.check_output(
        [*git, "--show-toplevel", "HEAD"], text=True
    ).splitlines()
    if Path(root).resolve() != repo.resolve():
        raise ValueError(f"Expected a PoB checkout root at {repo}")
    # 기존 오버레이가 고정한 PoB 0.24에는 동전 베이스와 옵션 파일이 없다.
    legacy = revision == OVERLAY_POLICY["basePobRevision"]
    lua = LuaRuntime(register_eval=False, register_builtins=False)
    read = lua.eval("function(s) return assert(load(s, 'PoB data', 't', {}))() end")
    hashes = {}

    def load_file(name):
        relative = "src/Data/" + name
        raw = (repo / relative).read_bytes()
        hashes[relative] = sha256(raw).hexdigest()
        try:
            return read(raw)
        except LuaError as error:
            raise ValueError(f"Invalid PoB catalogue {relative}: {error}") from error

    bases = {}
    for name in BASE_FILES:
        if legacy and name == "coin":
            continue
        table = lua.table()
        load_file(f"Bases/{name}.lua")(table)
        for key, row in table.items():
            tags = sorted(k for k, enabled in row.tags.items() if enabled)
            family = row.type
            if family == "Jewel" and (
                row.subType in ("Abyss", "Charm", "Radius")
                or len({"strjewel", "dexjewel", "intjewel"}.intersection(tags)) != 1
            ):
                continue
            if family == "Staff" and (row.subType == "Warstaff" or "warstaff" in tags):
                family = "Quarterstaff"
            if family in ("TrapTool", "Trap"):
                family = "Trap Tool"
            component = row.weapon if row.weapon is not None else row.armour
            bases[key] = {
                "family": family,
                "name": row.name,
                "tags": tags,
                "requirements": {
                    k: row.req[k] or default
                    for k, default in (("level", 1), ("str", 0), ("dex", 0), ("int", 0))
                },
                "component": dict(component.items()) if component is not None else None,
            }
    mods = {}
    for pool, filename in MOD_FILES.items():
        if legacy and pool == "coin":
            continue
        mods[pool] = {}
        for key, row in load_file(filename).items():
            if row.type not in ("Prefix", "Suffix"):
                continue
            mods[pool][key] = {
                "type": row.type,
                "name": row.affix,
                "group": row.group,
                "minItemLevel": row.level,
                "spawnWeights": _pob_weights(row.weightKey, row.weightVal),
                "generationWeights": _pob_weights(
                    row.weightMultiplierKey, row.weightMultiplierVal
                ),
                "tags": sorted(_lua_array(row.tags)),
                "implicitTags": sorted(_lua_array(row.modTags)),
                "lines": _lua_array(row),
            }
        if not mods[pool]:
            raise ValueError(f"Empty PoB affix catalogue: {filename}")
    changes = subprocess.check_output(
        ["git", "-C", str(repo), "status", "--porcelain", "--", *hashes], text=True
    )
    return (
        bases,
        mods,
        {
            "revision": revision,
            "catalogueFilesModified": bool(changes.strip()),
            "files": hashes,
        },
    )


def _pool(mods: dict, tags: frozenset[str]) -> dict:
    rolls = {}
    for key, mod in mods.items():
        weight = next((w["weight"] for w in mod["spawnWeights"] if w["tag"] in tags), 0)
        if weight > 0:
            multiplier = next(
                (w["weight"] for w in mod["generationWeights"] if w["tag"] in tags), 100
            )
            if multiplier > 0:
                rolls[key] = weight * multiplier / 100
    return rolls


def _base_stats(base: dict) -> dict:
    raw = base["baseStats"]
    if raw is None:
        return {}
    if "Armour" in raw:
        return {
            key: raw[key] for key in ("Armour", "Evasion", "EnergyShield", "Ward")
        } | {
            "MovementPenalty": -raw["IncreasedMovementSpeed"] / 10000,
        }
    stats = {
        "AttackRateBase": floor(1000 / raw["Speed"] * 100 + 0.5) / 100,
        "CritChanceBase": raw["CritChance"] / 100,
        "Range": raw["RangeMax"],
    }
    # PoB may convert or add damage from implicits before writing PhysicalMin/Max.
    if not base["implicitModIds"]:
        stats.update(PhysicalMin=raw["DamageMin"], PhysicalMax=raw["DamageMax"])
    return stats


def _predicate_match(rule: str, values: tuple[int, int]) -> str:
    low, high = sorted(values)
    if rule == "#":
        return "all"
    if rule.startswith("!"):
        if low <= int(rule[1:]) <= high:
            return "none" if low == high else "partial"
        return "all"
    left, _, right = rule.partition("|")
    start = low if left == "#" else int(left)
    end = high if right == "#" else int(right or left)
    if end < low or high < start:
        return "none"
    return "all" if start <= low and high <= end else "partial"


PLACEHOLDER = re.compile(r"\{(\d+)(?::(\+?d))?\}")


def _csd_line(description: dict, stats: dict, language: str) -> str | None:
    """Render directly comparable integer ranges; retain every other CSD form in the pack."""
    # PoB Export/statdesc.lua describeStats sets a missing companion stat to 0.
    values = [stats.get(key, (0, 0)) for key in description["statIds"]]
    for variant in description[language]:
        rules = variant["prefix"].split()
        if len(rules) != len(values) or any(
            not re.fullmatch(r"#|!-?\d+|-?\d+|(?:#|-?\d+)\|(?:#|-?\d+)", rule)
            for rule in rules
        ):
            return None
        matches = [
            _predicate_match(rule, value)
            for rule, value in zip(rules, values, strict=True)
        ]
        if "none" in matches:
            continue
        if "partial" in matches or variant["suffix"] or variant.get("multiline"):
            return None

        if any(int(m[1]) >= len(values) for m in PLACEHOLDER.finditer(variant["text"])):
            return None

        def replace(match):
            low, high = values[int(match[1])]
            sign = "+" if match[2] == "+d" and min(low, high) >= 0 else ""
            return sign + (str(low) if low == high else f"({low}-{high})")

        plain = re.sub(
            r"\[([^|\[\]]+)(?:\|([^|\[\]]+))?\]",
            lambda m: m[2] or m[1],
            variant["text"],
        )
        rendered = PLACEHOLDER.sub(replace, plain)
        if (
            not rendered.strip()
            or re.search(r"[{}\[\]#|]|%\d|\\[a-zA-Z]|\r|\n", rendered)
            or (language == "ko" and not re.search("[가-힣]", rendered))
        ):
            return None
        return rendered
    return None


def _render_mod(mod: dict, descriptions: list[dict], language: str) -> list[str] | None:
    ranges = {s["id"]: (s["min"], s["max"]) for s in mod["stats"]}
    covered = set()
    lines = []
    for index in mod["descriptionIds"]:
        description = descriptions[index]
        members = ranges.keys() & description["statIds"]
        if covered & members:
            return None
        line = _csd_line(description, ranges, language)
        if line is None:
            return None
        covered.update(members)
        lines.append(line)
    return lines if lines and covered == ranges.keys() else None


ROLL_NUMBER = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(-?\d+(?:\.\d+)?)")


def _numeric_ranges(lines: list[str]) -> dict:
    """Group roll values by their surrounding text so wording alone cannot imply a change."""
    result = defaultdict(list)
    for line in lines:
        values = tuple(
            (Decimal(a or v), Decimal(b or v)) for a, b, v in ROLL_NUMBER.findall(line)
        )
        if values:
            shape = " ".join(ROLL_NUMBER.sub("#", line.casefold()).split())
            result[shape].append(values)
    return {shape: sorted(rows) for shape, rows in result.items()}


def overlay_mods(pack: dict, pob_mods: dict) -> dict:
    profiles = {(b["family"], b["affixPool"]) for b in pack["bases"]}
    available = defaultdict(set)
    eligible = defaultdict(set)
    weights = defaultdict(dict)
    for family, index in sorted(profiles):
        profile = pack["pools"][index]
        tags = set(profile["tags"])
        defence_tags = JEWEL_TAGS if family == "Jewel" else DEFENCE_TAGS
        defence = next(
            (code for tag, code in defence_tags.items() if tag in tags), None
        )
        if defence:
            available[family].add(defence)
        for roll in profile["rolls"]:
            key = roll["modId"]
            weights[key][family] = max(weights[key].get(family, 0), roll["spawnWeight"])
            if defence:
                eligible[key].add(defence)

    baseline = {key: row for pool in pob_mods.values() for key, row in pool.items()}
    result = {}
    for key, mod in sorted(_by_id(pack["mods"]).items()):
        item_weights = weights[key]
        if not item_weights:
            raise ValueError(f"Client mod has no eligible base: {key}")
        pool = {
            1: "item",
            11: "jewel",
            28: "desecrated",
            40: "coin",
            2: "flask" if "Flask" in item_weights else "charm",
        }[mod["domain"]]
        previous = pob_mods.get(pool, {}).get(key) or baseline.get(key)
        row = {
            "pool": pool,
            "type": mod["type"],
            "group": mod["group"],
            "affix": mod["name"],
            "affixKo": mod["nameKo"],
            "level": mod["minItemLevel"],
            "weights": item_weights,
            "changedFromPob": False,
            "isNewInClient": previous is None,
        }
        possible = set().union(*(available[family] for family in item_weights))
        if eligible[key] and eligible[key] < possible:
            row["defences"] = sorted(eligible[key])
        for lang, field in (("en", "statsEn"), ("ko", "statsKo")):
            if lines := _render_mod(mod, pack["statDescriptions"], lang):
                row[field] = lines
        if previous is not None:
            original = _numeric_ranges(previous["lines"])
            client = _numeric_ranges(row.get("statsEn", []))
            changed = any(
                len(client[shape]) == len(original[shape])
                and client[shape] != original[shape]
                for shape in client.keys() & original.keys()
            )
            if changed or previous["minItemLevel"] != row["level"]:
                row["changedFromPob"] = True
                if previous["lines"]:
                    row["pobStatsEn"] = previous["lines"]
        result[key] = row
    return result


def _client_sources_digest(provenance: dict) -> str:
    files = sorted((s["path"], s["sha256"]) for s in provenance["sources"])
    return sha256(json_bytes(files)).hexdigest()


def coin_names_pack(pack: dict) -> dict:
    """동전 접미사의 영문 원본과 공식 한국어 이름만 연결한다."""
    names = {}
    untranslated = []
    for key, mod in sorted(_by_id(pack["mods"]).items()):
        if mod["domain"] != 40 or mod["type"] != "Suffix":
            continue
        en, ko = mod["name"], mod["nameKo"]
        if not en or not re.search("[A-Za-z]", en):
            raise ValueError(f"Missing English coin suffix: {key}")
        # 한국어 테이블에 영문이 그대로 남은 항목은 번역으로 배포하지 않는다.
        if ko == en:
            untranslated.append(key)
            continue
        if not ko or not re.search("[가-힣]", ko):
            raise ValueError(f"Invalid Korean coin suffix: {key}")
        names[key] = {"affix": en, "affixKo": ko}
    if not names:
        raise ValueError("No translated coin suffixes found in the client")
    return {
        "schemaVersion": 1,
        "game": "poe2",
        "provenance": {
            "clientSourcesSha256": _client_sources_digest(pack["provenance"]),
            "untranslatedIds": untranslated,
        },
        "mods": names,
    }


def write_release_overlay(
    path: Path, pack: dict, pob_mods: dict, pob_provenance: dict
) -> dict:
    provenance = pack["provenance"]
    digest = _client_sources_digest(provenance)
    if digest != CLIENT_SOURCES_SHA256_1_0:
        raise ValueError(
            "Client source files differ from the recorded PoE 2 1.0 affix release"
        )
    if (
        pob_provenance["revision"] != OVERLAY_POLICY["basePobRevision"]
        or pob_provenance["catalogueFilesModified"]
    ):
        raise ValueError(
            "The 1.0 affix overlay requires the unmodified pinned PoB 0.24 catalogue"
        )
    mods = overlay_mods(pack, pob_mods)
    counts = {
        "itemTypes": len(pack["families"]),
        "modsTotal": len(pack["mods"]),
        "modsWeighted": len(mods),
        "modsChangedFromPob": sum(m["changedFromPob"] for m in mods.values()),
        "modsNewInClient": sum(m["isNewInClient"] for m in mods.values()),
    }
    overlay = {
        "schemaVersion": 1,
        "game": "poe2",
        "targetGameVersion": OVERLAY_POLICY["targetGameVersion"],
        "capturedAt": int(CLIENT_CAPTURED_AT_1_0.timestamp()),
        "overlayPolicy": OVERLAY_POLICY,
        "provenance": {
            **provenance,
            "clientSourcesSha256": digest,
            "pob": pob_provenance,
            "capturedAtSource": "First local capture of the 1.0 client tables (UTC)",
            "scope": pack["scope"]["bases"],
            "weights": "Maximum positive first matching Mods.SpawnWeight_Values integer across eligible base tag profiles of the item type. In this release 0/1 records eligibility only. Server-side relative rarity and roll probabilities are unknown.",
            "stats": "Complete directly renderable English and Korean client descriptions are included per language. Changes compare matching numeric wording or required item level with the pinned PoB catalogue.",
        },
        "counts": counts,
        "mods": mods,
    }
    data = gzip.compress(json_bytes(overlay), mtime=0)
    if len(data) > 500_000:
        raise ValueError(
            f"Affix overlay exceeds the release size limit: {len(data)} bytes"
        )
    atomic_write(path, data)
    return counts


def _coverage(client: set, pob: set) -> dict:
    return {
        "client": len(client),
        "pob": len(pob),
        "shared": len(client & pob),
        "clientOnly": sorted(client - pob),
        "pobOnly": sorted(pob - client),
    }


def _by_id(rows: list[dict]) -> dict:
    indexed = {row["id"]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError("Duplicate client catalogue ID")
    return indexed


def _differences(expected: dict, actual: dict) -> dict:
    return {
        key: {"client": val, "pob": actual.get(key)}
        for key, val in expected.items()
        if actual.get(key) != val
    }


def compare_catalogues(pack: dict, pob_bases: dict, pob_mods: dict) -> dict:
    bases = _by_id(pack["bases"])
    mods = _by_id(pack["mods"])
    client_pools = [
        {r["modId"]: r["weight"] for r in p["rolls"]} for p in pack["pools"]
    ]
    sources = {
        "Flask": pob_mods.get("flask", {}),
        "Charm": pob_mods.get("charm", {}),
        "Prospero's Coin": pob_mods.get("coin", {}),
        "Jewel": {**pob_mods.get("jewel", {}), **pob_mods.get("desecrated", {})},
    }
    equipment = {**pob_mods.get("item", {}), **pob_mods.get("desecrated", {})}
    profiles = {k: (b["family"], frozenset(b["tags"])) for k, b in pob_bases.items()}
    pob_pools = {
        (family, tags): _pool(sources.get(family, equipment), tags)
        for family, tags in set(profiles.values())
    }
    references = {
        key: row for pool in reversed(pob_mods.values()) for key, row in pool.items()
    }
    pob_eligible = set().union(*(p.keys() for p in pob_pools.values()))
    base_coverage = _coverage(set(bases), set(pob_bases))
    mod_coverage = _coverage(set(mods), pob_eligible)
    base_diffs, mod_diffs, pool_diffs = {}, {}, {}
    for key in sorted(bases.keys() & pob_bases.keys()):
        client, pob = bases[key], pob_bases[key]
        differences = _differences(
            {k: client[k] for k in ("family", "name", "tags", "requirements")}, pob
        )
        component = pob["component"]
        if (client["baseStats"] is None) != (component is None):
            differences["component"] = {"client": client["baseStats"], "pob": component}
        elif component is not None:
            stats = _base_stats(client)
            # The generated armour table omits zero defences and movement penalty.
            compared = (
                {k: component.get(k, 0) for k in stats}
                if "Armour" in client["baseStats"]
                else component
            )
            differences.update(_differences(stats, compared))
        if differences:
            base_diffs[key] = differences
        a = client_pools[client["affixPool"]]
        b = pob_pools[profiles[key]]
        weights = _differences({k: a[k] for k in sorted(a.keys() & b.keys())}, b)
        if a.keys() != b.keys() or weights:
            pool_diffs[key] = {
                "clientOnly": sorted(a.keys() - b.keys()),
                "pobOnly": sorted(b.keys() - a.keys()),
                "weights": weights,
            }

    csd = pack["statDescriptions"]
    incomplete = []
    lines_compared = 0
    lines_differed = 0
    compared_mods = 0
    for key, mod in mods.items():
        descriptions = [csd[i] for i in mod["descriptionIds"]]
        ranges = {s["id"]: (s["min"], s["max"]) for s in mod["stats"]}
        bilingual = {
            s for d in descriptions if d["en"] and d["ko"] for s in d["statIds"]
        }
        if not ranges or ranges.keys() - bilingual:
            incomplete.append(key)
        if key not in pob_eligible:
            continue
        pob = references[key]
        fields = {
            k: mod[k]
            for k in (
                "name",
                "type",
                "minItemLevel",
                "group",
                "spawnWeights",
                "generationWeights",
            )
        }
        fields.update(
            tags=sorted(mod["tags"]), implicitTags=sorted(mod["implicitTags"])
        )
        differences = _differences(fields, pob)
        rendered = [
            line
            for d in descriptions
            if (line := _csd_line(d, ranges, "en")) is not None
        ]
        lines_compared += len(rendered)
        compared_mods += bool(rendered)
        remaining = Counter(line.casefold() for line in pob["lines"])
        missing = []
        for line in rendered:
            plain = line.casefold()
            if remaining[plain]:
                remaining[plain] -= 1
            else:
                missing.append(line)
        lines_differed += len(missing)
        if missing:
            differences["englishRanges"] = {"client": missing, "pob": pob["lines"]}
        if differences:
            mod_diffs[key] = differences
    families = {}
    for family in pack["families"]:
        client_ids = {k for k, v in bases.items() if v["family"] == family}
        pob_ids = {k for k, v in pob_bases.items() if v["family"] == family}
        client_mods = set().union(
            *(client_pools[bases[k]["affixPool"]].keys() for k in client_ids)
        )
        native_mods = set().union(*(pob_pools[profiles[k]].keys() for k in pob_ids))
        families[family] = {
            "clientBases": len(client_ids),
            "pobBases": len(pob_ids),
            "sharedBases": len(client_ids & pob_ids),
            "clientMods": len(client_mods),
            "pobMods": len(native_mods),
            "sharedMods": len(client_mods & native_mods),
        }
    return {
        "families": families,
        "bases": {**base_coverage, "fieldDifferences": base_diffs},
        "mods": {
            **mod_coverage,
            "fieldDifferences": mod_diffs,
            "clientTypes": dict(Counter(m["type"] for m in mods.values())),
            "directEnglishRangeCheck": {
                "modsCompared": compared_mods,
                "linesCompared": lines_compared,
                "linesDiffered": lines_differed,
            },
        },
        "rolls": {
            "sharedBasesCompared": base_coverage["shared"],
            "differingBases": len(pool_diffs),
            "differences": pool_diffs,
        },
        "localization": {
            "csdBlocks": len(csd),
            "bilingualBlocks": sum(bool(d["en"] and d["ko"]) for d in csd),
            "fullyDescribedMods": len(mods) - len(incomplete),
            "incompleteModIds": sorted(incomplete),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check",))
    parser.add_argument("--game", choices=("poe2",), default="poe2")
    parser.add_argument(
        "--client-dir", type=Path, help="PoE 2 directory, GGPK or Bundles2 index"
    )
    parser.add_argument("--pob-dir", type=Path, default=default_poe2_repo_root())
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument("--schema", type=Path, help="Use a specific local DAT schema")
    parser.add_argument(
        "--pack-out", type=Path, help="Write the extracted data pack as JSON or JSON.gz"
    )
    parser.add_argument(
        "--report-out", type=Path, help="Write the comparison and source fingerprints"
    )
    parser.add_argument(
        "--overlay-out",
        type=Path,
        help="Publish the pinned PoE 2 1.0 affix overlay as .json.gz",
    )
    parser.add_argument(
        "--coin-names-out",
        type=Path,
        help="Write official Korean coin suffix names as .json.gz",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        archive = discover_client_archive(args.game, args.client_dir)
        if archive is None:
            raise GgpkRuntimeError(
                "PoE 2 client archive not found; supply --client-dir"
            )
        destinations = [
            p
            for p in (
                args.pack_out,
                args.report_out,
                args.overlay_out,
                args.coin_names_out,
            )
            if p is not None
        ]
        if len({p.resolve() for p in destinations}) != len(destinations):
            raise ValueError("Output files require distinct paths")
        if args.overlay_out and not args.overlay_out.name.endswith(".json.gz"):
            raise ValueError("--overlay-out requires a .json.gz path")
        if args.coin_names_out and not args.coin_names_out.name.endswith(".json.gz"):
            raise ValueError("--coin-names-out requires a .json.gz path")
        if args.overlay_out and args.coin_names_out:
            raise ValueError(
                "The pinned 0.24 overlay excludes coins. Export coin names separately."
            )
        runtime = ensure_extractor_runtime(args.runtime_dir)
        schema, _ = ensure_schema_file(
            runtime, schema_override=args.schema, max_age_hours=float("inf")
        )
        for destination in destinations:
            if not destination.name.lower().endswith(
                (".json", ".json.gz")
            ) or destination.resolve() in (archive.resolve(), schema.resolve()):
                raise ValueError(
                    f"Output must be a separate .json or .json.gz file: {destination}"
                )
        with TemporaryDirectory(prefix="pob-mods-") as tmp:
            output = Path(tmp) / "client.json"
            proc = subprocess.run(
                [
                    "node",
                    str(EXTRACTOR),
                    "--archive",
                    str(archive),
                    "--runtime-dir",
                    str(runtime),
                    "--schema",
                    str(schema),
                    "--out",
                    str(output),
                    *(["--pob-024-overlay"] if args.overlay_out else []),
                ],
                capture_output=True,
                encoding="utf-8",
            )
            if proc.returncode:
                raise GgpkRuntimeError(f"GGPK extraction failed: {proc.stderr.strip()}")
            pack = read_json(output)
        bases, mods, provenance = read_pob_catalogue(args.pob_dir)
        report = {
            "schemaVersion": 1,
            "game": args.game,
            "scope": {
                **pack["scope"],
                "rangeComparison": "Compare directly renderable integer ranges with the corresponding PoB affix pool. The raw pack preserves transformed or ambiguous CSD ranges.",
            },
            "provenance": {
                "client": pack["provenance"],
                "clientExtractionSha256": sha256(json_bytes(pack)).hexdigest(),
                "pob": provenance,
            },
            "coverage": compare_catalogues(pack, bases, mods),
        }
        if args.overlay_out:
            report["overlayCounts"] = write_release_overlay(
                args.overlay_out, pack, mods, provenance
            )
        if args.coin_names_out:
            names = coin_names_pack(pack)
            write_json(args.coin_names_out, names)
            report["coinNames"] = {
                "translated": len(names["mods"]),
                "untranslatedIds": names["provenance"]["untranslatedIds"],
            }
        if args.pack_out:
            write_json(args.pack_out, pack)
        if args.report_out:
            write_json(args.report_out, report)
    except (
        OSError,
        ImportError,
        GgpkRuntimeError,
        ValueError,
        subprocess.CalledProcessError,
    ) as error:
        if args.json:
            print(json.dumps({"error": str(error)}))
        else:
            print(error, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, allow_nan=False))
    else:
        for group in ("bases", "mods"):
            summary = report["coverage"][group]
            print(
                f"{group}: {summary['client']} client, {summary['pob']} PoB, {summary['shared']} shared, {len(summary['fieldDifferences'])} with field differences"
            )
        if args.overlay_out:
            print(f"{args.overlay_out}: {json.dumps(report['overlayCounts'])}")
        if args.coin_names_out:
            print(f"{args.coin_names_out}: {json.dumps(report['coinNames'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
