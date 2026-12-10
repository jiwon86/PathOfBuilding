import pytest

from pob_ai.diagnose import audit_build, detect_core_locks, diagnose, probe_sensitivity
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.validate import damage_stat

from .. import real_characters as ladder


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_surrounded_threshold_locks_its_equipped_source_only_when_used() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Warrior", "Titan")
        engine.set_level(90)
        engine.equip(
            "Helmet",
            raw="Rarity: Rare\nTest Hood\nViper Cap\n--------\n"
            "Require 3 fewer enemies to be Surrounded",
        )
        assert "Helmet" not in {s["slot"] for s in detect_core_locks(engine)["slots"]}
        engine.allocate(17825)  # Tactical Retreat uses Surrounded for movement speed.
        for forced in (False, True):
            engine.set_config({"conditionSurrounded": forced})
            xml = engine.save_xml()
            slots = {s["slot"]: s for s in detect_core_locks(engine)["slots"]}
            assert "2 to 5" in " ".join(slots["Helmet"]["reasons"])
            assert engine.save_xml() == xml


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_core_lock_applies_only_to_the_allocated_ascendancy_notable() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress", "Stormweaver")
        engine.set_level(94)
        notable = next(
            node
            for node in engine.nodes(ascendancy="Stormweaver", types=["Notable"])
            if node["name"] == "Strike Twice"
        )
        assert notable["id"] not in {
            lock["id"] for lock in detect_core_locks(engine)["passives"]
        }

        path = engine.allocate(notable["id"])["allocated"]
        locks = {lock["id"]: lock for lock in detect_core_locks(engine)["passives"]}
        assert locks[notable["id"]]["reason"] == "Allocated ascendancy notable."
        assert not any(node in locks for node in path if node != notable["id"])


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_a_slot_is_compared_with_its_own_base_among_bases_sharing_its_name() -> None:
    """PoB2 lets three Two-Stone Rings share their name; the audit makes the one worn, plain."""
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_level(90)
        worn = next(
            base
            for base in engine.item_bases("Ring 1")
            if base["baseName"] == "Two-Stone Ring"
            and "Cold and Lightning" in base["name"]
        )
        engine.equip("Ring 1", craft={"base": worn["name"]})
        ring = next(
            row for row in audit_build(engine)["slot_audit"] if row["slot"] == "Ring 1"
        )
        assert ring["status"] == "measured"
        assert ring["ehp_loss"] == 0


def test_sensitivity_matches_a_real_modifier_on_the_archer(engine: Engine) -> None:
    engine.import_code(ladder.code(ladder.LIGHTNING_ARROW[0]))
    before = engine.evaluate(["CombinedDPS", "TotalEHP", "PhysicalMaximumHitTaken"])[
        "stats"
    ]
    report = probe_sensitivity(engine)
    assert report["damage_stat"] == damage_stat(before)
    assert engine.evaluate(list(before))["stats"] == before
    probe = next(p for p in report["probes"] if p["line"] == "20% more Damage")
    engine.set_config(custom_mods="20% more Damage")
    after = engine.evaluate(list(before))["stats"]
    assert probe["damage_gain"] == pytest.approx(
        after["CombinedDPS"] / before["CombinedDPS"] - 1
    )
    assert probe["damage_gain"] > 0
    gains = {r["line"]: r["damage_gain"] for r in report["probes"]}
    assert [gains[line] for line in report["offence"]] == sorted(
        gains.values(), reverse=True
    )
    life = next(p for p in report["probes"] if p["line"] == "+500 to maximum Life")
    assert life["ehp_gain"] > 0 and life["phys_max_hit_gain"] > 0
    assert report["sustain"][0] == "Regenerate 50 Mana per second"


def test_spectres_without_a_selected_monster_have_no_invented_damage_gain(
    engine: Engine,
) -> None:
    engine.import_code(ladder.code(ladder.SPECTRES))
    report = diagnose(engine)
    probes = report["sensitivity"]["probes"]
    assert any(p["line"].startswith("Minions") for p in probes)
    assert all(p["damage_gain"] is None for p in probes)
    assert not report["sensitivity"]["offence"]
    belt = next(s for s in report["core_locks"]["slots"] if s["slot"] == "Belt")
    assert any("flask" in reason.lower() for reason in belt["reasons"])
    slots = report["slot_audit"]
    assert any(s["slot"] == "Flask 1" and s["status"] == "unsupported" for s in slots)
    assert any(
        p["name"] == "Chaos Inoculation" for p in report["core_locks"]["passives"]
    )
    engine.equip("Belt", unique="Umbilicus Immortalis")
    redirected = next(
        s for s in detect_core_locks(engine)["slots"] if s["slot"] == "Belt"
    )
    assert any(
        "zombies and spectres" in reason.lower() for reason in redirected["reasons"]
    )


