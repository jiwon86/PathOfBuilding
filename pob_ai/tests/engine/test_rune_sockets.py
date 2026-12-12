"""Rune sockets of Path of Exile 2 items: punched empty, set to an exact count, kept through a save."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

HAS_POB2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
BODY = "Body Armour"

pytestmark = pytest.mark.skipif(
    not HAS_POB2, reason="the PathOfBuilding-PoE2 checkout is missing"
)


@pytest.fixture
def warrior(poe2_engine: Engine) -> Engine:
    poe2_engine.set_class("Warrior")
    poe2_engine.set_level(70)
    return poe2_engine


def _plain_body(engine: Engine) -> tuple[dict[str, Any], int, str]:
    """A body armour craft without affixes, how many rune sockets the editor allows on it, and a
    rune the character can use."""
    base = engine.item_bases(BODY)[0]["name"]
    pool = engine.runes(base=base)
    rune = next(r["name"] for r in pool["runes"] if r["levelReq"] <= 70)
    return {"base": base, "prefixes": [], "suffixes": []}, pool["sockets"], rune


def _sockets(item: dict[str, Any]) -> tuple[Any, Any, Any]:
    return item.get("runeSockets"), item.get("runes"), item.get("maxRuneSockets")


def test_empty_rune_sockets_are_punched_and_kept_through_a_save(
    warrior: Engine,
) -> None:
    craft, cap, _ = _plain_body(warrior)
    assert cap >= 3
    assert _sockets(warrior.equip(BODY, craft=craft)["item"]) == (0, [], cap)

    item = warrior.equip(BODY, craft=craft, rune_sockets=2)["item"]
    assert _sockets(item) == (2, ["None", "None"], cap)
    raw = warrior.get_item(BODY)["item"]["raw"].splitlines()
    assert "Sockets: S S" in raw and raw.count("Rune: None") == 2

    xml = warrior.save_xml()
    warrior.new_build()
    warrior.load_xml(xml)
    assert _sockets(warrior.get_item(BODY)["item"]) == (2, ["None", "None"], cap)


def test_a_socket_count_is_exact_and_the_item_keeps_its_runes(warrior: Engine) -> None:
    craft, cap, rune = _plain_body(warrior)
    item = warrior.equip(BODY, craft=craft, rune_sockets=3, runes=[rune])["item"]
    assert _sockets(item) == (3, [rune, "None", "None"], cap)
    raw = warrior.get_item(BODY)["item"]["raw"]

    # Without runes, the runes the item holds stay in the sockets that remain.
    assert _sockets(warrior.equip(BODY, raw=raw, rune_sockets=1)["item"]) == (
        1,
        [rune],
        cap,
    )
    assert _sockets(warrior.equip(BODY, raw=raw, rune_sockets=0)["item"]) == (
        0,
        [],
        cap,
    )
    # Without a count, an item keeps the sockets its text gives it.
    assert _sockets(warrior.equip(BODY, raw=raw)["item"]) == (
        3,
        [rune, "None", "None"],
        cap,
    )


def test_counts_the_item_cannot_take_are_refused_and_change_nothing(
    warrior: Engine,
) -> None:
    craft, cap, rune = _plain_body(warrior)
    warrior.equip(BODY, craft=craft, rune_sockets=1, runes=[rune])
    before = warrior.get_item(BODY)["item"]
    for wrong in (
        {"rune_sockets": cap + 1},
        {"rune_sockets": -1},
        {"rune_sockets": 1.5},
        {"rune_sockets": 1, "runes": [rune, rune]},
    ):
        with pytest.raises(EngineCommandError) as refused:
            warrior.equip(BODY, craft=craft, **wrong)
        assert refused.value.code == "invalid_argument"
    assert warrior.get_item(BODY)["item"] == before


def test_a_prediction_with_rune_sockets_equals_equipping_them(warrior: Engine) -> None:
    craft, _, rune = _plain_body(warrior)
    stats = ["Life", "Armour", "EnergyShield", "FireResist", "ColdResist"]
    spec = {"craft": craft, "runeSockets": 3, "runes": [rune, rune]}
    predicted = warrior.what_if([{"item": {"slot": BODY, **spec}}], stats=stats)
    warrior.equip(BODY, craft=craft, rune_sockets=3, runes=[rune, rune])
    assert predicted["results"][0]["stats"] == warrior.evaluate(stats)["stats"]


def test_bases_say_how_many_rune_sockets_artificers_orbs_give(
    warrior: Engine, engine: Engine
) -> None:
    # Two on body armour and two-handed items and one on the others that take them. PoB2's editor
    # allows two more, which only corruption adds.
    expected = {
        2: {BODY, "Bow", "Crossbow", "Staff", "Talisman", "Two Hand Mace"},
        1: {"Helmet", "Gloves", "Boots", "Shield", "Focus", "Spear", "Wand", "Sceptre"},
        None: {"Amulet", "Ring", "Belt"},
    }
    counts: dict[str, set[Any]] = {}
    socketed: dict[tuple[str, Any], dict[str, Any]] = {}
    for slot in (BODY, "Helmet", "Gloves", "Boots", "Weapon 1", "Weapon 2"):
        for base in warrior.item_bases(slot):
            counts.setdefault(base["type"], set()).add(base.get("runeSockets"))
            socketed.setdefault((base["type"], base.get("subType")), base)
    for slot in ("Amulet", "Ring 1", "Belt"):
        for base in warrior.item_bases(slot):
            counts.setdefault(base["type"], set()).add(base.get("runeSockets"))
    for count, kinds in expected.items():
        for kind in kinds:
            assert counts[kind] == {count}, kind
    for base in socketed.values():
        editor = warrior.runes(base=base["name"])["sockets"]
        if base["type"] == "Trap":
            # PoB2 0.25 lists traps as two-handed bases without an augment socket limit.
            assert counts["Trap"] == {None}
            assert editor == 0, base["name"]
        else:
            assert editor == base["runeSockets"] + 2, base["name"]

    # Path of Exile 1 has no rune sockets.
    assert not any("runeSockets" in base for base in engine.item_bases(BODY))


def test_only_items_that_take_augments_report_rune_sockets(
    warrior: Engine, engine: Engine
) -> None:
    base = warrior.item_bases("Amulet")[0]["name"]
    amulet = warrior.equip(
        "Amulet", craft={"base": base, "prefixes": [], "suffixes": []}
    )["item"]
    assert _sockets(amulet) == (None, None, None)

    # Path of Exile 1 has no runes: a count is refused and its items report none.
    regalia = {"base": "Vaal Regalia", "prefixes": [], "suffixes": []}
    with pytest.raises(EngineCommandError, match="Path of Exile 2"):
        engine.equip(BODY, craft=regalia, rune_sockets=1)
    assert _sockets(engine.equip(BODY, craft=regalia)["item"]) == (None, None, None)
