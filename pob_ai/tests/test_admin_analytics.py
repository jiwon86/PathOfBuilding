from __future__ import annotations

import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier

import pytest

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.admin_engagement import parse_engagement
from pob_ai.web.http_policy import ClientLimits, UsageMetrics, is_bot_user_agent


DAY = 86400
MIDNIGHT = datetime(2026, 12, 10, tzinfo=timezone.utc).timestamp()


def test_desktop_download_windows_are_separate_from_app_activity(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)
    now = MIDNIGHT + 120
    for stamp, peer in (
        (now - 7 * DAY - 1, "expired"),
        (now - 7 * DAY, "week"),
        (now - DAY - 1, "older"),
        (now - DAY, "returning"),
        (MIDNIGHT - 1, "returning"),
        (MIDNIGHT, "returning"),
        (now - 1, "returning"),
        (now, ""),
        (now + 1, "future"),
    ):
        store.record(peer=peer, mobile=False, feature="desktop_download", now=stamp)
    for stamp in (now - 5, now):
        store.record(
            peer="app",
            mobile=False,
            desktop=True,
            feature="desktop_heartbeat",
            now=stamp,
        )

    overview = store.overview(now)
    app = overview["desktopApp"]
    assert app["downloadsToday"] == 3
    assert app["downloads24h"] == 5
    assert app["downloads7d"] == 7
    # 같은 방문자도 UTC 날짜가 바뀌면 다른 익명 키를 쓴다. 주소가 없어도 건수는 센다.
    assert app["downloadUv24h"] == 2
    assert app["downloadUv7d"] == 4
    assert app["uv24h"] == app["uv7d"] == 1
    assert app["events24h"] == app["events7d"] == 2
    assert overview["summary"]["pv7d"] == 0
    features = {row["name"]: row for row in overview["features"]}
    assert features["desktop_download"]["count24h"] == app["downloads24h"]
    assert features["desktop_download"]["count7d"] == app["downloads7d"]
    assert features["desktop_heartbeat"]["count24h"] == 2


