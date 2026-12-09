from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root
from pob_ai.validate import describe


CLAW = "The Covetous Dark"
SHAPER = "Shaper: +1 Projectile"
DREAD = "Incarnation of Dread: Random Shrine"
UPTIME = ["Flask1MinUptime", "Flask1AvgUptime"]


def test_two_boss_variants_apply_together_and_round_trip(witch: Engine) -> None:
    witch.set_skills([{"gems": [{"name": "Spark", "level": 20}]}])
    db = witch.unique(CLAW)
    assert db["altVariantSlots"] == 1 and db["altVariants"] == ["None"]
    stats = ["ProjectileCount", "CombinedDPS"]
    plain = witch.evaluate(stats)["stats"]
    item = {
        "slot": "Weapon 1",
        "unique": CLAW,
        "variant": SHAPER,
        "alt_variants": [DREAD],
    }
    predicted = witch.what_if([{"item": item}], stats=stats)["results"][0]["stats"]
    assert witch.evaluate(stats)["stats"] == plain
    witch.equip("Weapon 1", unique=CLAW, variant=SHAPER, alt_variants=[DREAD])
    assert witch.evaluate(stats)["stats"] == pytest.approx(predicted)
    assert predicted["ProjectileCount"] == plain["ProjectileCount"] + 1
    witch.import_code(witch.export_code())
    held = witch.get_item("Weapon 1")["item"]
    assert held["variant"] == SHAPER and held["altVariants"] == [DREAD]
    assert "Skills fire an additional Projectile" in held["explicits"]
    assert any("Gain a random Shrine Buff" in line for line in held["explicits"])
    for bad in ([DREAD, SHAPER], ["not a boss variant"]):
        with pytest.raises(EngineCommandError) as error:
            witch.what_if([{"item": {**item, "alt_variants": bad}}], stats=stats)
        assert error.value.code == "invalid_argument"
        with pytest.raises(EngineCommandError) as error:
            witch.equip("Weapon 1", unique=CLAW, alt_variants=bad)
        assert error.value.code == "invalid_argument"
    assert witch.get_item("Weapon 1")["item"]["altVariants"] == [DREAD]


def test_native_alternate_slots_and_partial_raw_selection(engine: Engine) -> None:
    assert engine.unique("Watcher's Eye")["altVariantSlots"] == 2
    assert engine.unique("Cinderswallow Urn")["altVariantSlots"] == 1
    db = engine.unique(CLAW)
    # PoB의 레거시 반입 형식은 다섯 보조 슬롯을 지원한다.
    flags = [
        f"Has Alt Variant {ordinal}: true"
        for ordinal in ("Two", "Three", "Four", "Five")
    ]
    raw = db["raw"].replace(
        "Has Alt Variant: true", "\n".join(["Has Alt Variant: true", *flags])
    )
    choices = db["variants"][3:8]
    engine.equip("Weapon 1", raw=raw, alt_variants=choices)
    equipped = engine.get_item("Weapon 1")["item"]
    assert equipped["altVariantSlots"] == 5 and equipped["altVariants"] == choices
    engine.equip("Weapon 1", raw=equipped["raw"], alt_variants=[DREAD])
    assert engine.get_item("Weapon 1")["item"]["altVariants"] == [DREAD, *choices[1:]]


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_grouped_unique_keeps_selected_mods_and_raw_after_import() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.equip(
            "Body Armour", unique="Atziri's Splendour", variant_groups={"1": 3, "2": 6}
        )
        item = engine.get_item("Body Armour")["item"]
        assert any(line.endswith("also Boots") for line in item["explicits"])
        assert "(200-300)% increased Armour" in item["explicits"]
        engine.import_code(engine.export_code())
        reloaded = engine.get_item("Body Armour")["item"]
        assert reloaded["raw"] == item["raw"]
        assert reloaded["explicits"] == item["explicits"]


def _flask(engine: Engine) -> None:
    engine.set_level(90)
    engine.equip("Flask 1", unique="Coruscating Elixir")
    engine.set_flask_active("Flask 1", True)


