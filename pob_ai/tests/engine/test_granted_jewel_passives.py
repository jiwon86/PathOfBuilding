"""Allocation commands report the passives added or removed by an equipped jewel."""

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

from ..helpers import allocated_ids, sockets

POB2_ROOT = default_poe2_repo_root()
HAS_POB2 = (POB2_ROOT / "src" / "HeadlessWrapper.lua").is_file()


@pytest.mark.skipif(not HAS_POB2, reason="PathOfBuilding-PoE2 checkout is unavailable")
def test_voices_reports_its_granted_socket_allocations() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        socket = sockets(engine, "none")[0]["id"]
        slot = f"Jewel {socket}"
        placed = engine.equip(slot, unique="Voices", variant="4 Sinister Sockets")
        assert placed["active"] is False
        before = set(allocated_ids(engine))

        result = engine.allocate(socket)
        equipped = set(allocated_ids(engine))
        granted = {
            node["id"]
            for node in engine.nodes(allocated=True, types=["Socket"])
            if node["name"] == "Sinister Jewel Socket"
        }
        assert len(granted) == 4
        assert set(result["allocated"]) == equipped - before
        assert set(result["deallocated"]) == before - equipped

        engine.load_xml(engine.save_xml())
        assert set(allocated_ids(engine)) == equipped
        result = engine.deallocate(socket)
        after = set(allocated_ids(engine))
        assert set(result["deallocated"]) == equipped - after
        assert granted.isdisjoint(after)


@pytest.mark.skipif(not HAS_POB2, reason="PathOfBuilding-PoE2 checkout is unavailable")
@pytest.mark.parametrize(
    ("jewel", "variant", "passive", "stat"),
    [
        ("From Nothing", "Blood Magic", "Flamekeeper", "CombinedDPS"),
        ("Split Personality", "Warrior", "Armour", "Armour"),
    ],
)
def test_what_if_refuses_to_keep_passives_a_replaced_jewel_would_refund(
    jewel: str, variant: str, passive: str, stat: str
) -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.set_skills([{"gems": [{"name": "Fireball", "level": 19}]}])
        socket = sockets(engine, "none")[0]["id"]
        engine.allocate(socket)
        slot = f"Jewel {socket}"
        add = {"item": {"slot": slot, "unique": jewel, "variant": variant}}
        remove = {"item": {"slot": slot, "remove": True}}
        base = engine.evaluate([stat])["stats"]

        predicted = engine.what_if([add], [stat])["results"][0]["stats"]
        old_distances = {
            node["id"]: node.get("pathDist", 0)
            for node in engine.nodes(allocated=False)
        }
        engine.equip(slot, unique=jewel, variant=variant)
        assert engine.evaluate([stat])["stats"] == predicted == base
        assert engine.what_if([remove], [stat])["results"][0]["stats"] == base

        provided = next(
            node
            for node in engine.nodes(allocated=False, max_path_dist=1)
            if node["name"] == passive and old_distances.get(node["id"], 0) > 1
        )
        assert engine.allocate(provided["id"])["allocated"] == [provided["id"]]
        with_passive = engine.evaluate([stat])["stats"]
        assert with_passive[stat] > base[stat]

        with pytest.raises(EngineCommandError) as raised:
            engine.what_if([remove], [stat])
        assert raised.value.code == "unsupported_what_if"
        assert engine.evaluate([stat])["stats"] == with_passive
        assert engine.what_if([add], [stat])["results"][0]["stats"] == with_passive
        refund = {"removeNodes": [provided["id"]], **remove}
        assert engine.what_if([refund], [stat])["results"][0]["stats"] == base

        assert provided["id"] in engine.unequip(slot)["deallocated"]
        assert engine.evaluate([stat])["stats"] == base
