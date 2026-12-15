"""Craft dialog rarity rules and item-level eligibility in both native engines."""

from collections import Counter
from collections.abc import Callable

import pytest

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.games import GameId


@pytest.mark.parametrize(
    "game,slot,base",
    [("poe1", "Ring 1", "Coral Ring"), ("poe2", "Amulet", "Solar Amulet")],
)
def test_rarities_share_a_base_but_not_affix_limits_or_saved_mods(
    game: GameId, slot: str, base: str, engine_for_game: Callable[[GameId], Engine]
) -> None:
    engine = engine_for_game(game)
    listed = next(b for b in engine.item_bases(slot) if b["name"] == base)
    assert listed["allowedRarities"] == ["NORMAL", "MAGIC", "RARE"]
    assert listed["rarity"] == "RARE"
    craft = {"base": base, "itemLevel": 44}
    normal = {**craft, "rarity": "NORMAL"}
    magic = {**craft, "rarity": "MAGIC"}
    pools = engine.affix_pools(
        [normal, magic, {**craft, "rarity": "RARE"}, craft, normal]
    )
    assert [
        (p["item"]["rarity"], p["prefixes"]["limit"], p["suffixes"]["limit"])
        for p in pools
    ] == [
        ("NORMAL", 0, 0),
        ("MAGIC", 1, 1),
        ("RARE", 3, 3),
        ("RARE", 3, 3),
        ("NORMAL", 0, 0),
    ]
    assert pools[0]["affixes"] == []
    for name in ("", "  ", "Bad\nName", "Bad\x00Name"):
        with pytest.raises(EngineCommandError) as refused:
            engine.affixes({**craft, "rarity": "RARE", "name": name})
        assert refused.value.code == "invalid_argument"
    life = next(a for a in pools[1]["affixes"] if a["group"] == "IncreasedLife")
    prefix = {"mod": life["id"]}
    for spec in ({**normal, "prefixes": [prefix]}, {**magic, "prefixes": [prefix] * 2}):
        with pytest.raises(EngineCommandError, match="at most"):
            engine.affixes(spec)
    for spec in ({**magic, "prefixes": [prefix]}, normal):
        engine.equip(slot, craft=spec)
        engine.load_xml(engine.save_xml())
        item = engine.get_item(slot)["item"]
        assert item["rarity"] == spec["rarity"]
        assert item["implicits"] == listed["implicit"]
        assert "Item Level: 44" in item["raw"]
        if spec["rarity"] == "MAGIC":
            assert "Crafted: true" in item["raw"] and life["id"] in item["raw"]
        else:
            assert "Crafted: true" not in item["raw"] and "Prefix:" not in item["raw"]


@pytest.mark.parametrize(
    "game,slot,allowed",
    [
        ("poe1", "Flask 1", ["NORMAL", "MAGIC"]),
        ("poe1", "Head", ["NORMAL"]),
        ("poe2", "Flask 1", ["NORMAL", "MAGIC"]),
        ("poe2", "Charm 1", ["NORMAL", "MAGIC"]),
        ("poe2", "Prospero's Coin 1", ["NORMAL", "MAGIC"]),
        ("poe2", "Arm 1", ["NORMAL"]),
    ],
)
def test_special_bases_use_the_dialog_rarities(
    game: GameId,
    slot: str,
    allowed: list[str],
    engine_for_game: Callable[[GameId], Engine],
) -> None:
    engine = engine_for_game(game)
    bases = engine.item_bases(slot)
    assert bases and all(
        b["allowedRarities"] == allowed and b["rarity"] == allowed[-1] for b in bases
    )
    craft = {"base": bases[0]["name"]}
    assert engine.affixes(craft)["item"]["rarity"] == allowed[-1]
    plain = engine.affixes({**craft, "rarity": "NORMAL"})
    assert plain["item"]["rarity"] == "NORMAL" and plain["affixes"] == []
    assert not plain.get("enchants")
    for rarity in {"RARE", "MAGIC"} - set(allowed):
        with pytest.raises(EngineCommandError) as refused:
            engine.affixes({**craft, "rarity": rarity})
        assert refused.value.code == "invalid_item"


def test_helical_ring_respects_native_asymmetric_limits_only_for_affixed_items(
    engine: Engine,
) -> None:
    for rarity, limits in [("RARE", (1, 4)), ("MAGIC", (0, 2)), ("NORMAL", (0, 0))]:
        pool = engine.affixes({"base": "Helical Ring", "rarity": rarity})
        assert (pool["prefixes"]["limit"], pool["suffixes"]["limit"]) == limits
        if limits[0] == 0:
            assert not any(a["type"] == "Prefix" for a in pool["affixes"])


def test_cluster_enchant_survives_without_affixes(witch: Engine) -> None:
    craft = {
        "base": "Large Cluster Jewel",
        "cluster": {"skill": "affliction_lightning_damage", "nodes": 8},
    }
    socket = next(
        n["id"]
        for n in witch.nodes(types=["Socket"])
        if n.get("clusterJewelSize") == "Large" and "pathDist" in n
    )
    witch.allocate(socket)
    slot = f"Jewel {socket}"
    for rarity, limit in [("NORMAL", 0), ("MAGIC", 1), ("RARE", 2)]:
        spec = {**craft, "rarity": rarity}
        pool = witch.affixes(spec)
        assert pool["prefixes"]["limit"] == pool["suffixes"]["limit"] == limit
        witch.equip(slot, craft=spec)
        witch.load_xml(witch.save_xml())
        assert witch.get_item(slot)["item"]["rarity"] == rarity
        assert Counter(n["type"] for n in witch.cluster_nodes(socket)) == {
            "Normal": 6,
            "Socket": 2,
        }


def test_item_level_filters_native_tiers_bench_and_eldritch(engine: Engine) -> None:
    craft = {"base": "Fingerless Silk Gloves"}
    full, low = engine.affix_pools(
        [craft, {**craft, "itemLevel": 74}], bench=True, eldritch_tier=4
    )
    for key in ("affixes", "enhancements"):
        assert low[key] and len(low[key]) < len(full[key])
        assert low[key] == [m for m in full[key] if m["level"] <= 74]
    assert {m["kind"] for m in low["enhancements"]} == {"bench"}
    for rarity in ("NORMAL", "MAGIC"):
        pool = engine.affixes({**craft, "rarity": rarity}, bench=True, eldritch_tier=4)
        assert pool["enhancements"] == []


def test_invalid_craft_inputs_do_not_silently_change_the_item(engine: Engine) -> None:
    for invalid in (
        {"rarity": "UNIQUE"},
        {"rarity": 2},
        {"rarity": "MAGIC", "name": "Custom"},
        {"rarity": "NORMAL", "name": "Custom"},
        {"rarity": "NORMAL", "prefixes": {"mod": "IncreasedLife0"}},
    ):
        with pytest.raises(EngineCommandError) as refused:
            engine.equip("Ring 1", craft={"base": "Coral Ring", **invalid})
        assert refused.value.code == "invalid_argument"
    assert "item" not in engine.get_item("Ring 1")


def test_poe2_refuses_unavailable_enhancements(poe2_engine: Engine) -> None:
    for key in ("bench", "exarch", "eater"):
        with pytest.raises(EngineCommandError) as refused:
            poe2_engine.affixes({"base": "Solar Amulet", key: {"mod": "1"}})
        assert refused.value.code == "invalid_item"