def test_audit_measures_the_equipped_item_and_a_whole_cheap_branch(
    engine: Engine,
) -> None:
    engine.import_code(ladder.code(ladder.RIGHTEOUS_FIRE))
    before = engine.evaluate(["CombinedDPS", "TotalEHP"])["stats"]
    report = diagnose(engine)
    assert engine.evaluate(list(before))["stats"] == before
    locks = {s["slot"]: s for s in report["core_locks"]["slots"]}
    assert any("Approaching Flames" in reason for reason in locks["Boots"]["reasons"])
    assert "Weapon 1" in locks
    branch = report["branch_audit"]["weakest"][0]
    assert 1 <= branch["points"] <= 8
    assert report["branch_audit"]["partial_count"] > 0
    assert all(b["unmodelled"] for b in report["branch_audit"]["partial"])
    assert all("unmodelled" not in b for b in report["branch_audit"]["weakest"])
    after = engine.what_if(
        [{"removeNodes": [branch["root"]], "includeDependents": True}],
        stats=list(before),
    )
    loss = (
        1
        - after["results"][0]["stats"]["CombinedDPS"]
        / after["base"]["stats"]["CombinedDPS"]
    )
    assert branch["damage_loss_per_point"] == pytest.approx(loss / branch["points"])
    weapon = next(s for s in report["slot_audit"] if s["slot"] == "Weapon 1")
    engine.equip("Weapon 1", craft={"base": weapon["base"]})
    changed = engine.evaluate(list(before))["stats"]
    assert weapon["damage_loss"] == pytest.approx(
        1 - changed["CombinedDPS"] / before["CombinedDPS"]
    )
    assert weapon["damage_loss"] >= 0.25


def test_tree_jewels_and_disabled_delivery_links_are_handled_at_their_source(
    engine: Engine,
) -> None:
    engine.import_code(ladder.code(ladder.LIGHTNING_ARROW[0]))
    sockets = {
        s["nodeId"]
        for s in engine.item_slots()
        if s["active"] and s.get("item", {}).get("changesPassiveTree")
    }
    locks = detect_core_locks(engine)
    assert sockets and sockets <= {p["id"] for p in locks["passives"]}
    mastery = next(
        node
        for node in engine.nodes(allocated=True, types=["Mastery"])
        if node["name"] == "Leech Mastery"
    )
    assert any(
        row["id"] == mastery["id"] and "selected effect" in row["reason"]
        for row in locks["passives"]
    )
    audit = audit_build(engine, branch_limit=2)
    indexed = {row["slot"]: row for row in audit["slot_audit"]}
    assert indexed["Ring 1"]["status"] == "partial" and indexed["Ring 1"]["unmodelled"]
    assert {"LightningResist", "Int"} <= {v["stat"] for v in indexed["Boots"]["breaks"]}
    assert "ManaUnreserved" in {v["stat"] for v in indexed["Helmet"]["breaks"]}
    assert all(
        sockets.isdisjoint(b["nodes"]) and b["points"] <= 2
        for b in audit["branch_audit"]["weakest"]
    )
    engine.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [
                    {"name": "Arc"},
                    {"name": "Spell Totem"},
                    {"name": "Trap", "enabled": False},
                ],
            }
        ]
    )
    assert [g["name"] for g in detect_core_locks(engine)["gems"]] == ["Spell Totem"]


@pytest.mark.parametrize(
    ("full", "metric"), [(False, "Minion.CombinedDPS"), (True, "FullDPS")]
)
def test_minion_probes_follow_the_selected_pob_damage_counter(
    engine: Engine, full: bool, metric: str
) -> None:
    engine.import_code(ladder.code(ladder.SPECTRES))
    engine.set_skills(
        [
            {
                "slot": "Body Armour",
                "includeInFullDPS": full,
                "gems": [{"name": "Raise Zombie", "level": 20}],
            }
        ]
    )
    report = probe_sensitivity(engine)
    assert report["damage_stat"] == metric and report["baseline"][metric] > 0
    gains = {p["line"]: p["damage_gain"] for p in report["probes"]}
    assert gains["Minions deal 100% increased Damage"] > 0
    assert gains["100% increased Damage"] == pytest.approx(0)
