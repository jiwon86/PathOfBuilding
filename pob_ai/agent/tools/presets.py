"""PoB 프리셋(Loadout) 및 개별 트리·스킬·장비·설정 세트 조회·전환·관리·일괄 비교 도구."""

from __future__ import annotations

import math
from typing import Any

from pob_ai.engine import blocking_warnings

from ..report import key_stats, rounded
from ..toolbox import Tool, ToolError
from .common import BUILD_PROPERTY, Context, schema

_CORE_COMPARE_STATS = (
    "CombinedDPS",
    "TotalEHP",
    "Life",
    "EnergyShield",
    "Mana",
    "ManaUnreserved",
    "ManaPerSecondCost",
)
_OPTIONAL_COMPARE_STATS = (
    "TotalDPS",
    "FullDPS",
    "IgniteDPS",
    "TotalDotDPS",
    "AverageDamage",
    "LifePerSecondCost",
)
_POE2_EXTRA_STATS = ("Spirit", "SpiritUnreserved")
_START_NODE_TYPES = frozenset({"ClassStart", "AscendClassStart"})


def _resolve_loadout(
    loadouts: list[dict[str, Any]], wanted: str
) -> dict[str, Any]:
    """이름(rawName 또는 색상 코드 제거 name)으로 로드아웃 항목을 찾는다."""
    for entry in loadouts:
        if entry["rawName"] == wanted:
            return entry
    matches = [entry for entry in loadouts if entry["name"] == wanted]
    if len(matches) > 1:
        raw_names = [entry["rawName"] for entry in matches]
        raise ToolError(
            f"compare_presets: multiple loadouts share the name '{wanted}'; pass one of {raw_names}"
        )
    if matches:
        return matches[0]
    available = [entry["name"] for entry in loadouts]
    raise ToolError(
        f"compare_presets: unknown loadout '{wanted}' (available: {available})"
    )


def _gem_signature(gem: dict[str, Any]) -> dict[str, Any]:
    """프리셋 간 젬 레벨·퀄리티·활성·스킬 파트·개수 차이까지 포착하는 정규화 요약."""
    entry: dict[str, Any] = {
        "name": gem["name"],
        "level": gem.get("level"),
        "quality": gem.get("quality"),
        "enabled": gem.get("enabled", True),
    }
    if gem.get("count", 1) != 1:
        entry["count"] = gem["count"]
    if gem.get("skillPart") is not None:
        entry["skillPart"] = gem["skillPart"]
    return entry


def _skill_group_signature(group: dict[str, Any]) -> dict[str, Any]:
    """프리셋 간 스킬 구성 비교를 위한 정규화 요약."""
    entry: dict[str, Any] = {
        "gems": [_gem_signature(gem) for gem in group.get("gems", [])],
        "enabled": group.get("enabled", True),
        "includeInFullDPS": group.get("includeInFullDPS", False),
        "mainActiveSkill": group.get("mainActiveSkill", 1),
    }
    if group.get("source"):
        entry["source"] = group["source"]
    if group.get("slot"):
        entry["slot"] = group["slot"]
    if group.get("label"):
        entry["label"] = group["label"]
    weapon_sets = group.get("weaponSets")
    if isinstance(weapon_sets, dict):
        ws_sig: dict[str, Any] = {}
        if weapon_sets.get("configured"):
            ws_sig["configured"] = list(weapon_sets["configured"])
        if weapon_sets.get("active") is not None:
            ws_sig["active"] = weapon_sets["active"]
        if ws_sig:
            entry["weaponSets"] = ws_sig
    return entry


def _skill_group_key(group: dict[str, Any], index: int) -> str:
    """스킬 그룹을 프리셋 간 대응시키기 위한 안정 키."""
    if group.get("source"):
        return f"source:{group['source']}"
    gems = group.get("gems", [])
    lead = gems[0]["name"] if gems else f"group#{index}"
    slot = group.get("slot")
    label = group.get("label")
    suffix = f"@{slot}" if slot else (f"#{label}" if label else "")
    return f"{lead}{suffix}"


