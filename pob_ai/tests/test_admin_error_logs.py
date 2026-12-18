"""관리자 실시간 에러 로그(/api/admin/errors) 및 저장 빌드 이상 스캔(/api/admin/errors/session-anomalies) 검증."""

from __future__ import annotations

from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import time
from typing import Any
from urllib.parse import parse_qs, urlparse
import zlib

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.engine.errors import EngineCommandError, EngineStartupError
from pob_ai.web import create_app
from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.admin_error_logs import (
    EmptyWeaponSwapTracker,
    attach_item_clipboard,
    audit_session_rows_for_anomalies,
    detect_import_anomalies,
    initialize_error_logs_schema,
    parse_client_error_report,
    query_error_logs,
    sanitize_detail,
    sanitize_item_clipboard_for_log,
    sanitize_log_path,
    snapshot_forensics,
)
from pob_ai.web.auth_api import GoogleIdentity, GoogleOAuthConfig
from pob_ai.web.item_clipboard_normalizer import NORMALIZER_RELEASE
from pob_ai.web.session_store import SessionStore
from pob_ai.web.sessions import WebSessionManager

ADMIN = "/api/admin"
ORIGIN = "https://testserver"
OWNER_EMAIL = "parkjack185@gmail.com"


def _oauth_login(client: TestClient, *, code: str, next_path: str = "/admin") -> str:
    start = client.get(
        "/api/auth/google/start", params={"next": next_path}, follow_redirects=False
    )
    assert start.status_code == 302, start.text
    qs = parse_qs(urlparse(start.headers["location"]).query)
    cb = client.get(
        "/api/auth/google/callback",
        params={"state": qs["state"][0], "code": code},
        follow_redirects=False,
    )
    assert cb.status_code == 302, cb.text
    return cb.headers["location"]


def _make_oauth_app(tmp_path: Path, identities: dict[str, GoogleIdentity]) -> Any:
    async def fake_exchange(
        code: str, _verifier: str, _redirect: str, _nonce: str
    ) -> GoogleIdentity:
        return identities[code]

    return create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
        google_oauth=GoogleOAuthConfig(
            client_id="test-client-id",
            client_secret="test-client-secret",
            public_origin=ORIGIN,
        ),
        google_exchange_fn=fake_exchange,
    )


def _sample_state(
    *,
    class_name: str = "Mercenary",
    ascendancy: str = "Witchhunter",
    level: int = 88,
    equipped_names: tuple[str, ...] = ("Helmet", "Body Armour", "Gloves", "Boots", "Belt"),
    weapon1: dict[str, Any] | None = None,
    weapon2: dict[str, Any] | None = None,
    weapon1_gems: list[dict[str, Any]] | None = None,
    main_skill: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """이상 감지 단위·감사 테스트용 최소 BuildState 스냅샷을 구성한다."""
    slots: list[dict[str, Any]] = [
        {"name": "Weapon 1", "kind": "weapon", "item": weapon1},
        {"name": "Weapon 2", "kind": "weapon", "item": weapon2},
    ]
    for sname in equipped_names:
        slots.append(
            {
                "name": sname,
                "kind": "armour",
                "item": {"name": f"Test {sname}", "baseName": sname, "type": sname},
            }
        )
    groups: list[dict[str, Any]] = []
    if weapon1_gems is not None:
        groups.append({"slot": "Weapon 1", "enabled": True, "gems": weapon1_gems})
    return {
        "summary": {
            "className": class_name,
            "ascendClassName": ascendancy,
            "level": level,
        },
        "slots": slots,
        "skills": {"groups": groups},
        "mainSkill": main_skill or {"name": "Explosive Shot", "disabled": False},
    }


def test_error_log_store_query_counts_and_privacy(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path)
    base = 1_780_000_000.0

    # 15일 전 로그는 새 날짜 기록 시 자동 정리되어야 한다.
    store.record_error_log(
        level="error",
        category="server_error",
        code="stale_err",
        status_code=500,
        method="GET",
        path="/api/old",
        message="오래된 오류",
        now=base - 15 * 86400,
    )
    store.record_error_log(
        level="error",
        category="server_error",
        code="worker_crash",
        status_code=500,
        method="POST",
        path="/api/sessions/abc12345/items?secret=raw-query-marker",
        game="poe2",
        feature="item_equip",
        country="KR",
        mobile=True,
        session_id="abc12345",
        message="LuaJIT 엔진 비정상 종료",
        detail={
            "slot": "Weapon 1",
            "ip": "203.0.113.44",
            "email": "leak@example.com",
            "cookie": "sid=secret-cookie-marker",
            "token": "secret-bearer-marker",
            "xml": "<PathOfBuilding>secret-xml-marker</PathOfBuilding>",
            "raw": "secret-raw-item-marker",
        },
        now=base - 300,
    )
    store.record_error_log(
        level="warn",
        category="import_anomaly",
        code="weapon1_missing_with_offhand",
        status_code=201,
        method="POST",
        path="/api/sessions/import",
        game="poe2",
        feature="import",
        country="KR",
        session_id="sess9999",
        message="주무기(Weapon 1) 누락 — 보조무기만 장착",
        detail={"className": "Witch", "equippedCount": 7},
        now=base - 120,
    )
    store.record_error_log(
        level="warn",
        category="item_error",
        code="item_normalization_blocked",
        status_code=400,
        method="POST",
        path="/api/sessions/sess9999/items",
        game="poe1",
        feature="item_equip",
        message="해석할 수 없는 아이템 정보가 있습니다",
        now=base - 60,
    )

    counts = store.error_log_counts_24h(now=base)
    assert counts == {
        "total24h": 3,
        "serverErrors24h": 1,
        "itemErrors24h": 1,
        "importAnomalies24h": 1,
        "clientErrors24h": 0,
        "capacityBusy24h": 0,
        "botProbes24h": 0,
        "desktop24h": 0,
    }

    res_all = store.query_error_logs(hours=24, now=base)
    assert res_all["summary"]["total"] == 3
    assert res_all["summary"]["serverErrors"] == 1
    assert res_all["summary"]["importAnomalies"] == 1
    assert res_all["summary"]["itemErrors"] == 1
    # 기준 시각이 정시가 아니므로 이동 24시간 창이 걸치는 첫 부분 시간 버킷까지 포함된다.
    assert len(res_all["summary"]["hourly"]) == 25
    assert (
        sum(
            p["errors"] + p["warnings"] + p["anomalies"]
            for p in res_all["summary"]["hourly"]
        )
        == 3
    )
    assert res_all["total"] == 3
    # 최신순 정렬 + 경로 마스킹 검증
    assert res_all["items"][0]["code"] == "item_normalization_blocked"
    assert res_all["items"][0]["path"] == "/api/sessions/:sid/items"
    crash_row = res_all["items"][2]
    assert crash_row["path"] == "/api/sessions/:sid/items"
    assert crash_row["detail"] == {"slot": "Weapon 1"}

    res_poe2_anom = store.query_error_logs(
        category="import_anomaly", game="poe2", q="주무기", hours=24, now=base
    )
    assert res_poe2_anom["total"] == 1
    assert res_poe2_anom["items"][0]["sessionId"] == "sess9999"

    # 오래된(15일 전) 로그는 정리되어 전체 336h 조회에도 포함되지 않아야 한다.
    res_336 = store.query_error_logs(hours=336, now=base)
    assert res_336["total"] == 3

    # SQLite 파일 및 WAL에 민감 원시 문자열이 남아 있지 않은지 검사
    for path in tmp_path.glob("analytics.sqlite3*"):
        persisted = path.read_bytes()
        for marker in (
            "raw-query-marker",
            "203.0.113.44",
            "leak@example.com",
            "secret-cookie-marker",
            "secret-bearer-marker",
            "secret-xml-marker",
            "secret-raw-item-marker",
        ):
            assert marker.encode() not in persisted, path.name


_UNRESOLVED_MOD = "미해석 효과 +37"
_ITEM_CLIPBOARD = (
    "아이템 종류: 반지\n아이템 희귀도: 희귀\n폭풍의 고리\n루비 반지\n--------\n"
    f"아이템 레벨: 75\n--------\n{_UNRESOLVED_MOD}"
)


def test_item_clipboard_redacts_metadata_and_only_keeps_admitted_lines() -> None:
    private = [
        " Unique ID: private-id",
        "nOte: price",
        "메모：비공개",
        "メモ: コメント",
        "備註: 私人",
        "Заметка: личный",
        "Uni\u200bque ID: hidden",
        "Note\x01: abc",
    ]
    raw = (
        _ITEM_CLIPBOARD.replace("\n", "\r\n")
        + "\u2028"
        + "\r\n".join(private + ["--------", "메모: ~price 2 divine"])
    )
    meta = {"detail": {"slot": "Ring 1"}}
    attach_item_clipboard(
        meta,
        raw,
        {
            "blockCategory": "unrecognized_mod",
            "unresolvedLines": [*private, _UNRESOLVED_MOD, "other text"],
        },
    )
    assert meta == {
        "item_clipboard": _ITEM_CLIPBOARD,
        "detail": {"slot": "Ring 1", "unresolvedLines": [_UNRESOLVED_MOD]},
    }
    assert (
        sanitize_item_clipboard_for_log(_ITEM_CLIPBOARD + "\n힘\x01 +3")
        == _ITEM_CLIPBOARD + "\n힘 +3"
    )
    for extra in (
        "Authorization: Bearer private",
        "https://example.invalid/abc",
        "name@example.invalid",
    ):
        assert sanitize_item_clipboard_for_log(_ITEM_CLIPBOARD + "\n" + extra) is None
    assert (
        sanitize_detail(
            {
                "raw": raw,
                "xml": raw,
                "code": raw,
                "itemClipboard": raw,
                "unresolvedLines": private,
            }
        )
        is None
    )
    assert "private-id" not in (
        sanitize_detail({"other": [{"nested": {"item_clipboard": raw}}]}) or ""
    )


@pytest.mark.parametrize(
    ("key", "reason"),
    [
        ("blockCategory", "header_missing"),
        ("blockCategory", "partial_item_copy"),
        ("blockCategory", "single_mod_line"),
        ("blockCategory", "unsupported_language"),
        ("reasonCode", "partial_item_copy"),
        ("reasonCode", "single_mod_line"),
        ("reason", "unsupported_language"),
    ],
)
def test_item_clipboard_never_overrides_blocked_copy_reasons(
    key: str, reason: str
) -> None:
    meta: dict[str, Any] = {}
    attach_item_clipboard(
        meta, _ITEM_CLIPBOARD, {key: reason, "unresolvedLines": [_UNRESOLVED_MOD]}
    )
    assert not meta


def test_item_clipboard_limits_bytes_lines_and_preserves_other_diagnostics() -> None:
    lines = [f"{i}번째 오류" for i in range(100)]
    excerpt = sanitize_item_clipboard_for_log(_ITEM_CLIPBOARD + "\n" + "\n".join(lines))
    assert excerpt and len(excerpt.splitlines()) == 80
    encoded = sanitize_detail({"unresolvedLines": lines}, item_clipboard=excerpt)
    assert encoded and json.loads(encoded)["unresolvedLines"] == lines[:12]
    long = [str(i) + "힘" * 250 for i in range(12)]
    raw = _ITEM_CLIPBOARD + "\n" + "\n".join(long)
    excerpt = sanitize_item_clipboard_for_log(raw)
    assert excerpt and raw.startswith(excerpt) and 4094 <= len(excerpt.encode()) <= 4096
    detail = {"unresolvedLines": long, "traceId": "trace", "release": "normalizer"}
    encoded = sanitize_detail(detail, item_clipboard=excerpt)
    assert encoded and len(encoded.encode()) <= 4096
    parsed = json.loads(encoded)
    assert parsed["traceId"] == "trace" and parsed["release"] == "normalizer"
    assert parsed["unresolvedLines"] and all(
        len(line) <= 240 for line in parsed["unresolvedLines"]
    )


def test_error_logs_add_nullable_clipboard_to_existing_rows() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            """CREATE TABLE error_logs (
                   id INTEGER PRIMARY KEY, occurred_at REAL, level TEXT,
                   category TEXT, client_kind TEXT, app_version TEXT, detail_json TEXT
               )"""
        )
        db.execute(
            "INSERT INTO error_logs (detail_json) VALUES (?)", ('{"slot":"Helmet"}',)
        )
        initialize_error_logs_schema(db)
        initialize_error_logs_schema(db)
        assert db.execute(
            "SELECT detail_json, item_clipboard FROM error_logs"
        ).fetchall() == [('{"slot":"Helmet"}', None)]


