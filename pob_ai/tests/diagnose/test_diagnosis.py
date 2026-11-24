import pytest

from pob_ai.diagnose import audit_build, detect_core_locks, diagnose, probe_sensitivity
from pob_ai.engine import Engine
from pob_ai.validate import damage_stat

from .. import real_characters as ladder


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
