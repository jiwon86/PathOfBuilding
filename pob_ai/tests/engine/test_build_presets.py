"""build.presets and build.select_preset: PoB's loadouts and the tree, skill, item and config sets.

The subject is a character levelling through three stages, a Witch in PoE1 and a Sorceress in PoE2.
Each stage is saved as a loadout the way PoB makes one: its tree spec, skill set, item set and config
set carry the same title. Later stages have more passives, more skill groups, more items and more
settings, and the character level is automatic, so it follows each tree's points.
"""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.games import GameId

from ..helpers import allocated_ids, assert_same_character, character_state

# The middle stage's title carries colour codes, as a title typed into PoB can.
TITLES = ("Act.1 1-5", "^xE05030Act.4^7 33-38", "Interlude 51-58")
NAMES = ("Act.1 1-5", "Act.4 33-38", "Interlude 51-58")
POINTS = (5, 25, 40)
SKILLS = ("Spark", "Arc", "Spark")
ACTIVE = (
    "activeTreeSpecId",
    "activeSkillSetId",
    "activeItemSetId",
    "activeConfigSetId",
)
SETS = (
    ("Tree", "Spec", "activeSpec"),
    ("Skills", "SkillSet", "activeSkillSet"),
    ("Items", "ItemSet", "activeItemSet"),
    ("Config", "ConfigSet", "activeConfigSet"),
)
CHARACTER = {
    "poe1": ("Witch", "Elementalist", "Driftwood Wand", "Iron Hat"),
    "poe2": ("Sorceress", "Stormweaver", "Withered Wand", "Twig Circlet"),
}

_stages: dict[str, tuple[str, ...]] = {}


def _child(element: ET.Element, path: str) -> ET.Element:
    found = element.find(path)
    assert found is not None, path
    return found


def _grow(engine: Engine, points: int) -> None:
    """Allocate the lowest-numbered passive next to the tree until the tree uses ``points``."""
    while engine.summary()["points"]["used"] < points:
        node = min(
            (
                node
                for node in engine.nodes(allocated=False, max_path_dist=1)
                if "ascendancy" not in node
                and node["type"] in ("Normal", "Notable")
                and not node.get("isAttribute")
            ),
            key=lambda node: node["id"],
        )
        engine.allocate(node["id"])


def _level_up(engine: Engine) -> tuple[str, ...]:
    """The build as saved at the end of each stage."""
    class_name, ascendancy, weapon, helmet = CHARACTER[engine.game]
    engine.set_class(class_name, ascendancy)
    engine.equip("Weapon 1", raw=f"Rarity: NORMAL\n{weapon}")
    saved = []
    for stage, points in enumerate(POINTS):
        _grow(engine, points)
        engine.set_skills([{"gems": [{"name": name}]} for name in SKILLS[: stage + 1]])
        if stage == 1:
            engine.equip("Helmet", raw=f"Rarity: NORMAL\n{helmet}")
            engine.set_config({"conditionEnemyShocked": True})
        if stage == 2:
            engine.equip("Ring 1", raw="Rarity: NORMAL\nIron Ring")
            engine.set_config(custom_mods="+60 to maximum Life")
        saved.append(engine.save_xml())
    return tuple(saved)


def combine(saves: Sequence[str], titles: Sequence[str], active: int) -> str:
    """One build holding each save as a loadout titled as given, with loadout ``active`` (from 1) in
    use. The saves come from one build in turn, so the last one's item list holds every item."""
    documents = [ET.fromstring(xml) for xml in saves]
    root = documents[-1]
    for section, element, attribute in SETS:
        entries = [_child(document, f"{section}/{element}") for document in documents]
        parent = _child(root, section)
        for child in parent.findall(element):
            parent.remove(child)
        for index, (entry, title) in enumerate(zip(entries, titles), start=1):
            entry.set("title", title)
            if element != "Spec":
                entry.set("id", str(index))
            parent.append(entry)
        parent.set(attribute, str(active))
    assert _child(root, "Build").get("characterLevelAutoMode") == "true"
    return ET.tostring(root, encoding="unicode")