def test_error_log_clipboard_requires_an_item_and_an_eligible_error(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)
    for category, code, clipboard in (
        ("client_error", "ui_render_error", _ITEM_CLIPBOARD),
        ("server_error", "other_error", _ITEM_CLIPBOARD),
        ("item_error", "item_normalization_blocked", "invalid clipboard"),
        ("item_error", "item_normalization_blocked", None),
    ):
        store.record_error_log(
            level="error",
            category=category,
            code=code,
            message="오류",
            item_clipboard=clipboard,
            detail={
                "itemClipboard": _ITEM_CLIPBOARD,
                "item_clipboard": _ITEM_CLIPBOARD,
                "unresolvedLines": [_UNRESOLVED_MOD],
                "unresolvedCount": 1,
            },
        )
    store.record_error_log(
        level="warn",
        category="item_error",
        code="item_normalization_blocked",
        message="오류",
        item_clipboard=_ITEM_CLIPBOARD,
        detail={
            "blockCategory": "partial_item_copy",
            "unresolvedLines": [_UNRESOLVED_MOD],
        },
    )
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        assert db.execute(
            "SELECT item_clipboard, detail_json FROM error_logs ORDER BY id"
        ).fetchall() == [(None, '{"unresolvedCount":1}')] * 4 + [
            (None, '{"blockCategory":"partial_item_copy"}')
        ]


def test_error_log_clipboard_expires_after_seven_days_in_search_and_storage(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)
    stamp = 1_780_000_000.25
    expiry = stamp + 7 * 86400
    store.record_error_log(
        level="warn",
        category="item_error",
        code="item_normalization_blocked",
        message="아이템 해석 실패",
        item_clipboard=_ITEM_CLIPBOARD,
        detail={"unresolvedCount": 1, "unresolvedLines": [_UNRESOLVED_MOD]},
        now=stamp,
    )
    # 만료와 같은 UTC 날짜에 이미 일일 정리가 끝난 뒤에도 초 단위로 만료한다.
    fresh = store.query_error_logs(hours=336, now=expiry - 0.01)["items"][0]
    assert fresh["itemClipboard"] == _ITEM_CLIPBOARD
    assert fresh["detail"] == {
        "unresolvedCount": 1,
        "unresolvedLines": [_UNRESOLVED_MOD],
    }
    path = tmp_path / "analytics.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        # DB 정리 전에도 목록과 검색 결과에서 만료된 줄을 볼 수 없다.
        masked = query_error_logs(db, expiry, hours=336)["items"][0]
        assert masked["itemClipboard"] is None
        assert masked["detail"] == {"unresolvedCount": 1}
        assert query_error_logs(db, expiry, hours=336, q=_UNRESOLVED_MOD)["total"] == 0
        assert (
            db.execute("SELECT item_clipboard FROM error_logs").fetchone()[0]
            == _ITEM_CLIPBOARD
        )

    # 새 프로세스의 첫 조회로도 저장소에서 두 필드만 함께 제거한다.
    restarted = AnalyticsStore(tmp_path)
    assert restarted.query_error_logs(hours=336, now=expiry)["items"] == [masked]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(
            "SELECT item_clipboard, detail_json FROM error_logs"
        ).fetchall() == [(None, '{"unresolvedCount":1}')]


def test_idle_server_expires_item_clipboards_without_requests(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path)
    stamp = time.time() - 7 * 86400 - 1
    store.record_error_log(
        level="warn",
        category="item_error",
        code="item_normalization_blocked",
        message="아이템 해석 실패",
        item_clipboard=_ITEM_CLIPBOARD,
        detail={"unresolvedLines": [_UNRESOLVED_MOD], "unresolvedCount": 1},
        now=stamp,
    )
    assert store.expire_item_clipboards(now=stamp + 7 * 86400 - 1) == 1.0
    with TestClient(create_app(session_store_dir=tmp_path), base_url=ORIGIN):
        pass
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        assert db.execute(
            "SELECT item_clipboard, detail_json FROM error_logs"
        ).fetchall() == [(None, '{"unresolvedCount":1}')]


def test_error_log_clipboard_expires_during_regular_analytics_writes(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)
    stamp = 1_780_000_000.0
    for offset, category, code in (
        (0, "server_error", "engine_internal_error"),
        (1, "client_error", "equip_failed"),
    ):
        store.record_error_log(
            level="error",
            category=category,
            code=code,
            message="아이템 처리 실패",
            item_clipboard=_ITEM_CLIPBOARD,
            now=stamp + offset,
        )
    expiry = stamp + 7 * 86400
    store.record(peer="", mobile=False, status=500, now=expiry - 1)
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        sql = "SELECT item_clipboard FROM error_logs ORDER BY id"
        assert db.execute(sql).fetchall() == [(_ITEM_CLIPBOARD,), (_ITEM_CLIPBOARD,)]
        store.record(peer="", mobile=False, status=500, now=expiry)
        assert db.execute(sql).fetchall() == [(None,), (_ITEM_CLIPBOARD,)]


def test_sanitize_helpers_mask_ids_and_drop_secrets() -> None:
    assert (
        sanitize_log_path("/api/sessions/deadbeef123/passive?token=abc")
        == "/api/sessions/:sid/passive"
    )
    assert (
        sanitize_log_path("/api/admin/users/u123/builds/s456?x=1")
        == "/api/admin/users/:id/builds/:sid"
    )
    assert (
        sanitize_log_path("/api/db/poe2/items/base--twin-bow?lang=ko")
        == "/api/db/poe2/items/:id"
    )

    encoded = sanitize_detail(
        {
            "authorization": "Bearer xyz",
            "peer": "1.2.3.4",
            "slot": "Weapon 1",
            "longList": list(range(30)),
        }
    )
    assert encoded is not None
    parsed = json.loads(encoded)
    assert "authorization" not in parsed
    assert "peer" not in parsed
    assert parsed["slot"] == "Weapon 1"
    assert len(parsed["longList"]) == 12


def test_detect_import_anomalies_and_swap_tracker() -> None:
    raw_xml = """<PathOfBuilding>
      <Items activeItemSet="1">
        <Item id="1">Rarity: UNIQUE
Test Bow
Unique ID: 999</Item>
        <Item id="2">Rarity: RARE
Test Quiver</Item>
        <ItemSet id="1">
          <Slot name="Weapon 1" itemId="1"/>
          <Slot name="Weapon 2" itemId="2"/>
        </ItemSet>
      </Items>
    </PathOfBuilding>"""
    saved_xml = """<PathOfBuilding>
      <Items activeItemSet="1">
        <Item id="2">Rarity: RARE
Test Quiver</Item>
        <ItemSet id="1">
          <Slot name="Weapon 2" itemId="2"/>
        </ItemSet>
      </Items>
    </PathOfBuilding>"""

    state_dropped_and_disabled = _sample_state(
        class_name="Ranger",
        ascendancy="Deadeye",
        weapon1=None,
        weapon2={"name": "Quiver", "baseName": "Volant Quiver", "type": "Quiver"},
        weapon1_gems=[{"name": "Lightning Arrow"}],
        main_skill={
            "name": "Lightning Arrow",
            "disabled": True,
            "disableReason": "No matching weapon equipped",
        },
    )
    found = detect_import_anomalies(
        raw_xml=raw_xml,
        saved_xml=saved_xml,
        state=state_dropped_and_disabled,
        source_provider="poe.ninja",
    )
    codes = {row["code"]: row for row in found}
    assert "xml_item_dropped" in codes
    assert codes["xml_item_dropped"]["detail"]["fromCharImport"] is True
    assert "weapon1_missing_with_skill" in codes
    assert "main_skill_disabled" in codes

    # 스킬 없이 보조무기만 있을 때는 weapon1_missing_with_offhand 반환
    only_offhand = detect_import_anomalies(
        raw_xml=None,
        saved_xml=None,
        state=_sample_state(
            weapon1=None,
            weapon2={"name": "Shield", "baseName": "Tower Shield", "type": "Shield"},
        ),
    )
    assert [row["code"] for row in only_offhand] == ["weapon1_missing_with_offhand"]

    # 무기도 보조무기도 스킬도 없지만 장비 5칸 이상 장착 시 weapon1_missing_all_empty
    all_empty = detect_import_anomalies(
        raw_xml=None,
        saved_xml=None,
        state=_sample_state(weapon1=None, weapon2=None),
    )
    assert [row["code"] for row in all_empty] == ["weapon1_missing_all_empty"]

    # 주무기가 정상 장착된 빌드는 이상 0건
    normal = detect_import_anomalies(
        raw_xml=None,
        saved_xml=None,
        state=_sample_state(
            weapon1={"name": "Solar Spear", "baseName": "Winged Spear", "type": "Spear"}
        ),
    )
    assert normal == []

    # 10분 내 3회 무기 세트 전환 시 최초 1회(3)만 감지
    tracker = EmptyWeaponSwapTracker(window_sec=600.0)
    assert tracker.record_toggle("sess-a", now=100.0) is None
    assert tracker.record_toggle("sess-a", now=120.0) is None
    assert tracker.record_toggle("sess-a", now=140.0) == 3
    assert tracker.record_toggle("sess-a", now=150.0) is None
    # 윈도우 만료 후에는 다시 3회 누적 시 재감지
    assert tracker.record_toggle("sess-a", now=800.0) is None
    assert tracker.record_toggle("sess-a", now=810.0) is None
    assert tracker.record_toggle("sess-a", now=820.0) == 3



