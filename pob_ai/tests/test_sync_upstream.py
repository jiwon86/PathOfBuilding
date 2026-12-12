"""pob_ai/scripts/sync_upstream.py 단위 · 정합성 테스트."""

from __future__ import annotations

from pathlib import Path
import pytest

from pob_ai.scripts import sync_upstream as su


def test_validate_sha40_accepts_lowercase_hex_and_rejects_invalid() -> None:
    good = "0ed218c5477844352ee8b1465ae895a64245a6e1"
    assert su.validate_sha40(good) == good
    for bad in ("", "0ed218c", good.upper(), "z" * 40, good + "0"):
        with pytest.raises(su.SyncError):
            su.validate_sha40(bad)


def test_parse_tree_classes_handles_existing_and_new_1_0_classes() -> None:
    sample_lua = """return {
\tclasses={
\t\t[1]={
\t\t\tascendancies={
\t\t\t\t[1]={
\t\t\t\t\tid="Gladiator",
\t\t\t\t\tname="Gladiator"
\t\t\t\t},
\t\t\t\t[2]={
\t\t\t\t\tid="Champion",
\t\t\t\t\tname="Champion"
\t\t\t\t}
\t\t\t},
\t\t\tintegerId=12,
\t\t\tname="Duelist"
\t\t},
\t\t[2]={
\t\t\tascendancies={
\t\t\t\t[1]={
\t\t\t\t\tid="Assassin",
\t\t\t\t\tname="Assassin"
\t\t\t\t}
\t\t\t},
\t\t\tintegerId=13,
\t\t\tname="Shadow"
\t\t}
\t},
\tconstants={}
}
"""
    parsed = su.parse_tree_classes(sample_lua)
    assert parsed == {
        "Duelist": ["Gladiator", "Champion"],
        "Shadow": ["Assassin"],
    }


def test_inspect_poe2_tree_sorts_versions_numerically(tmp_path: Path) -> None:
    for ver in ("0_5", "0_10", "1_0", "0_2", "legion"):
        d = tmp_path / "src" / "TreeData" / ver
        d.mkdir(parents=True)
    (tmp_path / "src" / "TreeData" / "1_0" / "tree.lua").write_text(
        'return {\n\tclasses={\n\t\t[1]={\n\t\t\tascendancies={},\n\t\t\tname="Duelist"\n\t\t}\n\t},\n\tconstants={}\n}\n',
        encoding="utf-8",
    )
    summary = su.inspect_poe2_tree(tmp_path)
    assert summary.versions == ["0_2", "0_5", "0_10", "1_0"]
    assert summary.latest_version == "1_0"
    assert summary.watched_present == ["Duelist"]


def test_update_pinned_poe2_revisions_updates_all_files_atomically(
    tmp_path: Path,
) -> None:
    old_sha = "85a2b8dbe5b4cfe7b9cd13f5b0e7bf61b64f3326"
    new_sha = "1111111111222222222233333333334444444444"

    (tmp_path / "docker-compose.yml").write_text(
        f'services:\n  web:\n    build:\n      args:\n        POE2_REVISION: "${{POE2_REVISION:-{old_sha}}}"\n',
        encoding="utf-8",
    )
    df = tmp_path / "pob_ai" / "web" / "Dockerfile"
    df.parent.mkdir(parents=True)
    df.write_text(
        f"ARG POE2_REVISION={old_sha}\nFROM python:3.12\nARG POE2_REVISION={old_sha}\n",
        encoding="utf-8",
    )
    rb = tmp_path / "pob_ai" / "docs" / "BETA_LAUNCH_RUNBOOK.md"
    rb.parent.mkdir(parents=True)
    rb.write_text(f"# Runbook\nPOE2_REVISION={old_sha}\n", encoding="utf-8")

    counts = su.update_pinned_poe2_revisions(new_sha, tmp_path)
    assert counts == {
        "docker-compose.yml": 1,
        "pob_ai/web/Dockerfile": 2,
        "pob_ai/docs/BETA_LAUNCH_RUNBOOK.md": 1,
    }
    pinned = su.read_pinned_poe2_revisions(tmp_path)
    assert pinned == {
        "docker-compose.yml": [new_sha],
        "pob_ai/web/Dockerfile": [new_sha, new_sha],
        "pob_ai/docs/BETA_LAUNCH_RUNBOOK.md": [new_sha],
    }


