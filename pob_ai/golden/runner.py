"""Golden build recipes and their measurements on a fresh native build per case."""

from __future__ import annotations

from collections.abc import Mapping
from itertools import groupby
import json
import math
from pathlib import Path
from typing import Any

from pob_ai.engine import Engine, EngineError

CORPUS_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "golden"


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _only(record: dict, fields: set[str], label: str) -> None:
    if not isinstance(record, dict):
        raise ValueError(f"{label}: expected an object")
    if unknown := record.keys() - fields:
        raise ValueError(f"{label}: unknown fields {sorted(unknown)}")


def load_cases(directory: Path = CORPUS_DIR, game: str = "all") -> list[dict]:
    cases = []
    ids = set()
    for path in sorted(directory.glob("*.json")):
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, list) or not records:
            raise ValueError(f"{path}: expected a nonempty case list")
        for case in records:
            if not isinstance(case, dict) or not all(
                case.get(k)
                for k in (
                    "id",
                    "title",
                    "game",
                    "gamePatch",
                    "source",
                    "build",
                    "expected",
                )
            ):
                raise ValueError(f"{path}: incomplete golden case")
            if case["id"] in ids or case["game"] not in ("poe1", "poe2"):
                raise ValueError(
                    f"{path}: duplicate ID or invalid game for {case['id']}"
                )
            ids.add(case["id"])
            if game in ("all", case["game"]):
                cases.append(case)
    if not cases:
        raise ValueError(f"No {game} golden cases in {directory}")
    return cases


def _build(engine: Engine, case: dict) -> None:
    recipe = case["build"]
    _only(
        recipe,
        {
            "class",
            "ascendancy",
            "level",
            "allocations",
            "items",
            "characterRunes",
            "skills",
            "weaponSet",
        },
        case["id"],
    )
    engine.new_build(case["title"])
    engine.set_class(recipe["class"], recipe.get("ascendancy"))
    engine.set_level(recipe["level"])
    for allocation in recipe.get("allocations", []):
        _only(allocation, {"node", "weaponSet", "attribute"}, "allocation")
        engine.allocate(
            allocation["node"],
            weapon_set=allocation.get("weaponSet"),
            attribute=allocation.get("attribute"),
        )
    for item in recipe.get("items", []):
        _only(item, {"slot", "raw"}, "item")
        engine.equip(item["slot"], raw=item["raw"])
    # PoE 2 캐릭터 문신 룬 칸은 그 칸을 여는 패시브(Runic Meridians)를 찍은 뒤에만 채울 수 있다.
    for tattoo in recipe.get("characterRunes", []):
        _only(tattoo, {"slot", "rune"}, "characterRune")
        engine.set_character_rune(tattoo["slot"], tattoo["rune"])
    if "skills" in recipe:
        engine.set_skills(recipe["skills"])
    if "weaponSet" in recipe:
        engine.set_weapon_set(recipe["weaponSet"])
    if conditions := case.get("conditions"):
        engine.set_config(conditions)


def _compare(measured: Any, expectation: dict) -> dict:
    _only(expectation, {"value", "absTol", "relTol"}, "expectation")
    expected = expectation["value"]
    absolute = expectation.get("absTol", 0)
    relative = expectation.get("relTol", 0)
    if (
        not all(_number(n) for n in (expected, absolute, relative))
        or min(absolute, relative) < 0
    ):
        raise ValueError(f"Invalid numeric expectation {expectation!r}")
    tolerance = max(absolute, relative * abs(expected))
    valid = _number(measured)
    difference = measured - expected if valid else None
    return {
        "expected": expected,
        "measured": measured if valid else None,
        "difference": difference,
        "tolerance": tolerance,
        "status": "verified"
        if difference is not None and abs(difference) <= tolerance
        else "diverged",
        **({} if valid else {"error": "Missing or non-finite numeric measurement"}),
    }


def run_case(engine: Engine, case: dict) -> dict:
    """Compare a case against its recorded source. Relative error uses the reference value."""
    _only(
        case,
        {
            "id",
            "title",
            "game",
            "gamePatch",
            "source",
            "build",
            "conditions",
            "expected",
            "holdout",
            "notes",
        },
        "case",
    )
    expected = case["expected"]
    if not isinstance(expected, dict) or not expected:
        raise ValueError(f"{case['id']}: expected at least one reference measurement")
    _build(engine, case)
    summary = engine.summary()
    version = summary["treeVersion"].replace("_", ".")
    if version != case["gamePatch"]:
        raise ValueError(
            f"{case['id']}: expected tree {case['gamePatch']}, engine loaded {version}"
        )
    stat_names = [name for name in expected if "." not in name]
    stats = engine.evaluate(stat_names)["stats"] if stat_names else {}
    sources: dict[str, Mapping] = {"summary": summary}
    if any(name.startswith("points.") for name in expected):
        sources["points"] = engine.allocated_tree()["points"]
    measurements = {}
    for name, reference in expected.items():
        prefix, separator, key = name.partition(".")
        measured = sources[prefix].get(key) if separator else stats.get(name)
        measurements[name] = _compare(measured, reference)
    return {
        "id": case["id"],
        "title": case["title"],
        "game": case["game"],
        "gamePatch": version,
        "source": case["source"],
        "holdout": case.get("holdout", False),
        "status": "verified"
        if all(m["status"] == "verified" for m in measurements.values())
        else "diverged",
        "measurements": measurements,
    }


def run_corpus(directory: Path = CORPUS_DIR, game: str = "all") -> dict:
    cases = sorted(load_cases(directory, game), key=lambda case: case["game"])
    results = []
    for game_id, records in groupby(cases, key=lambda case: case["game"]):
        with Engine(game=game_id, workers=1, startup_timeout=90) as engine:
            for case in records:
                try:
                    results.append(run_case(engine, case))
                except (KeyError, TypeError, ValueError, EngineError) as error:
                    raise ValueError(f"{case['id']}: {error}") from error
    verified = sum(case["status"] == "verified" for case in results)
    return {"verified": verified, "diverged": len(results) - verified, "cases": results}