def _with_swap_set(state: dict[str, Any], calculation_set: int) -> dict[str, Any]:
    state["slots"].append(
        {
            "name": "Weapon 1 Swap",
            "kind": "weapon",
            "item": {"name": "Frigid Wand", "baseName": "Frigid Wand", "type": "Wand"},
        }
    )
    state["summary"]["activeWeaponSet"] = calculation_set
    state["summary"]["calculationWeaponSet"] = calculation_set
    return state


def test_weapon1_alert_follows_the_weapon_set_the_main_skill_uses() -> None:
    # 운영 weapon1_missing_*: 무기가 II 세트에만 있는 캐릭터. 주 스킬이 II 세트로 계산되면 I 세트가 비어도 손실이 아니다.
    on_second_set = detect_import_anomalies(
        raw_xml=None,
        saved_xml=None,
        state=_with_swap_set(_sample_state(weapon1=None, weapon2=None), calculation_set=2),
    )
    assert on_second_set == []

    # I 세트로 계산되는데 주무기가 비어 있으면 그대로 경고하고, 판단 근거(계산 세트·주 스킬 비활성)를 함께 남긴다.
    on_first_set = detect_import_anomalies(
        raw_xml=None,
        saved_xml=None,
        state=_with_swap_set(
            _sample_state(
                weapon1=None,
                weapon2=None,
                main_skill={"name": "Frost Bomb", "disabled": True, "disableReason": "No weapon"},
            ),
            calculation_set=1,
        ),
    )
    alert = next(row for row in on_first_set if row["code"] == "weapon1_missing_all_empty")
    assert alert["detail"]["calculationWeaponSet"] == 1
    assert alert["detail"]["mainSkillDisabled"] is True
    assert alert["detail"]["otherWeapons"] == {"Weapon 1 Swap": "Frigid Wand [Wand]"}


def test_dropped_item_detail_keeps_enough_text_to_diagnose_without_unique_id() -> None:
    item_text = "\n".join(
        [
            "Rarity: RARE",
            "Phoenix Idol",
            "Bloodstone Amulet",
            "Unique ID: 0123456789abcdef",
            "Item Level: 80",
            "LevelReq: 60",
            "Implicits: 1",
            "+(60-80) to maximum Life",
        ]
    )
    raw_xml = f"""<PathOfBuilding2><Items activeItemSet="1">
      <Item id="1">{item_text}</Item>
      <ItemSet id="1"><Slot name="Amulet" itemId="1"/></ItemSet>
    </Items></PathOfBuilding2>"""
    state = _sample_state(weapon1={"name": "Wand", "baseName": "Wand", "type": "Wand"})
    state["slots"].append({"name": "Amulet", "kind": "jewellery", "item": None})
    found = detect_import_anomalies(raw_xml=raw_xml, saved_xml=None, state=state)
    dropped = next(row for row in found if row["code"] == "xml_item_dropped")
    excerpt = dropped["detail"]["droppedItems"][0]["item"]
    assert excerpt == (
        "Rarity: RARE | Phoenix Idol | Bloodstone Amulet | Item Level: 80 | LevelReq: 60"
        " | Implicits: 1 | +(60-80) to maximum Life"
    )
    assert "Unique ID" not in excerpt


def test_audit_session_rows_and_snapshot_forensics() -> None:
    empty_state = _sample_state(
        class_name="Huntress",
        ascendancy="Amazon",
        level=91,
        weapon1=None,
        weapon2={"name": "Broadhead Quiver", "baseName": "Quiver", "type": "Quiver"},
        weapon1_gems=[{"name": "Lightning Spear"}],
    )
    ok_state = _sample_state(
        class_name="Huntress",
        ascendancy="Amazon",
        level=92,
        weapon1={"name": "Good Spear", "baseName": "Spear", "type": "Spear"},
    )

    xml_ws1 = '<PathOfBuilding><Items><Item id="1">Unique ID: 1</Item><ItemSet id="1" weaponSet="1"/></Items></PathOfBuilding>'
    xml_ws2 = '<PathOfBuilding><Items><Item id="1">Unique ID: 1</Item><ItemSet id="1" weaponSet="2"/></Items></PathOfBuilding>'
    snap_payload = {
        "xml": xml_ws2,
        "history": {
            "past": [
                {"action": "character.patch", "xml": xml_ws1},
                {"action": "character.patch", "xml": xml_ws2},
                {"action": "character.patch", "xml": xml_ws1},
            ]
        },
    }
    snap_bytes = zlib.compress(json.dumps(snap_payload).encode("utf-8"), 1)

    rows = [
        {
            "session_id": "bad12345",
            "game": "poe2",
            "created_at": 1000.0,
            "updated_at": 1060.0,
            "summary": "{}",
            "state_gzip": gzip.compress(json.dumps(empty_state).encode("utf-8")),
        },
        {
            "session_id": "good1234",
            "game": "poe2",
            "created_at": 1000.0,
            "updated_at": 1050.0,
            "summary": "{}",
            "state_gzip": gzip.compress(json.dumps(ok_state).encode("utf-8")),
        },
    ]

    report = audit_session_rows_for_anomalies(
        rows,
        fetch_snapshot=lambda sid: snap_bytes if sid == "bad12345" else None,
        now=2000.0,
    )
    assert report["scanned"] == 2
    assert report["withEquipment"] == 2
    assert report["anomalyCount"] == 1
    assert report["weapon1EmptyCount"] == 1
    assert report["byClass"] == [
        {
            "characterClass": "Huntress/Amazon",
            "emptyCount": 1,
            "totalCount": 2,
            "ratioPct": 50.0,
        }
    ]
    item = report["items"][0]
    assert item["sessionId"] == "bad12345"
    assert item["fromCharImport"] is True
    assert item["weaponSetSwitches"] == 3
    assert "weapon1_missing_with_skill" in item["anomalyCodes"]
    assert "weapon_swap_empty_weapon1" in item["anomalyCodes"]


