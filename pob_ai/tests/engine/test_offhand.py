"""The off hand next to the main hand: what Path of Building lets it hold, whether the character
dual wields with it, and what-ifs on the main hand or on a weapon keystone that equal really making
the change, in both games."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root

from ..helpers import allocated_ids

STATS = [
    "Life",
    "Armour",
    "Evasion",
    "EnergyShield",
    "BlockChance",
    "TotalDPS",
    "Speed",
]
OFF_HANDS = ("Weapon 2", "Weapon 2 Swap")
HAS_POB2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
needs_pob2 = pytest.mark.skipif(
    not HAS_POB2, reason="the PathOfBuilding-PoE2 checkout is missing"
)

# Path of Exile 1 bases, plain crafts of each.
SWORD, CLAW, WAND = "Wyrmbone Rapier", "Void Fangs", "Tornado Wand"
BOW, ROD, AXE2 = "Thicket Bow", "Fishing Rod", "Woodsplitter"
SHIELD, QUIVER = "Yew Spirit Shield", "Vile Arrow Quiver"
# Path of Exile 2 bases.
MACE, MACE2, BUCKLER = "Wooden Club", "Zealot Greathammer", "Wooden Buckler"
WAND2, BOW2 = "Withered Wand", "Zealot Bow"


def plain(base: str) -> dict[str, Any]:
    """A craft of the base without affixes."""
    return {"craft": {"base": base, "prefixes": [], "suffixes": []}}


def hold(engine: Engine, items: Sequence[tuple[str, str]]) -> None:
    for slot, base in items:
        engine.equip(slot, **plain(base))


def predicted_and_real(
    engine: Engine, slot: str, base: str | None
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """The what-if for putting a plain craft of the base into the slot (None: emptying it), the build
    after really doing so, and the other slots that change emptied."""
    case = {"slot": slot, **plain(base)} if base else {"slot": slot, "remove": True}
    predicted = engine.what_if([{"item": case}], stats=STATS)["results"][0]["stats"]
    change = engine.equip(slot, **plain(base)) if base else engine.unequip(slot)
    return predicted, engine.evaluate(STATS)["stats"], change["displaced"]


def meta(engine: Engine, slot: str) -> dict[str, Any]:
    return engine.get_item(slot)["slotMeta"]


def offered_types(engine: Engine, slot: str) -> list[str]:
    """The item types of the bases the craft dialog offers for the slot."""
    return sorted({base["type"] for base in engine.item_bases(slot)})


@pytest.fixture
def duelist(engine: Engine) -> Engine:
    engine.set_class("Duelist")
    engine.set_level(90)
    return engine


# Each changes what the off hand may hold, or is taken for two-handed by PoB's calculator, which
# without the bridge's handling predicted something other than the change gives.
MAIN_HAND_CASES = {
    "bow next to a shield": (
        [("Weapon 1", SWORD), ("Weapon 2", SHIELD)],
        "Weapon 1",
        BOW,
        ["Weapon 2"],
    ),
    "claw next to a quiver": (
        [("Weapon 1", BOW), ("Weapon 2", QUIVER)],
        "Weapon 1",
        CLAW,
        ["Weapon 2"],
    ),
    "sword next to a wand": (
        [("Weapon 1", WAND), ("Weapon 2", WAND)],
        "Weapon 1",
        SWORD,
        ["Weapon 2"],
    ),
    "fishing rod next to a sword": (
        [("Weapon 1", SWORD), ("Weapon 2", SWORD)],
        "Weapon 1",
        ROD,
        ["Weapon 2"],
    ),
    "two-hander in the weapon set not in use": (
        [("Weapon 1", SWORD), ("Weapon 2", SHIELD)],
        "Weapon 1 Swap",
        AXE2,
        [],
    ),
    "bow taken off next to a quiver": (
        [("Weapon 1", BOW), ("Weapon 2", QUIVER)],
        "Weapon 1",
        None,
        ["Weapon 2"],
    ),
}


@pytest.mark.parametrize(
    "held, slot, base, displaced",
    list(MAIN_HAND_CASES.values()),
    ids=list(MAIN_HAND_CASES),
)
def test_a_main_hand_what_if_equals_equipping_it(
    duelist: Engine,
    held: list[tuple[str, str]],
    slot: str,
    base: str | None,
    displaced: list[str],
) -> None:
    hold(duelist, held)
    predicted, real, emptied = predicted_and_real(duelist, slot, base)
    assert emptied == displaced
    assert predicted == pytest.approx(real)


def test_main_hand_cases_in_one_batch_each_equal_the_change(duelist: Engine) -> None:
    hold(duelist, [("Weapon 1", SWORD), ("Weapon 2", SHIELD)])
    start = duelist.save_xml()
    cases = [
        ("Weapon 1", BOW),
        ("Weapon 1 Swap", AXE2),
        ("Weapon 1", CLAW),
        ("Weapon 1", AXE2),
    ]
    predicted = duelist.what_if(
        [{"item": {"slot": slot, **plain(base)}} for slot, base in cases], stats=STATS
    )["results"]
    for (slot, base), outcome in zip(cases, predicted):
        duelist.load_xml(start)
        duelist.equip(slot, **plain(base))
        assert outcome["stats"] == pytest.approx(duelist.evaluate(STATS)["stats"]), (
            slot,
            base,
        )


def test_slot_meta_says_what_the_off_hand_takes_next_to_the_main_hand(
    duelist: Engine,
) -> None:
    for slot in OFF_HANDS:
        empty = meta(duelist, slot)
        assert empty["mainHandSlot"] == slot.replace("2", "1")
        assert empty["canDualWield"] and not empty["dualWieldActive"]
        assert not empty["giantsBlood"]
        assert empty["reasonCode"] is None and empty["reason"] is None
        assert empty["allowedItemTypes"] == offered_types(duelist, slot)
        assert {"Shield", "Wand", "One Handed Sword"} <= set(empty["allowedItemTypes"])
        assert "Quiver" not in empty["allowedItemTypes"]

    start = duelist.save_xml()
    expected = {
        WAND: (["Shield", "Wand"], True, None),
        BOW: (["Quiver"], False, "off_hand_gear_only"),
        AXE2: ([], False, "two_handed_main_hand"),
        ROD: ([], False, "two_handed_main_hand"),
    }
    for base, (types, dual, code) in expected.items():
        duelist.load_xml(start)
        duelist.equip("Weapon 1", **plain(base))
        beside = meta(duelist, "Weapon 2")
        assert beside["allowedItemTypes"] == types == offered_types(duelist, "Weapon 2")
        assert (beside["canDualWield"], beside["reasonCode"]) == (dual, code), base
        assert (beside["reason"] is None) == (code is None)
        # The other weapon set's off hand goes by its own main hand.
        assert meta(duelist, "Weapon 2 Swap")["canDualWield"]


def test_slot_meta_puts_dual_wielding_on_the_weapon_set_pob_calculates(
    duelist: Engine,
) -> None:
    hold(duelist, [("Weapon 1", SWORD), ("Weapon 2", SWORD)])
    assert duelist.modifier_inputs(["condition:DualWielding"]) == {
        "condition:DualWielding": True
    }
    assert [meta(duelist, slot)["dualWieldActive"] for slot in OFF_HANDS] == [
        True,
        False,
    ]

    assert duelist.set_weapon_set(2)["displaced"] == []
    assert duelist.modifier_inputs(["condition:DualWielding"]) == {
        "condition:DualWielding": False
    }
    assert [meta(duelist, slot)["dualWieldActive"] for slot in OFF_HANDS] == [
        False,
        False,
    ]


@pytest.fixture(scope="module")
def poe2() -> Iterator[Engine]:
    with Engine(game="poe2", workers=1) as engine:
        yield engine


@pytest.fixture
def warrior(poe2: Engine) -> Engine:
    """A level 90 Warrior using Boneshatter."""
    poe2.new_build()
    poe2.set_class("Warrior")
    poe2.set_level(90)
    poe2.set_skills([{"gems": [{"name": "Boneshatter"}]}])
    return poe2


@needs_pob2
def test_poe2_two_hander_in_the_other_weapon_set_keeps_the_buckler(
    warrior: Engine,
) -> None:
    hold(warrior, [("Weapon 1", MACE), ("Weapon 2", BUCKLER)])
    predicted, real, emptied = predicted_and_real(warrior, "Weapon 1 Swap", MACE2)
    assert emptied == []
    assert real["BlockChance"] > 0
    assert predicted == pytest.approx(real)


@needs_pob2
def test_poe2_losing_giants_blood_empties_the_off_hand_and_says_so(
    warrior: Engine,
) -> None:
    keystone = next(
        node["id"]
        for node in warrior.nodes(types=["Keystone"])
        if node["name"] == "Giant's Blood"
    )
    assert meta(warrior, "Weapon 2")["reasonCode"] is None
    warrior.equip("Weapon 1", **plain(MACE2))
    without = meta(warrior, "Weapon 2")
    assert without["reasonCode"] == "giants_blood_required"
    assert not without["canDualWield"] and without["allowedItemTypes"] == []

    assert warrior.allocate(keystone)["displaced"] == []
    with_keystone = meta(warrior, "Weapon 2")
    assert with_keystone["giantsBlood"] and with_keystone["canDualWield"]
    assert "Two Hand Mace" in with_keystone["allowedItemTypes"]
    assert with_keystone["allowedItemTypes"] == offered_types(warrior, "Weapon 2")
    assert warrior.equip("Weapon 2", **plain(MACE2))["displaced"] == []
    assert meta(warrior, "Weapon 2")["dualWieldActive"]
    dual_wielding = warrior.save_xml()

    predicted = warrior.what_if([{"removeNodes": [keystone]}], stats=STATS)["results"]
    change = warrior.deallocate(keystone)
    assert change["displaced"] == ["Weapon 2"]
    assert "item" not in warrior.get_item("Weapon 2")
    assert predicted[0]["stats"] == pytest.approx(warrior.evaluate(STATS)["stats"])
    assert meta(warrior, "Weapon 2")["reasonCode"] == "giants_blood_required"

    # Replacing the whole tree reports it the same way.
    warrior.load_xml(dual_wielding)
    tree = [node for node in allocated_ids(warrior) if node != keystone]
    assert warrior.set_tree(tree)["displaced"] == ["Weapon 2"]


@needs_pob2
def test_poe2_gloves_with_giants_blood_do_not_keep_the_off_hand_when_the_tree_loses_it(
    warrior: Engine,
) -> None:
    # PoB2 takes the flags it compares from the passives alone.
    keystone = next(
        node["id"]
        for node in warrior.nodes(types=["Keystone"])
        if node["name"] == "Giant's Blood"
    )
    warrior.equip("Gloves", unique="Treefingers")
    warrior.equip("Weapon 1", **plain(MACE2))
    assert meta(warrior, "Weapon 2")["giantsBlood"]
    assert warrior.equip("Weapon 2", **plain(MACE2))["displaced"] == []
    warrior.allocate(keystone)

    predicted = warrior.what_if([{"removeNodes": [keystone]}], stats=STATS)["results"]
    assert warrior.deallocate(keystone)["displaced"] == ["Weapon 2"]
    assert predicted[0]["stats"] == pytest.approx(warrior.evaluate(STATS)["stats"])
    assert meta(warrior, "Weapon 2")["giantsBlood"]


@needs_pob2
def test_poe2_slot_meta_follows_the_main_hand_of_each_weapon_set(
    warrior: Engine,
) -> None:
    empty = meta(warrior, "Weapon 2")
    assert empty["allowedItemTypes"] == offered_types(warrior, "Weapon 2")
    assert {"Focus", "Shield", "Sceptre", "One Hand Mace"} <= set(
        empty["allowedItemTypes"]
    )

    hold(warrior, [("Weapon 1", WAND2)])
    beside_wand = meta(warrior, "Weapon 2")
    assert beside_wand["allowedItemTypes"] == ["Focus", "Sceptre", "Shield"]
    assert beside_wand["reasonCode"] == "off_hand_gear_only"

    # Two maces in weapon set I, a bow in weapon set II, and weapon set II active: the main skill
    # still comes from set I, so PoB keeps calculating that set, which dual wields.
    warrior.new_build()
    warrior.set_class("Warrior")
    hold(warrior, [("Weapon 1", MACE), ("Weapon 2", MACE)])
    assert warrior.set_weapon_set(2)["displaced"] == []
    hold(warrior, [("Weapon 1 Swap", BOW2)])
    beside_bow = meta(warrior, "Weapon 2 Swap")
    assert beside_bow["mainHandSlot"] == "Weapon 1 Swap"
    assert beside_bow["allowedItemTypes"] == ["Quiver"]
    assert beside_bow["reasonCode"] == "off_hand_gear_only"
    assert not beside_bow["canDualWield"] and not beside_bow["dualWieldActive"]
    dual = warrior.modifier_inputs(["condition:DualWielding"])["condition:DualWielding"]
    assert dual and meta(warrior, "Weapon 2")["dualWieldActive"]
