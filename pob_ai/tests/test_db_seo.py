"""PoE 1 · PoE 2 정적 도감(DB)의 해외(ENG)·국내(KOR) SSR SEO 및 분할 사이트맵 검증."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any
from xml.etree import ElementTree as ET

from starlette.testclient import TestClient

from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.build_db_bundle import build_bundles
from pob_ai.web.db_seo import DbSeoService
from pob_ai.web.db_store import LOCAL_DB_BUNDLE_DIR, DbStore
from pob_ai.web.guides_store import GuidesStore, empty_guide_document
from pob_ai.web.server import create_app
from pob_ai.web.sessions import has_poe2_checkout

_DIST_HTML = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="description" content="Default" />
    <meta property="og:title" content="Default" />
    <meta property="og:description" content="Default" />
    <meta property="og:url" content="https://pobagent.com/" />
    <meta property="og:image" content="https://pobagent.com/og-card.png" />
    <meta name="twitter:title" content="Default" />
    <meta name="twitter:description" content="Default" />
    <link rel="canonical" href="https://pobagent.com/" />
    <title>POB AGENT (BETA)</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
"""


def _forbid_engine(game: str) -> Any:
    raise AssertionError(f"SEO/사이트맵 응답 중 Lua 엔진이 기동되면 안 됩니다: {game}")


def _make_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(_DIST_HTML, encoding="utf-8")
    robots_src = (
        Path(__file__).resolve().parents[1] / "web" / "ui" / "public" / "robots.txt"
    )
    (dist / "robots.txt").write_bytes(robots_src.read_bytes())
    return dist


def _ensure_bundle(tmp_path: Path) -> Path:
    poe1_ok = (LOCAL_DB_BUNDLE_DIR / "poe1" / "manifest.json").is_file()
    poe2_ok = (not has_poe2_checkout()) or (
        LOCAL_DB_BUNDLE_DIR / "poe2" / "manifest.json"
    ).is_file()
    if poe1_ok and poe2_ok:
        return LOCAL_DB_BUNDLE_DIR
    out = tmp_path / "db_bundle"
    build_bundles(out, include_icons=False)
    return out


