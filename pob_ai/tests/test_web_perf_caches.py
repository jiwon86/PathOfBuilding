"""P0 백엔드 성능 캐시·압축·ETag(304)·워커 무접촉 조회·동적 노드 판별 회귀 테스트."""

from __future__ import annotations

from pathlib import Path

from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.web import create_app
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR


def test_public_static_apis_serve_gzip_etag_304_and_cache_control(
    tmp_path: Path,
) -> None:
    """공개 모드에서 사전·카탈로그·정적 트리 레이아웃이 gzip + ETag(304) + 캐시 헤더로 응답한다."""
    app = create_app(
        public_mode=True,
        session_store_dir=tmp_path / "sessions",
        i18n_bundle_dir=DEFAULT_BUNDLE_DIR,
    )
    with TestClient(app) as client:
        expected_cache = {
            "/api/i18n/poe2/ko": "public, max-age=300, stale-while-revalidate=600",
            "/api/games/poe2/config-i18n": "public, max-age=300, stale-while-revalidate=600",
            "/api/games/poe2/keywords": "public, max-age=300, stale-while-revalidate=600",
            "/api/games/poe2/catalogue": "public, max-age=300, stale-while-revalidate=86400",
            "/api/games/poe2/tree-layout": "public, max-age=300, stale-while-revalidate=86400",
        }
        for path, expected_cc in expected_cache.items():
            res = client.get(path, headers={"Accept-Encoding": "gzip"})
            assert res.status_code == 200, (path, res.text[:200])
            assert res.headers.get("content-encoding") == "gzip", path
            assert "etag" in res.headers, path
            assert res.headers.get("cache-control") == expected_cc, (
                path,
                res.headers.get("cache-control"),
            )

            # 동일 ETag 재요청 시 304 Not Modified(본문 0바이트) 반환
            res_304 = client.get(
                path,
                headers={
                    "Accept-Encoding": "gzip",
                    "If-None-Match": res.headers["etag"],
                },
            )
            assert res_304.status_code == 304, path
            assert res_304.content == b""

        # 존재하지 않는 아카이브 트리 버전 요청은 404로 폴백 안내
        missing_ver = client.get("/api/games/poe2/tree-layout?version=0_1")
        assert missing_ver.status_code == 404
        assert missing_ver.headers.get("cache-control") == "no-store"


def test_cold_session_get_and_static_layout_avoid_waking_lua_worker(
    tmp_path: Path,
) -> None:
    """패시베이션된 세션의 읽기 전용 GET과 정적 tree-layout이 워커를 깨우지 않고 캐시에서 응답한다."""
    booted: list[Engine] = []
    load_xml_calls = 0

    def factory(game: GameId) -> Engine:
        eng = Engine(game=game, workers=1)
        orig_load = eng.load_xml

        def tracked_load(xml: str, name: str = "pob_ai build"):
            nonlocal load_xml_calls
            load_xml_calls += 1
            return orig_load(xml, name)

        eng.load_xml = tracked_load  # type: ignore[method-assign]
        booted.append(eng)
        return eng

    app = create_app(
        max_sessions=1,
        session_store_dir=tmp_path / "sessions",
        engine_factory=factory,
    )
    with TestClient(app) as client:
        s1 = client.post("/api/sessions/new", json={"game": "poe2", "name": "Build A"})
        assert s1.status_code == 201, s1.text
        sid1 = s1.json()["sessionId"]
        ver = s1.json()["summary"]["treeVersion"]

        # s1의 읽기 전용 상태 캐시 + 정적 트리 레이아웃 캐시 워밍
        first_get = client.get(f"/api/sessions/{sid1}")
        assert first_get.status_code == 200
        assert first_get.headers.get("cache-control") == "no-store"
        first_layout = client.get(
            f"/api/sessions/{sid1}/tree-layout", params={"include_dynamic": "false"}
        )
        assert first_layout.status_code == 200
        assert first_layout.json()["treeVersion"] == ver

        # s2 생성으로 max_sessions=1 예산에 따라 s1 워커 패시베이션 유도
        s2 = client.post("/api/sessions/new", json={"game": "poe2", "name": "Build B"})
        assert s2.status_code == 201, s2.text
        sid2 = s2.json()["sessionId"]

        boots_before = len(booted)
        loads_before = load_xml_calls

        # 패시베이션된 s1에 GET과 정적 tree-layout을 호출해도 워커 재기동·load_xml이 없어야 한다
        cached_get = client.get(f"/api/sessions/{sid1}")
        assert cached_get.status_code == 200
        assert cached_get.json()["summary"]["name"] == "Build A"
        cached_layout = client.get(
            f"/api/sessions/{sid1}/tree-layout", params={"include_dynamic": "false"}
        )
        assert cached_layout.status_code == 200
        assert cached_layout.json()["treeVersion"] == ver

        assert len(booted) == boots_before
        assert load_xml_calls == loads_before

        # s2도 축출되지 않고 즉시 조회 가능해야 한다
        s2_get = client.get(f"/api/sessions/{sid2}")
        assert s2_get.status_code == 200
        assert s2_get.json()["summary"]["name"] == "Build B"
        assert load_xml_calls == loads_before


