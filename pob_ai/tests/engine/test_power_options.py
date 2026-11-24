from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError


def test_oil_recipes_and_real_allocations(witch: Engine) -> None:
    recipes = {n["name"]: n for n in witch.anoints()}
    assert recipes["Hardened Scars"]["hidden"]
    assert not recipes["Whispers of Doom"]["unsupported"]
    stats = ["EnemyCurseLimit", "Life", "CombinedDPS"]
    for spec in ({"unique": "Karui Ward"}, {"craft": {"base": "Amber Amulet"}}):
        case: dict[str, Any] = {"slot": "Amulet", **spec, "anoint": "Whispers of Doom"}
        outcome = witch.what_if([{"item": case}], stats=stats)["results"][0]
        witch.equip(**case)
        assert witch.evaluate(stats)["stats"] == pytest.approx(outcome["stats"])
        assert outcome["stats"]["EnemyCurseLimit"] == 2
        item = witch.get_item("Amulet")["item"]
        assert item["anoints"] == ["Whispers of Doom"]
        with pytest.raises(EngineCommandError, match="cannot anoint"):
            witch.equip(
                "Amulet", raw=item["raw"] + "\nCorrupted", anoint="Constitution"
            )
    witch.equip("Amulet", unique="Stranglegasp", anoint="Whispers of Doom")
    raw = witch.get_item("Amulet")["item"]["raw"]
    witch.equip("Amulet", raw=raw, anoint="Constitution")
    assert witch.get_item("Amulet")["item"]["anoints"] == [
        "Whispers of Doom",
        "Constitution",
    ]


def test_bench_and_eldritch_preserve_native_lines_and_limits(witch: Engine) -> None:
    base = {"base": "Fingerless Silk Gloves", "itemLevel": 84}
    pool = witch.affixes(base, bench=True, eldritch_tier=4)
    mods = pool["enhancements"]
    bench = next(
        m for m in mods if m["kind"] == "bench" and m["group"] == "IncreasedLife"
    )
    exarch = next(m for m in mods if m["id"] == "IncreasedAttackSpeedEldritchImplicit3")
    eater = next(m for m in mods if m["kind"] == "eater" and m["level"] <= 84)
    craft = {**base, **{m["kind"]: {"mod": m["id"]} for m in (bench, exarch, eater)}}
    stats = ["CombinedDPS", "Life", "TotalEHP"]
    prediction = witch.what_if(
        [{"item": {"slot": "Gloves", "craft": craft}}], stats=stats
    )
    witch.equip("Gloves", craft=craft)
    assert witch.evaluate(stats)["stats"] == pytest.approx(
        prediction["results"][0]["stats"]
    )
    assert (
        prediction["results"][0]["stats"]["Life"] > prediction["base"]["stats"]["Life"]
    )
    item = witch.get_item("Gloves")["item"]
    assert (
        len(item["implicits"]) == 2
        and "{exarch}" in item["raw"]
        and "{eater}" in item["raw"]
    )
    assert (
        "{crafted}" in item["raw"] and "increased Spell Damage" not in item["implicits"]
    )
    taken = witch.affixes(craft, bench=True, eldritch_tier=4)
    assert taken["prefixes"]["used"] == 1 and not taken["enhancements"]
    conflict = next(m for m in pool["affixes"] if m["group"] == bench["group"])
    with pytest.raises(EngineCommandError, match="bench craft"):
        witch.equip("Gloves", craft={**craft, "prefixes": [{"mod": conflict["id"]}]})
    with pytest.raises(EngineCommandError, match="implicit"):
        witch.equip("Ring 1", craft={"base": "Iron Ring", "exarch": craft["exarch"]})
    with pytest.raises(EngineCommandError, match="implicit"):
        witch.equip("Gloves", craft={**craft, "itemLevel": 74})


def test_what_if_appends_a_real_group_and_restores_the_selected_skill(
    witch: Engine,
) -> None:
    groups = [
        {"slot": "Body Armour", "includeInFullDPS": True, "gems": [{"name": "Arc"}]}
    ]
    witch.set_skills(groups)
    before = witch.get_skills()
    stats = ["CombinedDPS", "FullDPS", "ManaUnreserved"]
    results = witch.what_if(
        [
            {"gem": {"group": 2, "index": 1, "name": name, "slot": "Boots"}}
            for name in ("Wrath", "Conductivity")
        ],
        stats=stats,
        full_dps=True,
    )
    assert witch.get_skills() == before
    for name, outcome in zip(("Wrath", "Conductivity"), results["results"]):
        witch.set_skills([*groups, {"slot": "Boots", "gems": [{"name": name}]}])
        assert witch.evaluate(stats)["stats"] == pytest.approx(outcome["stats"])
        assert outcome["stats"]["FullDPS"] > results["base"]["stats"]["FullDPS"]
