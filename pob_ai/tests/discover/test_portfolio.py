import pytest

from pob_ai.discover import Archetype, DiscoverError, PortfolioOptions, run_portfolio
from pob_ai.engine import Engine
from pob_ai.validate import REFUND_UTILITY_STATS, passive_utility_losses
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    SupportSearchOptions,
    TreeSearchOptions,
)


def _options(finalists: int = 2) -> PortfolioOptions:
    return PortfolioOptions(
        BuildSearchOptions(
            parts=("supports",),
            rounds=1,
            supports=SupportSearchOptions(links=4, passes=0),
        ),
        finalists,
    )


def test_hypotheses_scout_from_one_seed_and_keep_best_final(witch: Engine) -> None:
    witch.load_xml(witch.save_xml(), "Tournament")
    goal = Goal({"Life": 1})
    result = run_portfolio(
        witch,
        [
            Archetype("Seed"),
            Archetype(
                "Life",
                items={"Amulet": {"unique": "Bloodgrip"}},
                passives=("Heart and Soul",),
                skills=(
                    {"label": "independent", "gems": [{"name": "Clarity", "level": 1}]},
                ),
            ),
            Archetype("Impossible", ascendancy="Missing class"),
        ],
        goal,
        _options(),
    )
    seed, life, bad = result.candidates
    assert result.winner is life and result.finalists == (life, seed)
    assert bad.error and bad.scout is None and bad.final is None
    assert life.final and life.scout and seed.final and seed.scout
    assert (
        life.final.fitness > seed.final.fitness
        and life.scout.fitness > seed.scout.fitness
    )
    assert (
        life.pinned_passives
        and len(witch.get_skills()["groups"]) == 2
        and witch.summary()["name"] == "Tournament"
    )
    assert witch.get_item("Amulet")["item"]["title"] == "Bloodgrip"
    witch.import_code(seed.final.build.code)
    assert (
        "item" not in witch.get_item("Amulet")
        and len(witch.get_skills()["groups"]) == 1
    )


def test_configuration_cannot_buy_a_higher_tournament_score(witch: Engine) -> None:
    result = run_portfolio(
        witch,
        [Archetype("Ordinary"), Archetype("Charges", config={"usePowerCharges": True})],
        Goal({"CombinedDPS": 1}),
        _options(),
    )
    first, second = result.candidates
    assert first.scout and second.scout
    assert (
        second.scout.build.profile["stats"]["CombinedDPS"]
        > first.scout.build.profile["stats"]["CombinedDPS"]
    )
    assert first.scout.fitness == pytest.approx(second.scout.fitness)
    assert result.winner is first


def test_failed_hypotheses_restore_name_items_configuration_and_skills(
    witch: Engine,
) -> None:
    witch.load_xml(witch.save_xml(), "Original Arc")
    before = witch.evaluate(["Life", "CombinedDPS"])
    skills = witch.get_skills()
    with pytest.raises(DiscoverError, match="no hypothesis completed"):
        run_portfolio(
            witch,
            [
                Archetype(
                    "A",
                    items={"Amulet": {"unique": "Bloodgrip"}},
                    config={"unknown-option": 1},
                ),
                Archetype("B", bloodline="not in the tree"),
            ],
            Goal({"Life": 1}),
            _options(),
        )
    assert (
        witch.summary()["name"] == "Original Arc"
        and witch.evaluate(["Life", "CombinedDPS"]) == before
    )
    assert witch.get_skills() == skills and "item" not in witch.get_item("Amulet")


def test_delivery_hypothesis_must_actually_support_the_main_skill(
    witch: Engine,
) -> None:
    opts = PortfolioOptions(
        BuildSearchOptions(
            parts=("supports",),
            rounds=1,
            supports=SupportSearchOptions(links=5, passes=0),
        )
    )
    result = run_portfolio(
        witch,
        [
            Archetype("Totems", supports=("Spell Totem",)),
            Archetype("Melee", supports=("Melee Splash",)),
        ],
        Goal({"CombinedDPS": 1}),
        opts,
    )
    assert result.winner.archetype.name == "Totems"
    assert "Spell Totem" in witch.get_skills(applied_supports=True)["appliedSupports"]
    assert "do not apply" in (result.candidates[1].error or "")


def test_gear_optimisation_keeps_a_delivery_hypothesis_working(witch: Engine) -> None:
    witch.set_config(custom_mods="+300 to all Attributes")
    options = BuildSearchOptions(
        parts=("gear",),
        rounds=1,
        supports=SupportSearchOptions(links=5),
        gear=GearSearchOptions(
            slots=("Body Armour",),
            rares=None,
            uniques=False,
            rounds=1,
            candidates=(
                {"unique": "Mantle of Dreams"},
                {"craft": {"base": "Vaal Regalia"}},
            ),
        ),
    )
    result = run_portfolio(
        witch,
        [Archetype("Casting"), Archetype("Totems", supports=("Spell Totem",))],
        Goal({"EnergyShield": 1}),
        PortfolioOptions(options, finalists=2),
    )
    cast, totems = result.candidates
    assert cast.final and totems.scout and totems.final
    gear = totems.scout.build.search.rounds[0].gear
    assert gear and any("would disable kept" in item.reason for item in gear.rejected)
    for stage, base in (
        (cast.final, "Twilight Regalia"),
        (totems.final, "Vaal Regalia"),
    ):
        witch.import_code(stage.build.code)
        assert witch.get_item("Body Armour")["item"]["baseName"] == base
    assert "Spell Totem" in witch.get_skills(applied_supports=True)["appliedSupports"]


def test_finalist_can_refund_passives_taken_during_scout(witch: Engine) -> None:
    # 예선(scout)에서 stack_stats로 찍은 마나 패시브가 결선(final)에서 사용자 노드로 오인돼 잠기지 않아야 한다.
    witch.set_level(30)
    goal = Goal({"CombinedDPS": 1.0})
    options = PortfolioOptions(
        BuildSearchOptions(
            parts=("tree",),
            rounds=1,
            tree=TreeSearchOptions(horizon=4, refinements=2),
        ),
        finalists=2,
    )
    result = run_portfolio(
        witch,
        [Archetype("Mana", stack_stats={"Mana": 1.0}), Archetype("Seed")],
        goal,
        options,
    )
    mana = result.candidates[0]
    assert mana.scout is not None and mana.final is not None
    final_tree = mana.final.build.search.rounds[0].tree
    assert final_tree is not None

    # 예선 시점 코드에서 목표에 기여하지 않으면서 유틸리티만 쥔 가지들이 결선에서 실제로 회수됐는지 직접 검증한다.
    witch.import_code(mana.scout.build.code)
    branches = [
        n
        for n in witch.nodes(allocated=True)
        if n["type"] not in ("ClassStart", "AscendClassStart")
    ]
    answer = witch.what_if(
        [{"removeNodes": [n["id"]], "includeDependents": True} for n in branches],
        stats=sorted({*goal.stats, *REFUND_UTILITY_STATS}),
    )
    base = answer["base"]["stats"]
    idle = {
        n["id"]
        for n, out in zip(branches, answer["results"], strict=True)
        if goal.fitness(out["stats"]) >= goal.fitness(base)
        and passive_utility_losses(base, out["stats"])
    }
    assert idle
    given_back = {
        node
        for move in final_tree.moves
        if move.kind == "remove"
        for node in move.nodes
    }
    assert idle <= given_back
    assert mana.final.fitness > mana.scout.fitness
