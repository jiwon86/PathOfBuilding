"""공통 시드의 실제 PoB 측정으로 스태킹 점화와 슬롯 동치 계산을 검증한다."""

from copy import deepcopy
from dataclasses import asdict
import faulthandler
import json
import subprocess
import sys
from time import perf_counter
from typing import Any

import pytest

from pob_ai.discover import (
    Archetype,
    InteractionIndex,
    PortfolioOptions,
    SynergyOptions,
    run_portfolio,
    synthesize_synergies,
)
from pob_ai.engine import Engine, default_repo_root
from pob_ai.engine.host import EngineHost
from pob_ai.games import detect_game_from_checkout
from pob_ai.validate import HONEST_COMBAT_CONFIG
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    JewelSearchOptions,
    RareQuality,
    SupportSearchOptions,
    TreeSearchOptions,
    search_gear,
    search_jewels,
)


GOAL = Goal({"CombinedDPS": 1, "TotalEHP": 0.25}, max_hit_weight=0.2)


def seed(e: Engine, spell: bool) -> None:
    e.new_build("Stacking seed")
    e.set_class("Witch" if spell else "Marauder")
    e.set_level(80)
    e.equip(
        "Body Armour",
        raw="Rarity: RARE\nPlain Vest\nSimple Robe\nSockets: B-B-R-G\n+45 to all Attributes\n+80 to maximum Energy Shield\n80% increased Mana Regeneration Rate",
    )
    if not spell:
        e.equip("Weapon 1", raw="Rarity: NORMAL\nDriftwood Club")
    e.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [
                    {
                        "name": "Arc" if spell else "Molten Strike",
                        "level": 1 if spell else 8,
                    }
                ],
            }
        ]
    )


@pytest.mark.parametrize("spell", [False, True], ids=["attack", "spell"])
def test_stacking_scout_and_original_goal_tournament(
    engine: Engine, spell: bool
) -> None:
    seed(engine, spell)
    tree = TreeSearchOptions(horizon=4, refinements=0)
    search = BuildSearchOptions(parts=("tree",), tree=tree, rounds=1)
    survey = synthesize_synergies(
        engine, GOAL, SynergyOptions(search=search, limit=12, max_probes=55)
    )
    bundle = next(b for b in survey.bundles if b.archetype.stack_stats)
    axis = next(iter(bundle.archetype.stack_stats))
    start = engine.save_xml()
    start_axis = engine.evaluate([axis])["stats"].get(axis, 0)
    assert bundle.bundle_fitness > bundle.baseline_fitness and bundle.synergy_excess > 0
    assert Archetype.from_spec(asdict(bundle.archetype)) == bundle.archetype
    # 같은 슬롯, 후보, 트리 예산으로 무유도 그리디와 조합 시드를 모두 결선까지 평가한다.
    slots = tuple(bundle.archetype.items)
    gear = GearSearchOptions(
        slots=slots,
        uniques=False,
        rares=None,
        candidates=tuple(bundle.archetype.items.values()),
        rounds=1,
    )
    parts = (
        ("supports", "gear", "tree") if bundle.archetype.supports else ("gear", "tree")
    )
    supports = SupportSearchOptions(
        links=2,
        passes=1,
        excluded=frozenset(
            g["name"]
            for g in engine.gems(support=True)
            if g["name"] not in bundle.archetype.supports
        ),
    )
    result = run_portfolio(
        engine,
        [Archetype("Greedy"), bundle.archetype],
        GOAL,
        PortfolioOptions(
            BuildSearchOptions(
                parts=parts, gear=gear, supports=supports, tree=tree, rounds=1
            ),
            finalists=2,
        ),
    )
    greedy, stacked = result.candidates
    assert greedy.final and stacked.final and result.winner.final
    engine.import_code(greedy.final.build.code)
    ordinary = engine.evaluate([axis])["stats"].get(axis, 0)
    engine.import_code(stacked.final.build.code)
    engine.set_config(HONEST_COMBAT_CONFIG)
    stats = engine.evaluate([axis, *GOAL.stats])["stats"]
    print(
        f"{'spell' if spell else 'attack'} {bundle.archetype.name} {axis}: {start_axis} -> {ordinary} / {stats[axis]}; fitness {greedy.final.fitness} / {stacked.final.fitness}"
    )
    assert stats[axis] > ordinary * 1.1 and stats[axis] > start_axis
    assert stacked.final.fitness > greedy.final.fitness * 1.1
    assert result.winner is stacked
    assert stacked.final.fitness == pytest.approx(GOAL.fitness(stats))
    assert engine.save_xml() != start


def sockets(e: Engine) -> list[str]:
    names = []
    for _ in range(3):
        node = min(
            (
                n
                for n in e.nodes(allocated=False, types=["Socket"])
                if n.get("pathDist")
            ),
            key=lambda n: (n["pathDist"], n["id"]),
        )
        e.allocate(node["id"])
        names.append(f"Jewel {node['id']}")
    return names