def test_download_spa_metadata_and_pageviews(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    app = create_app(
        ui_dist_dir=_make_dist(tmp_path),
        session_store_dir=sessions,
        engine_factory=_forbid_engine,
        db_bundle_dir=tmp_path / "empty_db",
        public_mode=True,
    )
    url = "https://pobagent.com/download"
    with TestClient(app) as client:
        for lang, locale, title, description in (
            ("en", "en_US", "Download", "item prices"),
            ("ko", "ko_KR", "다운로드", "아이템 시세"),
            ("ja", "ja_JP", "ダウンロード", "アイテムの相場"),
        ):
            page = client.get("/download", params={"lang": lang, "ref": "preview"})
            assert page.status_code == 200
            html = page.text
            canonical = url if lang == "en" else f"{url}?lang={lang}"
            assert f'<html lang="{lang}">' in html
            page_title = html.partition("<title>")[2].partition("</title>")[0]
            page_desc = html.partition('name="description" content="')[2].split('"', 1)[
                0
            ]
            assert title in page_title and "Windows" in page_title
            assert description in page_desc
            assert f'property="og:title" content="{page_title}"' in html
            assert f'property="og:description" content="{page_desc}"' in html
            assert html.count('rel="canonical"') == html.count('property="og:url"') == 1
            assert f'rel="canonical" href="{canonical}"' in html
            assert f'property="og:url" content="{canonical}"' in html
            assert f'property="og:locale" content="{locale}"' in html
            assert f'hreflang="ja" href="{url}?lang=ja"' in html
            assert f'hreflang="x-default" href="{url}"' in html
            assert 'src="/src/main.tsx"' in html
        assert client.head("/download").status_code == 200
        assert f'rel="canonical" href="{url}"' in client.get("/download").text
    assert AnalyticsStore(sessions).overview()["summary"]["pv24h"] == 0


def test_dynamic_sitemaps_and_robots_allow_db(tmp_path: Path) -> None:
    dist = _make_dist(tmp_path)
    bundle_dir = _ensure_bundle(tmp_path)
    app = create_app(
        ui_dist_dir=dist,
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=bundle_dir,
        public_mode=True,
    )

    with TestClient(app) as client:
        robots = client.get("/robots.txt")
        assert robots.status_code == 200
        assert "Allow: /api/db/" in robots.text
        assert "Allow: /api/item-assets/" in robots.text
        assert "Allow: /api/i18n/" in robots.text
        assert "Allow: /api/guides" in robots.text
        assert "Disallow: /api/" in robots.text
        assert "Sitemap: https://pobagent.com/sitemap.xml" in robots.text

        sm_idx = client.get("/sitemap.xml")
        assert sm_idx.status_code == 200
        assert "xml" in sm_idx.headers["content-type"]
        etag = sm_idx.headers.get("etag")
        assert etag
        assert (
            client.get("/sitemap.xml", headers={"If-None-Match": etag}).status_code
            == 304
        )
        root = ET.fromstring(sm_idx.text)
        locs = [
            el.text
            for el in root.findall(
                ".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
            )
            if el.text
        ]
        assert "https://pobagent.com/sitemaps/core.xml" in locs
        assert "https://pobagent.com/sitemaps/poe1-items.xml" in locs
        assert "https://pobagent.com/sitemaps/poe1-classes.xml" in locs
        # 공개 가이드가 0편이면 빈 <urlset> 오류를 막기 위해 guides.xml 샤드를 노출하지 않는다.
        assert "https://pobagent.com/sitemaps/guides.xml" not in locs
        assert client.get("/sitemaps/guides.xml").status_code == 404

        core = client.get("/sitemaps/core.xml")
        assert core.status_code == 200
        assert 'hreflang="en"' in core.text
        assert 'hreflang="ko"' in core.text
        assert 'hreflang="x-default"' in core.text
        assert "https://pobagent.com/db/poe1/items?lang=ko" in core.text
        assert "https://pobagent.com/db/poe1/classes?lang=ko" in core.text

        classes = client.get("/sitemaps/poe1-classes.xml")
        assert classes.status_code == 200
        assert "/classes/warden?lang=ko" in classes.text
        assert "/classes/chaos-bloodline" in classes.text
        assert "/classes/ranger" not in classes.text
        assert "/classes/raider" not in classes.text
        assert "?lang=ja" not in classes.text

        shard = client.get("/sitemaps/poe1-items.xml")
        assert shard.status_code == 200
        shard_etag = shard.headers.get("etag")
        assert shard_etag
        assert (
            client.get(
                "/sitemaps/poe1-items.xml", headers={"If-None-Match": shard_etag}
            ).status_code
            == 304
        )
        assert "https://pobagent.com/db/poe1/items/" in shard.text

        assert client.get("/sitemaps/invalid-shard.xml").status_code == 404


def test_class_pages_use_display_slugs_and_native_tree_groups(tmp_path: Path) -> None:
    app = create_app(
        ui_dist_dir=_make_dist(tmp_path),
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=_ensure_bundle(tmp_path),
        public_mode=True,
    )
    with TestClient(app) as client:
        listing = client.get("/db/poe1/classes?lang=ko")
        assert listing.status_code == 200
        assert 'href="/db/poe1/classes/ranger?lang=ko">레인저' in listing.text
        assert 'href="/db/poe1/classes/warden?lang=ko">워든' in listing.text
        assert (
            'href="/db/poe1/classes/chaos-bloodline?lang=ko">혼돈 혈맹' in listing.text
        )

        warden = client.get("/db/poe1/classes/warden?lang=ko")
        assert warden.status_code == 200
        assert "<title>워든 (Warden)" in warden.text
        assert "레인저 전직" in warden.text
        assert "겨울의 서약 (Oath of Winter)" in warden.text
        assert '"@type":"DefinedTerm"' in warden.text
        assert client.get("/db/poe1/classes/ranger?lang=ko").text == warden.text

        bloodline = client.get("/db/poe1/classes/chaos-bloodline")
        assert bloodline.status_code == 200
        assert "Chaos Bloodline" in bloodline.text
        assert "Deceitful Servant" in bloodline.text
        assert "Oath of Winter" not in bloodline.text
        for slug in ("raider", "trialmaster", "abyssal-lich", "unknown-class"):
            missing = client.get(f"/db/poe1/classes/{slug}")
            assert missing.status_code == 404
            assert 'content="noindex, follow"' in missing.text


def test_db_ssr_seo_en_and_ko_and_soft_404(tmp_path: Path) -> None:
    dist = _make_dist(tmp_path)
    bundle_dir = _ensure_bundle(tmp_path)
    app = create_app(
        ui_dist_dir=dist,
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=bundle_dir,
        public_mode=True,
    )
    game = "poe2" if has_poe2_checkout() else "poe1"

    with TestClient(app) as client:
        idx = client.get(f"/api/db/{game}/index").json()
        unique_row = next(
            (r for r in idx["items"] if r.get("kind") == "unique" and r.get("nameKo")),
            idx["items"][0],
        )
        gem_row = next(
            (r for r in idx["gems"] if r.get("nameKo")),
            idx["gems"][0],
        )
        sock_row = idx["socketables"][0]

        # 1. 영문(글로벌) & 한국어(국내) 아이템 상세 SSR
        en_page = client.get(f"/db/{game}/items/{unique_row['id']}")
        assert en_page.status_code == 200
        assert '<html lang="en">' in en_page.text
        assert unique_row["name"] in en_page.text
        assert (
            f'href="https://pobagent.com/db/{game}/items/{unique_row["id"]}"'
            in en_page.text
        )
        assert (
            f'href="https://pobagent.com/db/{game}/items/{unique_row["id"]}?lang=ko"'
            in en_page.text
        )
        assert '"@type":"BreadcrumbList"' in en_page.text
        assert f"<h1>{unique_row['name']}" in en_page.text

        ko_page = client.get(f"/db/{game}/items/{unique_row['id']}?lang=ko")
        assert ko_page.status_code == 200
        assert '<html lang="ko">' in ko_page.text
        assert (
            f'<link rel="canonical" href="https://pobagent.com/db/{game}/items/{unique_row["id"]}?lang=ko" />'
            in ko_page.text
        )
        if unique_row.get("nameKo"):
            assert unique_row["nameKo"] in ko_page.text

        # 2. 스킬 젬 & 룬·주얼 상세 SSR
        assert client.get(f"/db/{game}/gems/{gem_row['id']}").status_code == 200
        assert client.get(f"/db/{game}/socketables/{sock_row['id']}").status_code == 200

        # 3. 패시브 숫자 ID 및 버전 프리픽스 정규 URL
        layout_res = client.get(f"/api/db/{game}/tree-layout")
        if layout_res.status_code == 200:
            layout = layout_res.json()
            notable = next(
                n
                for n in layout["nodes"]
                if n.get("name") and n.get("type") in ("Keystone", "Notable")
            )
            p_res = client.get(f"/db/{game}/passives/{notable['id']}?lang=ko")
            assert p_res.status_code == 200
            assert notable["name"] in p_res.text
            ver_res = client.get(
                f"/db/{game}/passives/{layout['treeVersion']}:{notable['id']}"
            )
            assert ver_res.status_code == 200
            assert (
                f'<link rel="canonical" href="https://pobagent.com/db/{game}/passives/{notable["id"]}" />'
                in ver_res.text
            )

        # 4. 목록 페이지(/db, 어픽스, 패치 이력, 가이드)
        for path in (
            "/db",
            f"/db/{game}/items",
            f"/db/{game}/affixes",
            f"/db/{game}/history",
            "/guides",
        ):
            res = client.get(path)
            assert res.status_code == 200
            assert 'hreflang="ko"' in res.text
            assert 'hreflang="x-default"' in res.text

        # 5. 존재하지 않는 항목은 소프트 404 없이 HTTP 404 + noindex
        missing = client.get(f"/db/{game}/items/no-such-item-999999")
        assert missing.status_code == 404
        assert 'content="noindex, follow"' in missing.text


def _ssr_main_text(html: str) -> str:
    match = re.search(r"<main[^>]*>(.*?)</main>", html, re.S)
    assert match is not None
    return " ".join(re.sub(r"<[^>]+>", " ", match.group(1)).split())


def test_passive_soft_404_prevention_and_tree_context(tmp_path: Path) -> None:
    app = create_app(
        ui_dist_dir=_make_dist(tmp_path),
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=_ensure_bundle(tmp_path),
        public_mode=True,
    )
    with TestClient(app) as client:
        # PoE 1 Soft 404 및 한국어 스탯 템플릿 회귀 검증
        poe1_en = client.get("/db/poe1/passives/53757")
        assert poe1_en.status_code == 200
        text_poe1 = _ssr_main_text(poe1_en.text)
        assert len(text_poe1) >= 600
        assert "Sepia Oil" in text_poe1
        assert "Totem Mastery" in poe1_en.text
        assert '"@type":"WebPage"' in poe1_en.text
        assert '"@type":"DefinedTerm"' in poe1_en.text

        poe1_ko = client.get("/db/poe1/passives/6289?lang=ko")
        assert poe1_ko.status_code == 200
        text_poe1_ko = _ssr_main_text(poe1_ko.text)
        assert len(text_poe1_ko) >= 550
        assert "최대 생명력 10% 증가" in text_poe1_ko
        assert 'href="/db/poe1/passives?lang=ko"' in poe1_ko.text

        if has_poe2_checkout():
            for nid, expected in (
                ("6475", "Liquid Paranoia"),
                ("9736", "Diluted Liquid Ire"),
            ):
                res = client.get(f"/db/poe2/passives/{nid}")
                assert res.status_code == 200
                text = _ssr_main_text(res.text)
                assert len(text) >= 600
                assert expected in text
                assert 'href="/db/poe2/passives/' in res.text

            poe2_ko = client.get("/db/poe2/passives/1603?lang=ko")
            assert poe2_ko.status_code == 200
            text_poe2_ko = _ssr_main_text(poe2_ko.text)
            assert len(text_poe2_ko) >= 550
            assert "받은 원소 피해의 15%를 에너지 보호막으로 회생" in text_poe2_ko
            assert 'href="/db/poe2/passives?lang=ko"' in poe2_ko.text


def test_ko_thin_gems_bases_and_socketables_are_rich_and_distinct(
    tmp_path: Path,
) -> None:
    app = create_app(
        ui_dist_dir=_make_dist(tmp_path),
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=_ensure_bundle(tmp_path),
        public_mode=True,
    )
    with TestClient(app) as client:
        # PoE 1 주얼 및 스킬 젬 한국어 상세 보강
        split_ko = client.get("/db/poe1/socketables/jewel--split-personality?lang=ko")
        assert split_ko.status_code == 200
        split_text = _ssr_main_text(split_ko.text)
        assert len(split_text) >= 550
        assert "정확도 +40" in split_text
        assert "주얼 슬롯의 효과가 해당 슬롯과 직업의 시작 지점 사이에 할당된 패시브" in split_text
        assert 'href="/db/poe1/socketables?lang=ko"' in split_ko.text

        mark_ko = client.get("/db/poe1/gems/assassins-mark?lang=ko")
        assert mark_ko.status_code == 200
        mark_text = _ssr_main_text(mark_ko.text)
        assert len(mark_text) >= 600
        assert "치명타 확률 +1.5%" in mark_text
        assert "퀄리티 보너스" in mark_text
        assert 'href="/db/poe1/gems?lang=ko"' in mark_ko.text

        if has_poe2_checkout():
            citadel_ko = client.get("/db/poe2/gems/ahns-citadel?lang=ko")
            assert citadel_ko.status_code == 200
            citadel_text = _ssr_main_text(citadel_ko.text)
            assert len(citadel_text) >= 600
            assert "보조 대상 스킬로 생성되는 벽이 대신 균열을 따라 생성됨" in citadel_text
            assert 'href="/db/poe2/gems?lang=ko"' in citadel_ko.text

            focus_ko = client.get("/db/poe2/items/base--whorl-focus?lang=ko")
            assert focus_ko.status_code == 200
            focus_text = _ssr_main_text(focus_ko.text)
            assert len(focus_text) >= 550
            assert "에너지 보호막" in focus_text
            assert "요구 조건" in focus_text
            assert "최대 룬 슬롯" in focus_text
            assert 'href="/db/poe2/items?lang=ko"' in focus_ko.text

            mask_ko = client.get("/db/poe2/items/base--avian-mask?lang=ko")
            assert mask_ko.status_code == 200
            mask_text = _ssr_main_text(mask_ko.text)
            assert len(mask_text) >= 550
            assert "회피" in mask_text
            assert "에너지 보호막" in mask_text

            adept_ko = client.get("/db/poe2/socketables/rune--adept-rune?lang=ko")
            assert adept_ko.status_code == 200
            adept_text = _ssr_main_text(adept_ko.text)
            assert "결속: 생명력 최대치 +20" in adept_text

            # 미지원 ?lang=ja 어픽스 페이지는 영문 정규 URL을 유지해야 한다.
            affixes_ja = client.get("/db/poe2/affixes?lang=ja")
            assert affixes_ja.status_code == 200
            assert (
                '<link rel="canonical" href="https://pobagent.com/db/poe2/affixes" />'
                in affixes_ja.text
            )
            assert "?lang=ja" not in affixes_ja.text


def test_guides_sitemap_emits_single_canonical_url(tmp_path: Path) -> None:
    guides = GuidesStore(tmp_path / "guides")
    record = guides.create_guide(
        author_user_id="author",
        game="poe2",
        source_session_id=None,
        document=empty_guide_document(title="Canonical Guide"),
        stage_xml={},
    )
    guides.publish(record.guide_id, visibility="public", check=lambda _: None)

    seo = DbSeoService(DbStore(_ensure_bundle(tmp_path)), guides_store=guides)
    shard = seo.render_sitemap_shard("guides")
    assert shard is not None
    xml = shard[0].decode("utf-8")
    locs = [
        el.text
        for el in ET.fromstring(xml).findall(
            ".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
        )
        if el.text
    ]
    assert locs == [f"https://pobagent.com/g/{record.guide_id}"]
    assert "?lang=ko" not in xml
    assert "?lang=ja" not in xml


def test_war_guides_and_home_rich_ssr(tmp_path: Path) -> None:
    dist = _make_dist(tmp_path)
    index_html = dist / "index.html"
    guides = GuidesStore(tmp_path / "guides")
    doc = empty_guide_document(title="Lightning Arrow Deadeye")
    doc["subtitle"] = "Fast map blaster"
    doc["className"] = "Ranger"
    doc["ascendancy"] = "Deadeye"
    doc["mainSkill"] = "Lightning Arrow"
    doc["patchVersion"] = "0.5"
    doc["tags"] = ["league-starter", "bow"]
    doc["keyStats"] = {"dps": 250000, "ehp": 42000, "life": 3100}
    record = guides.create_guide(
        author_user_id="author",
        game="poe2",
        source_session_id=None,
        document=doc,
        stage_xml={},
    )
    guides.publish(record.guide_id, visibility="public", check=lambda _: None)

    war_summary = {
        "meta": {
            "lastUpdate": "2026-12-17T08:00:00Z",
            "totalCastles": 80,
            "capturedCastles": 72,
            "frontlineCount": 24,
            "underAttackCount": 3,
        },
        "factions": {"Ezomyte": 28, "Maraketh": 24, "Karui": 20, "Neutral": 8},
        "lords": [
            {
                "rank": 1,
                "account": "LordAlpha#1234",
                "primaryFaction": "Ezomyte",
                "castleCount": 9,
                "totalCommanders": 42,
            }
        ],
        "fortresses": [
            {
                "rank": 1,
                "index": 12,
                "faction": "Maraketh",
                "account": "FortBeta#5678",
                "commanders": 55,
                "underAttack": True,
            }
        ],
    }

    seo = DbSeoService(
        DbStore(_ensure_bundle(tmp_path)),
        guides_store=guides,
        war_summary_fn=lambda: war_summary,
    )

    # 1. /war EN, KO, JA fallback + 실시간 캐시 요약 + FAQPage JSON-LD
    war_en = seo.render_page(index_html, "/war", "en")
    assert war_en is not None and war_en.status_code == 200
    war_en_html = war_en.body.decode("utf-8")
    war_en_text = _ssr_main_text(war_en_html)
    assert len(war_en_text) >= 900
    assert "Ezomyte" in war_en_text and "Maraketh" in war_en_text and "Karui" in war_en_text
    assert "LordAlpha#1234" in war_en_text and "FortBeta#5678" in war_en_text
    assert '"@type":"FAQPage"' in war_en_html
    assert 'href="/guides"' in war_en_html

    war_ko = seo.render_page(index_html, "/war", "ko")
    assert war_ko is not None and war_ko.status_code == 200
    war_ko_html = war_ko.body.decode("utf-8")
    war_ko_text = _ssr_main_text(war_ko_html)
    assert len(war_ko_text) >= 800
    assert "에조마이트" in war_ko_text and "마라케스" in war_ko_text and "카루이" in war_ko_text
    assert "LordAlpha#1234" in war_ko_text
    assert 'href="/db/poe2/items?lang=ko"' in war_ko_html

    war_ja = seo.render_page(index_html, "/war", "ja")
    assert war_ja is not None and war_ja.status_code == 200
    war_ja_html = war_ja.body.decode("utf-8")
    assert '<link rel="canonical" href="https://pobagent.com/war" />' in war_ja_html
    assert "?lang=ja" not in war_ja_html

    # 2. /guides 디렉터리 메타데이터 + ItemList JSON-LD
    guides_res = seo.render_page(index_html, "/guides", "ko")
    assert guides_res is not None and guides_res.status_code == 200
    guides_html = guides_res.body.decode("utf-8")
    guides_text = _ssr_main_text(guides_html)
    assert "Lightning Arrow Deadeye" in guides_text
    assert "Deadeye" in guides_text and "Lightning Arrow" in guides_text
    assert "Fast map blaster" in guides_text
    assert "league-starter" in guides_text
    assert '"@type":"ItemList"' in guides_html
    assert f'href="/g/{record.guide_id}"' in guides_html

    # 3. / 홈 시맨틱 내부 링크
    for lang, war_href in (("en", "/war"), ("ko", "/war?lang=ko")):
        home = seo.render_home_page(index_html, lang)
        home_html = home.body.decode("utf-8")
        home_text = _ssr_main_text(home_html)
        assert len(home_text) >= 250
        assert 'href="/guides"' in home_html
        assert f'href="{war_href}"' in home_html
        assert 'href="/db' in home_html

    # 4. server.py create_app이 war_service._current 메모리 캐시를 DbSeoService에 연결하는지 검증
    app = create_app(
        ui_dist_dir=dist,
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=tmp_path / "empty_db",
        enable_war_poller=False,
        public_mode=True,
    )
    app.state.war_service._current = war_summary
    with TestClient(app) as client:
        res = client.get("/war?lang=ko")
        assert res.status_code == 200
        assert "LordAlpha#1234" in res.text
