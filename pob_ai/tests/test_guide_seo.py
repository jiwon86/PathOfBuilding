"""빌드 공략 가이드(/g/<id>) 리치 SSR HTML · 엔티티 링크 치환 · JSON-LD · robots 정책 검증."""

from __future__ import annotations

from collections.abc import Callable
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import secrets
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.auth_api import GoogleAuthController, GoogleIdentity, GoogleOAuthConfig
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.build_db_bundle import build_bundles
from pob_ai.web.db_store import LOCAL_DB_BUNDLE_DIR, DbStore
from pob_ai.web.guides_api import GuestOwnerCookies, GuidesController
from pob_ai.web.guides_store import GuidesStore, new_stage, sanitize_guide_xml
from pob_ai.web.http_policy import ClientLimits
from pob_ai.web.sessions import has_poe2_checkout

_OAUTH = GoogleOAuthConfig(
    client_id="test-client-id",
    client_secret="test-client-secret",
    public_origin="https://pobagent.com",
)
_ALICE = GoogleIdentity(
    sub="sub-seo-alice",
    email="seo-alice@example.com",
    name="AliceSEO",
)
_SAMPLE_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    "<PathOfBuilding>\n"
    '\t<Build level="95" className="Witch" ascendClassName="Necromancer"/>\n'
    "</PathOfBuilding>"
)


async def _fake_exchange(
    code: str, code_verifier: str, redirect_uri: str, expected_nonce: str
) -> GoogleIdentity:
    return _ALICE


def _forbid_engine(game: str) -> Any:
    raise AssertionError(f"가이드 SSR 경로에서 Lua 엔진이 기동되면 안 됩니다: {game}")


def _spa_dist(root: Path) -> Path:
    dist = root / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text(
        '<!doctype html><html lang="ko"><head>'
        "<title>POB AGENT</title>"
        '<meta name="description" content="Default" />'
        '<meta property="og:title" content="Default" />'
        '<meta property="og:image" content="https://pobagent.com/old.png" />'
        '<meta name="twitter:image" content="https://pobagent.com/old.png" />'
        '</head><body><div id="root"></div></body></html>',
        encoding="utf-8",
    )
    return dist


def _make_app(root: Path, db_bundle_dir: Path) -> Any:
    factory: Callable[[Any], Any] = _forbid_engine
    return create_app(
        ui_dist_dir=_spa_dist(root),
        session_store_dir=root / "sessions",
        max_sessions=1,
        engine_factory=factory,
        public_mode=True,
        db_bundle_dir=db_bundle_dir,
        google_oauth=_OAUTH,
        google_exchange_fn=_fake_exchange,
    )


def _login_alice(client: TestClient) -> str:
    start = client.get(
        "/api/auth/google/start", params={"next": "/"}, follow_redirects=False
    )
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    cb = client.get(
        "/api/auth/google/callback",
        params={"state": state, "code": "code-alice"},
        follow_redirects=False,
    )
    assert cb.status_code == 302
    return str(client.get("/api/auth/me").json()["user"]["id"])


@pytest.fixture(scope="module")
def db_bundle_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    poe1_ok = (LOCAL_DB_BUNDLE_DIR / "poe1" / "manifest.json").is_file()
    poe2_ok = (not has_poe2_checkout()) or (
        LOCAL_DB_BUNDLE_DIR / "poe2" / "manifest.json"
    ).is_file()
    if poe1_ok and poe2_ok:
        return LOCAL_DB_BUNDLE_DIR
    out = tmp_path_factory.mktemp("db_bundle_seo")
    build_bundles(out, include_icons=False)
    return out


class _MainTextExtractor(HTMLParser):
    """<main class="pob-ssr-shell"> 내부 텍스트와 JSON-LD 스크립트를 파싱한다."""

    def __init__(self) -> None:
        super().__init__()
        self._in_main = False
        self._main_depth = 0
        self._in_ld = False
        self._ld_chunks: list[str] = []
        self.main_chunks: list[str] = []
        self.json_lds: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "main":
            if self._in_main:
                self._main_depth += 1
            elif "pob-ssr-shell" in (attr_map.get("class") or ""):
                self._in_main = True
                self._main_depth = 1
        elif tag == "script" and attr_map.get("type") == "application/ld+json":
            self._in_ld = True
            self._ld_chunks = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "main" and self._in_main:
            self._main_depth -= 1
            if self._main_depth == 0:
                self._in_main = False
        elif tag == "script" and self._in_ld:
            self._in_ld = False
            raw = "".join(self._ld_chunks)
            if raw.strip():
                self.json_lds.append(json.loads(raw))

    def handle_data(self, data: str) -> None:
        if self._in_main:
            self.main_chunks.append(data)
        if self._in_ld:
            self._ld_chunks.append(data)


