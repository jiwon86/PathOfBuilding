"""PoE 1 · PoE 2 정적 도감(DB)의 해외(ENG)·국내(KOR) SSR SEO 및 분할 사이트맵 검증."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from starlette.testclient import TestClient

from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.build_db_bundle import build_bundles
from pob_ai.web.db_store import LOCAL_DB_BUNDLE_DIR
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
