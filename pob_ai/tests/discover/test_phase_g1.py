"""아이템 이름을 힌트로 주지 않고 전환 임계값과 충전 연쇄를 실제 PoB로 검증한다."""

from dataclasses import asdict

import pytest

from pob_ai.discover import (
    Archetype,
    InteractionIndex,
    PortfolioOptions,
    SynergyOptions,
    run_portfolio,
    synthesize_synergies,
)
from pob_ai.engine import Engine
from pob_ai.search import BuildSearchOptions, Goal, SupportSearchOptions
from pob_ai.validate import HONEST_COMBAT_CONFIG


def arc_seed(engine: Engine) -> None:
    engine.new_build("Arc mechanic survey")
    engine.set_class("Templar")
    engine.set_level(95)
    engine.set_config({"enemyIsBoss": "Pinnacle", "resistancePenalty": -60})
    gear = {
        "Weapon 1": (
            "Sage Wand",
            "70% increased Spell Damage\n60% increased Mana Regeneration Rate",
        ),
        "Helmet": (
            "Great Crown",
            "+85 to maximum Life\n+50 to Strength\n+45% to Fire Resistance\n+30% to Chaos Resistance",
        ),
        "Gloves": (
            "Samite Gloves",
            "+85 to maximum Life\n+50 to Dexterity\n+45% to Fire Resistance\n+30% to Chaos Resistance",
        ),
        "Boots": (
            "Silk Slippers",
            "+85 to maximum Life\n+50 to Strength\n+45% to Cold Resistance\n+30% to Chaos Resistance",
        ),
        "Body Armour": (
            "Simple Robe",
            "+110 to maximum Life\n+45% to Fire Resistance\n+45% to Cold Resistance",
        ),
        "Ring 1": (
            "Amethyst Ring",
            "+70 to maximum Life\n+50 to Strength\n+45% to Cold Resistance\n60% increased Mana Regeneration Rate",
        ),
        "Ring 2": (
            "Amethyst Ring",
            "+70 to maximum Life\n+50 to Dexterity\n+45% to Fire Resistance\n60% increased Mana Regeneration Rate",
        ),
        "Amulet": (
            "Lapis Amulet",
            "+70 to maximum Life\n+45 to Intelligence\n+35% to Cold Resistance\n60% increased Mana Regeneration Rate",
        ),
        "Belt": (
            "Heavy Belt",
            "+90 to maximum Life\n+50 to Strength\n+45% to Fire Resistance\n+35% to Cold Resistance",
        ),
    }
    for slot, (base, lines) in gear.items():
        if slot.startswith("Ring") or slot == "Amulet":
            lines += "\nNon-Channelling Skills have -7 to Total Mana Cost"
        elif slot != "Belt":
            lines = (
                ("Sockets: B-B-B" if slot == "Weapon 1" else "Sockets: B-B-B-B")
                + "\n"
                + lines
            )
        engine.equip(slot, raw=f"Rarity: RARE\nSurvey gear\n{base}\n{lines}")
    nodes = {n["name"]: n["id"] for n in engine.nodes(types=["Notable"])}
    for name in (
        "Deep Wisdom",
        "Practical Application",
        "Devotion",
        "Purity of Flesh",
        "Discipline and Training",
    ):
        engine.allocate(nodes[name])
    engine.set_skills([{"slot": "Helmet", "gems": [{"name": "Arc", "level": 18}]}])