def test_attribute_conversion_sockets_have_replayable_names(engine: Engine) -> None:
    seed(engine, False)
    index = InteractionIndex(engine)
    name = "Brute Force Solution"
    assert any(
        m["stat"] == "stat:Int"
        and {"key": "stat:Str", "via": "RadiusConversion"} in m["inputs"]
        for row in index.modifier_rows(name)
        if row["name"] == name
        for m in row["effects"]
    )
    survey = synthesize_synergies(
        engine,
        GOAL,
        SynergyOptions(
            query=name,
            max_probes=26,
            search=BuildSearchOptions(
                parts=("tree",), tree=TreeSearchOptions(horizon=4, refinements=0)
            ),
        ),
        index=index,
    )
    placements = [
        (b.archetype.name, slot)
        for b in survey.bundles
        if "Int" in b.archetype.stack_stats
        for slot, spec in b.archetype.items.items()
        if slot.startswith("Jewel ") and spec.get("unique") == name
    ]
    assert placements and all(slot in label for label, slot in placements)
    assert len({label for label, _ in placements}) == len(placements)


class SearchTrace(Engine):
    """실제 워커에 보낸 명령 순서를 기록해 동일한 네이티브 작업량을 계측한다."""

    trace: list[tuple[str, dict[str, Any]]]

    def _request(self, command: str, /, **params: Any) -> Any:
        if hasattr(self, "trace"):
            self.trace.append((command, deepcopy(params)))
        return super()._request(command, **params)


def test_gear_and_jewel_winners_are_lossless() -> None:
    outcomes = []
    traces = []
    times = []
    for fast in (False, True):
        e = SearchTrace(workers=1, accelerated=fast)
        with e:
            e.trace = []
            seed(e, False)
            names = sockets(e)
            setup = len(e.trace)
            rings = GearSearchOptions(
                slots=("Ring 1", "Ring 2"),
                rares=None,
                uniques=False,
                candidates=tuple(
                    {"raw": f"Rarity: RARE\nIron Band {i}\nIron Ring\n+24 to Strength"}
                    for i in range(12)
                )
                + ({"unique": "Shavronne's Revelation"},),
            )
            start = perf_counter()
            gear_result = search_gear(e, GOAL, rings)
            jewel_result = search_jewels(
                e,
                GOAL,
                JewelSearchOptions(
                    slots=frozenset(names),
                    uniques=False,
                    bases=3,
                    rounds=2,
                    stand_in=False,
                    rares=RareQuality(prefixes=1, suffixes=1),
                ),
            )
            times.append(perf_counter() - start)
            traces.append((setup, list(e.trace)))
            assert gear_result.moves and jewel_result.moves
            outcomes.append(
                (
                    asdict(gear_result),
                    asdict(jewel_result),
                    e.export_code(),
                    e.evaluate("all"),
                )
            )
    assert outcomes[0] == outcomes[1]
    print(f"gear and jewel search elapsed {times[0]:.3f}s -> {times[1]:.3f}s")
    _profile_worker(traces=traces)


def test_native_perform_counts_positions_and_elapsed(engine: Engine) -> None:
    seed(engine, False)
    names = sockets(engine)
    _profile_worker(xml=engine.save_xml(), names=names)


def _profile_worker(**work: Any) -> None:
    probe = subprocess.run(
        [sys.executable, "-m", "pob_ai.tests.discover.test_phase_f2"],
        input=json.dumps(work),
        text=True,
        capture_output=True,
        cwd=default_repo_root(),
        timeout=90,
    )
    assert probe.returncode == 0, probe.stderr
    print(probe.stdout.strip().splitlines()[-1])


