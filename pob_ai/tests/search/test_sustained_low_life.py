import pytest

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.search import (
    FLASK_SLOTS,
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    Requirement,
    SkillPackageOptions,
    search_build,
    search_skills,
)
from pob_ai.validate import CAUTION, Finding, describe, judge


_GOAL = Goal({"CombinedDPS": 1, "TotalEHP": 0.5})
_DEFENCES = [
    "Life",
    "LifeUnreserved",
    "ManaUnreserved",
    "ChaosMaximumHitTaken",
    "EnergyShield",
    "CombinedDPS",
    "TotalEHP",
]


def _traitor(engine: Engine) -> None:
    engine.allocate(33989)
    engine.equip(
        "Jewel 33989", unique="Brutal Restraint", variant="Balbala (The Traitor)"
    )
    engine.allocate(49639)
    engine.equip("Flask 1", unique="Coruscating Elixir")
    engine.set_flask_active("Flask 1", True)


def _aura_build(engine: Engine, *, warded: bool = True) -> int:
    engine.set_class("Witch")
    engine.set_level(90)
    gear = {
        "Weapon 1": "Test Wand\nImbued Wand\nSockets: B B B\n60% increased Spell Damage",
        "Body Armour": "Test Regalia\nVaal Regalia\nSockets: R-B\n+130 to maximum Energy Shield\n170% increased Energy Shield"
        if warded
        else "Life Armour\nAstral Plate\nSockets: R-B\n+90 to maximum Life",
        "Helmet": "Test Crown\nHubris Circlet\nSockets: B\n+100 to maximum Energy Shield\n140% increased Energy Shield"
        if warded
        else "Life Helm\nRoyal Burgonet\nSockets: B\n+85 to maximum Life",
        "Ring 1": "Recovery Loop\nPaua Ring\nRegenerate 100 Mana per second",
    }
    for slot, item in gear.items():
        engine.equip(slot, raw="Rarity: RARE\n" + item)
    engine.equip("Amulet", unique="Astramentis")
    if warded:
        _traitor(engine)
    pain = next(
        n["id"]
        for n in engine.nodes(types=["Keystone"])
        if n["name"] == "Pain Attunement"
    )
    engine.allocate(pain)
    engine.set_skills(
        [
            {"slot": "Weapon 1", "gems": [{"name": name, "level": 15}]}
            for name in ("Arc", "Wrath", "Discipline" if warded else "Herald of Ice")
        ]
        + [{"slot": "Helmet", "gems": [{"name": "Conductivity", "level": 15}]}]
    )
    return pain


def test_traitor_search_empties_only_the_slots_needed_by_its_pinned_flask(
    engine: Engine,
) -> None:
    engine.set_class("Ranger")
    engine.set_level(90)
    _traitor(engine)
    for slot in FLASK_SLOTS[1:]:
        engine.equip(slot, craft={"base": "Granite Flask"})
        engine.set_flask_active(slot, True)
    assert engine.get_item("Flask 1")["minUptime"] == 0
    goal = Goal(
        {"Life": 1},
        (
            Requirement("Flask1MinUptime", 100, 15),
            Requirement("FireResist", 75, 15),
        ),
    )
    result = search_build(
        engine,
        goal,
        BuildSearchOptions(
            honest=True,
            rounds=2,
            parts=("flasks",),
            pinned_flasks=frozenset({"Flask 1"}),
            flasks=GearSearchOptions(
                slots=FLASK_SLOTS,
                uniques=False,
                rares=None,
                candidates=({"craft": {"base": "Bismuth Flask"}},),
            ),
        ),
    )
    moves = [m for turn in result.rounds if turn.flasks for m in turn.flasks.moves]
    assert len(moves) == 3 and all(
        m.item == {"remove": True} and m.slot != "Flask 1" for m in moves
    )
    assert sum("item" not in engine.get_item(s) for s in FLASK_SLOTS) == 3
    flask = engine.get_item("Flask 1")
    assert (
        flask["minUptime"] == 100 and flask["flaskSustained"] and flask["flaskActive"]
    )
    assert result.fitness > result.fitness_before and set(result.shortfalls) == {
        "FireResist"
    }


def test_linked_group_preview_matches_equipping_and_restores_the_build(
    engine: Engine,
) -> None:
    _aura_build(engine)
    before = engine.get_skills()
    group = {
        "slot": "Body Armour",
        "gems": [
            {"name": "Herald of Thunder", "level": 15},
            {"name": "Arrogance", "level": 10},
        ],
    }
    asked = [*_DEFENCES, "FullDPS"]
    predicted = engine.what_if([{"addGroup": group}, {}], stats=asked, full_dps=True)
    assert engine.get_skills() == before
    assert predicted["results"][1]["stats"] == predicted["base"]["stats"]
    with pytest.raises(EngineCommandError) as bad:
        engine.what_if(
            [
                {"addGroup": group},
                {"addGroup": {"gems": [{"name": "Arc"}, {"name": "nonexistent gem"}]}},
            ],
            stats=asked,
        )
    assert bad.value.code == "unknown_gem" and engine.get_skills() == before
    engine.add_skill_groups([group])
    assert engine.evaluate(asked)["stats"] == pytest.approx(
        predicted["results"][0]["stats"]
    )
    assert engine.get_skills()["groups"][:-1] == before["groups"]
    damage_group = {
        "includeInFullDPS": True,
        "gems": [
            {"name": "Spark", "level": 10},
            {"name": "Added Cold Damage", "level": 10},
        ],
    }
    hit = engine.what_if(
        [{"addGroup": damage_group}], stats=["FullDPS"], full_dps=True
    )["results"][0]["stats"]
    engine.add_skill_groups([damage_group])
    assert (
        hit == pytest.approx(engine.evaluate(["FullDPS"])["stats"])
        and hit["FullDPS"] > 0
    )


