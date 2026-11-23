"""Keeping characters: the corpus on disk, and bringing characters into it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pob_ai.engine import Engine
from pob_ai.ladder import (
    CharacterRef,
    Corpus,
    LadderError,
    PoeNinja,
    add_character,
    describe_again,
    keep_character,
)
from pob_ai.validate import describe

from .. import real_characters
from ..helpers import character_state
from ..ladder_site import ACCOUNT, LEAGUE, LadderSite

FIRE, ARCHER = real_characters.RIGHTEOUS_FIRE, real_characters.LIGHTNING_ARROW[0]


def test_character_is_downloaded_described_and_kept(
    tmp_path: Path, engine: Engine, ladder_site: LadderSite
) -> None:
    corpus = Corpus(tmp_path / "kept")
    assert corpus.characters() == [] and not corpus.directory.exists()
    ninja = PoeNinja(site=ladder_site.url, interval=0)

    kept = add_character(ladder_site.page(FIRE), corpus, engine, ninja)
    assert kept.source == ladder_site.page(FIRE)
    assert kept.profile["mainSkill"]["name"] == "Righteous Fire"
    # The engine is left holding the character, and the description is of that.
    assert kept.profile == describe(engine)
    held = character_state(engine)
    engine.import_code(real_characters.code(FIRE))
    assert character_state(engine) == held

    # What was kept is found again by whoever opens the folder.
    reopened = Corpus(tmp_path / "kept")
    assert reopened.characters() == [kept]
    assert reopened.code(kept.key) == real_characters.code(FIRE)

    # The same page again replaces what was kept; another page is another character.
    assert add_character(ladder_site.page(FIRE), corpus, engine, ninja).key == kept.key
    other = add_character(ladder_site.page(ARCHER), corpus, engine, ninja)
    assert sorted(character.key for character in corpus.characters()) == sorted(
        [kept.key, other.key]
    )


def test_download_that_fails_keeps_nothing(
    tmp_path: Path, engine: Engine, ladder_site: LadderSite
) -> None:
    corpus = Corpus(tmp_path)
    ninja = PoeNinja(site=ladder_site.url, interval=0)
    before = character_state(engine)
    with pytest.raises(LadderError):
        add_character(ladder_site.page("NoSuchCharacter"), corpus, engine, ninja)
    with pytest.raises(LadderError) as raised:
        keep_character(
            CharacterRef(LEAGUE, ACCOUNT, "Garbled"), "bm90IGEgYnVpbGQ", corpus, engine
        )
    assert "Path of Building cannot read the build code" in str(raised.value)
    assert corpus.characters() == [] and character_state(engine) == before


def test_kept_characters_can_be_described_again(
    tmp_path: Path, engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    corpus = Corpus(tmp_path)
    # Kept with what an older version made of them.
    for name in (FIRE, ARCHER):
        corpus.add(LadderSite.page(name), real_characters.code(name), {"stale": True})
    assert describe_again(corpus, engine) == 2
    by_skill = {
        character.profile["mainSkill"]["name"]: character.profile
        for character in corpus.characters()
    }
    assert by_skill == {
        "Righteous Fire": described[FIRE],
        "Lightning Arrow": described[ARCHER],
    }


def test_corpus_says_what_it_cannot_read(tmp_path: Path) -> None:
    corpus = Corpus(tmp_path)
    with pytest.raises(LadderError):
        corpus.code("0123456789ab")
    with pytest.raises(LadderError):
        corpus.describe_again("0123456789ab", {})

    (tmp_path / "index.json").write_text("not json", encoding="utf-8")
    with pytest.raises(LadderError) as raised:
        corpus.characters()
    assert "is not a corpus index" in str(raised.value)
    (tmp_path / "index.json").write_text(
        '{"format": 99, "characters": {}}', encoding="utf-8"
    )
    with pytest.raises(LadderError) as raised:
        corpus.characters()
    assert "format 99" in str(raised.value)