def _parse_ssr(html: str) -> tuple[str, list[dict[str, Any]]]:
    parser = _MainTextExtractor()
    parser.feed(html)
    main_text = " ".join("".join(parser.main_chunks).split())
    return main_text, parser.json_lds


def _pick_poe1_entities(db: DbStore) -> dict[str, Any]:
    index = json.loads(db.get_index_blob("poe1").raw)
    item = next(
        r for r in index["items"] if r.get("name") and r.get("nameKo")
    )
    gem = next(
        r for r in index["gems"] if r.get("name") and r.get("nameKo")
    )
    sock = next(
        r for r in index["socketables"] if r.get("name") and r.get("nameKo")
    )
    tree = db.get_tree_layout_data("poe1")
    assert tree is not None
    tree_version, layout = tree
    passive_node = next(
        n
        for n in layout["nodes"]
        if n.get("name") and n.get("type") in ("Keystone", "Notable")
    )
    return {
        "treeVersion": tree_version,
        "item": item,
        "gem": gem,
        "socketable": sock,
        "passive": passive_node,
    }


def _seed_rich_guide(
    store: GuidesStore,
    *,
    author_id: str,
    entities: dict[str, Any],
    visibility: str,
    korean: bool,
    with_faq: bool = True,
) -> str:
    tree_ver = entities["treeVersion"]
    item_id = entities["item"]["id"]
    gem_id = entities["gem"]["id"]
    sock_id = entities["sock"]["id"] if "sock" in entities else entities["socketable"]["id"]
    passive_id = entities["passive"]["id"]

    snap_id = secrets.token_hex(8)
    snapshot = {
        "snapshotId": snap_id,
        "schemaVersion": 1,
        "capturedAt": 1_765_000_000_000,
        "game": "poe1",
        "pobVersion": "2.99.0",
        "treeVersion": tree_ver,
        "layoutKey": f"poe1/{tree_ver}",
        "className": "Witch",
        "ascendancy": "Necromancer",
        "level": 95,
        "mainSkill": "Raise Spectre",
        "presetLabel": "Endgame",
        "configSummary": [],
        "stats": {
            "CombinedDPS": 2_450_000.0,
            "TotalEHP": 88_500.0,
            "Life": 4_820,
            "EnergyShield": 1_150,
        },
        "warnings": [],
        "unsupportedLines": [],
        "tree": {
            "treeVersion": tree_ver,
            "allocatedIds": [passive_id],
            "masterySelections": {},
            "hasDynamicNodes": False,
        },
        "skills": {
            "mainSocketGroup": 1,
            "groups": [
                {
                    "index": 1,
                    "label": "Main Setup",
                    "mainActiveSkill": 1,
                    "gems": [{"name": "Raise Spectre", "support": False, "enabled": True}],
                }
            ],
        },
        "slots": [
            {"name": "Weapon 1", "item": {"name": "Convoking Wand"}},
        ],
        "hasCopyableXml": True,
    }

    title = (
        "망령 소환 네크로맨서 엔드게임 공략"
        if korean
        else "Raise Spectre Necromancer Endgame Guide"
    )
    subtitle = (
        "무자본 리그 스타터부터 고자본 보스 킬까지"
        if korean
        else "League starter to endgame uber bossing setup"
    )
    overview = (
        f"핵심 장비 [[item:{item_id}]], 주력 젬 [[gem:{gem_id}]], 주얼 [[socketable:{sock_id}]], "
        f"패시브 [[passive:{passive_id}]], 무기 [[slot:act1/Weapon 1]], 스킬 [[skill:act1/1]]을 활용합니다."
        if korean
        else (
            f"Core gear [[item:{item_id}]], skill gem [[gem:{gem_id}]], socketable [[socketable:{sock_id}]], "
            f"keystone [[passive:{passive_id}]], weapon [[slot:act1/Weapon 1]], and [[skill:act1/1]] setup."
        )
    )
    doc = {
        "title": title,
        "subtitle": subtitle,
        "audience": (
            "안정적인 소환수 빌드를 원하는 플레이어"
            if korean
            else "Players who enjoy tanky minion builds and smooth bossing."
        ),
        "requirements": (
            f"[[gem:{gem_id}]] 20레벨 및 4전직 완료"
            if korean
            else f"Level 20 [[gem:{gem_id}]] and all four ascendancy trials completed."
        ),
        "tags": ["Bossing", "League Starter"],
        "ratings": {"mapping": 4, "bossing": 5, "defense": 5, "budget": 4, "leveling": 4},
        "pros": [f"Strong synergy with [[item:{item_id}]]"],
        "cons": ["Needs minion resistance on rings"],
        "videoUrl": "",
        "sourceAuthor": "Creator <Test> & Co",
        "sourceUrl": "https://example.com/build?ref=1&v=2",
        "overview": overview,
        "faq": (
            [
                {
                    "q": f"[[item:{item_id}]] 없이 시작할 수 있나요?" if korean else f"Can I start without [[item:{item_id}]]?",
                    "a": f"네, [[gem:{gem_id}]] 세팅만으로 충분합니다." if korean else f"Yes, [[gem:{gem_id}]] carries early mapping easily.",
                }
            ]
            if with_faq
            else []
        ),
        "stages": [
            {
                **new_stage("act1", title="Act 1-10 Campaign" if not korean else "액트 1~10 육성"),
                "levelRange": "Lv 1-68",
                "goal": "Reach maps quickly with minion nodes." if not korean else "소환수 노드를 챙기며 빠르게 맵 진입",
                "changes": f"Equip [[item:{item_id}]] at level 68." if not korean else f"68레벨에 [[item:{item_id}]] 장착",
                "checklist": [f"Allocate [[passive:{passive_id}]]", "Cap elemental resistances"],
                "notes": "Keep flasks updated during campaign.",
                "snapshotId": snap_id,
            }
        ],
        "snapshots": {snap_id: snapshot},
    }

    record = store.create_guide(
        author_user_id=author_id,
        game="poe1",
        source_session_id=None,
        document=doc,
        stage_xml={snap_id: sanitize_guide_xml(_SAMPLE_XML)},
    )
    if visibility in ("public", "unlisted"):
        store.publish(record.guide_id, visibility=visibility, check=lambda _: None)
    return record.guide_id


