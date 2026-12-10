"""The game of a checkout, of an engine and of a build: never told from version numbers.

PoE2 1.0 takes PoE2's versions past 0.x. The game comes from the root element each Path of Building
saves builds under: a checkout's build module writes it, and the engine is told it at start-up.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from shutil import copyfile
from xml.etree import ElementTree

import pytest

from pob_ai.engine import (
    Engine,
    EngineCommandError,
    EngineStartupError,
    default_poe2_repo_root,
    default_repo_root,
)
from pob_ai.games import detect_game_from_checkout, detect_game_from_info

POB2 = default_poe2_repo_root()
needs_pob2 = pytest.mark.skipif(
    not (POB2 / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
BRIDGE_LUA = Path(__file__).resolve().parents[2] / "engine" / "lua"


@needs_pob2
def test_a_checkout_is_told_by_the_root_its_builds_are_saved_under(
    tmp_path: Path,
) -> None:
    assert detect_game_from_checkout(default_repo_root()) == "poe1"
    assert detect_game_from_checkout(POB2) == "poe2"
    # PoB2's build module and game versions as they would be once PoE2's versions pass 0.x.
    (tmp_path / "src" / "Modules").mkdir(parents=True)
    copyfile(
        POB2 / "src" / "Modules" / "Build.lua",
        tmp_path / "src" / "Modules" / "Build.lua",
    )
    versions = (POB2 / "src" / "GameVersions.lua").read_text(encoding="utf-8")
    (tmp_path / "src" / "GameVersions.lua").write_text(
        re.sub(r'liveTargetVersion = "[^"]+"', 'liveTargetVersion = "1_0"', versions),
        encoding="utf-8",
    )
    assert detect_game_from_checkout(tmp_path) == "poe2"
    with pytest.raises(ValueError, match="not a Path of Building checkout"):
        detect_game_from_checkout(tmp_path / "src")


def test_an_engine_reports_the_game_it_was_given() -> None:
    assert detect_game_from_info({"game": "poe2", "liveTargetVersion": "1_0"}) == "poe2"
    with pytest.raises(ValueError, match="does not report the game"):
        detect_game_from_info({"liveTargetVersion": "0_1"})


def test_an_engine_for_one_game_refuses_a_checkout_of_the_other() -> None:
    # Refused from the checkout itself, before a worker starts.
    with pytest.raises(EngineStartupError, match="Path of Building for 'poe1'"):
        Engine(default_repo_root(), game="poe2")


def test_the_bridge_never_tells_the_game_from_version_strings() -> None:
    # Bridge modules ask support.game, which the host sets from the checkout.
    version_test = re.compile(
        r"(?:liveTargetVersion|latestTreeVersion)\)?\s*:\s*(?:match|find|sub)\(|[\"']\^0_"
    )
    offenders = [
        f"{path.relative_to(BRIDGE_LUA)}:{number}: {line.strip()}"
        for path in sorted(BRIDGE_LUA.rglob("*.lua"))
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        )
        if version_test.search(line)
    ]
    assert offenders == []


@pytest.fixture(scope="module")
def poe2_engine() -> Iterator[Engine]:
    with Engine(game="poe2", workers=1) as engine:
        yield engine


def _with_version(xml: str, path: str, attribute: str, version: str) -> str:
    root = ElementTree.fromstring(xml)
    element = root.find(path)
    assert element is not None
    element.set(attribute, version)
    return ElementTree.tostring(root, encoding="unicode")


@needs_pob2
def test_a_build_of_a_game_version_pob_does_not_know_is_refused_and_the_next_starts(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.new_build()
    saved = engine.save_xml()

    # A tree from a newer Path of Building: PoB's own message says to update. PoB2 then leaves a
    # tree tab without a spec, which made every later build fail.
    with pytest.raises(EngineCommandError) as raised:
        engine.load_xml(_with_version(saved, "./Tree/Spec", "treeVersion", "9_9"))
    assert raised.value.code == "build_load_failed"
    assert "unrecognised version of the passive skill tree" in raised.value.message
    assert engine.new_build()["level"] == 1

    # A build made for another game version: PoB would only convert it in its app.
    with pytest.raises(EngineCommandError) as raised:
        engine.load_xml(_with_version(saved, "./Build", "targetVersion", "9_9"))
    assert raised.value.code == "build_load_failed"
    message = raised.value.message
    assert "9_9" in message and engine.info["liveTargetVersion"] in message
    assert "pre-3.0" not in message
    engine.load_xml(saved)
    assert engine.summary()["treeVersion"] == ElementTree.fromstring(saved).find(
        "./Tree/Spec"
    ).get("treeVersion")