@dataclass(frozen=True)
class Leveling:
    engine: Engine
    stages: tuple[str, ...]

    def xml(self, active: int = 1, titles: Sequence[str] = TITLES) -> str:
        return combine(self.stages, titles, active)

    def load(self, active: int = 1, titles: Sequence[str] = TITLES) -> None:
        self.engine.load_xml(self.xml(active, titles))

    def loaded(self) -> list[dict[str, Any]]:
        """The character with each loadout in use as the build is loaded."""
        states = []
        for active in range(1, len(TITLES) + 1):
            self.load(active)
            states.append(character_state(self.engine))
        return states


@pytest.fixture(params=["poe1", "poe2"])
def leveling(
    request: pytest.FixtureRequest, engine_for_game: Callable[[GameId], Engine]
) -> Leveling:
    game: GameId = request.param
    engine = engine_for_game(game)
    if game not in _stages:
        _stages[game] = _level_up(engine)
    return Leveling(engine, _stages[game])


def active_ids(result: dict[str, Any]) -> list[int]:
    return [result["presets"][key] for key in ACTIVE]


def gems(engine: Engine) -> list[list[str]]:
    return [
        [gem["name"] for gem in group["gems"]]
        for group in engine.get_skills()["groups"]
    ]


def worn(slots: list[dict[str, Any]]) -> dict[str, str]:
    return {slot["name"]: slot["item"]["baseName"] for slot in slots if "item" in slot}


def saved_sets(xml: str) -> tuple[list[bytes], list[int]]:
    """Every set the saved build holds, each as PoB wrote it, and the ids of the active ones."""
    root = ET.fromstring(xml)
    written = [ET.tostring(item) for item in root.findall("Items/Item")]
    active = []
    for section, element, attribute in SETS:
        parent = _child(root, section)
        written += [ET.tostring(child) for child in parent.findall(element)]
        active.append(int(parent.get(attribute, "0")))
    return written, active


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_a_plain_build_is_one_loadout(
    game: GameId, engine_for_game: Callable[[GameId], Engine]
) -> None:
    presets = engine_for_game(game).presets()
    assert presets["loadouts"] == [
        {
            "name": "Default",
            "rawName": "Default",
            "specId": 1,
            "skillSetId": 1,
            "itemSetId": 1,
            "configSetId": 1,
        }
    ]
    assert presets["activeLoadout"] == presets["activeLoadoutRaw"] == "Default"
    assert [presets[key] for key in ACTIVE] == [1, 1, 1, 1]


def test_presets_list_the_loadouts_and_every_set(leveling: Leveling) -> None:
    engine = leveling.engine
    leveling.load()
    presets = engine.presets()
    assert presets["loadouts"] == [
        {
            "name": name,
            "rawName": title,
            "specId": index,
            "skillSetId": index,
            "itemSetId": index,
            "configSetId": index,
        }
        for index, (name, title) in enumerate(zip(NAMES, TITLES), start=1)
    ]
    assert (presets["activeLoadout"], presets["activeLoadoutRaw"]) == (
        NAMES[0],
        TITLES[0],
    )
    assert [presets[key] for key in ACTIVE] == [1, 1, 1, 1]
    class_name, ascendancy = CHARACTER[engine.game][:2]
    assert presets["treeSpecs"] == [
        {
            "id": index,
            "title": name,
            "active": index == 1,
            "className": class_name,
            "ascendClassName": ascendancy,
            "treeVersion": engine.info["latestTreeVersion"],
            "nodeCount": points,
            "ascendancyNodeCount": 0,
        }
        for index, (name, points) in enumerate(zip(NAMES, POINTS), start=1)
    ]
    assert presets["skillSets"] == [
        {"id": index, "title": name, "active": index == 1, "groupCount": index}
        for index, name in enumerate(NAMES, start=1)
    ]
    for key in ("itemSets", "configSets"):
        assert presets[key] == [
            {"id": index, "title": name, "active": index == 1}
            for index, name in enumerate(NAMES, start=1)
        ]


