"""Ordered passive clicks against the two native PoB engines."""

from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

from .helpers import nearest, sockets

_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file(),
    reason="requires the PoE2 checkout",
)


def _state(engine: Engine) -> dict[str, Any]:
    return {
        "summary": engine.summary(),
        "nodes": {
            node["id"]: (
                node["name"],
                node.get("allocMode"),
                node.get("selectedEffect"),
            )
            for node in engine.nodes(allocated=True)
        },
        "gear": {
            slot["name"]: (slot.get("allocated"), slot.get("item"))
            for slot in engine.item_slots()
            if slot.get("item")
        },
        "stats": engine.evaluate(["Life", "CombinedDPS", "Str", "Dex", "Int"])["stats"],
    }


def _compare_clicks(engine: Engine, ops: list[dict[str, Any]]) -> dict[str, Any]:
    xml, name = engine.save_xml(), engine.summary()["name"]
    before = set(_state(engine)["nodes"])
    for op in ops:
        if op["action"] == "deallocate":
            engine.deallocate(op["nodeId"])
        else:
            engine.allocate(
                op["nodeId"],
                op.get("masteryEffect"),
                attribute=op.get("attribute"),
                attribute_index=op.get("attributeIndex"),
                weapon_set=op.get("weaponSet"),
            )
    single = _state(engine)
    engine.load_xml(xml, name)
    revision = engine.revision
    delta = engine.apply_tree_batch(ops)
    assert engine.revision == revision + 1
    assert _state(engine) == single
    assert set(delta["allocated"]) == set(single["nodes"]) - before
    assert set(delta["deallocated"]) == before - set(single["nodes"])
    assert delta["points"] == single["summary"]["points"]
    return single


def test_batch_preserves_intermediate_paths_and_mastery_changes(witch: Engine) -> None:
    leaf = nearest(witch, "Normal", min_dist=4)["id"]
    state = _compare_clicks(
        witch,
        [
            {"action": "allocate", "nodeId": leaf},
            {"action": "deallocate", "nodeId": leaf},
        ],
    )
    assert leaf not in state["nodes"] and state["summary"]["points"]["used"] >= 3
    mastery = nearest(witch, "Mastery")
    effects = [effect["id"] for effect in mastery["effects"][:2]]
    assert len(effects) == 2
    state = _compare_clicks(
        witch,
        [
            {"action": "allocate", "nodeId": mastery["id"], "masteryEffect": effect}
            for effect in effects
        ],
    )
    assert state["nodes"][mastery["id"]][2] == effects[1]


def _next_attribute(engine: Engine) -> int:
    node = min(
        (
            n
            for n in engine.nodes(allocated=False)
            if n.get("isAttribute") and n.get("pathDist")
        ),
        key=lambda n: (n["pathDist"], n["id"]),
    )
    return int(node["id"])


@_POE2
def test_batch_attribute_weapon_set_and_rollback_brush(poe2_engine: Engine) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress")
    engine.set_level(60)
    engine.set_skills([{"gems": [{"name": "Spark", "level": 10}]}])
    node = _next_attribute(engine)
    state = _compare_clicks(
        engine,
        [
            {"action": "allocate", "nodeId": node, "attribute": "Dex", "weaponSet": 1},
            {"action": "allocate", "nodeId": node, "attribute": "Int", "weaponSet": 0},
            {"action": "allocate", "nodeId": node, "weaponSet": 2},
        ],
    )
    assert state["nodes"][node][:2] == ("Intelligence", 2)
    assert state["stats"]["CombinedDPS"] > 0
    start = engine.nodes(allocated=True, types=["ClassStart"])[0]["id"]
    revision = engine.revision
    with pytest.raises(EngineCommandError) as error:
        engine.apply_tree_batch(
            [
                {
                    "action": "allocate",
                    "nodeId": node,
                    "attribute": "Str",
                    "weaponSet": 0,
                },
                {"action": "deallocate", "nodeId": start},
            ]
        )
    assert error.value.details == {
        "opIndex": 1,
        "action": "deallocate",
        "nodeId": start,
    }
    assert error.value.code == "invalid_argument" and engine.revision == revision
    assert _state(engine) == state
    other = _next_attribute(engine)
    engine.allocate(other)
    assert _state(engine)["nodes"][other][0] == "Intelligence"


