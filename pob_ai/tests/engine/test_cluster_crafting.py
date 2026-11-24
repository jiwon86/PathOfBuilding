from collections import Counter
from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError


def test_native_cluster_catalogue_and_equipped_subgraph(witch: Engine) -> None:
    options = [
        witch.cluster_options(f"{size} Cluster Jewel")
        for size in ("Large", "Medium", "Small")
    ]
    assert [o["minNodes"] for o in options] == [8, 4, 2]
    lightning = next(
        s for s in options[0]["skills"] if s["id"] == "affliction_lightning_damage"
    )
    names = {"Overshock", "Paralysis", "Doryani's Lesson"}
    mods = [n for n in lightning["notables"] if n["name"] in names]
    assert len(mods) == 3 and all(not m["unsupported"] for m in mods)
    craft: dict[str, Any] = {
        "base": options[0]["base"],
        "itemLevel": 84,
        "cluster": {"skill": lightning["id"], "nodes": 8},
        "prefixes": [{"mod": n["id"]} for n in mods if n["type"] == "Prefix"],
        "suffixes": [{"mod": n["id"]} for n in mods if n["type"] == "Suffix"],
    }
    socket = next(
        n
        for n in witch.nodes(types=["Socket"])
        if n.get("clusterJewelSize") == "Large" and "pathDist" in n
    )
    witch.allocate(socket["id"])
    slot = f"Jewel {socket['id']}"
    with pytest.raises(EngineCommandError, match="passive count"):
        witch.equip(
            slot, craft={**craft, "cluster": {"skill": lightning["id"], "nodes": 7}}
        )
    witch.equip(slot, craft=craft)
    graph = witch.cluster_nodes(socket["id"])
    assert Counter(n["type"] for n in graph) == {"Normal": 3, "Notable": 3, "Socket": 2}
    assert {n["name"] for n in graph if n["type"] == "Notable"} == names
    selected = next(n for n in graph if n["name"] == "Overshock")
    assert len(witch.allocate(selected["id"])["allocated"]) == selected["pathDist"]
    code = witch.export_code()
    witch.import_code(code)
    assert any(
        n["allocated"] and n["name"] == "Overshock"
        for n in witch.cluster_nodes(socket["id"])
    )
