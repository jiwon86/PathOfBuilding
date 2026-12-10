"""Same-base equipment counterfactuals shared by core detection and the slot audit."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.validate import empty_equipment_slots, share_lost

UNIQUE_RARITIES = {"UNIQUE", "RELIC"}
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
            if name in empty or slot["kind"] in {"flask", "charm", "jewel", "abyssal"}:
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
        # 슬롯별로 호출해야 PoB가 비교를 거절한 슬롯과 실제로 기여도가 0인 슬롯을 구분할 수 있다.
        try:
            result = engine.what_if(
                [{"item": {"slot": name, "craft": {"base": item["craftBase"]}}}],
                stats=(metric, "TotalEHP", *requirements, *threshold_stats),
                full_dps=full_dps,
            )
        except EngineCommandError as error:
            if error.code not in {
                "unsupported_what_if",
                "invalid_item",
                "invalid_slot",
            }:
                raise
            row.update(status="unsupported", reason=error.message)
            continue
        base, changed = result["base"]["stats"], result["results"][0]["stats"]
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

    def priority(row: dict[str, Any]) -> tuple[int, bool, float, str]:
        if row["status"] == "empty":
            return 0, False, 0, row["slot"]
        if row["status"] != "measured" or row.get("contribution") is None:
            return 2, False, 0, row["slot"]
        return 1, bool(row["breaks"]), row["contribution"], row["slot"]

    return sorted(rows, key=priority)