def test_selecting_a_loadout_gives_the_character_loading_it_gives(
    leveling: Leveling,
) -> None:
    engine = leveling.engine
    loaded = leveling.loaded()
    levels = [state["summary"]["level"] for state in loaded]
    assert all(state["summary"]["levelAutoMode"] for state in loaded)
    assert levels[0] < levels[1] < levels[2]

    leveling.load(1)
    for stage in (3, 1, 2):
        revision = engine.revision
        result = engine.select_preset(loadout=TITLES[stage - 1])
        assert engine.revision == revision + 1
        assert active_ids(result) == [stage] * 4
        assert result["presets"]["activeLoadoutRaw"] == TITLES[stage - 1]
        assert result["presets"]["activeLoadout"] == NAMES[stage - 1]
        assert result["displaced"] == []
        assert result["summary"] == engine.summary()
        # Down to every stat and the automatic level, which follows the new tree's points.
        assert_same_character(character_state(engine), loaded[stage - 1])


def test_a_loadout_is_named_with_or_without_its_colour_codes(
    leveling: Leveling,
) -> None:
    engine = leveling.engine
    leveling.load()
    assert engine.select_preset(loadout=NAMES[1])["presets"]["activeTreeSpecId"] == 2
    assert engine.select_preset(loadout=TITLES[0])["presets"]["activeTreeSpecId"] == 1

    # The last stage shows the middle stage's name in another colour: only its raw title tells.
    twins = (TITLES[0], TITLES[1], "^x30E050Act.4 33-38")
    leveling.load(titles=twins)
    before = engine.save_xml()
    with pytest.raises(EngineCommandError) as refused:
        engine.select_preset(loadout=NAMES[1])
    assert refused.value.code == "invalid_argument"
    assert "rawName" in refused.value.message
    assert engine.save_xml() == before
    assert engine.select_preset(loadout=twins[2])["presets"]["activeTreeSpecId"] == 3


def test_single_sets_switch_on_their_own_and_over_a_loadout(leveling: Leveling) -> None:
    engine = leveling.engine
    loaded = leveling.loaded()
    leveling.load(1)

    tree = engine.select_preset(tree_spec_id=3)
    assert active_ids(tree) == [3, 1, 1, 1]
    assert tree["presets"]["activeLoadout"] is None
    assert tree["presets"]["activeLoadoutRaw"] is None
    assert allocated_ids(engine) == loaded[2]["nodes"]
    assert tree["summary"]["level"] == loaded[2]["summary"]["level"]
    assert gems(engine) == [[SKILLS[0]]]

    skills = engine.select_preset(skill_set_id=2)
    assert active_ids(skills) == [3, 2, 1, 1]
    assert gems(engine) == [[name] for name in SKILLS[:2]]

    items = engine.select_preset(item_set_id=3)
    assert active_ids(items) == [3, 2, 3, 1]
    assert worn(engine.item_slots()) == worn(loaded[2]["slots"])
    assert set(worn(loaded[2]["slots"])) == {"Weapon 1", "Helmet", "Ring 1"}

    config = engine.select_preset(config_set_id=3)
    assert active_ids(config) == [3, 2, 3, 3]
    assert engine.get_config() == loaded[2]["config"]

    mixed = engine.select_preset(loadout=NAMES[1], item_set_id=1)
    assert active_ids(mixed) == [2, 2, 1, 2]
    assert mixed["presets"]["activeLoadout"] is None
    assert allocated_ids(engine) == loaded[1]["nodes"]
    assert worn(engine.item_slots()) == worn(loaded[0]["slots"])