def _item_signature(item: dict[str, Any]) -> dict[str, Any]:
    """장비 이름뿐 아니라 롤({range:...})·변형·룬·성유·옵션 줄 차이까지 담는 스냅샷."""
    raw_lines = [
        line.strip()
        for line in (item.get("raw") or "").splitlines()
        if line.strip() and not line.strip().startswith("Unique ID:")
    ]
    sig: dict[str, Any] = {
        "name": item["name"],
        "mods": [
            *item.get("enchantModifiers", []),
            *item.get("runeModifiers", []),
            *item.get("implicits", []),
            *item.get("explicits", []),
        ],
        "rawLines": raw_lines,
    }
    if item.get("variant"):
        sig["variant"] = item["variant"]
    if item.get("altVariants"):
        sig["altVariants"] = list(item["altVariants"])
    if item.get("runes"):
        sig["runes"] = list(item["runes"])
    if item.get("anoints"):
        sig["anoints"] = list(item["anoints"])
    if item.get("quality"):
        sig["quality"] = item["quality"]
    if item.get("corrupted"):
        sig["corrupted"] = True
    return sig


def _brief_item(item: dict[str, Any] | None) -> dict[str, Any] | None:
    """다른 아이템으로 교체된 슬롯을 간결하게 요약한다."""
    if item is None:
        return None
    brief: dict[str, Any] = {"name": item["name"]}
    for key in ("variant", "altVariants", "runes", "anoints", "quality", "corrupted"):
        if key in item:
            brief[key] = item[key]
    return brief


def _multiset_diff(before: list[str], after: list[str]) -> tuple[list[str], list[str]]:
    """중복 옵션 줄을 고려해 추가·제거된 줄을 순서대로 계산한다."""
    remaining_before = list(before)
    added: list[str] = []
    for line in after:
        if line in remaining_before:
            remaining_before.remove(line)
        else:
            added.append(line)
    return remaining_before, added


def _capture_loadout_snapshot(
    engine: Any, stats_to_ask: list[str], *, include_diffs: bool
) -> dict[str, Any]:
    """현재 활성 프리셋의 핵심 수치 및 비교용 스냅샷을 수집한다."""
    summary = engine.summary()
    evaluation = engine.evaluate(stats_to_ask)
    snapshot: dict[str, Any] = {
        "character": f"{summary['ascendClassName']} ({summary['className']}) level {summary['level']}",
        "points": summary["points"],
        "mainSkill": evaluation["mainSkill"].get("name"),
        "mainSocketGroup": summary.get("mainSocketGroup"),
        "rawStats": dict(evaluation["stats"]),
        "warnings": blocking_warnings(evaluation["warnings"]),
    }
    if include_diffs:
        items: dict[str, dict[str, Any]] = {}
        for slot in engine.item_slots():
            if not slot.get("item"):
                continue
            detail = engine.get_item(slot["name"]).get("item")
            if detail:
                items[slot["name"]] = _item_signature(detail)

        skills_resp = engine.get_skills()
        groups_by_key: dict[str, dict[str, Any]] = {}
        seen_keys: dict[str, int] = {}
        for idx, group in enumerate(skills_resp["groups"], start=1):
            base_key = _skill_group_key(group, idx)
            count = seen_keys.get(base_key, 0) + 1
            seen_keys[base_key] = count
            unique_key = base_key if count == 1 else f"{base_key} ({count})"
            groups_by_key[unique_key] = _skill_group_signature(group)

        nodes = {
            node["id"]: node
            for node in engine.nodes(allocated=True)
            if node.get("type") not in _START_NODE_TYPES
        }
        cfg = engine.get_config()
        snapshot["items"] = items
        snapshot["skills"] = groups_by_key
        snapshot["passives"] = nodes
        snapshot["config"] = dict(cfg["changed"])
        snapshot["customMods"] = (cfg.get("customMods") or "").strip()
    return snapshot


def _compute_delta(
    base_stats: dict[str, Any], target_stats: dict[str, Any], shown_stats: list[str]
) -> dict[str, Any]:
    """기준 프리셋 대비 수치 증감과 변화율(%)을 계산한다."""
    deltas: dict[str, Any] = {}
    for name in shown_stats:
        base_val = base_stats.get(name)
        target_val = target_stats.get(name)
        if not isinstance(base_val, (int, float)) or not isinstance(
            target_val, (int, float)
        ):
            continue
        if not (math.isfinite(base_val) and math.isfinite(target_val)):
            continue
        diff = target_val - base_val
        entry: dict[str, Any] = {"delta": rounded(diff)}
        if base_val != 0:
            entry["pct"] = round((diff / base_val) * 100.0, 1)
        deltas[name] = entry
    return deltas


