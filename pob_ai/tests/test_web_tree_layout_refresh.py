"""Refreshing installed tree files must release a live web worker without losing edits."""

from pathlib import Path

import pytest

from pob_ai.web import sessions


def test_layout_caches_refresh_after_installed_tree_files_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Isolate the source stamp updates while continuing to use real PoB workers.
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: tmp_path)
    src = tmp_path / "src"
    archived_tree = src / "TreeData" / "3_13" / "tree.lua"
    archived_tree.parent.mkdir(parents=True)
    archived_tree.write_text("-- original tree", encoding="utf-8")
    versions = src / "GameVersions.lua"
    versions.write_text("-- original versions", encoding="utf-8")
    fixture = (
        Path(__file__).resolve().parents[2]
        / "spec"
        / "TestBuilds"
        / "3.13"
        / "OccVortex.xml"
    )

    manager = sessions.WebSessionManager()
    try:
        base = manager.get_base_tree_layout("poe1")
        session = manager.create_from_xml(
            fixture.read_text(encoding="utf-8"), game="poe1"
        )
        archived = manager.get_session_tree_layout(session)
        assert archived["treeVersion"] == "3_13"
        assert manager.get_session_tree_layout(session) is archived
        with manager.use_engine(session) as old_engine:
            old_engine.set_level(63)

        archived_tree.write_text("-- updated tree structure", encoding="utf-8")
        refreshed = manager.get_session_tree_layout(session)
        assert refreshed is not archived and refreshed["treeVersion"] == "3_13"
        assert old_engine.closed
        assert manager.get_base_tree_layout("poe1") is base
        with manager.use_engine(session) as refreshed_engine:
            assert refreshed_engine.summary()["level"] == 63

        versions.write_text("-- updated version table", encoding="utf-8")
        assert manager.get_base_tree_layout("poe1") is not base
        dynamic = manager.get_session_tree_layout(session, include_dynamic=True)
        assert dynamic["treeVersion"] == "3_13"
        assert refreshed_engine.closed
        with manager.use_engine(session) as updated_engine:
            assert updated_engine.summary()["level"] == 63
    finally:
        manager.close_all()