def test_utc_series_rolling_windows_and_successful_activity(tmp_path: Path) -> None:
    directory = tmp_path / "usage"
    store = AnalyticsStore(directory)
    now = MIDNIGHT + 120
    store.record(peer="miss", mobile=False, status=404, now=now)
    assert not directory.exists()
    empty = store.overview(now)
    assert empty["activeVisitors5m"] == 0
    assert set(empty["summary"].values()) == {0}
    assert len(empty["hourly"]) == 24 and len(empty["daily"]) == 14
    assert empty["hourly"][0]["hour"] == "2026-12-09T01:00:00Z"
    assert empty["daily"][0]["date"] == "2026-11-27"

    for offset, peer in ((7 * DAY + 0.01, "old"), (7 * DAY, "week")):
        store.record(
            peer=peer, mobile=False, pageview=True, feature="feedback", now=now - offset
        )
    store.record(
        peer="outside", mobile=False, pageview=True, feature="new", now=now - DAY - 0.01
    )
    store.record(
        peer="boundary", mobile=False, feature="sin_ask", game="poe2", now=now - DAY
    )
    store.record(
        peer="returning",
        mobile=True,
        pageview=True,
        feature="import",
        game="poe1",
        now=MIDNIGHT - 0.0001,
    )
    store.record(peer="returning", mobile=False, pageview=True, now=MIDNIGHT)
    store.record(
        peer="returning",
        mobile=True,
        feature="recommend",
        game="poe2",
        now=MIDNIGHT + 30,
    )
    store.record(peer="returning", mobile=True, pageview=True, now=MIDNIGHT + 50)
    store.record(peer="editor", mobile=False, game="poe1", now=now - 20)
    store.record(
        peer="", mobile=True, feature="share_restore", game="poe1", now=now - 10
    )
    for status in (302, 404, 429, 503):
        store.record(
            peer="failed",
            mobile=True,
            pageview=True,
            feature="recommend",
            game="poe1",
            status=status,
            now=now - 5,
        )
    store.record(peer="future", mobile=True, pageview=True, now=now + 1)

    overview = AnalyticsStore(directory).overview(now)
    assert overview["activeVisitors5m"] == 3
    assert overview["summary"] == {
        "todayUv": 2,
        "todayPv": 2,
        "uv24h": 4,
        "pv24h": 3,
        "uv7d": 6,
        "pv7d": 5,
        "mobileRatioPct": 50.0,
        "desktopRatioPct": 0.0,
        "poe1Events": 2,
        "poe2Events": 2,
        "rateLimit429_24h": 1,
        "errors5xx_24h": 1,
        "hoverBusy503_24h": 0,
        "unexpectedErrors5xx_24h": 1,
        "busy503_24h": 1,
        "failed5xx_24h": 0,
        "translateBusy503_24h": 0,
    }
    assert overview["hourly"][-2:] == [
        {
            "hour": "2026-12-09T23:00:00Z",
            "uv": 1,
            "pv": 1,
            "recommends": 0,
            "imports": 1,
        },
        {
            "hour": "2026-12-10T00:00:00Z",
            "uv": 2,
            "pv": 2,
            "recommends": 1,
            "imports": 0,
        },
    ]
    assert overview["daily"][-2:] == [
        {"date": "2026-12-09", "uv": 3, "pv": 2, "recommends": 0, "imports": 1},
        {"date": "2026-12-10", "uv": 2, "pv": 2, "recommends": 1, "imports": 0},
    ]
    assert [
        {key: row[key] for key in ("name", "count24h", "count7d")}
        for row in overview["features"]
    ] == [
        {"name": "import", "count24h": 1, "count7d": 1},
        {"name": "new", "count24h": 0, "count7d": 1},
        {"name": "recommend", "count24h": 1, "count7d": 1},
        {"name": "sin_ask", "count24h": 1, "count7d": 1},
        {"name": "feedback", "count24h": 0, "count7d": 1},
        {"name": "share_restore", "count24h": 1, "count7d": 1},
        {"name": "item_compare", "count24h": 0, "count7d": 0},
        {"name": "item_compare_slots", "count24h": 0, "count7d": 0},
        {"name": "overlay_compare", "count24h": 0, "count7d": 0},
        {"name": "overlay_price_check", "count24h": 0, "count7d": 0},
        {"name": "overlay_craft_upside", "count24h": 0, "count7d": 0},
        {"name": "overlay_session", "count24h": 0, "count7d": 0},
        {"name": "desktop_login", "count24h": 0, "count7d": 0},
        {"name": "desktop_heartbeat", "count24h": 0, "count7d": 0},
        {"name": "desktop_download", "count24h": 0, "count7d": 0},
        {"name": "overlay_passive_guide", "count24h": 0, "count7d": 0},
        {"name": "overlay_build_export", "count24h": 0, "count7d": 0},
        {"name": "craft_import", "count24h": 0, "count7d": 0},
    ]
    by_feature = {row["name"]: row for row in overview["features"]}
    assert by_feature["new"]["uv24h"] == 0
    assert by_feature["new"]["uv7d"] == 1
    assert by_feature["share_restore"]["uv7d"] == 0  # No peer.
    assert by_feature["recommend"]["uv24h"] == 1


def test_engagement_distinct_visitors_windows_and_retention(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path)
    now = MIDNIGHT + 120
    for stamp in (now - DAY - 1, now - 10, now):
        store.record(peer="a", mobile=False, feature="import", now=stamp)
        store.record_engagement(
            peer="a",
            samples=parse_engagement(
                {
                    "tree": {"views": 2, "activeMs": 3200},
                    "skills": {"views": 1, "activeMs": 500},
                }
            ),
            now=stamp,
        )
    store.record_engagement(
        peer="b",
        samples=parse_engagement({"site": {"views": 0, "activeMs": 1000}}),
        now=now,
    )
    store.record_engagement(
        peer="c",
        samples=parse_engagement({"tree": {"views": 1, "activeMs": 0}}),
        now=now,
    )
    overview = store.overview(now)
    assert overview["summary"]["pv24h"] == 0
    assert overview["summary"]["uv24h"] == 1
    assert overview["features"][0] == {
        "name": "import",
        "count24h": 2,
        "count7d": 3,
        "uv24h": 1,
        "uv7d": 2,
    }
    usage = overview["engagement"]
    assert usage["activeUv24h"] == 2
    assert usage["activeMs24h"] == 8400
    assert usage["activeUv7d"] == 3
    assert usage["activeMs7d"] == 12100
    tabs = {row["screen"]: row for row in usage["tabs"]}
    assert tabs["tree"] == {
        "screen": "tree",
        "views24h": 5,
        "uv24h": 2,
        "activeMs24h": 6400,
        "views7d": 7,
        "uv7d": 3,
        "activeMs7d": 9600,
    }
    assert tabs["skills"]["views24h"] == 2
    assert tabs["items"]["views7d"] == 0
    assert store.overview(now + 8 * DAY)["engagement"]["activeMs7d"] == 0
    store.overview(now + 15 * DAY)
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        assert db.execute("SELECT COUNT(*) FROM engagement").fetchone() == (0,)