def test_traitor_conquest_empty_slots_and_charge_or_duration_belts(
    engine: Engine,
) -> None:
    engine.set_class("Ranger")
    _flask(engine)
    engine.equip("Flask 2", craft={"base": "Jade Flask"})
    engine.equip("Flask 3", craft={"base": "Granite Flask"})
    engine.allocate(33989)
    before = next(n for n in engine.nodes(types=["Keystone"]) if n["id"] == 49639)
    assert before["name"] == "Supreme Ego"
    engine.equip(
        "Jewel 33989", unique="Brutal Restraint", variant="Balbala (The Traitor)"
    )
    traitor = next(
        n for n in engine.nodes(types=["Keystone"]) if n["id"] == before["id"]
    )
    assert traitor["name"] == "The Traitor" and any(
        "every 5 seconds" in s for s in traitor["stats"]
    )
    preview = engine.what_if(
        [{"addNodes": [traitor["id"]], "includePath": True}], stats=UPTIME
    )
    assert preview["base"]["stats"] == dict.fromkeys(UPTIME, 0)
    engine.allocate(traitor["id"])
    baseline = {"Flask1MinUptime": 80, "Flask1AvgUptime": 96}
    assert (
        preview["results"][0]["stats"] == engine.evaluate(UPTIME)["stats"] == baseline
    )
    belt = {"slot": "Belt", "unique": "Perandus Blazon"}
    charges = {"slot": "Belt", "unique": "The Magnate"}
    remove = {"slot": "Flask 3", "remove": True}
    tincture = {"slot": "Flask 3", "raw": "Rarity: NORMAL\nPrismatic Tincture"}
    predicted = engine.what_if(
        [{"item": it} for it in (belt, charges, remove, tincture)], stats=UPTIME
    )["results"]
    assert engine.get_item("Flask 3")["item"]["baseName"] == "Granite Flask"
    engine.equip("Belt", unique=belt["unique"])
    assert (
        engine.evaluate(UPTIME)["stats"]
        == predicted[0]["stats"]
        == {"Flask1MinUptime": 80, "Flask1AvgUptime": 100}
    )
    assert not engine.get_item("Flask 1")["flaskSustained"]
    engine.equip("Belt", unique=charges["unique"])
    full = dict.fromkeys(UPTIME, 100)
    assert engine.evaluate(UPTIME)["stats"] == predicted[1]["stats"] == full
    engine.unequip("Belt")
    engine.equip("Flask 3", raw=tincture["raw"])
    assert engine.evaluate(UPTIME)["stats"] == predicted[3]["stats"] == baseline
    assert engine.get_item("Flask 3")["minUptime"] == 0
    engine.unequip("Flask 3")
    assert engine.evaluate(UPTIME)["stats"] == predicted[2]["stats"] == full
    assert engine.get_item("Flask 1")["flaskSustained"]
    engine.set_flask_active("Flask 1", False)
    assert not engine.get_item("Flask 1")["flaskSustained"]
    assert engine.evaluate(UPTIME)["stats"] == full


def test_pathfinder_boss_generation_and_nonconsumption(engine: Engine) -> None:
    engine.set_class("Ranger", "Pathfinder")
    _flask(engine)
    node = next(
        n for n in engine.nodes(types=["Notable"]) if n["name"] == "Nature's Adrenaline"
    )
    engine.allocate(node["id"])

    def chance(n: int) -> str:
        return f"{n}% chance for Flasks you use to not consume Charges"

    cases: list[dict[str, Any]] = [
        {"extraMods": [chance(25)]},
        {"extraMods": [chance(100)]},
        {"item": {"slot": "Belt", "unique": "The Tides of Time"}},
    ]
    predicted = engine.what_if(cases, stats=UPTIME)
    assert predicted["base"]["stats"] == pytest.approx(
        {"Flask1MinUptime": 60, "Flask1AvgUptime": 64.8}
    )
    assert predicted["results"][0]["stats"] == pytest.approx(
        {"Flask1MinUptime": 60, "Flask1AvgUptime": 86.4}
    )
    assert predicted["results"][1]["stats"] == dict.fromkeys(UPTIME, 100)
    engine.equip("Belt", unique="The Tides of Time")
    assert (
        predicted["results"][2]["stats"]
        == engine.evaluate(UPTIME)["stats"]
        == dict.fromkeys(UPTIME, 100)
    )
    flask = describe(engine)["flasks"][0]
    assert flask["flaskSustained"] and flask["minUptime"] == flask["avgUptime"] == 100