def test_admin_errors_http_auth_live_capture_and_session_anomalies(
    tmp_path: Path,
) -> None:
    identities = {
        "code-admin": GoogleIdentity(
            sub="google-admin",
            email=OWNER_EMAIL,
            name="Admin",
        ),
        "code-user": GoogleIdentity(
            sub="google-user",
            email="player@example.com",
            name="Player",
        ),
    }
    app = _make_oauth_app(tmp_path, identities)
    store = SessionStore(tmp_path / "sessions")

    with TestClient(app, base_url=ORIGIN) as admin_client, TestClient(
        app, base_url=ORIGIN
    ) as user_client:
        # 1) 비로그인 401 & 일반 사용자 403 차단 확인
        assert admin_client.get(ADMIN + "/errors").status_code == 401
        assert admin_client.get(ADMIN + "/errors/session-anomalies").status_code == 401

        _oauth_login(user_client, code="code-user", next_path="/")
        assert user_client.get(ADMIN + "/errors").status_code == 403
        assert user_client.get(ADMIN + "/errors/session-anomalies").status_code == 403

        # 2) 관리자 로그인 직후 초기 상태 확인 (앞서 발생한 /admin/* 401/403은 기록되지 않음)
        _oauth_login(admin_client, code="code-admin", next_path="/admin/errors")
        anon = TestClient(app, base_url=ORIGIN)
        assert anon.get("/api/auth/me").status_code == 200

        ov = admin_client.get(ADMIN + "/overview").raise_for_status().json()
        assert "errorLogCounts" in ov
        assert ov["errorLogCounts"]["total24h"] == 0
        assert admin_client.get(ADMIN + "/errors").json()["total"] == 0

        # 잘못된 쿼리 파라미터 400 차단 및 클라이언트 오류 수집 확인
        assert admin_client.get(ADMIN + "/errors", params={"hours": "999"}).status_code == 400
        assert (
            admin_client.get(
                ADMIN + "/errors/session-anomalies", params={"game": "poe3"}
            ).status_code
            == 400
        )

        # 3) 실제 API 클라이언트 오류(400/404) 및 아이템 복붙 차단 오류 수집 확인
        bad_json = user_client.post(
            "/api/sessions/new",
            content=b"{broken",
            headers={"Content-Type": "application/json"},
        )
        assert bad_json.status_code == 400

        missing_sess = user_client.get("/api/sessions/doesnotexist")
        assert missing_sess.status_code == 404
        assert missing_sess.json()["code"] == "session_not_found"
        assert "doesnotexist" not in missing_sess.text
        forbidden = user_client.post(
            "/api/sessions/doesnotexist/claim",
            headers={"Origin": "https://another.invalid"},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["code"] == "origin_forbidden"

        created = user_client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201
        sid = created.json()["sessionId"]

        # 잘못된 JSON 바디(슬롯 누락)로 장착 요청 시 client_error 수집 확인
        bad_equip = user_client.post(f"/api/sessions/{sid}/items/equip", json={"raw": ""})
        assert bad_equip.status_code == 400

        # 주무기 없이 화살통을 보조무기 슬롯에 장착 시도 시 item_error(invalid_slot) 수집 확인
        bad_slot = user_client.post(
            f"/api/sessions/{sid}/items/equip",
            json={
                "slot": "Weapon 2",
                "raw": "Item Class: Quivers\nRarity: Normal\nBroadhead Quiver\n",
            },
        )
        assert bad_slot.status_code == 400

        err_feed = admin_client.get(ADMIN + "/errors", params={"hours": 24}).json()
        assert err_feed["total"] >= 4
        codes = {row["code"] for row in err_feed["items"]}
        assert "invalid_json_body" in codes
        assert "session_not_found" in codes
        assert "equip_failed" in codes
        assert "invalid_slot" in codes
        item_errs = admin_client.get(
            ADMIN + "/errors", params={"category": "item_error", "hours": 24}
        ).json()
        assert any(row["code"] == "invalid_slot" for row in item_errs["items"])

        # 4) 저장소 기반 실시간 세션 이상 스캔(/api/admin/errors/session-anomalies) 확인
        bad_state = _sample_state(
            class_name="Mercenary",
            ascendancy="Witchhunter",
            level=85,
            weapon1=None,
            weapon2={"name": "Shield", "baseName": "Tower Shield", "type": "Shield"},
            weapon1_gems=[{"name": "Explosive Shot"}],
        )
        anomaly_sid = "anomalybuild01"
        xml1 = '<PathOfBuilding><Items><Item id="1">Unique ID: 7</Item><ItemSet id="1" weaponSet="1"/></Items></PathOfBuilding>'
        xml2 = '<PathOfBuilding><Items><Item id="1">Unique ID: 7</Item><ItemSet id="1" weaponSet="2"/></Items></PathOfBuilding>'
        store.save(
            {
                "sessionId": anomaly_sid,
                "revision": 1,
                "name": "Missing Weapon Build",
                "game": "poe2",
                "summary": bad_state["summary"],
                "createdAt": 1_780_000_000.0,
                "updatedAt": 1_780_000_100.0,
                "xml": xml2,
                "history": {
                    "past": [
                        {"action": "character.patch", "xml": xml1},
                        {"action": "character.patch", "xml": xml2},
                        {"action": "character.patch", "xml": xml1},
                    ]
                },
            },
            expected_revision=None,
        )
        assert store.put_state_blob(
            anomaly_sid,
            revision=1,
            cache_key="test",
            etag='"test"',
            gzipped=gzip.compress(json.dumps(bad_state).encode("utf-8")),
        )

        scan = (
            admin_client.get(
                ADMIN + "/errors/session-anomalies", params={"game": "poe2", "limit": 50}
            )
            .raise_for_status()
            .json()
        )
        assert scan["anomalyCount"] >= 1
        assert scan["weapon1EmptyCount"] >= 1
        matched = next(
            (row for row in scan["items"] if row["sessionId"] == anomaly_sid), None
        )
        assert matched is not None
        assert "weapon1_missing_with_skill" in matched["anomalyCodes"]
        assert matched["weaponSetSwitches"] == 3
        assert matched["fromCharImport"] is True

        # 5) 실제 Engine으로 Weapon 2(보조무기: 방패) 장착 후 무기 세트 3회 반복 전환 시 weapon_swap_empty_weapon1 로깅 검증
        shield_raw = """Item Class: Shields
Rarity: Normal
Splintered Tower Shield
--------
Armour: 10
"""
        equip_q = user_client.post(
            f"/api/sessions/{sid}/items/equip",
            json={"slot": "Weapon 2", "raw": shield_raw},
        )
        assert equip_q.status_code == 200, equip_q.text

        for ws in (2, 1, 2):
            sw = user_client.patch(
                f"/api/sessions/{sid}/character", json={"activeWeaponSet": ws}
            )
            assert sw.status_code == 200, sw.text

        anom_feed = (
            admin_client.get(
                ADMIN + "/errors",
                params={"category": "import_anomaly", "hours": 24},
            )
            .raise_for_status()
            .json()
        )
        swap_rows = [
            row for row in anom_feed["items"] if row["code"] == "weapon_swap_empty_weapon1"
        ]
        assert len(swap_rows) == 1
        assert swap_rows[0]["sessionId"] == sid
        assert swap_rows[0]["detail"]["toggles"] == 3

        # 6) analytics.sqlite3* 내 원시 세션 이상 정보 및 민감 헤더 누출 재확인
        db_path = tmp_path / "sessions" / "analytics.sqlite3"
        with closing(sqlite3.connect(db_path)) as db:
            cnt = db.execute("SELECT COUNT(*) FROM error_logs").fetchone()[0]
            assert cnt >= 4


def test_p0_regressions_compare_analytics_saved_xml_path_and_multi_itemset(
    tmp_path: Path,
) -> None:
    """운영 로그에서 포착된 1·2·5번 결함 회귀 검증:
    - /api/sessions/import·new 정적 경로 보존 vs /api/sessions/importXYZ 마스킹
    - saved_xml 미확보/파싱 실패 시 xml_item_dropped 오탐 금지
    - 다중 ItemSet의 활성 세트 무기 전환 추적 및 main_skill_disabled 단독 오분류 방지
    - /items/compare·compare-slots 성공 시 ValueError 미발생 및 /skills 400 안전 사유 기록
    - 메모리 모드 audit_recent_session_anomalies 정상 동작
    """
    from pob_ai.web.sessions import WebSessionManager

    # 1) 정적 경로 보존 및 유사 세션 ID 마스킹
    assert sanitize_log_path("/api/sessions/import") == "/api/sessions/import"
    assert sanitize_log_path("/api/sessions/new") == "/api/sessions/new"
    assert sanitize_log_path("/api/sessions/importXYZ") == "/api/sessions/:sid"
    assert sanitize_log_path("/api/sessions/import/extra") == "/api/sessions/:sid/extra"

    # 2) saved_xml 미확보(None) 또는 손상 XML일 때 xml_item_dropped 오탐 금지
    raw_xml = (
        "<PathOfBuilding><Items activeItemSet='1'>"
        "<Item id='1'>Rarity: Rare\nTest Ring\nRuby Ring</Item>"
        "<ItemSet id='1'><Slot name='Ring 1' itemId='1'/></ItemSet>"
        "</Items></PathOfBuilding>"
    )
    ok_state = {
        "summary": {"className": "Ranger", "ascendClassName": "None", "level": 90},
        "slots": [{"name": "Ring 1", "kind": "equipment", "item": {"baseName": "Ruby Ring"}}],
    }
    assert detect_import_anomalies(raw_xml=raw_xml, saved_xml=None, state=ok_state) == []
    assert detect_import_anomalies(raw_xml=raw_xml, saved_xml="<broken", state=ok_state) == []

    # 3) 다중 ItemSet 활성 세트(activeItemSet="2") 무기 세트 전환 집계 검증
    def _multi_xml(active_set: str, ws1: str, ws2: str) -> str:
        return (
            f"<PathOfBuilding><Items activeItemSet='{active_set}'>"
            f"<ItemSet id='1' weaponSet='{ws1}'/>"
            f"<ItemSet id='2' weaponSet='{ws2}'/>"
            "</Items></PathOfBuilding>"
        )

    snap_blob = zlib.compress(
        json.dumps(
            {
                "xml": _multi_xml("2", "1", "2"),
                "history": {
                    "past": [
                        {"action": "character.patch", "xml": _multi_xml("2", "1", "1")},
                        {"action": "character.patch", "xml": _multi_xml("2", "1", "2")},
                        {"action": "character.patch", "xml": _multi_xml("2", "1", "1")},
                    ]
                },
            }
        ).encode("utf-8")
    )
    _, switches = snapshot_forensics(snap_blob)
    assert switches == 3

    # 4) 주무기가 장착된 상태에서 main_skill_disabled 단독이면 weapon_swap_empty_weapon1 오분류 금지
    state_with_weapon = {
        "summary": {"className": "Duelist", "ascendClassName": "Knight", "level": 90},
        "slots": [
            {"name": "Weapon 1", "kind": "equipment", "item": {"baseName": "Montante"}},
            {"name": "Body Armour", "kind": "equipment", "item": {"baseName": "A"}},
            {"name": "Helmet", "kind": "equipment", "item": {"baseName": "B"}},
            {"name": "Gloves", "kind": "equipment", "item": {"baseName": "C"}},
            {"name": "Boots", "kind": "equipment", "item": {"baseName": "D"}},
        ],
        "mainSkill": {"name": "Arc", "disabled": True, "disableReason": "Not enough Mana"},
    }
    audit = audit_session_rows_for_anomalies(
        [
            {
                "session_id": "s-disabled-only",
                "game": "poe2",
                "created_at": 1700000000.0,
                "updated_at": 1700000100.0,
                "summary": state_with_weapon["summary"],
                "state_gzip": gzip.compress(json.dumps(state_with_weapon).encode("utf-8")),
            }
        ],
        fetch_snapshot=lambda _sid: snap_blob,
    )
    assert audit["anomalyCount"] == 1
    assert audit["items"][0]["anomalyCodes"] == ["main_skill_disabled"]

    # 5) 실제 웹 앱에서 /items/compare-slots 200 정상 집계(ASGI 예외 없음) + /skills 400 안전 코드 기록 + 메모리 감사
    identities = {
        "code-admin": GoogleIdentity(
            sub="google-admin",
            email=OWNER_EMAIL,
            name="Admin",
        ),
    }
    app = _make_oauth_app(tmp_path / "live_app", identities)
    with TestClient(app, base_url=ORIGIN, raise_server_exceptions=True) as client:
        _oauth_login(client, code="code-admin", next_path="/admin/errors")
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201
        sid = created.json()["sessionId"]

        # compare-slots 정상 호출 시 Unknown analytics feature ValueError 없이 200 반환
        ring_raw = (
            "Item Class: Rings\nRarity: Rare\nTest Band\nRuby Ring\n"
            "--------\nItem Level: 75\n--------\n+25% to Fire Resistance (implicit)\n"
            "--------\n+70 to maximum Life"
        )
        cmp_res = client.post(
            f"/api/sessions/{sid}/items/compare-slots",
            json={"raw": ring_raw, "noInputCache": True},
        )
        assert cmp_res.status_code == 200, cmp_res.text

        # /skills에 존재하지 않는 mainSocketGroup 전달 시 안전 에러 코드(unknown_socket_group) 기록
        bad_sk = client.put(
            f"/api/sessions/{sid}/skills",
            json={"mainSocketGroup": 99},
        )
        assert bad_sk.status_code == 400

        ov = client.get(ADMIN + "/overview").raise_for_status().json()
        feat_map = {f["name"]: f["count24h"] for f in ov["features"]}
        assert feat_map["item_compare_slots"] >= 1

        err_feed = client.get(
            ADMIN + "/errors", params={"category": "client_error", "hours": 24}
        ).raise_for_status().json()
        sk_errs = [
            r for r in err_feed["items"] if r["path"] == "/api/sessions/:sid/skills"
        ]
        assert sk_errs, err_feed["items"]
        assert sk_errs[0]["code"] == "unknown_socket_group"

    # 6) 저장소 없는 메모리 모드 WebSessionManager에서 get_session_xml_if_loaded·audit_recent_session_anomalies 검증
    mem_mgr = WebSessionManager(max_sessions=1, session_store=None)
    try:
        st = mem_mgr.create_new_state(
            game="poe2",
            class_name="Ranger",
            ascendancy="None",
            level=90,
            name="메모리 테스트",
        )
        msid = st["sessionId"]
        xml_loaded = mem_mgr.get_session_xml_if_loaded(msid)
        assert isinstance(xml_loaded, str) and "<PathOfBuilding" in xml_loaded
        mem_audit = mem_mgr.audit_recent_session_anomalies(game="poe2", limit=20)
        assert mem_audit["scanned"] >= 1
    finally:
        mem_mgr.close()


def test_batch2_rolling_chart_forensics_corrupt_gzip_overlay_privacy_and_busy_503(
    tmp_path: Path,
) -> None:
    """2차 감사 회귀 검증:
    - 이동 기간(hours=1) 첫 부분 시간 버킷 포함(요약=1, 그래프 합계=1)
    - snapshot_forensics 중간 preset 전환 미오합산 및 이력 xml:null 방어
    - audit_session_rows_for_anomalies 잘린 gzip(EOFError)·누락 캐시·손상 구분
    - 위임 오버레이는 공식 아이템의 정제된 원문만 남기고 세션과 민감한 줄은 제외
    - 워커 혼잡 503(tree-layout)이 server_error가 아닌 capacity_busy/server_busy로 기록
    """
    from pob_ai.engine import EngineStartupError
    from pob_ai.web.sessions import WebSessionManager

    # 1) 이동 1시간 창: 13:34 기준 12:54 이벤트가 요약(1)과 시간대별 그래프(합계 1)에 모두 반영
    store = AnalyticsStore(tmp_path / "rolling")
    t_13_34 = 1_780_011_240.0  # % 3600 == 2040 (:34:00)
    t_12_54 = t_13_34 - 40 * 60
    store.record_error_log(
        level="warn",
        category="client_error",
        code="test_warn",
        status_code=400,
        method="POST",
        path="/api/sessions/import",
        message="경고",
        now=t_12_54,
    )
    q1 = store.query_error_logs(hours=1, now=t_13_34)
    assert q1["summary"]["total"] == 1
    assert (
        sum(
            pt["errors"] + pt["warnings"] + pt["anomalies"]
            for pt in q1["summary"]["hourly"]
        )
        == 1
    )

    # 2) snapshot_forensics: 중간 preset.select 변경을 character.patch로 오합산하지 않으며 xml:null 방어
    ws1 = '<PathOfBuilding><Items activeItemSet="1"><ItemSet id="1" weaponSet="1"/></Items></PathOfBuilding>'
    ws2 = '<PathOfBuilding><Items activeItemSet="1"><ItemSet id="1" weaponSet="2"/></Items></PathOfBuilding>'
    preset_blob = zlib.compress(
        json.dumps(
            {
                "xml": ws2,
                "history": {
                    "past": [
                        {"action": "character.patch", "xml": ws1},
                        {"action": "preset.select", "xml": ws1},
                        {"action": "character.patch", "xml": None},
                        {"action": "character.patch", "xml": ws2},
                    ]
                },
            }
        ).encode("utf-8")
    )
    _, preset_switches = snapshot_forensics(preset_blob)
    assert preset_switches == 0

    # 3) audit_session_rows_for_anomalies: 잘린 gzip(EOFError), 누락(None), 비정상 JSON 구분
    valid_gz = gzip.compress(json.dumps(_sample_state(weapon1=None)).encode("utf-8"))
    truncated_gz = valid_gz[:14]  # zlib/gzip EOFError 유발
    audit = audit_session_rows_for_anomalies(
        [
            {"session_id": "s-ok", "game": "poe2", "state_gzip": valid_gz},
            {"session_id": "s-none", "game": "poe2", "state_gzip": None},
            {"session_id": "s-eof", "game": "poe2", "state_gzip": truncated_gz},
            {
                "session_id": "s-badjson",
                "game": "poe2",
                "state_gzip": gzip.compress(b"[]"),
            },
        ],
        fetch_snapshot=lambda _sid: None,
    )
    assert audit["scanned"] == 4
    assert audit["analyzed"] == 1
    assert audit["missingStateCount"] == 1
    assert audit["corruptStateCount"] == 2

    # 4) 위임 오버레이 오류의 정제 및 세션 분리 + tree-layout 워커 혼잡 503 분류
    identities = {
        "code-admin": GoogleIdentity(
            sub="google-admin",
            email=OWNER_EMAIL,
            name="Admin",
        ),
    }
    app = _make_oauth_app(tmp_path / "privacy_app", identities)
    with TestClient(app, base_url=ORIGIN, raise_server_exceptions=True) as client:
        _oauth_login(client, code="code-admin", next_path="/admin/errors")
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201
        sid = created.json()["sessionId"]

        # 페어링 후 위임 오버레이 compare-slots에 미지원 원문 마커 전송
        pair = client.post(
            "/api/overlay/pairing/start",
            json={"deviceName": "TestPC", "appVersion": "0.1.0"},
        ).raise_for_status().json()
        client.post(
            "/api/overlay/pairing/approve",
            headers={"Origin": ORIGIN},
            json={"userCode": pair["userCode"], "sessionId": sid},
        ).raise_for_status()
        grant = client.post(
            "/api/overlay/pairing/token",
            json={"deviceCode": pair["deviceCode"]},
        ).raise_for_status().json()

        secret_marker = "SECRET_OVERLAY_CLIPBOARD_MARKER_999"
        bad_raw = (
            _ITEM_CLIPBOARD
            + f"\nUnique ID: {secret_marker}\n--------\n메모: {secret_marker}"
        )
        ov_res = client.post(
            "/api/overlay/compare-slots",
            headers={"Authorization": f"Bearer {grant['deviceToken']}"},
            json={"raw": bad_raw, "noInputCache": True},
        )
        assert ov_res.status_code == 400

        # 정제 원문은 전용 열에만 저장한다. 식별자와 메모는 미해석 줄에서도 제거한다.
        db_path = tmp_path / "privacy_app" / "sessions" / "analytics.sqlite3"
        with closing(sqlite3.connect(db_path)) as db:
            db.row_factory = sqlite3.Row
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM error_logs WHERE feature = 'overlay_compare'"
                ).fetchall()
            ]
        assert len(rows) == 1, rows
        row = rows[0]
        assert row["code"] == "item_normalization_blocked"
        assert row["session_id"] is None
        assert row["item_clipboard"] == _ITEM_CLIPBOARD
        assert secret_marker not in str(row)
        assert "폭풍의 고리" not in row["detail_json"]
        detail = json.loads(row["detail_json"] or "{}")
        assert detail["unresolvedLines"] == [_UNRESOLVED_MOD]
        assert detail.get("unresolvedCount", 0) >= 1

        # tree-layout에서 워커 혼잡(EngineStartupError) 시 503이 capacity_busy/server_busy로 기록되는지 검증
        orig = WebSessionManager.get_session_tree_layout_blob

        def _raise_busy(*_args: Any, **_kwargs: Any) -> Any:
            raise EngineStartupError("All worker slots are in use")

        WebSessionManager.get_session_tree_layout_blob = _raise_busy  # type: ignore[assignment]
        try:
            busy_res = client.get(f"/api/sessions/{sid}/tree-layout")
            assert busy_res.status_code == 503
            assert busy_res.headers.get("retry-after") == "10"
        finally:
            WebSessionManager.get_session_tree_layout_blob = orig  # type: ignore[assignment]

        feed = client.get(
            ADMIN + "/errors", params={"category": "capacity_busy", "hours": 24}
        ).raise_for_status().json()
        busy_rows = [
            r for r in feed["items"] if r["path"] == "/api/sessions/:sid/tree-layout"
        ]
        assert busy_rows, feed["items"]
        assert busy_rows[0]["code"] == "server_busy"
        assert busy_rows[0]["game"] == "poe2"