def test_legacy_errors_and_only_marked_503s_are_split_without_visitor_data(
    tmp_path: Path,
) -> None:
    now = MIDNIGHT + 300
    path = tmp_path / "analytics.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE events (
            occurred_at REAL NOT NULL, day INTEGER NOT NULL, visitor BLOB,
            mobile INTEGER NOT NULL, pageview INTEGER NOT NULL, feature TEXT, game TEXT, error INTEGER
        )""")
        db.execute(
            "INSERT INTO events VALUES (?, ?, NULL, 0, 0, NULL, NULL, 500)",
            (now, MIDNIGHT),
        )
    store = AnalyticsStore(tmp_path)
    for status, marked, stamp in (
        (503, True, now - DAY - 1),
        (503, True, now - DAY),
        (503, False, now),
        (500, True, now),
        (502, False, now),
        (429, False, now),
    ):
        store.record(
            peer="example.invalid",
            mobile=True,
            status=status,
            hover_busy=marked,
            now=stamp,
        )
    summary = AnalyticsStore(tmp_path).overview(now)["summary"]
    assert summary["errors5xx_24h"] == 5
    assert summary["unexpectedErrors5xx_24h"] == 4
    assert summary["hoverBusy503_24h"] == summary["rateLimit429_24h"] == 1
    # Every 503 is a refusal for want of a slot; the legacy row, a 500 and a 502 failed.
    assert summary["busy503_24h"] == 2
    assert summary["failed5xx_24h"] == 3
    # 표시가 없던 예전 기록과 호버 거절은 번역 대기열 거절로 세지 않는다.
    assert summary["translateBusy503_24h"] == 0
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(
            "SELECT error, hover_busy, busy, translate_busy FROM events WHERE rowid = 1"
        ).fetchone() == (500, 0, 0, 0)
        assert db.execute(
            "SELECT count(visitor), sum(mobile) FROM events"
        ).fetchone() == (0, 0)


def test_visitor_rotation_retirement_and_private_storage(tmp_path: Path) -> None:
    directory = tmp_path / "private"
    store = AnalyticsStore(directory)
    path = directory / "analytics.sqlite3"
    peer = "198.51.100.190"
    private_url = "/private/test-session?token=private-test-token"
    store.record(peer=peer, mobile=True, pageview=True, now=MIDNIGHT - 1)
    store.record(peer=peer, mobile=False, feature="new", now=MIDNIGHT + 1)
    # The last pre-midnight response may arrive after the first response on the new day.
    AnalyticsStore(directory).record(peer=peer, mobile=False, now=MIDNIGHT - 0.5)
    store.record(
        peer=private_url,
        mobile=True,
        feature=private_url,
        game=private_url,
        status=502,
        now=MIDNIGHT + 2,
    )
    with pytest.raises(ValueError, match="Unknown analytics feature"):
        store.record(peer=peer, mobile=True, feature=private_url, now=MIDNIGHT + 2)
    with pytest.raises(ValueError, match="Unknown analytics game"):
        store.record(peer=peer, mobile=True, game=private_url, now=MIDNIGHT + 2)

    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        secrets = [key for (key,) in db.execute("SELECT secret FROM daily_keys")]
        assert len(set(secrets)) == 2 and all(len(key) == 32 for key in secrets)
        ids = [
            r[0] for r in db.execute("SELECT visitor FROM events ORDER BY occurred_at")
        ]
        assert ids[0] == ids[1] and ids[1] != ids[2]
        assert len(ids[0]) == 32 and len(ids[2]) == 32 and ids[3] is None
        for file in directory.glob("analytics.sqlite3*"):
            contents = file.read_bytes()
            assert (
                peer.encode() not in contents and private_url.encode() not in contents
            )
            if os.name == "posix":
                assert file.stat().st_mode & 0o077 == 0
    if os.name == "posix":
        assert directory.stat().st_mode & 0o077 == 0

    historical = store.overview(MIDNIGHT + 2 * DAY)
    assert historical["summary"]["uv7d"] == 2
    assert historical["activeVisitors5m"] == 0
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM daily_keys WHERE secret IS NOT NULL"
        ).fetchone() == (0,)
    with pytest.raises(ValueError, match="retained daily visitor keys"):
        store.record(peer=peer, mobile=True, now=MIDNIGHT + 10)
    store.record(peer=peer, mobile=True, status=429, now=MIDNIGHT + 10)
    historical = store.overview(MIDNIGHT + 10)
    assert historical["summary"]["rateLimit429_24h"] == 1
    assert historical["summary"]["uv24h"] == 2


def test_idle_dashboard_prunes_old_observations_and_keeps_fourteen_days(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)
    store.record(peer="old", mobile=True, pageview=True, now=MIDNIGHT - 0.01)
    store.record(peer="retained", mobile=False, feature="sin_ask", now=MIDNIGHT)
    store.record(peer="old", mobile=False, status=500, now=MIDNIGHT + 2)
    oldest_displayed = store.overview(MIDNIGHT + 13 * DAY)["daily"][0]
    assert oldest_displayed == {
        "date": "2026-12-10",
        "uv": 1,
        "pv": 0,
        "recommends": 0,
        "imports": 0,
    }
    store.overview(MIDNIGHT + 14 * DAY + 1)
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        assert db.execute(
            "SELECT occurred_at FROM events ORDER BY occurred_at"
        ).fetchall() == [(MIDNIGHT,), (MIDNIGHT + 2,)]
    later = AnalyticsStore(tmp_path).overview(MIDNIGHT + 15 * DAY)
    assert set(later["summary"].values()) == {0}
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        assert db.execute("SELECT COUNT(*) FROM events").fetchone() == (0,)
    with pytest.raises(ValueError, match="retention window"):
        store.record(peer="", mobile=False, status=500, now=MIDNIGHT)


def test_concurrent_stores_share_one_daily_key_and_do_not_lose_events(
    tmp_path: Path,
) -> None:
    workers = 8
    ready = Barrier(workers)
    stores = [AnalyticsStore(tmp_path) for _ in range(workers)]

    def record(index: int) -> None:
        ready.wait(timeout=10)
        stores[index].record(
            peer="shared", mobile=bool(index % 2), feature="import", now=MIDNIGHT
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(record, range(workers)))
    store = AnalyticsStore(tmp_path)
    store.record(peer="shared", mobile=False, feature="import", now=MIDNIGHT + 1)
    latest = store.overview(MIDNIGHT + 301)
    assert latest["activeVisitors5m"] == latest["summary"]["uv24h"] == 1
    assert latest["summary"]["mobileRatioPct"] == 100.0
    assert latest["features"][0]["count24h"] == workers + 1
    assert store.overview(MIDNIGHT + 301.01)["activeVisitors5m"] == 0


def test_only_translation_queue_503s_count_as_translation_busy(tmp_path: Path) -> None:
    now = MIDNIGHT + 300
    store = AnalyticsStore(tmp_path)
    for status, translate, hover, stamp in (
        # 임시 번역 대기열이 가득 차 거절한 503: 지난 24시간(경계 포함) 안이면 센다.
        (503, True, False, now),
        (503, True, False, now - DAY),
        (503, True, False, now - DAY - 1),
        # 워커·호버 미리보기 거절은 busy503에만 들어간다.
        (503, False, False, now),
        (503, False, True, now),
        # 503이 아니면 표시가 붙어 와도 번역 대기열 거절로 세지 않는다.
        (500, True, False, now),
        (502, True, False, now),
        (429, True, False, now),
        (200, True, False, now),
    ):
        store.record(
            peer="example.invalid",
            mobile=False,
            status=status,
            hover_busy=hover,
            translate_busy=translate,
            now=stamp,
        )
    summary = AnalyticsStore(tmp_path).overview(now)["summary"]
    assert summary["translateBusy503_24h"] == 2
    assert summary["busy503_24h"] == 4
    assert summary["hoverBusy503_24h"] == 1
    assert summary["failed5xx_24h"] == 2
    assert summary["errors5xx_24h"] == 6
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        # 저장된 표시도 503 세 건(24시간 밖 한 건 포함)에만 붙는다.
        assert db.execute("SELECT SUM(translate_busy) FROM events").fetchone() == (3,)


def test_usage_metrics_passes_the_translation_queue_mark(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path)

    async def translate(request: Request) -> JSONResponse:
        # server.py의 번역 엔드포인트처럼 대기열 초과로 거절할 때 표시를 남긴다.
        request.state.analytics_translate_busy = True
        return JSONResponse({"error": "busy"}, status_code=503)

    async def worker(_request: Request) -> JSONResponse:
        return JSONResponse({"error": "busy"}, status_code=503)

    app = Starlette(
        routes=[
            Route("/translate", translate, methods=["POST"]),
            Route("/worker", worker, methods=["POST"]),
        ],
        middleware=[
            Middleware(
                UsageMetrics,
                store=store,
                limits=ClientLimits(public_mode=False, trusted_proxies=()),
            )
        ],
    )
    with TestClient(app) as client:
        assert client.post("/translate").status_code == 503
        assert client.post("/worker").status_code == 503
    summary = store.overview()["summary"]
    assert summary["busy503_24h"] == 2
    assert summary["translateBusy503_24h"] == 1


def test_db_views_and_fetches_aggregation_top_items_and_beacon_miss(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)
    now = MIDNIGHT + 3600

    # 빈 상태에서도 화면 섹션과 API 자원은 각각 고정 순서로 제공한다.
    empty_db = store.overview(now)["dbUsage"]
    assert empty_db["firstObservedAt"] is None
    assert [s["section"] for s in empty_db["sections"]] == [
        "items",
        "gems",
        "classes",
        "passives",
        "socketables",
        "affixes",
        "history",
    ]
    assert [f["resource"] for f in empty_db["fetches"]] == [
        "index",
        "items",
        "gems",
        "socketables",
        "affixes",
        "history",
        "diff",
    ]
    assert len(empty_db["hourly"]) == 24 and len(empty_db["daily"]) == 14
    assert empty_db["topItems"] == []

    # 7일 이내(24h 밖) + 24h 이내 + 자정 넘긴 동일 peer 방문자-일 UV 확인
    store.record_db_view(
        peer="alice",
        mobile=False,
        game="poe2",
        section="gems",
        event="detail",
        item_id="arc",
        now=now - 3 * DAY,
    )
    store.record_db_view(
        peer="alice",
        mobile=True,
        game="poe2",
        section="gems",
        event="list",
        now=MIDNIGHT - 60,
    )
    store.record_db_view(
        peer="alice",
        mobile=True,
        game="poe2",
        section="gems",
        event="detail",
        item_id="arc",
        now=now - 30,
    )
    store.record_db_view(
        peer="bob",
        mobile=False,
        game="poe1",
        section="items",
        event="detail",
        item_id="mageblood",
        now=now - 20,
    )
    # 패치 비교 detail은 topItems에서 제외되고 history detail로만 집계된다.
    store.record_db_view(
        peer="bob",
        mobile=False,
        game="poe2",
        section="history",
        event="detail",
        item_id="poe2-0.15.0-0_4..poe2-0.24.0-0_5",
        now=now - 10,
    )

    # 서버 관측: alice는 비컨 있음, carol은 비컨 없음 → beaconMissPct24h == 50.0%
    store.record_db_fetch(
        peer="alice", game="poe2", resource="index", status=200, now=now - 25
    )
    store.record_db_fetch(
        peer="alice", game="poe2", resource="gems", status=304, now=now - 15
    )
    store.record_db_fetch(
        peer="carol", game="poe2", resource="index", status=200, now=now - 5
    )
    # 404 등 200·304 외 상태는 무시한다.
    store.record_db_fetch(
        peer="carol", game="poe2", resource="gems", status=404, now=now - 1
    )

    labels = {
        ("poe2", "gems", "arc"): ("Arc", "연쇄 번개"),
        ("poe1", "items", "mageblood"): ("Mageblood", "마법사의 피"),
    }
    db_usage = AnalyticsStore(tmp_path).overview(
        now,
        db_label_resolver=lambda g, s, i: labels.get((g, s, i)),
    )["dbUsage"]

    assert db_usage["firstObservedAt"] is not None
    assert db_usage["summary"] == {
        "todayViews": 3,
        "todayUv": 2,
        "views24h": 4,
        "uv24h": 3,  # alice(전날) + alice(오늘) + bob(오늘)
        "list24h": 1,
        "detail24h": 3,
        "views7d": 5,
        "uv7d": 4,
        "poe1Views24h": 1,
        "poe2Views24h": 3,
        "fetches24h": 3,
        "fetches304_24h": 1,
        "fetches7d": 3,
        "beaconMissPct24h": 50.0,
    }
    gems_sec = next(s for s in db_usage["sections"] if s["section"] == "gems")
    assert gems_sec == {
        "section": "gems",
        "views24h": 2,
        "list24h": 1,
        "detail24h": 1,
        "uv24h": 2,
        "views7d": 3,
        "poe1Views24h": 0,
        "poe2Views24h": 2,
    }
    assert db_usage["topItems"] == [
        {
            "game": "poe2",
            "section": "gems",
            "id": "arc",
            "name": "Arc",
            "nameKo": "연쇄 번개",
            "views24h": 1,
            "views7d": 2,
        },
        {
            "game": "poe1",
            "section": "items",
            "id": "mageblood",
            "name": "Mageblood",
            "nameKo": "마법사의 피",
            "views24h": 1,
            "views7d": 1,
        },
    ]
    index_fetch = next(f for f in db_usage["fetches"] if f["resource"] == "index")
    assert index_fetch["count24h"] == 2 and index_fetch["notModified24h"] == 0
    gems_fetch = next(f for f in db_usage["fetches"] if f["resource"] == "gems")
    assert gems_fetch["count24h"] == 1 and gems_fetch["notModified24h"] == 1


def test_db_usage_validation_privacy_and_fourteen_day_pruning(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path)
    peer = "198.51.100.77"
    with pytest.raises(ValueError, match="game"):
        store.record_db_view(
            peer=peer,
            mobile=False,
            game="poe3",
            section="items",
            event="list",
            now=MIDNIGHT,
        )
    with pytest.raises(ValueError, match="section"):
        store.record_db_view(
            peer=peer,
            mobile=False,
            game="poe2",
            section="other",
            event="list",
            now=MIDNIGHT,
        )
    with pytest.raises(ValueError, match="item_id"):
        store.record_db_view(
            peer=peer,
            mobile=False,
            game="poe2",
            section="gems",
            event="list",
            item_id="arc",
            now=MIDNIGHT,
        )
    for bad_id in (
        "arc\nsecret",
        "abc\u0085",
        "abc\u009b",
        "abc\u202e",
        "abc\u200b",
        " spark",
        "a" * 161,
    ):
        with pytest.raises(ValueError, match="item_id"):
            store.record_db_view(
                peer=peer,
                mobile=False,
                game="poe2",
                section="gems",
                event="detail",
                item_id=bad_id,
                now=MIDNIGHT,
            )
    with pytest.raises(ValueError, match="resource"):
        store.record_db_fetch(
            peer=peer, game="poe2", resource="secret", status=200, now=MIDNIGHT
        )

    store.record_db_view(
        peer=peer,
        mobile=False,
        game="poe2",
        section="gems",
        event="detail",
        item_id="arc",
        now=MIDNIGHT,
    )
    store.record_db_fetch(
        peer=peer, game="poe2", resource="index", status=200, now=MIDNIGHT
    )
    for file in tmp_path.glob("analytics.sqlite3*"):
        assert peer.encode() not in file.read_bytes()

    # 14일 회전 후 db_views와 db_fetches 모두 삭제된다.
    store.overview(MIDNIGHT + 15 * DAY)
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        assert db.execute("SELECT COUNT(*) FROM db_views").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM db_fetches").fetchone() == (0,)


def test_country_analytics_tracks_windows_ranking_overseas_ratio_and_recent_log(
    tmp_path: Path,
) -> None:
    now = MIDNIGHT + 3600
    path = tmp_path / "analytics.sqlite3"
    # 구 스키마(country 열 없음)에서도 자동 마이그레이션되어야 한다.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE events (
            occurred_at REAL NOT NULL, day INTEGER NOT NULL, visitor BLOB,
            mobile INTEGER NOT NULL, pageview INTEGER NOT NULL, feature TEXT, game TEXT, error INTEGER
        )""")
        db.execute(
            "INSERT INTO events VALUES (?, ?, NULL, 0, 1, NULL, 'poe2', NULL)",
            (now - 600, MIDNIGHT),
        )

    store = AnalyticsStore(tmp_path)
    empty_countries = store.overview(now)["countries"]
    assert empty_countries["firstObservedAt"] is None
    assert empty_countries["ranking"] == []
    assert empty_countries["recent"] == []
    assert empty_countries["summary"]["countries24h"] == 0

    # 잘못된 국가 코드는 거부한다.
    with pytest.raises(ValueError, match="Unknown analytics country"):
        store.record(
            peer="bad", mobile=False, pageview=True, country="KOR", now=now - 10 * DAY
        )

    # 10일 전(14일 범위) → 3일 전(7일 범위) → 24시간/오늘/5분 활성 순서로 기록
    store.record(
        peer="de-old",
        mobile=False,
        pageview=True,
        game="poe2",
        country="de",
        now=now - 10 * DAY,
    )
    store.record(
        peer="jp-week",
        mobile=True,
        pageview=True,
        feature="import",
        game="poe2",
        country="JP",
        now=now - 3 * DAY,
    )
    # XX(Cloudflare 미확인)은 None으로 정규화한다.
    store.record(
        peer="unknown", mobile=False, pageview=True, country="XX", now=now - 500
    )
    store.record(
        peer="kr-1",
        mobile=False,
        pageview=True,
        game="poe2",
        country="KR",
        now=now - 120,
    )
    store.record(
        peer="kr-2",
        mobile=True,
        feature="recommend",
        game="poe2",
        country="KR",
        now=now - 60,
    )
    store.record(
        peer="us-1",
        mobile=False,
        pageview=True,
        feature="new",
        game="poe1",
        country="US",
        now=now - 30,
    )
    store.record(
        peer="tor-1",
        mobile=False,
        pageview=True,
        country="T1",
        now=now - 400,
    )
    # 오류 응답(429/500)은 국가를 저장하지 않는다.
    store.record(
        peer="err-1",
        mobile=False,
        status=500,
        country="FR",
        now=now - 5,
    )

    countries = AnalyticsStore(tmp_path).overview(now)["countries"]
    summary = countries["summary"]
    assert countries["firstObservedAt"] is not None
    assert summary["activeCountries5m"] == 2  # KR, US
    assert summary["countriesToday"] == 3  # KR, US, T1
    assert summary["countries24h"] == 3
    assert summary["countries7d"] == 4  # + JP
    assert summary["countries14d"] == 5  # + DE
    assert summary["trackedUv24h"] == 4  # kr-1, kr-2, us-1, tor-1
    assert summary["overseasRatioPct24h"] == 50.0  # us-1, tor-1 out of 4
    assert summary["overseasRatioPct7d"] == 60.0  # + jp-week -> 3 out of 5

    ranking = {row["code"]: row for row in countries["ranking"]}
    assert [row["code"] for row in countries["ranking"][:3]] == ["KR", "T1", "US"]
    assert "FR" not in ranking
    assert ranking["KR"]["uv24h"] == 2
    assert ranking["KR"]["active5m"] == 2
    assert ranking["KR"]["sharePct24h"] == 50.0
    assert ranking["KR"]["poe2Events24h"] == 2
    assert ranking["US"]["uv24h"] == 1
    assert ranking["US"]["todayPv"] == 1
    assert ranking["US"]["poe1Events24h"] == 1
    assert ranking["DE"]["uv14d"] == 1 and ranking["DE"]["uv7d"] == 0

    recent = countries["recent"]
    assert len(recent) == 6
    assert recent[0]["country"] == "US" and recent[0]["action"] == "new"
    assert recent[1]["country"] == "KR" and recent[1]["action"] == "recommend"
    assert recent[1]["mobile"] is True
    assert recent[2]["country"] == "KR" and recent[2]["action"] == "pageview"

    # 14일 보존 기간 경과 후 국가 기록도 자동 정리된다.
    expired = store.overview(now + 15 * DAY)["countries"]
    assert expired["ranking"] == [] and expired["recent"] == []


