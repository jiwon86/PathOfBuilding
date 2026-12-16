"""Compare local PoE 2 client gems and a provenance-matched PoB bundle."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from math import floor, isclose, isfinite
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any
import unicodedata

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.web.db_diff import diff_entity, entry_direction
from pob_ai.engine.client import default_poe2_repo_root
from pob_ai.games import GameId, detect_game_from_checkout
from pob_ai.scripts.ggpk_runtime import (
    DEFAULT_RUNTIME_DIR,
    GgpkRuntimeError,
    atomic_write as _write_atomic,
    discover_client_archive,
    ensure_extractor_runtime,
    ensure_schema_file,
    json_bytes,
    read_json_with_digest as _read_json,
    write_json,
)

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "pob_ai" / "out"
EXTRACTOR = Path(__file__).with_name("ggpk_gems_extract.mjs")
CLIENT_VERSION = "1.0.0"
# 검증에 사용한 1.0.0 최초 설치본의 젬 데이터 해시다.
CLIENT_GEM_SHA256_1_0 = (
    "40065ebdd60eb9fc4a8ea9dc168736ca6a98ef6fbcf787e355ad8e7f484e66b5"
)
BASELINE_DIR = OUT / "poe2-gems-baseline-v0.24.0" / "db" / "poe2"
OVERLAY_PATH = ROOT / "pob_ai/web/data/db_history/poe2/client_gems_1_0.json.gz"
NEW_GEMS_PATH = OVERLAY_PATH.with_name("client_new_gems_1_0.json.gz")
RELEASE_ADDITIONS = Path(__file__).with_name("poe2_1_0_added_gems_evidence.json")
RELEASE_SNAPSHOT = "poe2-0.24.0-1_0"
# The native tables have no patch-number field. Pin the reviewed release inputs so
# a later installed client cannot silently overwrite a historical 1.0 catalogue.
RELEASE_GEM_TABLES_SHA256 = (
    "868bdb2721258b3fc3f258bee216b36fc9c58003e571de0d0c0ca9ce29497693"
)
KOREAN_PACK = ROOT / "pob_ai/web/data/i18n/poe2-ko.json.gz"
GEM_CLASS = {True: {"Support Skill Gem"}, False: {"Active Skill Gem", "Meta Skill Gem"}}
FIELDS = frozenset(
    {
        "reqLevel",
        "reqStr",
        "reqDex",
        "reqInt",
        "cost",
        "reservation",
        "costMultiplier",
        "reservationMultiplier",
        "additionalReservation",
        "damageEffectiveness",
        "attackDamagePct",
        "attackSpeedPct",
        "critChance",
        "cooldown",
        "castTime",
        "storedUses",
    }
)
RESOURCE = re.compile(r"(\d+(?:\.\d+)?)(%)? (Mana|Life|Spirit|Rage)")
SPELL_HIT = re.compile(
    r"Deals (\d+) to (\d+) (Lightning|Cold|Fire|Physical|Chaos) Damage"
)
SPELL_HIT_STAT = re.compile(
    r"spell_(?:minimum|maximum)_base_(?:lightning|cold|fire|physical|chaos)_damage"
)
TOTAL_CAST_TIME = re.compile(r"\+\d+(?:\.\d+)? seconds? to Total Cast Time")
LUA_STRING = r'"((?:[^"\\]|\\["\\nt])*?)"'
LUA_GEM = re.compile(r"^\t\[" + LUA_STRING + r"\] = \{\n(.*?)^\t\},?$", re.M | re.S)
LUA_EFFECT = re.compile(r"^skills\[" + LUA_STRING + r"\] = \{\n(.*?)^\}$", re.M | re.S)
LUA_PRIMARY = re.compile(
    r"^\tstatSets = \{\n\t\t\[1\] = \{\n(.*?)^\t\t\},?$", re.M | re.S
)
LUA_CONSTANTS = re.compile(r"^\t{3}constantStats = \{\n(.*?)^\t{3}\},$", re.M | re.S)
LUA_NUMBER = r"-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
LUA_CONSTANT = re.compile(
    r"^\t{4}\{ " + LUA_STRING + r", (" + LUA_NUMBER + r") \},$", re.M
)
# Directions are assigned only where the raw stat's effect is established.
POSITIVE_STATS = {
    "arc_damage_+%_final_from_infusion_consumption",
    "support_controlled_destruction_spell_damage_+%_final",
    "armour_break_for_%_of_poison_damage_over_poison_duration",
    "support_cooldown_reduction_cooldown_recovery_+%",
    "movement_speed_+%_final_while_performing_action",
    "support_combo_finisher_damage_+%_final",
    "support_rage_attack_speed_+%_while_not_at_maximum_rage",
    "chaos_damage_%_dealt_as_armour_break",
}
NEGATIVE_STATS = {
    "support_combo_finisher_required_number_of_combo_stacks",
    "twister_hit_interval_ms",
}


@dataclass(frozen=True)
class PobIdentity:
    name: str
    support: bool
    game_id: str
    effect_id: str


def _lua_text(literal: str) -> str:
    return json.loads('"' + literal + '"')


def _lua_member(source: str, name: str) -> str | None:
    match = re.search(rf"^\t{{2}}{name} = " + LUA_STRING + r",$", source, re.M)
    return _lua_text(match[1]) if match else None


def parse_pob_identities(source: str) -> list[PobIdentity]:
    """Read identity fields from generated Gems.lua without executing it."""
    by_lua_key: dict[str, PobIdentity] = {}
    for match in LUA_GEM.finditer(source):
        key, block = _lua_text(match[1]), match[2]
        name = _lua_member(block, "name")
        kind = _lua_member(block, "gemType")
        native = _lua_member(block, "gameId")
        effect = _lua_member(block, "grantedEffectId")
        # The final occurrence of a Lua table key determines its value.
        if name and kind and native and effect:
            by_lua_key[key] = PobIdentity(name, kind == "Support", native, effect)
        else:
            by_lua_key.pop(key, None)
    if not by_lua_key:
        raise ValueError("could not read any native gem identities from Gems.lua")
    return list(by_lua_key.values())


def parse_pob_constants(source: str) -> dict[str, dict[str, int | float]]:
    """Read direct constants of the primary stat set in generated Skills Lua."""
    values = {}
    for effect in LUA_EFFECT.finditer(source):
        primary = LUA_PRIMARY.search(effect[2])
        constants = LUA_CONSTANTS.search(primary[1]) if primary else None
        key = _lua_text(effect[1])
        if constants is None:
            values[key] = {}
            continue
        rows = [
            (_lua_text(row[1]), float(row[2]))
            for row in LUA_CONSTANT.finditer(constants[1])
        ]
        counts = Counter(stat for stat, _ in rows)
        values[key] = {stat: value for stat, value in rows if counts[stat] == 1}
    return values


LUA_ALT_QUALITY = re.compile(r"^\taltQualityStats = \{\n(.*?)^\t\},?$", re.M | re.S)
LUA_ALT_ROW = re.compile(
    r"^\t\t\{ " + LUA_STRING + r", (" + LUA_NUMBER + r"), \{([\d, ]*)\} \},$", re.M
)


@dataclass(frozen=True)
class PobAltQuality:
    coefficient: Decimal
    stat_sets: tuple[int, ...]


def parse_pob_alt_quality(source: str) -> dict[str, dict[str, PobAltQuality]]:
    """생성된 Lua에서 추가 퀄리티 계수와 0부터 시작하는 스탯 세트 번호를 읽는다."""
    effects = {}
    for effect in LUA_EFFECT.finditer(source):
        block = LUA_ALT_QUALITY.search(effect[2])
        rows = list(LUA_ALT_ROW.finditer(block[1])) if block else []
        keys = Counter(_lua_text(row[1]) for row in rows)
        effects[_lua_text(effect[1])] = {
            _lua_text(row[1]): PobAltQuality(
                Decimal(row[2]),
                tuple(sorted(int(v) for v in re.findall(r"\d+", row[3]))),
            )
            for row in rows
            if keys[_lua_text(row[1])] == 1
        }
    return effects


def _client_alt_quality(effect: dict) -> dict[str, PobAltQuality]:
    # PoB 추출기와 같은 DAT 행만 비교한다. 여러 행이면 첫 행을 임의로 택하지 않는다.
    rows = [row for row in effect.get("qualityStats", []) if row.get("altStats")]
    if len(rows) != 1:
        return {}
    row = rows[0]
    indexes = row.get("altApplyToStatSets")
    if not isinstance(indexes, list) or any(
        type(v) is not int or v < 0 for v in indexes
    ):
        return {}
    scope = tuple(sorted(indexes))
    if len(set(scope)) != len(scope):
        return {}
    stats = row["altStats"]
    keys = Counter(stat.get("statId") for stat in stats)
    return {
        stat["statId"]: PobAltQuality(Decimal(stat["valuePermille"]) / 1000, scope)
        for stat in stats
        if isinstance(stat.get("statId"), str)
        and keys[stat["statId"]] == 1
        and type(stat.get("valuePermille")) is int
    }


def _alt_quality_changes(
    old: dict[str, PobAltQuality], effect: dict
) -> tuple[list[dict], int, int]:
    client = _client_alt_quality(effect)
    changes = []
    compared = ambiguous = 0
    for stat in sorted(old.keys() & client.keys()):
        before, after = old[stat], client[stat]
        if before.stat_sets != after.stat_sets:
            ambiguous += 1
            continue
        compared += 1
        if before.coefficient == after.coefficient:
            continue
        a, b = before.coefficient, after.coefficient
        # PoB의 Skills 추출기는 AltStatValues를 1000으로 나누고 실제 스탯은
        # CalcTools에서 20을 곱한 후 0 방향으로 절삭한다.
        changes.append(
            {
                "field": "altQuality." + stat,
                "kind": "modified",
                "before": float(a),
                "after": float(b),
                "numericDelta": float(b - a),
                "direction": "adjusted",
                "coefficientUnit": "nativePerQualityPercent",
                "statSetIndices": list(before.stat_sets),
                "atQuality20": {"before": int(a * 20), "after": int(b * 20)},
            }
        )
    return changes, compared, ambiguous


def _number(value: Any) -> bool:
    return type(value) in (int, float) and isfinite(value)


def _rows_by_level(rows: list[dict]) -> dict[int, dict]:
    valid = [
        row
        for row in rows
        if isinstance(row, dict) and type(row.get("level")) is int and row["level"] > 0
    ]
    counts = Counter(row["level"] for row in valid)
    return {row["level"]: row for row in valid if counts[row["level"]] == 1}


def _paired_value(field: str, before: Any, after: Any) -> tuple[Any, Any] | None:
    if field in ("cost", "reservation"):
        if not isinstance(before, str) or not isinstance(after, str):
            return None
        old, new = RESOURCE.fullmatch(before), RESOURCE.fullmatch(after)
        if not old or not new or old.groups()[1:] != new.groups()[1:]:
            return None
        return before, before if float(old[1]) == float(new[1]) else after
    if _number(before) and _number(after):
        return before, before if isclose(
            before, after, rel_tol=1e-7, abs_tol=1e-7
        ) else after
    return None


def _primary_constants(effect: dict) -> dict[str, int | float]:
    sets = [s for s in effect.get("statSets", []) if s.get("role") == "primary"]
    if len(sets) != 1:
        return {}
    rows = [
        (row["statId"], row["value"])
        for row in sets[0].get("constantStats", [])
        if isinstance(row.get("statId"), str) and _number(row.get("value"))
    ]
    counts = Counter(key for key, _ in rows)
    return {key: value for key, value in rows if counts[key] == 1}


def _spell_damage_bounds(before: dict, after: dict) -> dict[str, tuple[int, int]]:
    """Pair simple PoB primary hit ranges with the same native resolved stat IDs."""
    primary = [s for s in after.get("statSets", []) if s.get("role") == "primary"]
    if len(primary) != 1:
        return {}
    resolved = defaultdict(list)
    for row in primary[0].get("resolvedStats", []):
        if type(row.get("value")) is int:
            resolved[row["statId"]].append(row["value"])
    rendered = defaultdict(list)
    for line in before.get("primaryStats", []):
        match = SPELL_HIT.fullmatch(line)
        if match:
            rendered[match[3].lower()].append((int(match[1]), int(match[2])))
    values = {}
    for damage_type, ranges in rendered.items():
        low_key = f"spell_minimum_base_{damage_type}_damage"
        high_key = f"spell_maximum_base_{damage_type}_damage"
        lows, highs = resolved[low_key], resolved[high_key]
        if len(ranges) == len(lows) == len(highs) == 1 and 0 <= lows[0] <= highs[0]:
            low, high = ranges[0]
            values[low_key] = (low, lows[0])
            values[high_key] = (high, highs[0])
    return values


def _effect_fields(
    detail: dict,
    effect: dict,
    constants: dict[str, int | float],
    *,
    known_effect: bool,
) -> tuple[dict, dict, dict]:
    old_rows = _rows_by_level(detail["levelTable"])
    new_rows = _rows_by_level(effect.get("levels", []))
    shared = old_rows.keys() & new_rows.keys()
    if not shared:
        return {}, {}, {}
    # Compare the endpoints and standard level 20 at the same numeric level.
    levels = shared & {1, 20, detail.get("defaultLevel"), max(old_rows), max(new_rows)}
    old_fields, new_fields, timing = {}, {}, {}
    for level in sorted(levels):
        before, new_row = old_rows[level], new_rows[level]
        after = new_row.get("fields", {})
        if "reqLevel" not in after and _number(new_row.get("reqLevel")):
            after = {**after, "reqLevel": new_row["reqLevel"]}
        tooltip = (detail.get("levelTooltips") or {}).get(str(level), {})
        stored_uses = (tooltip.get("properties") or {}).get("storedUses")
        if _number(stored_uses) and "storedUses" not in before:
            before = {**before, "storedUses": stored_uses}
        for field in sorted(FIELDS & before.keys() & after.keys()):
            paired = _paired_value(field, before[field], after[field])
            if paired is not None:
                path = f"levels.{level}.{field}"
                old_fields[path], new_fields[path] = paired
                added_time = after.get("addedAttackTime")
                if field == "attackSpeedPct" and _number(added_time) and added_time > 0:
                    timing[path] = {"addedAttackTimeSeconds": added_time}
                elif field == "castTime" and any(
                    TOTAL_CAST_TIME.fullmatch(line)
                    for line in before.get("primaryStats", [])
                ):
                    timing[path] = {
                        "scope": "baseCastTime",
                        "priorTotalCastTimeModifier": True,
                    }
        if known_effect and not detail["support"]:
            for stat, paired in _spell_damage_bounds(before, new_rows[level]).items():
                path = f"levels.{level}.stat.{stat}"
                old_fields[path], new_fields[path] = paired
    native = _primary_constants(effect)
    for statistic in sorted(constants.keys() & native.keys()):
        # Constants are attached to the effect, independently of gem level.
        paired = _paired_value("", constants[statistic], native[statistic])
        if paired is not None:
            path = f"native.primary.stat.{statistic}"
            old_fields[path], new_fields[path] = paired
    return old_fields, new_fields, timing


def compare_gems(
    client: dict,
    details: dict[str, dict],
    identities: list[PobIdentity],
    baseline_meta: dict,
    *,
    offered: set[str] | None = None,
    pob_constants: dict[str, dict[str, int | float]] | None = None,
    pob_alt_quality: dict[str, dict[str, PobAltQuality]] | None = None,
) -> dict:
    """Compare one-to-one, retaining reasons why other rows were skipped."""
    if client.get("schemaVersion") != 1 or client.get("game") != "poe2":
        raise ValueError("unsupported PoE 2 client extraction schema")
    if baseline_meta.get("game") != "poe2":
        raise ValueError("PoE 2 baseline manifest required")
    if not re.fullmatch(r"0_5(?:_\d+)*", str(baseline_meta.get("treeVersion"))):
        raise ValueError("baseline must be a PoE 2 0.5-era export (treeVersion 0_5)")
    if not baseline_meta.get("sourceRevision"):
        raise ValueError("baseline manifest is missing its PoB source revision")

    baseline = {
        key: detail
        for key, detail in details.items()
        if (offered is None or key in offered)
        and not detail.get("fromItem")
        and not detail.get("fromTree")
    }
    labels = {
        key: (detail["name"], detail["support"]) for key, detail in baseline.items()
    }
    name_counts = Counter(labels.values())
    identities_by_name = defaultdict(list)
    for item in identities:
        identities_by_name[(item.name, item.support)].append(item)
    old_ids = {
        key: identities_by_name[label][0]
        for key, label in labels.items()
        if len(identities_by_name[label]) == 1 and name_counts[label] == 1
    }
    native_counts = Counter(item.game_id for item in old_ids.values())

    new_gems = client.get("gems")
    if not isinstance(new_gems, list) or not new_gems:
        raise ValueError("client export contains no gem rows")
    by_id, by_name = defaultdict(list), defaultdict(list)
    for i, gem in enumerate(new_gems):
        native, name, support = gem.get("gameId"), gem.get("name"), gem.get("isSupport")
        if (
            isinstance(native, str)
            and native
            and isinstance(name, str)
            and type(support) is bool
        ):
            by_id[native].append(i)
            by_name[(name, support)].append(i)

    matches, entries, normalized, misses = [], [], {}, []
    used: set[int] = set()
    path_counts = Counter()
    quality_coverage = Counter()
    for key in sorted(baseline):
        name, support = labels[key]
        identity = old_ids.get(key)
        candidates = by_id[identity.game_id] if identity else by_name[(name, support)]
        reason = "knownNativeIdNotInClientExtract" if identity else "notInClientExtract"
        if (
            len(candidates) > 1
            or name_counts[(name, support)] > 1
            or (identity and native_counts[identity.game_id] > 1)
        ):
            reason = "ambiguousIdentity"
        elif not identity and len(identities_by_name[(name, support)]) > 1:
            reason = "ambiguousPobIdentity"
        elif len(candidates) == 1:
            index = candidates[0]
            gem = new_gems[index]
            native = gem["gameId"]
            if gem["isSupport"] != support:
                reason = "gemKindConflict"
            elif not identity and native in native_counts:
                reason = "knownNativeIdReservedForAnotherGem"
            elif len(by_id[native]) != 1 or index in used:
                reason = "ambiguousIdentity"
            else:
                used.add(index)
                match = {
                    "pobId": key,
                    "name": name,
                    "clientName": gem["name"],
                    "support": support,
                    "gameId": native,
                    "match": "gameId" if identity else "exactName",
                    "comparisonStatus": "noComparableFields",
                }
                primary = [
                    e for e in gem.get("effects", []) if e.get("role") == "primary"
                ]
                if len(primary) != 1:
                    match["comparisonStatus"] = "ambiguousPrimaryEffect"
                elif identity and identity.effect_id != primary[0].get("effectId"):
                    match["comparisonStatus"] = "primaryEffectChanged"
                else:
                    constants = (
                        (pob_constants or {}).get(identity.effect_id, {})
                        if identity
                        else {}
                    )
                    before, after, timing = _effect_fields(
                        baseline[key],
                        primary[0],
                        constants,
                        known_effect=identity is not None,
                    )
                    quality_changes, quality_compared, scopes = _alt_quality_changes(
                        (pob_alt_quality or {}).get(identity.effect_id, {})
                        if identity
                        else {},
                        primary[0],
                    )
                    quality_coverage["comparedStats"] += quality_compared
                    quality_coverage["scopeMismatchStats"] += scopes
                    quality_coverage["changedStats"] += len(quality_changes)
                    quality_coverage["changedGems"] += bool(quality_changes)
                    if before or quality_compared:
                        match["comparisonStatus"] = "compared"
                        match["fieldCount"] = len(before) + quality_compared
                        path_counts.update(before.keys())
                        normalized[key] = {"name": name, "fields": after, "lines": {}}
                        changes = diff_entity(
                            {"fields": before},
                            normalized[key],
                            field_paths=frozenset(before),
                            line_paths=frozenset(),
                        )
                        for change in changes:
                            stat_id = change["field"].partition(".stat.")[2]
                            if stat_id in POSITIVE_STATS or SPELL_HIT_STAT.fullmatch(
                                stat_id
                            ):
                                change["direction"] = (
                                    "buff"
                                    if change["after"] > change["before"]
                                    else "nerf"
                                )
                            elif stat_id in NEGATIVE_STATS:
                                change["direction"] = (
                                    "buff"
                                    if change["after"] < change["before"]
                                    else "nerf"
                                )
                            elif change["field"].endswith(".storedUses"):
                                change["direction"] = (
                                    "buff"
                                    if change["after"] > change["before"]
                                    else "nerf"
                                )
                            elif change["field"] in timing:
                                # The base multiplier or time does not express total timing.
                                change["direction"] = "adjusted"
                                change.update(timing[change["field"]])
                        changes.extend(quality_changes)
                        if changes:
                            entries.append(
                                {
                                    "category": "gems",
                                    "id": key,
                                    "gameId": native,
                                    "name": name,
                                    "support": support,
                                    "scope": "observedFields",
                                    "direction": entry_direction(changes),
                                    "changes": changes,
                                }
                            )
                matches.append(match)
                continue
        misses.append(
            {
                "pobId": key,
                "name": name,
                "support": support,
                "reason": reason,
                "gameId": identity.game_id if identity else None,
            }
        )

    return {
        "matches": matches,
        "entries": entries,
        "gems": normalized,
        "unmatchedBaseline": misses,
        "unmatchedClient": [
            {
                key: gem.get(key)
                for key in ("gameId", "name", "isSupport", "availability")
            }
            for i, gem in enumerate(new_gems)
            if i not in used
        ],
        "coverage": {
            "baselineGemCount": len(baseline),
            "clientGemRows": len(new_gems),
            "matched": len(matches),
            "baselineMatchPct": round(100 * len(matches) / len(baseline), 2)
            if baseline
            else 0,
            "clientMatchPct": round(100 * len(matches) / len(new_gems), 2),
            "matchMethods": dict(Counter(row["match"] for row in matches)),
            "comparisonStatuses": dict(
                Counter(row["comparisonStatus"] for row in matches)
            ),
            "directions": dict(Counter(row["direction"] for row in entries)),
            "fieldObservations": dict(sorted(path_counts.items())),
            "altQuality": dict(quality_coverage),
        },
    }


def _git_blob(repo: Path, revision: str, path: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
        raise ValueError("baseline sourceRevision must be a full Git commit hash")
    return subprocess.run(
        ["git", "-C", str(repo), "show", f"{revision}:{path}"],
        check=True,
        capture_output=True,
        timeout=120,
    ).stdout.replace(b"\r\n", b"\n")


def attach_patch_evidence(result: dict, evidence: dict) -> None:
    """Attach explicitly documented acquisition changes with exact inventory anchors."""
    source = evidence.get("sourceUrl")
    if not isinstance(source, str) or not source.startswith("https://"):
        raise ValueError("patch evidence requires its original HTTPS source URL")
    match_by_client = defaultdict(list)
    old_by_name, new_by_name = defaultdict(list), defaultdict(list)
    for match in result["matches"]:
        support = match["support"]
        old_by_name[(match["name"], support)].append(match)
        new_by_name[(match["clientName"], support)].append(match)
        match_by_client[match["gameId"]].append(match)
    for row in result["unmatchedBaseline"]:
        old_by_name[(row["name"], row["support"])].append(row)
    for row in result["unmatchedClient"]:
        new_by_name[(row["name"], row["isSupport"])].append(row)
    availability = []
    for item in evidence.get("availability", []):
        status = item["status"]
        if status not in {"added", "deleted", "converted", "unobtainable"}:
            raise ValueError(f"unknown acquisition status: {status}")
        name, support = item["name"], item["support"]
        if not isinstance(name, str) or type(support) is not bool:
            raise ValueError("patch evidence requires an exact name and gem kind")
        rows = (new_by_name if status == "added" else old_by_name)[(name, support)]
        if item.get("gameId"):
            rows = [row for row in rows if row.get("gameId") == item["gameId"]]
        row = rows[0] if len(rows) == 1 else {}
        native = row.get("gameId")
        if status == "added" and (
            old_by_name[(name, support)] or match_by_client[native]
        ):
            row = {}
        availability.append(
            {
                "name": name,
                "support": support,
                "status": status,
                "gameId": row.get("gameId"),
                "pobId": row.get("pobId"),
                "inventoryAnchor": bool(row.get("gameId") or row.get("pobId")),
                "sourceUrl": source,
            }
        )
    result["patchEvidence"] = {
        "sourceUrl": source,
        "corroboratingUrl": evidence.get("corroboratingUrl"),
        "supplementalReferences": evidence.get("supplementalReferences", []),
        "representativeNames": evidence.get("representativeNames", []),
        "availability": availability,
    }
    if evidence.get("namedBalanceSectionsComplete") is True and evidence.get(
        "documentedNames"
    ):
        punctuation = str.maketrans({"’": "'", "‘": "'", "–": "-", "‑": "-"})

        def exact_note_name(name: str) -> str:
            normalized = (
                unicodedata.normalize("NFKC", name).translate(punctuation).casefold()
            )
            return " ".join(normalized.replace("-", " ").split())

        documented = {exact_note_name(name) for name in evidence["documentedNames"]}
        client_names = {
            match["pobId"]: match["clientName"] for match in result["matches"]
        }
        published = {exact_note_name(row["name"]) for row in availability}
        named = documented | published
        result["patchEvidence"]["namedSections"] = {
            "comparedNames": len(documented),
            "scope": "reviewed skill and support balance names plus verified cross-references",
            "unlistedNerfCandidates": [
                {"id": row["id"], "name": row["name"], "gameId": row["gameId"]}
                for row in result["entries"]
                if any(change["direction"] == "nerf" for change in row["changes"])
                and exact_note_name(row["name"]) not in named
                and exact_note_name(client_names[row["id"]]) not in named
            ],
        }


def _display_change(change: dict) -> str:
    path = change["field"]
    if path.startswith("altQuality."):
        display = _alt_quality_display(change)
        return f"{display['field']} {display['before']} → {display['after']}"
    field = path.rsplit(".", 1)[-1]
    label, unit = {
        "attackDamagePct": ("공격 피해 배율", "%"),
        "attackSpeedPct": ("기본 공격 속도 배율", "%"),
        "castTime": ("기본 시전 시간", "초"),
        "cooldown": ("재사용 대기시간", "초"),
        "storedUses": ("저장 사용 횟수", "회"),
        "costMultiplier": ("소모 배율", "%"),
        "critChance": ("기본 치명타 확률", "%"),
        "support_controlled_destruction_spell_damage_+%_final": (
            "적중 주문 피해 증폭",
            "%",
        ),
        "armour_break_for_%_of_poison_damage_over_poison_duration": (
            "중독 피해 대비 방어구 파괴",
            "%",
        ),
        "support_rage_attack_speed_+%_while_not_at_maximum_rage": (
            "격노 최대치 미만 공격 속도 증가",
            "%",
        ),
        "arc_damage_+%_final_from_infusion_consumption": (
            "번개 주입 소비 피해 증폭",
            "%",
        ),
        "twister_hit_interval_ms": ("적중 간격", "ms"),
    }.get(field, (field, ""))
    if SPELL_HIT_STAT.fullmatch(field):
        _, bound, _, damage_type, _ = field.split("_")
        element = {
            "lightning": "번개",
            "cold": "냉기",
            "fire": "화염",
            "physical": "물리",
            "chaos": "카오스",
        }
        label = f"{element[damage_type]} 기본 적중 피해 {'최소' if bound == 'minimum' else '최대'}"
    level = re.match(r"levels\.(\d+)\.", path)
    prefix = f"{level[1]}레벨 " if level else ""

    def show(value: Any) -> str:
        return f"{value:g}{unit}" if type(value) is float else f"{value}{unit}"

    return f"{prefix}{label} {show(change['before'])} → {show(change['after'])}"


def _report(result: dict) -> str:
    coverage = result["coverage"]
    meta = result["provenance"]["baseline"]
    target = result["provenance"]["clientVersion"]
    directions = coverage["directions"]
    compared = coverage["comparisonStatuses"].get("compared", 0)
    lines = [
        "# PoE 2 젬 수치 비교",
        "",
        f"기준 PoB {meta['pobVersion']} · 트리 {meta['treeVersion']} · {meta['sourceRevision']}",
        f"대상 PoE 2 이력 {target} · 관측 출처 로컬 클라이언트",
        "",
        f"- 기준 젬 {coverage['baselineGemCount']:,}개 중 {coverage['matched']:,}개 1:1 연결 "
        f"({coverage['baselineMatchPct']:.2f}%).",
        f"- 클라이언트 추출 {coverage['clientGemRows']:,}행 중 "
        f"연결 {coverage['clientMatchPct']:.2f}%.",
        f"- 비교 가능한 수치가 있는 젬 {compared:,}개.",
        f"- 수치 변경 {len(result['entries']):,}개 · 상향 {directions.get('buff', 0):,} · "
        f"하향 {directions.get('nerf', 0):,} · 조정 {directions.get('adjusted', 0):,}.",
        f"- 미연결 기준 젬 {len(result['unmatchedBaseline']):,}개 · "
        f"미연결 클라이언트 행 {len(result['unmatchedClient']):,}개.",
        "",
        "같은 효과와 레벨, 단위가 확인된 수치와 기본 스탯 상수를 비교했습니다. "
        "상향·하향은 확인한 필드의 방향이며 새 동작이나 다른 조건에 따른 피해는 별도로 확인해야 합니다. "
        "다른 효과로 교체됐거나 비교 필드가 부족한 항목은 JSON의 비교 상태에서 확인할 수 있습니다. "
        "미연결 행의 획득 상태를 확인할 수 없어 신규·삭제 집계에는 반영하지 않았습니다.",
        "",
    ]
    if verification := result.get("overlayVerification"):
        archive_status = "변경" if verification["clientGemContentChanged"] else "동일"
        lines.extend(
            [
                f"1.0 이력 재검증 · 젬 {verification['verifiedGemCount']:,}개 · "
                f"관측 {verification['verifiedObservationCount']:,}건 일치 · "
                f"클라이언트 젬 데이터 해시 {archive_status}.",
                "",
            ]
        )
    evidence = result.get("patchEvidence", {})
    quality = coverage.get("altQuality", {})
    if quality.get("comparedStats"):
        lines.extend(
            [
                f"젬링 추가 퀄리티는 {quality['comparedStats']:,}개 스탯을 비교했고 "
                f"{quality['changedGems']:,}개 젬에서 계수 {quality['changedStats']:,}개가 달라졌습니다.",
                "",
            ]
        )
    lines.extend(["## 대표 수치 변화", ""])
    representative = {
        name: i for i, name in enumerate(evidence.get("representativeNames", []))
    }
    ordered = sorted(
        result["entries"],
        key=lambda row: (
            representative.get(row["name"], len(representative)),
            row["direction"] == "adjusted",
            -len(row["changes"]),
            row["name"],
        ),
    )
    if not ordered:
        lines.append("이 자료에서 비교 가능한 변경을 찾지 못했습니다.")
    active = [row for row in ordered if not row["support"]][:6]
    supports = [row for row in ordered if row["support"]][:4]
    examples = active + supports
    if len(examples) < 10:
        example_ids = {row["id"] for row in examples}
        extras = [row for row in ordered if row["id"] not in example_ids]
        examples.extend(extras[: 10 - len(examples)])
    direction_labels = {"buff": "상향", "nerf": "하향", "adjusted": "조정"}
    for row in examples:
        change = max(
            row["changes"],
            key=lambda change: (
                change["direction"] != "adjusted",
                not change["field"].endswith(
                    (".reqLevel", ".reqStr", ".reqDex", ".reqInt")
                ),
                change["field"].startswith("levels.20."),
                abs(change.get("numericPct") or 0),
            ),
        )
        context = ""
        if "addedAttackTimeSeconds" in change:
            context = f" · 추가 공격 시간 {change['addedAttackTimeSeconds']:g}초"
        if change.get("priorTotalCastTimeModifier"):
            context = " · 이전 버전의 총 시전 시간 보정은 별도"
        companion = ""
        if (
            ".stat.spell_minimum_" in change["field"]
            or ".stat.spell_maximum_" in change["field"]
        ):
            paired_name = (
                change["field"].replace("_minimum_", "_maximum_")
                if "_minimum_" in change["field"]
                else change["field"].replace("_maximum_", "_minimum_")
            )
            other = next((c for c in row["changes"] if c["field"] == paired_name), None)
            if other:
                companion = f" · {_display_change(other)}"
        if row["direction"] == "adjusted" and change["direction"] in {"buff", "nerf"}:
            contrast = "nerf" if change["direction"] == "buff" else "buff"
            opposing = [
                item
                for item in row["changes"]
                if item["direction"] == contrast
                and not item["field"].endswith(
                    (".reqLevel", ".reqStr", ".reqDex", ".reqInt")
                )
                and item["field"].startswith(("levels.20.", "levels.1.", "native."))
            ]
            if opposing:
                other = max(
                    opposing,
                    key=lambda item: (
                        item["field"].startswith(("levels.20.", "native.")),
                        abs(item.get("numericPct") or 0),
                    ),
                )
                companion += f" · {_display_change(other)}"
        lines.append(
            f"- {row['name']} ({'보조' if row['support'] else '스킬'}) · "
            f"{direction_labels[row['direction']]} · {_display_change(change)}"
            + context
            + companion
        )
    if evidence.get("availability"):
        statuses = Counter(row["status"] for row in evidence["availability"])
        lines.extend(
            [
                "",
                "## 공식 패치의 신규·획득 변경",
                "",
                f"공식 패치 자료에서 신규 {statuses['added']}개, 획득 중단 {statuses['unobtainable']}개, "
                f"기존 젬 삭제 {statuses['deleted']}개, 다른 젬으로 전환 {statuses['converted']}개를 확인했습니다.",
                f"이 중 {sum(row['inventoryAnchor'] for row in evidence['availability'])}건을 "
                "기준 또는 클라이언트 데이터의 식별자에 연결했습니다.",
                "",
                f"[공식 패치 노트]({evidence['sourceUrl']})",
            ]
        )
        if evidence.get("corroboratingUrl"):
            lines.append(f"[검색 가능한 패치 노트]({evidence['corroboratingUrl']})")
    if "namedSections" in evidence:
        notes = evidence["namedSections"]
        candidates = notes["unlistedNerfCandidates"]
        lines.extend(
            [
                "",
                "## 패치 노트에서 이름을 찾지 못한 하향 후보",
                "",
                f"스킬·보조 젬 변경 섹션에서 검토한 이름 {notes['comparedNames']}개를 대조했습니다. "
                f"하향 후보는 {len(candidates)}개입니다. "
                "공통 규칙이나 다른 섹션에 설명됐을 수 있어 별도 확인이 필요합니다.",
            ]
        )
        lines.extend(f"- {row['name']}" for row in candidates)
    lines.extend(
        [
            "",
            "## DB 이력 연결",
            "",
            "entries의 id는 기준 PoB DB 키이며 changes는 기존 이력 형식을 사용합니다. "
            "동일 젬의 게임 ID, 기준 리비전, 클라이언트 출처를 함께 확인해 항목별 이력으로 연결합니다. "
            "gems의 fields는 각 젬에서 비교 가능한 필드만 담는 비교 입력입니다.",
            "",
        ]
    )
    return "\n".join(lines)


# Numeric CSD directives whose PoB/client meanings are independent of skills and levels.
CSD_FACTORS = {
    "negate": -1,
    "divide_by_one_hundred": 0.01,
    "divide_by_one_thousand": 0.001,
    "milliseconds_to_seconds": 0.001,
    "deciseconds_to_seconds": 0.1,
    "multiply_by_ten": 10,
    "multiply_by_one_hundred": 100,
}
CSD_ROUNDING = {
    "milliseconds_to_seconds_0dp": (1000, 0),
    "milliseconds_to_seconds_2dp_if_required": (1000, 2),
    "divide_by_ten_1dp_if_required": (10, 1),
}
CSD_DIRECTIVE = re.compile(r"([a-z][a-z0-9_]*)(?:\s+([1-9]\d*))?")
CSD_FIELD = re.compile(r"\{0(?::(\+?)([dg]|\.\d[f]))?\}")
CSD_BOUND = re.compile(r"-?\d+(?:\.\d+)?")
HANGUL = re.compile(r"[가-힣]")
CORE_LABELS = {
    "reqLevel": ("요구 레벨", ""),
    "reqStr": ("요구 힘", ""),
    "reqDex": ("요구 민첩", ""),
    "reqInt": ("요구 지능", ""),
    "cost": ("소모", ""),
    "reservation": ("점유", ""),
    "costMultiplier": ("소모 배율", "%"),
    "reservationMultiplier": ("점유 배율", "%"),
    "additionalReservation": ("추가 정신력 점유", ""),
    "damageEffectiveness": ("추가 피해 효율", "%"),
    "attackDamagePct": ("공격 피해 배율", "%"),
    "attackSpeedPct": ("기본 공격 속도 배율", "%"),
    "critChance": ("기본 치명타 확률", "%"),
    "cooldown": ("재사용 대기시간", "초"),
    "castTime": ("기본 시전 시간", "초"),
    "storedUses": ("저장 사용 횟수", "회"),
}
# Labels for independently verified raw modifiers whose full text needs other
# stats or comes from a different version of the gem. Keep unclear units raw.
NATIVE_LABELS = {
    "active_skill_all_elemental_exposure_magnitude": ("최초 원소 노출 효과", "%", 1),
    "active_skill_attack_speed_+%_final_while_dual_wielding": (
        "쌍수 사용 중 공격 속도 증폭",
        "%",
        1,
    ),
    "active_skill_base_secondary_area_of_effect_radius": (
        "보조 효과 범위 반경",
        "미터",
        0.1,
    ),
    "active_skill_projectile_speed_+%_variation_final_if_multiple_projectiles": (
        "투사체가 여러 개일 때 속도 편차",
        "%",
        1,
    ),
    "ancestral_slam_interval_duration": ("선대 강타 발동 간격", "초", 0.001),
    "attack_maximum_action_distance_+": ("최대 공격 동작 거리 보정", "", 1),
    "base_cooldown_modifiable_repeat_interval_ms": ("반복 발동 간격", "초", 0.001),
    "base_number_of_projectiles": ("기본 투사체 수", "개", 1),
    "base_skill_effect_duration": ("기본 효과 지속시간", "초", 0.001),
    "consume_X_heat_on_skill_use": ("스킬 사용 시 소모하는 열기", "", 1),
    "melee_conditional_step_distance": ("조건부 근접 전진 거리", "", 1),
    "minion_fire_damage_%_of_maximum_life_taken_per_minute": (
        "소환수가 받는 초당 화염 피해 (최대 생명력 대비)",
        "%",
        1 / 60,
    ),
    "movement_speed_+%_final_while_performing_action": (
        "스킬 사용 중 이동 속도 최종 보정",
        "%",
        1,
    ),
    "plague_bearer_gains_%_of_damage_from_inflicted_poisons": (
        "저장하는 예상 중독 피해 비율",
        "%",
        1,
    ),
    "remnant_delay_X_ms": ("잔류물 생성 지연시간", "초", 0.001),
    "rip_support_buff_base_duration": ("혈액 잔류물 버프 지속시간", "초", 0.001),
    "skeletal_graft_buff_effect_magnitude": ("해골 접합 효과 수치", "", 1),
    "spark_min_time_between_target_clearing_ms": (
        "같은 대상에 대한 최소 적중 간격",
        "초",
        0.001,
    ),
    "spiral_volley_X_chains_per_frenzy_charge_consumed": (
        "소모한 격분 충전당 연쇄 횟수",
        "회",
        1,
    ),
    "support_arcane_surge_base_duration_ms": ("비전 쇄도 지속시간", "초", 0.001),
    "support_arcane_surge_gain_buff_on_%_of_maximum_mana_use_threshold": (
        "비전 쇄도 획득에 필요한 마나 소모 (최대 마나 대비)",
        "%",
        1,
    ),
    "support_combo_finisher_required_number_of_combo_stacks": (
        "사용에 필요한 콤보 수",
        "",
        1,
    ),
    "support_executioner_gain_one_rare_monster_mod_on_kill_ms": (
        "처치로 훔친 희귀 몬스터 속성의 지속시간",
        "초",
        0.001,
    ),
    "support_holy_descent_consecrated_ground_base_duration_ms": (
        "신성화 지대 지속시간",
        "초",
        0.001,
    ),
    "support_jagged_ground_base_duration_ms": ("톱니 지대 지속시간", "초", 0.001),
    "support_minions_ignite_for_%_max_life": (
        "점화의 기본 화염 피해 (소환수 최대 생명력 대비)",
        "%",
        1,
    ),
    "support_spectral_arrows_damage_+%_final_with_non_spectral_projectiles": (
        "환영 투사체 이외의 피해 최종 보정",
        "%",
        1,
    ),
    "twister_hit_interval_ms": ("적중 간격", "초", 0.001),
}
RESOURCE_KO = {"Mana": "마나", "Life": "생명력", "Spirit": "정신력", "Rage": "격노"}
ELEMENT_KO = {
    "lightning": "번개",
    "cold": "냉기",
    "fire": "화염",
    "physical": "물리",
    "chaos": "카오스",
}


def _csd_applies(condition: str, value: float) -> bool:
    if condition == "#":
        return True
    parts = condition.split("|")
    if any(part != "#" and not CSD_BOUND.fullmatch(part) for part in parts):
        return False
    if len(parts) == 1:
        return value == float(parts[0])
    if len(parts) == 2:
        lower, upper = parts
        return (lower == "#" or value >= float(lower)) and (
            upper == "#" or value <= float(upper)
        )
    return False


def _csd_value(variant: dict, source_value: float) -> str | None:
    condition, template, suffix = (
        variant.get(key) for key in ("condition", "text", "suffix")
    )
    if not all(isinstance(part, str) for part in (condition, template, suffix)):
        return None
    if not _csd_applies(condition, source_value) or not HANGUL.search(template):
        return None
    if not CSD_FIELD.search(template) and not CSD_BOUND.fullmatch(condition):
        return None
    value = source_value
    tail = suffix.strip()
    while tail:
        directive = CSD_DIRECTIVE.match(tail)
        if not directive:
            return None
        kind, index = directive.groups()
        if kind in {"canonical_line", "canonical_stat"} and index in (None, "1"):
            pass
        elif kind in CSD_FACTORS and index == "1":
            value *= CSD_FACTORS[kind]
        elif kind in CSD_ROUNDING and index == "1":
            divisor, digits = CSD_ROUNDING[kind]
            value = round(value / divisor, digits)
        elif kind == "per_minute_to_per_second" and index == "1":
            value = floor(value / 6) / 10
        else:
            return None
        tail = tail[directive.end() :].strip()

    def cell(match: re.Match[str]) -> str:
        signed, spec = match.groups()
        if spec == "d":
            return f"{int(value):+d}" if signed else str(int(value))
        return format(value, (signed or "") + (spec or "g"))

    rendered = CSD_FIELD.sub(cell, template)
    if "{" in rendered or "}" in rendered:
        return None
    rendered = re.sub(r"\[[^|\]\n]+\|([^\]\n]+)\]", r"\1", rendered)
    # A client tag requiring additional rendering context is never printed as text.
    if "[" in rendered or "]" in rendered:
        return None
    return rendered.strip()


ALT_QUALITY_UNITS = {
    "active_skill_area_of_effect_+%_final": ("효과 범위 증폭", "%", Decimal(1)),
    "active_skill_cast_speed_+%_final": ("시전 속도 증폭", "%", Decimal(1)),
    "active_skill_hit_damage_stun_multiplier_+%_final": (
        "기절 축적 증폭",
        "%",
        Decimal(1),
    ),
    "active_skill_minion_attack_speed_+%_final": (
        "소환수 공격 속도 증폭",
        "%",
        Decimal(1),
    ),
    "active_skill_projectile_damage_+%_final_for_each_remaining_chain": (
        "남은 연쇄 횟수당 투사체 피해 증폭",
        "%",
        Decimal(1),
    ),
    "alchemists_boon_attack_speed_granted_+%_during_life_flask": (
        "생명력 플라스크 사용 중 공격 속도 증가",
        "%",
        Decimal(1),
    ),
    "alchemists_boon_cast_speed_granted_+%_during_mana_flask": (
        "마나 플라스크 사용 중 시전 속도 증가",
        "%",
        Decimal(1),
    ),
    "arctic_armour_armour_granted_+%_per_stage": (
        "단계당 방어도 증가",
        "%",
        Decimal(1),
    ),
    "armour_break_physical_damage_%_dealt_as_armour_break": (
        "물리 피해 대비 방어구 파괴",
        "%",
        Decimal(1),
    ),
    "base_number_of_projectiles": ("투사체 수", "개", Decimal(1)),
    "base_reservation_efficiency_+%": ("점유 효율 증가", "%", Decimal(1)),
    "base_secondary_skill_effect_duration": (
        "보조 효과 지속시간",
        "초",
        Decimal("0.001"),
    ),
    "bell_hit_limit": ("종에 가할 수 있는 최대 타격", "회", Decimal(1)),
    "berserk_maximum_rage_granted_+": ("최대 격노", "", Decimal(1)),
    "cast_on_crit_global_critical_hit_chance_granted_+%": (
        "치명타 확률 증가",
        "%",
        Decimal(1),
    ),
    "cast_on_dodge_dodge_roll_distance_granted_+": (
        "회피 구르기 거리 보정",
        "",
        Decimal(1),
    ),
    "chance_%_to_double_effect_of_removing_charges": (
        "충전 소모 효과가 두 배가 될 확률",
        "%",
        Decimal(1),
    ),
    "chance_to_not_consume_glory_%": ("영광을 소모하지 않을 확률", "%", Decimal(1)),
    "chance_to_not_consume_infusion_%": ("주입을 소모하지 않을 확률", "%", Decimal(1)),
    "charge_skip_consume_chance_%": ("충전을 소모하지 않을 확률", "%", Decimal(1)),
    "damage_+%_vs_frozen_enemies": ("동결된 적에게 주는 피해 증가", "%", Decimal(1)),
    "frozen_monsters_take_increased_damage": (
        "동결된 적이 받는 피해 증가",
        "%",
        Decimal(1),
    ),
    "gem_quality_flameblast_damaging_ailment_effect_per_stage_+%_final": (
        "단계당 피해를 주는 상태 이상의 효과 증폭",
        "%",
        Decimal(1),
    ),
    "herald_of_blood_global_physical_damage_granted_+%": (
        "물리 피해 증가",
        "%",
        Decimal(1),
    ),
    "ice_crystal_maximum_life_+%": ("얼음 결정 최대 생명력 증가", "%", Decimal(1)),
    "lightning_conduit_x_additional_strikes_if_consumed_a_shock": (
        "감전을 소모했을 때 추가 타격 횟수",
        "회",
        Decimal(1),
    ),
    "minion_cast_speed_+%": ("소환수 시전 속도 증가", "%", Decimal(1)),
    "minion_damage_taken_+%": ("소환수가 받는 피해 보정", "%", Decimal(1)),
    "movement_speed_penalty_+%_while_performing_action": (
        "스킬 사용 중 이동 속도 페널티 보정",
        "%",
        Decimal(1),
    ),
    "number_of_additional_forks_base": ("추가 갈래 횟수", "회", Decimal(1)),
    "number_of_tornados_allowed": ("허용 회오리바람 수", "개", Decimal(1)),
    "projectile_return_%_chance": ("투사체가 돌아올 확률", "%", Decimal(1)),
    "slam_aftershock_chance_%": ("강타 여진 발생 확률", "%", Decimal(1)),
    "windstorm_gain_all_damage_%_as_corresponding_element_if_empowered": (
        "강화된 바람 폭풍의 추가 원소 피해 비율",
        "%",
        Decimal(1),
    ),
}


def _alt_quality_display(change: dict, official: dict | None = None) -> dict:
    stat_id = change["field"].removeprefix("altQuality.")
    label, unit, factor = ALT_QUALITY_UNITS.get(
        stat_id, ("추가 효과 원시 수치", "", Decimal(1))
    )
    values = change["atQuality20"]
    at_twenty = values["before"] != values["after"]
    if official and at_twenty:
        # 추가 퀄리티에 맞춘 조건을 먼저 쓴다. 같은 효과의 일반 문장만
        # 있는 경우에도 숫자와 스탯 ID가 확인되면 설명을 공유할 수 있다.
        primary = {
            key: _official_history_text(official, value, quality=True)
            for key, value in values.items()
        }
        if all(primary.values()):
            return {
                "field": "젬링 추가 퀄리티 (20%)",
                **primary,
                "hideRawDelta": True,
                "source": official["sourcePath"],
            }
    scope = "퀄리티 20%" if at_twenty else "퀄리티 1%당"
    display = values if at_twenty else change
    return {
        "field": f"젬링 추가 퀄리티 ({scope}) · {label}",
        **{
            key: _number_text(float(Decimal(str(display[key])) * factor)) + unit
            for key in ("before", "after")
        },
        "hideRawDelta": True,
    }


def _official_history_text(
    record: dict, value: Any, *, quality: bool = False
) -> str | None:
    if not _number(value):
        return None
    variants = record.get("variants", [])
    selected = [
        variant for variant in variants if bool(variant.get("quality")) == quality
    ]
    if quality and not selected:
        selected = variants
    for variant in selected:
        if _csd_applies(variant.get("condition", ""), value):
            return _csd_value(variant, value)
    return None


def _number_text(value: Any) -> str:
    return f"{value:g}" if _number(value) else str(value)


def _local_display_value(value: Any, unit: str) -> str:
    if isinstance(value, str):
        resource = RESOURCE.fullmatch(value)
        if resource:
            number, is_percent, kind = resource.groups()
            return f"{RESOURCE_KO[kind]} {number}{'%' if is_percent else ''}"
    return _number_text(value) + unit


def _history_field_label(path: str) -> tuple[str, str]:
    name = path.rsplit(".", 1)[-1]
    if SPELL_HIT_STAT.fullmatch(name):
        _, bound, _, element, _ = name.split("_")
        label = f"{ELEMENT_KO[element]} 기본 적중 피해 {'최소' if bound == 'minimum' else '최대'}"
        unit = ""
    else:
        label, unit = CORE_LABELS.get(name, ("효과 수치", ""))
    level = re.match(r"levels\.(\d+)\.", path)
    if level:
        label = f"{level[1]}레벨 {label}"
    return label, unit


def localize_history(history: dict, client: dict) -> dict[str, int]:
    """Attach display text to existing changes without altering IDs or measured values."""
    if history.get("game") != "poe2" or not isinstance(history.get("entries"), list):
        raise ValueError("expected a PoE 2 gem change history")
    localized = client.get("localizedHistoryStats")
    if client.get("game") != "poe2" or not isinstance(localized, dict):
        raise ValueError(
            "client input lacks the requested Korean native history descriptions"
        )
    counts: Counter[str] = Counter()
    for entry in history["entries"]:
        native = localized.get(entry.get("gameId"), {})
        for change in entry["changes"]:
            path = change["field"]
            if path.startswith("altQuality."):
                change["ko"] = _alt_quality_display(
                    change, native.get(path.removeprefix("altQuality."))
                )
                counts[
                    "altQualityOfficial"
                    if "source" in change["ko"]
                    else "altQualityStructured"
                ] += 1
                continue
            label, unit = _history_field_label(path)
            stat_id = path.removeprefix("native.primary.stat.")
            official = native.get(stat_id)
            values = {
                key: change[key]
                for key in ("before", "after")
                if change.get(key) is not None
            }
            rendered = (
                {
                    key: _official_history_text(official, value)
                    for key, value in values.items()
                }
                if official
                else {}
            )
            if rendered and all(rendered.values()):
                change["ko"] = {
                    "field": label,
                    **rendered,
                    "hideRawDelta": True,
                    "source": official["sourcePath"],
                }
                counts["official"] += 1
                continue
            factor = 1
            if stat_id in NATIVE_LABELS:
                label, unit, factor = NATIVE_LABELS[stat_id]
            change["ko"] = {
                "field": label,
                **{
                    key: _local_display_value(
                        value * factor if _number(value) else value, unit
                    )
                    for key, value in values.items()
                },
            }
            if _number(delta := change.get("numericDelta")):
                delta_unit = "%p" if unit == "%" else unit
                change["ko"]["delta"] = (
                    f"{delta * factor:+g}{delta_unit}" if delta else f"0{delta_unit}"
                )
            counts[
                "nativeWithoutOfficial" if path.startswith("native.") else "structured"
            ] += 1
    return dict(counts)


def _localize_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Generate Korean display text for an existing PoE 2 history"
    )
    parser.add_argument(
        "--history", type=Path, required=True, help="existing history JSON or gzip"
    )
    parser.add_argument(
        "--client", type=Path, required=True, help="GGPK extraction with --history-diff"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    history, _ = _read_json(args.history)
    client, _ = _read_json(args.client)
    counts = localize_history(history, client)
    write_json(args.out, history, newline=True)
    print(json.dumps(counts))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "localize-history":
        return _localize_cli(argv[1:])
    if argv and argv[0] == "emit-new-gems":
        return _new_gems_cli(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--client", type=Path, help="기존 GGPK 추출 JSON")
    source.add_argument("--archive", type=Path, help="로컬 Content.ggpk")
    parser.add_argument(
        "--client-version", required=True, help="검증한 클라이언트 패치 번호"
    )
    parser.add_argument(
        "--baseline", type=Path, required=True, help="0.5 PoB 번들의 poe2 디렉터리"
    )
    parser.add_argument(
        "--pob-repo",
        type=Path,
        required=True,
        help="기준 리비전이 있는 PoB2 Git 저장소",
    )
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument(
        "--patch-evidence", type=Path, help="검토한 공식 패치 근거 JSON"
    )
    parser.add_argument("--out", type=Path, default=OUT / "poe2_1_0_client_gems.json")
    parser.add_argument(
        "--report", type=Path, default=OUT / "poe2_1_0_client_gems_report.md"
    )
    args = parser.parse_args(argv)

    baseline = resolve_gem_baseline(args.baseline)
    if args.client:
        client, client_digest = _read_json(args.client)
    else:
        client, client_digest = _extract_client(
            args.archive, args.runtime_dir, setup=True
        )
    result = compare_client_export(
        client,
        client_digest,
        baseline=baseline,
        pob_repo=args.pob_repo,
        client_version=args.client_version,
        patch_evidence=args.patch_evidence,
    )
    write_json(args.out, result, indent=2, newline=True)
    _write_atomic(args.report, _report(result))
    print(json.dumps(_summary(result), ensure_ascii=False))
    print(args.out)
    print(args.report)
    return 0


def compare_client_export(
    client: dict,
    client_digest: str,
    *,
    baseline: Path,
    pob_repo: Path,
    client_version: str,
    patch_evidence: Path | None = None,
) -> dict:
    manifest, _ = _read_json(baseline / "manifest.json")
    details, details_digest = _read_json(baseline / "gems.json.gz")
    if manifest["files"]["gems"]["sha256"] != details_digest:
        raise ValueError("baseline gem export SHA-256 does not match its manifest")
    index, index_digest = _read_json(baseline / "index.json.gz")
    if manifest["files"]["index"]["sha256"] != index_digest:
        raise ValueError("baseline index SHA-256 does not match its manifest")
    offered = {
        row["id"]
        for row in index["gems"]
        if not row.get("fromTree") and not row.get("fromItem")
    }
    revision = manifest["sourceRevision"]
    raw_gems = _git_blob(pob_repo, revision, "src/Data/Gems.lua")
    identities = parse_pob_identities(raw_gems.decode("utf-8"))
    constants = {}
    quality = {}
    for kind in ("act", "sup"):
        for attribute in ("str", "dex", "int"):
            source_path = f"src/Data/Skills/{kind}_{attribute}.lua"
            lua = _git_blob(pob_repo, revision, source_path).decode("utf-8")
            for effect_id, values in parse_pob_alt_quality(lua).items():
                quality[effect_id] = {} if effect_id in quality else values
            for effect_id, values in parse_pob_constants(lua).items():
                if effect_id in constants:
                    # 다른 파일에서 같은 효과 ID가 나오면 어느 쪽인지 확정하지 않는다.
                    constants[effect_id] = {}
                else:
                    constants[effect_id] = values
    # 물리 젬의 일부 주요 효과는 분류별 활성/보조 파일 대신 other에 있다.
    for name in ("other", "minion", "spectre"):
        lua = _git_blob(pob_repo, revision, f"src/Data/Skills/{name}.lua").decode(
            "utf-8"
        )
        for effect_id, values in parse_pob_alt_quality(lua).items():
            quality[effect_id] = {} if effect_id in quality else values

    result = {
        "schemaVersion": 1,
        "game": "poe2",
        "provenance": {
            "clientVersion": client_version,
            "clientExtractionSha256": client_digest,
            "clientArchive": client.get("archive"),
            "clientTables": client.get("tables"),
            "clientFieldSources": client.get("fieldSources"),
            "clientCoverage": client.get("coverage"),
            "datSchemaVersion": client.get("datSchemaVersion"),
            "baseline": {
                "pobVersion": manifest["pobVersion"],
                "treeVersion": manifest["treeVersion"],
                "sourceRevision": revision,
                "gemsSha256": details_digest,
                "indexSha256": index_digest,
                "pobGemIdentitiesSha256": sha256(raw_gems).hexdigest(),
            },
        },
        **compare_gems(
            client,
            details,
            identities,
            manifest,
            offered=offered,
            pob_constants=constants,
            pob_alt_quality=quality,
        ),
    }
    if patch_evidence:
        evidence, _ = _read_json(patch_evidence)
        attach_patch_evidence(result, evidence)
    return result


def _extract_client(
    source: Path,
    runtime: Path,
    *,
    setup: bool,
    cache_output: Path | None = None,
    player_catalogue: bool = False,
    granted_skills: tuple[str, ...] = (),
) -> tuple[dict, str]:
    archive = discover_client_archive("poe2", source)
    if not archive:
        raise GgpkRuntimeError(
            f"PoE 2 클라이언트 아카이브를 찾을 수 없습니다: {source}"
        )
    if setup:
        ensure_extractor_runtime(runtime)
        schema, _ = ensure_schema_file(runtime, max_age_hours=float("inf"))
    else:
        schema = runtime / "schema.min.json"
        for path in (
            schema,
            runtime / "node_modules" / "pathofexile-dat" / "package.json",
            runtime / "node_modules" / "pathofexile-dat-schema" / "package.json",
        ):
            if not path.is_file():
                raise GgpkRuntimeError(f"검사에 필요한 GGPK 런타임이 없습니다: {path}")
    node = shutil.which("node")
    if not node:
        raise GgpkRuntimeError("GGPK 젬 추출에 필요한 node가 없습니다.")
    with TemporaryDirectory(prefix="pob-gems-extract-") as directory:
        output = Path(directory) / "client.json"
        try:
            result = subprocess.run(
                [
                    node,
                    str(EXTRACTOR),
                    "--archive",
                    str(archive),
                    "--schema",
                    str(schema),
                    "--runtime-dir",
                    str(runtime),
                    "--out",
                    str(output),
                    *(["--player-catalogue"] if player_catalogue else []),
                    *(
                        ["--granted-skills", ",".join(granted_skills)]
                        if granted_skills
                        else []
                    ),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=900,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GgpkRuntimeError(
                f"GGPK 젬 추출을 실행하지 못했습니다: {error}"
            ) from error
        if result.returncode:
            reason = result.stderr.strip() or result.stdout.strip()
            raise GgpkRuntimeError(f"GGPK 젬 추출 실패 ({result.returncode}): {reason}")
        client, digest = _read_json(output)
        if cache_output is not None:
            _write_atomic(cache_output, output.read_bytes())
        return client, digest


def _same_archive(client: dict, archive: Path) -> bool:
    meta = client.get("archive")
    if not isinstance(meta, dict) or meta.get("format") != "ggpk":
        return False
    if archive.name.lower() != "content.ggpk" or not isinstance(
        meta.get("lastModifiedUtc"), str
    ):
        return False
    try:
        time_seconds = datetime.fromisoformat(meta["lastModifiedUtc"]).timestamp()
        current = archive.stat()
    except (OSError, ValueError, OverflowError):
        return False
    return (
        current.st_size == meta.get("size")
        and abs(current.st_mtime - time_seconds) < 0.001
    )


def _client_raw(
    archive: Path, runtime: Path, *, setup: bool, force_extract: bool = False
) -> tuple[dict, str]:
    cache = runtime / "raw_poe2_gems.json"
    if not force_extract:
        for path in (cache, OUT / "poe2_1_0_client_gems_raw.json"):
            if path.is_file():
                client, fingerprint = _read_json(path)
                level_table = client.get("tables", {}).get("GrantedEffectsPerLevel", {})
                # 새 스키마에서 추가 공격 시간을 빠뜨렸던 추출 캐시는 다시 만든다.
                missing_attack_time = (
                    level_table.get("rowLength") == 120
                    and level_table.get("schemaLength") == 120
                    and level_table.get("addedAttackTimeOffset") != 116
                )
                if (
                    client.get("schemaVersion") == 1
                    and not missing_attack_time
                    and _same_archive(client, archive)
                ):
                    return client, fingerprint
    return _extract_client(
        archive, runtime, setup=setup, cache_output=cache if setup else None
    )


def _pob_head(repo: Path) -> str:
    if detect_game_from_checkout(repo) != "poe2":
        raise GgpkRuntimeError(f"PoE 2용 PoB 체크아웃이 필요합니다: {repo}")
    command = ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"]
    try:
        revision = subprocess.run(
            command, check=True, capture_output=True, text=True, timeout=20
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise GgpkRuntimeError(f"PoB2 Git 리비전을 읽을 수 없습니다: {repo}") from error
    if re.fullmatch(r"[0-9a-f]{40}", revision) is None:
        raise GgpkRuntimeError(f"PoB2 커밋 해시를 확인할 수 없습니다: {repo}")
    return revision


def client_only_gems(
    client: dict, identities: list[PobIdentity], korean: dict[str, str]
) -> list[dict]:
    """현재 PoB의 게임 ID에 없는 클라이언트 젬 후보를 감사한다."""
    if client.get("schemaVersion") != 1 or client.get("game") != "poe2":
        raise GgpkRuntimeError("PoE 2 젬 추출 형식을 확인할 수 없습니다.")
    gems = client.get("gems")
    if not isinstance(gems, list) or not gems:
        raise GgpkRuntimeError("PoE 2 클라이언트 젬 행을 찾을 수 없습니다.")
    pob_ids = {row.game_id for row in identities}
    duplicate_ids = Counter(row.get("gameId") for row in gems)
    candidates = []
    for gem in gems:
        game_id, name, support = (
            gem.get(key) for key in ("gameId", "name", "isSupport")
        )
        if (
            not isinstance(game_id, str)
            or not game_id.startswith(("Metadata/Items/Gem/", "Metadata/Items/Gems/"))
            or duplicate_ids[game_id] != 1
            or game_id in pob_ids
            or not isinstance(name, str)
            or not name.strip()
            or type(support) is not bool
            or gem.get("internalMarker")
            or gem.get("native", {}).get("itemClassId") not in GEM_CLASS[support]
        ):
            continue
        primary = [
            row for row in gem.get("effects", []) if row.get("role") == "primary"
        ]
        if len(primary) != 1 or primary[0].get("internalMarker"):
            continue
        candidates.append(
            {
                "gameId": game_id,
                "name": name,
                "nameKo": korean.get(name),
                "isSupport": support,
                "tags": list(gem.get("tags") or []),
            }
        )
    return sorted(candidates, key=lambda row: row["gameId"])


def _release_name(name: str) -> str:
    return " ".join(name.replace("’", "'").casefold().split())


def _grant_names(node: dict) -> set[str]:
    return {
        _release_name(line.removeprefix("Grants Skill: "))
        for line in node.get("lines", {}).get("stats", ())
        if line.startswith("Grants Skill: ")
    }


def _release_candidates(
    client: dict,
    identities: list[PobIdentity],
    baseline: dict,
    old_tree: dict,
    evidence: dict,
    released_classes: set[str],
) -> list[tuple[dict, dict, dict, dict, dict]]:
    """Intersect player inventory identities with the documented physical and tree release paths."""
    catalogue = client["playerCatalogue"]
    primary_ids = {row.effect_id for row in identities}
    base_names = defaultdict(set)
    for row in identities:
        base_names[_release_name(row.name)].add(row.support)
    # Snapshot entries also include tree/item skills without a physical Gems.lua row.
    for key, row in baseline["gems"].items():
        kinds = base_names[_release_name(row["name"])]
        if "--active" in key or not kinds:
            kinds.add(False)
        if "--support" in key:
            kinds.add(True)
    candidates = {r["gameId"] for r in client_only_gems(client, identities, {})}
    additions = {
        (kind == "support", _release_name(name))
        for kind in ("active", "support")
        for name in evidence[kind]
    }
    old_grants = set().union(*(_grant_names(n) for n in old_tree.values()))
    grants = defaultdict(list)
    for grant in catalogue["grants"]:
        key = str(grant["graphId"])
        release = baseline["passives"].get(key)
        if not release or _grant_names(old_tree.get(key, {})):
            continue
        if release["fields"].get("ascendancy") == grant["ascendancy"]:
            for name in _grant_names(release) - old_grants:
                grants[grant["skillGemRow"], name].append(grant)
    uncut = defaultdict(set)
    for tier in catalogue["uncutTiers"]:
        if tier["item"].startswith("Metadata/Items/Gems/"):
            uncut[tier["itemClass"]].add(tier["tier"])
    selected = []
    for gem in client["gems"]:
        if gem["gameId"] not in candidates:
            continue
        effect = next(e for e in gem["effects"] if e["role"] == "primary")
        name, support = _release_name(gem["name"]), gem["isSupport"]
        if support in base_names.get(name, ()) or effect["effectId"] in primary_ids:
            continue
        native = gem["native"]
        extra = catalogue["entries"][gem["nativeRow"]]
        sources = {"gameId": gem["gameId"], "effectId": effect["effectId"]}
        tree = grants.get((gem["nativeRow"], name))
        if tree and not support:
            sources["grants"] = [
                {k: link[k] for k in ("graphId", "nodeId", "ascendancy")}
                for link in tree
            ]
        elif (support, name) in additions:
            crafting_tiers = (
                uncut["UncutSupportGemStackable"]
                if support
                else uncut["UncutSkillGemStackable"]
                | uncut["UncutReservationGemStackable"]
            )
            classes = sorted(released_classes.intersection(extra["craftingClasses"]))
            if (
                native["craftingLevel"] in crafting_tiers
                and native["craftingTypes"]
                and classes
            ):
                sources["craftingLevel"] = native["craftingLevel"]
                sources["craftingClasses"] = classes
            elif (
                support
                and any(s["isLineage"] for s in native["supportGemRows"])
                and extra["dropLevel"] > 0
            ):
                sources["lineageDropLevel"] = extra["dropLevel"]
            else:
                continue
        else:
            continue
        variant = extra["variants"][effect["variantIndex"]]
        if variant["effectId"] != effect["effectId"]:
            raise GgpkRuntimeError(f"GemEffects link disagrees for {gem['gameId']}")
        selected.append((gem, effect, extra, variant, sources))
    return selected


_PLAYER_FIELD = re.compile(r"\{(\d+)(?::(\+?)(d|g|\.\df))?\}")
_PLAYER_TAG = re.compile(r"\[([^\[\]|\n]+)(?:\|([^\[\]\n]+))?\]")
_PLAYER_ROUNDING = {
    **CSD_ROUNDING,
    "divide_by_one_hundred_2dp_if_required": (100, 2),
    "divide_by_one_hundred_2dp": (100, 2),
    "divide_by_one_hundred_1dp": (100, 1),
    "milliseconds_to_seconds_2dp": (1000, 2),
    "divide_by_ten_1dp": (10, 1),
}


def _player_csd_line(block: dict, values: dict, quality: bool) -> str | None:
    # The client descriptor may refer to companion stats missing from this set.
    # PoB's Export/statdesc.lua describeStats also supplies zero for those slots.
    raw = [values.get(stat, 0) for stat in block["statIds"]]
    variants = block["variants"]
    if quality:
        variants = sorted(
            variants,
            key=lambda v: (
                "gem_quality" not in (v["prefix"] + " " + v["suffix"]).split()
            ),
        )
    for variant in variants:
        prefix = variant["prefix"].split()
        suffix = variant["suffix"].split()
        if "table_only" in prefix or "table_only" in suffix:
            continue
        if "gem_quality" in prefix + suffix and not quality:
            continue
        rules = [r for r in prefix if r != "gem_quality"]
        if len(rules) != len(raw) or not all(
            (
                v != float(r[1:])
                if r.startswith("!") and CSD_BOUND.fullmatch(r[1:])
                else _csd_applies(r, v)
            )
            for r, v in zip(rules, raw)
        ):
            continue
        cells = list(raw)
        tail = " ".join(s for s in suffix if s != "gem_quality")
        while tail:
            match = CSD_DIRECTIVE.match(tail)
            if not match:
                return None
            kind, index = match.groups()
            tail = tail[match.end() :].strip()
            if kind in {"canonical_line", "canonical_stat"}:
                continue
            if not index or not 1 <= int(index) <= len(cells):
                return None
            i = int(index) - 1
            if kind in CSD_FACTORS:
                cells[i] *= CSD_FACTORS[kind]
            elif kind in _PLAYER_ROUNDING:
                divisor, digits = _PLAYER_ROUNDING[kind]
                cells[i] = floor(cells[i] / divisor * 10**digits + 0.5) / 10**digits
            elif kind == "per_minute_to_per_second":
                cells[i] = floor(cells[i] / 6) / 10
            else:
                return None

        def field(match: re.Match[str]) -> str:
            index, sign, spec = match.groups()
            if int(index) >= len(cells):
                return match[0]
            value = cells[int(index)]
            # CSD uses :d even for values with a unit conversion to fractional metres/seconds.
            return format(value, (sign or "") + (spec if spec and spec != "d" else "g"))

        rendered = _PLAYER_FIELD.sub(field, variant["text"])
        rendered = _PLAYER_TAG.sub(lambda m: m[2] or m[1], rendered)
        if not any(char in rendered for char in "{}[]"):
            return rendered.strip() or None
        return None
    return None


class _PlayerDescriptions:
    """Resolve native per-skill CSD includes and no_description directives."""

    def __init__(self, catalogue: dict):
        self.files = catalogue["descriptions"]["files"]
        self.scopes: dict[str, dict] = {}
        self.missing_scopes: set[str] = set()

    def scope(self, path: str) -> dict:
        if path not in self.scopes:
            definitions = {}
            if path not in self.files:
                self.missing_scopes.add(path)
            else:
                for block in self.files[path]["blocks"]:
                    if "include" in block:
                        definitions.update(self.scope(block["include"]))
                    else:
                        definitions.update(dict.fromkeys(block["statIds"], block))
            self.scopes[path] = definitions
        return self.scopes[path]

    def lines(self, path: str, values: dict, *, quality: bool = False) -> list[str]:
        definitions = self.scope(path)
        blocks = {
            id(definitions[k]): definitions[k]
            for k, v in values.items()
            if v and k in definitions
        }
        lines = (_player_csd_line(block, values, quality) for block in blocks.values())
        return list(dict.fromkeys(line for line in lines if line))


def _stat_scope(effect: dict, index: int, tags: list[str]) -> str:
    path = effect["statDescriptionPath"]
    if path:
        return path.replace("statset_0", f"statset_{index}")
    name = "meta_gem_stat_descriptions" if "meta" in tags else "gem_stat_descriptions"
    return f"Data/StatDescriptions/{name}.csd"


def _player_stat_sets(
    effect: dict,
    level: dict,
    tags: list[str],
    descriptions: _PlayerDescriptions,
    labels: dict,
) -> list[dict]:
    result = []
    levels_by_set = {s["statSetId"]: s for s in level["statSets"]}
    for i, stat_set in enumerate(effect["statSets"]):
        if stat_set["labelId"] == "Hidden":
            continue
        source = levels_by_set.get(stat_set["statSetId"])
        values = dict.fromkeys(stat_set["implicitStats"], 1)
        values.update({r["statId"]: r["value"] for r in stat_set["constantStats"]})
        if source:
            values.update(dict.fromkeys(source["flags"], 1))
            if len(effect["levels"]) > 5:
                values.update(
                    {r["statId"]: r["value"] for r in source["resolvedStats"]}
                )
            values.update({r["statId"]: r["value"] for r in source["additionalStats"]})
        lines = descriptions.lines(_stat_scope(effect, i, tags), values)
        label = labels.get(stat_set["labelId"])
        result.append(
            {
                **({"label": label} if label else {}),
                "stats": [{"text": s} for s in lines],
            }
        )
    return result


def _player_quality(
    effect: dict, tags: list[str], descriptions: _PlayerDescriptions, *, alternate: bool
) -> list[dict]:
    lines = []
    for row in effect["qualityStats"]:
        prefix = "altApplyToStatSets" if alternate else "applyToStatSets"
        # Empty scope lists apply to the primary stat set. The GGPK stores
        # zero-based stat-set indices for explicitly scoped quality entries.
        for i in row[prefix] or [0]:
            for stat in row["altStats" if alternate else "stats"]:
                values = {stat["statId"]: stat["valuePermille"] * 20 / 1000}
                lines.extend(
                    descriptions.lines(
                        _stat_scope(effect, i, tags), values, quality=True
                    )
                )
    return [
        {"text": s, **({"altQuality": True} if alternate else {})}
        for s in dict.fromkeys(lines)
    ]


def _effect_tooltips(
    effect: dict,
    gem: dict,
    description: str | None,
    requirements: dict[int, int],
    heading: dict,
    descriptions: _PlayerDescriptions,
    labels: dict,
) -> dict[int, dict]:
    tags = gem["tags"]
    quality = _player_quality(effect, tags, descriptions, alternate=False)
    alternate = _player_quality(effect, tags, descriptions, alternate=True)
    tooltips = {}
    for i, level in _rows_by_level(effect["levels"]).items():
        if i not in requirements:
            continue
        tooltips[i] = {
            **heading,
            "description": description,
            "support": effect["isSupport"],
            "level": i,
            "effectiveLevel": i,
            "requirements": {"level": requirements[i]},
            "quality": 0,
            "effectiveQuality": 0,
            "qualityStats": quality.copy(),
            "altQualityStats": alternate.copy(),
            "properties": {
                k: v for k, v in level["fields"].items() if k != "addedAttackTime"
            },
            "statSets": _player_stat_sets(effect, level, tags, descriptions, labels),
        }
    return tooltips


def _new_gem_detail(
    gem: dict,
    effect: dict,
    extra: dict,
    variant: dict,
    sources: dict,
    descriptions: _PlayerDescriptions,
    labels: dict,
) -> dict:
    support = gem["isSupport"]
    progression = _rows_by_level(gem["requirements"]["progression"])
    levels = _rows_by_level(effect["levels"])
    # PoB's PoE 2 exporter caps supports at one even when the client reuses
    # active-gem experience or granted-effect rows on the same support.
    natural = [1] if support else sorted(progression)
    if not natural or any(i not in levels or i not in progression for i in natural):
        raise GgpkRuntimeError(
            f"Incomplete natural gem level range for {gem['gameId']}"
        )
    selected = (
        natural
        if len(natural) <= 5
        else [i for i in natural if i in {natural[0], 5, 10, 15, natural[-1]}]
    )
    native = gem["native"]
    color = {1: "red", 2: "green", 3: "blue", 4: "white"}[native["gemColour"]]
    lineage = any(r["isLineage"] for r in native["supportGemRows"])
    from_tree = "grants" in sources
    tier = native["tier"] or None
    tags = list(dict.fromkeys(variant["labels"]))
    description = variant["description"]
    tag_string = ", ".join(tags)
    heading = {
        "name": gem["name"],
        "gemType": "Granted Skill"
        if from_tree
        else tags[0]
        if tags
        else native["itemClassId"],
        "color": color,
        "isLineage": lineage,
        "tier": tier,
        "maxLevel": natural[-1],
        "tagString": tag_string if from_tree else ", ".join(tags[1:]),
    }
    requirements = {
        i: max(gem["requirements"]["minLevel"], progression[i]["reqLevel"])
        for i in natural
    }
    tooltips = _effect_tooltips(
        effect, gem, description, requirements, heading, descriptions, labels
    )
    extras = {e["effectId"]: e["description"] for e in variant["additional"]}
    effects_by_level = [tooltips]
    for other in gem["effects"]:
        if (
            other["role"] != "additional"
            or other["variantIndex"] != effect["variantIndex"]
        ):
            continue
        if other["internalMarker"]:
            effects_by_level.append({})
            continue
        granted = _effect_tooltips(
            other,
            gem,
            extras[other["effectId"]],
            requirements,
            {"name": other["name"], "gemType": "Granted Skill", "color": color},
            descriptions,
            labels,
        )
        effects_by_level.append(granted)
        for i, other_tip in granted.items():
            parent = tooltips[i]
            if other["name"] and not other["isSupport"] and "secondary" not in parent:
                parent["secondary"] = other_tip
            else:
                for stat_set in other_tip["statSets"]:
                    if not stat_set.get("label") and other["name"]:
                        stat_set = {**stat_set, "label": other["name"]}
                    parent["statSets"].append(stat_set)
                parent["qualityStats"].extend(other_tip["qualityStats"])
                parent["altQualityStats"].extend(other_tip["altQualityStats"])
    # Some gems display the triggered effect first, for example the detonation of a thrown trap.
    order = native["effectDisplayOrders"][effect["variantIndex"]]
    first_effect = effects_by_level[order[0] if order else 0]
    table = []
    for i in natural:
        tip = tooltips[i]
        sets = first_effect.get(i, {}).get("statSets", [])
        table.append(
            {
                "level": i,
                "reqLevel": requirements[i],
                **{
                    k: v
                    for k, v in tip["properties"].items()
                    if k not in {"attackTime", "storedUses"}
                },
                "primaryStats": [s["text"] for s in sets[0]["stats"]] if sets else [],
            }
        )
    name_ko = extra["nameKo"]
    return {
        "name": gem["name"],
        "nameKo": name_ko if name_ko and HANGUL.search(name_ko) else None,
        "support": support,
        "color": color,
        "tags": tags,
        "tagString": tag_string,
        "tier": tier,
        "maxLevel": natural[-1],
        "reqLevel": table[0]["reqLevel"],
        "isLineage": lineage,
        "fromTree": from_tree,
        "summaryLine": description.splitlines()[0].strip() if description else None,
        "defaultLevel": natural[-1],
        "availableLevels": selected,
        "tooltip": tooltips[natural[-1]],
        "levelTooltips": {str(i): tooltips[i] for i in selected},
        "levelTable": table,
    }


def _load_release_snapshot(manifest: dict, snapshot_id: str) -> tuple[dict, dict]:
    entry = next(
        (row for row in manifest["snapshots"] if row["snapshotId"] == snapshot_id), None
    )
    if not entry:
        raise GgpkRuntimeError(f"Missing pinned PoB snapshot {snapshot_id}")
    snapshot, digest = _read_json(OVERLAY_PATH.with_name(entry["file"]))
    if digest != entry["sha256"] or snapshot.get("game") != "poe2":
        raise GgpkRuntimeError(f"PoB snapshot digest/game mismatch for {snapshot_id}")
    return entry, snapshot["categories"]


def _existing_release_names(
    evidence: dict, rows: list[dict], client: dict, identities: list[PobIdentity]
) -> list[dict]:
    """Account for release-note additions that reuse a PoB inventory identity."""
    documented = {
        (name, kind == "support")
        for kind in ("active", "support")
        for name in evidence[kind]
    }
    missing = documented - {(r["name"], r["support"]) for r in rows}
    by_id = {r.game_id: r for r in identities}
    existing = []
    for gem in client["gems"]:
        key = (gem["name"], gem["isSupport"])
        before = by_id.get(gem["gameId"])
        if key not in missing or not before or before.support != gem["isSupport"]:
            continue
        if any(
            effect["role"] == "primary" and effect["effectId"] == before.effect_id
            for effect in gem["effects"]
        ):
            existing.append(
                {
                    "name": gem["name"],
                    "pobName": before.name,
                    "gameId": before.game_id,
                    "effectId": before.effect_id,
                }
            )
            missing.remove(key)
    if missing:
        raise GgpkRuntimeError(
            f"Unaccounted for physical gem release entries: {sorted(missing)}"
        )
    return sorted(existing, key=lambda row: row["name"])


def make_new_gem_overlay(client: dict, repo: Path) -> dict:
    from pob_ai.web.build_db_bundle import slugify

    catalogue = client.get("playerCatalogue")
    if (
        not catalogue
        or not catalogue.get("descriptions", {}).get("files")
        or not catalogue.get("capturedAt")
    ):
        raise GgpkRuntimeError(
            "A fresh PoE 2 --player-catalogue GGPK extraction is required."
        )
    source_tables = {m["path"]: m["sha256"] for m in client["tables"].values()}
    tables_digest = sha256(json_bytes(source_tables, sort_keys=True)).hexdigest()
    if tables_digest != RELEASE_GEM_TABLES_SHA256:
        raise GgpkRuntimeError(
            f"Unreviewed PoE 2 client table set for 1.0.0: {tables_digest}"
        )
    manifest, _ = _read_json(OVERLAY_PATH.with_name("manifest.json"))
    base, categories = _load_release_snapshot(manifest, RELEASE_SNAPSHOT)
    previous, old_categories = _load_release_snapshot(manifest, "poe2-0.24.0-0_5")
    policy = _read_json(OVERLAY_PATH)[0]["overlayPolicy"]
    if (
        base["sourceRevision"] != policy["basePobRevision"]
        or base["pobVersion"] != policy["basePobVersion"]
        or policy["targetGameVersion"] != CLIENT_VERSION
    ):
        raise GgpkRuntimeError(
            "The pinned PoB release snapshot and overlay policy disagree."
        )
    identity_source = _git_blob(repo, base["sourceRevision"], "src/Data/Gems.lua")
    identities = parse_pob_identities(identity_source.decode("utf-8-sig"))
    tree_source = _git_blob(repo, base["sourceRevision"], "src/TreeData/1_0/tree.lua")
    class_block = re.search(
        r"^\tclasses=\{\n(.*?)^\t\},?$", tree_source.decode("utf-8-sig"), re.M | re.S
    )
    classes = (
        set(re.findall(r'^\t{3}name="([^"]+)",?$', class_block[1], re.M))
        if class_block
        else set()
    )
    evidence, _ = _read_json(RELEASE_ADDITIONS)
    if not classes or not identities or evidence["targetGameVersion"] != CLIENT_VERSION:
        raise GgpkRuntimeError(
            "Incomplete PoB identities, released classes or 1.0 patch evidence."
        )
    descriptions = _PlayerDescriptions(catalogue)
    choices = _release_candidates(
        client, identities, categories, old_categories["passives"], evidence, classes
    )
    if not choices:
        raise GgpkRuntimeError("No eligible release gems found.")
    rows, sources = [], {}
    name_counts = Counter(slugify(g["name"]) for g, *_ in choices)
    for gem, effect, extra, variant, proof in choices:
        key = slugify(gem["name"])
        if key in categories["gems"] or name_counts[key] > 1:
            key += "--support" if gem["isSupport"] else "--active"
        if key in sources or key in categories["gems"]:
            raise GgpkRuntimeError(f"Ambiguous new gem DB id: {key}")
        sources[key] = proof
        row = _new_gem_detail(
            gem, effect, extra, variant, proof, descriptions, catalogue["statSetLabels"]
        )
        rows.append({"id": key, **row})
    rows.sort(key=lambda r: r["id"])
    supports = sum(row["support"] for row in rows)
    existing = _existing_release_names(evidence, rows, client, identities)
    if descriptions.missing_scopes:
        raise GgpkRuntimeError(
            f"Missing release gem CSD files: {sorted(descriptions.missing_scopes)}"
        )
    used_csd = {
        p: descriptions.files[p]["sha256"]
        for p in descriptions.scopes
        if p in descriptions.files
    }
    return {
        "schemaVersion": 1,
        "game": "poe2",
        "targetGameVersion": CLIENT_VERSION,
        "capturedAt": catalogue["capturedAt"],
        "overlayPolicy": policy,
        "provenance": {
            "archive": client["archive"],
            "datSchemaVersion": client["datSchemaVersion"],
            "nativeTables": source_tables,
            "nativeTablesSha256": tables_digest,
            "koreanBaseItemTypesSha256": catalogue["localization"]["BaseItemTypes"][
                "sha256"
            ],
            "statDescriptionFiles": used_csd,
            "comparisonSnapshots": {
                m["snapshotId"]: m["sha256"] for m in (base, previous)
            },
            "gemsLuaSha256": sha256(identity_source).hexdigest(),
            "treeLuaSha256": sha256(tree_source).hexdigest(),
            "releaseNotes": {
                "url": evidence["sourceUrl"],
                "corroboratingUrl": evidence["corroboratingUrl"],
                "evidenceFile": RELEASE_ADDITIONS.name,
                "contentSha256": sha256(
                    json_bytes(evidence, sort_keys=True)
                ).hexdigest(),
            },
            "inclusion": [
                "Physical gems require a named 1.0 patch addition plus a valid uncut tier and crafting link to a released class, or a native lineage support with a positive item drop level.",
                "Tree grants require the same SkillGems row, passive graph ID, ascendancy and named Grants Skill in the shipped 1_0 tree. Prior 0_5 grants and nodes that already granted a skill are excluded.",
                "Unique player gem identities only. Existing PoB item IDs, granted-effect IDs, same-kind names and marked internal rows are excluded. HideOnWebsite alone does not determine acquisition.",
            ],
            "display": "Linked primary and additional granted effects, natural levels (supports cap at one), native English descriptions and Korean item names. Level requirements follow native gem progression, not ascendancy unlocks. Stats use visible English CSD formats, includes and suppression. Quality previews use 20%. Unresolved formats, interpolated coefficients and attribute requirements without measured values are omitted.",
            "gemSources": dict(sorted(sources.items())),
            "existingReleaseNames": existing,
        },
        "counts": {
            "total": len(rows),
            "active": len(rows) - supports,
            "support": supports,
            "fromTree": sum(row["fromTree"] for row in rows),
        },
        "gems": rows,
    }


def _new_gems_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Export released PoE 2 1.0 gems absent from PoB 0.24."
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--archive",
        type=Path,
        help="Content.ggpk or Bundles2 (default: installed PoE 2)",
    )
    source.add_argument(
        "--client", type=Path, help="Existing --player-catalogue extraction"
    )
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument("--pob-repo", type=Path, default=default_poe2_repo_root())
    parser.add_argument("--out", type=Path, default=NEW_GEMS_PATH)
    args = parser.parse_args(argv)
    output = args.out.resolve()
    if output.suffixes[-2:] != [".json", ".gz"]:
        parser.error("--out must end in .json.gz")
    history_dir = OVERLAY_PATH.parent.resolve()
    if output.parent == history_dir and output != NEW_GEMS_PATH.resolve():
        parser.error("The new-gem overlay may not replace another DB history artifact.")
    try:
        if args.client:
            if output == args.client.resolve():
                parser.error("Output would replace the extracted input")
            client, _ = _read_json(args.client)
        else:
            archive = discover_client_archive("poe2", args.archive)
            if not archive:
                raise GgpkRuntimeError(
                    "PoE 2 archive missing. Supply --archive or --client."
                )
            client, _ = _extract_client(
                archive, args.runtime_dir, setup=True, player_catalogue=True
            )
        overlay = make_new_gem_overlay(client, args.pob_repo)
        if output.is_file():
            previous, _ = _read_json(output)
            if (
                isinstance(previous, dict)
                and type(previous.get("capturedAt")) is int
                and previous
                == {
                    **overlay,
                    "capturedAt": previous["capturedAt"],
                }
            ):
                overlay["capturedAt"] = previous["capturedAt"]
        size = write_json(output, overlay)
        print(json.dumps({"out": str(output), **overlay["counts"], "bytes": size}))
        return 0
    except (GgpkRuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


def _audit_client(client: dict, digest: str, repo: Path) -> dict:
    revision = _pob_head(repo)
    lua = _git_blob(repo, revision, "src/Data/Gems.lua")
    identities = parse_pob_identities(lua.decode("utf-8"))
    translation, _ = _read_json(KOREAN_PACK)
    candidates = client_only_gems(client, identities, translation["gems"])
    gem_digest = _client_gem_digest(client)
    return {
        "clientOnlyGems": candidates,
        "clientOnlyGemCount": len(candidates),
        "availabilityVerified": False,
        "comparisonPobRevision": revision,
        "clientExtractionSha256": digest,
        "clientGemContentSha256": gem_digest,
        "matchesReleaseOverlayInput": gem_digest == CLIENT_GEM_SHA256_1_0,
        "clientArchive": client.get("archive"),
    }


def _client_gem_digest(client: dict) -> str:
    payload = json.dumps(
        client["gems"],
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(payload.encode("utf-8")).hexdigest()


def check_client_gems(*, game: GameId, archive: Path | None, runtime_dir: Path) -> dict:
    if game != "poe2":
        raise GgpkRuntimeError("클라이언트 젬 추출은 현재 PoE 2를 지원합니다.")
    source = discover_client_archive(game, archive)
    if not source:
        raise GgpkRuntimeError("PoE 2 Content.ggpk 또는 Bundles2를 찾을 수 없습니다.")
    client, digest = _client_raw(source, runtime_dir, setup=False)
    return _audit_client(client, digest, default_poe2_repo_root())


def _summary(result: dict) -> dict:
    return {
        key: value
        for key, value in result["coverage"].items()
        if key != "fieldObservations"
    }


def _overlay_measurements(entries: list[dict]) -> dict[str, dict]:
    """한국어 표현을 제외한 젬별 공개 관측 계약을 비교한다."""
    measurements = {}
    for entry in entries:
        gem_id = entry["id"]
        if gem_id in measurements:
            raise GgpkRuntimeError(f"오버레이에 중복 젬 ID가 있습니다: {gem_id}")
        changes = [
            {key: value for key, value in change.items() if key != "ko"}
            for change in entry["changes"]
        ]
        measurements[gem_id] = {
            **entry,
            "changes": sorted(changes, key=lambda row: (row["field"], row["kind"])),
        }
    return measurements


def make_client_overlay(result: dict, *, previous: dict, base_revision: str) -> dict:
    """1.0 관측을 재현한 클라이언트의 추출 출처를 이력에 기록한다."""
    target = result["provenance"]["clientVersion"]
    basis = result["provenance"]["baseline"]
    if target != CLIENT_VERSION or previous.get("toVersion") != target:
        raise GgpkRuntimeError("이 오버레이 경로는 PoE 2 1.0.0 이력에만 사용됩니다.")
    previous_source = previous["provenance"]
    if basis["sourceRevision"] != previous_source["baselineRevision"]:
        raise GgpkRuntimeError("오버레이의 0.5 비교 기준 리비전이 다릅니다.")
    prior = _overlay_measurements(previous["entries"])
    current = _overlay_measurements(result["entries"])
    changed = sorted(
        gem_id
        for gem_id in prior.keys() | current.keys()
        if prior.get(gem_id) != current.get(gem_id)
    )
    if not prior or changed:
        raise GgpkRuntimeError(
            "PoE 2 1.0 젬 이력의 기존 관측을 재현하지 못했습니다. "
            f"변경된 젬 {len(changed)}개 ({', '.join(changed[:8]) or '없음'}). "
            "1.0 이력을 갱신하려면 이 비교 결과를 먼저 검토하세요."
        )
    coverage = result["coverage"]
    current_coverage = {
        "matched": coverage["matched"],
        "compared": coverage["comparisonStatuses"].get("compared", 0),
        "altQuality": coverage["altQuality"],
    }
    if any(
        previous_source.get(key) != value for key, value in current_coverage.items()
    ):
        raise GgpkRuntimeError("PoE 2 1.0 젬 이력의 비교 범위가 다릅니다.")
    if not re.fullmatch(r"[0-9a-f]{40}", base_revision):
        raise GgpkRuntimeError(
            "오버레이 적용 기준의 PoB 커밋 해시가 올바르지 않습니다."
        )
    policy = previous.get("overlayPolicy")
    if policy is None:
        policy = {
            "basePobRevision": base_revision,
            "basePobVersion": "0.24.0",
            "targetGameVersion": CLIENT_VERSION,
            "retiresAtPobVersion": "0.25.0",
        }
    return {
        **previous,
        "overlayPolicy": policy,
        "provenance": {
            **previous_source,
            "releaseClientGemContentSha256": CLIENT_GEM_SHA256_1_0,
            "clientExtractionSha256": result["provenance"]["clientExtractionSha256"],
            "clientGemContentSha256": result["clientGemContentSha256"],
        },
    }


def resolve_gem_baseline(baseline: Path | None = None) -> Path:
    if baseline is None:
        configured = os.environ.get("POB_GEM_BASELINE_DIR")
        baseline = Path(configured).expanduser() if configured else BASELINE_DIR
    if not all(
        (baseline / name).is_file()
        for name in ("manifest.json", "index.json.gz", "gems.json.gz")
    ):
        raise GgpkRuntimeError(
            "검증된 0.5 PoB 젬 번들이 필요합니다. "
            f"POB_GEM_BASELINE_DIR로 poe2 번들 디렉터리를 지정하세요: {baseline}"
        )
    return baseline


def sync_client_gems(
    *,
    game: GameId,
    archive: Path,
    runtime_dir: Path,
    force_extract: bool,
    baseline: Path | None = None,
    output_dir: Path = OUT,
    overlay_path: Path = OVERLAY_PATH,
) -> dict:
    if game != "poe2":
        raise GgpkRuntimeError("클라이언트 젬 추출은 현재 PoE 2를 지원합니다.")
    source = discover_client_archive(game, archive)
    if not source:
        raise GgpkRuntimeError(
            f"PoE 2 클라이언트 아카이브를 찾을 수 없습니다: {archive}"
        )
    repo = default_poe2_repo_root()
    baseline = resolve_gem_baseline(baseline)
    previous, _ = _read_json(overlay_path)
    client, digest = _client_raw(
        source, runtime_dir, setup=True, force_extract=force_extract
    )
    audit = _audit_client(client, digest, repo)
    evidence = OUT / "poe2_1_0_gem_patch_evidence.json"
    result = compare_client_export(
        client,
        digest,
        baseline=baseline,
        pob_repo=repo,
        client_version=CLIENT_VERSION,
        patch_evidence=evidence if evidence.is_file() else None,
    )
    result.update(audit)
    overlay = make_client_overlay(
        result, previous=previous, base_revision=audit["comparisonPobRevision"]
    )
    previous_digest = previous["provenance"].get("clientGemContentSha256")
    verification = {
        "previousClientGemContentSha256": previous_digest,
        "clientGemContentChanged": previous_digest != audit["clientGemContentSha256"],
        "verifiedGemCount": len(overlay["entries"]),
        "verifiedObservationCount": sum(
            len(entry["changes"]) for entry in overlay["entries"]
        ),
    }
    result["overlayVerification"] = verification
    output = output_dir / "poe2_1_0_client_gems.json"
    report = output_dir / "poe2_1_0_client_gems_report.md"
    write_json(output, result, indent=2, newline=True)
    _write_atomic(report, _report(result))
    if overlay != previous:
        write_json(overlay_path, overlay, newline=True)
    return {
        **audit,
        **_summary(result),
        "overlayPath": str(overlay_path),
        "outputPath": str(output),
        "reportPath": str(report),
        "overlayPolicy": overlay["overlayPolicy"],
        "overlayVerification": verification,
    }


if __name__ == "__main__":
    raise SystemExit(main())