def test_public_english_guide_rich_ssr_tokens_and_json_ld(
    tmp_path: Path, db_bundle_dir: Path
) -> None:
    app = _make_app(tmp_path, db_bundle_dir)
    db = DbStore(bundle_dir=db_bundle_dir)
    entities = _pick_poe1_entities(db)

    with TestClient(app, base_url="https://testserver") as client:
        alice_id = _login_alice(client)
        store = GuidesStore(tmp_path / "sessions")
        gid = _seed_rich_guide(
            store,
            author_id=alice_id,
            entities=entities,
            visibility="public",
            korean=False,
            with_faq=True,
        )

        res = client.get(f"/g/{gid}")
        assert res.status_code == 200
        assert res.headers["cache-control"] == "no-store"
        html = res.text

        # 1. Head 메타데이터: 언어, OG 이미지, canonical, robots 미포함
        assert '<html lang="en">' in html
        assert '<meta property="og:locale" content="en_US" />' in html
        assert '<meta property="og:image" content="https://pobagent.com/og-card.png" />' in html
        assert '<meta name="twitter:image" content="https://pobagent.com/og-card.png" />' in html
        assert f'<link rel="canonical" href="https://pobagent.com/g/{gid}" />' in html
        assert 'name="robots"' not in html

        # 2. 시맨틱 <main class="pob-ssr-shell"> 본문 및 내부 링크 검증
        main_text, json_lds = _parse_ssr(html)
        assert len(main_text) >= 400
        assert "<h1>Raise Spectre Necromancer Endgame Guide</h1>" in html
        assert "Act 1-10 Campaign (Lv 1-68)" in main_text
        assert "Reach maps quickly with minion nodes." in main_text
        assert "Cap elemental resistances" in main_text
        assert "Creator &lt;Test&gt; &amp; Co" in html
        assert "Creator <Test>" not in html
        assert 'href="https://example.com/build?ref=1&amp;v=2"' in html
        assert 'href="/guides"' in html
        assert 'href="/war"' in html
        assert 'href="/db/poe1/items"' in html

        # 3. 인라인 엔티티 토큰([[...]])이 완전히 치환되어 원시 토큰이 0개이고 유효 도감 링크가 생성됨
        assert "[[" not in main_text
        assert "]]" not in main_text
        assert entities["item"]["name"] in main_text
        assert entities["gem"]["name"] in main_text
        assert entities["socketable"]["name"] in main_text
        assert entities["passive"]["name"] in main_text
        assert "Convoking Wand" in main_text
        assert f'/db/poe1/items/{entities["item"]["id"]}' in html
        assert f'/db/poe1/gems/{entities["gem"]["id"]}' in html
        assert f'/db/poe1/socketables/{entities["socketable"]["id"]}' in html
        assert f'/db/poe1/passives/{entities["passive"]["id"]}' in html

        # 4. JSON-LD (Article, BreadcrumbList, FAQPage) 검증
        by_type = {ld["@type"]: ld for ld in json_lds}
        assert {"Article", "BreadcrumbList", "FAQPage"} <= set(by_type)

        article = by_type["Article"]
        assert article["headline"] == "Raise Spectre Necromancer Endgame Guide"
        assert article["description"]
        assert "[[" not in article["description"]
        assert article["author"] == {
            "@type": "Person",
            "name": "Creator <Test> & Co",
            "url": "https://example.com/build?ref=1&v=2",
        }
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", article["datePublished"])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", article["dateModified"])
        assert "Bossing" in article["keywords"]
        assert article["mainEntityOfPage"] == {
            "@type": "WebPage",
            "@id": f"https://pobagent.com/g/{gid}",
        }

        faq_ld = by_type["FAQPage"]
        assert len(faq_ld["mainEntity"]) == 1
        q_item = faq_ld["mainEntity"][0]
        assert "[[" not in q_item["name"]
        assert "[[" not in q_item["acceptedAnswer"]["text"]
        assert entities["item"]["name"] in q_item["name"]
        assert entities["gem"]["name"] in q_item["acceptedAnswer"]["text"]

        crumb = by_type["BreadcrumbList"]
        assert len(crumb["itemListElement"]) == 3
        assert crumb["itemListElement"][-1]["item"] == f"https://pobagent.com/g/{gid}"