@_POE2
@pytest.mark.parametrize("jewel", ["Voices", "Megalomaniac"])
def test_batch_recalculates_granted_passives_between_clicks(
    poe2_engine: Engine, jewel: str
) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress")
    engine.set_level(60)
    socket = sockets(engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    engine.allocate(socket)
    jewel_state = engine.equip(
        slot, unique=jewel, variant="2 Sinister Sockets" if jewel == "Voices" else None
    )
    granted = set(jewel_state["item"]["grantedNodeIds"])
    assert granted
    state = _compare_clicks(
        engine,
        [
            {"action": "deallocate", "nodeId": socket},
            {"action": "allocate", "nodeId": socket},
        ],
    )
    assert set(engine.get_item(slot)["item"]["grantedNodeIds"]) == granted
    if jewel == "Voices":
        assert granted.issubset(state["nodes"])
    else:
        # PoB applies these notable stats through item mods. It does not purchase tree nodes.
        assert granted.isdisjoint(state["nodes"])
    missing = min(granted)
    with pytest.raises(EngineCommandError, match="not allocated") as error:
        engine.apply_tree_batch(
            [
                {"action": "deallocate", "nodeId": socket},
                {"action": "deallocate", "nodeId": missing},
            ]
        )
    assert error.value.details == {
        "opIndex": 1,
        "action": "deallocate",
        "nodeId": missing,
    }
    assert _state(engine) == state


@_POE2
def test_batch_restores_displaced_weapon_and_keeps_real_displacements(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Warrior")
    engine.set_level(90)
    node = next(
        n["id"]
        for n in engine.nodes(types=["Keystone"])
        if n["name"] == "Giant's Blood"
    )
    engine.allocate(node)
    for slot in ("Weapon 1", "Weapon 2"):
        engine.equip(
            slot, craft={"base": "Zealot Greathammer", "prefixes": [], "suffixes": []}
        )
    before = _state(engine)
    remove = {"action": "deallocate", "nodeId": node}
    with pytest.raises(EngineCommandError) as error:
        engine.apply_tree_batch([remove, remove])
    assert error.value.details["opIndex"] == 1 and _state(engine) == before
    xml, name = engine.save_xml(), engine.summary()["name"]
    engine.deallocate(node)
    engine.allocate(node)
    sequential = _state(engine)
    assert "Weapon 2" not in sequential["gear"]
    engine.load_xml(xml, name)
    changed = engine.apply_tree_batch([remove, {"action": "allocate", "nodeId": node}])
    assert changed["displaced"] == ["Weapon 2"] and _state(engine) == sequential


def test_batch_ascendancy_cap_includes_earlier_clicks(engine: Engine) -> None:
    engine.set_class("Witch", "Elementalist")
    for _ in range(6):
        paid = next(
            n
            for n in engine.nodes(allocated=False, ascendancy="Elementalist")
            if n.get("cost", {}).get("ascendancy") == 1
        )
        engine.allocate(paid["id"])
    xml, name = engine.save_xml(), engine.summary()["name"]
    seventh = next(
        n
        for n in engine.nodes(allocated=False, ascendancy="Elementalist")
        if n.get("cost", {}).get("ascendancy") == 1
    )["id"]
    engine.allocate(seventh)
    over_cap = next(
        n
        for n in engine.nodes(allocated=False, ascendancy="Elementalist")
        if n.get("cost", {}).get("ascendancy") == 2
    )["id"]
    engine.load_xml(xml, name)
    before = _state(engine)
    with pytest.raises(EngineCommandError, match=r"exceeding limit \(7/8\)") as error:
        engine.apply_tree_batch(
            [{"action": "allocate", "nodeId": n} for n in (seventh, over_cap)]
        )
    assert error.value.details == {
        "opIndex": 1,
        "action": "allocate",
        "nodeId": over_cap,
    }
    assert _state(engine) == before


def test_batch_switches_poe2_variant_and_refunds_dependent(poe2_engine: Engine) -> None:
    poe2_engine.set_class("Duelist", "Master at Arms")
    poe2_engine.set_level(90)
    applied = poe2_engine.apply_tree_batch(
        [
            {"action": "allocate", "nodeId": 635, "variantEffect": 20051},
            {"action": "allocate", "nodeId": 2349},
            {"action": "allocate", "nodeId": 635, "variantEffect": 19007},
        ]
    )
    assert 635 in set(applied["allocated"])
    allocated_nodes = {n["id"]: n for n in poe2_engine.nodes(allocated=True)}
    assert 635 in allocated_nodes and 2349 not in allocated_nodes
    node635 = allocated_nodes[635]
    assert node635["variantEffect"] == 19007 and node635["name"] == "Redblade"
