"""Compare local PoE 2 client gems and a provenance-matched PoB bundle."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import gzip
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any
import unicodedata

from pob_ai.web.db_diff import diff_entity, entry_direction

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "pob_ai" / "out"
EXTRACTOR = Path(__file__).with_name("ggpk_gems_extract.mjs")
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
                    if before:
                        match["comparisonStatus"] = "compared"
                        match["fieldCount"] = len(before)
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
        },
    }


def _read_json(path: Path) -> tuple[dict, str]:
    payload = (
        gzip.decompress(path.read_bytes())
        if path.suffix == ".gz"
        else path.read_bytes()
    )
    return json.loads(payload), sha256(payload).hexdigest()


def _git_blob(repo: Path, revision: str, path: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
        raise ValueError("baseline sourceRevision must be a full Git commit hash")
    return subprocess.run(
        ["git", "-C", str(repo), "show", f"{revision}:{path}"],
        check=True,
        capture_output=True,
        timeout=120,
    ).stdout.replace(b"\r\n", b"\n")


def _write_atomic(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
        except BaseException:
            stream.close()
            temporary.unlink()
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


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
    directions = coverage["directions"]
    compared = coverage["comparisonStatuses"].get("compared", 0)
    lines = [
        "# PoE 2 젬 수치 비교",
        "",
        f"기준 PoB {meta['pobVersion']} · 트리 {meta['treeVersion']} · {meta['sourceRevision']}",
        f"비교 대상 로컬 PoE 2 {result['provenance']['clientVersion']} 클라이언트",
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
        "## 대표 수치 변화",
        "",
    ]
    evidence = result.get("patchEvidence", {})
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


def main(argv: list[str] | None = None) -> int:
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
    parser.add_argument("--runtime-dir", type=Path, default=OUT / "ggpk-extractor")
    parser.add_argument(
        "--patch-evidence", type=Path, help="검토한 공식 패치 근거 JSON"
    )
    parser.add_argument("--out", type=Path, default=OUT / "poe2_1_0_client_gems.json")
    parser.add_argument(
        "--report", type=Path, default=OUT / "poe2_1_0_client_gems_report.md"
    )
    args = parser.parse_args(argv)

    manifest, _ = _read_json(args.baseline / "manifest.json")
    details, details_digest = _read_json(args.baseline / "gems.json.gz")
    if manifest["files"]["gems"]["sha256"] != details_digest:
        raise ValueError("baseline gem export SHA-256 does not match its manifest")
    index, index_digest = _read_json(args.baseline / "index.json.gz")
    if manifest["files"]["index"]["sha256"] != index_digest:
        raise ValueError("baseline index SHA-256 does not match its manifest")
    offered = {
        row["id"]
        for row in index["gems"]
        if not row.get("fromTree") and not row.get("fromItem")
    }
    revision = manifest["sourceRevision"]
    raw_gems = _git_blob(args.pob_repo, revision, "src/Data/Gems.lua")
    identities = parse_pob_identities(raw_gems.decode("utf-8"))
    constants = {}
    for kind in ("act", "sup"):
        for attribute in ("str", "dex", "int"):
            source_path = f"src/Data/Skills/{kind}_{attribute}.lua"
            lua = _git_blob(args.pob_repo, revision, source_path).decode("utf-8")
            for effect_id, values in parse_pob_constants(lua).items():
                if effect_id in constants:
                    # A repeated effect ID in a separate generated source is ambiguous.
                    constants[effect_id] = {}
                else:
                    constants[effect_id] = values

    if args.client:
        client, client_digest = _read_json(args.client)
    else:
        with TemporaryDirectory(prefix="pob-gems-extract-") as directory:
            client_path = Path(directory) / "client.json"
            subprocess.run(
                [
                    "node",
                    str(EXTRACTOR),
                    "--archive",
                    str(args.archive),
                    "--schema",
                    str(args.runtime_dir / "schema.min.json"),
                    "--runtime-dir",
                    str(args.runtime_dir),
                    "--out",
                    str(client_path),
                ],
                check=True,
                timeout=900,
            )
            client, client_digest = _read_json(client_path)

    result = {
        "schemaVersion": 1,
        "game": "poe2",
        "provenance": {
            "clientVersion": args.client_version,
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
        ),
    }
    if args.patch_evidence:
        evidence, _ = _read_json(args.patch_evidence)
        attach_patch_evidence(result, evidence)
    _write_atomic(
        args.out,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
    )
    _write_atomic(args.report, _report(result))
    print(
        json.dumps(
            {
                key: value
                for key, value in result["coverage"].items()
                if key != "fieldObservations"
            },
            ensure_ascii=False,
        )
    )
    print(args.out)
    print(args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
