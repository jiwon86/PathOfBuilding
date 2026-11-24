from __future__ import annotations

from dataclasses import replace

import pytest

from pob_ai.engine import Engine
from pob_ai.diagnose import detect_core_locks
from pob_ai.improve import (
    ImproveError,
    UpgradeBudget,
    default_improve_goal,
    improve_build,
)
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    SupportSearchOptions,
    TreeSearchOptions,
)

from .. import real_characters
from ..helpers import allocated_ids, assert_same_character, character_state


def test_upgrade_reports_new_skill_groups_with_equipment_budget_zero(
    witch: Engine,
) -> None:
    witch.set_skills([{"slot": "Body Armour", "gems": [{"name": "Arc"}]}])
    witch.equip("Body Armour", raw="Rarity: RARE\nVest\nSimple Robe\nSockets: B-B")
    witch.set_config(
        custom_mods="+200 to all Attributes\nRegenerate 400 Mana per second"
    )
    options = BuildSearchOptions(parts=("gear",), honest=True).with_power_search(90)
    result = improve_build(
        witch,
        UpgradeBudget(
            max_gear_slots=0, max_flask_slots=0, max_respec_points=0, rounds=1
        ),
        Goal({"CombinedDPS": 1}),
        options=options,
    )
    added = result.changes["auxiliary_skills"]["added"]
    assert result.improved and len(added) == 1 and not result.changes["items"]
    assert added[0]["slot"] == "Body Armour" and added[0]["level"] > 0
    assert witch.get_skills()["groups"][-1]["gems"][0]["name"] == added[0]["name"]


def test_surgical_budget_keeps_the_totem_mageblood_and_keystone(witch: Engine) -> None:
    witch.set_skills(
        [{"slot": "Boots", "gems": [{"name": "Arc"}, {"name": "Spell Totem"}]}]
    )
    witch.equip("Belt", unique="Mageblood")
    witch.equip("Flask 1", craft={"base": "Silver Flask"})
    witch.equip("Ring 1", craft={"base": "Iron Ring"})
    original_ring = witch.get_item("Ring 1")["item"]["raw"]
    for name in ("Ancestral Bond", "Elemental Overload"):
        node = next(n for n in witch.nodes(types=["Keystone"]) if n["name"] == name)
        witch.allocate(node["id"])
    original = set(allocated_ids(witch))
    assert len(original) > 12
    options = BuildSearchOptions(
        honest=True,
        tree=TreeSearchOptions(horizon=3, refinements=1),
        gear=GearSearchOptions(
            slots=("Ring 1", "Ring 2"),
            rares=None,
            uniques=False,
            candidates=(
                {
                    "raw": "Rarity: RARE\nSpark Loop\nCoral Ring\nImplicits: 0\n+30% to all Elemental Resistances\n30% increased Lightning Damage"
                },
            ),
        ),
    )
    result = improve_build(
        witch,
        UpgradeBudget.for_scope("surgical"),
        options=options,
        pinned_slots={"Ring 1"},
    )
    assert result.improved and result.fitness > result.fitness_before
    assert result.honest and result.plan["links"] == 4
    core = result.plan["core"]
    assert "Belt" in {s["slot"] for s in core["slots"]}
    assert {"Ancestral Bond", "Elemental Overload"} <= {
        p["name"] for p in core["passives"]
    }
    assert {p["id"] for p in core["passives"]} <= set(allocated_ids(witch))
    assert "Spell Totem" in {g["name"] for g in core["gems"]}
    assert "Spell Totem" in result.changes["supports"]["after"]
    assert witch.get_item("Belt")["item"]["title"] == "Mageblood"
    assert witch.get_item("Flask 1")["flaskPermanent"]
    assert result.plan["flask_slots"] == []
    assert len(result.plan["unmeasurable_flask_slots"]) == 5
    assert witch.get_item("Ring 1")["item"]["raw"] == original_ring
    assert {c["slot"] for c in result.changes["items"]} == {"Ring 2"}
    refunded = original.difference(allocated_ids(witch))
    assert refunded == set(result.changes["tree"]["refunded"])
    assert (
        refunded <= set(result.plan["refundable"])
        and len(result.plan["refundable"]) <= 12
    )
    assert result.changes["tree"]["refunded_points"] <= len(refunded)


