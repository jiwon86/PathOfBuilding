import pytest

from pob_ai.discover import (
    Archetype,
    Idea,
    PortfolioOptions,
    SynergyOptions,
    SynergySurvey,
    run_portfolio,
    synthesize_synergies,
    try_idea,
)
from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    Requirement,
    SupportSearchOptions,
)


from ..helpers import spell_synergy_seed


GOAL = Goal({"CombinedDPS": 1, "TotalEHP": 0.5})


@pytest.fixture(scope="module")
def unhinted() -> tuple[str, SynergySurvey]:
    with Engine() as engine:
        spell_synergy_seed(engine)
        engine.set_config({"conditionEnemyMoving": True})
        xml, config = engine.save_xml(), engine.get_config()
        stats = engine.evaluate(["Str", "ReqStr", "Dex", "ReqDex", "Int", "ReqInt"])[
            "stats"
        ]
        assert all(stats[k] >= stats.get("Req" + k, 0) for k in ("Str", "Dex", "Int"))
        original = engine.evaluate(["CombinedDPS", "LifeUnreserved"])
        survey = synthesize_synergies(engine, GOAL)
        assert (
            engine.save_xml() == xml and engine.summary()["name"] == "Arc survey seed"
        )
        assert engine.evaluate(["CombinedDPS", "LifeUnreserved"]) == original
        assert engine.get_config() == config
    return xml, survey


def test_unhinted_spell_seed_discovers_a_sustained_nonadditive_bundle(
    unhinted: tuple[str, SynergySurvey],
) -> None:
    _, survey = unhinted
    fitness = [b.bundle_fitness for b in survey.bundles]
    assert fitness == sorted(fitness, reverse=True)
    best = max(
        (b for b in survey.bundles if b.sustained_flasks),
        key=lambda b: b.synergy_excess,
    )
    assert best.archetype.items["Flask 1"] == {"unique": "Coruscating Elixir"}
    assert best.sustained_flasks == {"Flask 1": 100}
    assert best.piece_gains["Coruscating Elixir"] <= 0
    assert best.synergy_excess == pytest.approx(
        best.bundle_fitness
        - best.baseline_fitness
        - sum(max(0, g) for g in best.piece_gains.values())
    )
    assert best.synergy_excess > 0 and best.bundle_fitness > best.baseline_fitness
    assert {p.role for p in best.roles} == {"payoff", "enabler", "safeguard"}
    assert any("condition:LowLife" in step for step in best.causal_chain)
    assert len(best.roles) == len(best.piece_gains) == 4 and not best.archetype.config


def test_portfolio_replays_jewel_conversion_empty_slots_and_life_reservation(
    engine: Engine, unhinted: tuple[str, SynergySurvey]
) -> None:
    xml, survey = unhinted
    engine.load_xml(xml, "Replay")
    bundle = max(
        (b for b in survey.bundles if b.sustained_flasks),
        key=lambda b: b.synergy_excess,
    )
    jewel_slot = next(s for s in bundle.archetype.items if s.startswith("Jewel "))
    socket_path = next(
        n["path"]
        for n in engine.nodes(types=["Socket"], paths=True)
        if n["id"] == int(jewel_slot.split()[1])
    )
    goal = bundle.with_requirements(GOAL)
    assert goal.requirements == (Requirement("Flask1MinUptime", 100, 15),)
    assert bundle.with_requirements(goal) == goal
    result = run_portfolio(
        engine,
        [Archetype("Seed"), bundle.archetype],
        goal,
        PortfolioOptions(
            BuildSearchOptions(
                parts=("supports",),
                rounds=1,
                supports=SupportSearchOptions(links=1, passes=0),
            )
        ),
    )
    winner = result.winner
    assert winner.archetype == bundle.archetype and winner.final and winner.final.passes
    assert winner.final.fitness == pytest.approx(bundle.bundle_fitness)
    assert not [f for f in winner.final.findings if f.rule == "chaos-flask-uptime"]
    assert engine.evaluate(["Flask1MinUptime"])["stats"]["Flask1MinUptime"] == 100
    assert engine.modifier_inputs(["condition:LowLife"])["condition:LowLife"]
    jewel = next(
        s for s in engine.item_slots() if s["kind"] == "jewel" and s.get("item")
    )
    assert jewel["active"] and jewel["nodeId"] in winner.pinned_passives
    assert set(socket_path) <= winner.pinned_passives
    assert any(
        n["name"] == "The Traitor" and n["id"] in winner.pinned_passives
        for n in engine.nodes(allocated=True, types=["Keystone"])
    )
    empty = [s for s, i in bundle.archetype.items.items() if i.get("remove")]
    assert len(empty) == 3 and all("item" not in engine.get_item(s) for s in empty)


