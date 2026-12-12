"""Build and measure causal hypotheses on an isolated copy of the loaded PoB character."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from itertools import zip_longest
from typing import Any

from pob_ai.engine import Engine, EngineCommandError, case_refusal
from pob_ai.search import (
    BuildSearchOptions,
    Goal,
    Requirement,
    balanced_goal,
    best_life_reservation,
    package_is_sustainable,
    socket_space,
)
from pob_ai.validate import honest_combat_config, nothing_assumed, temporary_flask_slots

from ._synergy_graph import (
    GENERATION,
    GUARDS,
    PER_EMPTY,
    RESERVED,
    UTILITY,
    Graph,
    Modifier,
)
from .errors import DiscoverError
from ._synergy_puzzles import Puzzle, placements
from .interactions import InteractionIndex
from .portfolio import Archetype, PortfolioEntry, _apply
from .reasons import explicit_lines

_UNAVAILABLE = {
    "invalid_slot",
    "invalid_tree",
    "invalid_item",
    "invalid_argument",
    "unsupported_modifier",
}


@dataclass(frozen=True)
class SynergyPiece:
    name: str
    role: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    archetype: Archetype
    evidence: str


@dataclass(frozen=True)
class SynergyBundle:
    archetype: Archetype
    requirements: tuple[Requirement, ...]
    roles: tuple[SynergyPiece, ...]
    causal_chain: tuple[str, ...]
    baseline_fitness: float
    bundle_fitness: float
    piece_gains: Mapping[str, float]
    synergy_excess: float
    sustained_flasks: Mapping[str, float]
    measured_stats: Mapping[str, float] = field(default_factory=dict)
    without_piece: Mapping[str, Mapping[str, float]] = field(default_factory=dict)

    def with_requirements(self, goal: Goal) -> Goal:
        requirements = list(goal.requirements)
        for r in self.requirements:
            same = [
                s
                for s in requirements
                if s.stats == r.stats and isinstance(s.minimum, (int, float))
            ]
            if any(float(s.minimum) >= float(r.minimum) for s in same):
                continue
            requirements = [s for s in requirements if s not in same]
            requirements.append(r)
        return replace(goal, requirements=tuple(requirements))


@dataclass(frozen=True)
class SynergyOptions:
    query: str | None = None
    topic: str | None = None
    limit: int = 8
    max_probes: int = 54
    search: BuildSearchOptions | None = None

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= 25 or not 1 <= self.max_probes <= 200:
            raise DiscoverError("limit must be 1–25 and max_probes 1–200")
        if any(
            value is not None and not value.strip()
            for value in (self.query, self.topic)
        ):
            raise DiscoverError("query and topic must contain search text")


@dataclass(frozen=True)
class SynergySurvey:
    bundles: tuple[SynergyBundle, ...]
    probes: int
    rejected: Mapping[str, int]


def _join(pieces: Iterable[SynergyPiece]) -> Archetype:
    names: list[str] = []
    skills: list[Mapping[str, Any]] = []
    supports: list[str] = []
    passives: list[str | int] = []
    items: dict[str, Mapping[str, Any]] = {}
    ascendancy = bloodline = None
    for piece in pieces:
        arch = piece.archetype
        if any(
            slot in items and items[slot] != spec for slot, spec in arch.items.items()
        ):
            raise DiscoverError("conflicting item slots")
        if (ascendancy and arch.ascendancy and ascendancy != arch.ascendancy) or (
            bloodline and arch.bloodline and bloodline != arch.bloodline
        ):
            raise DiscoverError("incompatible ascendancies")
        ascendancy, bloodline = (
            arch.ascendancy or ascendancy,
            arch.bloodline or bloodline,
        )
        names.append(piece.name)
        items.update(arch.items)
        skills.extend(arch.skills)
        supports.extend(arch.supports)
        passives.extend(arch.passives)
    return Archetype(
        " + ".join(names),
        ascendancy,
        bloodline,
        items,
        tuple(skills),
        tuple(dict.fromkeys(passives)),
        supports=tuple(dict.fromkeys(supports)),
    )


@dataclass(frozen=True)
class _Plan:
    pieces: tuple[SynergyPiece, ...]
    reservation: str | None = None
    socket_item: SynergyPiece | None = None
    flask: str | None = None
    activation: str | None = None
    dependency: Mapping[str, Any] | None = None
    stack: str | None = None
    payoff_line: int | None = None
    puzzle: Puzzle | None = None


def _stat(slot: str) -> str:
    return slot.replace(" ", "") + "MinUptime"


def _gaps(slots: list[dict[str, Any]]) -> dict[str, bool]:
    return {
        s["name"]: False
        for s in slots
        if s["kind"] == "flask" and s.get("flaskActive") and not s.get("flaskSustained")
    }


class _Probes:
    def __init__(
        self,
        engine: Engine,
        graph: Graph,
        goal: Goal,
        search: BuildSearchOptions | None,
    ) -> None:
        self.engine, self.graph, self.goal = engine, graph, goal
        search = search or BuildSearchOptions()
        self.options = replace(
            search, parts=("tree",) if "tree" in search.parts else (), honest=True
        )
        summary = engine.summary()
        self.name = summary["name"]
        if summary["levelAutoMode"]:
            engine.set_level(summary["level"])
        config = nothing_assumed(engine.get_config()["changed"])["config"]
        engine.set_config(
            {**config, **honest_combat_config(engine.game)}, custom_mods=""
        )
        self.seed = engine.save_xml()
        self.use_sustained_flasks()
        main_skill = engine.evaluate([])["mainSkill"]
        self.main = main_skill.get("name")
        if not self.main or main_skill["disabled"]:
            raise DiscoverError("the seed needs a usable main skill")
        self.before = engine.evaluate(["LifeUnreserved", "ChaosMaximumHitTaken"])[
            "stats"
        ]
        self.baseline = self.fitness()
        self.gems = [
            g
            for g in engine.gems(types=True, requirements=True)
            if g["name"] not in self.options.supports.excluded
        ]
        self.secondary = (
            {a["name"] for a in engine.classes()["secondaryAscendancies"]}
            if engine.profile.has_bloodline
            else set()
        )
        self.flask_slot = next(
            (
                s
                for s in engine.profile.flask_slots
                if s not in self.options.tree.locked_sockets
            ),
            None,
        )
        self.singles: dict[tuple[str | None, str], float] = {}
        self.backgrounds: dict[str | None, tuple[str, float, dict[str, Any]]] = {
            None: (self.seed, self.baseline, self.before)
        }
        self.charge_routes: dict[tuple[str, str], list[SynergyPiece]] = {}
        self.socket_demand: dict[str, int] = {}
        for group in engine.get_skills()["groups"]:
            if group.get("slot") and not group.get("source"):
                self.socket_demand[group["slot"]] = max(
                    self.socket_demand.get(group["slot"], 0), len(group["gems"])
                )
        keys = {
            "support:" + m.name
            for effects in graph.scaling.values()
            for m, _ in effects
            if m.row["kind"] == "support"
        }
        self.applies = engine.modifier_inputs(sorted(keys))
        self.stack_items: dict[str, dict[str, Any]] = {}
        available = {
            s["nodeId"]: s["name"]
            for s in engine.item_slots()
            if s["kind"] == "jewel"
            and not s.get("item")
            and s["name"] not in self.options.tree.locked_sockets
        }
        sockets = sorted(
            (
                n
                for n in engine.nodes(types=["Socket"], paths=True)
                if n["id"] in available
                and (
                    n["allocated"] or ("tree" in self.options.parts and "pathDist" in n)
                )
                and not self.options.tree.excluded.intersection(n.get("path", ()))
            ),
            key=lambda n: (0 if n["allocated"] else n["pathDist"], n["id"]),
        )
        self.stack_sockets = [available[n["id"]] for n in sockets[:2]]
        self.puzzle_sockets = [available[n["id"]] for n in sockets]
        self.keystone_sites: dict[tuple[str, str], tuple[str, int] | None] = {}

    def keystone_site(self, mod: Modifier) -> tuple[str, int]:
        target = mod.row["grantedKeystone"]
        key = (repr(mod.item), target)
        if key not in self.keystone_sites:
            self.keystone_sites[key] = None
            for slot in self.puzzle_sockets:
                try:
                    self.apply(Archetype(mod.name, items={slot: mod.item}))
                except DiscoverError:
                    continue
                matches = [
                    n
                    for n in self.engine.nodes(types=["Keystone"], paths=True)
                    if n["name"] == target
                    and "pathDist" in n
                    and not self.options.tree.excluded.intersection(
                        (n["id"], *n.get("path", ()))
                    )
                ]
                if matches:
                    near = min(matches, key=lambda n: (n["pathDist"], n["id"]))
                    self.keystone_sites[key] = slot, near["id"]
                    break
        site = self.keystone_sites[key]
        if site is None:
            raise DiscoverError(f"no reachable transformed keystone for {target}")
        return site

    def puzzle_pieces(self, puzzle: Puzzle) -> tuple[SynergyPiece, ...]:
        mods = [p.mod for p in puzzle.parts]
        slots = placements(mods, self.options.tree.locked_sockets)
        if slots is None:
            raise DiscoverError("puzzle equipment conflicts with pinned slots")
        sites = {
            i: self.keystone_site(m)
            for i, m in enumerate(mods)
            if m.row.get("grantedKeystone")
        }
        occupied = {slot for slot, _ in sites.values()}
        sockets = iter(s for s in self.puzzle_sockets if s not in occupied)
        pieces = []
        for i, part in enumerate(puzzle.parts):
            mod, slot = part.mod, slots[i]
            if mod.row.get("itemType") == "Jewel":
                slot = sites[i][0] if i in sites else next(sockets, None)
                if not slot:
                    raise DiscoverError("not enough reachable jewel sockets")
            piece = self.piece(
                mod,
                part.role,
                consumes=part.inputs,
                socket=slot if slot != mod.slot else None,
            )
            arch = piece.archetype
            if part.roll is not None and slot:
                arch = replace(
                    arch,
                    items={
                        **arch.items,
                        slot: {**arch.items[slot], "unique_roll": part.roll},
                    },
                )
            if i in sites:
                arch = replace(arch, passives=(sites[i][1],))
            pieces.append(replace(piece, archetype=arch, outputs=part.outputs))
        if puzzle.auras:
            self.apply(_join(pieces))
            for condition in puzzle.auras:
                if self.engine.modifier_inputs([condition])[condition]:
                    continue
                aura = condition.removeprefix("condition:AffectedBy").casefold()
                gem = next(
                    (
                        g
                        for g in self.gems
                        if "Aura" in g.get("skillTypes", ())
                        and g["name"].replace(" ", "").casefold() == aura
                        and not g["legacy"]
                    ),
                    None,
                )
                if not gem:
                    raise DiscoverError(f"no aura gem for {condition}")
                free, _ = socket_space(
                    self.engine.item_slots(), self.engine.get_skills()["groups"]
                )
                slot = max(free, key=lambda s: free[s], default="")
                if not slot or free[slot] < 1:
                    raise DiscoverError("no socket for the required aura")
                stats = self.engine.evaluate(["Str", "Dex", "Int"])["stats"]
                level = self.engine.summary()["level"]
                levels = [
                    r["level"]
                    for r in gem["requirements"]
                    if r["character"] <= level and all(stats[a] >= r[a] for a in stats)
                ]
                if not levels:
                    raise DiscoverError(
                        "required aura exceeds available attributes or level"
                    )
                group = {
                    "slot": slot,
                    "gems": [{"name": gem["name"], "level": max(levels)}],
                }
                self.engine.add_skill_groups([group])
                pieces.append(
                    SynergyPiece(
                        gem["name"],
                        "aura",
                        (),
                        (condition,),
                        Archetype(gem["name"], skills=(group,)),
                        gem["description"],
                    )
                )
        if not puzzle.spirit_step and not 5 <= len(pieces) <= (
            8 if puzzle.element else 7
        ):
            raise DiscoverError("fewer than five independent puzzle pieces")
        return tuple(pieces)

    def reset(self) -> None:
        self.engine.load_xml(self.seed, self.name)

    def focus(self, axis: str | None) -> None:
        """능력치별 공통 초기 트리를 저장해 단품·결합품의 패시브 비용을 같게 한다."""
        if axis not in self.backgrounds:
            assert axis is not None
            self.engine.load_xml(self.backgrounds[None][0], self.name)
            self.use_sustained_flasks()
            tree = self.options.tree
            if "tree" in self.options.parts:
                goal = self.goal.guided_by({axis: 1})
                # 프로브는 짧은 경로 세 개만 선투자하고 정식 라운드에 전체 예산을 남긴다.
                for _ in range(3):
                    points = self.engine.summary()["points"]
                    nearby = self.engine.nodes(
                        allocated=False,
                        types=["Normal", "Notable"],
                        max_path_dist=min(
                            tree.horizon,
                            max(0, points["available"] - points["used"]),
                        ),
                        paths=True,
                    )
                    nodes = [
                        n
                        for n in nearby
                        if n.get("path")
                        and not n.get("ascendancy")
                        and not tree.excluded.intersection(n["path"])
                        and not n.get("unsupported")
                    ]
                    if not nodes:
                        break
                    values = self.engine.what_if(
                        [{"addNodes": n["path"]} for n in nodes],
                        stats=goal.stats,
                        full_dps="FullDPS" in goal.stats,
                        per_case_status=True,
                    )
                    base = values["base"]["stats"]
                    scored = [
                        (
                            (goal.fitness(r["stats"]) - goal.fitness(base))
                            / len(n["path"]),
                            n["id"],
                        )
                        for n, r in zip(nodes, values["results"], strict=True)
                        # 엔진이 잴 수 없다고 거절한 경로(PoE 2 무기 세트 변경)는 고르지 않는다.
                        if case_refusal(r, expected={"unsupported_what_if"}) is None
                        and r["stats"].get(axis, 0) > base.get(axis, 0)
                    ]
                    if not scored or max(scored)[0] <= 0:
                        break
                    self.engine.allocate(max(scored)[1])
            self.use_sustained_flasks()
            self.backgrounds[axis] = (
                self.engine.save_xml(),
                self.fitness(),
                self.engine.evaluate(["LifeUnreserved", "ChaosMaximumHitTaken"])[
                    "stats"
                ],
            )
        self.seed, self.baseline, self.before = self.backgrounds[axis]

    def use_sustained_flasks(self) -> None:
        for slot in _gaps(self.engine.item_slots()):
            self.engine.set_flask_active(slot, False)

    def apply(self, arch: Archetype) -> None:
        self.reset()
        try:
            _apply(self.engine, PortfolioEntry(arch), self.options, self.goal)
        except EngineCommandError as error:
            if error.code not in _UNAVAILABLE:
                raise
            raise DiscoverError(f"{error.code}: {error.message}") from error

    def fitness(self) -> float:
        engine, goal = self.engine, self.goal
        slots = engine.item_slots()
        gaps = _gaps(slots)
        # 보스전 단품에도 결합품과 같은 유지율 기준을 적용한다.
        off = dict.fromkeys(
            temporary_flask_slots(slots, self.options.pinned_flasks), False
        )
        cases = [{"flasks": gaps}]
        if goal.requirements and off != gaps:
            cases.append({"flasks": {**gaps, **off}})
        if len(cases) == 1 and not gaps:
            return goal.fitness(engine.evaluate(goal.stats)["stats"])
        results = engine.what_if(
            cases, stats=goal.stats, full_dps="FullDPS" in goal.stats
        )["results"]
        return goal.objective(results[0]["stats"]) * min(
            goal.requirement_penalty(r["stats"]) for r in results
        )

    def piece(
        self,
        m: Modifier,
        role: str,
        *,
        consumes: tuple[str, ...] | None = None,
        socket: str | None = None,
    ) -> SynergyPiece:
        row = m.row
        items: dict[str, Mapping[str, Any]] = {}
        ascendancy = bloodline = None
        passives: tuple[str | int, ...] = ()
        if row["kind"] == "unique":
            if not m.slot and not socket:
                raise DiscoverError("jewel needs a physical socket")
            slot = (
                self.flask_slot if m.slot == "Flask 1" and self.flask_slot else m.slot
            )
            slot = socket or slot
            assert slot is not None
            items[slot] = m.item
            if role == "safeguard" and m.slot == "Flask 1":
                consumes = (_stat(slot),)
        elif row["kind"] != "support":
            owner = row.get("ascendancy")
            if owner in self.secondary:
                bloodline = owner
            else:
                ascendancy = owner
            passives = (m.name if row["nodeType"] == "Keystone" else row["nodeId"],)
        if m.name in self.graph.no_flasks:
            items.update({s: {"remove": True} for s in self.engine.profile.flask_slots})
        selectors = m.item.get("alt_variants") or (
            [m.item["variant"]] if "variant" in m.item else []
        )
        if m.item.get("variant_groups"):
            selectors = [
                s["name"]
                for s in row["variantSelections"]
                if m.item["variant_groups"].get(str(s["group"])) == s["id"]
            ]
        name = f"{m.name} [{', '.join(selectors)}]" if selectors else m.name
        if socket:
            name = f"{name} ({socket})"
        arch = Archetype(
            name,
            ascendancy,
            bloodline,
            items,
            passives=passives,
            supports=(name,) if row["kind"] == "support" else (),
        )
        return SynergyPiece(
            name,
            role,
            m.inputs if consumes is None else consumes,
            (m.output,),
            arch,
            row["line"],
        )

    def _required_empty(
        self, guard: SynergyPiece, funding: Archetype
    ) -> dict[str, Mapping[str, Any]] | None:
        engine = self.engine
        slot = next(iter(guard.archetype.items))
        self.apply(replace(funding, items={**funding.items, **guard.archetype.items}))
        base = engine.get_item(slot)["item"]["craftBase"]
        others = [
            s
            for s in engine.item_slots()
            if s["kind"] == "flask"
            and s["name"] != slot
            and s["name"] not in self.options.tree.locked_sockets
        ]
        others.sort(key=lambda s: (bool(s.get("item")), s["name"]))
        # 비어 있으나 고정하지 않은 슬롯도 이후 탐색이 채울 수 있다.
        for s in others:
            if not s.get("item"):
                engine.equip(s["name"], craft={"base": base})
                engine.set_flask_active(s["name"], False)
        empty: dict[str, Mapping[str, Any]] = {}
        for s in others:
            if engine.get_item(slot)["minUptime"] >= 100:
                break
            engine.unequip(s["name"])
            empty[s["name"]] = {"remove": True}
        return empty if engine.get_item(slot)["minUptime"] >= 100 else None

    def funding(self, guard: SynergyPiece, payoff: Modifier) -> list[SynergyPiece]:
        key = (
            guard.name,
            payoff.name if payoff.row.get("nodeType") == "Keystone" else "",
        )
        if key in self.charge_routes:
            return self.charge_routes[key]
        self.reset()
        engine, graph = self.engine, self.graph
        routes: list[SynergyPiece] = []
        belt_stats = (
            UTILITY,
            GENERATION,
            "stat:FlaskChargesGained",
            "stat:FlaskDuration",
            "stat:FlaskChanceNotConsumeCharges",
        )
        belts = [
            m
            for key_stat in belt_stats
            for m in graph.distinct(graph.outputs[key_stat])
            if m.slot == "Belt" and not m.inputs
        ]
        sockets = sorted(
            (n for n in engine.nodes(types=["Socket"]) if "pathDist" in n),
            key=lambda n: (n["pathDist"], n["id"]),
        )
        available = {
            s["nodeId"]
            for s in engine.item_slots()
            if s["kind"] == "jewel"
            and not s.get("item")
            and s["name"] not in self.options.tree.locked_sockets
        }
        for grant in graph.distinct(graph.outputs[PER_EMPTY]):
            target = grant.row.get("grantedKeystone")
            if not target:
                continue
            for node in sockets:
                if node["id"] not in available:
                    continue
                jewel = Archetype(grant.name, items={f"Jewel {node['id']}": grant.item})
                try:
                    self.apply(jewel)
                except DiscoverError:
                    continue
                nodes = engine.nodes(types=["Keystone"])
                if key[1] and not any(n["name"] == key[1] for n in nodes):
                    continue
                matches = [n for n in nodes if n["name"] == target and "pathDist" in n]
                if not matches:
                    continue
                near = min(matches, key=lambda n: n["pathDist"])
                arch = replace(
                    jewel, passives=(target if len(matches) == 1 else near["id"],)
                )
                source = SynergyPiece(
                    f"{grant.name} ({target})",
                    "safeguard",
                    (),
                    (PER_EMPTY,),
                    arch,
                    grant.row["line"],
                )
                funded = self._funded_route(guard, source, belts, allow_empty=True)
                if funded:
                    routes.append(funded)
                    break
        generation = [
            m
            for m in graph.outputs[GENERATION]
            if m.row["kind"] == "ascendancy" and not m.inputs
        ]
        for asc in graph.distinct(generation):
            funded = self._funded_route(
                guard, self.piece(asc, "safeguard"), belts, allow_empty=False
            )
            if funded:
                routes.append(funded)
        self.charge_routes[key] = routes
        return routes

    def _funded_route(
        self,
        guard: SynergyPiece,
        source: SynergyPiece,
        belts: list[Modifier],
        *,
        allow_empty: bool,
    ) -> SynergyPiece | None:
        choices: list[tuple[SynergyPiece, ...]] = [(source,)] if allow_empty else []
        choices.extend((source, self.piece(b, "safeguard")) for b in belts)
        for parts in choices:
            arch = _join(parts)
            try:
                empty = self._required_empty(guard, arch)
            except DiscoverError:
                continue
            if empty is None or (empty and not allow_empty):
                continue
            return SynergyPiece(
                arch.name,
                "safeguard",
                tuple(k for p in parts for k in p.outputs),
                (_stat(next(iter(guard.archetype.items))),),
                replace(arch, items={**arch.items, **empty}),
                " / ".join(p.evidence for p in parts),
            )
        return None

    def reservation_plans(self) -> Iterator[_Plan]:
        lanes = [self._for_reservation(dep) for dep in RESERVED]
        for plans in zip_longest(*lanes):
            yield from (p for p in plans if p is not None)

    def _for_reservation(self, dep: str) -> Iterator[_Plan]:
        graph = self.graph
        guards = [
            m
            for key in GUARDS
            for m in graph.distinct(graph.outputs[key])
            if m.slot and not m.effect["inputs"]
        ]
        # 지속 플라스크와 영구 방어를 모두 평가한다.
        guards.sort(key=lambda m: (m.slot != "Flask 1", m.output != GUARDS[1], m.name))
        converters = [
            m for m in graph.distinct(graph.converters) if m.slot == "Weapon 2"
        ]
        payoffs = [
            m
            for m in graph.distinct(graph.payoffs[dep])
            if m.output != "stat:ShrineBuffEffect"
        ]
        if not graph.matches:
            payoffs = payoffs[:3]
        funding_names = [
            label
            for k in (PER_EMPTY, GENERATION, UTILITY)
            for m in graph.outputs[k]
            for label in (m.name, m.row.get("grantedKeystone"), m.row.get("ascendancy"))
            if label
        ]
        for payoff in payoffs:
            if payoff.row.get("itemType") == "Jewel":
                continue
            p = self.piece(payoff, "payoff")
            sources = [g["name"] for g in self.gems if g.get("reservesLife")]
            if graph.wanted(payoff, extra=(*sources, dep)):
                yield _Plan((p,), dep)
            for converter in converters:
                if converter.slot != payoff.slot and graph.wanted(
                    payoff, converter, extra=(*sources, dep)
                ):
                    yield _Plan((p,), dep, self.piece(converter, "enabler"))
            for guard in guards:
                if guard.slot == payoff.slot and guard.name != payoff.name:
                    continue
                g = self.piece(guard, "safeguard")
                pieces = (p,) if guard.name == payoff.name else (p, g)
                if guard.slot == "Flask 1":
                    if not self.flask_slot or not graph.wanted(
                        payoff,
                        guard,
                        extra=(
                            *sources,
                            dep,
                            *funding_names,
                            *(m.name for m in converters),
                        ),
                    ):
                        continue
                    for route in self.funding(g, payoff):
                        if graph.wanted(
                            payoff, guard, extra=(*sources, dep, route.name)
                        ):
                            yield _Plan((*pieces, route), dep, flask=self.flask_slot)
                        for converter in converters:
                            if converter.slot != payoff.slot and graph.wanted(
                                payoff, guard, converter, extra=(dep, route.name)
                            ):
                                yield _Plan(
                                    (*pieces, route),
                                    dep,
                                    self.piece(converter, "enabler"),
                                    self.flask_slot,
                                )
                else:
                    if graph.wanted(payoff, guard, extra=(*sources, dep)):
                        yield _Plan(pieces, dep)
                    for converter in converters:
                        if converter.slot not in (
                            guard.slot,
                            payoff.slot,
                        ) and graph.wanted(
                            payoff, guard, converter, extra=(*sources, dep)
                        ):
                            yield _Plan(pieces, dep, self.piece(converter, "enabler"))

    def stack_plans(self) -> Iterator[_Plan]:
        def usable(mod: Modifier) -> bool:
            if mod.row["kind"] == "support":
                return (
                    bool(self.applies["support:" + mod.name])
                    and mod.name not in self.options.supports.excluded
                )
            if mod.row.get("itemType") == "Jewel":
                return bool(self.stack_sockets)
            if mod.slot and mod.slot in self.socket_demand:
                if mod.name not in self.stack_items:
                    self.stack_items[mod.name] = self.engine.unique(mod.name)
                return (
                    self.stack_items[mod.name]["largestLink"]
                    >= self.socket_demand[mod.slot]
                )
            return True

        for p, dep, providers in self.graph.stacks(usable):
            key = dep["key"]
            choices: Iterable[str | None] = (
                self.stack_sockets
                if any(m.row.get("itemType") == "Jewel" for m in providers)
                else (None,)
            )
            for socket in choices:
                pieces = [
                    self.piece(
                        p, "payoff", consumes=tuple(dict.fromkeys((key, *p.inputs)))
                    )
                ]
                for m in providers:
                    supplier = self.piece(
                        m,
                        "enabler",
                        socket=socket if m.row.get("itemType") == "Jewel" else None,
                    )
                    if p.slot and m.slot == p.slot:
                        other = "Ring 2" if p.slot == "Ring 1" else "Weapon 2"
                        label = (
                            f"{m.name} ({other})" if m.name == p.name else supplier.name
                        )
                        supplier = replace(
                            supplier,
                            name=label,
                            archetype=replace(
                                supplier.archetype, name=label, items={other: m.item}
                            ),
                        )
                    pieces.append(supplier)
                yield _Plan(
                    tuple(pieces),
                    activation=key,
                    dependency=dep,
                    stack=key.removeprefix("stat:"),
                    payoff_line=p.row.get("explicitIndex"),
                )

    def pair_plans(self, shrine: bool) -> Iterator[_Plan]:
        graph = self.graph
        pairs = (
            ((p, e, e.output) for p, e in graph.shrine_pairs())
            if shrine
            else graph.direct_pairs()
        )
        for p, e, key in pairs:
            if p.row.get("itemType") == "Jewel" or e.row.get("itemType") == "Jewel":
                continue
            supplier = self.piece(e, "enabler")
            if p.slot and p.slot == e.slot:
                other = {"Ring 1": "Ring 2", "Weapon 1": "Weapon 2"}.get(p.slot)
                if other is None:
                    continue
                items = dict(supplier.archetype.items)
                items[other] = items.pop(p.slot)
                supplier = replace(
                    supplier, archetype=replace(supplier.archetype, items=items)
                )
            needs = tuple(dict.fromkeys((key, *p.inputs)))
            reserved = (
                next((dep for dep in p.inputs if dep in RESERVED), None)
                if shrine
                else None
            )
            yield _Plan(
                (self.piece(p, "payoff", consumes=needs), supplier),
                reserved,
                activation=key,
                dependency=next(
                    (d for d in p.effect["inputs"] if d["key"] == key), None
                ),
            )

    def reserve(self, plan: _Plan) -> SynergyPiece:
        engine = self.engine
        socket = plan.socket_item
        if socket:
            self.apply(_join((*plan.pieces, socket)))
        self.use_sustained_flasks()
        slots = next(iter(socket.archetype.items)) if socket else None
        selected = best_life_reservation(
            engine,
            self.goal,
            self.gems,
            self.before,
            item_slot=slots,
            low_life=plan.reservation == RESERVED[0],
        )
        if selected is None:
            raise DiscoverError("no feasible life reservation")
        group, active = selected
        names = [g["name"] for g in group["gems"]]
        name = " + ".join(([socket.name] if socket else []) + names)
        arch = Archetype(
            name, items=socket.archetype.items if socket else {}, skills=(group,)
        )
        return SynergyPiece(
            name,
            "enabler",
            ("skillType:HasReservation",),
            RESERVED
            if active["LifeUnreserved"]
            <= active["Life"] * active["LowLifePercentage"] / 100
            else RESERVED[1:],
            arch,
            f"{group['slot']}: " + " + ".join(names),
        )

    def measure(self, plan: _Plan) -> SynergyBundle:
        engine = self.engine
        if plan.puzzle:
            plan = replace(plan, pieces=self.puzzle_pieces(plan.puzzle))
        self.apply(_join(plan.pieces))
        pieces = plan.pieces
        if plan.reservation:
            pieces = (*pieces, self.reserve(plan))
        arch = _join(pieces)
        if plan.stack:
            arch = replace(
                arch, name=f"{arch.name} [{plan.stack}]", stack_stats={plan.stack: 1.0}
            )
        if plan.reservation:
            self.apply(arch)
        self.use_sustained_flasks()
        slots = engine.item_slots()
        main = engine.evaluate([])["mainSkill"]
        if main.get("name") != self.main or main["disabled"]:
            raise DiscoverError("main skill changed")
        if (
            engine.profile.equipment_links_skills
            and socket_space(slots, engine.get_skills()["groups"])[1]
        ):
            raise DiscoverError("insufficient physical links")
        level = engine.summary()["level"]
        if any(
            s["item"]["requirements"].get("level", 0) > level
            for s in slots
            if s.get("active") and s.get("item")
        ):
            raise DiscoverError("item level requirement exceeds the character level")
        if not package_is_sustainable(engine, self.goal, self.before):
            raise DiscoverError("resource or chaos protection shortfall")
        attrs = engine.evaluate(["Str", "ReqStr", "Dex", "ReqDex", "Int", "ReqInt"])[
            "stats"
        ]
        if any(attrs[k] < attrs.get("Req" + k, 0) for k in ("Str", "Dex", "Int")):
            raise DiscoverError("attribute shortfall")
        uptime: dict[str, float] = {}
        requirements: tuple[Requirement, ...] = ()
        if plan.flask:
            flask = engine.get_item(plan.flask)
            if not flask.get("flaskSustained") or flask["minUptime"] < 100:
                raise DiscoverError("unsustained flask")
            uptime[plan.flask] = flask["minUptime"]
            requirements = (Requirement(_stat(plan.flask), 100, 15),)
        score = self.fitness()
        if score <= self.baseline:
            raise DiscoverError("no combined gain")
        measured: dict[str, float] = {}
        partials: dict[str, dict[str, float]] = {}
        for payoff in pieces:
            if payoff.role != "payoff" or not payoff.archetype.passives:
                continue
            # 경로의 능력치는 보존하고 보상 노드 자체가 주 스킬과 목표에 기여하는지 확인한다.
            targets = payoff.archetype.passives
            ids = [
                n["id"]
                for n in engine.nodes(allocated=True, types=["Notable", "Keystone"])
                if n["id"] in targets or n["name"] in targets
            ]
            counter = engine.what_if(
                [{"removeNodes": ids}],
                stats=self.goal.stats,
                full_dps="FullDPS" in self.goal.stats,
            )
            unchanged_path = self.goal.fitness(counter["results"][0]["stats"])
            if self.goal.fitness(counter["base"]["stats"]) <= unchanged_path * (
                1 + 1e-9
            ):
                raise DiscoverError(
                    "payoff passive has no gain with its travel path held fixed"
                )
        if plan.activation:
            key = plan.activation
            if key.startswith("condition:CanHave") and "Shrine" in key:
                raise DiscoverError(
                    "shrine availability does not establish an active shrine buff"
                )
            combined_input = engine.modifier_inputs([key])[key]
            if plan.stack:
                conditions = [
                    k
                    for k in pieces[0].inputs
                    if k.startswith("condition:") and "{" not in k
                ]
                if conditions and not all(engine.modifier_inputs(conditions).values()):
                    raise DiscoverError("stacking payoff condition is inactive")
                if plan.payoff_line:
                    slot, spec = next(
                        (s, i)
                        for s, i in pieces[0].archetype.items.items()
                        if "unique" in i
                    )
                    engine.equip(slot, **spec, without=[plan.payoff_line])
                    try:
                        if self.fitness() >= score * (1 - 1e-9):
                            raise DiscoverError(
                                "removing the scaling modifier preserved the goal"
                            )
                    finally:
                        engine.equip(slot, **spec)
                for slot in arch.items:
                    if slot.startswith("Jewel "):
                        engine.unequip(slot)
                        if engine.modifier_inputs([key])[key] >= combined_input:
                            raise DiscoverError(
                                "jewel did not supply the stacking stat on its allocated path"
                            )
            self.apply(pieces[0].archetype)
            self.use_sustained_flasks()
            alone_input = engine.modifier_inputs([key])[key]
            dep = plan.dependency or {}
            if dep.get("via") in ("StatThreshold", "MultiplierThreshold"):
                threshold = dep.get("threshold")
                if threshold is None or dep.get("list"):
                    raise DiscoverError("unresolved compound input threshold")
                enabled = (
                    combined_input <= threshold < alone_input
                    if dep.get("upper")
                    else alone_input < threshold <= combined_input
                )
            elif dep.get("div"):
                enabled = combined_input // dep["div"] > alone_input // dep["div"]
            else:
                enabled = combined_input > alone_input
            if not enabled:
                raise DiscoverError("supplier did not increase the payoff input")
        if plan.puzzle:
            measured, partials, requirements = self.puzzle_evidence(
                plan.puzzle, pieces, score
            )
        gains = {}
        for piece in pieces:
            single = (plan.stack, repr(piece.archetype))
            if single not in self.singles:
                self.apply(piece.archetype)
                self.singles[single] = self.fitness() - self.baseline
            gains[piece.name] = self.singles[single]
        excess = score - self.baseline - sum(max(0, g) for g in gains.values())
        if excess <= max(abs(score), abs(self.baseline)) * 1e-9:
            raise DiscoverError("no super-additive gain")
        if len(pieces) > 2 and not plan.puzzle:
            self.apply(_join(pieces[1:]))
            if score <= self.fitness() * (1 + 1e-9):
                raise DiscoverError("removing the payoff preserved the combined gain")
        chain = tuple(
            f"{p.name}: {', '.join(p.inputs)} → {', '.join(p.outputs)}" for p in pieces
        )
        return SynergyBundle(
            arch,
            requirements,
            pieces,
            chain,
            self.baseline,
            score,
            gains,
            excess,
            uptime,
            measured,
            partials,
        )

    def puzzle_evidence(
        self, puzzle: Puzzle, pieces: tuple[SynergyPiece, ...], score: float
    ) -> tuple[dict[str, float], dict[str, dict[str, float]], tuple[Requirement, ...]]:
        if puzzle.spirit_step:
            return self.spirit_evidence(puzzle, pieces, score)
        element, charge = puzzle.element, puzzle.charge
        hits, dots = (
            element + "DamageFromHitsTakenAsOther",
            element + "DamageOverTimeTakenAsOther",
        )
        res, weaponized = element + "Resist", element + "EnemyResistEqualToYours"
        count, maximum = charge + "Charges", charge + "ChargesMax"
        names = ["CombinedDPS", "TotalEHP", "PhysicalMaximumHitTaken"]
        names += (
            [hits, dots, res, weaponized, element + "MaximumHitTaken"]
            if element
            else [count, maximum]
        )
        actual = self.engine.evaluate(names)["stats"]
        requirements: tuple[Requirement, ...]
        if element:
            if (
                min(actual[hits], actual[dots]) < 100
                or actual[res] >= 0
                or not actual[weaponized]
            ):
                raise DiscoverError(
                    "negative resistance or full incoming damage conversion is inactive"
                )
            if not all(self.engine.modifier_inputs(puzzle.auras).values()):
                raise DiscoverError("a required conversion aura is inactive")
            requirements = (Requirement(hits, 100, 1), Requirement(dots, 100, 1))
        else:
            if actual[count] <= 0 or actual[count] != actual[maximum]:
                raise DiscoverError("charge counter did not reach its native maximum")
            requirements = (Requirement(count, actual[count], 1),)
            for source, payoff in zip(puzzle.parts, pieces, strict=True):
                if (
                    payoff.role != "payoff"
                    or payoff.archetype.passives
                    or not payoff.archetype.items
                ):
                    continue
                slot, spec = next(iter(payoff.archetype.items.items()))
                line = next(
                    (
                        line
                        for line in explicit_lines(self.engine, spec)
                        if line["line"]
                        == (source.mod.row.get("itemKeystone") or payoff.evidence)
                    ),
                    None,
                )
                if not line:
                    raise DiscoverError(
                        "charge payoff modifier is absent on the equipped variant"
                    )
                self.engine.equip(slot, **spec, without=[line["index"]])
                if self.fitness() >= score * (1 - 1e-9):
                    raise DiscoverError(
                        "removing the per-charge modifier preserved the goal"
                    )
                self.engine.equip(slot, **spec)
        partials = {}
        for i, piece in enumerate(pieces):
            self.apply(_join((*pieces[:i], *pieces[i + 1 :])))
            self.use_sustained_flasks()
            partial = self.engine.evaluate(names)["stats"]
            partial["fitness"] = self.fitness()
            if piece.role == "payoff" and partial["fitness"] >= score * (1 - 1e-9):
                raise DiscoverError("removing the payoff preserved the combined gain")
            if (
                piece.role in ("conversion", "aura")
                and min(partial[hits], partial[dots]) >= 100
            ):
                raise DiscoverError(
                    "removing a conversion piece preserved full conversion"
                )
            if piece.role == "amplifier" and (
                partial[res] <= actual[res]
                or partial["CombinedDPS"] >= actual["CombinedDPS"]
            ):
                raise DiscoverError("amplifier did not weaponize a lower resistance")
            if (
                piece.role in ("bridge", "supplier", "activator")
                and partial[count] >= actual[count]
            ):
                raise DiscoverError(
                    "removing a charge link preserved the payoff counter"
                )
            partials[piece.name] = partial
        if not any(
            partials[p.name]["fitness"] < score * (1 - 1e-9)
            for p in pieces
            if p.role in ("conversion", "bridge")
        ):
            raise DiscoverError("breaking the mechanic preserved the combined gain")
        return actual, partials, requirements

    def spirit_evidence(
        self, puzzle: Puzzle, pieces: tuple[SynergyPiece, ...], score: float
    ) -> tuple[dict[str, float], dict[str, dict[str, float]], tuple[Requirement, ...]]:
        payoff, supplier = pieces
        names = ["Spirit", "SpiritUnreserved", "CombinedDPS"]
        combined = self.engine.evaluate(names)["stats"]
        slot, spec = next(iter(payoff.archetype.items.items()))
        line = next(
            (
                r
                for r in explicit_lines(self.engine, spec)
                if r["line"] == payoff.evidence
            ),
            None,
        )
        if line is None:
            raise DiscoverError("the equipped item lacks the Spirit scaling modifier")
        self.engine.equip(slot, **spec, without=[line["index"]])
        if self.fitness() >= score * (1 - 1e-9):
            raise DiscoverError("removing Spirit scaling preserved the goal")
        partials = {}
        for removed, kept in ((supplier, payoff), (payoff, supplier)):
            self.apply(kept.archetype)
            partial = self.engine.evaluate(names)["stats"]
            partial["fitness"] = self.fitness()
            partials[removed.name] = partial
        if (
            combined["Spirit"] // puzzle.spirit_step
            <= partials[supplier.name]["Spirit"] // puzzle.spirit_step
        ):
            raise DiscoverError("the supplier did not increase a Spirit scaling tier")
        return (
            combined,
            partials,
            (
                Requirement(
                    "Spirit",
                    combined["Spirit"] // puzzle.spirit_step * puzzle.spirit_step,
                    puzzle.spirit_step,
                ),
            ),
        )


def synthesize_synergies(
    engine: Engine,
    goal: Goal | None = None,
    options: SynergyOptions | None = None,
    *,
    index: InteractionIndex | None = None,
) -> SynergySurvey:
    """Return measured super-additive combinations ready to replay on the supplied seed."""
    goal, options = goal or balanced_goal(), options or SynergyOptions()
    if index is not None and index.version["game"] != engine.game:
        raise DiscoverError(f"the interaction catalogue must be for {engine.game}")
    flags = engine.modifier_inputs(
        ["flag:" + name for name in ("Attack", "Spell", "Melee", "Projectile", "Area")]
    )
    # 한정된 조사 예산에서 주 스킬이 이미 가하는 피해 종류의 스태킹부터 시험한다.
    elements = ("Physical", "Fire", "Cold", "Lightning", "Chaos")
    hands = ("MainHand.", "OffHand.") if flags["flag:Attack"] else ("",)
    hit = engine.evaluate([h + e + "HitAverage" for h in hands for e in elements])[
        "stats"
    ]
    graph = Graph(
        index or InteractionIndex(engine),
        goal,
        options.query,
        options.topic,
        {key.removeprefix("flag:") for key, value in flags.items() if value},
        {
            "stat:" + e + bound
            for e in elements
            if any(hit.get(h + e + "HitAverage", 0) > 0 for h in hands)
            for bound in ("Min", "Max")
        },
    )
    found: dict[str, SynergyBundle] = {}
    rejected: Counter[str] = Counter()
    tried = 0
    with engine.isolated_copy() as worker:
        probe = _Probes(worker, graph, goal, options.search)
        lanes = (
            (
                (_Plan((), puzzle=p) for p in graph.puzzles.spirit(graph.wanted)),
                probe.pair_plans(False),
                probe.stack_plans(),
            )
            if engine.profile.has_spirit
            else (
                probe.reservation_plans(),
                probe.pair_plans(True),
                probe.pair_plans(False),
                probe.stack_plans(),
                (_Plan((), puzzle=p) for p in graph.puzzles.conversions(graph.wanted)),
                (_Plan((), puzzle=p) for p in graph.puzzles.charges(graph.wanted)),
            )
        )
        for plans in zip_longest(*lanes):
            for plan in plans:
                if plan is None or tried >= options.max_probes:
                    continue
                tried += 1
                try:
                    probe.focus(plan.stack)
                    result = probe.measure(plan)
                except DiscoverError as error:
                    rejected[str(error)] += 1
                    continue
                except EngineCommandError as error:
                    if error.code not in _UNAVAILABLE:
                        raise
                    rejected[error.code] += 1
                    continue
                finally:
                    probe.focus(None)
                key = repr(result.archetype)
                if (
                    key not in found
                    or result.measured_stats
                    or not found[key].measured_stats
                ):
                    found[key] = result
            if tried >= options.max_probes:
                break
    ranked = sorted(
        found.values(), key=lambda b: (b.bundle_fitness, b.synergy_excess), reverse=True
    )
    distinct: dict[tuple[Any, ...], SynergyBundle] = {}
    for b in ranked:
        arch = b.archetype
        composition = (
            arch.ascendancy,
            arch.bloodline,
            arch.passives,
            arch.supports,
            tuple(sorted(arch.stack_stats.items())),
            tuple(
                sorted(
                    (s, i.get("unique")) for s, i in arch.items.items() if "unique" in i
                )
            ),
            tuple(tuple(g["name"] for g in group["gems"]) for group in arch.skills),
        )
        distinct.setdefault(composition, b)
    return SynergySurvey(
        tuple(list(distinct.values())[: options.limit]), tried, dict(rejected)
    )
