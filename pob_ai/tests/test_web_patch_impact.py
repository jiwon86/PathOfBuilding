"""내 빌드 패치 영향 리포트(pob_ai.web.patch_impact & /api/sessions/{sid}/patch-impact) 테스트."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.web.db_store import DbStore, InvalidDbIdError
from pob_ai.web.patch_impact import build_patch_impact
from pob_ai.web.server import create_app


def _write_gz(path: Path, payload: Any) -> dict[str, Any]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(raw))
    return {
        "file": path.name,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def _history() -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "game": "poe2",
        "currentSnapshotId": "poe2-0.24.0-1_0",
        "snapshots": [
            {
                "snapshotId": "poe2-0.24.0-0_5",
                "label": "PoE2 0.5 · PoB 0.24.0",
                "pobVersion": "0.24.0",
                "treeVersion": "0_5",
                "capturedAt": 1796744141,
            },
            {
                "snapshotId": "poe2-0.24.0-1_0",
                "label": "PoE2 1.0 · PoB 0.24.0",
                "pobVersion": "0.24.0",
                "treeVersion": "1_0",
                "capturedAt": 1796985290,
            },
        ],
        "latestDiff": {
            "schemaVersion": 1,
            "game": "poe2",
            "fromSnapshotId": "poe2-0.24.0-0_5",
            "toSnapshotId": "poe2-0.24.0-1_0",
            "fromLabel": "PoE2 0.5 · PoB 0.24.0",
            "toLabel": "PoE2 1.0 · PoB 0.24.0",
            "entries": [
                {
                    "category": "gems",
                    "id": "barrage",
                    "name": "Barrage",
                    "direction": "nerf",
                    "changes": [
                        {"field": "altQuality", "direction": "nerf"},
                        {"field": "altQualityStats", "direction": "nerf"},
                    ],
                },
                {
                    "category": "items",
                    "id": "alpha-s-howl",
                    "name": "Alpha's Howl",
                    "nameKo": "우두머리의 울부짖음",
                    "direction": "buff",
                    "changes": [
                        {
                            "field": "explicit",
                            "direction": "buff",
                            "kind": "modified",
                            "before": "+80 to Spirit",
                            "after": "+100 to Spirit",
                        }
                    ],
                },
                {
                    "category": "passives",
                    "id": "50042",
                    "name": "Manifold Master",
                    "nameKo": "다재다능한 대가",
                    "kind": "Notable",
                    "ascendancy": "Master at Arms",
                    "direction": "added",
                    "changes": [],
                },
            ],
        },
        "clientGemDiff": {
            "schemaVersion": 1,
            "game": "poe2",
            "fromLabel": "PoE2 0.5 (PoB 0.24.0)",
            "toLabel": "PoE2 1.0.0 (클라이언트 실측)",
            "entries": [
                {
                    "category": "gems",
                    "id": "corrosion",
                    "name": "Corrosion",
                    "nameKo": "부식",
                    "support": True,
                    "direction": "nerf",
                    "changes": [
                        {
                            "field": "stat.poison_armour_break",
                            "direction": "nerf",
                            "kind": "modified",
                            "before": "80%",
                            "after": "30%",
                        }
                    ],
                },
                {
                    "category": "gems",
                    "id": "barrage",
                    "name": "Barrage",
                    "nameKo": "연발 사격",
                    "support": False,
                    "direction": "nerf",
                    "changes": [
                        {
                            "field": "altQuality.barrage_repeat",
                            "direction": "nerf",
                            "kind": "modified",
                            "before": "20%",
                            "after": "10%",
                        }
                    ],
                },
            ],
        },
    }


def _make_db_store(tmp_path: Path, history: dict[str, Any] | None = None) -> DbStore:
    if history is None:
        history = _history()
    poe2 = tmp_path / "poe2"
    hist_meta = _write_gz(poe2 / "history.json.gz", history)
    manifest = {
        "schemaVersion": 1,
        "game": "poe2",
        "files": {"history": hist_meta},
        "history": {"snapshots": history["snapshots"]},
    }
    (poe2 / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return DbStore(bundle_dir=tmp_path)


def _sample_state(*, ascendancy: str = "Master at Arms") -> dict[str, Any]:
    return {
        "game": "poe2",
        "summary": {
            "ascendClassName": ascendancy,
            "measurability": {
                "status": "unmodelled_lines",
                "unmodelledLineCount": 1,
                "unmodelledSources": ["Helmet"],
                "unmodelledLines": ["[Helmet] Some brand new 1.0 line"],
            },
        },
        "slots": [
            {
                "name": "Helmet",
                "active": True,
                "item": {
                    "title": "Alpha's Howl",
                    "baseName": "Armoured Cap",
                    "rarity": "UNIQUE",
                },
            }
        ],
        "skills": {
            "groups": [
                {
                    "index": 1,
                    "enabled": True,
                    "gems": [
                        {"name": "Barrage", "support": False, "enabled": True},
                        {"name": "Corrosion", "support": True, "enabled": True},
                    ],
                }
            ]
        },
        "tree": {"allocatedIds": [50042, 99999]},
        "validation": {"unmodelled": {"Helmet": ["Some brand new 1.0 line"]}},
    }


def test_patch_impact_matches_items_gems_passives_and_filters_gemling_alt_quality(
    tmp_path: Path,
) -> None:
    store = _make_db_store(tmp_path)

    # 비젬링 빌드에서는 altQuality 전용 변경인 Barrage가 노이즈로 잡히지 않아야 한다.
    non_gemling = build_patch_impact(_sample_state(ascendancy="Master at Arms"), store)
    assert non_gemling["available"] is True
    assert [g["id"] for g in non_gemling["affected"]["gems"]] == ["corrosion"]
    assert [i["id"] for i in non_gemling["affected"]["items"]] == ["alpha-s-howl"]
    assert [p["nodeId"] for p in non_gemling["affected"]["passives"]] == [50042]
    assert non_gemling["counts"] == {
        "buff": 1,
        "nerf": 1,
        "adjusted": 0,
        "added": 1,
        "removed": 0,
        "total": 3,
    }
    assert non_gemling["measurability"]["unmodelledLineCount"] == 1

    # 젬링 리저네어 빌드에서는 Barrage의 altQuality 너프도 포함된다.
    gemling = build_patch_impact(_sample_state(ascendancy="Gemling Legionnaire"), store)
    assert {g["id"] for g in gemling["affected"]["gems"]} == {"corrosion", "barrage"}
    assert gemling["counts"]["nerf"] == 3
    assert {
        c["field"]
        for gem in gemling["affected"]["gems"]
        if gem["id"] == "barrage"
        for c in gem["changes"]
    } == {"altQuality", "altQualityStats", "altQuality.barrage_repeat"}


def test_mixed_quality_uses_only_relevant_stats_for_direction(tmp_path: Path) -> None:
    history = _history()
    stat = {
        "field": "levels.1.stats.Barrage",
        "direction": "buff",
        "kind": "modified",
        "before": "Deals 1 to 13 Lightning Damage",
        "after": "Deals 1 to 15 Lightning Damage",
    }
    description = {"field": "description", "direction": "adjusted"}
    entry = history["latestDiff"]["entries"][0]
    entry["direction"] = "adjusted"
    entry["changes"].extend([description, stat])
    store = _make_db_store(tmp_path, history)
    regular = build_patch_impact(_sample_state(), store)
    gem = next(g for g in regular["affected"]["gems"] if g["id"] == "barrage")
    assert gem["direction"] == "buff"
    assert gem["changes"] == [description, stat]
    assert regular["counts"]["buff"] == 2
    gemling = build_patch_impact(_sample_state(ascendancy="Gemling Legionnaire"), store)
    assert gemling["counts"]["adjusted"] == 1


def test_patch_labels_for_updates_within_one_game_version(tmp_path: Path) -> None:
    history = _history()
    previous = history["snapshots"][-1]
    latest = {
        **previous,
        "snapshotId": "poe2-0.25.0-1_0",
        "label": "PoE2 1.0 · PoB 0.25.0",
        "pobVersion": "0.25.0",
        "capturedAt": 1797114940,  # 2026-12-12 UTC, December 13 in Korea
    }
    history["snapshots"].append(latest)
    history["currentSnapshotId"] = latest["snapshotId"]
    diff = history["latestDiff"]
    for side, meta in (("from", previous), ("to", latest)):
        diff[side + "SnapshotId"] = meta["snapshotId"]
        diff[side + "Label"] = meta["label"]
    history["clientGemDiff"] = None
    report = build_patch_impact(_sample_state(), _make_db_store(tmp_path, history))
    old, start, end = report["snapshots"]
    assert old["displayLabelKo"] == "PoE 2 0.5"
    assert start["displayLabelKo"] == "PoE 2 1.0 (12.11)"
    assert end["displayLabelEn"] == "PoE 2 1.0 (Dec 13 · Latest)"
    assert end["label"] == latest["label"]
    assert end["capturedAt"] == 1797114940 and end["gameVersion"] == "1.0"
    transition = report["transition"]
    assert transition["fromLabel"] == previous["label"]
    assert transition["toLabel"] == latest["label"]
    assert transition["displayRangeKo"] == "PoE 2 1.0 최근 업데이트 (12.11 → 12.13)"
    assert transition["displayRangeEn"] == "PoE 2 1.0 Latest Update (Dec 11 → Dec 13)"
    assert transition["technicalRange"] == "PoB 0.24.0 → PoB 0.25.0"
    assert report["clientGemTransition"] is None


def test_default_impact_prefers_previous_game_version_over_same_version_diff(
    tmp_path: Path,
) -> None:
    """최신 스냅샷이 직전 스냅샷과 같은 게임 버전(1.0→1.0)이면 전버전(0.5→1.0) diff를 기본 비교로 사용한다."""
    poe2 = tmp_path / "poe2"
    snap_0_5 = {
        "schemaVersion": 1,
        "game": "poe2",
        "categories": {
            "items": {
                "alpha-s-howl": {
                    "name": "Alpha's Howl",
                    "fields": {},
                    "lines": {"explicits": ["+80 to Spirit"]},
                }
            },
            "gems": {},
            "passives": {},
            "socketables": {},
        },
    }
    snap_1_0_new = {
        "schemaVersion": 1,
        "game": "poe2",
        "categories": {
            "items": {
                "alpha-s-howl": {
                    "name": "Alpha's Howl",
                    "fields": {},
                    "lines": {"explicits": ["+100 to Spirit"]},
                }
            },
            "gems": {},
            "passives": {},
            "socketables": {},
        },
    }
    meta_0_5 = {
        "snapshotId": "poe2-0.24.0-0_5",
        "label": "PoE2 0.5 · PoB 0.24.0",
        "pobVersion": "0.24.0",
        "treeVersion": "0_5",
        "capturedAt": 1796744141,
        **_write_gz(poe2 / "history" / "poe2-0.24.0-0_5.json.gz", snap_0_5),
    }
    meta_1_0_old = {
        "snapshotId": "poe2-0.24.0-1_0",
        "label": "PoE2 1.0 · PoB 0.24.0",
        "pobVersion": "0.24.0",
        "treeVersion": "1_0",
        "capturedAt": 1796985290,
        **_write_gz(poe2 / "history" / "poe2-0.24.0-1_0.json.gz", snap_1_0_new),
    }
    meta_1_0_new = {
        "snapshotId": "poe2-0.25.0-1_0",
        "label": "PoE2 1.0 · PoB 0.25.0",
        "pobVersion": "0.25.0",
        "treeVersion": "1_0",
        "capturedAt": 1797114940,
        **_write_gz(poe2 / "history" / "poe2-0.25.0-1_0.json.gz", snap_1_0_new),
    }
    history = {
        "schemaVersion": 1,
        "game": "poe2",
        "currentSnapshotId": meta_1_0_new["snapshotId"],
        "snapshots": [meta_0_5, meta_1_0_old, meta_1_0_new],
        # latestDiff는 1.0 → 1.0 동일 버전 비교(변경 0건)이지만 직전 게임 버전(0.5) 스냅샷이 존재한다.
        "latestDiff": {
            "schemaVersion": 1,
            "game": "poe2",
            "fromSnapshotId": meta_1_0_old["snapshotId"],
            "toSnapshotId": meta_1_0_new["snapshotId"],
            "fromLabel": meta_1_0_old["label"],
            "toLabel": meta_1_0_new["label"],
            "entries": [],
        },
        "clientGemDiff": None,
    }
    index_meta = _write_gz(
        poe2 / "index.json.gz",
        {
            "schemaVersion": 1,
            "game": "poe2",
            "items": [{"id": "alpha-s-howl", "name": "Alpha's Howl"}],
            "gems": [],
            "passives": [],
            "socketables": [],
        },
    )
    diff_names_meta = _write_gz(
        poe2 / "diff-names-ko.json.gz",
        {
            "schemaVersion": 1,
            "game": "poe2",
            "categories": {"items": {"Alpha's Howl": "우두머리의 울부짖음"}},
        },
    )
    hist_meta = _write_gz(poe2 / "history.json.gz", history)
    manifest = {
        "schemaVersion": 1,
        "game": "poe2",
        "files": {
            "index": index_meta,
            "history": hist_meta,
            "diffNamesKo": diff_names_meta,
        },
        "history": {"snapshots": history["snapshots"]},
    }
    (poe2 / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    store = DbStore(bundle_dir=tmp_path)

    report = build_patch_impact(_sample_state(), store)
    assert report["transition"]["fromSnapshotId"] == "poe2-0.24.0-0_5"
    assert report["transition"]["toSnapshotId"] == "poe2-0.25.0-1_0"
    assert [i["id"] for i in report["affected"]["items"]] == ["alpha-s-howl"]


@pytest.mark.parametrize("timestamp", [None, 1796985290])
def test_distinguishes_captures_with_shared_or_unknown_dates(
    tmp_path: Path, timestamp: int | None
) -> None:
    history = _history()
    for row in history["snapshots"]:
        row["treeVersion"] = "1_0"
        if timestamp is None:
            row.pop("capturedAt")
        else:
            row["capturedAt"] = timestamp
    history["clientGemDiff"]["overlayPolicy"] = {"targetGameVersion": "1.0.1"}
    report = build_patch_impact(_sample_state(), _make_db_store(tmp_path, history))
    assert (
        report["clientGemTransition"]["displayRangeKo"]
        == "PoE 2 1.0.1 클라이언트 실측 반영"
    )
    assert all(s["capturedAt"] == timestamp for s in report["snapshots"])
    for lang in ("Ko", "En"):
        display_range = report["transition"]["displayRange" + lang]
        assert "PoB" not in display_range
        start, end = display_range.split("(")[1].rstrip(")").split(" → ")
        assert start != end


def test_patch_impact_rejects_half_snapshot_pair(tmp_path: Path) -> None:
    store = _make_db_store(tmp_path)
    with pytest.raises(InvalidDbIdError):
        build_patch_impact(
            _sample_state(), store, from_snapshot="poe2-0.24.0-0_5", to_snapshot=None
        )


def test_patch_impact_returns_unavailable_cleanly_when_db_missing(
    tmp_path: Path,
) -> None:
    store = DbStore(bundle_dir=tmp_path)
    report = build_patch_impact(_sample_state(), store)
    assert report["available"] is False
    assert report["counts"]["total"] == 0
    assert report["measurability"]["unmodelledLineCount"] == 1


def test_patch_impact_http_endpoint_zero_worker_and_validation(
    tmp_path: Path,
) -> None:
    """GET /api/sessions/{sid}/patch-impact가 저장된 상태만으로 0-워커 응답하고 오류를 검증한다."""
    bundle_dir = tmp_path / "db"
    _make_db_store(bundle_dir)
    sessions_dir = tmp_path / "sessions"
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    # 저장된 세션 스냅샷 + SQLite 상태 캐시를 직접 넣어 Lua 엔진을 전혀 기동하지 않고 HTTP 경로를 검증한다.
    from pob_ai.web.session_store import SessionStore
    from pob_ai.web.sessions import WebSessionManager, _observe_tree

    persisted = SessionStore(sessions_dir)
    sid = "a" * 32
    state_payload = {
        **_sample_state(ascendancy="Master at Arms"),
        "sessionId": sid,
        "summary": {
            **_sample_state(ascendancy="Master at Arms")["summary"],
            "treeVersion": "1_0",
        },
    }
    observed = _observe_tree("poe2", "1_0")
    persisted.save(
        {
            "sessionId": sid,
            "revision": 1,
            "name": "Test Build",
            "game": "poe2",
            "summary": state_payload["summary"],
            "createdAt": 1_700_000_000.0,
            "updatedAt": 1_700_000_000.0,
            "xml": "<PathOfBuilding/>",
            "history": {"past": [], "future": []},
            "treeStamp": list(observed.content),
        },
        expected_revision=None,
    )
    raw_state = json.dumps(state_payload, ensure_ascii=False).encode("utf-8")
    storage_key = WebSessionManager._state_blob_storage_key(
        "poe2", "1_0", observed.content, "Test Build"
    )
    assert persisted.put_state_blob(
        sid,
        revision=1,
        cache_key=storage_key,
        etag="test-etag",
        gzipped=gzip.compress(raw_state),
    )

    def _forbid_engine(game: str) -> Any:
        raise AssertionError(f"patch-impact 조회에서 엔진이 기동되면 안 됩니다: {game}")

    app = create_app(
        ui_dist_dir=dist_dir,
        session_store_dir=sessions_dir,
        engine_factory=_forbid_engine,
        db_bundle_dir=bundle_dir,
    )
    with TestClient(app) as client:
        res = client.get(f"/api/sessions/{sid}/patch-impact")
        assert res.status_code == 200
        body = res.json()
        assert body["available"] is True
        assert body["transition"]["displayRangeKo"] == "PoE 2 0.5 → PoE 2 1.0"
        assert (
            body["clientGemTransition"]["displayRangeEn"]
            == "PoE 2 1.0 Client Gem Verification"
        )
        assert body["clientGemTransition"]["toLabel"] == "PoE2 1.0.0 (클라이언트 실측)"
        assert [g["id"] for g in body["affected"]["gems"]] == ["corrosion"]
        assert [i["id"] for i in body["affected"]["items"]] == ["alpha-s-howl"]
        assert body["counts"]["total"] == 3

        bad = client.get(f"/api/sessions/{sid}/patch-impact?from=poe2-0.24.0-0_5")
        assert bad.status_code == 400

        missing = client.get(
            "/api/sessions/00000000000000000000000000000000/patch-impact"
        )
        assert missing.status_code == 404