def test_usage_metrics_trusts_cf_ipcountry_only_from_trusted_proxy(
    tmp_path: Path,
) -> None:
    async def page(request: Request) -> JSONResponse:
        request.state.pageview = True
        return JSONResponse({"ok": True})

    # 1) 신뢰 프록시 미설정 시 외부 클라이언트의 CF-IPCountry 위조 헤더를 무시한다.
    untrusted_store = AnalyticsStore(tmp_path / "untrusted")
    untrusted_app = Starlette(
        routes=[Route("/", page)],
        middleware=[
            Middleware(
                UsageMetrics,
                store=untrusted_store,
                limits=ClientLimits(public_mode=True, trusted_proxies=()),
            )
        ],
    )
    with TestClient(untrusted_app) as client:
        assert client.get("/", headers={"CF-IPCountry": "US"}).status_code == 200
    assert untrusted_store.overview()["countries"]["ranking"] == []

    # 2) 신뢰 프록시(127.0.0.1/32, TestClient 기본 client=("testclient", ...)->127.0.0.1 지정)에서는 정상 수집한다.
    trusted_store = AnalyticsStore(tmp_path / "trusted")
    trusted_app = Starlette(
        routes=[Route("/", page)],
        middleware=[
            Middleware(
                UsageMetrics,
                store=trusted_store,
                limits=ClientLimits(
                    public_mode=True, trusted_proxies=("127.0.0.1/32",)
                ),
            )
        ],
    )
    with TestClient(trusted_app, client=("127.0.0.1", 50000)) as client:
        assert client.get("/", headers={"CF-IPCountry": "jp"}).status_code == 200
        assert client.get("/", headers={"CF-IPCountry": "XX"}).status_code == 200
        assert client.get("/", headers={"CF-IPCountry": "INVALID"}).status_code == 200
    countries = trusted_store.overview()["countries"]
    assert [row["code"] for row in countries["ranking"]] == ["JP"]
    assert len(countries["recent"]) == 1 and countries["recent"][0]["country"] == "JP"