def test_search_triggers_pain_attunement_and_judges_an_actual_gap(
    engine: Engine,
) -> None:
    pain = _aura_build(engine)
    saved = engine.get_config()
    assert not saved["values"].get("conditionLowLife")
    result = search_skills(engine, _GOAL)
    (move,) = result.moves
    assert move.name == "Herald of Thunder" and move.supports == (
        {"name": "Arrogance", "level": 20},
    )
    stats = engine.evaluate(_DEFENCES)["stats"]
    assert 0 < stats["LifeUnreserved"] <= stats["Life"] / 2 < stats["EnergyShield"]
    assert result.fitness > result.fitness_before * 1.25
    no_pain = engine.what_if([{"removeNodes": [pain]}], stats=["CombinedDPS"])[
        "results"
    ][0]["stats"]
    assert stats["CombinedDPS"] / no_pain["CombinedDPS"] == pytest.approx(
        1.3, rel=0.001
    )
    assert engine.get_config() == saved

    def cautions() -> list[Finding]:
        return [f for f in judge(describe(engine)) if f.rule == "chaos-flask-uptime"]

    assert not cautions()
    for slot in ("Flask 2", "Flask 3"):
        engine.equip(slot, craft={"base": "Granite Flask"})
    engine.equip("Belt", unique="Perandus Blazon")
    (gap,) = cautions()
    assert (
        gap.weight == CAUTION
        and "80.0% minimum" in gap.message
        and "100.0% average" in gap.message
    )
    life = engine.evaluate(["LifeUnreserved"])["stats"]["LifeUnreserved"]
    assert f"{life} unreserved life" in gap.message
    engine.equip("Body Armour", unique="Shavronne's Wrappings")
    assert not cautions()


@pytest.mark.parametrize("unreliable_guard", [False, True])
def test_search_preserves_life_without_reliable_chaos_protection(
    engine: Engine, unreliable_guard: bool
) -> None:
    _aura_build(engine, warded=unreliable_guard)
    if unreliable_guard:
        for slot in FLASK_SLOTS[1:]:
            engine.equip(slot, craft={"base": "Granite Flask"})
        assert engine.get_item("Flask 1")["minUptime"] == 0
    result = search_skills(engine, _GOAL)
    stats = engine.evaluate(["Life", "LifeUnreserved"])["stats"]
    assert stats["LifeUnreserved"] > stats["Life"] / 2
    assert not any(move.supports for move in result.moves)


def test_prism_guardian_can_use_one_socket_and_disconnected_sockets_cannot_link(
    engine: Engine,
) -> None:
    _aura_build(engine)
    body = engine.get_item("Body Armour")["item"]["raw"].replace(
        "Sockets: R-B", "Sockets: R B"
    )
    engine.equip("Body Armour", raw=body)
    shield = engine.unique("Prism Guardian")["raw"].replace(
        "Sockets: B-B-B", "Sockets: B"
    )
    engine.equip("Weapon 2", raw=shield)
    result = search_skills(engine, _GOAL)
    assert any(m.slot == "Weapon 2" and not m.supports for m in result.moves)
    assert not any(m.supports for m in result.moves)
    stats = engine.evaluate(["Life", "LifeUnreserved"])["stats"]
    assert 0 < stats["LifeUnreserved"] < stats["Life"]


def test_arrogance_uses_an_affordable_level_and_a_real_free_link(
    engine: Engine,
) -> None:
    _aura_build(engine)
    engine.equip(
        "Amulet",
        raw="Rarity: RARE\nScholar's Token\nOnyx Amulet\n+55 to Strength\n+70 to Intelligence",
    )
    strength = engine.evaluate(["Str"])["stats"]["Str"]
    rows = next(
        g for g in engine.gems(True, requirements=True) if g["name"] == "Arrogance"
    )["requirements"]
    level = max(row["level"] for row in rows if row["Str"] <= strength)
    assert 1 <= level < 20
    names = frozenset(
        g["name"] for g in engine.gems(False) if g["name"] != "Herald of Thunder"
    )
    search_skills(engine, _GOAL, SkillPackageOptions(names))
    selected = engine.get_skills()["groups"][-1]["gems"]
    assert [(g["name"], g["level"]) for g in selected if g["support"]] == [
        ("Arrogance", level)
    ]