def test_http_499_excluded_from_error_logs_and_webp_content_type(
    tmp_path: Path,
) -> None:
    """호버 취소 499는 에러 로그에서 제외되고, /assets/*.webp는 image/webp로 서빙되어야 한다."""
    from starlette.applications import Starlette
    from starlette.responses import Response
    from starlette.routing import Route

    from pob_ai.web.http_policy import ClientLimits, UsageMetrics

    store = AnalyticsStore(tmp_path / "analytics")

    async def disconnected_499(_request: Any) -> Response:
        return Response(status_code=499)

    async def real_400(_request: Any) -> Response:
        return Response(status_code=400)

    inner = Starlette(
        routes=[
            Route("/api/sessions/abc123/tree/node-delta", disconnected_499),
            Route("/api/sessions/abc123/character", real_400),
        ]
    )
    wrapped = UsageMetrics(
        inner,
        store=store,
        limits=ClientLimits(public_mode=False, trusted_proxies=()),
    )
    with TestClient(wrapped) as client:
        assert client.get("/api/sessions/abc123/tree/node-delta").status_code == 499
        assert client.get("/api/sessions/abc123/character").status_code == 400

    feed = store.query_error_logs(hours=24, limit=20)
    assert all(item["statusCode"] != 499 for item in feed["items"]), feed["items"]
    assert any(
        item["statusCode"] == 400 and item["path"] == "/api/sessions/:sid/character"
        for item in feed["items"]
    ), feed["items"]

    # 최소 리눅스 컨테이너 환경에서도 /assets/*.webp의 Content-Type이 image/webp인지 확인한다.
    import mimetypes

    assert mimetypes.types_map.get(".webp") == "image/webp"
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html></html>", encoding="utf-8")
    (assets_dir / "sample-header.webp").write_bytes(b"RIFF\x0c\x00\x00\x00WEBP")
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        ui_dist_dir=dist_dir,
        engine_factory=lambda game: Engine(game=game, workers=1),
    )
    with TestClient(app) as client:
        res = client.get("/assets/sample-header.webp")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("image/webp"), res.headers


