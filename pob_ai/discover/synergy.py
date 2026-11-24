"""Build and measure causal hypotheses on an isolated copy of the loaded PoB character."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from itertools import zip_longest
from typing import Any

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.search import (
    FLASK_SLOTS,
    BuildSearchOptions,
    Goal,
    Requirement,
    balanced_goal,
    best_life_reservation,
    package_is_sustainable,
    socket_space,
)
from pob_ai.validate import HONEST_COMBAT_CONFIG, nothing_assumed, temporary_flask_slots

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
from .interactions import InteractionIndex
from .portfolio import Archetype, PortfolioEntry, _apply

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
    max_probes: int = 36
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
        passives.extend(arch.passives)
    return Archetype(
        " + ".join(names),
        ascendancy,
        bloodline,
        items,
        tuple(skills),
        tuple(dict.fromkeys(passives)),
    )


@dataclass(frozen=True)
class _Plan:
    pieces: tuple[SynergyPiece, ...]
    reservation: str | None = None
    socket_item: SynergyPiece | None = None
    flask: str | None = None
    activation: str | None = None
    dependency: Mapping[str, Any] | None = None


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
        engine.set_config({**config, **HONEST_COMBAT_CONFIG}, custom_mods="")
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
        self.secondary = {a["name"] for a in engine.classes()["secondaryAscendancies"]}
        self.flask_slot = next(
            (s for s in FLASK_SLOTS if s not in self.options.tree.locked_sockets), None
        )
        self.singles: dict[str, float] = {}
        self.charge_routes: dict[tuple[str, str], list[SynergyPiece]] = {}

    def reset(self) -> None:
        self.engine.load_xml(self.seed, self.name)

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
        self, m: Modifier, role: str, *, consumes: tuple[str, ...] | None = None
    ) -> SynergyPiece:
        row = m.row
        items: dict[str, Mapping[str, Any]] = {}
        ascendancy = bloodline = None
        passives: tuple[str | int, ...] = ()
        if row["kind"] == "unique":
            if not m.slot:
                raise DiscoverError("jewel needs a physical socket")
            slot = (
                self.flask_slot if m.slot == "Flask 1" and self.flask_slot else m.slot
            )
            items[slot] = m.item
            if role == "safeguard" and m.slot == "Flask 1":
                consumes = (_stat(slot),)
        else:
            owner = row.get("ascendancy")
            if owner in self.secondary:
                bloodline = owner
            else:
                ascendancy = owner
            passives = (m.name if row["nodeType"] == "Keystone" else row["nodeId"],)
        if m.name in self.graph.no_flasks:
            items.update({s: {"remove": True} for s in FLASK_SLOTS})
        selectors = m.item.get("alt_variants") or (
            [m.item["variant"]] if "variant" in m.item else []
        )
        name = f"{m.name} [{', '.join(selectors)}]" if selectors else m.name
        arch = Archetype(name, ascendancy, bloodline, items, passives=passives)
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
        base = engine.get_item(slot)["item"]["baseName"]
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
        self.apply(_join(plan.pieces))
        pieces = plan.pieces
        if plan.reservation:
            pieces = (*pieces, self.reserve(plan))
        arch = _join(pieces)
        if plan.reservation:
            self.apply(arch)
        self.use_sustained_flasks()
        slots = engine.item_slots()
        main = engine.evaluate([])["mainSkill"]
        if main.get("name") != self.main or main["disabled"]:
            raise DiscoverError("main skill changed")
        if socket_space(slots, engine.get_skills()["groups"])[1]:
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
        if pieces[0].archetype.passives:
            # 경로의 능력치는 보존하고 보상 노드 자체가 주 스킬과 목표에 기여하는지 확인한다.
            targets = pieces[0].archetype.passives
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
        gains = {}
        for piece in pieces:
            key = repr(piece.archetype)
            if key not in self.singles:
                self.apply(piece.archetype)
                self.singles[key] = self.fitness() - self.baseline
            gains[piece.name] = self.singles[key]
        excess = score - self.baseline - sum(max(0, g) for g in gains.values())
        if excess <= max(abs(score), abs(self.baseline)) * 1e-9:
            raise DiscoverError("no super-additive gain")
        if len(pieces) > 2:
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
    flags = engine.modifier_inputs(
        ["flag:" + name for name in ("Attack", "Spell", "Melee", "Projectile", "Area")]
    )
    graph = Graph(
        index or InteractionIndex(engine),
        goal,
        options.query,
        options.topic,
        {key.removeprefix("flag:") for key, value in flags.items() if value},
    )
    found: dict[str, SynergyBundle] = {}
    rejected: Counter[str] = Counter()
    tried = 0
    with engine.isolated_copy() as worker:
        probe = _Probes(worker, graph, goal, options.search)
        lanes = (
            probe.reservation_plans(),
            probe.pair_plans(True),
            probe.pair_plans(False),
        )
        for plans in zip_longest(*lanes):
            for plan in plans:
                if plan is None or tried >= options.max_probes:
                    continue
                tried += 1
                try:
                    result = probe.measure(plan)
                except DiscoverError as error:
                    rejected[str(error)] += 1
                    continue
                except EngineCommandError as error:
                    if error.code not in _UNAVAILABLE:
                        raise
                    rejected[error.code] += 1
                    continue
                key = repr(result.archetype)
                found[key] = result
            if tried >= options.max_probes:
                break
    ranked = sorted(found.values(), key=lambda b: b.synergy_excess, reverse=True)
    distinct: dict[tuple[Any, ...], SynergyBundle] = {}
    for b in ranked:
        arch = b.archetype
        composition = (
            arch.ascendancy,
            arch.bloodline,
            arch.passives,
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