def test_occupied_two_link_cannot_be_reused_for_an_auxiliary_pair(
    engine: Engine,
) -> None:
    _aura_build(engine)
    raw = engine.get_item("Body Armour")["item"]["raw"].replace(
        "Sockets: R-B", "Sockets: R-B R B"
    )
    assert engine.equip("Body Armour", raw=raw)["item"]["socketLinks"] == [2, 1, 1]
    engine.add_skill_groups(
        [
            {
                "slot": "Body Armour",
                "gems": [
                    {"name": "Portal", "level": 1},
                    {"name": "Faster Casting", "level": 1},
                ],
            }
        ]
    )
    result = search_skills(engine, _GOAL)
    assert all(not m.supports for m in result.moves)


def test_later_round_restores_the_flask_protection_used_to_reserve_life(
    engine: Engine,
) -> None:
    _aura_build(engine)
    engine.equip("Flask 3", craft={"base": "Jade Flask"})
    raw = "Rarity: MAGIC\nScholar's Granite Flask\nGranite Flask\nImplicits: 0\n100% increased Spell Damage while on Low Life"
    result = search_build(
        engine,
        Goal({"CombinedDPS": 1}),
        BuildSearchOptions(
            honest=True,
            parts=("flasks",),
            rounds=2,
            pinned_flasks=frozenset({"Flask 1"}),
            flasks=GearSearchOptions(
                slots=("Flask 2",),
                rares=None,
                uniques=False,
                candidates=({"raw": raw},),
            ),
            skill_package=SkillPackageOptions(),
        ),
    )
    assert result.fitness > result.fitness_before
    assert len(result.rounds) == 1 and "item" not in engine.get_item("Flask 2")
    actual = engine.evaluate(
        ["LifeUnreserved", "Life", "CombinedDPS", "Flask1MinUptime"]
    )["stats"]
    assert (
        actual["LifeUnreserved"] <= actual["Life"] / 2
        and actual["Flask1MinUptime"] == 100
    )
    tempting = engine.what_if(
        [{"item": {"slot": "Flask 2", "raw": raw}, "flasks": {"Flask 2": True}}],
        stats=["CombinedDPS", "Flask1MinUptime"],
    )["results"][0]["stats"]
    assert (
        tempting["CombinedDPS"] > actual["CombinedDPS"]
        and tempting["Flask1MinUptime"] == 80
    )


@pytest.mark.parametrize("mana_reserved", [False, True])
def test_ivory_tower_only_supports_low_life_if_mana_is_available(
    engine: Engine, mana_reserved: bool
) -> None:
    _aura_build(engine)
    engine.unequip("Flask 1")
    tower = engine.unique("The Ivory Tower")["raw"]
    sockets = next(line for line in tower.splitlines() if line.startswith("Sockets:"))
    engine.equip("Body Armour", raw=tower.replace(sockets, "Sockets: R-B"))
    if not mana_reserved:
        engine.set_skills(
            [
                {"slot": "Weapon 1", "gems": [{"name": "Arc", "level": 15}]},
                {"slot": "Helmet", "gems": [{"name": "Conductivity", "level": 15}]},
            ]
        )
    excluded = frozenset(
        g["name"] for g in engine.gems(False) if g["name"] != "Herald of Thunder"
    )
    result = search_skills(engine, _GOAL, SkillPackageOptions(excluded))
    stats = engine.evaluate(
        ["Life", "LifeUnreserved", "ManaUnreserved", "ChaosMindOverMatter"]
    )["stats"]
    assert stats["ChaosMindOverMatter"] == 100
    if mana_reserved:
        assert stats["LifeUnreserved"] == stats["Life"]
    else:
        assert result.moves and stats["LifeUnreserved"] <= stats["Life"] / 2
        assert stats["ManaUnreserved"] >= stats["Life"] - stats["LifeUnreserved"]


def test_life_leech_does_not_hide_negative_net_regeneration_from_an_aura_search(
    engine: Engine,
) -> None:
    _aura_build(engine)
    engine.set_flask_active("Flask 1", False)
    engine.set_config(
        custom_mods="1% of maximum Life taken as Chaos Damage per second\n2% of Lightning Damage Leeched as Life"
    )
    original = engine.get_skills()
    group = {"slot": "Body Armour", "gems": [{"name": "Precision", "level": 1}]}
    probe = engine.what_if(
        [{"addGroup": group}],
        stats=["TotalBuildDegen", "NetLifeRegen", "LifeLeechGainRate", "CombinedDPS"],
    )
    stats = probe["results"][0]["stats"]
    assert (
        stats["TotalBuildDegen"] > 0
        and stats["LifeLeechGainRate"] > -stats["NetLifeRegen"] > 0
    )
    assert stats["CombinedDPS"] > probe["base"]["stats"]["CombinedDPS"]
    excluded = frozenset(
        g["name"] for g in engine.gems(False) if g["name"] != "Precision"
    )
    assert not search_skills(engine, _GOAL, SkillPackageOptions(excluded)).moves
    assert engine.get_skills() == original
