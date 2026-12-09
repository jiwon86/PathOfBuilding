from typing import Any

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    ClusterSearchOptions,
    Goal,
    TreeSearchOptions,
    search_clusters,
    search_tree,
)


def test_cluster_refunds_real_points_and_preserves_pins(witch: Engine) -> None:
    witch.set_level(70)
    witch.allocate(7960)
    witch.set_config({}, custom_mods="+200 to all Attributes")
    budget = witch.summary()["points"]["available"]
    path_lock = set(n["id"] for n in witch.nodes(allocated=True))
    while (left := budget - witch.summary()["points"]["used"]) > 0:
        candidates = witch.nodes(
            allocated=False, types=["Normal"], max_path_dist=min(7, left), paths=True
        )
        target = max(
            (n for n in candidates if not n.get("ascendancy") and n.get("path")),
            key=lambda n: (len(n["path"]), -n["id"]),
        )
        witch.allocate(target["id"])
    before = {n["id"] for n in witch.nodes(allocated=True)}
    goal = Goal({"CombinedDPS": 1})
    opts = ClusterSearchOptions(top_k=2, max_sockets=1, slots=frozenset({"Jewel 7960"}))
    result = search_clusters(
        witch, goal, opts, tree=TreeSearchOptions(locked=frozenset(path_lock - {7960}))
    )
    assert result.moves and result.fitness > result.fitness_before
    move = result.moves[0]
    after = {n["id"] for n in witch.nodes(allocated=True)}
    assert (
        set(move.refunded) == before - after
        and 0 < len(move.refunded) <= opts.max_refunds
    )
    assert path_lock <= after and witch.summary()["points"]["used"] <= budget
    assert (
        move.notables
        and witch.get_item(move.slot)["item"]["baseName"] == "Large Cluster Jewel"
    )
    assert witch.evaluate(goal.stats)["stats"]["CombinedDPS"] == pytest.approx(
        result.fitness
    )
    untouched = search_clusters(witch, goal, opts)
    assert not untouched.trials and not untouched.moves

    cluster_ids = {
        node["id"] for node in witch.cluster_nodes(7960) if node["allocated"]
    }
    assert cluster_ids and cluster_ids <= {
        node["id"]
        for node in witch.nodes(allocated=True, refund_metadata=True)
        if node.get("clusterSocket") == 7960
    }
    excluded = frozenset(node["id"] for node in witch.nodes(allocated=False))
    search_tree(
        witch,
        Goal({"ManaCost": 1}),
        TreeSearchOptions(refinements=0, excluded=excluded),
    )
    assert cluster_ids <= {node["id"] for node in witch.nodes(allocated=True)}


def test_relocates_a_plain_jewel_into_the_socket_on_the_notable_path(
    witch: Engine,
) -> None:
    witch.allocate(7960)
    witch.equip(
        "Jewel 7960",
        raw="Rarity: RARE\nSpark Prism\nCobalt Jewel\nImplicits: 0\n16% increased Spell Damage",
    )
    result = search_clusters(
        witch, Goal({"CombinedDPS": 1}), ClusterSearchOptions(top_k=1, max_sockets=1)
    )
    move = result.moves[0]
    assert (
        move.inner_socket
        and witch.get_item(move.inner_socket)["item"]["title"] == "Spark Prism"
    )
    assert (
        sum(
            s.get("item", {}).get("title") == "Spark Prism"
            for s in witch.item_slots()
            if s["active"]
        )
        == 1
    )


def test_no_gain_restores_original_named_tree_and_socket(witch: Engine) -> None:
    witch.load_xml(witch.save_xml(), "Named seed")
    before = witch.evaluate(["ManaCost"])
    ids = {n["id"] for n in witch.nodes(allocated=True)}
    opts = ClusterSearchOptions(top_k=1, max_sockets=1, slots=frozenset({"Jewel 7960"}))
    original: dict[str, Any] = witch.get_item("Jewel 7960")
    locked = search_clusters(
        witch,
        Goal({"ManaCost": 1}),
        opts,
        tree=TreeSearchOptions(locked_sockets=frozenset({"Jewel 7960"})),
    )
    assert locked.trials == 0
    rejected = search_clusters(witch, Goal({"ManaCost": 1}), opts)
    assert rejected.trials == 1 and not rejected.moves
    assert (
        witch.summary()["name"] == "Named seed"
        and witch.evaluate(["ManaCost"]) == before
    )
    assert {n["id"] for n in witch.nodes(allocated=True)} == ids and witch.get_item(
        "Jewel 7960"
    ) == original
