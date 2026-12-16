"""Judging through the tools: validate_build, and real characters to set a build next to."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator

import pytest

from pob_ai.agent import Toolbox, ToolError, create_toolbox
from pob_ai.engine import default_poe2_repo_root
from pob_ai.ladder import Corpus, PoeNinja

from .. import real_characters
from ..ladder_site import LadderSite

ARCHER_MADE_HERE: dict[str, Any] = {
    "class_name": "Ranger",
    "ascendancy": "Deadeye",
    "level": 90,
    "main_skill": {
        "gems": ["Lightning Arrow", "Elemental Damage with Attacks"],
        "slot": "Weapon 1",
    },
    "custom_mods": "+200 to Dexterity",
}


def says(answer: dict[str, Any], rule: str) -> list[dict[str, Any]]:
    return [finding for finding in answer["findings"] if finding["rule"] == rule]


def test_build_is_judged_before_any_real_character_is_known(
    arc: Toolbox, kept_characters: Corpus
) -> None:
    assert kept_characters.characters() == []
    assert arc.call("reference_characters") == {
        "total": 0,
        "characters": [],
        "note": (
            "None have been imported for this. import_character takes the address of a "
            "character page, https://poe.ninja/poe1/builds/<league>/character/<account>/<name>."
        ),
    }

    answer = arc.call("validate_build")
    assert answer["build"] == "main"
    # The level 40 witch has neither the intelligence for her gems nor capped resistances.
    assert answer["canBePlayedAsCalculated"] is False
    weights = [finding["weight"] for finding in answer["findings"]]
    assert weights == sorted(weights, key=["error", "caution", "note"].index)
    assert says(answer, "attributes")[0]["weight"] == "error"
    assert "below 75% resistance" in says(answer, "resistances")[0]["says"]
    assert says(answer, "flasks")[0]["says"].startswith("the build has no flasks")
    assert answer["nextToRealCharacters"] == {
        "characters": 0,
        "note": "No real character using Arc has been imported; import_character brings one in.",
    }
    # Judging changes nothing.
    assert arc.call("build_report")["build"]["points"]["passives"].startswith("0/")


def test_real_character_is_imported_as_a_build_and_kept(
    toolbox: Toolbox, kept_characters: Corpus, ladder_site: LadderSite
) -> None:
    name = real_characters.FLASK_BUILD
    imported = toolbox.call(
        "import_character", {"url": ladder_site.page(name), "build": "real"}
    )
    assert imported["build"] == "real"
    assert imported["character"] == "Occultist level 100"
    assert imported["mainSkill"] == "Soulrend" and "Soulrend" in imported["links"]
    assert imported["damage"] > imported["damageNothingAssumed"] > 0
    assert "Coruscating Elixir, Ruby Flask" in imported["flasksInUse"]

    # It is a build like any other ...
    report = toolbox.call("build_report", {"build": "real"})
    assert (
        report["build"]["ascendancy"] == "Occultist" and report["build"]["level"] == 100
    )
    assert report["config"]["multiplierWitheredStackCount"] == 15
    assert "enemyIsBoss" not in report["config"]
    # ... and it is judged like one: nothing wrong, and the flask it stands on is named.
    answer = toolbox.call("validate_build", {"build": "real"})
    assert answer["canBePlayedAsCalculated"] is True
    flasks = says(answer, "flasks")[0]
    assert flasks["weight"] == "note" and "effective hit pool -74%" in flasks["says"]
    assert "Coruscating Elixir" in flasks["says"]

    # It is also kept, as the one real character using its skill so far.
    (kept,) = [
        character
        for character in kept_characters.characters()
        if character.profile["mainSkill"]["name"] == "Soulrend"
    ]
    assert kept.source == ladder_site.page(name)
    assert kept_characters.code(kept.key) == real_characters.code(name)
    listed = toolbox.call("reference_characters", {"skill": "soul"})
    assert listed["total"] == 1 and listed["characters"][0]["page"] == kept.source
    assert listed["characters"][0]["character"] == "Occultist level 100"
    assert (
        toolbox.call(
            "reference_characters", {"ascendancy": "Deadeye", "skill": "soul"}
        )["total"]
        == 0
    )
    toolbox.call("discard_build", {"build": "real"})


def test_build_is_set_next_to_the_real_characters_using_its_skill(
    toolbox: Toolbox, ladder_site: LadderSite
) -> None:
    for name in real_characters.LIGHTNING_ARROW:
        toolbox.call(
            "import_character", {"url": ladder_site.page(name), "build": "real"}
        )
    toolbox.call("discard_build", {"build": "real"})

    toolbox.call("start_build", ARCHER_MADE_HERE)
    toolbox.call(
        "equip_item",
        {"slot": "Weapon 1", "raw": "Rarity: NORMAL\nSpine Bow", "pin": False},
    )
    answer = toolbox.call("validate_build")
    next_to = answer["nextToRealCharacters"]
    assert next_to["characters"] == 4 and next_to["levels"] == [93, 100]
    # Too few are near the build's level to compare by level, and the answer says so.
    assert next_to["peers"].startswith(
        "all 4 characters (level 93 to 100), since 2 are"
    )
    assert next_to["columns"] == ["build", "low", "median", "high", "aheadOf", "of"]
    damage = next_to["nothingAssumed"]["damage"]
    assert damage[0] < damage[1] <= damage[2] <= damage[3] and damage[4:] == [0, 4]
    assert "outsideLevelBand" not in next_to
    assert next_to["asSetUp"]["damage"][3] > 3 * damage[3]
    assert next_to["nothingAssumed"]["Life"][1:4] == [2807, 3410, 4823]
    assert "Trinity 100%" in next_to["usualSupports"]
    assert (
        "Elemental Damage with Attacks 100%, in this build" in next_to["usualSupports"]
    )
    assert next_to["flasksInUse"] == [0, 5, 5.0, 5]

    below = says(answer, "below-real-characters")
    assert below and all(finding["weight"] == "caution" for finding in below)
    unlike = " ".join(
        finding["says"] for finding in says(answer, "unlike-real-characters")
    )
    assert "Trinity (100%)" in unlike and "0 flasks in use" in unlike
    # An answer has to be read whole.
    assert len(str(answer)) < 9000


@pytest.fixture
def separate(
    tmp_path: Path, ladder_site: LadderSite
) -> Iterator[tuple[Toolbox, Corpus]]:
    """A toolbox with a corpus of its own, for kept characters no other test should meet."""
    corpus = Corpus(tmp_path / "kept")
    with create_toolbox(
        out_dir=tmp_path / "exported",
        corpus=corpus,
        ninja=PoeNinja(site=ladder_site.url, interval=0),
    ) as box:
        yield box, corpus


def test_comparison_says_who_its_peers_are_and_what_it_cannot_use(
    separate: tuple[Toolbox, Corpus], described: dict[str, dict[str, Any]]
) -> None:
    toolbox, corpus = separate
    # Three archers near the build's level and one at the top of the ladder.
    for name, level in zip(real_characters.LIGHTNING_ARROW, (100, 91, 93, 95)):
        corpus.add(
            f"{LadderSite.page(name)}#{level}",
            real_characters.code(name),
            {**described[name], "level": level},
        )
    toolbox.call("start_build", ARCHER_MADE_HERE)
    next_to = toolbox.call("validate_build")["nextToRealCharacters"]
    assert next_to["peers"] == (
        "the 3 characters within 5 levels of the build (level 91 to 95)"
    )
    outside = next_to["outsideLevelBand"]
    assert outside["characters"] == 1 and outside["levels"] == [100, 100]
    assert outside["columns"] == ["low", "median", "high", "of"]
    low, middle, high, of = outside["damage"]
    assert low == middle == high > 0 and of == 1 and outside["TotalEHP"][3] == 1

    # A character described by another version of the description is not compared with.
    name = real_characters.RIGHTEOUS_FIRE
    stale = {**described[name], "descriptionVersion": 1}
    corpus.add(LadderSite.page(name), real_characters.code(name), stale)
    for tool in ("validate_build", "reference_characters"):
        with pytest.raises(ToolError) as raised:
            toolbox.call(tool)
        assert f'python -m pob_ai.ladder --corpus "{corpus.directory}" describe' in str(
            raised.value
        )


def test_import_that_cannot_be_done_changes_nothing(
    arc: Toolbox, kept_characters: Corpus, ladder_site: LadderSite
) -> None:
    kept = len(kept_characters.characters())
    # A pinned item: what a build remembers besides what the engine holds.
    arc.call("equip_item", {"slot": "Belt", "unique": "Headhunter"})
    before = arc.call("build_report")
    assert next(item for item in before["items"] if item["slot"] == "Belt")["pinned"]
    for url, expected in (
        (
            "https://poe.ninja/poe1/builds/covens?class=Deadeye",
            "not the address of a character page",
        ),
        (ladder_site.page("NoSuchCharacter"), "answered 404"),
    ):
        with pytest.raises(ToolError) as raised:
            arc.call("import_character", {"url": url})
        assert "import_character" in str(raised.value) and expected in str(raised.value)
    assert arc.call("build_report") == before
    assert len(kept_characters.characters()) == kept
    with pytest.raises(ToolError):
        arc.call("import_character", {})


def test_poe2_validation_and_references_ignore_stale_poe1_corpus(
    separate: tuple[Toolbox, Corpus], described: dict[str, dict[str, Any]]
) -> None:
    if not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file():
        pytest.skip("requires a PoB2 checkout")
    toolbox, corpus = separate
    # PoE1 코퍼스에 구버전 스키마 캐릭터가 있어도 PoE2 검증 및 레퍼런스 조회는 분리된 poe2 코퍼스를 사용한다.
    name = real_characters.RIGHTEOUS_FIRE
    corpus.add(
        LadderSite.page(name),
        real_characters.code(name),
        {**described[name], "descriptionVersion": 1},
    )
    toolbox.call(
        "start_build",
        {
            "game": "poe2",
            "class_name": "Witch",
            "ascendancy": "Blood Mage",
            "level": 90,
            "main_skill": {"gems": ["Firestorm"]},
        },
    )
    answer = toolbox.call("validate_build")
    assert answer["nextToRealCharacters"]["characters"] == 0
    assert "PoE2" in answer["nextToRealCharacters"]["note"]

    refs = toolbox.call("reference_characters", {"game": "poe2"})
    assert refs["total"] == 0
    assert "PoE2" in refs["note"]
