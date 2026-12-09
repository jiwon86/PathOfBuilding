"""Jewels that change the passive tree: cluster jewels above all, and what a what-if can say about them."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, EngineCommandError

from ..complete_build import CompleteBuild
from ..helpers import (
    COMPARED_STATS,
    FIRST_CLUSTER_PASSIVE_ID,
    LARGE_CLUSTER,
    LARGE_CLUSTER_NOTABLES,
    MEDIUM_CLUSTER,
    MEDIUM_CLUSTER_NOTABLES,
    RARE_JEWEL,
    allocated_ids,
    cluster_passives,
    reachable,
    sockets,
)


def socket_large_cluster(engine: Engine) -> int:
    """Put the large cluster jewel into the nearest large socket and allocate that socket."""
    socket = sockets(engine, "Large")[0]["id"]
    engine.equip(f"Jewel {socket}", raw=LARGE_CLUSTER)
    engine.allocate(socket)
    return socket


def cluster_notable(engine: Engine, name: str) -> dict:
    return next(node for node in cluster_passives(engine) if node["name"] == name)


def test_cluster_jewels_only_fit_sockets_of_their_size(engine: Engine) -> None:
    engine.set_class("Witch")
    large, plain = sockets(engine, "Large")[0], sockets(engine, "none")[0]
    with pytest.raises(EngineCommandError) as raised:
        engine.equip(f"Jewel {plain['id']}", raw=LARGE_CLUSTER)
    assert raised.value.code == "invalid_slot"

    slot = engine.equip(f"Jewel {large['id']}", raw=LARGE_CLUSTER)
    assert slot["item"]["baseName"] == "Large Cluster Jewel"
    assert slot["item"]["unsupportedLines"] == []
    # A smaller cluster jewel fits a larger socket, as in the game.
    slot = engine.equip(f"Jewel {large['id']}", raw=MEDIUM_CLUSTER)
    assert slot["item"]["baseName"] == "Medium Cluster Jewel"


def test_static_layout_is_reusable_and_dynamic_layout_connects_the_cluster(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    original = engine.tree_layout()
    socket = socket_large_cluster(engine)
    assert engine.tree_layout() == original
    expanded = engine.tree_layout(include_dynamic=True)
    nodes = {n["id"]: n for n in expanded["nodes"]}
    added = {n["id"] for n in cluster_passives(engine)}
    assert original["game"] == "poe1"
    assert not added.intersection(n["id"] for n in original["nodes"])
    assert added <= nodes.keys()
    assert added.intersection(nodes[socket]["linked"])
    assert all(isinstance(nodes[i]["x"], (int, float)) for i in added)
    assert all(nodes[i]["linked"] for i in added if nodes[i]["type"] != "Mastery")


def test_cluster_passives_exist_while_the_jewel_sits_in_an_allocated_socket(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    socket = sockets(engine, "Large")[0]["id"]
    assert engine.equip(f"Jewel {socket}", raw=LARGE_CLUSTER)["active"] is False
    assert cluster_passives(engine) == []
    assert sockets(engine, "Medium") == []

    engine.allocate(socket)
    added = cluster_passives(engine)
    notables = [node for node in added if node["type"] == "Notable"]
    small = [node for node in added if node["type"] == "Normal"]
    assert {node["name"] for node in notables} == set(LARGE_CLUSTER_NOTABLES)
    # "Adds 8 Passive Skills": three notables, two jewel sockets, three small passives.
    assert len(small) == 3
    assert all(node["stats"] == ["12% increased Lightning Damage"] for node in small)
    assert len(sockets(engine, "Medium")) == 2

    points = engine.summary()["points"]["used"]
    notable = min(notables, key=lambda node: (node["pathDist"], node["id"]))
    result = engine.allocate(notable["id"])
    assert result["allocated"][-1] == notable["id"]
    assert result["points"]["used"] == points + notable["pathDist"]

    # Taking the jewel out takes its passives along, and says so.
    removed = engine.unequip(f"Jewel {socket}")
    assert removed["deallocated"] == sorted(result["allocated"])
    assert cluster_passives(engine) == []
    assert engine.summary()["points"]["used"] == points


def test_cluster_jewel_nested_in_another(engine: Engine) -> None:
    engine.set_class("Witch")
    socket_large_cluster(engine)
    nested = sockets(engine, "Medium")[0]["id"]
    with pytest.raises(EngineCommandError) as raised:
        engine.equip(f"Jewel {nested}", raw=LARGE_CLUSTER)
    assert raised.value.code == "invalid_slot"

    engine.equip(f"Jewel {nested}", raw=MEDIUM_CLUSTER)
    names = {node["name"] for node in cluster_passives(engine)}
    assert not names & set(MEDIUM_CLUSTER_NOTABLES)
    engine.allocate(nested)
    names = {node["name"] for node in cluster_passives(engine)}
    assert names >= set(MEDIUM_CLUSTER_NOTABLES) | set(LARGE_CLUSTER_NOTABLES)

    # The whole thing survives saving.
    engine.allocate(cluster_notable(engine, MEDIUM_CLUSTER_NOTABLES[0])["id"])
    tree, stats = allocated_ids(engine), engine.evaluate(COMPARED_STATS)["stats"]
    engine.load_xml(engine.save_xml())
    assert allocated_ids(engine) == tree
    assert engine.evaluate(COMPARED_STATS)["stats"] == stats


def test_set_tree_takes_and_drops_cluster_passives_exactly(witch: Engine) -> None:
    socket = socket_large_cluster(witch)
    for name in LARGE_CLUSTER_NOTABLES[:2]:
        witch.allocate(cluster_notable(witch, name)["id"])
    full = allocated_ids(witch)
    stats = witch.evaluate(COMPARED_STATS)["stats"]
    from_cluster = [node for node in full if node >= FIRST_CLUSTER_PASSIVE_ID]
    main_tree = [node for node in full if node < FIRST_CLUSTER_PASSIVE_ID]
    assert len(from_cluster) >= 2

    witch.set_tree(main_tree)
    assert allocated_ids(witch) == main_tree
    assert witch.evaluate(COMPARED_STATS)["stats"] != stats
    witch.set_tree(full)
    assert allocated_ids(witch) == full
    assert witch.evaluate(COMPARED_STATS)["stats"] == stats

    # Without their socket the passives do not exist.
    with pytest.raises(EngineCommandError) as raised:
        witch.set_tree([node for node in full if node != socket])
    assert raised.value.code == "invalid_tree"
    assert {
        entry["id"]: entry["reason"] for entry in raised.value.details["dropped"]
    } == {
        node: "no allocated cluster jewel provides this passive"
        for node in from_cluster
    }
    assert allocated_ids(witch) == full
    assert witch.evaluate(COMPARED_STATS)["stats"] == stats


def test_set_tree_preserves_each_explosion_skill_source(witch: Engine) -> None:
    socket = sockets(witch, "Large")[0]["id"]
    witch.equip(
        f"Jewel {socket}",
        raw=(
            "Rarity: RARE\nGrim Stone\nLarge Cluster Jewel\n"
            "Cluster Jewel Skill: affliction_chaos_damage\nCluster Jewel Node Count: 8\nImplicits: 3\n"
            "Adds 8 Passive Skills\n2 Added Passive Skills are Jewel Sockets\n"
            "Added Small Passive Skills grant: 12% increased Chaos Damage\n"
            "1 Added Passive Skill is Unspeakable Gifts"
        ),
    )
    witch.allocate(socket)
    passive = cluster_notable(witch, "Unspeakable Gifts")["id"]
    witch.allocate(passive)
    witch.equip("Flask 3", unique="Oriath's End")
    witch.set_flask_active("Flask 3", True)
    tree = allocated_ids(witch)

    def sources() -> set[tuple[int | None, str | None]]:
        (explosion,) = [
            row
            for row in witch.get_skills()["groups"]
            if row.get("source") == "Explode"
        ]
        assert len(explosion["gems"]) == 2
        return {
            (gem.get("sourcePassive"), gem.get("sourceSlot"))
            for gem in explosion["gems"]
            if gem["name"] == "On Kill Monster Explosion" and gem["enabled"]
        }

    expected = {(passive, None), (None, "Flask 3")}
    assert sources() == expected
    witch.set_tree(tree)
    assert allocated_ids(witch) == tree
    assert sources() == expected
    witch.import_code(witch.export_code())
    assert sources() == expected


def test_deallocated_cluster_passives_do_not_come_back(witch: Engine) -> None:
    # PoB remembers the cluster passives it restored after rebuilding a cluster and re-allocates them
    # whenever a node list is imported. Neither an applied nor a refused set_tree may bring them back.
    socket_large_cluster(witch)
    notable = cluster_notable(witch, LARGE_CLUSTER_NOTABLES[0])
    taken = witch.allocate(notable["id"])["allocated"]
    # Socketing any jewel rebuilds the cluster.
    witch.equip(f"Jewel {sockets(witch, 'Medium')[0]['id']}", raw=RARE_JEWEL)
    assert witch.deallocate(taken[0])["deallocated"] == sorted(taken)
    tree = allocated_ids(witch)
    assert not set(taken) & set(tree)

    far_away = max(
        reachable(witch, "Notable"), key=lambda node: (node["pathDist"], node["id"])
    )
    with pytest.raises(EngineCommandError) as raised:
        witch.set_tree(tree + [far_away["id"]])
    assert raised.value.code == "invalid_tree"
    assert allocated_ids(witch) == tree
    witch.set_tree(tree)
    assert allocated_ids(witch) == tree


def test_what_if_on_a_cluster_passive_matches_allocating_it(witch: Engine) -> None:
    socket_large_cluster(witch)
    notable = max(
        (node for node in cluster_passives(witch) if node["type"] == "Notable"),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    assert notable["pathDist"] >= 2
    answer = witch.what_if(
        [{"addNodes": [notable["id"]], "includePath": True}], stats=COMPARED_STATS
    )
    predicted = answer["results"][0]["stats"]
    assert predicted["CombinedDPS"] > answer["base"]["stats"]["CombinedDPS"]
    witch.allocate(notable["id"])
    assert witch.evaluate(COMPARED_STATS)["stats"] == predicted


def test_what_if_refuses_jewels_that_change_the_tree(witch: Engine) -> None:
    plain = f"Jewel {sockets(witch, 'none')[0]['id']}"
    large = f"Jewel {sockets(witch, 'Large')[0]['id']}"
    witch.allocate(sockets(witch, "none")[0]["id"])
    for item in (
        {"slot": large, "raw": LARGE_CLUSTER},
        {"slot": plain, "unique": "Lethal Pride"},
        {"slot": plain, "unique": "Intuitive Leap"},
    ):
        with pytest.raises(EngineCommandError) as raised:
            witch.what_if([{"item": item}])
        assert raised.value.code == "unsupported_what_if", item

    # Replacing such a jewel changes the tree just the same.
    witch.equip(plain, unique="Lethal Pride")
    with pytest.raises(EngineCommandError) as raised:
        witch.what_if([{"item": {"slot": plain, "raw": RARE_JEWEL}}])
    assert raised.value.code == "unsupported_what_if"
    assert "Lethal Pride" in raised.value.message

    # An ordinary jewel is predicted like any other item.
    witch.unequip(plain)
    predicted = witch.what_if(
        [{"item": {"slot": plain, "raw": RARE_JEWEL}}], stats=COMPARED_STATS
    )["results"][0]["stats"]
    witch.equip(plain, raw=RARE_JEWEL)
    assert witch.evaluate(COMPARED_STATS)["stats"] == predicted


def test_lines_a_timeless_jewel_adds_come_without_its_separator(
    veteran: Engine, complete_build: CompleteBuild
) -> None:
    # Lethal Pride adds strength to the small passives around it. PoB sets what a timeless jewel
    # adds apart with a line of one space, which is no stat and nothing it failed to model.
    slot = f"Jewel {complete_build.timeless_socket}"
    conquered = {node["id"]: node for node in veteran.nodes()}
    veteran.unequip(slot)
    plain = {node["id"]: node for node in veteran.nodes()}
    added = {
        node_id: [line for line in node["stats"] if line not in plain[node_id]["stats"]]
        for node_id, node in conquered.items()
        if node["type"] == "Normal" and node["stats"] != plain[node_id]["stats"]
    }
    assert len(added) > 5
    assert any("to Strength" in line for lines in added.values() for line in lines)

    for node_id, lines in added.items():
        node = conquered[node_id]
        assert lines and all(line.strip() for line in node["stats"]), node["name"]
        # The passive's own lines are still there, in front of the added ones.
        assert node["stats"][: len(plain[node_id]["stats"])] == plain[node_id]["stats"]
        if not plain[node_id]["unsupported"]:
            assert not node["unsupported"] and "unsupportedLines" not in node
