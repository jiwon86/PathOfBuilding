"""Shared fixtures. The tests drive the real Path of Building engine; nothing is mocked."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Iterator

import pytest

from pob_ai.engine import Engine, default_repo_root
from pob_ai.validate import describe

from . import real_characters
from .complete_build import CompleteBuild, assemble
from .ladder_site import LadderSite

ARC_LINKS = [
    {"name": "Arc"},
    {"name": "Spell Echo"},
    {"name": "Controlled Destruction"},
    {"name": "Added Lightning Damage"},
]


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if sys.platform != "win32":
        skip = pytest.mark.skip(
            reason="the engine bridge loads runtime/lua51.dll and only runs on Windows"
        )
        for item in items:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return default_repo_root()


@pytest.fixture(scope="session")
def shared_engine() -> Iterator[Engine]:
    with Engine() as engine:
        yield engine


@pytest.fixture
def engine(shared_engine: Engine) -> Engine:
    """The shared engine, holding a fresh empty build."""
    shared_engine.new_build()
    return shared_engine


@pytest.fixture
def witch(engine: Engine) -> Engine:
    """A level 90 Elementalist casting a four-link Arc and facing PoB's default (pinnacle boss) enemy."""
    engine.set_class("Witch", "Elementalist")
    engine.set_level(90)
    engine.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    return engine


@pytest.fixture(scope="session")
def complete_build(shared_engine: Engine) -> CompleteBuild:
    """A finished character on the latest tree, built once through the bridge (see complete_build.py)."""
    return assemble(shared_engine)


@pytest.fixture
def veteran(engine: Engine, complete_build: CompleteBuild) -> Engine:
    """The shared engine holding the finished character, loaded from its saved XML."""
    engine.load_xml(complete_build.xml)
    return engine


@pytest.fixture(scope="session")
def described(shared_engine: Engine) -> dict[str, dict[str, Any]]:
    """The real characters of ``real_characters``, each described once by ``pob_ai.validate``."""
    profiles = {}
    for name in real_characters.NAMES:
        shared_engine.import_code(real_characters.code(name))
        profiles[name] = describe(shared_engine)
    return profiles


@pytest.fixture(scope="session")
def ladder_site() -> Iterator[LadderSite]:
    """A stand-in for poe.ninja on this machine that knows the real characters."""
    site = LadderSite()
    yield site
    site.close()