def test_is_bot_user_agent_distinguishes_crawlers_from_real_browsers() -> None:
    bot_agents = (
        "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.6778.135 Mobile Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        "Mozilla/5.0 (compatible; Google-InspectionTool/1.0;)",
        "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
        "Mozilla/5.0 (compatible; Yeti/1.1; +https://naver.me/spd)",
        "Mozilla/5.0 (compatible; YandexBot/3.0; +http://yandex.com/bots)",
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)",
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)",
        "Mozilla/5.0 (Linux; Android 5.0) AppleWebKit/537.36 (KHTML, like Gecko) Mobile Safari/537.36 (compatible; Bytespider; spider-feedback@bytedance.com)",
        "Mozilla/5.0 (compatible; AhrefsBot/7.0; +http://ahrefs.com/robot/)",
        "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)",
        "kakaotalk-scrap/1.0",
        "curl/8.7.1",
        "curl_cffi/0.13",
        "Selenium/4.30",
        "Mozilla/5.0 Chrome/131.0 ChromeDriver/131.0",
        "okhttp/4.12.0",
        "axios/1.8.4",
        "Java/21.0.4",
        "libwww-perl/6.76",
        "Python-urllib/3.13",
        "colly - https://github.com/gocolly/colly",
    )
    for ua in bot_agents:
        assert is_bot_user_agent(ua) is True, ua

    real_agents = (
        "",
        None,
        "testclient",
        "POB-AGENT-Desktop/1.2.3 (MainWindow) okhttp/4.12",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
        "Mozilla/5.0 (Linux; Android 14; SM-S928N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36 NAVER(inapp; search; 2000; 12.11.0)",
        "Mozilla/5.0 (Linux; Android 13; KAKAOTALK 24.9.1) AppleWebKit/537.36",
        "Mozilla/5.0 (Linux; Android 12; CUBOT KINGKONG 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Whale/3.24.223.21 Chrome/120.0.0.0 Safari/537.36",
    )
    for ua in real_agents:
        assert is_bot_user_agent(ua) is False, ua