def test_korean_guide_localization_unlisted_noindex_and_draft_returns_none(
    tmp_path: Path, db_bundle_dir: Path
) -> None:
    app = _make_app(tmp_path, db_bundle_dir)
    db = DbStore(bundle_dir=db_bundle_dir)
    entities = _pick_poe1_entities(db)

    with TestClient(app, base_url="https://testserver") as client:
        alice_id = _login_alice(client)
        store = GuidesStore(tmp_path / "sessions")

        ko_gid = _seed_rich_guide(
            store,
            author_id=alice_id,
            entities=entities,
            visibility="public",
            korean=True,
            with_faq=False,
        )
        ko_res = client.get(f"/g/{ko_gid}")
        assert ko_res.status_code == 200
        assert '<html lang="ko">' in ko_res.text
        assert '<meta property="og:locale" content="ko_KR" />' in ko_res.text
        main_text, ko_lds = _parse_ssr(ko_res.text)
        assert "[[" not in main_text
        assert entities["item"]["nameKo"] in main_text
        assert entities["gem"]["nameKo"] in main_text
        assert f'/db/poe1/items/{entities["item"]["id"]}?lang=ko' in ko_res.text
        assert 'href="/guides?lang=ko"' in ko_res.text
        assert 'href="/war?lang=ko"' in ko_res.text
        assert 'href="/db/poe1/items?lang=ko"' in ko_res.text
        assert {ld["@type"] for ld in ko_lds} == {"Article", "BreadcrumbList"}

        # unlisted는 리치 SSR을 유지하되 robots noindex를 반드시 포함한다.
        unlisted_gid = _seed_rich_guide(
            store,
            author_id=alice_id,
            entities=entities,
            visibility="unlisted",
            korean=False,
            with_faq=True,
        )
        unlisted_res = client.get(f"/g/{unlisted_gid}")
        assert unlisted_res.status_code == 200
        assert '<meta name="robots" content="noindex" />' in unlisted_res.text
        unlisted_text, unlisted_lds = _parse_ssr(unlisted_res.text)
        assert "Raise Spectre Necromancer Endgame Guide" in unlisted_text
        assert any(ld["@type"] == "FAQPage" for ld in unlisted_lds)

        # draft 및 존재하지 않는 가이드는 render_guide_og_page가 None을 돌려준다.
        draft_gid = _seed_rich_guide(
            store,
            author_id=alice_id,
            entities=entities,
            visibility="draft",
            korean=False,
        )
        draft_res = client.get(f"/g/{draft_gid}")
        assert draft_res.status_code == 200
        assert "Raise Spectre Necromancer Endgame Guide" not in draft_res.text
        assert "pob-ssr-shell" not in draft_res.text
        assert "application/ld+json" not in draft_res.text

        # 컨트롤러 메서드 직접 호출 시 draft·미존재 가이드는 반드시 None을 반환해야 한다.
        limits = ClientLimits(public_mode=True, trusted_proxies=())
        auth_ctrl = GoogleAuthController(
            AuthStore(tmp_path / "sessions"),
            limits,
            config=_OAUTH,
            public_mode=True,
            exchange_fn=_fake_exchange,
        )
        controller = GuidesController(
            store,
            sessions=None,  # type: ignore[arg-type]
            auth=auth_ctrl,
            db_store=db,
            limits=limits,
            owner_cookies=GuestOwnerCookies(
                requester_hash=lambda _r: None,
                issue=lambda _r: ("", ""),
                attach=lambda resp, _r, _t: resp,
            ),
            pob_version=lambda _g: None,
            public_mode=True,
        )
        index_html = tmp_path / "dist" / "index.html"
        assert controller.render_guide_og_page(index_html, draft_gid) is None
        assert controller.render_guide_og_page(index_html, "nonexistent123") is None
        assert controller.render_guide_og_page(index_html, "../bad") is None
