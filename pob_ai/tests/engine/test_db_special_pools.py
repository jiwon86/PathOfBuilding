"""Special modifier choices exported by the native PoB engines for the item DB."""

from pob_ai.engine import Engine


def test_poe1_unique_pools_follow_the_items_crafting_rules(engine: Engine) -> None:
    result = engine.call("db.export_items")
    pools = {
        row["title"]: row["specialModPools"]
        for row in result["uniques"]
        if "specialModPools" in row
    }
    assert not [
        error
        for error in result["errors"]
        if error["kind"] in {"specialModPools", "variantLines"}
    ]
    assert all("variantLines" not in row for row in result["uniques"])
    assert {
        title: [(pool["id"], pool["slotRange"]) for pool in groups]
        for title, groups in pools.items()
    } == {
        "Paradoxica": [("prefix", "1"), ("suffix", "1")],
        "Replica Paradoxica": [("prefix", "3"), ("suffix", "3")],
        "The Crimson Storm": [("suffix", "1")],
        "The Queen's Hunger": [("prefix", "1"), ("suffix", "1")],
        "Cane of Kulemak": [("prefix", "1-2"), ("suffix", "1-2")],
        "That Which Was Taken": [("modifiers", "4")],
        "Subsume the Source": [("modifiers", "4")],
    }
    for groups in pools.values():
        for pool in groups:
            options = pool["options"]
            ids = [option["id"] for option in options]
            assert ids and ids == sorted(set(ids))
            assert all(option["label"] and option["lines"] for option in options)

    # Rin's signature prefix needs the Replica's special spawn tags on the same base.
    prefixes = {o["id"]: o for o in pools["Paradoxica"][0]["options"]}
    replica = {o["id"] for o in pools["Replica Paradoxica"][0]["options"]}
    assert "JunMasterVeiledAvoidFreeze_" in replica - prefixes.keys()
    impale = prefixes["JunMasterVeiledLocalIncreasedPhysicalDamageAndImpaleCrafted"]
    assert "unveiled_mod" in impale["tags"]
    assert impale["lines"] == [
        "(120-139)% increased Physical Damage",
        "(21-25)% chance to Impale Enemies on Hit with Attacks",
    ]


def test_poe2_loreweave_keeps_multiline_options_separate_from_raw(
    poe2_engine: Engine,
) -> None:
    result = poe2_engine.call("db.export_items")
    assert not [error for error in result["errors"] if error["kind"] == "variantLines"]
    (row,) = [item for item in result["uniques"] if "variantLines" in item]
    assert row["title"] == "Loreweave"
    raw = row["item"]["raw"].splitlines()
    for label, lines in row["variantLines"].items():
        assert f"Variant: {label}" in raw
        assert len(lines) > 1
    andvarius = row["variantLines"]["Andvarius 1 Combined With Base Gold Ring"]
    assert andvarius == [
        "(56-85)% increased Rarity of Items found",
        "Your other Modifiers to Rarity of Items found do not apply",
    ]
    assert any(line.endswith(andvarius[0]) for line in raw)
    assert all(andvarius[1] not in line for line in raw)