def test_mageblood_replacement_and_flasks_without_duration(engine: Engine) -> None:
    _flask(engine)
    engine.equip("Flask 2", craft={"base": "Granite Flask"})
    engine.equip("Flask 3", craft={"base": "Divine Life Flask"})
    engine.equip("Belt", unique="Mageblood")
    held = engine.get_item("Flask 2")
    assert not held["flaskActive"] and held["flaskPermanent"] and held["flaskSustained"]
    assert held["minUptime"] == held["avgUptime"] == 100
    all_stats = engine.evaluate("all")["stats"]
    assert all_stats["Flask2MinUptime"] == all_stats["Flask2AvgUptime"] == 100
    assert all_stats["Flask3MinUptime"] == all_stats["Flask4MinUptime"] == 0
    asked = ["Flask2MinUptime", "Flask2AvgUptime", "Armour", "TotalEHP"]
    with pytest.raises(EngineCommandError) as conflict:
        engine.what_if(
            [
                {
                    "item": {"slot": "Flask 2", "remove": True},
                    "flasks": {"Flask 2": True},
                }
            ],
            stats=asked,
        )
    assert conflict.value.code == "invalid_argument"
    preview = engine.what_if(
        [{"item": {"slot": "Flask 2", "remove": True}}], stats=asked
    )
    assert engine.get_item("Flask 2")["item"]["id"] == held["item"]["id"]
    engine.unequip("Flask 2")
    assert preview["results"][0]["stats"] == pytest.approx(
        engine.evaluate(asked)["stats"]
    )
    assert preview["results"][0]["stats"]["Flask2MinUptime"] == 0


def test_only_persistent_recovery_flasks_have_uptime(engine: Engine) -> None:
    engine.set_config(
        custom_mods="100% chance for Flasks you use to not consume Charges"
    )
    engine.equip(
        "Flask 1",
        craft={
            "base": "Divine Life Flask",
            "prefixes": [{"mod": "FlaskFullInstantRecovery1"}],
        },
    )
    engine.equip(
        "Flask 2",
        craft={
            "base": "Eternal Mana Flask",
            "prefixes": [{"mod": "FlaskEffectNotRemovedOnFullMana1"}],
        },
    )
    engine.equip("Flask 3", craft={"base": "Divine Life Flask"})
    engine.set_config(
        custom_mods="Life Flask Effects are not removed when Unreserved Life is Filled\n100% chance for Flasks you use to not consume Charges"
    )
    assert engine.get_item("Flask 1")["minUptime"] == 0
    assert engine.get_item("Flask 3")["minUptime"] == 100
    engine.set_config(
        custom_mods="100% chance for Flasks you use to not consume Charges"
    )
    for i in (1, 2, 3):
        engine.set_flask_active(f"Flask {i}", True)
    assert engine.evaluate(["Flask1MinUptime", "Flask2MinUptime", "Flask3MinUptime"])[
        "stats"
    ] == {"Flask1MinUptime": 0, "Flask2MinUptime": 100, "Flask3MinUptime": 0}
    assert [engine.get_item(f"Flask {i}")["flaskSustained"] for i in (1, 2, 3)] == [
        False,
        True,
        False,
    ]


def test_boss_config_changes_only_the_requested_case(engine: Engine) -> None:
    _flask(engine)
    engine.set_config(
        {"enemyIsBoss": "None"},
        custom_mods="While a Pinnacle Atlas Boss is in your Presence, Flasks gain a Charge every 2 seconds",
    )
    boss = {"enemyIsBoss": "Pinnacle"}
    preview = engine.what_if([{"config": boss}, {}], stats=UPTIME)
    base = engine.evaluate(UPTIME)["stats"]
    assert (
        base
        == preview["base"]["stats"]
        == preview["results"][1]["stats"]
        == dict.fromkeys(UPTIME, 0)
    )
    engine.set_config(boss)
    assert (
        engine.evaluate(UPTIME)["stats"]
        == preview["results"][0]["stats"]
        == dict.fromkeys(UPTIME, 30)
    )
