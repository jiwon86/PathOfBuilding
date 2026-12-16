"""Searching the passive tree: which passives to take with the points a character has.

The search grows the tree by the addition that gains the most fitness per point, judged by the engine
with the path to it included, and then tries to do better by giving up its weakest branch and spending
those points again. Every committed change is re-read from the real build; a prediction that does not
hold is recorded and the change is undone unless it still is an improvement.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pob_ai.engine import Engine, case_refusal
from pob_ai.validate import (
    REFUND_UTILITY_STATS,
    passive_refund_reasons,
    passive_utility_losses,
)

from .budget import AcquisitionBudget
from .errors import SearchError
from .goal import Goal
from .warnings import introduced

_POOLS = ("passive", "ascendancy", "secondaryAscendancy")
_START_TYPES = ("ClassStart", "AscendClassStart")
# A candidate has to improve fitness by more than this share of it to count as an improvement.
_MIN_RELATIVE_GAIN = 1e-9
# A move that costs no points (an option of a multiple choice passive) ranks as if it cost this much.
_FREE_MOVE_PRICE = 0.5
# How many additions pass between two progress reports.
_REPORT_EVERY = 10


@dataclass(frozen=True)
class TreeSearchOptions:
    """How far and how hard ``search_tree`` looks.

    ``horizon`` is the number of points a notable or keystone may be away to be considered together
    with the path to it. ``refinements`` is how often the search may give up its weakest branch and
    spend the points again, and ``branch_limit`` the most passives such a branch may have: without
    it the weakest branch per point is often the one the whole tree hangs on, and giving that up
    means growing the tree all over. ``locked`` passives are never given up. ``excluded`` passives
    are never taken, neither for themselves nor on the way to another, and given back where the
    build has them, with what hangs on them. Passives with lines PoB cannot model are left out
    unless ``allow_unsupported`` is set, because their measured value is not theirs.
    ``socket_jewel`` is a jewel as ``Engine.equip`` takes it (``search_jewels`` composes one): an
    empty jewel socket is then worth its path plus that jewel, and taking the socket puts the
    jewel in. Without it an empty socket is worth nothing. ``locked_sockets`` are sockets (item
    slot names) whose contents are the caller's: one that holds a jewel is never given up once
    allocated, and an empty one gets no jewel from the search.
    ``preserve_passive_utility`` keeps passives with protected native mechanics or
    measured utility lost on refund. This applies to automatic edits. An explicit
    exclusion still applies unless it conflicts with a lock.
    It protects only ``preserved_passives``: the passives of the build as the caller gave it
    (``search_build`` reads them once and passes them to every round). ``None`` means the passives
    allocated when this search starts. A passive a search took for itself is judged by the goal
    alone: what it gives on the side (stun threshold from the life it adds, a keystone it took) is
    no reason to keep it, and keeping it locked most of a tree grown from an empty one.
    No change of passives empties an item slot (PoB2 takes an off-hand weapon out once the passives
    stop letting the build hold it there): the search leaves such changes alone, and an excluded
    passive whose loss would empty one is an error.
    """

    horizon: int = 6
    refinements: int = 8
    branch_limit: int = 8
    allow_unsupported: bool = False
    locked: frozenset[int] = frozenset()
    excluded: frozenset[int] = frozenset()
    socket_jewel: Mapping[str, Any] | None = None
    locked_sockets: frozenset[str] = frozenset()
    bloodline_points: int | None = None
    search_bloodline: bool = False
    market: AcquisitionBudget | None = field(default=None, repr=False)
    preserve_passive_utility: bool = True
    preserved_passives: frozenset[int] | None = None


@dataclass(frozen=True)
class TreeMove:
    """One change the search made: ``nodes`` were allocated or removed, leaving ``fitness``."""

    kind: str
    node: int
    name: str
    nodes: tuple[int, ...]
    fitness: float
    mastery_effect: int | None = None


@dataclass(frozen=True)
class Misprediction:
    """A change whose real fitness was not what the engine predicted for it."""

    node: int
    name: str
    predicted: float
    real: float
    kept: bool


@dataclass
class TreeSearchResult:
    """What ``search_tree`` did to the build the engine holds."""

    fitness_before: float
    fitness: float = 0.0
    moves: list[TreeMove] = field(default_factory=list)
    points: dict[str, int] = field(default_factory=dict)
    #: Requirements of the goal the final build misses, by stat.
    shortfalls: dict[str, float] = field(default_factory=dict)
    #: PoB's own warnings for the final build.
    warnings: list[str] = field(default_factory=list)
    #: Passives left out because PoB cannot model all of their lines: ``(id, name)``.
    skipped_unsupported: list[tuple[int, str]] = field(default_factory=list)
    #: 엔진이 what-if 측정을 거절해(``unsupported_what_if``, 전체 트리 편집이 필요한 PoE 2 무기
    #: 세트 변경 등) 더하지 않은 패시브: ``(id, name)``.
    skipped_unmeasurable: list[tuple[int, str]] = field(default_factory=list)
    mispredictions: list[Misprediction] = field(default_factory=list)
    #: Passives the build had that the caller ruled out, and that were given back: ``(id, name)``.
    ruled_out: list[tuple[int, str]] = field(default_factory=list)
    #: Sockets the search took, with the jewel it judged them by put in: item slot names.
    socketed: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Addition:
    node: int
    name: str
    price: float
    case: dict[str, Any]
    mastery_effect: int | None = None
    #: The socket's item slot, when taking the node means putting the stand-in jewel in it.
    jewel_slot: str | None = None

    @property
    def key(self) -> tuple[int, int]:
        return (self.node, self.mastery_effect or 0)


@dataclass(frozen=True)
class _Snapshot:
    nodes: tuple[int, ...]
    mastery_effects: dict[int, int]


@dataclass(frozen=True)
class _WeaponSetSnapshot:
    xml: str
    held: dict[str, dict[str, Any]]
    inserted: set[str]


def search_tree(
    engine: Engine,
    goal: Goal,
    options: TreeSearchOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> TreeSearchResult:
    """Spend the passive and ascendancy points of the engine's build for ``goal``.

    The build keeps the passives it has; the search adds to them and may replace all but the
    ``locked`` ones. Class, level, skills and items are taken as they are. ``progress`` is told
    now and then how many points are spent.
    """
    return _TreeSearch(engine, goal, options or TreeSearchOptions(), progress).run()


class _TreeSearch:
    def __init__(
        self,
        engine: Engine,
        goal: Goal,
        options: TreeSearchOptions,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        self.engine = engine
        self.goal = goal
        self.options = options
        self.progress = progress
        baseline = self.engine.evaluate(self.goal.stats)
        self.warnings = baseline["warnings"]
        self.fitness = self.goal.fitness(baseline["stats"])
        self.result = TreeSearchResult(fitness_before=self.fitness)
        self.rejected: set[tuple[int, int]] = set()
        self.skipped: dict[int, str] = {}
        self.unmeasurable: dict[int, str] = {}
        self.locked = set(options.locked) | self._sockets_that_shape_the_tree()
        # 유틸리티 보존은 호출자가 준 빌드의 패시브에만 적용한다. 탐색이 새로 찍은 노드까지
        # 보호하면 빈 트리에서 키운 트리 대부분이 잠겨 정제와 회수가 멈춘다.
        self.preserved: frozenset[int] = (
            options.preserved_passives
            if options.preserved_passives is not None
            else allocated_passive_ids(engine)
        )
        self._intrinsic_refund_locks: set[int] = set()
        if options.preserve_passive_utility:
            self._intrinsic_refund_locks = self._preserved_refund_locks(
                engine.nodes(allocated=True, refund_metadata=True)
            )
        sockets = [slot for slot in engine.item_slots() if slot["kind"] == "jewel"]
        # The tree's sockets by node and by item slot, and what the slots hold.
        self.socket_slots = {slot["nodeId"]: slot["name"] for slot in sockets}
        self.socket_nodes = {slot["name"]: slot["nodeId"] for slot in sockets}
        self.held: dict[str, dict[str, Any]] = {
            slot["name"]: slot["item"] for slot in sockets if "item" in slot
        }
        # Slots this search put the stand-in jewel into; jewels the build had are never taken out.
        self.inserted: set[str] = set()
        # A jewel the caller keeps keeps its socket.
        self.locked |= {
            slot["nodeId"]
            for slot in sockets
            if slot["name"] in options.locked_sockets
            and slot["active"]
            and "item" in slot
        }

    def run(self) -> TreeSearchResult:
        if self.goal.objective(self._real_stats()) <= 0:
            raise SearchError(
                "the goal's objective is zero for this build, so no passive can be seen to improve it; "
                "give the build a usable main skill first"
            )
        over = {pool: -left for pool, left in self._points_left().items() if left < 0}
        if over:
            raise SearchError(
                f"the build has more passives allocated than its level allows: {over}"
            )
        self._give_back_excluded()
        # Passives that do nothing for the goal are handed back first, so their points can be spent.
        self._trim()
        if self.options.search_bloodline and self.engine.profile.has_bloodline:
            self._compare_bloodlines()
        self._grow()
        self._refine()
        while self._trim():
            self._grow()
        return self._finish()

    # ------------------------------------------------------------------------------------------
    # Reading the build
    # ------------------------------------------------------------------------------------------

    def _real_stats(self) -> dict[str, float]:
        return self.engine.evaluate(self.goal.stats)["stats"]

    def _real_fitness(self) -> float:
        return self.goal.fitness(self._real_stats())

    def _points_left(self) -> dict[str, int]:
        points = self.engine.summary()["points"]
        secondary = points["secondaryAscendancyAvailable"]
        if self.options.bloodline_points is not None:
            secondary = min(secondary, self.options.bloodline_points)
        return {
            "passive": points["available"] - points["used"],
            "ascendancy": points["ascendancyAvailable"] - points["ascendancyUsed"],
            "secondaryAscendancy": secondary - points["secondaryAscendancyUsed"],
        }

    def _overspent(self) -> bool:
        """Whether the allocated passives cost more points than the build has. Giving back a
        passive that grants points (Ascendant's Path of the Marauder) can leave the rest unpaid,
        and PoB does not warn about that."""
        return any(left < 0 for left in self._points_left().values())

    def _guarded(self) -> set[int]:
        """The protected passives the build holds now, which no automatic change may take away."""
        return (self.locked | self._intrinsic_refund_locks) & _held(self.engine)

    def _loses_guarded(self, guarded: set[int]) -> bool:
        """Whether a change took away a protected passive without naming it. PoB2 puts weapon
        set III passives to sleep when Manifold Master goes, and they are not its dependents."""
        return not guarded <= _held(self.engine)

    def _compare_bloodlines(self) -> None:
        summary = self.engine.summary()
        current = summary["secondaryAscendClassName"]
        left = self._points_left()
        if self.options.bloodline_points == 0 or (
            min(left["ascendancy"], left["secondaryAscendancy"]) <= 0
            and not summary["points"]["secondaryAscendancyUsed"]
        ):
            return
        # PoB가 현재 트리에서 레거시 전직을 제외한다. 같은 전직 예산으로 주 전직만 쓴 경우도 비교한다.
        classes = self.engine.classes()["secondaryAscendancies"]
        candidates = [current, *(c["name"] for c in classes if c["name"] != current)]
        if len(candidates) == 1:
            return
        original = self.engine.save_xml()
        best_xml, best_score, best_moves = original, self.fitness, []
        taken = {n["id"] for n in self.engine.nodes(allocated=True)}
        protected = (self.locked | self._intrinsic_refund_locks) & taken
        stats = self._refund_stats()
        baseline = self.engine.evaluate(stats)["stats"]
        try:
            for index, name in enumerate(candidates):
                if index:
                    self.engine.load_xml(original, summary["name"])
                    self.engine.set_class(
                        summary["className"], summary["ascendClassName"], name
                    )
                    if not protected.issubset(
                        n["id"] for n in self.engine.nodes(allocated=True)
                    ):
                        continue
                trial = _TreeSearch(self.engine, self.goal, self.options)
                trial._grow(ascendancies_only=True)
                actual = self.engine.evaluate(stats)
                value = self.goal.fitness(actual["stats"])
                removed = taken - {n["id"] for n in self.engine.nodes(allocated=True)}
                if (
                    self._improves(value, best_score)
                    and not self._loses_utility(baseline, actual["stats"], removed)
                    and set(actual["warnings"]).issubset(self.warnings)
                    and not self._overspent()
                ):
                    best_xml, best_score = self.engine.save_xml(), value
                    best_moves = trial.result.moves
        except BaseException:
            self.engine.load_xml(original, summary["name"])
            raise
        self.engine.load_xml(best_xml, summary["name"])
        self.fitness = best_score
        self.result.moves.extend(best_moves)

    def _sockets_that_shape_the_tree(self) -> set[int]:
        """Sockets whose jewel alters the tree: giving them up cannot be judged without doing it."""
        return {
            slot["nodeId"]
            for slot in self.engine.item_slots()
            if slot["kind"] == "jewel"
            and slot["active"]
            and slot.get("item", {}).get("changesPassiveTree")
        }

    def _snapshot(self) -> _Snapshot | _WeaponSetSnapshot:
        if self.engine.profile.has_weapon_set_passives:
            # A node ID alone loses weapon-set allocation and attribute choices on rollback.
            return _WeaponSetSnapshot(
                self.engine.save_xml(), self.held.copy(), self.inserted.copy()
            )
        allocated = [
            node
            for node in self.engine.nodes(allocated=True)
            if node["type"] not in _START_TYPES
        ]
        return _Snapshot(
            nodes=tuple(node["id"] for node in allocated),
            mastery_effects={
                node["id"]: node["selectedEffect"]
                for node in allocated
                if node["type"] == "Mastery"
            },
        )

    def _restore(self, snapshot: _Snapshot | _WeaponSetSnapshot) -> None:
        if isinstance(snapshot, _WeaponSetSnapshot):
            self.engine.load_xml(snapshot.xml, self.engine.summary()["name"])
            self.held, self.inserted = snapshot.held, snapshot.inserted
            return
        self.engine.set_tree(snapshot.nodes, mastery_effects=snapshot.mastery_effects)
        self._take_out_unused_jewels()

    def _undo_if_displaced(
        self,
        change: Mapping[str, Any],
        before: _Snapshot | _WeaponSetSnapshot,
    ) -> list[str]:
        """Undo a change of passives that emptied item slots, and name them; nothing for one that
        did not. What the build holds is not the tree search's to trade for passives."""
        emptied = list(change["displaced"])
        if emptied:
            if not isinstance(before, _WeaponSetSnapshot):
                # Only a saved build brings an item back; Path of Exile 1 passives empty no slot.
                raise SearchError(
                    f"a change of passives emptied {', '.join(emptied)}, which restoring the "
                    "passive tree cannot undo"
                )
            self._restore(before)
        return emptied

    def _take_out_unused_jewels(self) -> None:
        """Take the jewels this search put in out of sockets the build no longer allocates."""
        if not self.inserted:
            return
        allocated = {node["id"] for node in self.engine.nodes(allocated=True)}
        for slot in sorted(self.inserted):
            if self.socket_nodes[slot] not in allocated:
                self.engine.unequip(slot)
                self.inserted.discard(slot)
                self.held.pop(slot, None)

    def _improves(self, fitness: float, over: float) -> bool:
        return fitness > over + abs(over) * _MIN_RELATIVE_GAIN

    def _give_back_excluded(self) -> None:
        """Deallocate the passives the caller ruled out, with everything that hangs on them."""
        excluded = self.options.excluded
        held = [
            node for node in self.engine.nodes(allocated=True) if node["id"] in excluded
        ]
        for node in held:
            if node["type"] in _START_TYPES:
                raise SearchError(
                    f"passive {node['id']} ({node['name']}) is where the class starts and cannot be excluded"
                )
            locked = sorted(self.locked & {node["id"], *node["dependents"]})
            if locked:
                raise SearchError(
                    f"passive {node['id']} ({node['name']}) is excluded, but locked passives are it "
                    f"or hang on it: {locked}"
                )
        if not held:
            return
        before = self._snapshot()
        # 명시적 제외는 내재 잠금보다 앞서지만 호출자의 잠금은 넘지 못한다.
        kept = self.locked & _held(self.engine)
        gone: set[int] = set()
        for node in held:
            self.result.ruled_out.append((node["id"], node["name"]))
            if node["id"] in gone:
                # Went along with another excluded passive it hung on.
                continue
            change = self.engine.deallocate(node["id"])
            if emptied := self._undo_if_displaced(change, before):
                raise SearchError(
                    f"passive {node['id']} ({node['name']}) is excluded, but giving it back "
                    f"empties {', '.join(emptied)}: take out what it lets the build hold there, "
                    "or allow the passive"
                )
            if lost := sorted(kept - _held(self.engine)):
                self._restore(before)
                raise SearchError(
                    f"passive {node['id']} ({node['name']}) is excluded, but giving it back "
                    f"takes locked passives with it: {lost}"
                )
            removed = change["deallocated"]
            gone.update(removed)
            self.fitness = self._real_fitness()
            self.result.moves.append(
                TreeMove(
                    "remove", node["id"], node["name"], tuple(removed), self.fitness
                )
            )

    # ------------------------------------------------------------------------------------------
    # Growing
    # ------------------------------------------------------------------------------------------

    def _grow(
        self,
        forbidden: frozenset[int] = frozenset(),
        *,
        ascendancies_only: bool = False,
    ) -> None:
        """Take the best addition per point until nothing affordable improves the build."""
        while True:
            choice = self._best_addition(forbidden, ascendancies_only)
            if choice is None:
                return
            self._commit(*choice)

    def _best_addition(
        self, forbidden: frozenset[int], ascendancies_only: bool = False
    ) -> tuple[_Addition, float] | None:
        left = self._points_left()
        if ascendancies_only:
            left["passive"] = 0
        furthest = max(1, max(left.values()))
        reach = min(self.options.horizon, furthest)
        while True:
            choice = self._best_within(reach, left, forbidden, ascendancies_only)
            if choice is not None or reach >= furthest:
                return choice
            # Nothing nearby helps, but points are left: what does may lie further out.
            reach = min(reach * 2, furthest)

    def _best_within(
        self,
        reach: int,
        left: dict[str, int],
        forbidden: frozenset[int],
        ascendancies_only: bool = False,
    ) -> tuple[_Addition, float] | None:
        allocated = self.engine.nodes(allocated=True)
        taken_effects = {
            node["selectedEffect"] for node in allocated if node["type"] == "Mastery"
        }
        chosen_options = {
            node["optionOf"]: node["id"] for node in allocated if "optionOf" in node
        }
        excluded = self.options.excluded
        # The paths are only asked for when there is something they must not lead through.
        nearby = self.engine.nodes(
            allocated=False, max_path_dist=reach, paths=bool(excluded)
        )
        additions: list[_Addition] = []
        for node in nearby:
            if (
                (ascendancies_only and not node.get("ascendancy"))
                or node["id"] in forbidden
                or excluded.intersection(node.get("path", ()))
            ):
                continue
            additions += [
                addition
                for addition in self._additions_for(
                    node, left, taken_effects, chosen_options
                )
                if addition.key not in self.rejected
            ]
        if not additions:
            return None

        swaps = any("removeNodes" in addition.case for addition in additions)
        answer = self.engine.what_if(
            [addition.case for addition in additions],
            stats=self._refund_stats() if swaps else self.goal.stats,
            full_dps="FullDPS" in self.goal.stats,
            per_case_status=True,
        )
        base = self.goal.fitness(answer["base"]["stats"])
        best: tuple[float, _Addition, float] | None = None
        for addition, outcome in zip(additions, answer["results"], strict=True):
            # 엔진이 잴 수 없다고 거절한 후보(PoE 2 무기 세트 변경이 걸린 노드나 경로)는
            # 고르지 않고 보고한다.
            if case_refusal(outcome, expected={"unsupported_what_if"}) is not None:
                self.unmeasurable[addition.node] = addition.name
                continue
            if "removeNodes" in addition.case and self._loses_utility(
                answer["base"]["stats"],
                outcome["stats"],
                addition.case["removeNodes"],
            ):
                continue
            fitness = self.goal.fitness(outcome["stats"])
            if not self._improves(fitness, base):
                continue
            rate = (fitness - base) / addition.price
            # Ties go to the lower node id so that a search is repeatable.
            if (
                best is None
                or rate > best[0]
                or (rate == best[0] and addition.key < best[1].key)
            ):
                best = (rate, addition, fitness)
        return (best[1], best[2]) if best else None

    def _additions_for(
        self,
        node: dict[str, Any],
        left: dict[str, int],
        taken_effects: set[int],
        chosen_options: dict[int, int],
    ) -> list[_Addition]:
        cost = node.get("cost")
        if cost is None:
            # Unreachable.
            return []
        if any(points > left[pool] for pool, points in cost.items()):
            return []
        distant = node["pathDist"] > 1
        destination = (
            node["type"] in ("Notable", "Keystone", "Socket") or "optionOf" in node
        )
        if distant and not destination:
            # Small passives and masteries are judged where they are next to the tree; further out
            # they come along as the path to something.
            return []
        price = float(max(cost.values(), default=0)) or _FREE_MOVE_PRICE
        case: dict[str, Any] = {"addNodes": [node["id"]], "includePath": True}
        swapped = chosen_options.get(node.get("optionOf", -1))
        if swapped is not None:
            if swapped in self.locked or swapped in self._intrinsic_refund_locks:
                return []
            case["removeNodes"] = [swapped]

        if node["type"] == "Socket":
            return self._socket_additions(node, price, case)
        if node["type"] != "Mastery":
            if node["unsupported"] and not self.options.allow_unsupported:
                self.skipped[node["id"]] = node["name"]
                return []
            return [_Addition(node["id"], node["name"], price, case)]

        additions = []
        for effect in node["effects"]:
            if effect["id"] in taken_effects:
                continue
            if effect["unsupported"] and not self.options.allow_unsupported:
                continue
            additions.append(
                _Addition(
                    node["id"],
                    node["name"],
                    price,
                    {**case, "masteryEffects": {str(node["id"]): effect["id"]}},
                    mastery_effect=effect["id"],
                )
            )
        return additions

    def _socket_additions(
        self, node: dict[str, Any], price: float, case: dict[str, Any]
    ) -> list[_Addition]:
        """A socket is worth what it holds: the jewel in it already, or for an empty one the jewel
        ``socket_jewel`` names, which taking the socket puts in."""
        slot = self.socket_slots.get(node["id"])
        if slot is None:
            return []
        held = self.held.get(slot)
        if held is not None:
            if held.get("changesPassiveTree"):
                # Allocating it would rewrite the tree, which a what-if cannot show.
                return []
            return [_Addition(node["id"], node["name"], price, case)]
        jewel = self.options.socket_jewel
        if (
            jewel is None
            or slot in self.options.locked_sockets
            or self.options.market
            and not self.options.market.item(slot, jewel)
        ):
            # No stand-in, or a socket the caller keeps empty.
            return []
        return [
            _Addition(
                node["id"],
                node["name"],
                price,
                {**case, "item": {"slot": slot, **jewel}},
                jewel_slot=slot,
            )
        ]

    def _commit(self, addition: _Addition, predicted: float) -> None:
        before = self._snapshot()
        checking_refund = (
            self.options.preserve_passive_utility and "removeNodes" in addition.case
        )
        stats = self._refund_stats() if checking_refund else self.goal.stats
        baseline = self.engine.evaluate(stats)["stats"] if checking_refund else {}
        # 더하기만 하는 변경은 아무것도 떼지 않는다. 옵션 교체만 보호 노드를 데려갈 수 있다.
        guarded = self._guarded() if "removeNodes" in addition.case else set()
        change = self.engine.allocate(
            addition.node, mastery_effect=addition.mastery_effect
        )
        if self._undo_if_displaced(change, before):
            self.rejected.add(addition.key)
            return
        if (self.locked | self._intrinsic_refund_locks).intersection(
            change["deallocated"]
        ) or self._loses_guarded(guarded):
            self._restore(before)
            self.rejected.add(addition.key)
            return
        if addition.jewel_slot is not None:
            # The socket is taken together with the jewel it was judged with; undoing the one
            # undoes the other (``_restore``).
            assert self.options.socket_jewel is not None
            self.engine.equip(addition.jewel_slot, **self.options.socket_jewel)
            self.inserted.add(addition.jewel_slot)
            self.held[addition.jewel_slot] = {}
        measured = self.engine.evaluate(stats)
        real = self.goal.fitness(measured["stats"])
        if (
            introduced(self.warnings, measured["warnings"])
            or self._loses_utility(baseline, measured["stats"], change["deallocated"])
            or self._overspent()
        ):
            self._restore(before)
            self.rejected.add(addition.key)
            return
        if abs(real - predicted) > abs(predicted) * _MIN_RELATIVE_GAIN:
            kept = self._improves(real, self.fitness)
            self.result.mispredictions.append(
                Misprediction(addition.node, addition.name, predicted, real, kept)
            )
            if not kept:
                self._restore(before)
                self.rejected.add(addition.key)
                return
        self.fitness = real
        self.result.moves.append(
            TreeMove(
                "allocate",
                addition.node,
                addition.name,
                tuple(change["allocated"]),
                real,
                addition.mastery_effect,
            )
        )
        if self.progress and len(self.result.moves) % _REPORT_EVERY == 0:
            points = self.engine.summary()["points"]
            self.progress(
                f"{points['used']}/{points['available']} passives, fitness {real:.4g}"
            )

    # ------------------------------------------------------------------------------------------
    # Refining
    # ------------------------------------------------------------------------------------------

    def _refine(self) -> None:
        """Give up the weakest branch, spend its points on something else, and keep what is better."""
        tried: set[int] = set()
        stats = self._refund_stats()
        for _ in range(self.options.refinements):
            branch = self._weakest_branch(tried)
            if branch is None:
                return
            tried.add(branch["id"])
            before, fitness_before = self._snapshot(), self.fitness
            baseline = (
                self.engine.evaluate(stats)["stats"]
                if self.options.preserve_passive_utility
                else {}
            )
            mark = len(self.result.moves)
            guarded = self._guarded()

            change = self.engine.deallocate(branch["id"])
            if self._undo_if_displaced(change, before):
                continue
            if self._loses_guarded(guarded):
                self._restore(before)
                continue
            removed = change["deallocated"]
            self.fitness = self._real_fitness()
            self.result.moves.append(
                TreeMove(
                    "remove", branch["id"], branch["name"], tuple(removed), self.fitness
                )
            )
            if self.progress:
                self.progress(
                    f"trying without {branch['name']} ({len(removed)} passives)"
                )
            # Taking the same passive straight back would only repeat what is there.
            self._grow(forbidden=frozenset({branch["id"]}))

            measured = self.engine.evaluate(stats)
            if (
                self._improves(self.fitness, fitness_before)
                and not introduced(self.warnings, measured["warnings"])
                and not self._loses_utility(baseline, measured["stats"], removed)
                and not self._overspent()
            ):
                tried.clear()
            else:
                self._restore(before)
                self.fitness = fitness_before
                del self.result.moves[mark:]

    def _weakest_branch(self, tried: set[int]) -> dict[str, Any] | None:
        """The allocated passive that, with what depends on it, loses the least fitness per point."""
        losses = [
            (loss / (1 + len(branch["dependents"])), branch["id"], branch)
            for branch, loss in self._branch_losses()
            if branch["id"] not in tried
            and 1 + len(branch["dependents"]) <= self.options.branch_limit
        ]
        return min(losses)[2] if losses else None

    def _branch_losses(self) -> list[tuple[dict[str, Any], float]]:
        """Every passive that may be given up, with the fitness lost by removing it and its dependents."""
        nodes = self.engine.nodes(
            allocated=True, refund_metadata=self.options.preserve_passive_utility
        )
        if self.options.preserve_passive_utility:
            # 휴면 조건은 트리가 바뀌면 달라질 수 있어 다시 읽되, 보존 대상 노드만 본다.
            self._intrinsic_refund_locks |= self._preserved_refund_locks(nodes)
        locked = self.locked | self._intrinsic_refund_locks
        branches = [
            node
            for node in nodes
            if node["type"] not in _START_TYPES
            and locked.isdisjoint((node["id"], *node["dependents"]))
        ]
        return branch_losses(
            self.engine,
            self.goal,
            branches,
            preserve_passive_utility=self.options.preserve_passive_utility,
            preserved=self.preserved,
        )

    def _preserved_refund_locks(self, nodes: list[dict[str, Any]]) -> set[int]:
        return _intrinsic_refund_ids(
            [node for node in nodes if node["id"] in self.preserved],
            allow_unsupported=self.options.allow_unsupported,
        )

    def _refund_stats(self) -> list[str]:
        return _refund_stats(self.goal, self.options.preserve_passive_utility)

    def _loses_utility(
        self,
        before: Mapping[str, Any],
        after: Mapping[str, Any],
        removed: Iterable[int],
    ) -> bool:
        """Whether giving back ``removed`` takes native utility from the caller's own passives.
        Passives the search took are judged by the goal alone."""
        return (
            self.options.preserve_passive_utility
            and not self.preserved.isdisjoint(removed)
            and bool(passive_utility_losses(before, after))
        )

    def _trim(self) -> bool:
        """Hand back the points of passives that do nothing for the goal; True if any were."""
        trimmed = False
        stats = self._refund_stats()
        while True:
            idle = [
                (-len(branch["dependents"]), branch["id"], branch)
                for branch, loss in self._branch_losses()
                if loss <= 0
            ]
            if not idle:
                return trimmed
            # The largest idle branch first; what remains is looked at again.
            branch = min(idle)[2]
            before = self._snapshot()
            baseline = (
                self.engine.evaluate(stats)["stats"]
                if self.options.preserve_passive_utility
                else {}
            )
            guarded = self._guarded()
            change = self.engine.deallocate(branch["id"])
            if self._undo_if_displaced(change, before):
                self.locked.add(branch["id"])
                continue
            removed = change["deallocated"]
            measured = self.engine.evaluate(stats)
            real = self.goal.fitness(measured["stats"])
            if (
                introduced(self.warnings, measured["warnings"])
                or self._loses_utility(baseline, measured["stats"], removed)
                or self._overspent()
                or self._loses_guarded(guarded)
                or real < self.fitness
            ):
                if real < self.fitness:
                    self.result.mispredictions.append(
                        Misprediction(
                            branch["id"], branch["name"], self.fitness, real, False
                        )
                    )
                self._restore(before)
                self.locked.add(branch["id"])
                continue
            trimmed = True
            self.fitness = real
            self.result.moves.append(
                TreeMove("remove", branch["id"], branch["name"], tuple(removed), real)
            )

    # ------------------------------------------------------------------------------------------

    def _finish(self) -> TreeSearchResult:
        self._take_out_unused_jewels()
        evaluation = self.engine.evaluate(self.goal.stats)
        result = self.result
        result.socketed = sorted(self.inserted)
        result.fitness = self.goal.fitness(evaluation["stats"])
        result.shortfalls = self.goal.shortfalls(evaluation["stats"])
        result.warnings = evaluation["warnings"]
        result.points = self.engine.summary()["points"]
        result.skipped_unsupported = sorted(self.skipped.items())
        result.skipped_unmeasurable = sorted(self.unmeasurable.items())
        return result


def _held(engine: Engine) -> set[int]:
    return {node["id"] for node in engine.nodes(allocated=True)}


def allocated_passive_ids(engine: Engine) -> frozenset[int]:
    """The passives the engine's build has allocated, class starts left out: what
    ``TreeSearchOptions.preserved_passives`` takes for the build as the caller gave it."""
    return frozenset(
        node["id"]
        for node in engine.nodes(allocated=True)
        if node["type"] not in _START_TYPES
    )


def _intrinsic_refund_ids(
    nodes: list[dict[str, Any]], *, allow_unsupported: bool
) -> set[int]:
    return {
        node["id"]
        for node in nodes
        if passive_refund_reasons(node, allow_unsupported=allow_unsupported)
    }


def _refund_stats(goal: Goal, preserve_passive_utility: bool) -> list[str]:
    if not preserve_passive_utility:
        return goal.stats
    return sorted(set(goal.stats).union(REFUND_UTILITY_STATS))


def branch_losses(
    engine: Engine,
    goal: Goal,
    branches: list[dict[str, Any]],
    *,
    preserve_passive_utility: bool,
    preserved: frozenset[int] | None = None,
) -> list[tuple[dict[str, Any], float]]:
    """Measure the loss of each branch together with every passive that depends on it.

    엔진이 잴 수 없다고 거절한 가지(PoE 2 무기 세트 III를 다시 짜야 하는 변경 등)는 결과에서
    빠지므로 회수 후보가 되지 않는다. 유틸리티를 잃는 가지도 빠지지만, ``preserved``가 주어지면
    그 패시브가 하나라도 든 가지만 해당한다(``None``이면 모든 가지).
    """
    if not branches:
        return []
    answer = engine.what_if(
        [{"removeNodes": [n["id"]], "includeDependents": True} for n in branches],
        stats=_refund_stats(goal, preserve_passive_utility),
        full_dps="FullDPS" in goal.stats,
        per_case_status=True,
    )
    baseline = answer["base"]["stats"]
    base = goal.fitness(baseline)
    return [
        (n, base - goal.fitness(out["stats"]))
        for n, out in zip(branches, answer["results"], strict=True)
        if case_refusal(out, expected={"unsupported_what_if"}) is None
        and (
            not preserve_passive_utility
            or (
                preserved is not None
                and preserved.isdisjoint((n["id"], *n["dependents"]))
            )
            or not passive_utility_losses(baseline, out["stats"])
        )
    ]


def refund_to_budget(
    engine: Engine,
    goal: Goal,
    locked: set[int],
    refunded: set[int],
    limit: int,
    available: int,
    *,
    preserve_passive_utility: bool = True,
    allow_unsupported: bool = False,
    preserved: frozenset[int] | None = None,
) -> bool:
    """Refund the least costly removable branches until the real passive allocation fits. A branch
    whose refund would empty an item slot (PoB2's off hand without the passive that lets it hold
    its weapon) is kept. ``preserved`` limits what ``preserve_passive_utility`` protects to the
    caller's own passives (``TreeSearchOptions.preserved_passives``); ``None`` protects them all."""
    kept: set[int] = set()
    while True:
        points = engine.summary()["points"]
        deficit = points["used"] - min(points["available"], available)
        if deficit <= 0:
            return True
        room = limit - len(refunded)
        if room < 1:
            return False
        nodes = engine.nodes(allocated=True, refund_metadata=preserve_passive_utility)
        protected = locked | kept
        if preserve_passive_utility:
            protected |= _intrinsic_refund_ids(
                [n for n in nodes if preserved is None or n["id"] in preserved],
                allow_unsupported=allow_unsupported,
            )
        branches = [
            n
            for n in nodes
            if "dependents" in n
            and not n.get("ascendancy")
            and not n.get("multipleChoiceOption")
            and protected.isdisjoint((n["id"], *n["dependents"]))
            and len(n["dependents"]) + 1 <= min(room, deficit)
        ]
        losses = branch_losses(
            engine,
            goal,
            branches,
            preserve_passive_utility=preserve_passive_utility,
            preserved=preserved,
        )
        if not losses:
            return False
        node, _ = min(
            losses,
            key=lambda pair: (
                pair[1] / min(deficit, 1 + len(pair[0]["dependents"])),
                pair[0]["id"],
            ),
        )
        saved = engine.save_xml()
        guarded = protected & {n["id"] for n in nodes}
        change = engine.deallocate(node["id"])
        # 의존 목록에 없는 보호 노드(PoB2 무기 세트 III)가 함께 빠져도 되돌린다.
        if change["displaced"] or not guarded <= _held(engine):
            engine.load_xml(saved, engine.summary()["name"])
            kept.add(node["id"])
            continue
        refunded.update(change["deallocated"])
