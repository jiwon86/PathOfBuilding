"""빌드 공략 가이드: 문서 규칙, 복사용 XML 정제, 본문 링크 검증, 저장소 생애주기,
HTTP 작성 권한·발행·열람·목록·추천·공유 카드, 실제 캐릭터 캡처·워커 없는 열람·Fork.

워커가 필요 없는 경로는 Lua 엔진이 뜨면 실패하는 팩토리(_forbid_engine)로 앱을 만들어
PoB 워커 0개로 동작함을 증명한다. 그 경로의 단계 스냅샷은 캡처가 저장하는 것과 같은 저장소 API
(put_stage_snapshot·put_tree_layout)로 넣는다. 캡처와 Fork는 실제 엔진과 Covens 리그 실제
캐릭터(necromancer_raise_spectre: 클러스터·타임리스 주얼)로 확인한다.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import re
import secrets
import sqlite3
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, decode_build
from pob_ai.web import create_app
from pob_ai.web import http_policy
from pob_ai.web.auth_api import GoogleIdentity, GoogleOAuthConfig
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.build_db_bundle import build_bundles
from pob_ai.web.db_store import LOCAL_DB_BUNDLE_DIR, DbStore
from pob_ai.web.guides_api import LIKE_RATE_ACTION
from pob_ai.web.guides_store import (
    GUIDES_DB_FILENAME,
    MAX_GUIDES_PER_AUTHOR,
    GuideDocumentError,
    GuideLimitExceeded,
    GuideNotFound,
    GuidePublishError,
    GuidesStore,
    empty_guide_document,
    new_stage,
    normalize_guide_document,
    normalize_source_url,
    normalize_video_url,
    sanitize_guide_xml,
    validate_guide_links,
)
from pob_ai.web.sessions import has_poe2_checkout

from . import real_characters

_OAUTH = GoogleOAuthConfig(
    client_id="test-client-id",
    client_secret="test-client-secret",
    public_origin="https://pobagent.com",
)
_IDENTITIES = {
    "code-alice": GoogleIdentity(
        sub="sub-alice",
        email="alice@example.com",
        name="Alice",
        avatar_url="https://example.com/alice.png",
    ),
    "code-bob": GoogleIdentity(sub="sub-bob", email="bob@example.com", name="Bob"),
}
_PRIVATE_IMPORT = (
    'lastRealm="PC" lastLeague="Covens" lastAccountHash="0123456789abcdef"'
    ' lastCharacterHash="fedcba9876543210" importLink="https://pobb.in/private-test"'
)
_PRIVATE_NAMES = (
    "lastRealm",
    "lastLeague",
    "lastAccountHash",
    "lastCharacterHash",
    "importLink",
)
_SAMPLE_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    "<PathOfBuilding>\n"
    '\t<Build level="92" className="Witch" ascendClassName="Necromancer"/>\n'
    f'\t<Import {_PRIVATE_IMPORT} exportParty="false"/>\n'
    "</PathOfBuilding>"
)
_EVIL_ORIGIN = {"Origin": "https://evil.example"}


async def _fake_exchange(
    code: str, code_verifier: str, redirect_uri: str, expected_nonce: str
) -> GoogleIdentity:
    return _IDENTITIES[code]


def _forbid_engine(game: str) -> Any:
    raise AssertionError(
        f"가이드 작성·열람 경로에서 Lua 엔진이 기동되어서는 안 됩니다: {game}"
    )


def _spa_dist(root: Path) -> Path:
    dist = root / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text(
        "<!doctype html><html><head><title>PoB Agent</title>"
        '<meta name="description" content="PoB Agent" />'
        '<meta property="og:title" content="PoB Agent" />'
        "</head><body><div id='root'></div></body></html>",
        encoding="utf-8",
    )
    return dist


def _app(
    root: Path,
    db_bundle_dir: Path,
    *,
    engine: bool = False,
    public_mode: bool = False,
    trusted_proxies: tuple[str, ...] = (),
) -> Any:
    """가이드 라우트가 연결된 실제 웹 앱. engine=False면 워커 기동을 금지한다."""
    factory: Callable[[Any], Any] = (
        (lambda game: Engine(game=game, workers=1)) if engine else _forbid_engine
    )
    return create_app(
        ui_dist_dir=_spa_dist(root),
        session_store_dir=root / "sessions",
        max_sessions=1,
        engine_factory=factory,
        public_mode=public_mode,
        db_bundle_dir=db_bundle_dir,
        google_oauth=_OAUTH,
        google_exchange_fn=_fake_exchange,
        trusted_proxies=trusted_proxies,
    )


def _oauth_callback(client: TestClient, code: str) -> httpx.Response:
    start = client.get(
        "/api/auth/google/start", params={"next": "/"}, follow_redirects=False
    )
    assert start.status_code == 302, start.text
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    return client.get(
        "/api/auth/google/callback",
        params={"state": state, "code": code},
        follow_redirects=False,
    )


def _login(client: TestClient, code: str) -> str:
    """실제 OAuth 콜백 경로로 로그인하고 계정 ID를 돌려준다."""
    callback = _oauth_callback(client, code)
    assert callback.status_code == 302, callback.text
    user = client.get("/api/auth/me").json()["user"]
    assert user is not None
    return str(user["id"])


@pytest.fixture(scope="module")
def db_bundle_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """로컬에 빌드된 정적 DB 번들이 있으면 쓰고, 없으면 임시 경로에 한 번 빌드한다."""
    poe1_ok = (LOCAL_DB_BUNDLE_DIR / "poe1" / "manifest.json").is_file()
    poe2_ok = (not has_poe2_checkout()) or (
        LOCAL_DB_BUNDLE_DIR / "poe2" / "manifest.json"
    ).is_file()
    if poe1_ok and poe2_ok:
        return LOCAL_DB_BUNDLE_DIR
    out = tmp_path_factory.mktemp("db_bundle")
    build_bundles(out, include_icons=False)
    return out


@dataclass(frozen=True)
class _Layout:
    version: str
    etag: str
    gzipped: bytes
    node_ids: frozenset[int]


@pytest.fixture(scope="module")
def poe1_layout(db_bundle_dir: Path) -> _Layout:
    """정적 DB 번들의 PoE1 트리 레이아웃(캡처가 보관하는 것과 같은 모양)."""
    bundled = DbStore(bundle_dir=db_bundle_dir).get_tree_layout_blob("poe1")
    assert bundled is not None
    version, blob = bundled
    nodes = json.loads(blob.raw)["nodes"]
    return _Layout(
        version, blob.etag, blob.gzipped, frozenset(node["id"] for node in nodes)
    )


def _snapshot(layout: _Layout, *, allocated: list[int]) -> dict[str, Any]:
    snapshot_id = secrets.token_hex(8)
    return {
        "snapshotId": snapshot_id,
        "schemaVersion": 1,
        "capturedAt": 1_765_000_000_000,
        "game": "poe1",
        "pobVersion": "2.99.0",
        "treeVersion": layout.version,
        "layoutKey": f"poe1/{layout.version}",
        "className": "Witch",
        "ascendancy": "Necromancer",
        "level": 92,
        "mainSkill": "Raise Spectre",
        "presetLabel": "Endgame",
        "configSummary": [],
        "stats": {
            "CombinedDPS": 1_250_000.5,
            "TotalEHP": 54_321.0,
            "Life": 4_321,
            "EnergyShield": 0,
        },
        "warnings": [],
        "unsupportedLines": [],
        "tree": {
            "treeVersion": layout.version,
            "allocatedIds": allocated,
            "masterySelections": {},
            "hasDynamicNodes": True,
            "dynamicNodes": {
                "65537": {"id": 65537, "name": "Small Cluster Passive", "stats": []}
            },
        },
        "skills": {
            "mainSocketGroup": 1,
            "groups": [{"index": 1, "label": "Raise Spectre", "gems": []}],
        },
        "slots": [
            {"name": "Weapon 1", "item": {"name": "Test Wand"}},
            {"name": "Helmet"},
        ],
        "hasCopyableXml": True,
    }


def _seed_stage(
    root: Path, guide_id: str, layout: _Layout, *, stage_id: str, allocated: list[int]
) -> dict[str, Any]:
    """캡처가 저장하는 것(스냅샷·정제 XML·트리 레이아웃)을 워커 없이 같은 저장소에 넣는다."""
    store = GuidesStore(root / "sessions")
    store.put_tree_layout(
        "poe1", layout.version, etag=layout.etag, gzipped=layout.gzipped
    )
    snapshot = _snapshot(layout, allocated=allocated)
    store.put_stage_snapshot(
        guide_id,
        stage_id=stage_id,
        snapshot=snapshot,
        xml_text=sanitize_guide_xml(_SAMPLE_XML),
        stage_title="Endgame",
    )
    return snapshot


def _empty_document(title: str = "") -> dict[str, Any]:
    return normalize_guide_document(empty_guide_document(title=title), snapshots={})


# ---------------------------------------------------------------------------
# 문서·XML·링크 규칙
# ---------------------------------------------------------------------------


def test_copyable_xml_loses_account_fields_and_nothing_else() -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<PathOfBuilding>\n"
        '\t<Build level="92" className="Witch" ascendClassName="Necromancer"/>\n'
        '\t<Import lastRealm="PC" lastLeague="Covens" exportParty="false"'
        ' lastAccountHash="a1b2c3" importLink="https://pobb.in/abc?x=1&amp;y=>2"'
        " lastCharacterHash='d4e5f6'/>\n"
        "\t<Notes>lastAccountHash=&quot;kept in notes&quot;</Notes>\n"
        "</PathOfBuilding>"
    )
    assert sanitize_guide_xml(xml) == (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<PathOfBuilding>\n"
        '\t<Build level="92" className="Witch" ascendClassName="Necromancer"/>\n'
        '\t<Import exportParty="false"/>\n'
        "\t<Notes>lastAccountHash=&quot;kept in notes&quot;</Notes>\n"
        "</PathOfBuilding>"
    )
    # 태그·속성 이름은 대소문자를 가리지 않는다.
    assert (
        sanitize_guide_xml(
            "<PathOfBuilding><IMPORT LASTACCOUNTHASH='x' ExportParty=\"true\">"
            "</IMPORT></PathOfBuilding>"
        )
        == '<PathOfBuilding><IMPORT ExportParty="true"></IMPORT></PathOfBuilding>'
    )
    # 가져오기 정보가 없는 XML은 그대로다.
    plain = '<PathOfBuilding><Build level="1"/></PathOfBuilding>'
    assert sanitize_guide_xml(plain) == plain
    with pytest.raises(ValueError):
        sanitize_guide_xml("<PathOfBuilding>")


def test_video_urls_are_youtube_only_and_canonical() -> None:
    canonical = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    for url in (
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
        "https://m.youtube.com/shorts/dQw4w9WgXcQ",
        "http://youtube.com/embed/dQw4w9WgXcQ",
        "  https://www.youtube.com/live/dQw4w9WgXcQ  ",
    ):
        assert normalize_video_url(url) == canonical, url
    assert normalize_video_url("") == ""
    assert normalize_video_url(None) == ""
    for url in (
        "https://vimeo.com/123456",
        "javascript:alert(1)",
        "https://www.youtube.com/watch?v=short",
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/playlist?list=PL123",
    ):
        with pytest.raises(GuideDocumentError) as error:
            normalize_video_url(url)
        assert error.value.field == "videoUrl", url


def test_documents_keep_only_server_snapshots_and_reject_bad_fields() -> None:
    server = {
        "aaaaaaaaaaaaaaaa": {"snapshotId": "aaaaaaaaaaaaaaaa", "treeVersion": "3_30"},
        "bbbbbbbbbbbbbbbb": {"snapshotId": "bbbbbbbbbbbbbbbb", "treeVersion": "3_30"},
    }
    raw = {
        **empty_guide_document(title="  Spectre   Guide "),
        "tags": ["Bossing", "bossing", "League Starter"],
        "ratings": {"mapping": 4, "bossing": 5},
        "faq": [{"q": "", "a": ""}, {"q": "Budget?", "a": " 10 div \n"}],
        "stages": [
            {
                "stageId": "act-1",
                "title": "Act 1",
                "snapshotId": "aaaaaaaaaaaaaaaa",
                "checklist": ["  Get   Raise Zombie ", ""],
            },
            {"stageId": "maps", "title": "Maps"},
        ],
        "snapshots": {"cccccccccccccccc": {"forged": True}},
    }
    document = normalize_guide_document(raw, snapshots=server)
    assert document["title"] == "Spectre Guide"
    assert document["tags"] == ["Bossing", "League Starter"]
    assert document["ratings"] == {
        "mapping": 4,
        "bossing": 5,
        "defense": 0,
        "budget": 0,
        "leveling": 0,
    }
    assert document["faq"] == [{"q": "Budget?", "a": "10 div"}]
    assert document["stages"][0]["checklist"] == ["Get Raise Zombie"]
    assert document["stages"][1]["snapshotId"] is None
    # 클라이언트가 보낸 스냅샷은 버리고, 단계가 가리키는 서버 스냅샷만 남는다.
    assert document["snapshots"] == {"aaaaaaaaaaaaaaaa": server["aaaaaaaaaaaaaaaa"]}

    cases: list[tuple[dict[str, Any], str]] = [
        (
            {"stages": [{"stageId": "x", "snapshotId": "cccccccccccccccc"}]},
            "stages[0].snapshotId",
        ),
        ({"stages": [{"stageId": "x"}, {"stageId": "x"}]}, "stages"),
        ({"stages": [{"stageId": "bad id"}]}, "stages[0].stageId"),
        ({"stages": [{"stageId": f"s{i}"} for i in range(21)]}, "stages"),
        ({"tags": ["a|b"]}, "tags"),
        ({"tags": [f"t{i}" for i in range(13)]}, "tags"),
        ({"ratings": {"mapping": 6}}, "ratings.mapping"),
        ({"ratings": {"defense": True}}, "ratings.defense"),
        ({"title": "a" * 121}, "title"),
        ({"title": 7}, "title"),
        ({"overview": "bell\x07"}, "overview"),
        ({"faq": [{"q": "?", "a": 1}]}, "faq[0].a"),
        ({"pros": "not a list"}, "pros"),
    ]
    for patch, field in cases:
        with pytest.raises(GuideDocumentError) as error:
            normalize_guide_document(
                {**empty_guide_document(), **patch}, snapshots=server
            )
        assert error.value.field == field, patch


def test_body_links_point_at_db_entries_tree_nodes_and_stage_snapshots(
    db_bundle_dir: Path, poe1_layout: _Layout, tmp_path: Path
) -> None:
    node = min(poe1_layout.node_ids)
    snapshot = _snapshot(poe1_layout, allocated=[node])
    endgame = {
        **new_stage("endgame", title="Endgame"),
        "snapshotId": snapshot["snapshotId"],
    }
    document = {
        **empty_guide_document(title="Links"),
        "overview": (
            "[[gem:fireball|Fireball]] [[item:abberaths-hooves]]"
            " [[socketable:jewel--amanamus-gaze]]"
            f" [[passive:{node}]] [[passive:{node}@{poe1_layout.version}]]"
            " [[passive:65537]] [[slot:endgame/Weapon 1|무기]] [[skill:endgame/1]]"
            " [[video:abc]] [[그냥 대괄호]]"
        ),
        "pros": ["[[gem:no-such-gem]]"],
        "faq": [{"q": "[[passive:999999]]", "a": f"[[passive:{node}@9_99]]"}],
        "stages": [
            {
                **endgame,
                "notes": (
                    "[[skill:endgame/7]] [[skill:endgame/x]] [[slot:nowhere/Helmet]]"
                    " [[slot:draft-only/Helmet]] [[passive:12a]] [[item:]]"
                ),
                "checklist": ["[[slot:endgame/Helmet]]", "[[slot:endgame/Ring 9]]"],
            },
            new_stage("draft-only", title=""),
        ],
        "snapshots": {snapshot["snapshotId"]: snapshot},
    }

    def lookup(version: str | None) -> frozenset[int] | None:
        return poe1_layout.node_ids if version in (None, poe1_layout.version) else None

    broken = validate_guide_links(
        document,
        DbStore(bundle_dir=db_bundle_dir),
        game="poe1",
        layout_node_ids=lookup,
    )
    assert [(b["field"], b["token"], b["reason"]) for b in broken] == [
        ("pros[0]", "[[gem:no-such-gem]]", "not_found"),
        ("faq[0].q", "[[passive:999999]]", "not_found"),
        ("faq[0].a", f"[[passive:{node}@9_99]]", "tree_version_unavailable"),
        ("stages[0].notes", "[[skill:endgame/7]]", "skill_not_found"),
        ("stages[0].notes", "[[skill:endgame/x]]", "skill_not_found"),
        ("stages[0].notes", "[[slot:nowhere/Helmet]]", "stage_not_found"),
        ("stages[0].notes", "[[slot:draft-only/Helmet]]", "stage_has_no_snapshot"),
        ("stages[0].notes", "[[passive:12a]]", "malformed"),
        ("stages[0].notes", "[[item:]]", "malformed"),
        ("stages[0].checklist[0]", "[[slot:endgame/Helmet]]", "slot_empty"),
        ("stages[0].checklist[1]", "[[slot:endgame/Ring 9]]", "slot_not_found"),
    ]
    assert broken[0] == {
        "token": "[[gem:no-such-gem]]",
        "kind": "gem",
        "target": "no-such-gem",
        "field": "pros[0]",
        "reason": "not_found",
    }
    # 정적 DB 번들이 없으면 DB 링크는 확인할 수 없다고 알린다(맞다고 치지 않는다).
    no_db = validate_guide_links(
        {**empty_guide_document(), "overview": "[[gem:fireball]]"},
        DbStore(bundle_dir=tmp_path / "no-bundle"),
        game="poe1",
        layout_node_ids=lookup,
    )
    assert [b["reason"] for b in no_db] == ["db_unavailable"]


# ---------------------------------------------------------------------------
# 저장소
# ---------------------------------------------------------------------------


def test_store_keeps_drafts_publishes_atomically_and_deletes_everything(
    tmp_path: Path, poe1_layout: _Layout
) -> None:
    store = GuidesStore(tmp_path)
    record = store.create_guide(
        author_user_id="user-a",
        game="poe1",
        source_session_id="session-123",
        document=_empty_document("Guide"),
        stage_xml={},
        now=1000.0,
    )
    gid = record.guide_id
    assert (record.visibility, record.draft_rev, record.has_published) == (
        "draft",
        1,
        False,
    )
    # 같은 내용을 다시 저장하면 리비전도 수정 시각도 그대로다.
    same = store.save_draft(gid, record.draft, now=1001.0)
    assert (same.draft_rev, same.updated_at) == (1, 1000.0)

    first = _snapshot(poe1_layout, allocated=[1])
    xml_first = sanitize_guide_xml(_SAMPLE_XML)
    captured = store.put_stage_snapshot(
        gid,
        stage_id="maps",
        snapshot=first,
        xml_text=xml_first,
        stage_title="Maps",
        now=1002.0,
    )
    assert captured.draft is not None and captured.draft_rev == 2
    assert captured.draft["stages"] == [
        {
            **new_stage("maps", title="Maps"),
            "linkedPresetName": "Endgame",
            "snapshotId": first["snapshotId"],
        }
    ]
    assert captured.draft_meta["className"] == "Witch"

    # 같은 단계를 다시 캡처하면 이전 스냅샷과 그 초안 XML이 빠진다.
    second = _snapshot(poe1_layout, allocated=[1, 2])
    xml_second = xml_first.replace('level="92"', 'level="95"')
    recaptured = store.put_stage_snapshot(
        gid,
        stage_id="maps",
        snapshot=second,
        xml_text=xml_second,
        stage_title="ignored",
        now=1003.0,
    )
    assert recaptured.draft is not None
    assert list(recaptured.draft["snapshots"]) == [second["snapshotId"]]
    assert recaptured.draft["stages"][0]["title"] == "Maps"
    assert store.stage_xml(gid, first["snapshotId"], published=False) is None
    assert store.stage_xml(gid, second["snapshotId"], published=False) == xml_second

    # 발행 검사는 같은 트랜잭션 안에서 돈다. 실패하면 아무것도 바뀌지 않는다.
    def refuse(draft: dict[str, Any]) -> None:
        raise GuidePublishError("missing_title", "refused")

    with pytest.raises(GuidePublishError):
        store.publish(gid, visibility="public", check=refuse)
    unchanged = store.get_guide(gid)
    assert unchanged is not None and unchanged.published_rev is None
    assert store.stage_xml(gid, second["snapshotId"], published=True) is None

    published = store.publish(
        gid, visibility="public", check=lambda _: None, now=1004.0
    )
    assert (published.published_rev, published.published_at) == (3, 1004.0)
    assert published.published_meta == {
        "title": "Guide",
        "subtitle": "",
        "className": "Witch",
        "ascendancy": "Necromancer",
        "mainSkill": "Raise Spectre",
        "patchVersion": poe1_layout.version.replace("_", "."),
        "tags": [],
        "ratings": {
            key: 0 for key in ("mapping", "bossing", "defense", "budget", "leveling")
        },
        "stageCount": 1,
        "keyStats": {"dps": 1_250_000.5, "ehp": 54_321.0, "life": 4_321, "es": 0},
    }
    assert store.stage_xml(gid, second["snapshotId"], published=True) == xml_second
    assert not published.has_unpublished_changes

    # 발행 뒤 초안을 고치면 미발행 변경이 생기고 발행본은 그대로다.
    assert published.draft is not None
    edited = store.save_draft(gid, {**published.draft, "subtitle": "New"}, now=1005.0)
    assert edited.has_unpublished_changes
    assert edited.published is not None and edited.published["subtitle"] == ""

    # 내리면 공개 목록에서 빠지지만 발행본은 남는다.
    unpublished = store.unpublish(gid)
    assert unpublished.visibility == "draft" and unpublished.published is not None
    assert not unpublished.is_readable_by_public
    assert store.list_public() == ([], 0)

    assert store.delete_guide(gid) is True
    assert store.get_guide(gid) is None
    assert store.stage_xml(gid, second["snapshotId"], published=True) is None
    assert store.delete_guide(gid) is False
    with pytest.raises(GuideNotFound):
        store.unpublish(gid)
    with pytest.raises(GuideNotFound):
        store.save_draft(gid, {})

    for _ in range(MAX_GUIDES_PER_AUTHOR):
        store.create_guide(
            author_user_id="prolific",
            game="poe2",
            source_session_id=None,
            document=_empty_document(),
            stage_xml={},
        )
    with pytest.raises(GuideLimitExceeded):
        store.create_guide(
            author_user_id="prolific",
            game="poe2",
            source_session_id=None,
            document=_empty_document(),
            stage_xml={},
        )


def test_store_counts_views_once_per_viewer_day_and_toggles_likes(
    tmp_path: Path,
) -> None:
    store = GuidesStore(tmp_path)
    gid = store.create_guide(
        author_user_id="user-a",
        game="poe1",
        source_session_id=None,
        document=_empty_document("Guide"),
        stage_xml={},
    ).guide_id
    day = 86_400.0
    assert store.record_view(gid, "viewer-1", now=10 * day) is True
    assert store.record_view(gid, "viewer-1", now=10 * day + 3_600) is False
    assert store.record_view(gid, "viewer-2", now=10 * day) is True
    assert store.record_view(gid, "viewer-1", now=11 * day) is True
    assert store.record_view(gid, "viewer-3", now=13 * day) is True
    record = store.get_guide(gid)
    assert record is not None and record.views == 4
    # 이틀보다 오래된 조회 기록은 지운다(조회수는 그대로).
    with closing(sqlite3.connect(tmp_path / GUIDES_DB_FILENAME)) as db:
        days = [row[0] for row in db.execute("SELECT DISTINCT day FROM guide_views")]
    assert sorted(days) == [11, 13]

    assert store.toggle_like(gid, "voter-a") == (True, 1)
    assert store.has_liked(gid, "voter-a")
    assert store.toggle_like(gid, "voter-b") == (True, 2)
    assert store.toggle_like(gid, "voter-a") == (False, 1)
    assert not store.has_liked(gid, "voter-a")

    # 추천·조회 식별자는 저장소 비밀키로 만든 HMAC이고, 다시 열어도 같다.
    assert store.identity_hash("user", "u1") != store.identity_hash("peer", "u1")
    assert store.identity_hash("user", "u1") == GuidesStore(tmp_path).identity_hash(
        "user", "u1"
    )
    assert store.identity_hash("user", "u1") != GuidesStore(
        tmp_path / "other"
    ).identity_hash("user", "u1")

    store.delete_guide(gid)
    with pytest.raises(GuideNotFound):
        store.toggle_like(gid, "voter-a")
    assert store.record_view(gid, "viewer-9") is False


# ---------------------------------------------------------------------------
# HTTP: 워커 없이 도는 경로
# ---------------------------------------------------------------------------


def test_authoring_needs_same_origin_login_active_account_and_authorship(
    tmp_path: Path, db_bundle_dir: Path
) -> None:
    app = _app(tmp_path, db_bundle_dir)
    with TestClient(app) as anonymous:
        refused = anonymous.post("/api/guides", json={"game": "poe1", "title": "x"})
        assert refused.status_code == 401
        assert refused.json()["code"] == "auth_required"
        assert anonymous.get("/api/me/guides").status_code == 401

        alice = TestClient(app)
        alice_id = _login(alice, "code-alice")
        cross = alice.post("/api/guides", json={"game": "poe1"}, headers=_EVIL_ORIGIN)
        assert cross.status_code == 403 and cross.json()["code"] == "cross_origin"
        bad_game = alice.post("/api/guides", json={"game": "poe3"})
        assert bad_game.status_code == 422
        assert (bad_game.json()["code"], bad_game.json()["field"]) == (
            "invalid_document",
            "game",
        )
        bad_session = alice.post(
            "/api/guides", json={"game": "poe1", "sourceSessionId": "../etc"}
        )
        assert bad_session.status_code == 422
        assert bad_session.json()["field"] == "sourceSessionId"
        no_session = alice.post(
            "/api/guides", json={"game": "poe1", "sourceSessionId": "nosuchsession"}
        )
        assert no_session.status_code == 404
        assert no_session.json()["code"] == "session_not_found"

        created = alice.post(
            "/api/guides", json={"game": "poe1", "title": "  Spectre  Guide "}
        )
        assert created.status_code == 201, created.text
        assert created.headers["cache-control"] == "no-store"
        gid = created.json()["guideId"]
        guide = created.json()["guide"]
        assert guide["guideId"] == gid
        assert (guide["title"], guide["visibility"], guide["authorName"]) == (
            "Spectre Guide",
            "draft",
            "Alice",
        )
        assert guide["authorAvatarUrl"] == "https://example.com/alice.png"
        assert guide["document"]["stages"] == []
        assert guide["draftDocument"] == guide["document"]
        # 시각은 ms 정수다.
        assert isinstance(guide["createdAt"], int) and guide["createdAt"] > 10**12
        assert guide["publishedAt"] is None

        mine = alice.get("/api/me/guides")
        assert mine.status_code == 200
        assert [
            (
                g["guideId"],
                g["hasDraft"],
                g["hasPublished"],
                g["hasUnpublishedChanges"],
                g["sourceSessionId"],
            )
            for g in mine.json()["items"]
        ] == [(gid, True, False, False, None)]
        own = alice.get(f"/api/guides/{gid}").json()
        assert (own["canEdit"], own["hasUnpublishedChanges"]) == (True, False)

        invalid = alice.put(
            f"/api/guides/{gid}/draft",
            json={"document": {**guide["document"], "videoUrl": "https://vimeo.com/1"}},
        )
        assert invalid.status_code == 422
        assert (invalid.json()["code"], invalid.json()["field"]) == (
            "invalid_document",
            "videoUrl",
        )
        missing = alice.put(f"/api/guides/{gid}/draft", json={})
        assert missing.status_code == 422 and missing.json()["field"] == "document"
        assert alice.put(f"/api/guides/{gid}/draft", content=b"{").status_code == 400
        assert (
            alice.put(
                "/api/guides/AAAAAAAAAAAA/draft", json={"document": {}}
            ).status_code
            == 404
        )
        for body, field in (
            ({"sessionId": "nosuchsession", "stageId": "bad id"}, "stageId"),
            (
                {"sessionId": "nosuchsession", "stageId": "s1", "preset": {}},
                "preset",
            ),
            (
                {
                    "sessionId": "nosuchsession",
                    "stageId": "s1",
                    "preset": {"treeSpecId": 0},
                },
                "preset.treeSpecId",
            ),
            ({"sessionId": "../x", "stageId": "s1"}, "sessionId"),
        ):
            capture = alice.post(f"/api/guides/{gid}/capture-stage", json=body)
            assert capture.status_code == 422, (body, capture.text)
            assert capture.json()["field"] == field
        unknown_session = alice.post(
            f"/api/guides/{gid}/capture-stage",
            json={"sessionId": "nosuchsession", "stageId": "s1"},
        )
        assert unknown_session.status_code == 404
        assert unknown_session.json()["code"] == "session_not_found"

        bob = TestClient(app)
        _login(bob, "code-bob")
        for method, path, payload in (
            ("PUT", f"/api/guides/{gid}/draft", {"document": guide["document"]}),
            ("POST", f"/api/guides/{gid}/publish", {"visibility": "public"}),
            ("POST", f"/api/guides/{gid}/unpublish", None),
            (
                "POST",
                f"/api/guides/{gid}/capture-stage",
                {"sessionId": "nosuchsession", "stageId": "s1"},
            ),
            ("DELETE", f"/api/guides/{gid}", None),
        ):
            response = bob.request(method, path, json=payload)
            assert response.status_code == 403, (method, path, response.text)
            assert response.json()["code"] == "guide_forbidden"
        # 남의 초안은 있는지도 드러내지 않는다.
        assert bob.get(f"/api/guides/{gid}").status_code == 404
        assert bob.get("/api/me/guides").json()["items"] == []
        assert anonymous.get(f"/api/guides/{gid}").status_code == 404
        assert anonymous.post(f"/api/guides/{gid}/like").status_code == 404
        assert (
            anonymous.post(f"/api/guides/{gid}/stages/stage-1/fork").status_code == 404
        )
        assert anonymous.get(f"/api/guides/{gid}/tree-layout/3_30").status_code == 404

        # 정지는 로그인 세션을 끊는다: 기존 쿠키로는 쓸 수 없고 다시 로그인할 수도 없다.
        AuthStore(tmp_path / "sessions").admin_update_user(
            alice_id, status="suspended", suspended_reason="test"
        )
        blocked = alice.put(
            f"/api/guides/{gid}/draft", json={"document": guide["document"]}
        )
        assert blocked.status_code == 401
        relogin = _oauth_callback(alice, "code-alice")
        assert relogin.status_code == 302 and "suspended" in relogin.headers["location"]
        assert alice.get("/api/auth/me").json()["user"] is None


def test_directory_facets_apply_other_filters_before_paging(
    tmp_path: Path, db_bundle_dir: Path, poe1_layout: _Layout
) -> None:
    store = GuidesStore(tmp_path / "sessions")

    def add(
        character: str,
        ascendancy: str,
        tags: list[str],
        *,
        title: str = "Maps",
        game: str = "poe1",
        visibility: str = "public",
    ) -> None:
        snap = _snapshot(poe1_layout, allocated=[])
        snap.update(game=game, className=character, ascendancy=ascendancy)
        sid = snap["snapshotId"]
        document = normalize_guide_document(
            {
                "title": title,
                "tags": tags,
                "stages": [{"stageId": "maps", "title": "Final", "snapshotId": sid}],
            },
            snapshots={sid: snap},
        )
        record = store.create_guide(
            author_user_id="author",
            game=game,
            source_session_id=None,
            document=document,
            stage_xml={sid: sanitize_guide_xml(_SAMPLE_XML)},
        )
        if visibility != "draft":
            store.publish(record.guide_id, visibility=visibility, check=lambda _: None)

    add("Witch", "Necromancer", ["Bossing", "Budget"])
    add("Witch", "Necromancer", ["BOSSING", "Budget"])
    add("Witch", "Necromancer", ["Leveling"])
    add("Witch", "Elementalist", ["Bossing"])
    add("Ranger", "Deadeye", ["bossing"])
    add("Ranger", "Pathfinder", ["bossing"], title="Acts")
    add("Ranger", "Deadeye", ["bossing"], game="poe2")
    add("Witch", "Necromancer", ["bossing", "Hidden"], visibility="unlisted")
    add("Witch", "Necromancer", ["bossing", "Secret"], visibility="draft")

    with TestClient(_app(tmp_path, db_bundle_dir)) as reader:
        params = {
            "game": "poe1",
            "q": "maps",
            "className": " Witch ",
            "ascendancy": "Necromancer",
            "tag": "BOSSING",
            "pageSize": "1",
        }
        first = reader.get("/api/guides", params=params).json()
        assert first["total"] == 2 and len(first["items"]) == 1
        assert first["facets"] == {
            "classes": {"Witch": 3, "Ranger": 1},
            "ascendancies": {"Necromancer": 2, "Elementalist": 1},
            "tags": {"bossing": 2, "budget": 2, "leveling": 1},
        }
        past_end = reader.get("/api/guides", params={**params, "page": "3"}).json()
        assert past_end["items"] == [] and past_end["facets"] == first["facets"]
        mismatch = reader.get(
            "/api/guides", params={**params, "className": "Ranger"}
        ).json()
        assert mismatch["total"] == 0
        assert mismatch["facets"] == {
            "classes": first["facets"]["classes"],
            "ascendancies": {"Deadeye": 1},
            "tags": {},
        }


def test_directory_preview_uses_only_current_published_snapshot_without_workers(
    tmp_path: Path, db_bundle_dir: Path, poe1_layout: _Layout
) -> None:
    store = GuidesStore(tmp_path / "sessions")
    snap = _snapshot(poe1_layout, allocated=[])
    sid = snap["snapshotId"]
    gems = [
        {"name": "Other", "iconUrl": "/other.webp"},
        {"name": "Raise Spectre", "iconUrl": "/spectre.webp", "tooltip": "private"},
        {"name": "Disabled", "support": True, "enabled": False, "iconUrl": "/off.webp"},
        {
            "name": "Ineffective",
            "support": True,
            "supported": False,
            "iconUrl": "/x.webp",
        },
        {"name": "No artwork", "support": True},
        *[
            {"name": f"Support {i}", "iconUrl": f"/s{i}.webp", "support": True}
            for i in range(5)
        ],
    ]
    snap["skills"] = {
        "mainSocketGroup": 7,
        "groups": [
            {"index": 1, "gems": [{"name": "Other", "iconUrl": "/other.webp"}]},
            {"index": 7, "mainActiveSkill": 2, "enabled": True, "gems": gems},
        ],
    }
    hat = {
        "rarity": "UNIQUE",
        "name": "Alpha's Howl Sinner Tricorne",
        "title": "Alpha's Howl",
        "baseName": "Sinner Tricorne",
        "iconUrl": "/hat.webp",
        "lines": ["private"],
    }
    snap["slots"] = [
        {"active": False, "item": {**hat, "title": "Weapon swap"}},
        {"active": True, "item": {**hat, "rarity": "RARE"}},
        {"active": True, "item": hat},
        *[{"item": {"name": f"Unique {i}", "rarity": "UNIQUE"}} for i in range(4)],
    ]
    stages = [
        {**new_stage(f"s{i}", title=f"Stage {i}"), "levelRange": str(i * 10)}
        for i in range(1, 6)
    ]
    stages[3]["snapshotId"] = sid  # 마지막 단계는 설명만 있다.
    document = normalize_guide_document(
        {
            "title": "Spectres",
            "stages": stages,
            "videoUrl": "https://youtu.be/dQw4w9WgXcQ",
        },
        snapshots={sid: snap},
    )
    record = store.create_guide(
        author_user_id="author",
        game="poe1",
        source_session_id="private",
        document=document,
        stage_xml={sid: sanitize_guide_xml(_SAMPLE_XML)},
    )
    gid = record.guide_id
    store.publish(gid, visibility="public", check=lambda _: None)
    # 별도 저장소 인스턴스가 기존 발행 행을 읽고 이후 재발행을 즉시 반영해야 한다.
    with TestClient(_app(tmp_path, db_bundle_dir)) as reader:
        response = reader.get("/api/guides")
        assert "private" not in response.text and "snapshots" not in response.text
        [item] = response.json()["items"]
        assert item["mainSkillIcon"] == "/spectre.webp"
        assert item["coreSupports"] == [
            {"name": f"Support {i}", "iconUrl": f"/s{i}.webp"} for i in range(4)
        ]
        assert item["coreUniques"] == [
            {
                "name": "Alpha's Howl",
                "baseName": "Sinner Tricorne",
                "iconUrl": "/hat.webp",
            },
            *[
                {"name": f"Unique {i}", "baseName": "", "iconUrl": None}
                for i in range(3)
            ],
        ]
        assert item["hasVideo"] is True and item["stageCount"] == 5
        assert item["stageLabels"] == [
            {"title": f"Stage {i}", "levelRange": str(i * 10)} for i in (1, 2, 3, 5)
        ]
        stages[0]["title"] = "New start"
        store.save_draft(gid, {**document, "stages": stages, "videoUrl": ""})
        [still_public] = reader.get("/api/guides").json()["items"]
        assert (
            still_public["hasVideo"]
            and still_public["stageLabels"] == item["stageLabels"]
        )
        store.publish(gid, visibility="public", check=lambda _: None)
        [updated] = reader.get("/api/guides").json()["items"]
        assert updated["hasVideo"] is False
        assert updated["stageLabels"][0]["title"] == "New start"
        store.unpublish(gid)
        removed = reader.get("/api/guides").json()
        assert removed["items"] == []
        assert removed["facets"] == {"classes": {}, "ascendancies": {}, "tags": {}}


def test_guide_readers_do_not_decode_the_authors_draft(
    tmp_path: Path, db_bundle_dir: Path, poe1_layout: _Layout
) -> None:
    app = _app(tmp_path, db_bundle_dir)
    with TestClient(app) as alice:
        _login(alice, "code-alice")
        created = alice.post("/api/guides", json={"game": "poe1", "title": "Maps"})
        gid = created.json()["guideId"]
        path = f"/api/guides/{gid}"
        _seed_stage(tmp_path, gid, poe1_layout, stage_id="maps", allocated=[])
        published = alice.post(f"{path}/publish", json={"visibility": "public"})
        assert published.status_code == 200, published.text
        document = published.json()["guide"]["document"]

        # 독자가 초안까지 파싱하면 발행본이 온전해도 이 요청이 실패한다.
        with closing(sqlite3.connect(tmp_path / "sessions" / GUIDES_DB_FILENAME)) as db:
            db.execute("UPDATE guides SET draft_json = '{' WHERE guide_id = ?", (gid,))
            db.commit()

        reader = TestClient(app)
        for logged_in in (False, True):
            if logged_in:
                _login(reader, "code-bob")
            page = reader.get(path)
            assert page.status_code == 200, page.text
            detail = page.json()["guide"]
            assert detail["document"] == document
            assert detail["draftDocument"] is None


def test_publish_then_read_list_like_share_and_remove_without_workers(
    tmp_path: Path, db_bundle_dir: Path, poe1_layout: _Layout
) -> None:
    app = _app(tmp_path, db_bundle_dir)
    node = min(poe1_layout.node_ids)
    with TestClient(app) as alice:
        _login(alice, "code-alice")
        reader = TestClient(app)
        bob = TestClient(app)
        _login(bob, "code-bob")

        created = alice.post("/api/guides", json={"game": "poe1"})
        gid = created.json()["guideId"]
        document = created.json()["guide"]["document"]
        refused = alice.post(
            f"/api/guides/{gid}/publish", json={"visibility": "public"}
        )
        assert (refused.status_code, refused.json()["code"]) == (422, "missing_title")
        saved = alice.put(
            f"/api/guides/{gid}/draft",
            json={"document": {**document, "title": 'Spectre <Guide> & "Co"'}},
        )
        assert saved.status_code == 200, saved.text
        assert isinstance(saved.json()["updatedAt"], int)
        refused = alice.post(
            f"/api/guides/{gid}/publish", json={"visibility": "public"}
        )
        assert (refused.status_code, refused.json()["code"]) == (
            422,
            "missing_snapshot",
        )
        bad = alice.post(f"/api/guides/{gid}/publish", json={"visibility": "draft"})
        assert (bad.status_code, bad.json()["field"]) == (422, "visibility")

        snapshot = _seed_stage(
            tmp_path, gid, poe1_layout, stage_id="endgame", allocated=[node]
        )
        draft = alice.get(f"/api/guides/{gid}").json()["guide"]["draftDocument"]
        assert [s["stageId"] for s in draft["stages"]] == ["endgame"]
        draft["subtitle"] = "레벨 1부터 엔드게임까지"
        draft["tags"] = ["Bossing", "League Starter"]
        draft["overview"] = (
            f"[[gem:fireball|Fireball]] [[passive:{node}]] [[gem:no-such-gem]]"
            " [[slot:endgame/Helmet]]"
        )
        draft["stages"][0]["notes"] = "[[skill:endgame/1]] [[skill:endgame/2]]"
        assert (
            alice.put(f"/api/guides/{gid}/draft", json={"document": draft}).status_code
            == 200
        )
        broken = alice.post(f"/api/guides/{gid}/publish", json={"visibility": "public"})
        assert broken.status_code == 422
        assert broken.json()["code"] == "broken_links"
        assert broken.json()["brokenLinks"] == [
            {
                "token": "[[gem:no-such-gem]]",
                "kind": "gem",
                "target": "no-such-gem",
                "field": "overview",
                "reason": "not_found",
            },
            {
                "token": "[[slot:endgame/Helmet]]",
                "kind": "slot",
                "target": "endgame/Helmet",
                "field": "overview",
                "reason": "slot_empty",
            },
            {
                "token": "[[skill:endgame/2]]",
                "kind": "skill",
                "target": "endgame/2",
                "field": "stages[0].notes",
                "reason": "skill_not_found",
            },
        ]
        assert reader.get(f"/api/guides/{gid}").status_code == 404

        draft["overview"] = (
            f"[[gem:fireball|Fireball]] [[passive:{node}]] [[slot:endgame/Weapon 1]]"
        )
        draft["stages"][0]["notes"] = "[[skill:endgame/1]] [[passive:65537]]"
        alice.put(f"/api/guides/{gid}/draft", json={"document": draft})
        published = alice.post(
            f"/api/guides/{gid}/publish", json={"visibility": "public"}
        )
        assert published.status_code == 200, published.text
        assert published.json()["guide"]["visibility"] == "public"
        assert isinstance(published.json()["publishedAt"], int)
        own = alice.get(f"/api/guides/{gid}").json()
        assert (own["canEdit"], own["hasUnpublishedChanges"]) == (True, False)
        assert own["guide"]["views"] == 0  # 작성자 조회는 세지 않는다.

        # 독자는 발행본만 본다. 원본 세션 ID는 어디에도 없다.
        page = reader.get(f"/api/guides/{gid}")
        assert page.status_code == 200
        assert "cookie" in page.headers["vary"].lower()
        body = page.json()
        assert (body["canEdit"], body["hasUnpublishedChanges"]) == (False, False)
        guide = body["guide"]
        assert guide["draftDocument"] is None and guide["likedByMe"] is False
        assert guide["document"]["snapshots"] == {snapshot["snapshotId"]: snapshot}
        assert guide["views"] == 1
        assert (guide["className"], guide["ascendancy"], guide["mainSkill"]) == (
            "Witch",
            "Necromancer",
            "Raise Spectre",
        )
        assert guide["keyStats"] == {
            "dps": 1_250_000.5,
            "ehp": 54_321.0,
            "life": 4_321,
            "es": 0,
        }
        assert guide["patchVersion"] == poe1_layout.version.replace("_", ".")
        assert guide["stageCount"] == 1
        assert "sourceSessionId" not in page.text
        assert reader.get(f"/api/guides/{gid}").json()["guide"]["views"] == 1
        assert bob.get(f"/api/guides/{gid}").json()["guide"]["views"] == 2

        listing = reader.get("/api/guides").json()
        assert (listing["total"], listing["page"], listing["pageSize"]) == (1, 1, 20)
        [item] = listing["items"]
        assert item["guideId"] == gid and item["authorName"] == "Alice"
        assert "document" not in item and "sourceSessionId" not in item
        assert item["mainSkillIcon"] is None
        assert item["coreSupports"] == item["coreUniques"] == []
        assert item["stageLabels"] == [{"title": "Endgame", "levelRange": ""}]
        for query, total in (
            ({"game": "poe2"}, 0),
            ({"game": "poe1"}, 1),
            ({"className": "Witch"}, 1),
            ({"className": "Ranger"}, 0),
            ({"ascendancy": "Necromancer"}, 1),
            ({"ascendancy": "Elementalist"}, 0),
            ({"tag": "bossing"}, 1),
            ({"tag": "Boss"}, 0),
            ({"q": "spectre"}, 1),
            ({"q": "100%_"}, 0),
            ({"sort": "likes", "page": "1", "pageSize": "50"}, 1),
            ({"page": "2"}, 1),
        ):
            assert reader.get("/api/guides", params=query).json()["total"] == total, (
                query
            )
        assert reader.get("/api/guides", params={"page": "2"}).json()["items"] == []
        for query in (
            {"sort": "random"},
            {"className": "x" * 61},
            {"pageSize": "51"},
            {"page": "0"},
            {"game": "poe3"},
        ):
            response = reader.get("/api/guides", params=query)
            assert response.status_code == 400, query
            assert response.json()["code"] == "invalid_query"

        # 추천은 익명도 접속 주소로 한 번만 토글한다. 작성자는 자기 가이드를 추천할 수 없다.
        assert reader.post(f"/api/guides/{gid}/like").json() == {
            "liked": True,
            "likes": 1,
        }
        assert reader.get(f"/api/guides/{gid}").json()["guide"]["likedByMe"] is True
        assert bob.post(f"/api/guides/{gid}/like").json() == {"liked": True, "likes": 2}
        assert reader.post(f"/api/guides/{gid}/like").json() == {
            "liked": False,
            "likes": 1,
        }
        cross = reader.post(f"/api/guides/{gid}/like", headers=_EVIL_ORIGIN)
        assert cross.status_code == 403
        own_like = alice.post(f"/api/guides/{gid}/like")
        assert (own_like.status_code, own_like.json()["code"]) == (403, "own_guide")
        assert (
            reader.get("/api/guides", params={"sort": "likes"}).json()["items"][0][
                "likes"
            ]
            == 1
        )

        # 트리 레이아웃은 캡처 때 보관한 것을 ETag·gzip과 함께 준다.
        layout_path = f"/api/guides/{gid}/tree-layout/{poe1_layout.version}"
        layout = reader.get(layout_path)
        assert layout.status_code == 200
        assert layout.headers["content-encoding"] == "gzip"
        assert layout.json()["treeVersion"] == poe1_layout.version
        etag = layout.headers["etag"]
        assert (
            reader.get(layout_path, headers={"If-None-Match": etag}).status_code == 304
        )
        plain = reader.get(layout_path, headers={"Accept-Encoding": "identity"})
        assert "content-encoding" not in plain.headers
        assert {n["id"] for n in plain.json()["nodes"]} == set(poe1_layout.node_ids)
        missing = reader.get(f"/api/guides/{gid}/tree-layout/9_99")
        assert (missing.status_code, missing.json()["code"]) == (
            404,
            "tree_layout_unavailable",
        )

        # 공유 카드는 발행본 메타데이터를 이스케이프해 head에 넣는다.
        card = reader.get(f"/g/{gid}")
        assert card.status_code == 200
        assert card.text.count("<title>") == 1
        assert "Spectre &lt;Guide&gt; &amp; &quot;Co&quot;" in card.text
        assert "<Guide>" not in card.text
        assert 'content="PoB Agent"' not in card.text
        assert f'href="https://pobagent.com/g/{gid}"' in card.text
        assert "DPS 1.3M" in card.text and "noindex" not in card.text

        # 발행 뒤 초안을 고치면 독자는 이전 발행본을 보고, 다시 발행하면 바뀐다.
        draft = alice.get(f"/api/guides/{gid}").json()["guide"]["draftDocument"]
        draft["subtitle"] = "개정판"
        alice.put(f"/api/guides/{gid}/draft", json={"document": draft})
        own = alice.get(f"/api/guides/{gid}").json()
        assert own["hasUnpublishedChanges"] is True
        assert own["guide"]["document"]["subtitle"] == "레벨 1부터 엔드게임까지"
        assert own["guide"]["draftDocument"]["subtitle"] == "개정판"
        [mine] = alice.get("/api/me/guides").json()["items"]
        assert (
            mine["hasPublished"],
            mine["hasUnpublishedChanges"],
            mine["subtitle"],
        ) == (
            True,
            True,
            "개정판",
        )
        assert reader.get(f"/api/guides/{gid}").json()["guide"]["subtitle"] == (
            "레벨 1부터 엔드게임까지"
        )
        assert (
            alice.post(
                f"/api/guides/{gid}/publish", json={"visibility": "unlisted"}
            ).status_code
            == 200
        )
        assert reader.get("/api/guides").json()["total"] == 0
        assert reader.get(f"/api/guides/{gid}").json()["guide"]["subtitle"] == "개정판"
        assert 'name="robots" content="noindex"' in reader.get(f"/g/{gid}").text

        # 내리면 독자에게는 없는 가이드다. 작성자는 계속 본다.
        assert alice.post(f"/api/guides/{gid}/unpublish").status_code == 200
        assert reader.get(f"/api/guides/{gid}").status_code == 404
        assert reader.get(layout_path).status_code == 404
        assert reader.post(f"/api/guides/{gid}/like").status_code == 404
        card = reader.get(f"/g/{gid}")
        assert card.status_code == 200 and "Spectre" not in card.text
        assert alice.get(f"/api/guides/{gid}").status_code == 200
        assert alice.get(layout_path).status_code == 200

        assert alice.delete(f"/api/guides/{gid}").json() == {"deleted": True}
        assert alice.get(f"/api/guides/{gid}").status_code == 404
        assert alice.delete(f"/api/guides/{gid}").status_code == 404
    store = GuidesStore(tmp_path / "sessions")
    assert store.stage_xml(gid, snapshot["snapshotId"], published=True) is None


def test_public_tree_layout_revalidates_only_after_checking_guide_access(
    tmp_path: Path, db_bundle_dir: Path, poe1_layout: _Layout
) -> None:
    app = _app(tmp_path, db_bundle_dir, public_mode=True)
    with TestClient(app, base_url="https://testserver") as alice:
        _login(alice, "code-alice")
        reader = TestClient(app, base_url="https://testserver")
        created = alice.post("/api/guides", json={"game": "poe1", "title": "Maps"})
        gid = created.json()["guideId"]
        _seed_stage(tmp_path, gid, poe1_layout, stage_id="maps", allocated=[])
        guide = f"/api/guides/{gid}"
        path = f"{guide}/tree-layout/{poe1_layout.version}"
        published = alice.post(f"{guide}/publish", json={"visibility": "public"})
        assert published.status_code == 200, published.text

        layout = reader.get(path)
        assert layout.status_code == 200
        assert layout.headers["cache-control"] == "private, no-cache"
        assert reader.get(guide).headers["cache-control"] == "no-store"
        etag = layout.headers["etag"]
        conditional = {"If-None-Match": etag}
        unchanged = reader.get(path, headers=conditional)
        assert unchanged.status_code == 304 and not unchanged.content
        for key in ("etag", "vary", "cache-control"):
            assert unchanged.headers[key] == layout.headers[key]
        stale = reader.get(path, headers={"If-None-Match": '"old"'})
        assert stale.status_code == 200 and stale.content == layout.content

        unlisted = alice.post(f"{guide}/publish", json={"visibility": "unlisted"})
        assert unlisted.status_code == 200, unlisted.text
        shared = reader.get(path)
        assert shared.status_code == 200
        assert shared.headers["cache-control"] == "no-store"
        assert alice.post(f"{guide}/unpublish").status_code == 200
        revoked = reader.get(path, headers=conditional)
        assert revoked.status_code == 404
        assert revoked.headers["cache-control"] == "no-store"
        assert "etag" not in revoked.headers
        own = alice.get(path)
        assert own.status_code == 200
        assert own.headers["cache-control"] == "no-store"


def test_likes_have_their_own_rate_limit(
    tmp_path: Path,
    db_bundle_dir: Path,
    poe1_layout: _Layout,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(http_policy._PER_MINUTE, LIKE_RATE_ACTION, 3)
    # 요청 한도가 켜지는 배포(신뢰 프록시 지정)와 같은 설정이다.
    app = _app(tmp_path, db_bundle_dir, trusted_proxies=("10.255.255.1",))
    with TestClient(app) as alice:
        _login(alice, "code-alice")
        gid = alice.post("/api/guides", json={"game": "poe1", "title": "Rate"}).json()[
            "guideId"
        ]
        _seed_stage(
            tmp_path,
            gid,
            poe1_layout,
            stage_id="endgame",
            allocated=[min(poe1_layout.node_ids)],
        )
        assert (
            alice.post(
                f"/api/guides/{gid}/publish", json={"visibility": "public"}
            ).status_code
            == 200
        )
        reader = TestClient(app)
        for _ in range(3):
            assert reader.post(f"/api/guides/{gid}/like").status_code == 200
        limited = reader.post(f"/api/guides/{gid}/like")
        assert limited.status_code == 429
        assert limited.json()["code"] == "guide_like_rate_limited"
        assert int(limited.headers["retry-after"]) > 0
        # 다른 요청 한도는 그대로다.
        assert reader.get(f"/api/guides/{gid}").status_code == 200

    # 한도 설정이 빠진 배포는 시작부터 실패한다.
    monkeypatch.delitem(http_policy._PER_MINUTE, LIKE_RATE_ACTION)
    with pytest.raises(ValueError, match="guide_like"):
        _app(tmp_path / "missing", db_bundle_dir)


# ---------------------------------------------------------------------------
# HTTP: 실제 엔진·실제 캐릭터
# ---------------------------------------------------------------------------


def _import_tag(xml: str) -> str:
    match = re.search(r"<Import\b[^>]*>", xml)
    assert match is not None
    return match.group(0)


def test_capture_from_a_real_character_reads_cold_and_forks_a_clean_copy(
    tmp_path: Path, db_bundle_dir: Path
) -> None:
    game, source_xml = decode_build(real_characters.code(real_characters.SPECTRES))
    assert game == "poe1"
    assert source_xml.count('<Import exportParty="false"/>') == 1
    source_xml = source_xml.replace(
        '<Import exportParty="false"/>',
        f'<Import {_PRIVATE_IMPORT} exportParty="false"/>',
    )

    engine_app = _app(tmp_path, db_bundle_dir, engine=True)
    with TestClient(engine_app) as alice:
        _login(alice, "code-alice")
        bob = TestClient(engine_app)
        _login(bob, "code-bob")
        imported = alice.post(
            "/api/sessions/import",
            json={"game": "poe1", "xml": source_xml, "name": "Spectre"},
        )
        assert imported.status_code == 201, imported.text
        sid = imported.json()["sessionId"]
        source_export = alice.get(f"/api/sessions/{sid}/export").json()["xml"]
        # PoB는 가져오기 정보를 저장 XML에 그대로 남긴다. 가이드는 이것을 지워야 한다.
        assert 'lastAccountHash="0123456789abcdef"' in _import_tag(source_export)
        assert 'lastCharacterHash="fedcba9876543210"' in _import_tag(source_export)

        stolen = bob.post("/api/guides", json={"game": "poe1", "sourceSessionId": sid})
        assert (stolen.status_code, stolen.json()["code"]) == (403, "session_not_owned")
        mismatch = alice.post(
            "/api/guides", json={"game": "poe2", "sourceSessionId": sid}
        )
        assert (mismatch.status_code, mismatch.json()["code"]) == (422, "game_mismatch")

        created = alice.post(
            "/api/guides",
            json={
                "game": "poe1",
                "sourceSessionId": sid,
                "title": "Spectre Guide",
                "initialPresetName": "Endgame",
            },
        )
        assert created.status_code == 201, created.text
        gid = created.json()["guideId"]
        document = created.json()["guide"]["document"]
        [stage] = document["stages"]
        assert (stage["stageId"], stage["title"], stage["linkedPresetName"]) == (
            "stage-1",
            "Endgame",
            "Endgame",
        )
        snapshot = document["snapshots"][stage["snapshotId"]]
        state = alice.get(f"/api/sessions/{sid}").json()
        summary = state["summary"]
        assert snapshot["schemaVersion"] == 1 and snapshot["hasCopyableXml"] is True
        assert isinstance(snapshot["capturedAt"], int)
        assert snapshot["pobVersion"]
        assert (
            snapshot["game"],
            snapshot["className"],
            snapshot["ascendancy"],
            snapshot["level"],
        ) == (
            "poe1",
            summary["className"],
            summary["ascendClassName"],
            summary["level"],
        )
        assert snapshot["treeVersion"] == summary["treeVersion"]
        assert snapshot["layoutKey"] == f"poe1/{summary['treeVersion']}"
        assert snapshot["mainSkill"] == state["mainSkill"]["name"]
        assert snapshot["presetLabel"] == "Endgame"
        for key in ("stats", "skills", "slots"):
            assert snapshot[key] == state[key], key
        tree = dict(snapshot["tree"])
        dynamic = tree.pop("dynamicNodes")
        tree.pop("modifiedNodes", None)
        assert tree == state["tree"]
        unmodelled = [
            f"{source}: {line}" if source else line
            for source, lines in state["validation"]["unmodelled"].items()
            for line in lines
        ]
        assert snapshot["unsupportedLines"] == unmodelled
        assert snapshot["warnings"] == list(
            dict.fromkeys(state["warnings"]["blocking"] + state["warnings"]["advice"])
        )
        assert len(json.dumps(snapshot).encode()) < 2 * 1024 * 1024

        # 클러스터 노드는 정적 레이아웃에 없으니 스냅샷이 직접 담는다.
        layout = alice.get(f"/api/guides/{gid}/tree-layout/{snapshot['treeVersion']}")
        assert layout.status_code == 200
        static_ids = {node["id"] for node in layout.json()["nodes"]}
        assert state["tree"]["hasDynamicNodes"] is True and dynamic
        assert not static_ids & {int(node_id) for node_id in dynamic}
        assert {int(node_id) for node_id in dynamic} & set(
            state["tree"]["allocatedIds"]
        )

        store = GuidesStore(tmp_path / "sessions")
        stored_xml = store.stage_xml(gid, stage["snapshotId"], published=False)
        assert stored_xml == sanitize_guide_xml(source_export)
        assert not any(name in _import_tag(stored_xml) for name in _PRIVATE_NAMES)

        # 프리셋을 바꿔 가며 단계를 캡처한다. 전환은 세션 편집으로 남는다.
        presets = state["presets"]
        original_sets = {
            "treeSpecId": presets["activeTreeSpecId"],
            "itemSetId": presets["activeItemSetId"],
            "skillSetId": presets["activeSkillSetId"],
            "configSetId": presets["activeConfigSetId"],
        }
        leveling = alice.post(
            f"/api/sessions/{sid}/presets/manage",
            json={
                "scope": "loadout",
                "action": "create",
                "name": "Leveling",
                "keepClass": True,
                "activate": True,
            },
        )
        assert leveling.status_code == 200, leveling.text
        assert leveling.json()["presets"]["activeLoadout"] == "Leveling"
        levelled = alice.post(
            f"/api/guides/{gid}/capture-stage",
            json={"sessionId": sid, "stageId": "leveling"},
        )
        assert levelled.status_code == 200, levelled.text
        leveling_snapshot = levelled.json()["snapshot"]
        assert leveling_snapshot["presetLabel"] == "Leveling"
        assert leveling_snapshot["tree"]["allocatedIds"] != tree["allocatedIds"]
        assert levelled.json()["displaced"] == []

        back = alice.post(
            f"/api/guides/{gid}/capture-stage",
            json={
                "sessionId": sid,
                "stageId": "endgame",
                "preset": original_sets,
                "presetLabel": "Maps",
            },
        )
        assert back.status_code == 200, back.text
        captured = back.json()
        assert captured["snapshot"]["tree"]["allocatedIds"] == tree["allocatedIds"]
        assert captured["snapshot"]["presetLabel"] == "Maps"
        assert isinstance(captured["displaced"], list)
        assert [s["stageId"] for s in captured["guide"]["draftDocument"]["stages"]] == [
            "stage-1",
            "leveling",
            "endgame",
        ]
        after = alice.get(f"/api/sessions/{sid}").json()
        assert after["presets"]["activeTreeSpecId"] == original_sets["treeSpecId"]
        assert after["history"]["undoAction"] == "preset"

        draft = captured["guide"]["draftDocument"]
        weapon = next(slot["name"] for slot in snapshot["slots"] if slot.get("item"))
        group = snapshot["skills"]["groups"][0]["index"]
        static_node = next(
            i for i in tree["allocatedIds"] if str(i) not in dynamic and i in static_ids
        )
        dynamic_node = next(iter(dynamic))
        draft["overview"] = (
            f"[[slot:stage-1/{weapon}]] [[skill:stage-1/{group}]]"
            f" [[passive:{static_node}]] [[passive:{dynamic_node}]]"
        )
        saved = alice.put(f"/api/guides/{gid}/draft", json={"document": draft})
        assert saved.status_code == 200, saved.text
        published = alice.post(
            f"/api/guides/{gid}/publish", json={"visibility": "unlisted"}
        )
        assert published.status_code == 200, published.text
        assert store.stage_xml(gid, stage["snapshotId"], published=True) == stored_xml
        [mine] = alice.get("/api/me/guides").json()["items"]
        assert mine["sourceSessionId"] == sid
        source_revision = after["history"]["revision"]

    # 워커 0개인 새 앱이 발행본과 트리 레이아웃을 그대로 읽는다.
    with TestClient(_app(tmp_path, db_bundle_dir)) as reader:
        page = reader.get(f"/api/guides/{gid}")
        assert page.status_code == 200
        assert sid not in page.text and "sourceSessionId" not in page.text
        assert (
            page.json()["guide"]["document"]["snapshots"][stage["snapshotId"]]
            == snapshot
        )
        cold_layout = reader.get(
            f"/api/guides/{gid}/tree-layout/{snapshot['treeVersion']}"
        )
        assert cold_layout.status_code == 200
        assert {node["id"] for node in cold_layout.json()["nodes"]} == static_ids
        assert reader.get("/api/guides").json()["total"] == 0  # unlisted

    # Fork는 발행된 정제 XML로 요청자 소유의 새 세션을 만든다. 원본은 건드리지 않는다.
    with TestClient(_app(tmp_path, db_bundle_dir, engine=True)) as visitor:
        forked = visitor.post(f"/api/guides/{gid}/stages/stage-1/fork")
        assert forked.status_code == 201, forked.text
        new_sid = forked.json()["sessionId"]
        assert forked.json() == {
            "sessionId": new_sid,
            "game": "poe1",
            "url": f"/b/{new_sid}",
        }
        assert new_sid != sid
        assert forked.headers["x-pob-session-access"] == "owner"
        assert "pob_session_owner" in visitor.cookies
        fork_view = visitor.get(f"/api/sessions/{new_sid}")
        assert fork_view.headers["x-pob-session-access"] == "owner"
        fork_state = fork_view.json()
        assert fork_state["tree"]["allocatedIds"] == tree["allocatedIds"]
        assert fork_state["summary"]["className"] == snapshot["className"]
        fork_xml = visitor.get(f"/api/sessions/{new_sid}/export").json()["xml"]
        assert not any(name in _import_tag(fork_xml) for name in _PRIVATE_NAMES)

        source_view = visitor.get(f"/api/sessions/{sid}")
        assert source_view.headers["x-pob-session-access"] == "shared"
        assert source_view.json()["history"]["revision"] == source_revision
        source_again = visitor.get(f"/api/sessions/{sid}/export").json()["xml"]
        assert 'lastAccountHash="0123456789abcdef"' in _import_tag(source_again)

        missing = visitor.post(f"/api/guides/{gid}/stages/nope/fork")
        assert (missing.status_code, missing.json()["code"]) == (404, "stage_not_found")


def test_source_credit_urls_and_listing_roundtrip(
    tmp_path: Path, db_bundle_dir: Path
) -> None:
    """원작자 크레딧(sourceAuthor·sourceUrl)의 URL 검증과 상세/목록 API 왕복을 검증한다."""
    assert normalize_source_url("") == ""
    assert normalize_source_url(None) == ""
    assert (
        normalize_source_url("  https://poe.ninja/poe2/pob/2e7eb  ")
        == "https://poe.ninja/poe2/pob/2e7eb"
    )
    for bad_url in (
        "javascript:alert(1)",
        "ftp://example.com/build",
        "https:///missing-host",
        "https://example.com/a b",
    ):
        with pytest.raises(GuideDocumentError) as exc:
            normalize_source_url(bad_url)
        assert exc.value.field == "sourceUrl", bad_url

    store = GuidesStore(tmp_path / "sessions")
    sid = "1234567890abcdef"
    snap = {
        "snapshotId": sid,
        "schemaVersion": 1,
        "treeVersion": "3_30",
        "className": "Duelist",
        "ascendancy": "Champion",
        "mainSkill": "Arc",
        "stats": {"CombinedDPS": 120000, "Life": 4000},
        "skills": {"mainSocketGroup": 1, "groups": []},
        "slots": [],
    }
    doc = normalize_guide_document(
        {
            "title": "Credit Test",
            "sourceAuthor": "  Phylaris   POE  ",
            "sourceUrl": "https://www.youtube.com/watch?v=udugd0ZMMds",
            "stages": [{**new_stage("s1", title="Endgame"), "snapshotId": sid}],
        },
        snapshots={sid: snap},
    )
    assert doc["sourceAuthor"] == "Phylaris POE"
    assert doc["sourceUrl"] == "https://www.youtube.com/watch?v=udugd0ZMMds"

    with TestClient(_app(tmp_path, db_bundle_dir)) as client:
        alice_id = _login(client, "code-alice")
        record = store.create_guide(
            author_user_id=alice_id,
            game="poe1",
            source_session_id=None,
            document=doc,
            stage_xml={sid: sanitize_guide_xml(_SAMPLE_XML)},
        )
        store.publish(record.guide_id, visibility="public", check=lambda _: None)

        listed = client.get("/api/guides").json()["items"]
        assert len(listed) == 1
        assert listed[0]["sourceAuthor"] == "Phylaris POE"
        assert listed[0]["sourceUrl"] == "https://www.youtube.com/watch?v=udugd0ZMMds"

        detail = client.get(f"/api/guides/{record.guide_id}").json()["guide"]
        assert detail["document"]["sourceAuthor"] == "Phylaris POE"
        assert (
            detail["document"]["sourceUrl"]
            == "https://www.youtube.com/watch?v=udugd0ZMMds"
        )

        # 잘못된 sourceUrl 저장 시 422(field=sourceUrl)로 거부
        bad_resp = client.put(
            f"/api/guides/{record.guide_id}/draft",
            headers={"Origin": "http://testserver"},
            json={
                "document": {
                    **detail["document"],
                    "sourceUrl": "javascript:alert(1)",
                }
            },
        )
        assert bad_resp.status_code == 422
        assert bad_resp.json()["field"] == "sourceUrl"


def test_guide_pat_bearer_pob_input_capture_validate_and_draft_rev(
    tmp_path: Path, db_bundle_dir: Path
) -> None:
    """PAT Bearer 인증·임시 엔진 pobInput 캡처·validate·expectedDraftRev·보안 차단을 검증한다."""
    from pob_ai.engine import Engine
    from pob_ai.web.auth_store import AuthStore

    with Engine(game="poe1") as eng:
        eng.new_build("Witch")
        real_poe1_xml = eng.save_xml()

    app = _app(tmp_path, db_bundle_dir, engine=True)
    with TestClient(app) as browser:
        alice_id = _login(browser, "code-alice")
        tok_res = browser.post(
            "/api/me/api-tokens",
            json={"name": "MCP Guide Bot", "expiresInDays": 30},
            headers={"Origin": "http://testserver"},
        )
        assert tok_res.status_code == 201, tok_res.text
        pat = tok_res.json()["token"]
        pat_headers = {"Authorization": f"Bearer {pat}"}

        # 1) RFC 6750: 잘못된 Authorization 헤더는 로그인 쿠키가 있어도 쿠키로 폴백하지 않고 401!
        bad_auth = browser.get(
            "/api/me/guides", headers={"Authorization": "Bearer pob_pat_invalid_token_value"}
        )
        assert bad_auth.status_code == 401
        assert bad_auth.json()["code"] == "invalid_token"
        assert "Bearer" in bad_auth.headers.get("www-authenticate", "")

    # 2) 쿠키 없는 비브라우저 클라이언트에서 PAT만으로 생성 → pobInput 캡처 → 검수 → 발행 → 비공개 전환
    with TestClient(app) as mcp:
        created = mcp.post(
            "/api/guides",
            json={"game": "poe1", "title": ""},
            headers=pat_headers,
        )
        assert created.status_code == 201, created.text
        gid = created.json()["guideId"]
        rev1 = created.json()["guide"]["draftRev"]
        assert rev1 == 1

        # 미완성 초안 사전 검수(/validate)
        val0 = mcp.post(f"/api/guides/{gid}/validate", headers=pat_headers)
        assert val0.status_code == 200, val0.text
        assert val0.json() == {
            "valid": False,
            "missingTitle": True,
            "missingSnapshot": True,
            "brokenLinks": [],
            "draftRev": rev1,
        }

        # pobInput 입력 상호배타/단일키 검증
        for bad_capture in (
            {"stageId": "s1"},
            {"stageId": "s1", "sessionId": "abcdefgh", "pobInput": {"xml": _SAMPLE_XML}},
            {"stageId": "s1", "pobInput": {}},
            {"stageId": "s1", "pobInput": {"xml": _SAMPLE_XML, "code": "abc"}},
            {"stageId": "s1", "pobInput": {"xml": "   "}},
        ):
            r = mcp.post(
                f"/api/guides/{gid}/capture-stage",
                json=bad_capture,
                headers=pat_headers,
            )
            assert r.status_code == 422, f"{bad_capture} -> {r.status_code} {r.text}"

        # pobInput.xml 로 임시 엔진 캡처(유저 저장 빌드 한도를 소모하지 않아야 함!)
        cap = mcp.post(
            f"/api/guides/{gid}/capture-stage",
            json={
                "stageId": "endgame",
                "presetLabel": "Endgame",
                "expectedDraftRev": rev1,
                "pobInput": {"xml": real_poe1_xml},
            },
            headers=pat_headers,
        )
        assert cap.status_code == 200, cap.text
        cap_body = cap.json()
        rev2 = cap_body["guide"]["draftRev"]
        assert rev2 == rev1 + 1
        snap = cap_body["snapshot"]
        assert snap["game"] == "poe1" and snap["presetLabel"] == "Endgame"

        # 작성자 PAT로 초안 트리 레이아웃도 정상 조회
        layout_res = mcp.get(
            f"/api/guides/{gid}/tree-layout/{snap['treeVersion']}",
            headers=pat_headers,
        )
        assert layout_res.status_code == 200

        # 깨진 링크 저장 후 /validate 가 정확한 brokenLinks 를 돌려주는지 확인 + expectedDraftRev 409 검증
        draft_doc = cap_body["guide"]["draftDocument"]
        stale = mcp.put(
            f"/api/guides/{gid}/draft",
            json={"document": {**draft_doc, "title": "Stale"}, "expectedDraftRev": rev1},
            headers=pat_headers,
        )
        assert stale.status_code == 409
        assert stale.json()["code"] == "draft_conflict"
        assert stale.json()["currentDraftRev"] == rev2

        saved_broken = mcp.put(
            f"/api/guides/{gid}/draft",
            json={
                "document": {
                    **draft_doc,
                    "title": "MCP Guide",
                    "overview": "[[item:no-such-item-id]]",
                },
                "expectedDraftRev": rev2,
            },
            headers=pat_headers,
        )
        assert saved_broken.status_code == 200, saved_broken.text
        rev3 = saved_broken.json()["draftRev"]
        assert rev3 == rev2 + 1

        val_broken = mcp.post(f"/api/guides/{gid}/validate", headers=pat_headers)
        assert val_broken.status_code == 200
        vb = val_broken.json()
        assert vb["valid"] is False and vb["missingTitle"] is False and vb["missingSnapshot"] is False
        assert len(vb["brokenLinks"]) == 1 and vb["brokenLinks"][0]["target"] == "no-such-item-id"

        # 링크 수정 후 /validate 통과 → unlisted 발행 → draft 로 내리기
        saved_ok = mcp.put(
            f"/api/guides/{gid}/draft",
            json={
                "document": {
                    **saved_broken.json()["guide"]["draftDocument"],
                    "overview": "정상 본문",
                },
                "expectedDraftRev": rev3,
            },
            headers=pat_headers,
        )
        assert saved_ok.status_code == 200
        rev4 = saved_ok.json()["draftRev"]
        assert mcp.post(f"/api/guides/{gid}/validate", headers=pat_headers).json()["valid"] is True

        pub = mcp.post(
            f"/api/guides/{gid}/publish",
            json={"visibility": "unlisted", "expectedDraftRev": rev4},
            headers=pat_headers,
        )
        assert pub.status_code == 200 and pub.json()["guide"]["visibility"] == "unlisted"

        mine = mcp.get("/api/me/guides", headers=pat_headers).json()["items"]
        assert len(mine) == 1 and mine[0]["guideId"] == gid and mine[0]["draftRev"] == rev4

        # 3) PAT 금지 경로(삭제·추천·Fork)는 403 cookie_auth_required 로 차단
        assert (
            mcp.delete(f"/api/guides/{gid}", headers=pat_headers).json()["code"]
            == "cookie_auth_required"
        )
        assert (
            mcp.post(f"/api/guides/{gid}/like", headers=pat_headers).json()["code"]
            == "cookie_auth_required"
        )
        assert (
            mcp.post(
                f"/api/guides/{gid}/stages/endgame/fork", headers=pat_headers
            ).json()["code"]
            == "cookie_auth_required"
        )

        unpub = mcp.post(
            f"/api/guides/{gid}/unpublish",
            json={"expectedDraftRev": rev4},
            headers=pat_headers,
        )
        assert unpub.status_code == 200 and unpub.json()["guide"]["visibility"] == "draft"

        # 4) 스코프 부족(403 insufficient_scope) 및 계정 정지(403 account_suspended) 차단 확인
        auth_store = AuthStore(tmp_path / "sessions")
        read_only_pat, _ = auth_store.create_personal_token(
            alice_id, name="Wrong Scope", scopes=("guides:read",)
        )
        wrong_scope = mcp.get(
            "/api/me/guides", headers={"Authorization": f"Bearer {read_only_pat}"}
        )
        assert wrong_scope.status_code == 403
        assert wrong_scope.json()["code"] == "insufficient_scope"

        auth_store.admin_update_user(alice_id, status="suspended", suspended_reason="test")
        suspended = mcp.get("/api/me/guides", headers=pat_headers)
        assert suspended.status_code == 403
        assert suspended.json()["code"] == "account_suspended"

    # 5) 임시 캡처 후에도 사용자 저장 빌드 목록에 유령 빌드가 남지 않았는지 확인
    auth_store.admin_update_user(alice_id, status="active")
    with TestClient(app) as browser2:
        _login(browser2, "code-alice")
        assert browser2.get("/api/me/builds").json()["builds"] == []