def _measure_native(
    xml: str = "",
    names: list[str] | None = None,
    traces: list[tuple[int, list[tuple[str, dict[str, Any]]]]] | None = None,
) -> None:
    # 같은 네이티브 프로세스에서 실제 calcs.perform을 감싼다. 시간에는 파싱과 슬롯 검사도 포함된다.
    root = default_repo_root()
    host = EngineHost(root, detect_game_from_checkout(root))
    host.boot()
    try:
        runtime = host._runtime
        assert runtime

        def call(command: str, **params: Any) -> Any:
            answer = json.loads(
                host.dispatch(
                    json.dumps({"command": command, "params": params}).encode()
                )
            )
            assert answer["ok"], answer
            return answer["result"]

        runtime.execute(
            """
            local calcs = build.calcsTab.calcs
            local perform, count = calcs.perform, 0
            calcs.perform = function(...) count = count + 1; return perform(...) end
            function readCount() local n = count; count = 0; return tostring(n) end
        """,
            "@count-native",
        )

        def count() -> int:
            return int(runtime.call("readCount", b""))

        if traces:
            calls = []
            for setup, trace in traces:
                for command, params in trace[:setup]:
                    call(command, **params)
                count()
                for command, params in trace[setup:]:
                    call(command, **params)
                calls.append(count())
            print(
                f"gear and jewel search native calcs.perform {calls[0]} -> {calls[1]}"
            )
            assert calls[1] < calls[0]
            return
        assert names and xml
        call("build.load_xml", xml=xml)
        batches = []
        for slot in [*names, "Ring 1", "Ring 2", "Flask 1", "Flask 2", "Helmet"]:
            pool: list[dict[str, Any]]
            if slot in names:
                pool = [
                    {"craft": {"base": base}}
                    for base in ("Cobalt Jewel", "Crimson Jewel", "Viridian Jewel")
                ]
            elif slot.startswith("Flask"):
                pool = [
                    {"raw": "Rarity: MAGIC\nGranite Flask" + "\n" * i} for i in range(6)
                ]
            else:
                base = "Iron Ring" if slot.startswith("Ring") else "Iron Hat"
                pool = [
                    {
                        "raw": f"Rarity: RARE\nStone Star {i}\n{base}\n+43 to maximum Life"
                    }
                    for i in range(12)
                ]
            batches.append(
                [
                    {
                        "item": {"slot": slot, **p},
                        **(
                            {"flasks": {slot: True}} if slot.startswith("Flask") else {}
                        ),
                    }
                    for p in pool
                ]
            )

        def run(fast: bool) -> tuple[list[Any], int, float]:
            count()
            start = perf_counter()
            all_results = [
                call(
                    "calc.what_if",
                    cases=batch,
                    stats=["Life", "Armour", "CombinedDPS"],
                    accelerate=fast,
                )
                for batch in batches
            ]
            return all_results, count(), perf_counter() - start

        reference, n_ref, t_ref = run(False)
        fast, n_fast, t_fast = run(True)
        print(
            f"native calcs.perform {n_ref} -> {n_fast}, elapsed {t_ref:.3f}s -> {t_fast:.3f}s"
        )
        assert reference == fast
        assert n_ref == sum(map(len, batches)) and n_fast <= 6
        assert t_fast < t_ref * 0.8
        sensitive = [
            {"item": {"slot": slot, "unique": name}}
            for name in ("Shavronne's Revelation", "Kalandra's Touch")
            for slot in ("Ring 1", "Ring 2")
        ]

        def positional(fast: bool) -> Any:
            return call(
                "calc.what_if",
                cases=sensitive,
                stats=["Mana", "EnergyShield"],
                accelerate=fast,
            )

        ref = positional(False)
        count()
        assert ref == positional(True)
        assert count() == len(sensitive)
        assert ref["results"][0] != ref["results"][1]

        def distinct(cases: list[dict[str, Any]], stats: list[str]) -> None:
            reference = call("calc.what_if", cases=cases, stats=stats, accelerate=False)
            count()
            assert reference == call(
                "calc.what_if", cases=cases, stats=stats, accelerate=True
            )
            assert count() == len(cases)

        distinct(
            [
                {"item": {"slot": name, "unique": "Brute Force Solution"}}
                for name in names
            ],
            ["Str", "Int"],
        )
        flask_cases = [batch[0] for batch in batches[-3:-1]]
        distinct(flask_cases, ["Armour", "Flask1MinUptime", "Flask2MinUptime"])
        call("items.equip", slot="Belt", craft={"base": "Micro-Distillery Belt"})
        distinct(
            [
                {
                    "item": {
                        "slot": f"Flask {i}",
                        "raw": "Rarity: MAGIC\nGranite Flask",
                    },
                    "flasks": {f"Flask {i}": True},
                }
                for i in (4, 5)
            ],
            ["Armour"],
        )
        call("build.load_xml", xml=xml)
        for slot in ("Ring 1", "Ring 2"):
            call(
                "items.equip",
                slot=slot,
                raw="Rarity: RARE\nOld Band\nIron Ring\n+24 to Strength",
            )
        equal_sides = [
            {
                "item": {
                    "slot": slot,
                    "raw": "Rarity: RARE\nNew Band\nIron Ring\n+50 to maximum Life",
                }
            }
            for slot in ("Ring 1", "Ring 2")
        ]
        original_sides = call("calc.what_if", cases=equal_sides, stats=["Life", "Str"])
        count()
        assert original_sides == call(
            "calc.what_if", cases=equal_sides, stats=["Life", "Str"], accelerate=True
        )
        assert count() == 1
        before = call(
            "calc.what_if",
            cases=batches[0],
            stats=["Life", "Armour", "CombinedDPS"],
            accelerate=True,
        )
        call(
            "items.equip",
            slot="Helmet",
            raw="Rarity: RARE\nDawn Crown\nIron Hat\n+82 to maximum Life",
        )
        after = call(
            "calc.what_if",
            cases=batches[0],
            stats=["Life", "Armour", "CombinedDPS"],
            accelerate=True,
        )
        assert after["results"][0] != before["results"][0]
    finally:
        host.close()


if __name__ == "__main__":
    faulthandler.disable()
    _measure_native(**json.load(sys.stdin))