def test_ladder_righteous_fire_fills_only_its_helmet_links(engine: Engine) -> None:
    engine.import_code(real_characters.code(real_characters.RIGHTEOUS_FIRE))
    groups = engine.get_skills()
    main = groups["mainSocketGroup"]
    group = groups["groups"][main - 1]
    assert group["slot"] == "Helmet" and len(group["gems"]) == 4
    index = next(i for i, gem in enumerate(group["gems"], 1) if gem["support"])
    engine.change_gem(main, index, None)
    result = improve_build(
        engine,
        UpgradeBudget.for_scope("surgical"),
        options=BuildSearchOptions(honest=True, parts=("supports",)),
    )
    assert result.improved and result.plan["links"] == 4
    assert len(engine.get_skills()["groups"][main - 1]["gems"]) == 4
    assert any(
        p["name"] == "Hinekora, Death's Fury" and "Explosion" in p["reason"]
        for p in result.plan["core"]["passives"]
    )
    assert not result.changes["granted_skills"]["removed"]
    assert (
        result.after["asConfigured"]["damage"] > result.before["asConfigured"]["damage"]
    )
    assert not any("too many gems" in w for w in engine.evaluate()["warnings"])
    assert not result.changes["items"] and not result.changes["tree"]["refunded"]


def test_generated_skill_leaving_a_ladder_build_keeps_the_selected_main_group(
    engine: Engine,
) -> None:
    engine.import_code(real_characters.code(real_characters.RIGHTEOUS_FIRE))
    node = next(
        n for n in engine.nodes(allocated=True) if n["name"] == "Hinekora, Death's Fury"
    )
    initial_index = engine.get_skills()["mainSocketGroup"]
    engine.deallocate(node["id"])
    assert engine.get_skills()["mainSocketGroup"] != initial_index
    assert engine.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Righteous Fire"
    engine.allocate(node["id"])
    assert engine.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] > 0


def test_full_scope_preserves_unmodelled_and_granted_passives_until_opted_out(
    engine: Engine,
) -> None:
    engine.import_code(real_characters.code(real_characters.RIGHTEOUS_FIRE))
    allocated = engine.nodes(allocated=True)
    unmodelled = {
        n["id"]: n["unsupportedLines"] for n in allocated if n.get("unsupported")
    }
    locks = {p["id"]: p for p in detect_core_locks(engine)["passives"]}
    assert unmodelled
    for node_id, lines in unmodelled.items():
        assert (
            locks[node_id]["unmodelled"] == lines
            and "cannot model" in locks[node_id]["reason"]
        )
    source = next(n["id"] for n in allocated if n["name"] == "Hinekora, Death's Fury")
    tree = TreeSearchOptions(
        locked=frozenset(set(allocated_ids(engine)) - {source}),
        excluded=frozenset({source}),
        refinements=0,
    )
    opts = BuildSearchOptions(honest=True, parts=("supports", "tree"), tree=tree)
    budget = UpgradeBudget.for_scope("full", rounds=1)
    with pytest.raises(ImproveError, match="cannot refund"):
        improve_build(engine, budget, options=opts)
    skills = engine.get_skills()
    main = skills["mainSocketGroup"]
    index = next(
        i for i, g in enumerate(skills["groups"][main - 1]["gems"], 1) if g["support"]
    )
    engine.change_gem(main, index, None)
    result = improve_build(
        engine,
        replace(budget, preserve_core=False),
        Goal({"CombinedDPS": 1}),
        options=opts,
    )
    assert result.improved and result.changes["tree"]["refunded"] == [source]
    assert {
        "skill": "On Kill Monster Explosion",
        "sourcePassive": source,
    } in result.changes["granted_skills"]["removed"]
    assert {p["id"] for p in allocated if p["id"] in tree.locked} <= set(
        allocated_ids(engine)
    )


def test_weapon_capacity_accounts_for_physical_links_and_other_groups(
    witch: Engine,
) -> None:
    witch.equip(
        "Weapon 1", raw="Rarity: NORMAL\nDriftwood Wand\nSockets: B-B B\nImplicits: 0"
    )
    witch.set_skills(
        [
            {"slot": "Weapon 1", "gems": [{"name": "Arc"}]},
            {"slot": "Weapon 1", "gems": [{"name": "Flame Dash"}]},
        ]
    )
    result = improve_build(
        witch,
        UpgradeBudget.for_scope("surgical"),
        Goal({"CombinedDPS": 1}),
        options=BuildSearchOptions(honest=True, parts=("supports",)),
    )
    assert result.improved and result.plan["links"] == 2
    assert len(witch.get_skills()["groups"][0]["gems"]) == 2
    assert not any("too many gems" in w for w in witch.evaluate()["warnings"])


def test_full_dps_ranks_crafted_items_and_passives_as_equipped(engine: Engine) -> None:
    engine.set_class("Witch", "Elementalist")
    engine.set_level(18)
    engine.set_config(custom_mods="+200 to all Attributes")
    engine.set_skills(
        [
            {
                "slot": "Helmet",
                "includeInFullDPS": True,
                "gems": [{"name": "Arc", "level": 6, "count": 3}],
            }
        ]
    )
    opts = BuildSearchOptions(
        parts=("gear", "tree"),
        honest=True,
        gear=GearSearchOptions(slots=("Ring 1",), bases=1, uniques=False),
        tree=TreeSearchOptions(horizon=3, refinements=1),
    )
    result = improve_build(
        engine, UpgradeBudget.for_scope("surgical"), Goal({"FullDPS": 1}), options=opts
    )
    gear, tree = result.rounds[0]["gear"], result.rounds[0]["tree"]
    assert gear["after"] > gear["before"] and tree["after"] > tree["before"]
    assert result.fitness == pytest.approx(
        engine.evaluate(["FullDPS"])["stats"]["FullDPS"]
    )


