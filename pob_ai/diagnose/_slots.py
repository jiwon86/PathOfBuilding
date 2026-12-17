"""Same-base equipment counterfactuals shared by core detection and the slot audit."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine, case_refusal
from pob_ai.validate import empty_equipment_slots, share_lost

UNIQUE_RARITIES = {"UNIQUE", "RELIC"}
# 같은 베이스 대체품을 PoB가 비교하지 못하는 슬롯의 거절 코드. 이 슬롯은 사유와 함께 남는다.
_UNCOMPARABLE = frozenset({"unsupported_what_if", "invalid_item", "invalid_slot"})
_ATTRIBUTES = ("Str", "Dex", "Int", "Omni")
_RESISTS = ("FireResist", "ColdResist", "LightningResist", "ChaosResist")
_REQUIREMENTS = (
    *_RESISTS,
    *("Missing" + s for s in _RESISTS),
    *_ATTRIBUTES,
    *("Req" + attr for attr in _ATTRIBUTES),
    "ManaUnreserved",
    "ManaCost",
)


def _requirements(stats: dict[str, Any]) -> dict[str, tuple[float, float]]:
    pairs: dict[str, tuple[float, float]] = {
        s: (stats[s], stats[s] + stats["Missing" + s])
        for s in _RESISTS
        if s in stats and "Missing" + s in stats
    }
    for attr in _ATTRIBUTES:
        if "Req" + attr in stats:
            pairs[attr] = (stats.get(attr, 0), stats["Req" + attr])
    if "ManaUnreserved" in stats:
        pairs["ManaUnreserved"] = (
            stats["ManaUnreserved"],
            max(0, stats.get("ManaCost", 0)),
        )
    if "SpiritUnreserved" in stats:
        pairs["SpiritUnreserved"] = (stats["SpiritUnreserved"], 0)
    return pairs


def _score(
    row: dict[str, Any],
    base: dict[str, Any],
    changed: dict[str, Any],
    metric: str,
    uses_surrounded: bool,
) -> None:
    """측정된 대체품 케이스로 슬롯의 기여도와, 대체품이 깨뜨리는 요구치를 채운다."""
    if uses_surrounded and changed["SurroundedMinimum"] > base["SurroundedMinimum"]:
        row["surrounded_minimum"] = {
            "equipped": base["SurroundedMinimum"],
            "plain_base": changed["SurroundedMinimum"],
        }
    old = _requirements(base)
    broken = []
    for stat, (value, required) in _requirements(changed).items():
        if stat in old and old[stat][0] >= old[stat][1] and value < required:
            broken.append(
                {
                    "stat": stat,
                    "before": old[stat][0],
                    "after": value,
                    "before_required": old[stat][1],
                    "required": required,
                }
            )
    damage, ehp = (
        share_lost(base, changed, metric),
        share_lost(base, changed, "TotalEHP"),
    )
    row.update(
        status="partial" if "unmodelled" in row else "measured",
        damage_loss=damage,
        ehp_loss=ehp,
        breaks=broken,
        contribution=max((v for v in (damage, ehp) if v is not None), default=None),
    )


def slot_audit(
    engine: Engine,
    slots: list[dict[str, Any]],
    metric: str,
    full_dps: bool,
    *,
    core_candidates_only: bool = False,
) -> list[dict[str, Any]]:
    """A refused stand-in remains visible. Only comparable slots receive a contribution score."""
    rows: list[dict[str, Any]] = []
    # 대체품으로 잴 슬롯의 행과 케이스. 한 배치로 재고, 거절된 케이스만 그 슬롯에 사유로 남긴다.
    stand_ins: list[tuple[dict[str, Any], dict[str, Any]]] = []
    empty = set(empty_equipment_slots(slots, game=engine.game))
    uses_surrounded = (
        engine.game == "poe2"
        and engine.modifier_inputs(["uses:Surrounded"])["uses:Surrounded"]
    )
    threshold_stats = ("SurroundedMinimum",) if uses_surrounded else ()
    requirements = (
        (*_REQUIREMENTS, "SpiritUnreserved")
        if engine.profile.has_spirit
        else _REQUIREMENTS
    )
    for slot in slots:
        if not slot["active"]:
            continue
        name, item = slot["name"], slot.get("item")
        if core_candidates_only and (
            not item
            or (
                not uses_surrounded and item["rarity"] not in UNIQUE_RARITIES | {"RARE"}
            )
        ):
            continue
        if not item:
            if name in empty or slot["kind"] in {
                "flask",
                "charm",
                "coin",
                "jewel",
                "abyssal",
            }:
                rows.append({"slot": name, "kind": slot["kind"], "status": "empty"})
            continue
        row = {
            "slot": name,
            "kind": slot["kind"],
            "item": item["name"],
            "base": item["baseName"],
        }
        if item["unsupportedLines"]:
            row["unmodelled"] = item["unsupportedLines"]
        rows.append(row)
        if item.get("changesPassiveTree"):
            row.update(
                status="unsupported",
                reason="Replacing this jewel changes the passive tree.",
            )
            continue
        if item["craftBase"] is None:
            row.update(
                status="unsupported",
                reason="Path of Building makes no rare of this item's base.",
            )
            continue
        stand_ins.append(
            (row, {"item": {"slot": name, "craft": {"base": item["craftBase"]}}})
        )
    if stand_ins:
        # 케이스별 상태로 재므로 PoB가 비교를 거절한 슬롯과 실제로 기여도가 0인 슬롯이 구분된다.
        answer = engine.what_if(
            [case for _, case in stand_ins],
            stats=(metric, "TotalEHP", *requirements, *threshold_stats),
            full_dps=full_dps,
            per_case_status=True,
        )
        base = answer["base"]["stats"]
        for (row, _), result in zip(stand_ins, answer["results"], strict=True):
            reason = case_refusal(result, expected=_UNCOMPARABLE)
            if reason is not None:
                row.update(status="unsupported", reason=reason)
            else:
                _score(row, base, result["stats"], metric, uses_surrounded)

    def priority(row: dict[str, Any]) -> tuple[int, bool, float, str]:
        if row["status"] == "empty":
            return 0, False, 0, row["slot"]
        if row["status"] != "measured" or row.get("contribution") is None:
            return 2, False, 0, row["slot"]
        return 1, bool(row["breaks"]), row["contribution"], row["slot"]

    return sorted(rows, key=priority)