@pytest.mark.parametrize(
    "conversion", [True, False], ids=["incoming-conversion", "charge-chain"]
)
def test_synthesize_and_scout_atomic_puzzle(engine: Engine, conversion: bool) -> None:
    arc_seed(engine)
    original = engine.save_xml()
    goal = Goal(
        {"CombinedDPS": 1, "LightningMaximumHitTaken": 0.6}
        if conversion
        else {"CombinedDPS": 1, "TotalEHP": 0.15}
    )
    topic = "damage taken as" if conversion else "charge chain"
    survey = synthesize_synergies(
        engine, goal, SynergyOptions(topic=topic, max_probes=18)
    )
    assert engine.save_xml() == original
    bundles = [
        b
        for b in survey.bundles
        if b.without_piece
        and (
            any(p.role == "aura" for p in b.roles)
            if conversion
            else any(p.role == "bridge" for p in b.roles)
        )
    ]
    assert bundles, survey.rejected
    bundle = bundles[0]
    arch, actual = bundle.archetype, bundle.measured_stats
    assert 5 <= len(bundle.roles) <= (8 if conversion else 7)
    assert len(bundle.without_piece) == len(bundle.piece_gains) == len(bundle.roles)
    assert bundle.synergy_excess > 0 and not arch.config
    assert bundle.synergy_excess == pytest.approx(
        bundle.bundle_fitness
        - bundle.baseline_fitness
        - sum(max(0, g) for g in bundle.piece_gains.values())
    )
    if conversion:
        assert arch.items["Body Armour"]["unique"] == "Doryani's Prototype"
        assert (
            actual["LightningResist"] < 0
            and actual["LightningEnemyResistEqualToYours"] == 1
        )
        assert (
            actual["LightningDamageFromHitsTakenAsOther"]
            == actual["LightningDamageOverTimeTakenAsOther"]
            == 100
        )
        for p in bundle.roles:
            partial = bundle.without_piece[p.name]
            if p.role in ("conversion", "aura"):
                assert partial["LightningDamageFromHitsTakenAsOther"] < 100
            if p.role == "amplifier":
                assert partial["LightningResist"] > actual["LightningResist"]
        broken = min(
            bundle.without_piece[p.name]["fitness"]
            for p in bundle.roles
            if p.role in ("conversion", "aura")
        )
        assert bundle.bundle_fitness > 1.2 * broken
    else:
        charge = bundle.requirements[0].label
        assert actual[charge] == actual[charge + "Max"] > 0
        for p in bundle.roles:
            if p.role in ("supplier", "bridge", "activator"):
                assert bundle.without_piece[p.name][charge] < actual[charge]
        bridge = next(p for p in bundle.roles if p.role == "bridge")
        assert bundle.without_piece[bridge.name]["fitness"] < bundle.bundle_fitness
    print(
        arch.name,
        actual,
        "fitness",
        bundle.bundle_fitness,
        "excess",
        bundle.synergy_excess,
    )
    print("without", {key: row["fitness"] for key, row in bundle.without_piece.items()})
    replay = run_portfolio(
        engine,
        [Archetype("Seed"), Archetype.from_spec(asdict(arch))],
        bundle.with_requirements(goal),
        PortfolioOptions(
            BuildSearchOptions(
                parts=("supports",),
                rounds=1,
                supports=SupportSearchOptions(links=1, passes=0),
            ),
            finalists=2,
        ),
    )
    entry = replay.candidates[1]
    assert entry.scout and entry.final, entry.error
    assert entry.scout.fitness == pytest.approx(bundle.bundle_fitness)
    engine.import_code(entry.final.build.code)
    engine.set_config(HONEST_COMBAT_CONFIG)
    result = engine.evaluate(list(actual))["stats"]
    for key, value in actual.items():
        assert result[key] == pytest.approx(value)
    active = {s["name"] for s in engine.item_slots() if s["active"] and s.get("item")}
    assert set(arch.items) <= active


def test_catalogue_signed_ring_and_equipped_keystone(engine: Engine) -> None:
    catalogue = InteractionIndex(engine)
    ring = next(
        f
        for row in catalogue.modifier_rows("Ventor's Gamble")
        for f in row["effects"]
        if f["stat"] == "stat:LightningResist"
    )
    assert ring["roll0"] < 0 < ring["roll1"]
    assert any(
        f["stat"] == "stat:ReflectOppositeRing"
        for row in catalogue.modifier_rows("Kalandra's Touch")
        for f in row["effects"]
    )
    before = engine.evaluate(["LightningResist"])["stats"]["LightningResist"]
    engine.equip("Ring 1", unique="Ventor's Gamble", unique_roll=0)
    engine.equip("Ring 2", unique="Kalandra's Touch")
    assert (
        engine.evaluate(["LightningResist"])["stats"]["LightningResist"]
        == before + 2 * ring["roll0"]
    )
    direct = next(
        row
        for row in catalogue.modifier_rows("Mahuxotl's Machination")
        if row.get("itemKeystone") == "Divine Flesh"
        and any(f["stat"] == "stat:ElementalDamageTakenAsChaos" for f in row["effects"])
    )
    stats = [
        "LightningDamageFromHitsTakenAsOther",
        "LightningDamageOverTimeTakenAsOther",
    ]
    engine.equip("Weapon 2", unique=direct["name"])
    assert engine.evaluate(stats)["stats"] == dict.fromkeys(stats, 50)
    hit_only = engine.what_if(
        [{"extraMods": ["50% of Lightning Damage from Hits taken as Fire Damage"]}],
        stats=stats,
    )["results"][0]["stats"]
    assert [hit_only[s] for s in stats] == [100, 50]
