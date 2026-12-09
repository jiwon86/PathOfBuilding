"""Plan the editable slots, links and existing passive points before the first search round."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from pob_ai.engine import Engine
from pob_ai.search import JEWEL_KINDS, BuildSearchOptions, eligible_cluster_sockets
from pob_ai.search import PriceSource, check_prices, main_link_limit

from .errors import ImproveError


@dataclass(frozen=True)
class UpgradeBudget:
    """Distinct equipment and jewel slots share one limit across all rounds. None is unlimited."""

    max_gear_slots: int | None = 5
    max_flask_slots: int | None = 5
    max_respec_points: int | None = 35
    rounds: int = 2
    preserve_core: bool = True
    scope: str = "moderate"
    prices: PriceSource | None = None
    max_divines: float | None = None
    max_item_divines: float | None = None

    def __post_init__(self) -> None:
        check_prices(self.prices, self.max_divines, self.max_item_divines)
        for name in ("max_gear_slots", "max_flask_slots", "max_respec_points"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 0):
                raise ImproveError(f"{name} must be a non-negative integer or null")
        if type(self.rounds) is not int or self.rounds < 1:
            raise ImproveError("rounds must be a positive integer")

    @classmethod
    def for_scope(cls, scope: str = "moderate", **overrides: Any) -> UpgradeBudget:
        """Construct the requested preset, then apply any explicit limits (including zero)."""
        presets = {
            "surgical": (2, 2, 12, 1),
            "moderate": (5, 5, 35, 2),
            "full": (None, None, None, 2),
        }
        if scope not in presets:
            raise ImproveError(f"unknown upgrade scope {scope!r}")
        gear, flasks, points, rounds = presets[scope]
        return replace(cls(gear, flasks, points, rounds, scope=scope), **overrides)


def main_group(engine: Engine) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    skills = engine.get_skills()
    groups = skills["groups"]
    index = skills["mainSocketGroup"]
    if not 1 <= index <= len(groups):
        raise ImproveError("the build has no selected main skill group")
    return groups[index - 1], groups


def _links(
    group: dict[str, Any], groups: list[dict[str, Any]], slots: dict[str, Any]
) -> int:
    slot = group.get("slot")
    if not slot:
        return 6
    item = slots.get(slot, {}).get("item")
    if item:
        capacity, linked = item["gemSockets"], item["largestLink"]
    elif slot in ("Gloves", "Helmet", "Boots"):
        capacity = linked = 4
    elif slot.startswith("Weapon"):
        capacity = linked = 3
    elif slot == "Body Armour":
        capacity = linked = 6
    else:
        capacity = linked = 0
    occupied = sum(
        gem["enabled"]
        for other in groups
        if other["index"] != group["index"]
        and other.get("slot") == slot
        and other["enabled"]
        and not other.get("source")
        for gem in other["gems"]
    )
    return max(0, min(linked, capacity - occupied))


def _select(
    ordered: list[str], required: set[str], limit: int | None
) -> tuple[str, ...]:
    if required.difference(ordered) or (limit is not None and len(required) > limit):
        raise ImproveError(
            f"cannot remove the ruled-out items within the slot budget and locks: {sorted(required)}"
        )
    ranked = [s for s in ordered if s in required] + [
        s for s in ordered if s not in required
    ]
    return tuple(ranked[:limit])


def plan_search(
    engine: Engine,
    budget: UpgradeBudget,
    options: BuildSearchOptions,
    initial: set[int],
    pins: frozenset[str],
    links: int | None,
    *,
    audit: dict[str, Any],
) -> tuple[BuildSearchOptions, dict[str, Any]]:
    group, groups = main_group(engine)
    slots = {s["name"]: s for s in engine.item_slots()}
    core = audit.get("core_locks", {"slots": [], "passives": [], "gems": []})
    protected = (
        set(pins)
        | set(options.jewels.locked)
        | set(options.tree.locked_sockets)
        | set(options.pinned_flasks)
    )
    protected.update(s["slot"] for s in core["slots"])
    package_flasks = (
        options.endgame and slots["Belt"].get("item", {}).get("title") == "Mageblood"
    )
    if not package_flasks:
        protected.update(s["name"] for s in slots.values() if s.get("flaskPermanent"))
    protected.update(
        s["name"]
        for s in slots.values()
        if s.get("flaskActive") and s.get("item", {}).get("type") == "Tincture"
    )
    protected.update(
        s["parent"] for s in slots.values() if s["name"] in protected and "parent" in s
    )
    pinned_flasks = frozenset(
        s for s in protected if slots.get(s, {}).get("kind") in ("flask", "charm")
    )
    locked = set(options.tree.locked) | {p["id"] for p in core["passives"]}
    locked.update(
        s["nodeId"]
        for s in slots.values()
        if s["name"] in protected and s["active"] and "nodeId" in s and "item" in s
    )
    kept = options.supports.kept | {g["name"] for g in core["gems"]}
    if kept & options.supports.excluded:
        raise ImproveError(
            f"supports are both kept and ruled out: {sorted(kept & options.supports.excluded)}"
        )
    if budget.max_respec_points is not None:
        refundable: set[int] = set()
        for branch in audit["branch_audit"]["weakest"]:
            nodes = set(branch["nodes"])
            if (
                nodes.isdisjoint(locked)
                and len(refundable | nodes) <= budget.max_respec_points
            ):
                refundable.update(nodes)
        locked.update(initial - refundable)
    if locked & options.tree.excluded:
        raise ImproveError(
            f"cannot refund ruled-out passives within the budget and locks: {sorted(locked & options.tree.excluded)}"
        )

    gear: list[str] = []
    flasks: list[str] = []
    required_gear: set[str] = set()
    required_flasks: set[str] = set()
    for row in audit["slot_audit"]:
        name, kind = row["slot"], row["kind"]
        if (
            kind in ("flask", "charm")
            and "flasks" in options.parts
            and name in options.flasks.slots
        ):
            ranked, required, excludes = (
                flasks,
                required_flasks,
                options.flasks.excluded_uniques,
            )
        elif (
            kind in JEWEL_KINDS
            and "jewels" in options.parts
            and (options.jewels.slots is None or name in options.jewels.slots)
        ):
            ranked, required, excludes = (
                gear,
                required_gear,
                options.jewels.excluded_uniques,
            )
        elif (
            kind == "equipment"
            and "gear" in options.parts
            and name in options.gear.slots
        ):
            ranked, required, excludes = (
                gear,
                required_gear,
                options.gear.excluded_uniques,
            )
        else:
            continue
        item = slots[name].get("item", {})
        if item.get("rarity") in {"UNIQUE", "RELIC"} and item.get("title") in excludes:
            required.add(name)
        if name in protected:
            continue
        if package_flasks and name == "Belt":
            ranked.append(name)
            continue
        if not slots[name].get("flaskReplacementSupported", True):
            if package_flasks and kind == "flask":
                ranked.append(name)
            continue
        if row["status"] == "empty" or (
            row["status"] == "measured" and row["contribution"] is not None
        ):
            ranked.append(name)

    clusters = (
        options.clusters
        if budget.scope != "surgical"
        and "tree" in options.parts
        and "jewels" in options.parts
        else None
    )
    if clusters is not None:
        refunds = (
            clusters.max_refunds
            if budget.max_respec_points is None
            else min(clusters.max_refunds, budget.max_respec_points)
        )
        clusters = replace(clusters, max_refunds=refunds)
        points = engine.summary()["points"]
        for node in eligible_cluster_sockets(
            engine,
            replace(
                options.tree,
                locked=frozenset(locked),
                locked_sockets=options.tree.locked_sockets | protected,
            ),
            clusters,
        ):
            slot = node["slot"]
            if node["pathDist"] + 1 > points["available"] - points["used"] + refunds:
                continue
            if options.jewels.slots is None or slot in options.jewels.slots:
                if slot in gear:
                    gear.remove(slot)
                gear.insert(0, slot)
                break
    chosen = _select(gear, required_gear, budget.max_gear_slots)
    flask_slots = _select(flasks, required_flasks, budget.max_flask_slots)
    equipment = tuple(s for s in chosen if slots[s]["kind"] == "equipment")
    jewels = frozenset(s for s in chosen if slots[s]["kind"] in JEWEL_KINDS)
    restricted = budget.max_gear_slots is not None or options.jewels.slots is not None
    unselected = {
        s
        for s, row in slots.items()
        if row["kind"] in JEWEL_KINDS and row["active"] and s not in jewels
    }
    socket_locks = frozenset(protected | unselected)
    if links is not None and not 1 <= links <= 6:
        raise ImproveError("links must be between 1 and 6")
    if engine.profile.equipment_links_skills:
        selected_links = _links(group, groups, slots) if links is None else links
    else:
        selected_links = main_link_limit(
            engine, links or 1 + engine.profile.max_supports
        )
    parts = tuple(
        p
        for p in options.parts
        if p != "supports"
        or not group.get("source")
        or not engine.profile.equipment_links_skills
        and selected_links > 1
    )
    if not parts:
        raise ImproveError(
            "the main skill is granted by an item or passive and has no editable links"
        )
    opts = replace(
        options,
        parts=parts,
        rounds=budget.rounds,
        pinned_flasks=pinned_flasks,
        skip_unmeasurable_flasks=True,
        supports=replace(
            options.supports,
            kept=kept,
            links=selected_links,
            exceptional=options.supports.exceptional
            or any(
                g.get("exceptional") and g["enabled"] and g["support"]
                for g in group["gems"]
            ),
        ),
        gear=replace(options.gear, slots=equipment),
        clusters=clusters,
        flasks=replace(options.flasks, slots=flask_slots),
        jewels=replace(
            options.jewels,
            slots=jewels if restricted else None,
            locked=socket_locks,
            stand_in=options.jewels.stand_in and not restricted,
        ),
        tree=replace(
            options.tree,
            preserve_passive_utility=(
                budget.preserve_core and options.tree.preserve_passive_utility
            ),
            search_bloodline=options.tree.search_bloodline
            and not (
                budget.preserve_core
                and engine.summary()["secondaryAscendClassName"] != "None"
            ),
            locked=frozenset(locked),
            locked_sockets=socket_locks,
            socket_jewel=None if restricted else options.tree.socket_jewel,
        ),
    )
    return opts, {
        "gear_slots": list(equipment),
        "flask_slots": list(flask_slots),
        "jewel_slots": sorted(jewels),
        "allow_new_jewel_sockets": not restricted,
        "links": selected_links,
        "exceptional_supports": opts.supports.exceptional,
        "parts": list(parts),
        "refundable": sorted(initial - locked),
        "protected_slots": sorted(protected),
        "core": core,
        "unmeasurable_flask_slots": [
            s
            for s, row in slots.items()
            if row.get("flaskReplacementSupported") is False
        ],
    }