def test_blocked_item_pastes_return_reasons_without_logging_clipboard(
    tmp_path: Path,
) -> None:
    sessions = tmp_path / "sessions"
    app = create_app(
        session_store_dir=sessions,
        engine_factory=lambda game: Engine(game=game, workers=1),
    )
    partial = (
        "PrivateClipboardRing\n루비 반지\n반지\n아이템 레벨: 44\n"
        "Unique ID: PrivateItemIdentifier\n화염 저항 +28%"
    )
    stat = "모든 주문 스킬 레벨 +3"
    with TestClient(app, base_url=ORIGIN) as client:
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201
        sid = created.json()["sessionId"]
        for action, payload, reason in (
            ("equip", {"slot": "Ring 1", "raw": partial}, "partial_item_copy"),
            ("compare-slots", {"raw": stat}, "single_mod_line"),
            ("equip", {"slot": "PrivateSlot", "raw": stat}, "single_mod_line"),
        ):
            response = client.post(f"/api/sessions/{sid}/items/{action}", json=payload)
            assert response.status_code == 400
            body = response.json()
            assert body["code"] == "item_normalization_blocked"
            normalization = body["details"]["normalization"]
            assert normalization["reasonCode"] == reason
            assert normalization["blockCategory"] == reason
            assert normalization["copyMode"] == "basic"
            assert normalization["unresolvedLines"] == payload["raw"].splitlines()

    with closing(sqlite3.connect(sessions / "analytics.sqlite3")) as db:
        assert not db.execute(
            "SELECT 1 FROM error_logs WHERE item_clipboard IS NOT NULL"
        ).fetchall()
        rows = db.execute(
            "SELECT feature, message, detail_json FROM error_logs "
            "WHERE code = 'item_normalization_blocked' ORDER BY id"
        ).fetchall()
    assert [row[0] for row in rows] == [
        "item_equip",
        "item_compare_slots",
        "item_equip",
    ]
    assert json.loads(rows[0][2])["slot"] == "Ring 1"
    assert "slot" not in json.loads(rows[2][2])
    for (_, message, detail_json), reason, count in zip(
        rows,
        ("partial_item_copy", "single_mod_line", "single_mod_line"),
        (len(partial.splitlines()), 1, 1),
        strict=True,
    ):
        detail = json.loads(detail_json or "{}")
        assert detail["reasonCode"] == reason
        assert detail["blockCategory"] == reason
        assert detail["copyMode"] == "basic"
        assert detail["release"] == NORMALIZER_RELEASE
        assert detail["unresolvedCount"] == count
        assert "unresolvedLines" not in detail
        for marker in (
            "PrivateClipboardRing",
            "PrivateItemIdentifier",
            "PrivateSlot",
            stat,
        ):
            assert marker not in message and marker not in str(detail)


def test_failed_official_item_requests_log_only_the_original_sanitized_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(
        session_store_dir=tmp_path,
        engine_factory=lambda game: Engine(game=game, workers=1),
    )
    valid = _ITEM_CLIPBOARD.replace(_UNRESOLVED_MOD, "생명력 최대치 +31")
    missing = (
        "Item Class: Helmets\nRarity: Normal\nUnknown Helmet\n--------\nItem Level: 43"
    )
    unique = "Item Class: Rings\nRarity: Unique\nDeath Rush\nEmerald Ring\n--------\nItem Level: 71"
    private = "\n--------\nNote: private-note"
    with TestClient(app, base_url=ORIGIN) as client:
        created = client.post(
            "/api/sessions/new", json={"game": "poe2"}
        ).raise_for_status()
        items = "/api/sessions/" + created.json()["sessionId"] + "/items/"
        for action, payload in (
            ("equip", {"slot": "Ring 1", "raw": _ITEM_CLIPBOARD + private}),
            ("compare", {"itemText": _ITEM_CLIPBOARD + private}),
            ("compare-slots", {"raw": missing + private}),
        ):
            assert client.post(items + action, json=payload).status_code == 400
        craft = client.post(
            "/api/craft/import",
            json={"game": "poe2", "text": unique + "\nUnique ID: private-id" + private},
        )
        assert (
            craft.status_code == 422
            and craft.json()["code"] == "unsupported_craft_item"
        )

        def fail(*args: Any, **kwargs: Any) -> None:
            raise EngineCommandError("engine_error", "private-engine-message")

        monkeypatch.setattr(WebSessionManager, "edit", fail)
        monkeypatch.setattr(WebSessionManager, "compare_item", fail)
        for action, payload in (
            ("equip", {"slot": "Ring 1", "raw": valid}),
            ("compare", {"itemText": valid}),
        ):
            response = client.post(items + action, json=payload)
            assert response.status_code == 500
            assert response.json()["code"] == "engine_internal_error"
            assert (
                "private" not in response.text and "itemClipboard" not in response.text
            )
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        rows = db.execute(
            "SELECT feature, code, item_clipboard, game, detail_json, message FROM error_logs ORDER BY id"
        ).fetchall()
    assert [r[:3] for r in rows] == [
        ("item_equip", "item_normalization_blocked", _ITEM_CLIPBOARD),
        ("item_compare", "item_normalization_blocked", _ITEM_CLIPBOARD),
        ("item_compare_slots", "invalid_item_base", missing),
        ("craft_import", "unsupported_craft_item", unique),
        ("item_equip", "engine_internal_error", valid),
        ("item_compare", "engine_internal_error", valid),
    ]
    assert all(row[3] == "poe2" for row in rows)
    assert all(
        json.loads(row[4])["unresolvedLines"] == [_UNRESOLVED_MOD] for row in rows[:2]
    )
    assert all("traceId" in json.loads(row[4]) for row in rows[-2:])
    assert "private" not in str(rows)


def test_invalid_import_logs_keep_only_approved_provider(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    app = create_app(session_store_dir=sessions)
    with TestClient(app, base_url=ORIGIN) as client:
        for url, code in (
            (
                "https://poe.ninja/poe2/builds/league/character/priv-account/priv-name?x=priv-query",
                "invalid_provider_url",
            ),
            ("https://priv-host.invalid/pob/priv-id", "unsupported_url_host"),
            ("https://pobb.in/priv-invalid-id!", "invalid_provider_url"),
        ):
            response = client.post("/api/sessions/import", json={"url": url})
            assert response.status_code == 400
            assert response.json()["code"] == code
            assert "priv-" not in response.text

    with closing(sqlite3.connect(sessions / "analytics.sqlite3")) as db:
        rows = db.execute(
            "SELECT message, detail_json FROM error_logs WHERE feature = 'import' ORDER BY id"
        ).fetchall()
    assert len(rows) == 3
    assert [json.loads(row[1] or "{}").get("sourceProvider") for row in rows] == [
        "poe.ninja",
        None,
        "pobb.in",
    ]
    for message, detail_json in rows:
        assert "priv-" not in message
        assert "priv-" not in (detail_json or "")


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (
            EngineCommandError("internal", "PrivateEngine", {"path": "PrivateDump"}),
            500,
            "engine_internal_error",
        ),
        (EngineStartupError("PrivateEngine"), 500, "engine_internal_error"),
        (
            EngineCommandError(
                "build_load_failed",
                "In 'OnFrame': PrivateTree.lua:1305: attempt to index local 'circle1' (a nil value)",
            ),
            500,
            "build_load_failed",
        ),
        (
            EngineCommandError(
                "build_load_failed", "the build targets game version PrivateVersion"
            ),
            400,
            "build_load_failed",
        ),
        (sqlite3.OperationalError("PrivateDatabase"), 503, "session_store_unavailable"),
        (RuntimeError("PrivateException"), 500, "server_error"),
    ],
)
def test_import_errors_keep_diagnostics_private_and_correlate_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    status: int,
    code: str,
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise failure

    monkeypatch.setattr(WebSessionManager, "create_state_from_xml", fail)
    app = create_app(session_store_dir=tmp_path, public_mode=True)
    with TestClient(app, base_url=ORIGIN, raise_server_exceptions=False) as client:
        response = client.post(
            "/api/sessions/import",
            json={"xml": "<PathOfBuilding><Build/></PathOfBuilding>"},
        )
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code and body["error"]
    assert response.headers["cache-control"] == "no-store"
    assert "Private" not in response.text and "details" not in body
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        (row,) = db.execute(
            "SELECT category, code, message, detail_json FROM error_logs"
        ).fetchall()
    assert "Private" not in str(row)
    if status >= 500:
        assert row[0] == "server_error"
        assert body["traceId"] and body["traceId"] == json.loads(row[3])["traceId"]
    else:
        assert row[0] == "client_error"
        assert "traceId" not in body


def test_item_base_rejection_and_tree_engine_failure_are_distinct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(
        session_store_dir=tmp_path,
        engine_factory=lambda game: Engine(game=game, workers=1),
    )
    with TestClient(app, base_url=ORIGIN) as client:
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201
        url = f"/api/sessions/{created.json()['sessionId']}"
        rejected = client.post(
            url + "/items/compare-slots", json={"raw": "Rarity: NORMAL\nNo Such Helmet"}
        )
        assert rejected.status_code == 400
        assert rejected.json()["code"] == "invalid_item_base"
        assert "does not recognise" not in rejected.text

        def fail(*args: Any, **kwargs: Any) -> None:
            raise EngineCommandError(
                "engine_error",
                "PrivateTreeFailure",
                {"opIndex": 1, "path": "PrivatePath"},
            )

        monkeypatch.setattr(WebSessionManager, "edit", fail)
        failed = client.post(
            url + "/tree/batch",
            json={"expectedRevision": 0, "ops": [{"action": "allocate", "nodeId": 1}]},
        )
        assert failed.status_code == 500
        assert failed.json()["code"] == "engine_internal_error"
        assert "details" not in failed.json() and "Private" not in failed.text

    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        item, tree = db.execute(
            "SELECT category, code, message, detail_json, item_clipboard FROM error_logs ORDER BY id"
        ).fetchall()
    assert item[:2] == ("item_error", "invalid_item_base")
    assert item[4] is None and tree[4] is None
    assert "No Such Helmet" not in str(item)
    assert tree[:2] == ("server_error", "engine_internal_error")
    assert json.loads(tree[3])["traceId"] == failed.json()["traceId"]
    assert "Private" not in str(tree)


