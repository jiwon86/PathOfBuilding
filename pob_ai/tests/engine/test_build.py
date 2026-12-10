"""build.*: creating, loading, saving and sharing builds; class and level."""

from __future__ import annotations

import base64
import re
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import pytest

from pob_ai.engine import Engine, EngineCommandError

from ..helpers import RARE_JEWEL, allocated_ids, nearest

KEY_STATS = [
    "Life",
    "Mana",
    "EnergyShield",
    "Str",
    "Dex",
    "Int",
    "CombinedDPS",
    "TotalEHP",
    "FireResist",
]


def reference_build(repo_root: Path, name: str) -> tuple[str, dict[str, float]]:
    """A build from PoB's own test fixtures with the stat values PoB stored next to it."""
    folder = repo_root / "spec" / "TestBuilds" / "3.13"
    xml = (folder / f"{name}.xml").read_text(encoding="utf-8")
    stored = (folder / f"{name}.lua").read_text(encoding="utf-8").rsplit("]],", 1)[1]
    values = {
        key: float(value)
        for key, value in re.findall(r'\["(\w+)"\] = (-?[\d.]+),', stored)
    }
    return xml, values


def test_new_build_starts_empty(engine: Engine) -> None:
    summary = engine.summary()
    assert summary["className"] == "Scion"
    assert summary["ascendClassName"] == "None"
    assert summary["level"] == 1
    assert summary["treeVersion"] == engine.info["latestTreeVersion"]
    assert summary["points"]["used"] == 0
    assert summary["socketGroupCount"] == 0


def test_class_and_ascendancy_are_set_by_name(engine: Engine) -> None:
    listed = engine.classes()
    witch = next(entry for entry in listed["classes"] if entry["name"] == "Witch")
    assert "Elementalist" in [
        ascendancy["name"] for ascendancy in witch["ascendancies"]
    ]

    summary = engine.set_class("Witch", "Elementalist")
    assert (summary["className"], summary["ascendClassName"]) == (
        "Witch",
        "Elementalist",
    )
    # Leaving the ascendancy out selects none.
    assert engine.set_class("Witch")["ascendClassName"] == "None"


def test_unknown_class_names_are_rejected_without_changing_the_build(
    engine: Engine,
) -> None:
    engine.set_class("Witch", "Elementalist")
    with pytest.raises(EngineCommandError) as raised:
        engine.set_class("Wizard")
    assert raised.value.code == "invalid_argument"
    assert "Witch" in raised.value.message
    with pytest.raises(EngineCommandError) as raised:
        engine.set_class("Witch", "Juggernaut")
    assert raised.value.code == "invalid_argument"
    summary = engine.summary()
    assert (summary["className"], summary["ascendClassName"]) == (
        "Witch",
        "Elementalist",
    )


def test_class_change_can_connect_the_existing_passives_and_jewel(
    witch: Engine,
) -> None:
    socket = nearest(witch, "Socket")["id"]
    witch.allocate(socket)
    slot = f"Jewel {socket}"
    witch.equip(slot, raw=RARE_JEWEL)
    before = set(allocated_ids(witch))
    budget = witch.set_level(len(before) + 1)["points"]["available"]
    assert len(before) <= budget
    xml = witch.save_xml()

    witch.set_class("Shadow", "Trickster")
    assert not witch.get_item(slot)["active"]
    assert not before.intersection(allocated_ids(witch))

    witch.load_xml(xml)
    changed = witch.set_class("Shadow", "Trickster", connect=True)
    after = set(allocated_ids(witch))
    assert before < after
    assert changed["connected"] == sorted(after - before)
    assert changed["deallocated"] == []
    assert (
        changed["points"]["used"]
        == len(after)
        > budget
        == changed["points"]["available"]
    )
    assert witch.get_item(slot)["active"]
    assert witch.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Arc"
    # The return trip already has a path to the Witch start.
    assert witch.set_class("Witch", connect=True)["connected"] == []


@pytest.mark.parametrize(
    ("group_index", "initial_skill", "changed_skill"),
    [(2, "Arc", None), (1, "Primal Aegis", {"before": "Primal Aegis", "after": "Arc"})],
)
def test_class_change_tracks_the_selected_skill_when_a_granted_group_goes(
    witch: Engine,
    group_index: int,
    initial_skill: str,
    changed_skill: dict[str, str] | None,
) -> None:
    witch.set_skills(
        [
            {"gems": [{"name": "Spark"}, {"name": "Arc"}], "mainActiveSkill": 2},
            {"gems": [{"name": "Fireball"}]},
        ]
    )
    aegis = next(
        n for n in witch.nodes(types=["Notable"]) if n["name"] == "Bastion of Elements"
    )
    witch.allocate(aegis["id"])
    # A saved PoB build may put a passive-granted skill ahead of the selected group.
    root = ET.fromstring(witch.save_xml())
    skill_set = root.find("./Skills/SkillSet")
    build = root.find("Build")
    assert skill_set is not None and build is not None
    granted = next(group for group in skill_set if group.get("source"))
    skill_set.remove(granted)
    skill_set.insert(0, granted)
    build.set("mainSocketGroup", str(group_index))
    witch.load_xml(ET.tostring(root, encoding="unicode"))
    assert witch.evaluate(["CombinedDPS"])["mainSkill"]["name"] == initial_skill
    ascendancy_nodes = allocated_ids(witch)

    changed = witch.set_class("Scion", "Reliquarian", connect=True)
    assert witch.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Arc"
    assert changed["mainSocketGroup"] == 1
    assert changed.get("mainSkillChanged") == changed_skill
    assert changed["connected"] == []  # Only ascendancy points were allocated.
    assert changed["deallocated"] == ascendancy_nodes
    witch.import_code(witch.export_code())
    assert witch.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Arc"


