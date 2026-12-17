"""외부 요청이나 PoB 워커 없이 정복전 수집부터 공개 API까지 검증한다."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import httpx
import pytest
from starlette.testclient import TestClient

from pob_ai.web.server import create_app
from pob_ai.web.war_service import WarService
from pob_ai.web.war_store import WarStore


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _castles(at: datetime) -> list[dict[str, Any]]:
    # 두 성채가 참조하는 미점령 79번은 원본 응답에 없다.
    return [
        {
            "index": index,
            "block_x": x,
            "block_y": y,
            "adjacent_castle_indices": adjacent,
            "faction": "Karui" if index == 2 else "Ezomyte",
            "account": "Beta#0002" if index == 2 else "Alpha#0001",
            "captured": _iso(at - timedelta(hours=3 - index)),
            "relative_strength": 0.747269,
            "commanders": commanders,
            "flags": {"UnderAttack": True} if index == 0 else {},
        }
        for index, x, y, adjacent, commanders in (
            (0, -4, 2, [1, 2, 79], 25),
            (1, 0, 0, [0], 10),
            (2, 2, 8, [0, 79], 50),
        )
    ]


def test_war_neutral_coords_captures_and_sieges(tmp_path: Path) -> None:
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    rows = _castles(now)

    async def fetch() -> dict[str, Any]:
        return {"meta": {"last_update": _iso(now)}, "data": rows}

    path = tmp_path / "war.sqlite3"
    store = WarStore(path)
    service = WarService(store, fetcher=fetch, clock=lambda: now)
    assert asyncio.run(service.poll_once())
    state = asyncio.run(service.state())
    assert state["factions"] == {"Ezomyte": 2, "Karui": 1, "Maraketh": 0, "Neutral": 1}
    meta = state["meta"]
    assert meta["lastUpdate"] == _iso(now)
    assert (meta["totalCastles"], meta["capturedCastles"]) == (4, 3)
    assert (meta["frontlineCount"], meta["interiorCount"]) == (2, 1)
    assert (meta["underAttackCount"], meta["totalCommanders"]) == (1, 85)
    castles = {row["index"]: row for row in state["castles"]}
    assert castles[0]["isFrontline"] and not castles[1]["isFrontline"]
    assert castles[0]["enemyNeighborCount"] == castles[0]["friendlyNeighborCount"] == 1
    neutral = castles[79]
    assert neutral["isNeutral"] and neutral["isEstimatedCoords"]
    assert (neutral["blockX"], neutral["blockY"]) == (-1, 5)
    assert sorted(neutral["adjacentIndices"]) == [0, 2]
    assert neutral["account"] is None and neutral["captured"] is None
    assert state["recentEvents"] == []
    assert state["lords"][0]["account"] == "Alpha#0001"
    assert state["lords"][0]["totalCommanders"] == 35
    assert state["lords"][0]["underAttackCount"] == 1
    assert [row["index"] for row in state["fortresses"]] == [2, 0, 1]
    assert [row["index"] for row in state["recentCaptures"]] == [2, 1, 0]

    now += timedelta(seconds=45)
    rows[0].update(faction="Maraketh", account="Gamma#0003", flags={})
    rows[1].update(account="Delta#0004")
    rows[2].update(flags={"UnderAttack": True})
    rows.append(
        {
            **rows[2],
            "index": 79,
            "captured": _iso(now),
            "block_x": 3,
            "block_y": 6,
            "adjacent_castle_indices": [0, 2],
            "flags": {},
        }
    )
    assert asyncio.run(service.poll_once())
    events = store.events(40)
    assert sorted((e["castleIndex"], e["eventType"]) for e in events) == [
        (0, "faction_flip"),
        (0, "siege_end"),
        (1, "lord_change"),
        (2, "siege_start"),
        (79, "first_capture"),
    ]
    flip = next(e for e in events if e["eventType"] == "faction_flip")
    assert (flip["prevFaction"], flip["newFaction"]) == ("Ezomyte", "Maraketh")

    # 재시작 후 원본에서 다시 빠져도 확인한 위치를 사용한다.
    rows.pop()
    now += timedelta(seconds=45)
    restarted = WarService(WarStore(path), fetcher=fetch, clock=lambda: now)
    assert asyncio.run(restarted.poll_once())
    detail = asyncio.run(restarted.castle(79))
    assert detail is not None
    castle = detail["castle"]
    assert castle["isNeutral"] and not castle["isEstimatedCoords"]
    assert (castle["blockX"], castle["blockY"]) == (3, 6)


def test_war_checkpoints_and_history_retention(tmp_path: Path) -> None:
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    now = start
    updated = start
    rows = _castles(start)

    async def fetch() -> dict[str, Any]:
        return {"meta": {"last_update": _iso(updated)}, "data": rows}

    store = WarStore(tmp_path / "war.sqlite3")
    service = WarService(store, fetcher=fetch, clock=lambda: now)
    for minute in (0, 1, 29, 30, 31):
        now = start + timedelta(minutes=minute)
        assert asyncio.run(service.poll_once())
    assert store.summary()["snapshotCount"] == 2
    assert store.events(1) == []
    # 같은 업데이트 시각이라도 상태가 변하면 별도 프레임이 된다.
    rows[0]["flags"] = {}
    assert asyncio.run(service.poll_once())
    assert store.summary()["snapshotCount"] == 3
    for day in (6, 8):
        updated = now = start + timedelta(days=day)
        assert asyncio.run(service.poll_once())
    # 7일을 지난 첫 시간대의 세 프레임은 한 개로 줄고 공성 기록은 남는다.
    assert store.summary()["snapshotCount"] == 3
    assert store.events(1)[0]["eventType"] == "siege_end"
    for window, count in (("24h", 1), ("7d", 2)):
        history = json.loads(asyncio.run(service.history(window)))
        assert history["summary"]["snapshotCount"] == len(history["frames"]) == count
        assert history["events"] == []


def _forbid_engine(game: str) -> Any:
    raise AssertionError(f"정복전 요청 중 PoB 워커가 실행되었습니다: {game}")


def test_war_shared_fetch_and_restart_during_outage(tmp_path: Path) -> None:
    at = datetime.now(timezone.utc)
    path = tmp_path / "war.sqlite3"
    calls = 0

    async def fetch() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        rows = _castles(at)
        if calls > 1:
            rows[0]["flags"] = ["UnderAttack"]
        return {"meta": {"last_update": _iso(at)}, "data": rows}

    async def read() -> None:
        service = WarService(WarStore(path), fetcher=fetch, allow_on_demand_fetch=True)
        results = await asyncio.gather(*(service.state() for _ in range(8)))
        assert calls == 1 and all(not r["meta"]["stale"] for r in results)
        # 기동 직후 잘못된 공식 응답을 받아도 정상 기록을 덮지 않는다.
        restarted = WarService(
            WarStore(path), fetcher=fetch, allow_on_demand_fetch=True
        )
        state = await restarted.state()
        assert calls == 2 and state["meta"]["stale"]
        assert state["castles"] == results[0]["castles"]
        assert state["historySummary"]["snapshotCount"] == 1

    asyncio.run(read())


def test_war_public_api_caching_and_failed_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_UPDATE_WATCH_ENABLED", "0")
    at = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=5)
    rows = _castles(at)
    offline = False

    async def fetch() -> dict[str, Any]:
        if offline:
            raise httpx.ReadTimeout("공식 API 응답 지연")
        return {"meta": {"last_update": _iso(at)}, "data": rows}

    app = create_app(
        session_store_dir=tmp_path,
        public_mode=True,
        engine_factory=_forbid_engine,
        enable_war_poller=False,
        war_fetcher=fetch,
    )
    with TestClient(app) as client:
        assert client.portal is not None
        poll = app.state.war_service.poll_once
        empty = client.get("/api/war/state")
        assert empty.status_code == 503 and empty.headers["cache-control"] == "no-store"
        assert client.portal.call(poll)
        cache = "public, max-age=15, stale-while-revalidate=30"
        etags = {}
        for route in ("state", "history"):
            path = f"/api/war/{route}"
            response = client.get(path)
            assert response.status_code == 200
            assert response.headers["cache-control"] == cache
            etags[route] = response.headers["etag"]
            cached = client.get(path, headers={"If-None-Match": etags[route]})
            assert cached.status_code == 304 and not cached.content
            assert cached.headers["cache-control"] == cache
        history = client.get("/api/war/history").json()
        assert history["window"] == "24h"
        frame = history["frames"][0]
        assert frame["castles"]["0"] == ["E", 0.7473, 25, "Alpha#0001", 1]
        assert frame["castles"]["79"] == ["N", 0, 0, None, 0]
        assert client.get("/api/war/history?window=7d").json()["window"] == "7d"
        assert client.get("/api/war/history?window=1y").status_code == 400
        for bad in ("-1", "100", "abc"):
            assert client.get(f"/api/war/castle/{bad}").status_code == 400
        assert client.get("/api/war/castle/99").status_code == 404

        at += timedelta(seconds=1)
        rows[0]["flags"] = {}
        assert client.portal.call(poll)
        for route, tag in etags.items():
            updated = client.get(f"/api/war/{route}", headers={"If-None-Match": tag})
            assert updated.status_code == 200 and updated.headers["etag"] != tag
        detail = client.get("/api/war/castle/0").json()
        assert detail["castle"]["index"] == 0
        assert {c["index"] for c in detail["neighbors"]} == {1, 2, 79}
        assert sorted(detail["lordCastles"]) == [0, 1]
        assert [e["eventType"] for e in detail["events"]] == ["siege_end"]

        good = client.get("/api/war/state")
        assert good.json()["meta"]["stale"] is False
        offline = True
        assert not client.portal.call(poll)
        stale = client.get(
            "/api/war/state", headers={"If-None-Match": good.headers["etag"]}
        )
        assert stale.status_code == 200 and stale.json()["meta"]["stale"] is True
        assert stale.json()["castles"] == good.json()["castles"]


def test_war_seo_and_pageviews(tmp_path: Path) -> None:
    ui = Path(__file__).resolve().parents[1] / "web/ui"
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_bytes((ui / "index.html").read_bytes())
    (dist / "robots.txt").write_bytes((ui / "public/robots.txt").read_bytes())
    app = create_app(
        ui_dist_dir=dist,
        session_store_dir=tmp_path / "sessions",
        db_bundle_dir=tmp_path / "empty_db",
        engine_factory=_forbid_engine,
        enable_war_poller=False,
    )
    with TestClient(app) as client:
        url = "https://pobagent.com/war"
        for lang, label in (("en", "War Map"), ("ko", "정복전")):
            html = client.get(f"/war?lang={lang}&castle=79").text
            canonical = url if lang == "en" else f"{url}?lang=ko"
            assert label in html.partition("<title>")[2].partition("</title>")[0]
            assert f'rel="canonical" href="{canonical}"' in html
            assert 'type="application/ld+json"' in html
            assert 'hreflang="ja"' not in html
        robots = client.get("/robots.txt").text
        assert robots.index("Allow: /api/war/") < robots.index("Disallow: /api/")
        core = ET.fromstring(client.get("/sitemaps/core.xml").content)
        entry = next(e for e in core if e.findtext("{*}loc") == url)
        assert entry.findtext("{*}changefreq") == "hourly"
        assert entry.findtext("{*}priority") == "0.9"
        assert {link.get("hreflang") for link in entry.findall("{*}link")} == {
            "en",
            "ko",
            "x-default",
        }
        view = client.post(
            "/api/metrics/pageview",
            json={"page": "war"},
            headers={"Origin": "http://testserver", "X-PoB-Pageview": "1"},
        )
        assert view.status_code == 204