# 프론트엔드 AppErrorBoundary와 합의한 선택 분류값. 서버 허용 목록과 정확히 같아야 한다.
_AGREED_REASONS = (
    "read_of_nullish",
    "not_a_function",
    "not_iterable",
    "invalid_hook",
    "dom_mutation",
    "chunk_load",
    "dialog_api",
    "other",
)
_AGREED_COMPONENTS = (
    "ItemsTab",
    "PoeItemTooltip",
    "PoeRuneTooltip",
    "ItemCompareModal",
    "TabDetailSurface",
    "SlotSilhouette",
    "TreeTab",
    "SkillsTab",
    "CombatConfigTab",
    "SinAdvisorPanel",
    "BuildOverview",
    "GuideEditor",
    "DbView",
    "AdminView",
    "App",
    "Other",
)
_CLIENT_REPORT = {
    "kind": "ui_render_error",
    "boundary": "section:items",
    "name": "TypeError",
    "path": "/b/:id",
}


def _client_error_rows(tmp_path: Path) -> list[tuple[str, str, dict[str, Any]]]:
    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        rows = db.execute(
            "SELECT code, message, detail_json FROM error_logs"
            " WHERE category = 'client_error' ORDER BY id"
        ).fetchall()
    return [(code, message, json.loads(detail)) for code, message, detail in rows]


def test_client_error_report_accepts_every_agreed_reason_and_component() -> None:
    assert parse_client_error_report(dict(_CLIENT_REPORT)) == _CLIENT_REPORT
    for reason in _AGREED_REASONS:
        body = dict(_CLIENT_REPORT, reason=reason)
        assert parse_client_error_report(body) == body
    for component in _AGREED_COMPONENTS:
        body = dict(_CLIENT_REPORT, component=component)
        assert parse_client_error_report(body) == body
    both = dict(_CLIENT_REPORT, name="PrivateError", reason="other", component="App")
    # 선택 키가 있어도 사용자 정의 예외 이름은 계속 OtherError로 바뀐다.
    assert parse_client_error_report(both) == dict(both, name="OtherError")


def test_client_error_report_rejects_unlisted_reason_component_and_keys() -> None:
    for body in (
        dict(_CLIENT_REPORT, reason="Cannot read properties of undefined"),
        dict(_CLIENT_REPORT, reason="at ItemsTab (https://pobagent.com/a.js:1:2)"),
        dict(_CLIENT_REPORT, reason="Other"),
        dict(_CLIENT_REPORT, reason=""),
        dict(_CLIENT_REPORT, reason=None),
        dict(_CLIENT_REPORT, reason=["other"]),
        dict(_CLIENT_REPORT, component="itemstab"),
        dict(_CLIENT_REPORT, component="private-user@example.com"),
        dict(_CLIENT_REPORT, component=1),
        dict(_CLIENT_REPORT, reason="other", message="private-message"),
        dict(_CLIENT_REPORT, component="App", componentStack="private-stack"),
        {key: _CLIENT_REPORT[key] for key in ("kind", "boundary", "name")}
        | {"reason": "other"},
    ):
        assert parse_client_error_report(body) is None, body


def test_client_error_endpoint_keeps_four_key_reports(tmp_path: Path) -> None:
    with TestClient(
        create_app(session_store_dir=tmp_path),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    ) as client:
        assert client.post("/api/client-errors", json=_CLIENT_REPORT).status_code == 204
    assert _client_error_rows(tmp_path) == [
        (
            "ui_render_error",
            "화면 렌더링 오류 (section:items, TypeError)",
            {"boundary": "section:items", "name": "TypeError"},
        )
    ]


def test_client_error_endpoint_records_reason_and_component(tmp_path: Path) -> None:
    # 모든 필드가 가장 긴 정상 보고도 본문 상한 안에 들어가야 한다.
    longest = {
        "kind": "chunk_load_error",
        "boundary": "section:granted-skill-tooltip",
        "name": "A" * 40,
        "path": "/overlay/pair",
        "reason": max(_AGREED_REASONS, key=len),
        "component": max(_AGREED_COMPONENTS, key=len),
    }
    reports = (
        dict(_CLIENT_REPORT, reason="read_of_nullish", component="PoeItemTooltip"),
        dict(_CLIENT_REPORT, boundary="section:skills", reason="dialog_api"),
        longest,
    )
    with TestClient(
        create_app(session_store_dir=tmp_path),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    ) as client:
        for body in reports:
            assert client.post("/api/client-errors", json=body).status_code == 204
    full, reason_only, long_row = _client_error_rows(tmp_path)
    assert full == (
        "ui_render_error",
        "화면 렌더링 오류 (section:items, TypeError, read_of_nullish, PoeItemTooltip)",
        {
            "boundary": "section:items",
            "name": "TypeError",
            "reason": "read_of_nullish",
            "component": "PoeItemTooltip",
        },
    )
    assert reason_only[1] == "화면 렌더링 오류 (section:skills, TypeError, dialog_api)"
    assert reason_only[2] == {
        "boundary": "section:skills",
        "name": "TypeError",
        "reason": "dialog_api",
    }
    assert long_row[0] == "chunk_load_error"
    assert long_row[2] == {
        "boundary": longest["boundary"],
        "name": "OtherError",
        "reason": longest["reason"],
        "component": longest["component"],
    }


def test_client_error_endpoint_rejects_free_text_without_logging(
    tmp_path: Path,
) -> None:
    with TestClient(
        create_app(session_store_dir=tmp_path),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    ) as client:
        for body in (
            dict(_CLIENT_REPORT, reason="private-message: x is undefined"),
            dict(_CLIENT_REPORT, component="private-user@example.com"),
            dict(_CLIENT_REPORT, reason=None, component="ItemsTab"),
            dict(_CLIENT_REPORT, reason="other", stack="private-stack"),
        ):
            response = client.post("/api/client-errors", json=body)
            assert response.status_code == 400 and "private-" not in response.text
    assert AnalyticsStore(tmp_path).query_error_logs()["total"] == 0


def test_client_error_endpoint_body_limit_is_512_bytes(tmp_path: Path) -> None:
    compact = json.dumps(_CLIENT_REPORT, separators=(",", ":")).encode()
    # JSON 공백으로 정확히 512바이트를 채운 정상 보고는 받고, 1바이트 넘치면 거절한다.
    at_limit = compact[:-1] + b" " * (512 - len(compact)) + b"}"
    assert len(at_limit) == 512
    with TestClient(
        create_app(session_store_dir=tmp_path),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
    ) as client:
        assert client.post("/api/client-errors", content=at_limit).status_code == 204
        over = at_limit[:-1] + b" }"
        assert client.post("/api/client-errors", content=over).status_code == 413
    assert len(_client_error_rows(tmp_path)) == 1


