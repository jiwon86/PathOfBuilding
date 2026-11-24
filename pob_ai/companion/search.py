"""본체의 패시브·링크와 용병의 합법 장비를 같은 파티 점수로 탐색한다."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Any

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.search import EQUIPMENT_SLOTS, socket_space

from .equipment import gear_options, rare
from .pair import honest_boss, measure_pair
from .rules import CompanionError, IneligiblePair, MercenaryRules

LINKS = ("Flame Link", "Destructive Link", "Protective Link")


@dataclass(frozen=True)
class CompanionOptions:
    max_trials: int = 64
    ascendancy_points: int = 8
    require_safe_link: bool = False
    permanent_less_damage: int | None = None
    mercenary_skills: tuple[str, ...] = ()
    mercenary_items: Mapping[str, Sequence[dict[str, Any]]] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        if not 1 <= self.max_trials <= 256 or not 1 <= self.ascendancy_points <= 8:
            raise CompanionError("use 1–256 trials and 1–8 ascendancy points")
        if (
            self.permanent_less_damage is not None
            and not 0 <= self.permanent_less_damage < 100
        ):
            raise CompanionError(
                "permanent hire damage reduction must be 0 through 99 percent"
            )
        if any(slot not in EQUIPMENT_SLOTS for slot in self.mercenary_items):
            raise CompanionError(
                "mercenary candidate items must name native equipment slots"
            )


@dataclass(frozen=True)
class Move:
    actor: str
    action: str
    label: str
    value: Any
    slot: str = ""
    unlock: tuple[int, ...] = ()


def _main(engine: Engine) -> tuple[dict[str, Any], int, dict[str, Any]]:
    skills = engine.get_skills()
    group = skills["groups"][skills["mainSocketGroup"] - 1]
    gems = [
        (i, g)
        for i, g in enumerate(group["gems"], 1)
        if g["enabled"] and not g["support"]
    ]
    if len(gems) != 1 or group.get("source"):
        raise CompanionError("select a socket group with one active main gem")
    return group, *gems[0]


def _add_group(engine: Engine, names: Sequence[str], level: int) -> None:
    groups = engine.get_skills()["groups"]
    if any(
        g["name"] == names[0]
        for row in groups
        if row["enabled"]
        for g in row["gems"]
        if g["enabled"]
    ):
        raise IneligiblePair("skill already in use")
    free, _ = socket_space(engine.item_slots(), groups)
    slot = next(
        (
            s
            for s, size in sorted(free.items(), key=lambda p: p[1])
            if size >= len(names)
        ),
        None,
    )
    if not slot:
        raise IneligiblePair("no free linked sockets for the skill group")
    engine.add_skill_groups(
        [{"slot": slot, "gems": [{"name": name, "level": level} for name in names]}]
    )


def _select_link(leader: Engine) -> None:
    groups = leader.get_skills()["groups"]
    links = [
        row
        for row in groups
        if row["enabled"]
        and any(g["name"] in LINKS and g["enabled"] for g in row["gems"])
    ]
    if not links:
        _add_group(leader, [LINKS[0]], 12)
        links = [leader.get_skills()["groups"][-1]]
    if len(links) != 1:
        raise CompanionError("choose one enabled leader link group")
    leader.select_skill_group(links[0]["index"])


def _allocate(engine: Engine, ids: Sequence[int]) -> None:
    if not ids:
        return
    allocated = {n["id"] for n in engine.nodes(allocated=True, ascendancy="Luminary")}
    for node in ids:
        if node not in allocated:
            engine.allocate(node)
            allocated.update(
                n["id"] for n in engine.nodes(allocated=True, ascendancy="Luminary")
            )


def _clear_ascendancy(engine: Engine) -> None:
    keep = [
        n
        for n in engine.nodes(allocated=True)
        if n.get("ascendancy") != "Luminary"
        and n["type"] not in ("ClassStart", "AscendClassStart")
    ]
    engine.set_tree(
        [n["id"] for n in keep],
        {n["id"]: n["selectedEffect"] for n in keep if n.get("selectedEffect")},
    )


def _points(engine: Engine) -> int:
    return int(engine.summary()["points"]["ascendancyUsed"])


def _normal_passives(engine: Engine, actor: str) -> list[Move]:
    nodes = [
        n
        for n in engine.nodes(
            allocated=False, types=["Normal", "Notable"], max_path_dist=3, paths=True
        )
        if not n.get("ascendancy") and n.get("path") and not n.get("unsupported")
    ]
    if not nodes:
        return []
    stats = [
        "Life",
        "TotalEHP",
        "ManaRegenRecovery" if actor == "leader" else "CombinedDPS",
    ]
    batch = engine.what_if([{"addNodes": n["path"]} for n in nodes], stats=stats)
    base = batch["base"]["stats"]

    def value(pair: tuple[dict[str, Any], dict[str, Any]]) -> float:
        node, result = pair
        s = result["stats"]
        return sum(s.get(k, 0) / max(1, base.get(k, 0)) - 1 for k in stats) / len(
            node["path"]
        )

    ordered = sorted(zip(nodes, batch["results"]), key=value, reverse=True)
    return [Move(actor, "passive", n["name"], n["id"]) for n, _ in ordered[:3]]


def _name(spec: dict[str, Any]) -> str:
    if "unique" in spec:
        return str(spec["unique"])
    if "raw" in spec:
        return str(spec["raw"]).splitlines()[1]
    return str(spec["craft"]["base"])


def _gear_moves(
    gear: dict[str, list[dict[str, Any]]],
    owner: str,
    unlock: dict[str, int],
    synergy: int,
) -> Iterator[Move]:
    groups = []
    for slot, items in gear.items():
        moves = []
        for item in items:
            unique = "unique" in item or str(item.get("raw", "")).upper().startswith(
                ("RARITY: UNIQUE", "RARITY: RELIC")
            )
            if owner == "mercenary" and unique and slot not in unlock:
                continue
            ids = (unlock[slot],) if owner == "mercenary" and unique else ()
            move = Move(owner, "equip", f"{slot} / {_name(item)}", item, slot, ids)
            moves.append(move)
            if unique and synergy not in ids:
                moves.append(
                    Move(
                        owner,
                        "equip",
                        move.label + " + ascendancy synergy",
                        item,
                        slot,
                        (*ids, synergy),
                    )
                )
        groups.append(moves)
    for row in zip_longest(*groups):
        yield from (m for m in row if m is not None)


def _eligible(engine: Engine) -> None:
    skills = engine.get_skills(applied_supports=True)
    slots = engine.item_slots()
    if socket_space(slots, skills["groups"])[1]:
        raise IneligiblePair("linked gems exceed the equipped socket capacity")
    evaluated = engine.evaluate(
        [
            "Str",
            "Dex",
            "Int",
            "ReqStr",
            "ReqDex",
            "ReqInt",
            "ManaUnreserved",
            "LifeUnreserved",
        ]
    )
    if evaluated["mainSkill"]["disabled"]:
        raise IneligiblePair(
            evaluated["mainSkill"].get("disableReason", "main skill disabled")
        )
    stats = evaluated["stats"]
    if not skills.get("ignoreAttributeRequirements") and any(
        stats.get("Req" + k, 0) > stats.get(k, 0) for k in ("Str", "Dex", "Int")
    ):
        raise IneligiblePair("equipment or gem attribute requirements exceed the build")
    # CalcPerform은 최대 마나가 0인 혈마법 빌드에서 ManaUnreserved 출력을 생략한다.
    if stats.get("ManaUnreserved", 0) < 0 or stats.get("LifeUnreserved", 0) <= 0:
        raise IneligiblePair("reservation exceeds available resources")
    summary = engine.summary()
    if summary["points"]["used"] > summary["points"]["available"]:
        raise IneligiblePair("passive point budget exceeded")
    if any(
        row.get("item", {}).get("requirements", {}).get("level", 0) > summary["level"]
        for row in slots
        if row["active"]
    ):
        raise IneligiblePair("equipment level exceeds the character level")


def _try_move(actor: Engine, move: Move) -> None:
    if move.action == "equip":
        result = actor.equip(move.slot, **move.value)
        if result.get("displaced") or result.get("deallocated"):
            raise IneligiblePair("equipment displaces another slot or passive")
    elif move.action == "passive":
        actor.allocate(move.value)
    elif move.action == "group":
        _add_group(actor, move.value, 12)
    elif move.action in ("main", "support"):
        group, index, gem = _main(actor)
        if move.action == "support":
            if any(g["name"] == move.value for g in group["gems"]):
                raise IneligiblePair("support already linked")
            index = len(group["gems"]) + 1
        actor.change_gem(group["index"], index, move.value, level=min(gem["level"], 18))


def optimize_companion(
    leader: Engine,
    mercenary: Engine,
    options: CompanionOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """두 준비된 빌드를 공최적화하고 재수입 가능한 두 코드를 반환한다. 실패하면 입력을 복구한다."""
    if leader is mercenary:
        raise CompanionError("use separate engines for the two actors")
    options = options or CompanionOptions()
    original = [(e, e.save_xml(), e.summary()["name"]) for e in (leader, mercenary)]
    try:
        return _optimize(leader, mercenary, options, progress)
    except Exception:
        for actor, xml, name in original:
            actor.load_xml(xml, name)
        raise


def _optimize(
    leader: Engine,
    mercenary: Engine,
    options: CompanionOptions,
    progress: Callable[[str], None] | None,
) -> dict[str, Any]:
    if leader.summary()["ascendClassName"] != "Luminary":
        raise CompanionError("the leader must be a Scion with the Luminary ascendancy")
    for engine in (leader, mercenary):
        honest_boss(engine)
    _select_link(leader)
    asc = leader.nodes(ascendancy="Luminary")
    noble = next(n for n in asc if "You can hire a Mercenary permanently" in n["stats"])
    oath = next(
        n for n in asc if any("owner does not also die" in t for t in n["stats"])
    )
    mandatory = (
        (noble["id"], oath["id"]) if options.require_safe_link else (noble["id"],)
    )
    _allocate(leader, mandatory)
    if _points(leader) > options.ascendancy_points:
        _clear_ascendancy(leader)
        _allocate(leader, mandatory)
    if _points(leader) > options.ascendancy_points:
        raise CompanionError(
            "required permanent hire and link protection exceed the ascendancy budget"
        )
    unlock = {}
    arms = next(n["id"] for n in asc if any("more Damage for" in t for t in n["stats"]))
    glory = next(
        n["id"]
        for n in asc
        if any("your Link Skill Buffs on your Mercenary" in t for t in n["stats"])
    )
    for node in asc:
        if any("can equip Unique" in t for t in node["stats"]):
            rules = MercenaryRules.from_nodes(
                [dict(noble, allocated=True), dict(node, allocated=True)]
            )
            unlock.update(dict.fromkeys(rules.unique_slots, node["id"]))
    # 처음부터 장착된 금지 아이템은 실제 희귀 대안으로 교체하며 결과에 기록한다.
    repairs: list[str] = []
    starting_uniques = {
        row["name"]: {"raw": mercenary.get_item(row["name"])["item"]["raw"]}
        for row in mercenary.item_slots()
        if row["active"]
        and row["name"] in unlock
        and row.get("item", {}).get("rarity") in ("UNIQUE", "RELIC")
    }

    def repair_equipment() -> list[str]:
        rules = MercenaryRules.from_nodes(
            leader.nodes(allocated=True, ascendancy="Luminary")
        )
        repaired = []
        for row in mercenary.item_slots():
            if row.get("item") and row["active"]:
                try:
                    rules.unique_equipment([row])
                except IneligiblePair:
                    slot = row["name"]
                    if slot in EQUIPMENT_SLOTS:
                        result = mercenary.equip(slot, **rare(mercenary, slot))
                    else:
                        result = mercenary.unequip(slot)
                    if result.get("displaced") or result.get("deallocated"):
                        raise IneligiblePair(
                            "replacing illegal gear would displace another slot or passive"
                        )
                    repaired.append(slot)
        return repaired

    repairs.extend(repair_equipment())
    _eligible(leader)
    _eligible(mercenary)

    def measure() -> dict[str, Any]:
        return measure_pair(
            leader, mercenary, permanent_less_damage=options.permanent_less_damage
        )

    best = measure()
    start_score = best["score"]

    def rank(result: dict[str, Any]) -> tuple[bool, float, float]:
        shortfall = sum(
            min(0.0, v)
            for group in ("recoveryAfterLink", "mercenaryRecoveryAfterSkill")
            for v in result[group].values()
        )
        return result["sustainable"], shortfall, result["score"]

    names = tuple(e.summary()["name"] for e in (leader, mercenary))

    def snapshot() -> tuple[str, str]:
        return leader.save_xml(), mercenary.save_xml()

    def restore(state: tuple[str, str]) -> None:
        for engine, xml, name in zip((leader, mercenary), state, names):
            engine.load_xml(xml, name)

    current = snapshot()
    leader_items = gear_options(
        leader, ("Helmet", "Amulet", "Weapon 1", "Ring 1", "Body Armour"), leader=True
    )
    merc_items = gear_options(
        mercenary,
        (
            "Weapon 1",
            "Ring 1",
            "Amulet",
            "Helmet",
            "Body Armour",
            "Gloves",
            "Boots",
            "Belt",
            "Weapon 2",
            "Ring 2",
        ),
        leader=False,
    )
    for slot, extra in options.mercenary_items.items():
        merc_items[slot] = [*extra, *merc_items[slot]]
    for slot, old in starting_uniques.items():
        if slot in repairs:
            merc_items[slot].insert(0, old)
    log: list[dict[str, Any]] = []

    def lanes() -> tuple[Iterator[Move], ...]:
        nodes = leader.nodes(ascendancy="Luminary")
        asc_moves = (
            Move("leader", "ascendancy", n["name"], None, unlock=(n["id"],))
            for n in nodes
            if not n["allocated"] and n["type"] == "Notable"
        )
        upkeep = [
            Move(actor, action, name, (name,) if action == "group" else name)
            for actor, sufficient in (
                ("leader", best["linkSustainable"]),
                ("mercenary", best["mercenarySustainable"]),
            )
            if not sufficient
            for action, name in (("group", "Clarity"), ("support", "Inspiration"))
        ]
        return (
            iter(upkeep),
            asc_moves,
            iter([Move("leader", "main", name, name) for name in LINKS]),
            _gear_moves(merc_items, "mercenary", unlock, arms),
            iter(
                [
                    Move("leader", "group", " + ".join(g), g)
                    for g in (
                        ("Anger",),
                        ("Determination",),
                        ("Elemental Weakness", "Blasphemy"),
                        ("Clarity",),
                    )
                ]
            ),
            iter(
                [Move("mercenary", "main", s, s) for s in options.mercenary_skills]
                + [
                    Move("mercenary", "support", s, s)
                    for s in (
                        "Added Lightning Damage",
                        "Faster Casting",
                        "Elemental Focus",
                        "Faster Attacks",
                    )
                ]
            ),
            _gear_moves(leader_items, "leader", {}, glory),
            iter(_normal_passives(leader, "leader")),
            iter(_normal_passives(mercenary, "mercenary")),
            iter(
                [Move("leader", "support", s, s) for s in ("Inspiration", "Lifetap")]
                + [Move("mercenary", "group", s, (s,)) for s in ("Vitality", "Wrath")]
            ),
        )

    dirty = False
    while len(log) < options.max_trials:
        improved = False
        for row in zip_longest(*lanes()):
            for move in row:
                if move is None or len(log) >= options.max_trials:
                    continue
                if dirty:
                    restore(current)
                dirty = True
                entry = {
                    "actor": move.actor,
                    "action": move.action,
                    "choice": move.label,
                }
                log.append(entry)
                if progress:
                    progress(
                        f"{len(log)}/{options.max_trials} {move.actor}: {move.label}"
                    )
                try:
                    _allocate(leader, move.unlock)
                    if _points(leader) > options.ascendancy_points:
                        _clear_ascendancy(leader)
                        _allocate(leader, (*mandatory, *move.unlock))
                        if _points(leader) > options.ascendancy_points:
                            raise IneligiblePair("ascendancy point budget exceeded")
                        entry["replacedLockedGear"] = repair_equipment()
                    actor = leader if move.actor == "leader" else mercenary
                    if actor is mercenary and move.action == "equip":
                        item = actor.item_candidates(move.slot, [move.value])[0]
                        rules = MercenaryRules.from_nodes(
                            leader.nodes(allocated=True, ascendancy="Luminary")
                        )
                        if not item["fits"]:
                            raise IneligiblePair(
                                "item does not fit the current weapon or slot"
                            )
                        rules.unique_equipment(
                            [{"name": move.slot, "active": True, "item": item}]
                        )
                    _try_move(actor, move)
                    _eligible(actor)
                    if move.unlock:
                        _eligible(mercenary)
                    result = measure()
                except IneligiblePair as exc:
                    entry["rejected"] = str(exc)
                    continue
                except EngineCommandError as exc:
                    if exc.code not in (
                        "invalid_argument",
                        "invalid_item",
                        "invalid_tree",
                        "invalid_gem",
                    ):
                        raise
                    entry["rejected"] = exc.message
                    continue
                entry.update(score=result["score"], sustainable=result["sustainable"])
                if rank(result) > rank(best):
                    best, current = result, snapshot()
                    entry["accepted"] = True
                    dirty = False
                    improved = True
            if len(log) >= options.max_trials:
                break
        if dirty:
            restore(current)
            dirty = False
        if not improved:
            break
    if not best["sustainable"]:
        raise CompanionError(
            f"the trial budget produced no sustainable pair, recovery after link and mercenary skill: {best['recoveryAfterLink']}, {best['mercenaryRecoveryAfterSkill']}"
        )
    best.update(
        baselineScore=start_score,
        ascendancyPoints=_points(leader),
        trials=log,
        repairedSlots=repairs,
        unsupportedItemLines={
            owner: actor.diagnostics()["unsupported"]["items"]
            for owner, actor in (("leader", leader), ("mercenary", mercenary))
        },
        leader_code=leader.export_code(),
        mercenary_code=mercenary.export_code(),
    )
    best["notes"].append(
        "The second PoB character models the hireling's skill and base stats. Its supplied or generated seed sets those values."
    )
    return best
