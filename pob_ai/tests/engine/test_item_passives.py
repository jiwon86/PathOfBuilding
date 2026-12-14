"""Item-granted passives and jewel geometry from the active PoB calculation."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root
from pob_ai.games import GameId

from ..helpers import cluster_passives, sockets

_HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
_POE2 = pytest.mark.skipif(not _HAS_POE2, reason="PoE2 checkout required")
_GAMES = ["poe1", pytest.param("poe2", marks=_POE2)]


@pytest.mark.parametrize("game", _GAMES)
def test_active_amulet_is_the_source_of_its_granted_passive(
    game: GameId, engine_for_game: Callable[[GameId], Engine]
) -> None:
    engine = engine_for_game(game)
    recipes = [row for row in engine.anoints() if not row["unsupported"]]
    by_name = {row["name"]: row["id"] for row in engine.nodes(types=["Notable"])}
    first, second = [row["name"] for row in recipes if row["name"] in by_name][:2]
    raw = "Rarity: NORMAL\nAmber Amulet"
    for name in (first, second):
        engine.equip("Amulet", raw=raw, anoint=name)
        original = engine.save_xml()
        item = next(
            slot["item"] for slot in engine.item_slots() if slot["name"] == "Amulet"
        )
        assert item["grantedNodeIds"] == [by_name[name]]
        (node,) = item["grantedPassives"]
        assert (
            node["id"] == by_name[name] and node["name"] == name and node["stats"]
        )
        assert engine.save_xml() == original
    assert engine.unequip("Amulet").get("item") is None


@pytest.mark.parametrize(
    ("game", "unique"),
    [
        ("poe1", "Intuitive Leap"),
        pytest.param("poe2", "Controlled Metamorphosis", marks=_POE2),
    ],
)
def test_jewel_radius_is_available_as_geometry_without_granting_passives(
    game: GameId, unique: str, engine_for_game: Callable[[GameId], Engine]
) -> None:
    engine = engine_for_game(game)
    socket = sockets(engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    inactive = engine.equip(slot, unique=unique)
    assert inactive["allocated"] is False and inactive["nodeId"] == socket
    geometry = inactive["item"]["jewelRadius"]
    assert geometry["active"] is False and geometry["nodeId"] == socket
    assert 0 <= geometry["inner"] < geometry["outer"]
    assert (geometry["inner"] > 0) == (game == "poe2")
    assert "allocatableNodeIds" not in geometry

    engine.allocate(socket)
    original = engine.save_xml()
    active = engine.get_item(slot)
    actual = active["item"]["jewelRadius"]
    assert active["allocated"] is True and actual["active"] is True
    assert actual["outer"] == geometry["outer"]
    assert actual["allocatableNodeIds"]
    assert "grantedNodeIds" not in active["item"]
    assert engine.save_xml() == original

    engine.deallocate(socket)
    refunded = engine.get_item(slot)
    assert (
        refunded["allocated"] is False
        and refunded["item"]["jewelRadius"] == geometry
    )
    assert engine.unequip(slot).get("item") is None


@_POE2
@pytest.mark.parametrize(
    ("unique", "variant", "keystone"),
    [
        ("Heroic Tragedy", "Vorana", "Black Scythe Training"),
        ("Undying Hate", "Amanamu", "Sacrifice of Flesh"),
    ],
)
def test_poe2_timeless_jewel_tree_view_preserves_conversion_on_reload(
    poe2_engine: Engine, unique: str, variant: str, keystone: str
) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress")
    engine.set_level(90)
    # On the 1_0 tree this socket reaches Chaos Inoculation.
    socket, chaos_inoculation = 47055, 56349
    slot = f"Jewel {socket}"
    engine.allocate(socket)
    engine.allocate(chaos_inoculation)
    assert engine.evaluate(["Life"])["stats"]["Life"] == 1
    original = engine.save_xml()
    assert 'viewMode="TREE"' in original

    # The Items tab runs the native conversion without drawing a jewel ring.
    engine.load_xml(original.replace('viewMode="TREE"', 'viewMode="ITEMS"'))
    engine.equip(slot, unique=unique, variant=variant)
    assert 'viewMode="ITEMS"' in engine.save_xml()
    expected = engine.evaluate(["Life", "Mana"])["stats"]
    assert expected["Life"] > 1

    def check_tree() -> None:
        item = engine.get_item(slot)["item"]
        assert (item["title"], item["variant"]) == (unique, variant)
        assert item["jewelRadius"]["active"]
        node = next(
            n for n in engine.nodes(types=["Keystone"]) if n["id"] == chaos_inoculation
        )
        assert node["allocated"] and node["name"] == keystone
        assert engine.evaluate(["Life", "Mana"])["stats"] == expected
        assert 'viewMode="TREE"' in engine.save_xml()

    engine.load_xml(original)
    engine.equip(slot, unique=unique, variant=variant)
    check_tree()
    engine.load_xml(engine.save_xml())
    check_tree()


@_POE2
def test_poe2_direct_jewel_grants_track_socket_and_item_changes(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    socket = sockets(engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    before = engine.equip(slot, unique="Megalomaniac")
    assert not before["allocated"] and "grantedNodeIds" not in before["item"]

    engine.allocate(socket)
    active = engine.get_item(slot)["item"]
    assert len(active["grantedNodeIds"]) == 3
    assert {
        f"Allocates {node['name']}" for node in active["grantedPassives"]
    } == set(active["enchantModifiers"])
    assert {node["type"] for node in active["grantedPassives"]} == {"Notable"}
    assert "jewelRadius" not in active

    engine.deallocate(socket)
    dormant = engine.get_item(slot)
    assert not dormant["allocated"] and "grantedNodeIds" not in dormant["item"]
    engine.allocate(socket)

    voices = engine.equip(slot, unique="Voices", variant="2 Sinister Sockets")[
        "item"
    ]
    assert len(voices["grantedNodeIds"]) == 2
    assert {node["type"] for node in voices["grantedPassives"]} == {"Socket"}
    allocated_sockets = {
        row["nodeId"]
        for row in engine.item_slots()
        if row["kind"] == "jewel" and row["allocated"]
    }
    assert set(voices["grantedNodeIds"]) <= allocated_sockets
    assert set(active["grantedNodeIds"]).isdisjoint(voices["grantedNodeIds"])
    engine.unequip(slot)
    still_allocated = {
        row["nodeId"]
        for row in engine.item_slots()
        if row["kind"] == "jewel" and row["allocated"]
    }
    assert set(voices["grantedNodeIds"]).isdisjoint(still_allocated)


def test_poe1_megalomaniac_cluster_passives_are_not_direct_grants(
    engine: Engine,
) -> None:
    socket = sockets(engine, "Large")[0]["id"]
    slot = f"Jewel {socket}"
    engine.allocate(socket)
    item = engine.equip(slot, unique="Megalomaniac")["item"]
    assert item["baseName"] == "Medium Cluster Jewel"
    assert cluster_passives(engine)
    assert "grantedNodeIds" not in item and "jewelRadius" not in item


def test_poe1_forbidden_pair_attributes_the_native_passive_to_both_jewels(
    engine: Engine,
) -> None:
    engine.set_class("Witch", "Elementalist")
    sockets_used = [node["id"] for node in sockets(engine, "none")[:2]]
    slots = [f"Jewel {node_id}" for node_id in sockets_used]
    for node_id in sockets_used:
        engine.allocate(node_id)
    variant = "(Witch) Bastion of Elements"
    flame = engine.equip(slots[0], unique="Forbidden Flame", variant=variant)["item"]
    assert "grantedNodeIds" not in flame
    flesh = engine.equip(slots[1], unique="Forbidden Flesh", variant=variant)["item"]
    assert flesh["grantedPassives"][0]["name"] == "Bastion of Elements"
    assert (
        engine.get_item(slots[0])["item"]["grantedNodeIds"] == flesh["grantedNodeIds"]
    )
    engine.unequip(slots[1])
    assert "grantedNodeIds" not in engine.get_item(slots[0])["item"]


@_POE2
def test_granted_passives_follow_the_main_skill_calculation_weapon_set(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger", "Deadeye")
    engine.set_level(90)
    engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
    slot = "Weapon 1 Swap"
    engine.equip(
        slot,
        raw=(
            "Rarity: RARE\nSwap Bow\nDualstring Bow\nItem Level: 60\nImplicits: 0\n"
            "Allocates Fast Acting Toxins"
        ),
    )
    engine.set_weapon_set(1)
    assert "grantedNodeIds" not in engine.get_item(slot)["item"]
    engine.set_weapon_set(2)
    assert (
        engine.get_item(slot)["item"]["grantedPassives"][0]["name"]
        == "Fast Acting Toxins"
    )
    engine.set_weapon_set(1)
    assert "grantedNodeIds" not in engine.get_item(slot)["item"]


@_POE2
def test_from_nothing_projects_selected_keystone_and_native_multiple_centers(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    socket = sockets(engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    keystones = {
        node["name"]: node["id"] for node in engine.nodes(types=["Keystone"])
    }
    engine.allocate(socket)
    with pytest.raises(EngineCommandError) as implicit_default:
        engine.what_if(
            [{"item": {"slot": slot, "unique": "From Nothing"}}], ["Life"]
        )
    assert implicit_default.value.code == "invalid_argument"
    assert implicit_default.value.details == {"requiresVariant": True}
    item = engine.equip(slot, unique="From Nothing", variant="Blood Magic")["item"]
    radius = item["jewelRadius"]
    assert radius["nodeId"] == keystones["Blood Magic"] != socket
    assert radius["active"] and radius["allocatableNodeIds"]
    assert "grantedNodeIds" not in item and "jewelRadii" not in item

    item = engine.equip(
        slot, unique="From Nothing", variant="Everything (QoL Test Variant)"
    )["item"]
    centers = {row["nodeId"] for row in item["jewelRadii"]}
    assert len(centers) > 1 and centers <= set(keystones.values())
    assert keystones["Blood Magic"] in centers and "jewelRadius" not in item


@_POE2
def test_from_nothing_imported_with_a_wrapped_modifier_edits_its_real_radius(
    poe2_engine: Engine,
) -> None:
    raw = "\n".join(
        [
            "Rarity: UNIQUE",
            "From Nothing",
            "Diamond",
            "Radius: Small",
            "Implicits: 0",
            "Passives in Radius of Blood Magic can be Allocated",
            "without being connected to your tree",
            "Corrupted",
        ]
    )
    engine = poe2_engine
    socket = sockets(engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    engine.allocate(socket)
    engine.equip(slot, raw=raw)
    original = engine.get_item(slot)["item"]
    assert original["variant"] == "Blood Magic" and original["altVariants"] == []
    assert "Everything (QoL Test Variant)" not in original["variants"]
    engine.equip(slot, raw=original["raw"], variant="Eldritch Battery")
    engine.load_xml(engine.save_xml())
    edited = engine.get_item(slot)["item"]
    assert edited["corrupted"] and edited["variant"] == "Eldritch Battery"
    assert edited["jewelRadius"]["active"]
    assert edited["jewelRadius"]["nodeId"] != original["jewelRadius"]["nodeId"]
    assert "Eldritch Battery" in edited["explicits"][0]


@_POE2
def test_imported_heart_edits_a_single_measured_roll_and_preserves_the_other_three(
    poe2_engine: Engine,
) -> None:
    lines = [
        "3% increased Attack Speed",
        "2% increased Cooldown Recovery Rate",
        "5% increased Attack Speed while a Rare or Unique Enemy is in your Presence",
        "60% increased Armour from Equipped Body Armour",
    ]
    raw = "\n".join(
        [
            "Rarity: UNIQUE",
            "Heart of the Well",
            "Diamond",
            "Item Level: 81",
            "Implicits: 0",
            *lines,
            "Corrupted",
        ]
    )
    engine = poe2_engine
    socket = sockets(engine, "none")[0]["id"]
    engine.allocate(socket)
    slot = f"Jewel {socket}"
    engine.equip(slot, raw=raw)
    item = engine.get_item(slot)["item"]
    assert item["explicits"] == lines
    assert len(item["variants"]) == 73 and item["altVariantSlots"] == 3
    assert item["altVariants"][-1] == "Prefix Body Armour From Body Armour"
    alts = [*item["altVariants"][:2], "Prefix Chance To Pierce"]
    engine.equip(slot, raw=item["raw"], alt_variants=alts)
    engine.load_xml(engine.save_xml())
    edited = engine.get_item(slot)["item"]
    assert edited["explicits"] == [*lines[:3], "50% chance to Pierce an Enemy"]
    assert edited["altVariants"] == alts and edited["variant"] == item["variant"]
    assert edited["itemLevel"] == 81 and edited["corrupted"]


@_POE2
def test_time_lost_geometry_uses_the_native_effective_radius(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress", "Disciple of Varashta")
    socket = sockets(engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    engine.allocate(socket)
    item = engine.equip(
        slot,
        raw=(
            "Rarity: RARE\nTest Ruby\nTime-Lost Ruby\nItem Level: 79\nRadius: Small\nImplicits: 0\n"
            "Small Passive Skills in Radius also grant +4 to Strength"
        ),
    )["item"]
    before = item["jewelRadius"]
    leylines = next(
        node
        for node in engine.nodes(
            types=["Notable"], ascendancy="Disciple of Varashta"
        )
        if node["name"] == "Baryanic Leylines"
    )
    engine.allocate(leylines["id"])
    after = engine.get_item(slot)["item"]["jewelRadius"]
    assert after["label"] == "Increased Small" and after["active"]
    assert after["outer"] == pytest.approx(before["outer"] * 1.4)
    assert "allocatableNodeIds" not in after
