"""실제 단일 PoB의 결과, 오류, 선택한 이동과 공유 코드가 가속 경로와 같은지 검증한다."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
from time import perf_counter
from typing import Any, Iterator, Mapping, Sequence

import pytest

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    RareQuality,
    SupportSearchOptions,
    TreeSearchOptions,
    balanced_goal,
    search_build,
    search_gear,
    search_supports,
    search_tree,
)
from pob_ai.tests import real_characters


class CandidateTrace(Engine):
    """계산은 정상 경로로 보내고 실제로 전달한 상태·후보·출력 선택만 기록한다."""

    def start_trace(self) -> None:
        self.candidates: set[bytes] = set()
        self.start_revision = self.revision

    def what_if(
        self,
        cases: Sequence[Mapping[str, Any]],
        stats: Sequence[str] | str | None = None,
        full_dps: bool = False,
        *,
        per_case_status: bool = False,
    ) -> dict[str, Any]:
        if hasattr(self, "candidates"):
            for case in cases:
                key = json.dumps(
                    [
                        self.revision - self.start_revision,
                        case,
                        stats,
                        full_dps,
                        per_case_status,
                    ],
                    sort_keys=True,
                    separators=(",", ":"),
                )
                self.candidates.add(sha256(key.encode()).digest())
        return super().what_if(cases, stats, full_dps, per_case_status=per_case_status)


@pytest.fixture(scope="module")
def pair() -> Iterator[tuple[CandidateTrace, CandidateTrace]]:
    reference = CandidateTrace(accelerated=False)
    with reference:
        fast = CandidateTrace(workers=3)
        with fast:
            yield reference, fast


def seed(e: Engine, level: int) -> None:
    e.new_build("lossless-search")
    e.set_class("Witch", "Elementalist")
    e.set_level(level)
    e.set_skills(
        [
            {
                "slot": "Body Armour",
                "includeInFullDPS": True,
                "gems": [
                    {"name": "Arc", "level": 10},
                    {"name": "Added Lightning Damage", "level": 5},
                ],
            }
        ]
    )


def test_isolated_reference_preserves_execution_mode(
    pair: tuple[Engine, Engine],
) -> None:
    reference, _ = pair
    seed(reference, 35)
    with reference.isolated_copy() as clone:
        assert not clone.accelerated
        assert clone.evaluate("all") == reference.evaluate("all")


def test_item_inspection_shards_replay_the_same_equipment(
    pair: tuple[Engine, Engine],
) -> None:
    reference, fast = pair
    specs = [
        {"unique": title}
        for title in ("Drillneck", "Lioneye's Remorse", "The Wasp Nest")
    ] * 36
    for engine in pair:
        seed(engine, 85)
        engine.equip("Weapon 1", unique="Quill Rain")

    before = reference.item_candidates("Weapon 2", specs, selection=True)
    assert fast.item_candidates("Weapon 2", specs, selection=True) == before
    assert [item["fits"] for item in before[:3]] == [True, False, False]

    for engine in pair:
        engine.equip("Weapon 1", unique="The Wasp Nest")
    after = reference.item_candidates("Weapon 2", specs, selection=True)
    assert fast.item_candidates("Weapon 2", specs, selection=True) == after
    assert [item["fits"] for item in after[:3]] == [False, True, True]


@pytest.mark.parametrize("phase", ["gear", "supports", "tree", "build"])
def test_search_keeps_every_move_and_export(
    pair: tuple[CandidateTrace, CandidateTrace], phase: str
) -> None:
    gear = GearSearchOptions(
        slots=("Ring 1", "Ring 2"),
        bases=3,
        rounds=3,
        rares=RareQuality(prefixes=1, suffixes=1),
    )
    supports = SupportSearchOptions(links=3, passes=3)
    tree = TreeSearchOptions(horizon=3, refinements=1)
    goal = balanced_goal()
    results = []
    for e in pair:
        seed(e, 35)
        e.start_trace()
        start = perf_counter()
        if phase == "gear":
            moves = asdict(search_gear(e, goal, gear))
        elif phase == "supports":
            moves = asdict(search_supports(e, goal, supports))
        elif phase == "tree":
            moves = asdict(search_tree(e, goal, tree))
        else:
            moves = asdict(
                search_build(
                    e,
                    goal,
                    BuildSearchOptions(
                        gear=gear,
                        supports=supports,
                        tree=tree,
                        rounds=3,
                        parts=("supports", "gear", "tree"),
                    ),
                )
            )
        print(f"{phase} accelerated={e.accelerated} took {perf_counter() - start:.3f}s")
        results.append((moves, e.export_code(), e.evaluate("all")))
    assert results[0] == results[1]
    assert pair[0].candidates and pair[0].candidates == pair[1].candidates
    print(f"{phase} matched {len(pair[0].candidates)} distinct state/candidate queries")


def test_all_stats_and_full_dps_on_live_character(pair: tuple[Engine, Engine]) -> None:
    reference, fast = pair
    code = real_characters.code(real_characters.RIGHTEOUS_FIRE)
    for e in pair:
        e.import_code(code)
    cases: list[dict[str, Any]] = [
        {},
        {"customMods": False},
        {"config": {"conditionBeenHitRecently": True}},
        {"item": {"slot": "Helmet", "remove": True}},
        {"flasks": {"Flask 1": False}},
        {"extraMods": ["+17 to maximum Life"]},
    ]
    for full in (True, False):
        expected = reference.what_if(cases, stats="all", full_dps=full)
        assert fast.what_if(cases, stats="all", full_dps=full) == expected
    for e in pair:
        e.set_level(94)
    assert fast.what_if(cases, stats="all") == reference.what_if(cases, stats="all")


def test_override_priority_and_untouched_masteries(pair: tuple[Engine, Engine]) -> None:
    reference, fast = pair
    for e in pair:
        seed(e, 80)
        e.set_config(
            {},
            custom_mods="Your Maximum Resistances are 85%\n+200% to all Elemental Resistances",
        )
        e.equip("Body Armour", unique="Loreweave")
    nodes = reference.nodes(types=["Mastery", "Normal"], paths=True)
    # 같은 마스터리 노드 ID의 서로 다른 효과도 주 능력치·요구치와 함께 비교한다.
    mastery = next(
        n
        for n in nodes
        if n["type"] == "Mastery" and len(n["effects"]) >= 2 and n.get("pathDist")
    )
    normal = next(n for n in nodes if n["type"] == "Normal" and n.get("pathDist") == 1)
    cases: list[dict[str, Any]] = [
        {},
        {"addNodes": [normal["id"]]},
        {"addNodes": [normal["id"]], "includePath": True},
        *[
            {
                "addNodes": [mastery["id"]],
                "includePath": True,
                "masteryEffects": {str(mastery["id"]): effect["id"]},
            }
            for effect in mastery["effects"][:2]
        ],
        {"config": {"conditionBeenHitRecently": True}},
        {"customMods": False},
        {},
    ]
    result = fast.what_if(cases, stats="all", full_dps=True)
    assert result == reference.what_if(cases, stats="all", full_dps=True)
    assert result["results"][0]["stats"]["FireResist"] == 85
    assert result["results"][6]["stats"]["FireResist"] < 85
    result["results"][0]["stats"]["FireResist"] = 0
    assert result["results"][-1]["stats"]["FireResist"] == 85
    assert (
        fast.what_if(cases, stats="all", full_dps=True)["results"][0]["stats"][
            "FireResist"
        ]
        == 85
    )


def test_shards_keep_order_validation_and_state(pair: tuple[Engine, Engine]) -> None:
    reference, fast = pair
    for e in pair:
        seed(e, 85)
    cases = [{"extraMods": [f"+{i} to maximum Life"]} for i in range(1, 142)]
    for level in (85, 84):
        if level == 84:
            for e in pair:
                e.set_level(level)
        before = reference.export_code()
        results = reference.what_if(cases, stats=["Life", "CombinedDPS", "ReqInt"])
        assert fast.what_if(cases, stats=["Life", "CombinedDPS", "ReqInt"]) == results
        assert reference.export_code() == fast.export_code() == before
    bad: list[dict[str, Any]] = [
        cases[0],
        *cases,
        {"item": {"slot": "Missing socket", "remove": True}},
    ]
    errors = []
    for e in pair:
        with pytest.raises(EngineCommandError) as failure:
            e.what_if(bad, stats=["Life"])
        errors.append(
            (failure.value.code, failure.value.message, failure.value.details)
        )
    assert errors[0] == errors[1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(fast.what_if, cases, stats=["Life"]) for _ in range(2)]
        assert (
            jobs[0].result()
            == jobs[1].result()
            == reference.what_if(cases, stats=["Life"])
        )
    snapshot = reference.save_xml()
    for e in pair:
        e.set_level(62)
        e.load_xml(snapshot, "replacement")
        e.set_level(88)
    assert fast.what_if(cases, stats=["Life"]) == reference.what_if(
        cases, stats=["Life"]
    )
    assert fast.export_code() == reference.export_code()


def test_equal_travel_nodes_keep_radius_and_passive_counts(
    pair: tuple[Engine, Engine],
) -> None:
    reference, fast = pair
    for e in pair:
        seed(e, 90)
        e.allocate(36634)
    plain = {
        n["id"]: n
        for n in reference.nodes(allocated=False, types=["Normal"])
        if n["stats"] == ["+10 to Intelligence"]
    }
    assert len(plain) > 5
    cases = [{"addNodes": [i]} for i in plain]
    stats = ["Int", "Str", "CombinedDPS", "TotalEHP"]
    normal = reference.what_if(cases, stats=stats)
    assert fast.what_if(cases, stats=stats) == normal
    for e in pair:
        e.equip(
            "Jewel 36634", unique="Lethal Pride", variant="Rakiata (Tempered by War)"
        )
    with_jewel = reference.what_if(cases, stats=stats)
    assert fast.what_if(cases, stats=stats) == with_jewel
    assert len({row["stats"]["Str"] for row in with_jewel["results"]}) >= 2


def test_incompatible_supports_keep_requirements_and_secondary_skills(
    pair: tuple[Engine, Engine],
) -> None:
    reference, fast = pair
    groups = [
        {
            "gems": [
                {"name": "Arc", "level": 1},
                {"name": "Added Lightning Damage", "level": 10},
            ]
        }
    ]
    names = (
        "Melee Physical Damage",
        "Pulverise",
        "Greater Volley",
        "Multistrike",
        "Faster Attacks",
        "Added Cold Damage",
    )
    cases = [
        {"gem": {"group": 1, "index": index, "name": name, "level": 20}}
        for index in (2, 3)
        for name in names
    ]
    for active in (False, True):
        for e in pair:
            seed(e, 90)
            e.set_skills(
                groups
                if not active
                else [
                    {
                        "gems": [*groups[0]["gems"], {"name": "Lightning Strike"}],
                        "includeInFullDPS": True,
                    }
                ]
            )
        calculated = reference.what_if(cases, stats="all", full_dps=True)
        assert fast.what_if(cases, stats="all", full_dps=True) == calculated
        assert len({row["stats"].get("ReqStr", 0) for row in calculated["results"]}) > 1
        assert fast.export_code() == reference.export_code()