def _compute_structural_diff(
    base: dict[str, Any], target: dict[str, Any]
) -> dict[str, Any]:
    """기준 프리셋 대비 장비·스킬·패시브·전투 설정 차이를 간결하게 요약한다."""
    diff: dict[str, Any] = {}

    # 1) 장비 슬롯 차이 (다른 장비 교체 + 같은 이름 장비의 롤/변형/룬/옵션 변화)
    base_items: dict[str, dict[str, Any]] = base["items"]
    target_items: dict[str, dict[str, Any]] = target["items"]
    item_changes: dict[str, Any] = {}
    for slot in sorted(set(base_items) | set(target_items)):
        before = base_items.get(slot)
        after = target_items.get(slot)
        if before == after:
            continue
        if before and after and before["name"] == after["name"]:
            change: dict[str, Any] = {"item": after["name"]}
            removed_mods, added_mods = _multiset_diff(before["mods"], after["mods"])
            if removed_mods:
                change["removedMods"] = removed_mods
            if added_mods:
                change["addedMods"] = added_mods
            for key in ("variant", "altVariants", "runes", "anoints", "quality", "corrupted"):
                if before.get(key) != after.get(key):
                    change[key] = {
                        "baseline": before.get(key),
                        "loadout": after.get(key),
                    }
            if len(change) == 1 and before["rawLines"] != after["rawLines"]:
                removed_raw, added_raw = _multiset_diff(
                    before["rawLines"], after["rawLines"]
                )
                if removed_raw:
                    change["removedRawLines"] = removed_raw
                if added_raw:
                    change["addedRawLines"] = added_raw
            item_changes[slot] = change
        else:
            item_changes[slot] = {
                "baseline": _brief_item(before),
                "loadout": _brief_item(after),
            }
    if item_changes:
        diff["items"] = item_changes

    # 2) 스킬 그룹 및 선택 주 스킬 차이
    base_skills: dict[str, Any] = base["skills"]
    target_skills: dict[str, Any] = target["skills"]
    skill_changes: dict[str, Any] = {}
    for key in sorted(set(base_skills) | set(target_skills)):
        if base_skills.get(key) != target_skills.get(key):
            skill_changes[key] = {
                "baseline": base_skills.get(key),
                "loadout": target_skills.get(key),
            }
    if skill_changes:
        diff["skills"] = skill_changes
    if base.get("mainSkill") != target.get("mainSkill") or base.get(
        "mainSocketGroup"
    ) != target.get("mainSocketGroup"):
        diff["mainSkill"] = {
            "baseline": {
                "group": base.get("mainSocketGroup"),
                "skill": base.get("mainSkill"),
            },
            "loadout": {
                "group": target.get("mainSocketGroup"),
                "skill": target.get("mainSkill"),
            },
        }

    # 3) 패시브 노드 차이
    base_nodes: dict[int, dict[str, Any]] = base["passives"]
    target_nodes: dict[int, dict[str, Any]] = target["passives"]
    added_ids = sorted(set(target_nodes) - set(base_nodes))
    removed_ids = sorted(set(base_nodes) - set(target_nodes))
    if added_ids or removed_ids:
        notable_types = {"Keystone", "Notable", "Mastery", "Socket"}
        added_key = [
            target_nodes[nid]["name"]
            for nid in added_ids
            if target_nodes[nid].get("type") in notable_types
            and target_nodes[nid].get("name")
        ]
        removed_key = [
            base_nodes[nid]["name"]
            for nid in removed_ids
            if base_nodes[nid].get("type") in notable_types
            and base_nodes[nid].get("name")
        ]
        passive_diff: dict[str, Any] = {
            "addedCount": len(added_ids),
            "removedCount": len(removed_ids),
        }
        if added_key:
            passive_diff["addedHighlights"] = added_key
        if removed_key:
            passive_diff["removedHighlights"] = removed_key
        diff["passives"] = passive_diff

    # 4) 전투 설정 및 커스텀 모드 차이
    base_cfg: dict[str, Any] = base["config"]
    target_cfg: dict[str, Any] = target["config"]
    cfg_changes: dict[str, Any] = {}
    for key in sorted(set(base_cfg) | set(target_cfg)):
        if base_cfg.get(key) != target_cfg.get(key):
            cfg_changes[key] = {
                "baseline": base_cfg.get(key),
                "loadout": target_cfg.get(key),
            }
    if base.get("customMods") != target.get("customMods"):
        cfg_changes["customMods"] = {
            "baseline": base.get("customMods") or "",
            "loadout": target.get("customMods") or "",
        }
    if cfg_changes:
        diff["config"] = cfg_changes

    return diff