def test_has_dynamic_nodes_detects_unallocated_cluster_and_ignores_normal_jewel(
    tmp_path: Path,
) -> None:
    """일반 레어 주얼은 정적 유지, 미할당 클러스터 주얼은 hasDynamicNodes=True로 정확히 판정한다."""
    app = create_app(session_store_dir=tmp_path / "sessions")
    with TestClient(app) as client:
        # PoE 1: 외부 주얼 소켓에 Large Cluster Jewel 장착 시 노드 미할당 상태에서도 hasDynamicNodes=True
        poe1 = client.post(
            "/api/sessions/new",
            json={"game": "poe1", "className": "Witch", "level": 50},
        )
        assert poe1.status_code == 201, poe1.text
        sid1 = poe1.json()["sessionId"]
        assert poe1.json()["tree"]["hasDynamicNodes"] is False

        layout = client.get("/api/games/poe1/tree-layout").json()
        outer_socket = next(
            n
            for n in layout["nodes"]
            if n.get("type") == "Socket" and n.get("frameKey") == "SocketAlt"
        )
        alloc = client.post(
            f"/api/sessions/{sid1}/tree/allocate",
            json={"nodeId": outer_socket["id"]},
        )
        assert alloc.status_code == 200, alloc.text
        assert alloc.json()["tree"]["hasDynamicNodes"] is False

        cluster_raw = (
            "Rarity: Rare\n"
            "Mind Shard\n"
            "Large Cluster Jewel\n"
            "Item Level: 75\n"
            "Enchant:\n"
            "Adds 8 Passive Skills\n"
            "2 Added Passive Skills are Jewel Sockets\n"
            "Added Small Passive Skills grant: 12% increased Spell Damage\n"
        )
        eq = client.post(
            f"/api/sessions/{sid1}/items/equip",
            json={"slot": f"Jewel {outer_socket['id']}", "raw": cluster_raw},
        )
        assert eq.status_code == 200, eq.text
        assert eq.json()["tree"]["hasDynamicNodes"] is True


def test_prewarm_populates_caches_and_standby_pool_avoids_cold_boot(
    tmp_path: Path, monkeypatch
) -> None:
    """prewarm_game이 1회 부팅으로 카탈로그·정적 트리·대기 풀을 채우고 첫 빌드 생성 시 재부팅 없이 즉시 재사용한다."""
    from pob_ai.web.sessions import WebSessionManager

    monkeypatch.setenv("POB_WARM_STANDBY_PER_GAME", "1")
    booted: list[Engine] = []

    def factory(game: GameId) -> Engine:
        eng = Engine(game=game, workers=1)
        booted.append(eng)
        return eng

    mgr = WebSessionManager(
        max_sessions=4,
        engine_factory=factory,
    )
    try:
        assert mgr.prewarm_game("poe2") is True
        assert len(booted) == 1
        assert mgr.runtime_counts()["standbyEngines"] == 1

        # 카탈로그·정적 트리 모두 추가 부팅 없이 즉시 캐시 히트해야 한다
        cat_blob = mgr.get_catalogue_blob("poe2")
        layout_blob = mgr.get_static_tree_layout_blob("poe2")
        assert cat_blob.raw and layout_blob is not None and layout_blob.raw
        assert len(booted) == 1

        # 새 빌드 생성은 대기 풀의 엔진을 꺼내 쓰므로 추가 프로세스 부팅이 0회여야 한다
        state = mgr.create_new_state(
            game="poe2", class_name="Witch", ascendancy="None", level=1
        )
        assert state["summary"]["className"] == "Witch"
        assert len(booted) == 1
        assert mgr.runtime_counts()["standbyEngines"] == 0
        assert mgr.runtime_counts()["liveEngines"] == 1
    finally:
        mgr.close()


def test_durable_sqlite_state_blob_serves_cold_restart_without_booting_lua(
    tmp_path: Path,
) -> None:
    """서버 재시작 후에도 SQLite 영속 상태 캐시 덕분에 공유 빌드 첫 GET이 Lua 워커 부팅 0회로 응답한다."""
    store_dir = tmp_path / "sessions"
    app1 = create_app(max_sessions=1, session_store_dir=store_dir)
    with TestClient(app1) as client1:
        created = client1.post(
            "/api/sessions/new",
            json={"game": "poe2", "className": "Witch", "name": "Restart Persist"},
        )
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]

    # 완전한 프로세스/앱 재시작 시뮬레이션: 새 create_app + 부팅 카운터 0
    booted_after_restart: list[Engine] = []

    def tracking_factory(game: GameId) -> Engine:
        eng = Engine(game=game, workers=1)
        booted_after_restart.append(eng)
        return eng

    app2 = create_app(
        max_sessions=1,
        session_store_dir=store_dir,
        engine_factory=tracking_factory,
    )
    with TestClient(app2) as client2:
        res = client2.get(f"/api/sessions/{sid}", headers={"Accept-Encoding": "gzip"})
        assert res.status_code == 200, res.text
        assert res.json()["summary"]["name"] == "Restart Persist"
        # SQLite 영속 캐시 히트이므로 Lua 엔진 부팅이 단 1회도 발생하면 안 된다
        assert booted_after_restart == []