def test_bot_hits_excluded_from_human_metrics_and_counted_separately(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)

    async def page(request: Request) -> JSONResponse:
        request.state.pageview = True
        return JSONResponse({"ok": True})

    async def db_fetch(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    async def boom(_request: Request) -> JSONResponse:
        return JSONResponse({"error": "fail"}, status_code=500)

    app = Starlette(
        routes=[
            Route("/", page),
            Route("/api/db/poe2/items/rain-of-splinters", db_fetch),
            Route("/boom", boom),
        ],
        middleware=[
            Middleware(
                UsageMetrics,
                store=store,
                limits=ClientLimits(
                    public_mode=True, trusted_proxies=("127.0.0.1/32",)
                ),
            )
        ],
    )
    googlebot_mobile_ua = (
        "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36 "
        "(compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
    )
    human_desktop_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        # 봇의 페이지뷰·DB fetch는 인간 UV/PV/국가/모바일 통계에서 제외된다.
        assert (
            client.get(
                "/", headers={"User-Agent": googlebot_mobile_ua, "CF-IPCountry": "US"}
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/api/db/poe2/items/rain-of-splinters",
                headers={"User-Agent": googlebot_mobile_ua, "CF-IPCountry": "US"},
            ).status_code
            == 200
        )
        # 봇 요청이라도 5xx/429 운영 오류는 계속 장애 카운트에 남는다.
        assert (
            client.get(
                "/boom",
                headers={"User-Agent": googlebot_mobile_ua, "CF-IPCountry": "US"},
            ).status_code
            == 500
        )
        # 실제 해외 유저 1명 (RU 데스크톱)
        assert (
            client.get(
                "/", headers={"User-Agent": human_desktop_ua, "CF-IPCountry": "RU"}
            ).status_code
            == 200
        )

    overview = store.overview()
    assert overview["activeVisitors5m"] == 1
    assert overview["summary"]["todayUv"] == 1
    assert overview["summary"]["todayPv"] == 1
    assert overview["summary"]["mobileRatioPct"] == 0.0
    assert overview["summary"]["errors5xx_24h"] == 1
    assert overview["dbUsage"]["summary"]["fetches24h"] == 0
    assert [row["code"] for row in overview["countries"]["ranking"]] == ["RU"]
    assert overview["bots"] == {
        "today": 2,
        "hits24h": 2,
        "hits7d": 2,
        "pageviews24h": 1,
        "dbViews24h": 0,
        "dbFetches24h": 1,
    }

    with pytest.raises(ValueError, match="Unknown bot hit kind"):
        store.record_bot_hit(kind="unknown")

    # 14일 회전 후 bot_hits도 함께 정리된다.
    expired = store.overview(time.time() + 15 * DAY)
    assert expired["bots"]["hits7d"] == 0
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        assert db.execute("SELECT COUNT(*) FROM bot_hits").fetchone() == (0,)