def tools(context: Context) -> list[Tool]:
    def list_presets(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        return {"build": session.name, **session.engine.presets()}

    def select_preset(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        selectors = (
            "loadout",
            "tree_spec_id",
            "skill_set_id",
            "item_set_id",
            "config_set_id",
        )
        if not any(key in arguments for key in selectors):
            raise ToolError(
                "select_preset: give `loadout` or at least one set id"
            )
        before = key_stats(session)
        outcome = session.engine.select_preset(
            loadout=arguments.get("loadout"),
            tree_spec_id=arguments.get("tree_spec_id"),
            skill_set_id=arguments.get("skill_set_id"),
            item_set_id=arguments.get("item_set_id"),
            config_set_id=arguments.get("config_set_id"),
        )
        session.config = dict(session.engine.get_config()["changed"])
        return {
            "build": session.name,
            "summary": outcome["summary"],
            "presets": outcome["presets"],
            "displaced": outcome.get("displaced", []),
            "before": before,
            "after": key_stats(session),
        }

    def manage_presets(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        outcome = session.engine.manage_preset(
            scope=arguments["scope"],
            action=arguments["action"],
            name=arguments.get("name"),
            target_id=arguments.get("target_id"),
            target_loadout=arguments.get("target_loadout"),
            keep_class=arguments.get("keep_class", True),
            activate=arguments.get("activate", True),
        )
        session.config = dict(session.engine.get_config()["changed"])
        return {
            "build": session.name,
            "summary": outcome["summary"],
            "presets": outcome["presets"],
            "stats": key_stats(session),
        }

    def compare_presets(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        engine = session.engine
        initial = engine.presets()
        available: list[dict[str, Any]] = initial["loadouts"]
        if not available:
            return {
                "build": session.name,
                "baseline": None,
                "loadouts": [],
                "note": "This build has no named loadouts; create or duplicate one with manage_presets.",
            }

        requested_names = arguments.get("loadouts")
        if requested_names is not None:
            selected: list[dict[str, Any]] = []
            seen_raw: set[str] = set()
            for name in requested_names:
                resolved = _resolve_loadout(available, name)
                if resolved["rawName"] not in seen_raw:
                    seen_raw.add(resolved["rawName"])
                    selected.append(resolved)
        else:
            selected = list(available)

        baseline_arg = arguments.get("baseline")
        if baseline_arg is not None:
            baseline_entry = _resolve_loadout(available, baseline_arg)
            if all(e["rawName"] != baseline_entry["rawName"] for e in selected):
                selected.insert(0, baseline_entry)
        else:
            active_raw = initial.get("activeLoadoutRaw")
            baseline_entry = next(
                (e for e in selected if e["rawName"] == active_raw),
                selected[0],
            )

        explicit_stats = arguments.get("stats")
        is_poe2 = engine.game == "poe2"
        if explicit_stats is not None:
            asked = list(dict.fromkeys(explicit_stats))
        else:
            asked = list(_CORE_COMPARE_STATS)
            if is_poe2:
                asked.extend(_POE2_EXTRA_STATS)
            asked.extend(_OPTIONAL_COMPARE_STATS)

        include_diffs = bool(arguments.get("include_diffs", True))
        # 원본 엔진 revision·장비 탈착 부작용을 원천 차단하기 위해 독립 임시 엔진에서 비교한다.
        snapshot_xml = engine.save_xml()
        snapshots: dict[str, dict[str, Any]] = {}
        with context.sessions.temporary_engine(engine.game) as sandbox:
            sandbox.load_xml(snapshot_xml, session.name)
            for entry in selected:
                sandbox.select_preset(loadout=entry["rawName"])
                snapshots[entry["rawName"]] = _capture_loadout_snapshot(
                    sandbox, asked, include_diffs=include_diffs
                )

        if explicit_stats is not None:
            shown_stats = asked
        else:
            core = list(_CORE_COMPARE_STATS) + (list(_POE2_EXTRA_STATS) if is_poe2 else [])
            optional_present = [
                stat
                for stat in _OPTIONAL_COMPARE_STATS
                if any(snap["rawStats"].get(stat) for snap in snapshots.values())
            ]
            shown_stats = [*core, *optional_present]

        base_snap = snapshots[baseline_entry["rawName"]]
        rows: list[dict[str, Any]] = []
        for entry in selected:
            snap = snapshots[entry["rawName"]]
            is_base = entry["rawName"] == baseline_entry["rawName"]
            row: dict[str, Any] = {
                "name": entry["name"],
                "isBaseline": is_base,
                "character": snap["character"],
                "mainSkill": snap["mainSkill"],
                "stats": {
                    stat: rounded(snap["rawStats"][stat])
                    for stat in shown_stats
                    if stat in snap["rawStats"]
                },
                "warnings": snap["warnings"],
            }
            if not is_base:
                row["deltaFromBaseline"] = _compute_delta(
                    base_snap["rawStats"], snap["rawStats"], shown_stats
                )
                if include_diffs:
                    row["diffFromBaseline"] = _compute_structural_diff(base_snap, snap)
            rows.append(row)

        return {
            "build": session.name,
            "baseline": baseline_entry["name"],
            "activeLoadout": initial.get("activeLoadout"),
            "loadouts": rows,
        }

    return [
        Tool(
            name="list_presets",
            description=(
                "List the build's loadouts and individual tree specs, skill sets, item sets and "
                "config sets, showing which are active."
            ),
            input_schema=schema({"build": BUILD_PROPERTY}),
            handler=list_presets,
            read_only=True,
        ),
        Tool(
            name="select_preset",
            description=(
                "Switch the active loadout or individual tree/skill/item/config set IDs, and "
                "report key stats before and after."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "loadout": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Loadout name or rawName from list_presets.",
                    },
                    "tree_spec_id": {"type": "integer", "minimum": 1},
                    "skill_set_id": {"type": "integer", "minimum": 1},
                    "item_set_id": {"type": "integer", "minimum": 1},
                    "config_set_id": {"type": "integer", "minimum": 1},
                }
            ),
            handler=select_preset,
        ),
        Tool(
            name="manage_presets",
            description=(
                "Create, duplicate, rename or delete a full loadout or an individual tree, skill, "
                "item or config set."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "scope": {
                        "type": "string",
                        "enum": ["loadout", "tree", "skill", "item", "config"],
                    },
                    "action": {
                        "type": "string",
                        "enum": ["create", "duplicate", "rename", "delete"],
                    },
                    "name": {
                        "type": "string",
                        "minLength": 1,
                        "description": "New name (required for create, duplicate, rename).",
                    },
                    "target_id": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Target set ID for tree/skill/item/config actions.",
                    },
                    "target_loadout": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Target loadout name for duplicate/rename/delete.",
                    },
                    "keep_class": {
                        "type": "boolean",
                        "description": "Keep current class/ascendancy on create (default true).",
                    },
                    "activate": {
                        "type": "boolean",
                        "description": "Switch to created/duplicated preset (default true).",
                    },
                },
                required=["scope", "action"],
            ),
            handler=manage_presets,
        ),
        Tool(
            name="compare_presets",
            description=(
                "Compare multiple loadouts of the same build in one call inside an isolated "
                "engine copy: side-by-side stats, deltas against a baseline loadout, and "
                "item/skill/passive/config diffs without mutating the active build."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "loadouts": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "minItems": 1,
                        "description": "Loadout names to compare. Default: all loadouts.",
                    },
                    "baseline": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Baseline loadout name. Default: active or first loadout.",
                    },
                    "stats": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "minItems": 1,
                        "description": "Stats to compare. Default: core offence, defence, upkeep.",
                    },
                    "include_diffs": {
                        "type": "boolean",
                        "description": "Include item/skill/passive/config diffs (default true).",
                    },
                }
            ),
            handler=compare_presets,
            read_only=True,
        ),
    ]