def test_equipment_and_flask_limits_apply_across_rounds_and_new_sockets(
    witch: Engine,
) -> None:
    ring = {
        "raw": "Rarity: RARE\nSurge Loop\nIron Ring\nImplicits: 0\n30% increased Lightning Damage"
    }
    gear = GearSearchOptions(
        slots=("Ring 1", "Ring 2"), rares=None, uniques=False, candidates=(ring,)
    )
    flask = GearSearchOptions(
        slots=("Flask 1", "Flask 2", "Flask 3"),
        rares=None,
        uniques=False,
        candidates=(
            {"craft": {"base": "Silver Flask"}},
            {"craft": {"base": "Sulphur Flask"}},
        ),
    )
    result = improve_build(
        witch,
        UpgradeBudget.for_scope(
            "moderate", max_gear_slots=1, max_flask_slots=1, max_respec_points=0
        ),
        Goal({"CombinedDPS": 1}),
        options=BuildSearchOptions(
            honest=True, parts=("gear", "flasks", "jewels"), gear=gear, flasks=flask
        ),
    )
    assert result.improved and len(result.rounds) == 2
    assert {i["slot"] for i in result.changes["items"]} == {"Ring 1", "Flask 1"}
    assert not result.plan["allow_new_jewel_sockets"] and not result.plan["refundable"]


@pytest.mark.parametrize(
    ("full", "metric"), [(False, "Minion.CombinedDPS"), (True, "FullDPS")]
)
def test_minion_search_uses_the_same_damage_counter_before_and_after(
    witch: Engine, full: bool, metric: str
) -> None:
    witch.set_config(custom_mods="+200 to all Attributes")
    witch.set_skills(
        [
            {
                "slot": "Boots",
                "includeInFullDPS": full,
                "gems": [{"name": "Summon Raging Spirit", "count": 5}],
            }
        ]
    )
    assert metric in default_improve_goal(witch).maximize
    before = witch.evaluate([metric])["stats"][metric]
    result = improve_build(
        witch,
        UpgradeBudget.for_scope("surgical"),
        options=BuildSearchOptions(honest=True, parts=("supports",)),
        links=2,
    )
    after = witch.evaluate([metric])["stats"][metric]
    assert result.improved and before < after
    assert result.before["asConfigured"]["damage"] == pytest.approx(before)
    assert result.after["asConfigured"]["damage"] == pytest.approx(after)


def test_no_damage_or_disabled_main_group_leaves_the_original(engine: Engine) -> None:
    engine.import_code(real_characters.code(real_characters.SPECTRES), "Spectres")
    for condition in ("no measured damage", "disabled"):
        if condition == "disabled":
            engine.set_skills(
                [
                    {"enabled": False, "gems": [{"name": "Arc"}]},
                    {"includeInFullDPS": True, "gems": [{"name": "Fireball"}]},
                ]
            )
        before = character_state(engine)
        with pytest.raises(ImproveError, match=condition):
            improve_build(engine, goal=Goal({"Life": 1}))
        assert_same_character(before, character_state(engine))
        assert engine.summary()["name"] == "Spectres"


def test_loss_and_interrupted_search_restore_the_character(witch: Engine) -> None:
    witch.set_skills([{"gems": [{"name": "Arc"}, {"name": "Spell Echo"}]}])
    witch.set_config(custom_mods="+200 to all Attributes")
    before = character_state(witch)
    options = BuildSearchOptions(
        honest=True,
        parts=("supports",),
        supports=SupportSearchOptions(
            links=1, passes=0, excluded=frozenset({"Spell Echo"})
        ),
    )
    result = improve_build(witch, goal=Goal({"CombinedDPS": 1}), options=options)
    assert not result.improved and result.fitness == result.fitness_before
    attempt = result.rounds[0]["supports"]
    assert attempt["after"] < attempt["before"]
    assert result.before_code == result.after_code
    assert not result.changes["supports"]["removed"]
    assert_same_character(before, character_state(witch))

    def interrupt(line: str) -> None:
        assert "->" in line
        assert len(witch.get_skills()["groups"][0]["gems"]) == 3
        raise RuntimeError("caller stopped the search")

    with pytest.raises(RuntimeError, match="caller stopped"):
        improve_build(
            witch,
            goal=Goal({"CombinedDPS": 1}),
            options=replace(options, supports=SupportSearchOptions(links=3)),
            progress=interrupt,
        )
    assert_same_character(before, character_state(witch))
