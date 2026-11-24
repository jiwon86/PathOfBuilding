"""python -m pob_ai.ladder: what is kept, what the rules find in it, a build next to it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pob_ai.engine import Engine
from pob_ai.ladder import Corpus
from pob_ai.ladder.__main__ import main
from pob_ai.validate import LIKE_FOR_LIKE

from .. import real_characters
from ..ladder_site import LadderSite


@pytest.fixture
def kept(tmp_path: Path, described: dict[str, dict[str, Any]]) -> Path:
    """A folder that keeps the eight real characters."""
    corpus = Corpus(tmp_path / "kept")
    for name in real_characters.NAMES:
        corpus.add(LadderSite.page(name), real_characters.code(name), described[name])
    return corpus.directory


def test_list_shows_what_is_kept(
    kept: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--corpus", str(kept), "list"]) == 0
    out = capsys.readouterr().out
    assert out.count("Lightning Arrow") == 4 and out.count("Deadeye") == 4
    assert "Righteous Fire" in out and LadderSite.page("occultist_soulrend") in out
    assert out.rstrip().endswith(f"8 characters in {kept}")


def test_judge_counts_what_the_rules_find(
    kept: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--corpus", str(kept), "judge"]) == 0
    out = capsys.readouterr().out
    lines = [" ".join(line.split()) for line in out.splitlines()]
    assert lines[0] == "8 characters, 1 with an error"
    assert "error pob-warning 1 of 8" in lines
    # The archer still takes fire and cold damage. The spectre build applies its -190%
    # lightning resistance to enemies and its own incoming lightning ignores that resistance.
    assert "caution resistances 1 of 8" in lines
    assert "caution upkeep 2 of 8" in lines
    assert "caution skill 1 of 8" in lines
    assert "note flasks 8 of 8" in lines

    assert main(["--corpus", str(kept), "judge", "--show"]) == 0
    shown = capsys.readouterr().out
    assert "caution  resistances: below 75% resistance: fire 64%, cold 59%" in shown
    assert "lightning -190%" not in shown
    assert "Coruscating Elixir, Ruby Flask" in shown

    # Nothing kept is an answer of its own, not an empty table.
    assert main(["--corpus", str(tmp_path / "none"), "judge"]) == 1
    assert "no characters are kept" in capsys.readouterr().err


def test_compare_sets_a_build_file_next_to_the_kept_characters(
    kept: Path, tmp_path: Path, engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    engine.set_class("Ranger", "Deadeye")
    engine.set_level(90)
    engine.set_skills([{"slot": "Weapon 1", "gems": [{"name": "Lightning Arrow"}]}])
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nSpine Bow")
    as_code, as_xml = tmp_path / "archer.txt", tmp_path / "archer.xml"
    as_code.write_text(engine.export_code(), encoding="utf-8")
    as_xml.write_text(engine.save_xml(), encoding="utf-8")

    for file in (as_code, as_xml):
        assert main(["--corpus", str(kept), "compare", str(file)]) == 0
        out = capsys.readouterr().out
        assert out.startswith("Deadeye         90  Lightning Arrow")
        assert "error    attributes:" in out
        assert (
            "next to real characters using Lightning Arrow: all 4 characters (level 93 to "
            "100), since 2 are within 5 levels of the build and it takes 3 to compare by level"
        ) in out
        assert "as set up" in out and "nothing assumed" in out
        assert f"nothing assumed: {LIKE_FOR_LIKE}" in out
        assert (
            "usual supports: Elemental Damage with Attacks 100% (not in the build), Trinity 100%"
            in out
        )

    # A skill nobody kept uses is said, and the build is still judged.
    engine.set_skills([{"slot": "Weapon 1", "gems": [{"name": "Ice Shot"}]}])
    as_code.write_text(engine.export_code(), encoding="utf-8")
    assert main(["--corpus", str(kept), "compare", str(as_code)]) == 0
    out = capsys.readouterr().out
    assert "no kept character uses Ice Shot" in out and "attributes" in out


def test_describe_reads_the_kept_characters_again(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    described: dict[str, dict[str, Any]],
) -> None:
    corpus = Corpus(tmp_path)
    name = real_characters.RIGHTEOUS_FIRE
    # A description from before the basis of comparison counted every build alike.
    stale = {**described[name], "descriptionVersion": 1}
    corpus.add(LadderSite.page(name), real_characters.code(name), stale)
    assert main(["--corpus", str(tmp_path), "judge"]) == 1
    error = capsys.readouterr().err
    # The way out names this corpus, not the one a plain command would describe again.
    assert "1 of the 1 characters" in error
    assert f'python -m pob_ai.ladder --corpus "{tmp_path}" describe' in error

    assert main(["--corpus", str(tmp_path), "describe"]) == 0
    assert "read 1 characters again" in capsys.readouterr().out
    assert corpus.characters()[0].profile == described[name]
    assert main(["--corpus", str(tmp_path), "judge"]) == 0


def test_add_needs_an_address(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--corpus", str(tmp_path), "add"]) == 1
    assert "give the address of at least one character page" in capsys.readouterr().err