def test_attribute_supplier_and_damage_payoff_share_the_native_strength_stat(
    engine: Engine,
) -> None:
    spell_synergy_seed(engine)
    survey = synthesize_synergies(engine, GOAL, SynergyOptions(query="The Tactician"))
    bundle = next(
        b
        for b in survey.bundles
        if {p.name for p in b.roles} == {"The Tactician", "Doon Cuebiyari"}
    )
    payoff, enabler = bundle.roles
    assert "stat:Str" in payoff.inputs and "stat:Str" in enabler.outputs
    assert "stat:Damage" in payoff.outputs and bundle.synergy_excess > 0
    assert not bundle.archetype.config and not bundle.sustained_flasks


def test_spell_only_payoff_cannot_take_credit_for_an_attacks_travel_stats(
    engine: Engine,
) -> None:
    spell_synergy_seed(engine)
    engine.change_gem(2, 1, "Frenzy", level=12)
    assert engine.modifier_inputs(["flag:Spell", "flag:Attack"]) == {
        "flag:Spell": False,
        "flag:Attack": True,
    }
    survey = synthesize_synergies(
        engine, GOAL, SynergyOptions(query="Pain Attunement", max_probes=10)
    )
    assert not survey.bundles
    assert (
        survey.rejected["payoff passive has no gain with its travel path held fixed"]
        > 0
    )


def test_shrine_amplification_needs_an_actual_buff_and_pins_flaskless_variants(
    engine: Engine,
) -> None:
    spell_synergy_seed(engine)
    engine.set_class("Marauder")
    for slot, base in (
        ("Gloves", "Titan Gauntlets"),
        ("Ring 1", "Coral Ring"),
        ("Ring 2", "Coral Ring"),
    ):
        engine.equip(slot, raw=f"Rarity: RARE\nStrength gear\n{base}\n+55 to Strength")
    engine.equip("Belt", unique="Cyclopean Coil")
    engine.equip("Boots", unique="Alberon's Warpath")
    engine.set_skills(
        [
            {"slot": "Weapon 1", "gems": [{"name": "Arc", "level": 1}]},
            {"slot": "Helmet", "gems": [{"name": "Clarity", "level": 12}]},
        ]
    )
    for node in engine.nodes(types=["Notable"]):
        if node["name"] == "Utmost Might" or node["stats"] == ["+30 to Strength"]:
            engine.allocate(node["id"])
    survey = synthesize_synergies(
        engine, GOAL, SynergyOptions(topic="Shrine", max_probes=45)
    )
    pair = next(
        b
        for b in survey.bundles
        if {p.name for p in b.roles} == {"The Gull", "Blunderbore"}
    )
    assert pair.synergy_excess > 0 and not pair.archetype.config
    flaskless = next(
        b
        for b in survey.bundles
        if b.archetype.items.get("Belt", {}).get("alt_variants")
    )
    assert all(
        flaskless.archetype.items[f"Flask {n}"] == {"remove": True} for n in range(1, 6)
    )
    assert len({b.archetype.name for b in survey.bundles}) == len(survey.bundles)


def test_try_idea_intentionally_empties_and_pins_a_previously_active_flask(
    engine: Engine,
) -> None:
    spell_synergy_seed(engine)
    engine.equip("Flask 2", craft={"base": "Granite Flask"})
    engine.set_flask_active("Flask 2", True)
    options = BuildSearchOptions(
        parts=("flasks",),
        rounds=1,
        flasks=GearSearchOptions(
            slots=("Flask 2",),
            uniques=False,
            rares=None,
            candidates=({"craft": {"base": "Granite Flask"}},),
        ),
    )
    trial = try_idea(
        engine,
        engine.save_xml(),
        Idea("Empty slot", {"Flask 2": {"remove": True}}),
        GOAL,
        options,
    )
    assert not trial.lines and not trial.unexplained
    assert not engine.get_item("Flask 2").get(
        "flaskActive"
    ) and "item" not in engine.get_item("Flask 2")
    assert trial.with_idea.search.rounds and trial.without.profile["flasks"]