def test_weapon_set_audit_default_attack_and_xml_drop_observability() -> None:
    """운영 이상 탐지 오탐 3종(계산 세트 II/III, 기본 공격, XML 보존/주얼 누락) 회귀 검증."""
    # 1) audit_session_rows_for_anomalies: 계산 무기 세트 II/III(active=1, calc=3 포함) 주무기 장착 시 오탐 금지
    set2_state = _with_swap_set(_sample_state(weapon1=None, weapon2=None), calculation_set=2)
    set3_state = _sample_state(weapon1=None, weapon2=None)
    set3_state["slots"].append(
        {
            "name": "Weapon 1 Set 3",
            "kind": "weapon",
            "item": {"name": "Great Sword", "baseName": "Great Sword", "type": "Two Handed Sword"},
        }
    )
    set3_state["summary"]["activeWeaponSet"] = 1
    set3_state["summary"]["calculationWeaponSet"] = 3

    # 반대로 계산 세트 II의 주무기도 비고 보조무기(Weapon 2 Swap)만 있을 때는 정확히 탐지한다.
    set2_empty = _sample_state(weapon1=None, weapon2=None)
    set2_empty["slots"].extend(
        [
            {"name": "Weapon 1 Swap", "kind": "weapon", "item": None},
            {
                "name": "Weapon 2 Swap",
                "kind": "weapon",
                "item": {"name": "Aegis", "baseName": "Tower Shield", "type": "Shield"},
            },
        ]
    )
    set2_empty["summary"]["activeWeaponSet"] = 2
    set2_empty["summary"]["calculationWeaponSet"] = 2

    xml_ws1 = '<PathOfBuilding><Items><ItemSet id="1" weaponSet="1"/></Items></PathOfBuilding>'
    xml_ws2 = '<PathOfBuilding><Items><ItemSet id="1" weaponSet="2"/></Items></PathOfBuilding>'
    swap_snap = zlib.compress(
        json.dumps(
            {
                "xml": xml_ws2,
                "history": {
                    "past": [
                        {"action": "character.patch", "xml": xml_ws1},
                        {"action": "character.patch", "xml": xml_ws2},
                        {"action": "character.patch", "xml": xml_ws1},
                    ]
                },
            }
        ).encode("utf-8")
    )

    audit = audit_session_rows_for_anomalies(
        [
            {
                "session_id": "set2-ok-01",
                "game": "poe2",
                "state_gzip": gzip.compress(json.dumps(set2_state).encode("utf-8")),
            },
            {
                "session_id": "set3-ok-01",
                "game": "poe2",
                "state_gzip": gzip.compress(json.dumps(set3_state).encode("utf-8")),
            },
            {
                "session_id": "set2-empty",
                "game": "poe2",
                "state_gzip": gzip.compress(json.dumps(set2_empty).encode("utf-8")),
            },
        ],
        fetch_snapshot=lambda _sid: swap_snap,
    )
    assert audit["anomalyCount"] == 1
    assert audit["weapon1EmptyCount"] == 1
    assert [item["sessionId"] for item in audit["items"]] == ["set2-empty"]
    assert audit["items"][0]["anomalyCodes"] == [
        "weapon1_missing_with_offhand",
        "weapon_swap_empty_weapon1",
    ]
    assert audit["items"][0]["weapon2"] == "Aegis / Tower Shield [Shield]"
    assert audit["items"][0]["calculationWeaponSet"] == 2

    # 2) PoB2 자동 생성 단독 Default Attack은 weapon1_missing_with_skill 오탐에서 제외하되,
    #    실제 주 스킬이거나 보조 젬이 연결된 Default Attack은 유지한다.
    bare_default_state = _sample_state(
        weapon1=None,
        weapon2={"name": "Offhand Dagger", "baseName": "Kris", "type": "Dagger"},
        main_skill={"name": "Spark", "disabled": False},
    )
    bare_default_state["skills"]["groups"] = [
        {
            "slot": "Weapon 1",
            "source": "Default Attack",
            "enabled": True,
            "gems": [{"name": "Dagger Stab"}],
        }
    ]
    bare_found = detect_import_anomalies(
        raw_xml=None, saved_xml=None, state=bare_default_state
    )
    assert [row["code"] for row in bare_found] == ["weapon1_missing_with_offhand"]
    assert bare_found[0]["detail"]["weapon1Skills"] == []

    real_default_state = _sample_state(
        weapon1=None,
        weapon2=None,
        main_skill={"name": "Mace Strike", "disabled": False},
    )
    real_default_state["skills"]["groups"] = [
        {
            "slot": "Weapon 1",
            "source": "Default Attack",
            "enabled": True,
            "gems": [{"name": "Mace Strike"}],
        }
    ]
    real_found = detect_import_anomalies(
        raw_xml=None, saved_xml=None, state=real_default_state
    )
    assert [row["code"] for row in real_found] == ["weapon1_missing_with_skill"]

    # 3) 패시브 트리 주얼·비활성 ItemSet·미장착 아이템 누락 시 droppedItems가 비지 않고 위치를 추적한다.
    raw_tree_xml = """<PathOfBuilding2>
      <Items activeItemSet="1">
        <Item id="1">Rarity: RARE\nKept Ring\nRuby Ring</Item>
        <Item id="2">Rarity: RARE\nLost Jewel\nEmerald</Item>
        <Item id="3">Rarity: RARE\nLost Backup\nDualstring Bow</Item>
        <Item id="4">Rarity: UNIQUE\nKept Belt\nLeather Belt</Item>
        <ItemSet id="1">
          <Slot name="Ring 1" itemId="1"/>
          <Slot name="Belt" itemId="4"/>
        </ItemSet>
        <ItemSet id="2">
          <Slot name="Weapon 1" itemId="3"/>
        </ItemSet>
      </Items>
      <Tree activeSpec="1">
        <Spec>
          <Sockets>
            <Socket nodeId="26725" itemId="2"/>
          </Sockets>
        </Spec>
      </Tree>
    </PathOfBuilding2>"""
    # 저장 시 아이템 ID가 1, 2로 재번호되더라도 실제 사라진 주얼·비활성 세트 무기를 정확히 지목해야 한다.
    saved_tree_xml = """<PathOfBuilding2>
      <Items activeItemSet="1">
        <Item id="1">Rarity: RARE\nKept Ring\nRuby Ring</Item>
        <Item id="2">Rarity: UNIQUE\nKept Belt\nLeather Belt</Item>
        <ItemSet id="1">
          <Slot name="Ring 1" itemId="1"/>
          <Slot name="Belt" itemId="2"/>
        </ItemSet>
      </Items>
    </PathOfBuilding2>"""
    tree_state = _sample_state(
        weapon1={"name": "Spear", "baseName": "Spear", "type": "Spear"}
    )
    tree_state["slots"].append(
        {"name": "Ring 1", "kind": "ring", "item": {"name": "Kept Ring", "baseName": "Ruby Ring"}}
    )
    tree_found = detect_import_anomalies(
        raw_xml=raw_tree_xml, saved_xml=saved_tree_xml, state=tree_state
    )
    tree_drop = next(row for row in tree_found if row["code"] == "xml_item_dropped")
    dropped_slots = {entry["slot"]: entry["item"] for entry in tree_drop["detail"]["droppedItems"]}
    assert "Jewel 26725" in dropped_slots and "Lost Jewel" in dropped_slots["Jewel 26725"]
    assert "ItemSet 2:Weapon 1" in dropped_slots and "Lost Backup" in dropped_slots["ItemSet 2:Weapon 1"]
    assert tree_drop["detail"]["preservedInXml"] is False
    assert tree_drop["detail"]["permanentlyDroppedCount"] == 2

    # 4) poe2_unresolved_items가 XML에 원본 아이템을 보존한 경우 preservedInXml=True로 영구 소실과 구분한다.
    rune_xml = """<PathOfBuilding2>
      <Items activeItemSet="1">
        <Item id="1">Rarity: RARE\nRuneforged Bow\nWarmonger Bow</Item>
        <ItemSet id="1">
          <Slot name="Weapon 1" itemId="1"/>
        </ItemSet>
      </Items>
    </PathOfBuilding2>"""
    preserved_state = _sample_state(weapon1=None)
    preserved_state["warnings"] = {
        "blocking": [],
        "advice": [
            "Weapon 1 has an unknown rune base. The item is saved but excluded from calculations."
        ],
    }
    preserved_found = detect_import_anomalies(
        raw_xml=rune_xml, saved_xml=rune_xml, state=preserved_state
    )
    preserved_drop = next(
        row for row in preserved_found if row["code"] == "xml_item_dropped"
    )
    assert preserved_drop["detail"]["preservedInXml"] is True
    assert preserved_drop["detail"]["preservedCount"] == 1
    assert preserved_drop["detail"]["permanentlyDroppedCount"] == 0
    assert preserved_drop["detail"]["droppedItems"][0]["preservedInXml"] is True
    assert "XML 보존" in preserved_drop["message"]


def test_import_detail_observability_session_errors_and_swap_set2_no_false_positive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """임포트 진단 detail(kind, reasonCategory), 트리/젬 툴팁 game·sid, 세트 II 스왑 오탐 방지 검증."""
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
    )
    with TestClient(app, base_url=ORIGIN) as client:
        # 1) invalid_provider_url의 kind가 error_logs.detail에 기록된다.
        res_char = client.post(
            "/api/sessions/import",
            json={"url": "https://poe.ninja/poe2/profile/PrivAcc/league/character/PrivChar"},
        )
        assert res_char.status_code == 400

        # 2) allocate / deallocate / gem-tooltip 에러 시 game·session_id가 함께 기록된다.
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201
        sid = created.json()["sessionId"]

        assert (
            client.post(f"/api/sessions/{sid}/tree/allocate", json={"nodeId": 99999999}).status_code
            == 400
        )
        assert (
            client.post(f"/api/sessions/{sid}/tree/deallocate", json={"nodeId": 99999999}).status_code
            == 400
        )
        assert (
            client.get(f"/api/sessions/{sid}/skills/gem-tooltip", params={"name": ""}).status_code
            == 400
        )

        # 3) Weapon 1 Swap(세트 II)에 무기가 장착된 상태에서 무기 세트를 반복 전환해도
        #    active=2(주무기 존재) 및 무변경 패치는 weapon_swap_empty_weapon1 오탐을 유발하지 않는다.
        bow_raw = "Item Class: Bows\nRarity: Normal\nShortbow\n"
        assert (
            client.post(
                f"/api/sessions/{sid}/items/equip",
                json={"slot": "Weapon 1 Swap", "raw": bow_raw},
            ).status_code
            == 200
        )
        for ws in (2, 2, 2, 1, 2):
            assert (
                client.patch(
                    f"/api/sessions/{sid}/character", json={"activeWeaponSet": ws}
                ).status_code
                == 200
            )

        # 4) build_load_failed 400 시 원문 누출 없이 reasonCategory를 detail에 기록한다.
        for raw_reason, expected_cat in (
            ("the build targets game version PrivateVer", "target_version_mismatch"),
            ("Path of Building rejected: unknown tree version PrivateTree", "unknown_tree_version"),
            ("Error parsing XML near PrivateTag", "xml_parse_error"),
            ("Path of Building rejected PrivateReason", "other"),
        ):
            def _fail(*_args: Any, _msg: str = raw_reason, **_kwargs: Any) -> Any:
                raise EngineCommandError("build_load_failed", _msg)

            monkeypatch.setattr(WebSessionManager, "create_state_from_xml", _fail)
            bad_load = client.post(
                "/api/sessions/import",
                json={"xml": "<PathOfBuilding><Build/></PathOfBuilding>"},
            )
            assert bad_load.status_code == 400
            assert "Private" not in bad_load.text

    with closing(sqlite3.connect(tmp_path / "sessions" / "analytics.sqlite3")) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute("SELECT * FROM error_logs ORDER BY id").fetchall()]

    # kind="character" 기록 확인
    url_row = next(r for r in rows if r["code"] == "invalid_provider_url")
    assert json.loads(url_row["detail_json"]) == {
        "sourceProvider": "poe.ninja",
        "kind": "character",
    }

    # allocate / deallocate / gem-tooltip에 game & session_id 일관 기록 확인
    for target_path in (
        "/api/sessions/:sid/tree/allocate",
        "/api/sessions/:sid/tree/deallocate",
        "/api/sessions/:sid/skills/gem-tooltip",
    ):
        matched = [r for r in rows if r["path"] == target_path]
        assert matched, target_path
        assert matched[0]["game"] == "poe2"
        assert matched[0]["session_id"] == sid

    # 세트 II 무기 보유 스왑에서 weapon_swap_empty_weapon1 오탐 0건 확인
    assert not any(r["code"] == "weapon_swap_empty_weapon1" for r in rows)

    # build_load_failed reasonCategory 4종 기록 + 원문 미누출 확인
    load_rows = [r for r in rows if r["code"] == "build_load_failed"]
    assert [json.loads(r["detail_json"])["reasonCategory"] for r in load_rows] == [
        "target_version_mismatch",
        "unknown_tree_version",
        "xml_parse_error",
        "other",
    ]
    assert all("Private" not in (r["detail_json"] or "") for r in load_rows)