def test_update_pinned_poe2_revisions_fails_loud_if_stage_missing(
    tmp_path: Path,
) -> None:
    old_sha = "85a2b8dbe5b4cfe7b9cd13f5b0e7bf61b64f3326"
    new_sha = "1111111111222222222233333333334444444444"

    (tmp_path / "docker-compose.yml").write_text(
        f'POE2_REVISION: "${{POE2_REVISION:-{old_sha}}}"\n', encoding="utf-8"
    )
    df = tmp_path / "pob_ai" / "web" / "Dockerfile"
    df.parent.mkdir(parents=True)
    # 2개 스테이지 중 1개만 있는 깨진 Dockerfile → 즉시 실패해야 함
    df.write_text(f"ARG POE2_REVISION={old_sha}\n", encoding="utf-8")
    rb = tmp_path / "pob_ai" / "docs" / "BETA_LAUNCH_RUNBOOK.md"
    rb.parent.mkdir(parents=True)
    rb.write_text(f"POE2_REVISION={old_sha}\n", encoding="utf-8")

    with pytest.raises(su.SyncError):
        su.update_pinned_poe2_revisions(new_sha, tmp_path)


def test_resolve_compat_gate_files_fails_loud_when_any_required_missing(
    tmp_path: Path,
) -> None:
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    with pytest.raises(su.SyncError, match="missing_gate.py"):
        su.resolve_compat_gate_files(
            tmp_path, required_files=("a.py", "missing_gate.py")
        )


def test_live_repo_pins_are_consistent_without_network() -> None:
    report = su.check_status(fetch=False)
    assert report["pins"]["matchesLocalPoe2"] is True
    assert report["poe2"]["tree"]["latest_version"] is not None
    assert len(report["poe2"]["tree"]["classes"]) >= 8
    assert su.resolve_compat_gate_files() == list(su.DEFAULT_COMPAT_TESTS)


def test_validate_manifest_sources_allows_poe2db_outage_when_local_keywords_present() -> (
    None
):
    manifest = {
        "games": {
            "poe2": {
                "dictionaries": {
                    "keywords": {
                        "sources": [
                            "repoe-keywords",
                            "local-extract-keywords",
                        ],
                        "unavailableSources": ["poe2db-ko-keywords"],
                    },
                    "ko": {
                        "sources": ["local-extract"],
                        "unavailableSources": [],
                    },
                }
            }
        }
    }
    assert su.validate_manifest_sources(manifest) == manifest

    # poe2db-ko-keywords 외 소스가 비가용이면 여전히 Fail-Loud 실패한다
    broken = {
        "games": {
            "poe2": {
                "dictionaries": {
                    "keywords": {
                        "sources": ["local-extract-keywords"],
                        "unavailableSources": [
                            "poe2db-ko-keywords",
                            "repoe-keywords",
                        ],
                    }
                }
            }
        }
    }
    with pytest.raises(su.SyncError, match="repoe-keywords"):
        su.validate_manifest_sources(broken)


def test_inspect_client_overlays_detects_active_stale_and_retired(
    tmp_path: Path,
) -> None:
    import gzip
    import json

    poe2_hist = tmp_path / "pob_ai" / "web" / "data" / "db_history" / "poe2"
    poe2_hist.mkdir(parents=True)
    payload = {
        "schemaVersion": 1,
        "game": "poe2",
        "overlayPolicy": {
            "basePobRevision": "a" * 40,
            "basePobVersion": "0.24.0",
            "targetGameVersion": "1.0.0",
            "retiresAtPobVersion": "0.25.0",
        },
        "entries": [],
    }
    (poe2_hist / "client_gems_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(payload).encode("utf-8"))
    )
    affixes = {
        "schemaVersion": 1,
        "game": "poe2",
        "overlayPolicy": payload["overlayPolicy"],
        "mods": {"Life": {"weights": {"Ring": 1}}},
        "counts": {"modsWeighted": 1, "modsChangedFromPob": 1},
    }
    (poe2_hist / "client_affixes_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(affixes).encode("utf-8"))
    )
    new_gems = {
        "schemaVersion": 1,
        "game": "poe2",
        "overlayPolicy": payload["overlayPolicy"],
        "gems": [{"id": "assassins-mark", "name": "Assassin's Mark"}],
    }
    (poe2_hist / "client_new_gems_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(new_gems).encode("utf-8"))
    )

    active = su.inspect_client_overlays(
        tmp_path, poe2_version="0.24.0", poe2_revision="a" * 40
    )
    assert {o["kind"]: (o["status"], o["entryCount"]) for o in active} == {
        "affixes": ("active", 1),
        "gems": ("active", 0),
        "new_gems": ("active", 1),
    }

    stale = su.inspect_client_overlays(
        tmp_path, poe2_version="0.24.0", poe2_revision="b" * 40
    )
    assert {o["status"] for o in stale} == {"stale_revision"}

    retired = su.inspect_client_overlays(
        tmp_path, poe2_version="0.25.0", poe2_revision="c" * 40
    )
    assert {o["status"] for o in retired} == {"retired"}
    for overlays, expected in [(active, 1), (stale, 0), (retired, 0)]:
        counts = su.inspect_gap_dashboard(tmp_path, client_overlays=overlays)[
            "clientOverlays"
        ]
        assert counts["modsWeighted"] == counts["modsChangedFromPob"] == expected
        assert counts["activeNewGems"] == expected
        assert counts["activeChangedGems"] == 0
    affixes["counts"]["modsWeighted"] = "unknown"
    (poe2_hist / "client_affixes_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(affixes).encode("utf-8"))
    )
    damaged = su.inspect_client_overlays(tmp_path)
    assert {o["kind"]: o["status"] for o in damaged} == {
        "affixes": "invalid",
        "gems": "active",
        "new_gems": "active",
    }
    assert (
        su.inspect_gap_dashboard(tmp_path, client_overlays=damaged)["clientOverlays"][
            "modsWeighted"
        ]
        == 0
    )


