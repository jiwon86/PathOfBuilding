"""최종 빌드의 복사본에서 패시브 환불이 없는 레벨링 단계를 만든다."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import contextmanager
from typing import Any, Iterator

from pob_ai.engine import Engine, EngineCommandError, decode_build, encode_build
from pob_ai.validate import describe, judge

from .guide_client import normalize_pob_input
from .toolbox import ToolError
from .tools.common import BUILD_PROPERTY, GAME_PROPERTY, Context, schema

_IDS = {
    "type": "array",
    "items": {"type": "integer", "minimum": 0},
    "uniqueItems": True,
}
_INPUTS = ("code", "xml", "url")
LEVELING_SCHEMA = schema(
    {
        "build": BUILD_PROPERTY,
        "game": {
            **GAME_PROPERTY,
            "description": "Optional check against the source game.",
        },
        **{key: {"type": "string", "minLength": 1} for key in _INPUTS},
        "level": {"type": "integer", "minimum": 1, "maximum": 100},
        "passive_budget": {
            "type": "integer",
            "minimum": 0,
            "description": "Maximum passive points. Defaults to PoB's estimate at this level.",
        },
        "ascendancy_budget": {
            "type": "integer",
            "minimum": 0,
            "maximum": 8,
            "default": 0,
            "description": "Ascendancy points earned so far, including secondary ascendancy.",
        },
        "gem_level_cap": {
            "type": "integer",
            "minimum": 1,
            "description": "Optional upper bound in addition to each gem's character level requirements.",
        },
        "previous_passives": {
            **_IDS,
            "description": "IDs returned in passives for the preceding stage with this same final build.",
        },
        "exclude_passives": {
            **_IDS,
            "description": "Passive IDs to omit, including paths through them.",
        },
    },
    ["level"],
)


def _fetch(url: str) -> str:
    # URL 입력에만 웹 패키지가 필요하다. 가이드 인증 정보는 사용하지 않는다.
    try:
        from pob_ai.web import WebInputError, fetch_external_build_code
    except ModuleNotFoundError as error:
        if error.name not in {
            "starlette",
            "httpx",
            "lupa",
            "PIL",
            "zstandard",
            "multipart",
        }:
            raise
        raise ToolError(
            "Install pob_ai/web/requirements.txt to import a URL."
        ) from None
    try:
        return asyncio.run(fetch_external_build_code(url))
    except WebInputError as error:
        raise ToolError(f"{error.code}: check the public PoB share URL.") from None


@contextmanager
def _source(context: Context, args: dict[str, Any]) -> Iterator[Engine]:
    supplied = {key: args[key] for key in _INPUTS if key in args}
    if not supplied:
        source = context.session(args).engine
        if args.get("game", source.game) != source.game:
            raise ToolError("The selected game does not match the named build.")
        with source.isolated_copy(workers=1) as engine:
            yield engine
        return
    if "build" in args:
        raise ToolError("Choose a named build or one of code, xml, url.")
    key, text = next(iter(normalize_pob_input(supplied).items()))
    if key == "url":
        text = _fetch(text)
    try:
        game, xml = decode_build(text)
    except ValueError:
        raise ToolError(
            "Expected a valid native PoB XML document or share code."
        ) from None
    if args.get("game", game) != game:
        raise ToolError("The selected game does not match the imported build.")
    with context.sessions.temporary_engine(game) as engine:
        if engine.game != game:
            raise ToolError(f"The import requires a {game} engine.")
        try:
            engine.load_xml(xml)
        except EngineCommandError as error:
            raise ToolError(
                f"{error.code}: PoB could not load the supplied build."
            ) from None
        yield engine


def _passives(tree: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        n["id"]: n
        for n in tree["nodes"]
        if n["type"] not in ("ClassStart", "AscendClassStart")
    }


def _paths(
    tree: dict[str, Any], layout: dict[int, dict[str, Any]], excluded: set[int]
) -> dict[int, int]:
    """실제 클래스·전직 시작점에서 동적 노드까지 너비 우선으로 경로를 정한다."""
    nodes = _passives(tree)
    queue = deque(n["id"] for n in tree["nodes"] if n["id"] not in nodes)
    parents: dict[int, int] = {}
    while queue:
        parent = queue.popleft()
        for child in sorted(layout.get(parent, {}).get("linked", [])):
            if child not in nodes or child in parents or child in excluded:
                continue
            # 무기별 가지를 통해 다른 세트나 공용 패시브를 연결할 수 없다.
            mode = nodes.get(parent, {}).get("allocMode")
            if mode and nodes[child].get("allocMode") != mode:
                continue
            parents[child] = parent
            if nodes[child]["type"] != "Mastery":
                queue.append(child)
    return parents


def _select(
    parents: dict[int, int],
    layout: dict[int, dict[str, Any]],
    nodes: dict[int, dict[str, Any]],
    previous: set[int],
    budget: int,
    ascendancy: int,
    weapon_budget: int,
) -> set[int]:
    # 이전 단계로 이어지는 경로부터 확보하고 남은 포인트로 가까운 노드를 채운다.
    required: set[int] = set()
    for node in previous:
        while node in parents and node not in required:
            required.add(node)
            node = parents[node]
    selected: set[int] = set()
    spent = [0, 0, 0, 0]
    for node in sorted(parents, key=lambda n: n not in required):
        parent = parents[node]
        if parent in nodes and parent not in selected:
            continue
        info = layout[node]
        if not (info.get("isFreeAllocate") or info.get("isMultipleChoiceOption")):
            if nodes[node].get("ascendancy"):
                if not ascendancy:
                    continue
                ascendancy -= 1
            else:
                # PoE 2는 공용 사용량과 무기 세트별 최대 사용량의 합을 센다.
                mode = nodes[node].get("allocMode", 0)
                spent[mode] += 1
                if spent[0] + max(spent[1:]) > budget or max(spent[1:]) > weapon_budget:
                    spent[mode] -= 1
                    continue
        selected.add(node)
    return selected


def _cap_gems(engine: Engine, level: int, cap: int | None) -> list[dict[str, Any]]:
    """젬의 품질·소켓과 스킬 설정을 유지하고 아직 쓸 수 없는 젬은 꺼 둔다."""
    catalogue = {
        (entry["name"], entry["support"]): entry
        for entry in engine.gems(requirements=True)
        if not entry.get("fromItem") and not entry.get("fromTree")
    }
    changes = []
    for group in engine.get_skills()["groups"]:
        for index, gem in enumerate(group["gems"], 1):
            if gem.get("effectId") or (
                group.get("source") and (engine.game == "poe1" or index == 1)
            ):
                continue
            entry = catalogue.get((gem["name"], gem["support"]))
            if entry is None or not entry["requirements"]:
                raise ToolError(
                    f"Missing gem requirements in group {group['index']}, socket {index}."
                )
            maximum = min(gem["level"], cap or gem["level"])
            tier = 1 if gem["support"] else entry.get("tier", 1)
            eligible = [
                r["level"]
                for r in entry["requirements"]
                if tier <= r["level"] <= maximum and r["character"] <= level
            ]
            target = max(eligible, default=1)
            if target == gem["level"] and (eligible or not gem["enabled"]):
                continue
            engine.patch_gem(
                group["index"],
                index,
                level=target,
                enabled=False if not eligible else None,
            )
            changes.append(
                {
                    "group": group["index"],
                    "index": index,
                    "name": gem["name"],
                    "from": gem["level"],
                    "to": target,
                    "unavailable": not eligible,
                }
            )
    return changes


def _verify(
    final: dict[str, Any],
    actual: dict[str, Any],
    selected: set[int],
    budget: int,
    ascendancy: int,
) -> list[dict[str, Any]]:
    expected = _passives(final)
    current = _passives(actual)
    issues: list[dict[str, Any]] = []
    if actual["treeVersion"] != final["treeVersion"] or current.keys() != selected:
        issues.append(
            {"code": "allocation_mismatch", "ids": sorted(current.keys() ^ selected)}
        )
    assignments = {
        key: mode
        for key, mode in final.get("weaponSets", {}).items()
        if int(key) in selected
    }
    if assignments != actual.get("weaponSets", {}):
        issues.append({"code": "weapon_set_mismatch", "expected": assignments})
    # 동적 노드, 숙련 선택, 능력치 및 무기 세트까지 같은 배정인지 확인한다.
    fields = (
        "type",
        "name",
        "selectedEffect",
        "variantEffect",
        "allocMode",
        "ascendancy",
    )
    changed = [
        i
        for i in selected & current.keys()
        if any(expected[i].get(k) != current[i].get(k) for k in fields)
    ]
    if changed:
        issues.append({"code": "passive_choice_changed", "ids": sorted(changed)})
    if actual.get("dormantWeaponSets"):
        issues.append(
            {"code": "inactive_weapon_sets", "assignments": actual["dormantWeaponSets"]}
        )
    points = actual["points"]
    if (
        points["used"] > min(points["available"], budget)
        or points["ascendancyUsed"] > min(points["ascendancyAvailable"], ascendancy)
        or any(
            points.get(f"weaponSet{i}Used", 0) > points.get("weaponSetAvailable", 0)
            for i in (1, 2, 3)
        )
    ):
        issues.append({"code": "point_budget_exceeded", "points": points})
    return issues


def derive_leveling_stage(
    context: Context, arguments: dict[str, Any]
) -> dict[str, Any]:
    """저장 및 재임포트한 배정까지 확인하고, 검증에 실패한 단계는 내보내지 않는다."""
    level = arguments["level"]
    previous = set(arguments.get("previous_passives", []))
    excluded = set(arguments.get("exclude_passives", []))
    ascendancy = arguments.get("ascendancy_budget", 0)
    with _source(context, arguments) as engine:
        final = engine.allocated_tree()
        nodes = _passives(final)
        layout = {n["id"]: n for n in engine.tree_layout(include_dynamic=True)["nodes"]}
        available = engine.set_level(level)["points"]
        budget = min(
            available["available"],
            arguments.get("passive_budget", available["available"]),
        )
        result: dict[str, Any] = {
            "game": engine.game,
            "level": level,
            "passive_budget": budget,
            "ascendancy_budget": ascendancy,
            "verified": False,
            "diff_removed": None,
            "constraints": [],
        }
        issues = result["constraints"]
        if final.get("dormantWeaponSets"):
            issues.append(
                {
                    "code": "inactive_weapon_sets",
                    "assignments": final["dormantWeaponSets"],
                }
            )
        if previous - nodes.keys():
            issues.append(
                {
                    "code": "previous_not_in_final",
                    "ids": sorted(previous - nodes.keys()),
                }
            )
        if previous & excluded:
            issues.append(
                {"code": "previous_excluded", "ids": sorted(previous & excluded)}
            )
        if issues:
            return result
        parents = _paths(final, layout, excluded)
        selected = _select(
            parents,
            layout,
            nodes,
            previous,
            budget,
            ascendancy,
            available.get("weaponSetAvailable", 0),
        )
        if previous - selected:
            issues.append(
                {
                    "code": "previous_unreachable_or_over_budget",
                    "ids": sorted(previous - selected),
                }
            )
            return result
        masteries = {
            i: nodes[i]["selectedEffect"]
            for i in selected
            if "selectedEffect" in nodes[i]
        }
        try:
            applied = engine.set_tree(sorted(selected), mastery_effects=masteries)
        except EngineCommandError as error:
            if error.code != "invalid_tree":
                raise
            issues.append({"code": error.code, "dropped": error.details["dropped"]})
            return result
        changes = _cap_gems(engine, level, arguments.get("gem_level_cap"))
        xml = engine.save_xml()
        summary = engine.load_xml(xml)
        actual = engine.allocated_tree()
        issues.extend(_verify(final, actual, selected, budget, ascendancy))
        current = _passives(actual).keys()
        if not previous <= current <= nodes.keys():
            issues.append(
                {
                    "code": "passive_subset_mismatch",
                    "removed": sorted(previous - current),
                    "outside_final": sorted(current - nodes.keys()),
                }
            )
        if summary["level"] != level:
            issues.append({"code": "level_mismatch", "actual": summary["level"]})
        if issues:
            return result
        diagnostics = engine.diagnostics()
        findings = judge(describe(engine))
        equipment = [
            {"slot": slot["name"], "item": item["name"], "required_level": required}
            for slot in engine.item_slots()
            if (item := slot.get("item"))
            and (required := item.get("requirements", {}).get("level", 0)) > level
        ]
        return {
            **result,
            "verified": True,
            "passives": sorted(current),
            "diff_added": len(current - previous),
            "diff_removed": len(previous - current),
            "unreachable_passives": sorted(nodes.keys() - parents.keys() - excluded),
            "mastery_effects": {str(i): effect for i, effect in masteries.items()},
            "weapon_sets": actual.get("weaponSets", {}),
            "points": actual["points"],
            "gem_changes": changes,
            "equipment_warnings": equipment,
            "displaced": applied["displaced"],
            "requirements": diagnostics["requirements"],
            "warnings": diagnostics["warnings"],
            "unmodelled": diagnostics["unsupported"],
            "validation": [
                {"weight": f.weight, "rule": f.rule, "says": f.message}
                for f in findings
            ],
            "summary": {**summary, "mainSkill": diagnostics["mainSkill"]},
            "xml": xml,
            "code": encode_build(xml),
        }
