"""Compare a local PoE 2 equipment and affix data pack with the PoB catalogue."""

from __future__ import annotations

import argparse
from collections import Counter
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
    discover_client_archive,
    ensure_extractor_runtime,
    ensure_schema_file,
    json_bytes,
    read_json,
    write_json,
)

EXTRACTOR = Path(__file__).with_name("ggpk_mods_extract.mjs")
BASE_FILES = {"Two Hand Mace": "Bases/mace.lua", "Body Armour": "Bases/body.lua"}


def _lua_array(table) -> list:
    return [table[i] for i in range(1, len(table) + 1)] if table is not None else []


def _pob_weights(keys, values) -> list[dict]:
    return [
        {"tag": tag, "weight": weight}
        for tag, weight in zip(_lua_array(keys), _lua_array(values), strict=True)
    ]


def read_pob_catalogue(repo: Path) -> tuple[dict, dict, dict]:
    from lupa import LuaError, LuaRuntime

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
    for family, name in BASE_FILES.items():
        table = lua.table()
        load_file(name)(table)
        for key, row in table.items():
            if row.type == family:
                component = row.weapon if row.weapon is not None else row.armour
                bases[key] = {
                    "family": family,
                    "name": row.name,
                    "requirements": {
                        k: row.req[k] or default
                        for k, default in (
                            ("level", 1),
                            ("str", 0),
                            ("dex", 0),
                            ("int", 0),
                        )
                    },
                    "tags": sorted(k for k, enabled in row.tags.items() if enabled),
                    "component": dict(component.items())
                    if component is not None
                    else None,
                }
        if not any(b["family"] == family for b in bases.values()):
            raise ValueError(f"No {family} definitions in {name}")
    mods = {}
    for key, row in load_file("ModItem.lua").items():
        if row.type in ("Prefix", "Suffix"):
            mods[key] = {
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
    if not mods:
        raise ValueError("Empty PoB affix catalogue")
    git = ["git", "-C", str(repo), "rev-parse"]
    root, revision = subprocess.check_output(
        [*git, "--show-toplevel", "HEAD"], text=True
    ).splitlines()
    if Path(root).resolve() != repo.resolve():
        raise ValueError(f"Expected a PoB checkout root at {repo}")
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
    if base["family"] == "Body Armour":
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


def _in_range(rule: str, value: int) -> bool:
    if rule == "#":
        return True
    if rule.startswith("!"):
        return value != int(rule[1:])
    if "|" in rule:
        low, high = rule.split("|")
        return (low == "#" or int(low) <= value) and (high == "#" or value <= int(high))
    return value == int(rule)


PLACEHOLDER = re.compile(r"\{(\d+)(?::(\+?d))?\}")


def _english_line(description: dict, stats: dict) -> str | None:
    """Render directly comparable integer ranges; retain every other CSD form in the pack."""
    # PoB Export/statdesc.lua describeStats sets a missing companion stat to 0.
    values = [stats.get(key, (0, 0)) for key in description["statIds"]]
    for variant in description["en"]:
        rules = variant["prefix"].split()
        if len(rules) != len(values) or any(
            not re.fullmatch(r"#|!-?\d+|-?\d+|(?:#|-?\d+)\|(?:#|-?\d+)", rule)
            for rule in rules
        ):
            return None
        if not all(_in_range(rule, low) for rule, (low, _) in zip(rules, values)):
            continue
        if variant["suffix"] or not all(
            _in_range(rule, high) for rule, (_, high) in zip(rules, values)
        ):
            return None

        def replace(match):
            low, high = values[int(match[1])]
            sign = "+" if match[2] == "+d" and min(low, high) >= 0 else ""
            return sign + (str(low) if low == high else f"({low}-{high})")

        plain = re.sub(
            r"\[([^|\]]+)(?:\|([^\]]+))?\]", lambda m: m[2] or m[1], variant["text"]
        )
        rendered = PLACEHOLDER.sub(replace, plain)
        if "{" in rendered or "}" in rendered:
            return None
        return rendered
    return None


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
    pob_pools = {
        tags: _pool(pob_mods, tags)
        for tags in {frozenset(b["tags"]) for b in pob_bases.values()}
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
        if client["baseStats"] is None or component is None:
            differences["component"] = {"client": client["baseStats"], "pob": component}
        else:
            stats = _base_stats(client)
            # The generated armour table omits zero defences and movement penalty.
            compared = (
                {k: component.get(k, 0) for k in stats}
                if client["family"] == "Body Armour"
                else component
            )
            differences.update(_differences(stats, compared))
        if differences:
            base_diffs[key] = differences
        a = client_pools[client["affixPool"]]
        b = pob_pools[frozenset(pob["tags"])]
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
        pob = pob_mods[key]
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
            line for d in descriptions if (line := _english_line(d, ranges)) is not None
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
        native_mods = set().union(
            *(pob_pools[frozenset(pob_bases[k]["tags"])].keys() for k in pob_ids)
        )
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
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        archive = discover_client_archive(args.game, args.client_dir)
        if archive is None:
            raise GgpkRuntimeError(
                "PoE 2 client archive not found; supply --client-dir"
            )
        if (
            args.pack_out
            and args.report_out
            and args.pack_out.resolve() == args.report_out.resolve()
        ):
            raise ValueError("--pack-out and --report-out require distinct paths")
        runtime = ensure_extractor_runtime(args.runtime_dir)
        schema, _ = ensure_schema_file(
            runtime, schema_override=args.schema, max_age_hours=float("inf")
        )
        for destination in (args.pack_out, args.report_out):
            if destination is not None and (
                not destination.name.lower().endswith((".json", ".json.gz"))
                or destination.resolve() in (archive.resolve(), schema.resolve())
            ):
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
                "rangeComparison": "Compare English lines with integer ranges and supported predicates against ModItem.lua. Transformed or ambiguous CSD ranges remain in the pack for review.",
            },
            "provenance": {
                "client": pack["provenance"],
                "clientExtractionSha256": sha256(json_bytes(pack)).hexdigest(),
                "pob": provenance,
            },
            "coverage": compare_catalogues(pack, bases, mods),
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
