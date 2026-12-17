"""크래프팅 매니저(/craft) 사용 추이 저장·집계 및 관리자 API 연동 테스트."""

from __future__ import annotations

from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.craft_api import CraftRulesStore

from .test_db_seo import _make_dist


DAY = 86400
MIDNIGHT = datetime(2026, 12, 18, tzinfo=timezone.utc).timestamp()


def _write_minimal_rules(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    bundle: dict[str, Any] = {
        "schemaVersion": 1,
        "game": "poe2",
        "clientVersion": "1.0.0.5",
        "weightModel": "binary_equal",
        "bases": [
            {
                "id": "golden-targe",
                "name": "Golden Targe",
                "pobName": "Golden Targe",
                "nameKo": "금색 타지",
                "itemClass": "Shield",
                "slotGroup": "Offhand",
                "augmentTypes": ["armour"],
                "equipSlots": ["Weapon 2"],
                "tags": ["default", "shield"],
                "allowedRarities": ["NORMAL", "MAGIC", "RARE"],
                "reqLevel": 80,
                "maxQuality": 20,
                "maxSockets": 2,
                "implicits": [],
            },
            {
                "id": "solar-amulet",
                "name": "Solar Amulet",
                "pobName": "Solar Amulet",
                "nameKo": "태양의 목걸이",
                "itemClass": "Amulet",
                "slotGroup": "Amulet",
                "augmentTypes": [],
                "equipSlots": ["Amulet"],
                "tags": ["default", "amulet"],
                "allowedRarities": ["NORMAL", "MAGIC", "RARE"],
                "reqLevel": 32,
                "maxQuality": 20,
                "maxSockets": 0,
                "implicits": [],
            },
        ],
        "mods": [
            {
                "id": "IncreasedLife8",
                "domain": "item",
                "affixType": "Prefix",
                "group": "IncreasedLife",
                "families": ["IncreasedLife"],
                "tier": 1,
                "totalTiers": 8,
                "level": 1,
                "name": "Athlete's",
                "nameKo": "운동선수의",
                "tags": [],
                "spawnWeights": [["default", 1]],
                "essenceOnly": False,
                "lines": [
                    {
                        "en": "+{0} to maximum Life",
                        "ko": "최대 생명력 +{0}",
                        "ranges": [[70, 90]],
                        "decimals": [0],
                    }
                ],
            }
        ],
        "currencies": [
            {
                "id": "exalt",
                "kind": "exalt",
                "name": "Exalted Orb",
                "nameKo": "엑잘티드 오브",
            },
            {
                "id": "preserved-rib",
                "kind": "desecrate",
                "name": "Preserved Rib",
                "nameKo": "보존된 갈비뼈",
            },
        ],
        "omens": [
            {
                "id": "omen-of-whittling",
                "name": "Omen of Whittling",
                "nameKo": "절사의 징조",
            }
        ],
        "essences": [
            {
                "id": "greater-essence-of-haste",
                "name": "Greater Essence of Haste",
                "nameKo": "상급 가속의 에센스",
            }
        ],
        "socketables": [
            {
                "id": "iron-rune",
                "name": "Iron Rune",
                "nameKo": "강철 룬",
            }
        ],
    }
    (directory / "poe2.json.gz").write_bytes(
        gzip.compress(json.dumps(bundle).encode("utf-8"))
    )
    return directory


def test_craft_usage_windows_series_top_lists_and_retention(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path / "analytics")
    rules_store = CraftRulesStore(_write_minimal_rules(tmp_path / "rules"))
    now = MIDNIGHT + 3900

    # 8일 전 기록은 7일 윈도우에서 제외되지만 14일 일별 추이에는 포함된다.
    store.record_craft_event(
        peer="older",
        mobile=False,
        game="poe2",
        event="visit",
        now=now - 8 * DAY,
    )
    # 2일 전 기록 (7일 창 포함, 24시간 창 제외)
    store.record_craft_event(
        peer="week_user",
        mobile=False,
        game="poe2",
        event="select_base",
        base_name="Solar Amulet",
        now=now - 2 * DAY,
    )
    # 최근 24시간·오늘·5분 활성 기록
    store.record_craft_events(
        peer="alice",
        mobile=False,
        game="poe2",
        items=[
            {"event": "visit"},
            {"event": "select_base", "base_name": "Golden Targe"},
            {"event": "apply", "tool_id": "currency:exalt", "count": 5},
            {"event": "apply", "tool_id": "desecrate:preserved-rib", "count": 2},
            {"event": "desecrate_reveal", "count": 2},
            {"event": "autoroll", "count": 1},
        ],
        now=now - 60,
    )
    store.record_craft_events(
        peer="bob",
        mobile=True,
        game="poe2",
        items=[
            {"event": "visit"},
            {"event": "import_paste", "base_name": "Golden Targe"},
            {"event": "apply", "tool_id": "omen:omen-of-whittling", "count": 3},
            {"event": "montecarlo", "count": 1},
        ],
        now=now - 120,
    )

    overview = store.overview(
        now, craft_label_resolver=rules_store.resolve_usage_label
    )
    craft = overview["craftUsage"]
    sm = craft["summary"]
    assert sm["activeVisitors5m"] == 2
    assert sm["todayVisits"] == 2
    assert sm["todayUv"] == 2
    assert sm["visits24h"] == 2
    assert sm["uv24h"] == 2
    assert sm["actions24h"] == 5 + 2 + 2 + 1 + 1 + 3 + 1
    assert sm["desecrate24h"] == 4  # preserved-rib 2 + reveal 2
    assert sm["simulations24h"] == 2  # autoroll 1 + montecarlo 1
    assert sm["imports24h"] == 1
    assert sm["mobileRatioPct24h"] == 50.0
    assert len(craft["hourly"]) == 24
    assert len(craft["daily"]) == 14
    assert craft["hourly"][-1]["visits"] == 2
    assert craft["hourly"][-1]["desecrate"] == 4
    assert sum(pt["visits"] for pt in craft["daily"]) == 3

    # Top 10 베이스·도구에 공식 한글 라벨이 해석되어 포함된다
    assert craft["topBases"][0] == {
        "name": "Golden Targe",
        "nameKo": "금색 타지",
        "count24h": 2,
        "count7d": 2,
    }
    assert craft["topBases"][1]["name"] == "Solar Amulet"
    assert craft["topBases"][1]["nameKo"] == "태양의 목걸이"
    assert craft["topTools"][0] == {
        "toolId": "currency:exalt",
        "category": "currency",
        "name": "Exalted Orb",
        "nameKo": "엑잘티드 오브",
        "count24h": 5,
        "count7d": 5,
    }

    # 15일 이후 로테이션 시 오래된 크래프팅 행도 함께 정리된다
    future = now + 20 * DAY
    after_prune = store.overview(future)
    assert after_prune["craftUsage"]["firstObservedAt"] is None
    assert after_prune["craftUsage"]["summary"]["visits7d"] == 0


def test_craft_event_validation_rejects_bad_inputs(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path / "analytics")
    with pytest.raises(ValueError):
        store.record_craft_event(peer="p", mobile=False, game="poe2", event="unknown")
    with pytest.raises(ValueError):
        store.record_craft_event(
            peer="p", mobile=False, game="poe2", event="apply", count=0
        )
    with pytest.raises(ValueError):
        store.record_craft_event(
            peer="p", mobile=False, game="poe2", event="apply", count=501
        )
    with pytest.raises(ValueError):
        store.record_craft_event(
            peer="p",
            mobile=False,
            game="poe2",
            event="autoroll",
            tool_id="currency:exalt",
        )
    with pytest.raises(ValueError):
        store.record_craft_event(
            peer="p",
            mobile=False,
            game="poe2",
            event="apply",
            base_name="Golden Targe",
        )


def test_craft_metrics_http_endpoints_and_pageview_hook(tmp_path: Path) -> None:
    rules_dir = _write_minimal_rules(tmp_path / "rules")
    dist_dir = _make_dist(tmp_path)
    session_dir = tmp_path / "sessions"
    app = create_app(
        ui_dist_dir=dist_dir,
        session_store_dir=session_dir,
        craft_rules_dir=rules_dir,
    )
    origin = "http://testserver"
    with TestClient(app, base_url=origin) as client:
        # 1) /api/metrics/pageview { page: "craft" } → 크래프팅 방문 자동 기록
        pv_res = client.post(
            "/api/metrics/pageview",
            json={"page": "craft"},
            headers={"Origin": origin, "X-POB-Pageview": "1"},
        )
        assert pv_res.status_code == 204

        # 2) 커스텀 헤더 누락 또는 잘못된 베이스/도구 ID는 차단된다
        assert (
            client.post(
                "/api/craft/poe2/events",
                json={"events": [{"event": "autoroll"}]},
                headers={"Origin": origin},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/craft/poe2/events",
                json={"events": [{"event": "select_base", "baseName": "Fake Base"}]},
                headers={"Origin": origin, "X-POB-Craft-Event": "1"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/craft/poe2/events",
                json={"events": [{"event": "apply", "toolId": "currency:fake-orb"}]},
                headers={"Origin": origin, "X-POB-Craft-Event": "1"},
            ).status_code
            == 400
        )

        # 3) 정상 배치 이벤트 전송 (204)
        ev_res = client.post(
            "/api/craft/poe2/events",
            json={
                "events": [
                    {"event": "select_base", "baseName": "Golden Targe"},
                    {"event": "apply", "toolId": "currency:exalt", "count": 3},
                    {"event": "apply", "toolId": "desecrate:preserved-rib", "count": 1},
                    {"event": "desecrate_reveal", "count": 1},
                    {"event": "copy_pob", "count": 1},
                ]
            },
            headers={"Origin": origin, "X-POB-Craft-Event": "1"},
        )
        assert ev_res.status_code == 204

        # 4) 봇 요청은 craftUsage에 섞이지 않고 bot_hits로 분리된다
        bot_res = client.post(
            "/api/craft/poe2/events",
            json={"events": [{"event": "autoroll"}]},
            headers={
                "Origin": origin,
                "X-POB-Craft-Event": "1",
                "User-Agent": "Googlebot/2.1 (+http://www.google.com/bot.html)",
            },
        )
        assert bot_res.status_code == 204

        # 5) 클립보드 아이템 반입도 craftUsage(import_paste) + features(craft_import)에 집계된다
        imp_res = client.post(
            "/api/craft/import",
            json={
                "game": "poe2",
                "text": "\n".join(
                    [
                        "Item Class: Shields",
                        "Rarity: Rare",
                        "Gale Weaver",
                        "Golden Targe",
                        "--------",
                        "Item Level: 82",
                        "--------",
                        "+80 to maximum Life",
                    ]
                ),
            },
            headers={"Origin": origin},
        )
        assert imp_res.status_code == 200

    # 저장된 AnalyticsStore 스냅샷 확인
    store = AnalyticsStore(session_dir)
    rules_store = CraftRulesStore(rules_dir)
    ov = store.overview(craft_label_resolver=rules_store.resolve_usage_label)
    craft = ov["craftUsage"]
    assert craft["summary"]["visits24h"] == 1
    assert craft["summary"]["actions24h"] == 3 + 1 + 1 + 1 + 1  # exalt3 + rib1 + reveal1 + copy1 + import1
    assert craft["summary"]["desecrate24h"] == 2
    assert craft["summary"]["imports24h"] == 1
    assert craft["summary"]["simulations24h"] == 0  # 봇 autoroll은 제외됨
    assert craft["topBases"][0]["name"] == "Golden Targe"
    assert craft["topBases"][0]["count24h"] == 2
    features = {f["name"]: f for f in ov["features"]}
    assert features["craft_import"]["count24h"] == 1