def test_inspect_gap_dashboard_summarizes_overlays_engine_and_golden(
    tmp_path: Path,
) -> None:
    import json

    lua_dir = tmp_path / "pob_ai" / "engine" / "lua"
    lua_dir.mkdir(parents=True)
    for name in (
        "poe2_release_tree.lua",
        "poe2_weapon_set3.lua",
        "poe2_weapon_set3_calc.lua",
        "boot.lua",
    ):
        (lua_dir / name).write_text("-- stub\n", encoding="utf-8")

    golden_dir = tmp_path / "pob_ai" / "tests" / "fixtures" / "golden"
    golden_dir.mkdir(parents=True)
    (golden_dir / "poe2_sample.json").write_text(
        json.dumps({"cases": [{"id": "c1"}, {"id": "c2"}]}), encoding="utf-8"
    )

    hist_dir = tmp_path / "pob_ai" / "web" / "data" / "db_history" / "poe2"
    hist_dir.mkdir(parents=True)
    (hist_dir / "manifest.json").write_text(
        json.dumps(
            {
                "snapshots": [
                    {"snapshotId": "poe2-0.24.0-0_5"},
                    {"snapshotId": "poe2-0.24.0-1_0"},
                ]
            }
        ),
        encoding="utf-8",
    )

    dashboard = su.inspect_gap_dashboard(
        tmp_path,
        client_overlays=[
            {
                "file": "client_gems_1_0.json.gz",
                "status": "active",
                "entryCount": 143,
                "counts": {"buff": 27, "nerf": 5, "adjusted": 111},
                "matched": 828,
                "compared": 822,
                "altQualityChangedGems": 37,
            },
            {
                "kind": "affixes",
                "status": "active",
                "entryCount": 64,
                "counts": {"modsWeighted": 64, "modsChangedFromPob": 12},
            },
        ],
    )
    assert dashboard["clientOverlays"]["statusCounts"]["active"] == 2
    assert dashboard["clientOverlays"]["activeChangedGems"] == 143
    assert dashboard["clientOverlays"]["activeAltQualityChangedGems"] == 37
    assert dashboard["clientOverlays"]["modsWeighted"] == 64
    assert dashboard["clientOverlays"]["modsChangedFromPob"] == 12
    assert dashboard["clientOverlays"]["matchedGems"] == 828
    assert dashboard["engineOverlays"]["groupCount"] == 2
    assert dashboard["engineOverlays"]["groups"] == [
        "poe2_release_tree",
        "poe2_weapon_set3",
    ]
    assert dashboard["engineOverlays"]["fileCount"] == 3
    assert dashboard["snapshots"]["poe2"] == {
        "count": 2,
        "latestId": "poe2-0.24.0-1_0",
    }
    assert dashboard["goldenCorpus"]["caseCount"] == 2
    assert dashboard["goldenCorpus"]["files"] == ["poe2_sample.json"]


def test_live_check_status_includes_gap_dashboard() -> None:
    report = su.check_status(fetch=False)
    gap = report["gapDashboard"]
    assert gap["engineOverlays"]["groupCount"] >= 2
    assert "poe2_weapon_set3" in gap["engineOverlays"]["groups"]
    assert gap["snapshots"]["poe2"]["count"] >= 6
    assert gap["i18n"]["poe2"]["nativeTreeMatched"] >= 5400
    assert gap["iconPacks"]["poe2"]["status"] == "active"
    assert gap["iconPacks"]["poe2"]["webpFiles"] >= 300
    assert gap["iconPacks"]["poe1"]["status"] == "active"
    assert gap["iconPacks"]["poe1"]["webpFiles"] >= 10
