"""Fixtures for the agent layer: the real toolbox with real engines behind it."""

from __future__ import annotations

from typing import Any, Iterator

import pytest

from pob_ai.agent import Toolbox, create_toolbox
from pob_ai.ladder import Corpus, PoeNinja

from ..ladder_site import LadderSite

#: A small Arc Elementalist: enough of a character for every tool to have something to do.
ARC: dict[str, Any] = {
    "class_name": "Witch",
    "ascendancy": "Elementalist",
    "level": 40,
    "main_skill": {"gems": ["Arc", "Spell Echo"]},
    "other_skills": [{"label": "aura", "gems": ["Herald of Thunder"]}],
}


@pytest.fixture(scope="session")
def kept_characters(tmp_path_factory: pytest.TempPathFactory) -> Corpus:
    """The corpus of the session's toolbox: empty until a test imports a character."""
    return Corpus(tmp_path_factory.mktemp("characters"))


@pytest.fixture(scope="package")
def toolbox(
    tmp_path_factory: pytest.TempPathFactory,
    kept_characters: Corpus,
    ladder_site: LadderSite,
) -> Iterator[Toolbox]:
    """The full toolbox. Exports go to a temporary folder, and characters come from the
    stand-in for poe.ninja on this machine."""
    with create_toolbox(
        out_dir=tmp_path_factory.mktemp("exported"),
        corpus=kept_characters,
        ninja=PoeNinja(site=ladder_site.url, interval=0),
    ) as box:
        yield box


@pytest.fixture
def arc(toolbox: Toolbox) -> Toolbox:
    """The toolbox with build 'main' freshly started as the small Arc Elementalist."""
    toolbox.call("start_build", ARC)
    return toolbox
