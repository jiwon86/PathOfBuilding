"""craft.* and craft item specs: rares made from a base and affixes, as PoB's item editor makes them."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError

from ..helpers import COMPARED_STATS, LIFE_RING


def tiers(info: dict[str, Any], affix_type: str, text: str) -> list[dict[str, Any]]:
    """The tiers of the single-line affix whose line contains ``text``, lowest first."""
    return [
        affix
        for affix in info["affixes"]
        if affix["type"] == affix_type
        and len(affix["lines"]) == 1
        and text in affix["lines"][0]
    ]


def life_and_fire(engine: Engine, base: str = "Coral Ring") -> dict[str, Any]:
    """A craft spec with the best life prefix (top roll) and the best fire resistance suffix."""
    info = engine.affixes({"base": base})
    life = tiers(info, "Prefix", "to maximum Life")[-1]
    fire = tiers(info, "Suffix", "to Fire Resistance")[-1]
    return {
        "base": base,
        "prefixes": [{"mod": life["id"], "range": 1.0}],
        "suffixes": [{"mod": fire["id"]}],
    }


def test_bases_are_the_ones_that_fit_the_slot(engine: Engine) -> None:
    rings = engine.item_bases("Ring 1")
    assert len(rings) > 20 and {base["type"] for base in rings} == {"Ring"}
    coral = next(base for base in rings if base["name"] == "Coral Ring")
    assert coral["implicit"] == ["+(20-30) to maximum Life"]
    assert {base["type"] for base in engine.item_bases("Helmet")} == {"Helmet"}

    # What goes into the off hand depends on the main hand.
    off_hand = {base["type"] for base in engine.item_bases("Weapon 2")}
    assert "Shield" in off_hand and "Quiver" not in off_hand
    bow = next(base for base in engine.item_bases("Weapon 1") if base["type"] == "Bow")
    engine.equip("Weapon 1", craft={"base": bow["name"]})
    assert {base["type"] for base in engine.item_bases("Weapon 2")} == {"Quiver"}

    # A flask slot takes flasks, which Path of Building's craft dialog only makes magic.
    flasks = engine.item_bases("Flask 1")
    assert {base["type"] for base in flasks} == {"Flask"}
    assert {base["subType"] for base in flasks} == {"Life", "Mana", "Hybrid", "Utility"}
    assert {base["rarity"] for base in flasks} == {"MAGIC"}
    assert {base["rarity"] for base in rings} == {"RARE"}
    with pytest.raises(EngineCommandError) as raised:
        engine.item_bases("Left Pocket")
    assert raised.value.code == "invalid_argument"


def test_affixes_come_as_families_of_tiers(engine: Engine) -> None:
    info = engine.affixes({"base": "Coral Ring"})
    assert info["prefixes"] == {"limit": 3, "used": 0}
    assert info["suffixes"] == {"limit": 3, "used": 0}
    assert info["item"]["baseName"] == "Coral Ring"
    assert {affix["type"] for affix in info["affixes"]} == {"Prefix", "Suffix"}

    life = tiers(info, "Prefix", "to maximum Life")
    assert len(life) > 3
    assert len({affix["family"] for affix in life}) == 1
    assert len({affix["group"] for affix in life}) == 1
    levels = [affix["level"] for affix in life]
    assert levels == sorted(levels) and len(set(levels)) == len(levels)

    # Jewels take two of each.
    jewel = engine.affixes({"base": "Cobalt Jewel"})
    assert (jewel["prefixes"]["limit"], jewel["suffixes"]["limit"]) == (2, 2)


def test_crafted_rare_is_predicted_and_equipped_like_any_item(witch: Engine) -> None:
    craft = life_and_fire(witch)
    before = witch.evaluate(["Life", "FireResist"])["stats"]
    predicted = witch.what_if(
        [{"item": {"slot": "Ring 1", "craft": craft}}], stats=COMPARED_STATS
    )["results"][0]["stats"]

    slot = witch.equip("Ring 1", craft=craft)
    assert (slot["item"]["rarity"], slot["item"]["baseName"]) == ("RARE", "Coral Ring")
    assert slot["item"]["unsupportedLines"] == []
    stats = witch.evaluate(COMPARED_STATS)["stats"]
    assert stats == predicted
    assert stats["Life"] > before["Life"] + 100
    assert stats["FireResist"] > before["FireResist"] + 40

    # It is an ordinary PoB crafted item: its text names the affixes, and it survives saving.
    raw = witch.get_item("Ring 1")["item"]["raw"]
    assert (
        "Crafted: true" in raw
        and f"Prefix: {{range:1}}{craft['prefixes'][0]['mod']}" in raw
    )
    witch.load_xml(witch.save_xml())
    assert witch.evaluate(COMPARED_STATS)["stats"] == stats


def test_chosen_affixes_narrow_what_can_still_be_added(engine: Engine) -> None:
    empty = engine.affixes({"base": "Coral Ring"})
    craft = life_and_fire(engine)
    life_group = next(
        affix["group"]
        for affix in empty["affixes"]
        if affix["id"] == craft["prefixes"][0]["mod"]
    )
    info = engine.affixes(craft)
    assert info["prefixes"] == {"limit": 3, "used": 1}
    assert info["suffixes"] == {"limit": 3, "used": 1}
    assert len(info["affixes"]) < len(empty["affixes"])
    assert life_group not in {affix["group"] for affix in info["affixes"]}

    # With every prefix taken only suffixes are left.
    prefixes = [craft["prefixes"][0]]
    while len(prefixes) < 3:
        taken = engine.affixes({"base": "Coral Ring", "prefixes": prefixes})
        prefixes.append(
            {"mod": next(a["id"] for a in taken["affixes"] if a["type"] == "Prefix")}
        )
    full = engine.affixes({"base": "Coral Ring", "prefixes": prefixes})
    assert full["prefixes"] == {"limit": 3, "used": 3}
    assert {affix["type"] for affix in full["affixes"]} == {"Suffix"}


def test_items_that_could_not_be_rolled_are_refused(engine: Engine) -> None:
    info = engine.affixes({"base": "Coral Ring"})
    life = tiers(info, "Prefix", "to maximum Life")
    fire = tiers(info, "Suffix", "to Fire Resistance")
    prefixes = [affix for affix in info["affixes"] if affix["type"] == "Prefix"]
    four = [
        {"mod": affix["id"]} for affix in {a["group"]: a for a in prefixes}.values()
    ][:4]
    assert len(four) == 4
    cases: list[tuple[dict[str, Any], str]] = [
        ({"base": "Coral Ring", "prefixes": [{"mod": fire[-1]["id"]}]}, "invalid_item"),
        (
            {
                "base": "Coral Ring",
                "prefixes": [{"mod": life[-1]["id"]}, {"mod": life[-2]["id"]}],
            },
            "invalid_item",
        ),
        ({"base": "Coral Ring", "prefixes": four}, "invalid_item"),
        ({"base": "Coral Ring", "prefixes": [{"mod": "NoSuchMod"}]}, "invalid_item"),
        (
            {"base": "Coral Ring", "prefixes": [{"mod": life[-1]["id"], "range": 1.5}]},
            "invalid_argument",
        ),
        ({"base": "Ring of Imagination"}, "invalid_item"),
        ({"prefixes": []}, "invalid_argument"),
    ]
    for craft, code in cases:
        with pytest.raises(EngineCommandError) as raised:
            engine.affixes(craft)
        assert raised.value.code == code, craft
        with pytest.raises(EngineCommandError) as raised:
            engine.equip("Ring 1", craft=craft)
        assert raised.value.code == code, craft
    with pytest.raises(EngineCommandError) as raised:
        engine.equip("Ring 1", raw=LIFE_RING, craft={"base": "Coral Ring"})
    assert raised.value.code == "invalid_argument"
    assert "item" not in engine.get_item("Ring 1")


def test_two_handed_weapon_empties_the_off_hand_and_says_so(engine: Engine) -> None:
    engine.equip("Weapon 1", unique="Void Battery")
    shield = engine.equip("Weapon 2", unique="Lycosidae")
    assert shield["displaced"] == [] and shield["deallocated"] == []

    staff = next(
        base for base in engine.item_bases("Weapon 1") if base["type"] == "Staff"
    )
    predicted = engine.what_if(
        [{"item": {"slot": "Weapon 1", "craft": {"base": staff["name"]}}}],
        stats=COMPARED_STATS,
    )["results"][0]["stats"]
    slot = engine.equip("Weapon 1", craft={"base": staff["name"]})
    assert slot["displaced"] == ["Weapon 2"]
    assert "item" not in engine.get_item("Weapon 2")
    assert engine.evaluate(COMPARED_STATS)["stats"] == predicted


def test_uniques_are_listed_with_their_level_requirement(engine: Engine) -> None:
    listed = {unique["title"]: unique for unique in engine.uniques(slot="Belt")}
    assert listed["Headhunter"]["levelReq"] == 40
    assert (
        listed["Headhunter"]["levelReq"]
        == (engine.unique("Headhunter")["requirements"]["level"])
    )


def test_jewels_that_rewrite_the_tree_are_marked_in_the_list(engine: Engine) -> None:
    socket = next(
        slot["name"] for slot in engine.item_slots() if slot["kind"] == "jewel"
    )
    listed = {unique["title"]: unique for unique in engine.uniques(slot=socket)}
    for title in ("Glorious Vanity", "Intuitive Leap", "Impossible Escape"):
        assert listed[title]["changesPassiveTree"] is True, title
    assert "changesPassiveTree" not in listed["Watcher's Eye"]


def test_flask_is_made_magic_and_counts_once_it_is_in_use(engine: Engine) -> None:
    engine.set_class("Ranger", "Deadeye")
    engine.set_level(90)
    engine.set_skills([{"slot": "Weapon 1", "gems": [{"name": "Lightning Arrow"}]}])
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nSpine Bow")
    info = engine.affixes({"base": "Granite Flask"})
    assert info["prefixes"] == info["suffixes"] == {"limit": 1, "used": 0}
    assert info["item"]["rarity"] == "MAGIC"
    crit = tiers(info, "Suffix", "Critical Strike Chance during Effect")
    craft = {"base": "Granite Flask", "suffixes": [{"mod": crit[-1]["id"]}]}
    stats = ["Armour", "CritChance"]

    before = engine.evaluate(stats)["stats"]
    carried, in_use = (
        outcome["stats"]
        for outcome in engine.what_if(
            [
                {"item": {"slot": "Flask 1", "craft": craft}},
                {
                    "item": {"slot": "Flask 1", "craft": craft},
                    "flasks": {"Flask 1": True},
                },
            ],
            stats=stats,
        )["results"]
    )
    assert carried == before
    assert (
        in_use["Armour"] > before["Armour"]
        and in_use["CritChance"] > before["CritChance"]
    )

    slot = engine.equip("Flask 1", craft=craft)
    assert slot["item"]["rarity"] == "MAGIC" and slot["flaskActive"] is False
    # Named as the game names magic items: the base and the affix's own name.
    assert slot["item"]["name"].startswith("Granite Flask of ")
    assert engine.evaluate(stats)["stats"] == carried
    engine.set_flask_active("Flask 1", True)
    assert engine.evaluate(stats)["stats"] == in_use
    engine.load_xml(engine.save_xml())
    assert engine.evaluate(stats)["stats"] == in_use

    # A magic item carries no name of its own, and a flask goes into no other slot.
    with pytest.raises(EngineCommandError) as raised:
        engine.affixes({"base": "Granite Flask", "name": "Rock"})
    assert raised.value.code == "invalid_argument"
    with pytest.raises(EngineCommandError) as raised:
        engine.equip("Ring 1", craft=craft)
    assert raised.value.code == "invalid_slot"