def test_level_changes_the_character(engine: Engine) -> None:
    life_at_one = engine.evaluate(["Life"])["stats"]["Life"]
    summary = engine.set_level(90)
    assert summary["level"] == 90
    assert summary["levelAutoMode"] is False
    assert engine.evaluate(["Life"])["stats"]["Life"] > life_at_one
    for level in (0, 101, 50.5):
        with pytest.raises(EngineCommandError) as raised:
            engine.set_level(level)  # type: ignore[arg-type]
        assert raised.value.code == "invalid_argument"
    assert engine.summary()["level"] == 90


def test_reference_build_reproduces_the_values_pob_stored(
    engine: Engine, repo_root: Path
) -> None:
    # These values do not depend on skill balance, which has moved on since the fixture was generated.
    xml, stored = reference_build(repo_root, "OccVortex")
    summary = engine.load_xml(xml, "OccVortex")
    assert (summary["className"], summary["ascendClassName"], summary["level"]) == (
        "Witch",
        "Occultist",
        99,
    )
    stats = engine.evaluate(["Life", "Str", "Dex", "Int"])["stats"]
    assert stats == {name: stored[name] for name in ("Life", "Str", "Dex", "Int")}


@pytest.mark.parametrize(
    "name",
    [
        "Dual Savior",
        "Dual Wield Cospris CoC",
        "Generals Perforate Zerker",
        "Mirage Archer Toxic Rain",
        "OccVortex",
    ],
)
def test_saving_and_reloading_preserves_the_calculation(
    engine: Engine, repo_root: Path, name: str
) -> None:
    xml, _ = reference_build(repo_root, name)
    engine.load_xml(xml)
    before = engine.evaluate(KEY_STATS)["stats"]
    assert before["Life"] > 0 and before["CombinedDPS"] > 0

    saved = engine.save_xml()
    engine.new_build()
    engine.load_xml(saved)
    assert engine.evaluate(KEY_STATS)["stats"] == before

    code = engine.export_code()
    engine.new_build()
    engine.import_code(code)
    assert engine.evaluate(KEY_STATS)["stats"] == before


def test_text_outside_ascii_survives_the_protocol(engine: Engine) -> None:
    assert engine.new_build("테스트 빌드 ✓")["name"] == "테스트 빌드 ✓"
    assert (
        "테스트 빌드" not in engine.save_xml()
    )  # the name belongs to the file, not to the XML
    engine.set_config(custom_mods="+100 to maximum Life")
    assert engine.get_config()["customMods"] == "+100 to maximum Life"


def test_share_code_matches_what_pob_itself_reads_and_writes(witch: Engine) -> None:
    code = witch.export_code()
    xml = witch.save_xml()
    # PoB codes are URL-safe base64 of the zlib-compressed XML.
    assert zlib.decompress(base64.urlsafe_b64decode(code)).decode("utf-8") == xml

    before = witch.evaluate(KEY_STATS)["stats"]
    foreign_code = base64.urlsafe_b64encode(
        zlib.compress(xml.encode("utf-8"), 6)
    ).decode("ascii")
    assert foreign_code != code
    witch.new_build()
    summary = witch.import_code(foreign_code)
    assert (summary["className"], summary["ascendClassName"], summary["level"]) == (
        "Witch",
        "Elementalist",
        90,
    )
    assert witch.evaluate(KEY_STATS)["stats"] == before


def test_broken_share_code_is_rejected(witch: Engine) -> None:
    with pytest.raises(EngineCommandError) as raised:
        witch.import_code("this-is-not-a-build-code")
    assert raised.value.code == "invalid_argument"
    # The failed import did not touch the build that was loaded.
    assert witch.summary()["className"] == "Witch"


def test_unreadable_xml_fails_and_leaves_no_half_loaded_build(witch: Engine) -> None:
    with pytest.raises(EngineCommandError) as raised:
        witch.load_xml("<PathOfBuilding><Build")
    assert raised.value.code == "build_load_failed"
    with pytest.raises(EngineCommandError) as raised:
        witch.summary()
    assert raised.value.code == "no_build"
    assert witch.new_build()["className"] == "Scion"


def test_xml_that_is_not_a_build_fails(engine: Engine) -> None:
    with pytest.raises(EngineCommandError) as raised:
        engine.load_xml("<Something/>")
    assert raised.value.code == "build_load_failed"
    assert "PathOfBuilding" in raised.value.message
    assert engine.new_build()["level"] == 1


def test_pre_3_0_build_is_refused_with_the_reason(engine: Engine) -> None:
    legacy = '<PathOfBuilding><Build level="80" targetVersion="2_6" className="Witch" ascendClassName="None"/></PathOfBuilding>'
    with pytest.raises(EngineCommandError) as raised:
        engine.load_xml(legacy)
    assert raised.value.code == "build_load_failed"
    assert "game version 2_6" in raised.value.message
    assert "converting it in the Path of Building app" in raised.value.message
    assert engine.new_build()["className"] == "Scion"