def test_a_set_whose_title_only_resembles_a_loadout_stays_as_requested(
    leveling: Leveling,
) -> None:
    """PoB's loadout dropdown also selects a loadout when the titles of the active sets only contain
    its name, and picking an entry applies that loadout's own sets. A requested set stays."""
    engine = leveling.engine
    root = ET.fromstring(leveling.xml(1))
    skills = _child(root, "Skills")
    boss = copy.deepcopy(skills.findall("SkillSet")[2])
    boss.set("id", "4")
    boss.set("title", TITLES[1] + " boss")
    skills.append(boss)
    engine.load_xml(ET.tostring(root, encoding="unicode"))

    result = engine.select_preset(loadout=TITLES[1], skill_set_id=4)
    assert active_ids(result) == [2, 4, 2, 2]
    assert result["presets"]["activeLoadout"] is None
    assert [entry["name"] for entry in result["presets"]["loadouts"]] == list(NAMES)
    assert gems(engine) == [[name] for name in SKILLS]


def test_every_preset_survives_switching_and_saving(leveling: Leveling) -> None:
    engine = leveling.engine
    leveling.load(1)
    first = character_state(engine)
    sets, active = saved_sets(engine.save_xml())
    assert active == [1, 1, 1, 1]

    engine.select_preset(loadout=TITLES[2])
    last = character_state(engine)
    switched = engine.save_xml()
    assert saved_sets(switched) == (sets, [3, 3, 3, 3])

    engine.load_xml(switched)
    assert_same_character(character_state(engine), last)
    engine.select_preset(loadout=TITLES[0])
    assert_same_character(character_state(engine), first)


def test_unknown_loadouts_and_sets_are_refused_and_nothing_changes(
    leveling: Leveling,
) -> None:
    engine = leveling.engine
    leveling.load(1)
    xml, presets, revision = engine.save_xml(), engine.presets(), engine.revision
    refused: list[dict[str, Any]] = [
        {"loadout": "Act.9 70-75"},
        {"tree_spec_id": 4},
        {"tree_spec_id": 0},
        {"skill_set_id": 4},
        {"item_set_id": 9},
        {"config_set_id": -1},
        {"skill_set_id": 2, "item_set_id": 9},
        {"loadout": TITLES[1], "config_set_id": 4},
    ]
    for request in refused:
        with pytest.raises(EngineCommandError) as error:
            engine.select_preset(**request)
        assert error.value.code == "invalid_argument", request
    for params in ({}, {"treeSpecId": 1.5}, {"skillSetId": "2"}, {"loadout": 2}):
        with pytest.raises(EngineCommandError) as error:
            engine.call("build.select_preset", **params)
        assert error.value.code == "invalid_argument", params
    with pytest.raises(ValueError):
        engine.select_preset()
    assert engine.save_xml() == xml
    assert engine.presets() == presets
    assert engine.revision == revision


def test_poe2_a_tree_without_giants_blood_empties_the_second_two_hander(
    poe2_engine: Engine,
) -> None:
    """The new sets are what the item set and the tree spec hold; what PoB then takes out is
    reported, as it is for a passive change."""
    warrior = poe2_engine
    greathammer: dict[str, Any] = {
        "base": "Zealot Greathammer",
        "prefixes": [],
        "suffixes": [],
    }
    warrior.set_class("Warrior")
    warrior.set_skills([{"gems": [{"name": "Boneshatter"}]}])
    warrior.equip("Weapon 1", craft=greathammer)
    one = warrior.save_xml()
    keystone = next(
        node["id"]
        for node in warrior.nodes(types=["Keystone"])
        if node["name"] == "Giant's Blood"
    )
    warrior.allocate(keystone)
    assert warrior.equip("Weapon 2", craft=greathammer)["displaced"] == []
    both = warrior.save_xml()

    warrior.load_xml(combine([one, both], ["One hammer", "Giant's Blood"], active=2))
    assert set(worn(warrior.item_slots())) == {"Weapon 1", "Weapon 2"}
    result = warrior.select_preset(tree_spec_id=1)
    assert result["displaced"] == ["Weapon 2"]
    assert active_ids(result) == [1, 2, 2, 2]
    assert set(worn(warrior.item_slots())) == {"Weapon 1"}
