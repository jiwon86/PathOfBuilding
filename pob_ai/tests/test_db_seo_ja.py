"""PoE 2 DB 일본어 SEO의 공개 범위와 실제 번역·사이트맵 일치 여부."""

from __future__ import annotations

from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from pob_ai.games import GameId
from pob_ai.web.build_db_bundle import _write_gzip_artifact
from pob_ai.web.db_seo import DbSeoService
from pob_ai.web.db_store import SCHEMA_VERSION, DbStore
from pob_ai.web.guides_store import GuidesStore, empty_guide_document
from pob_ai.web.i18n_bundle import (
    DEFAULT_BUNDLE_DIR,
    BundleKind,
    DictionaryPayload,
    I18nBundle,
)

from .test_db_seo import _ensure_bundle
from .test_i18n_bundle import _write_ja

_INDEX = Path(__file__).resolve().parents[1] / "web" / "ui" / "index.html"
_ORIGIN = "https://pobagent.com"
_CATEGORIES = ("items", "gems", "passives", "socketables")
_LOCALES = {"en", "ko", "ja"}


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> DbStore:
    store = DbStore(_ensure_bundle(tmp_path_factory.mktemp("seo")))
    if not store.has_game("poe2"):
        pytest.skip("PoE 2 DB bundle or PathOfBuilding-PoE2 checkout required")
    return store


@pytest.fixture(scope="module")
def bundle() -> I18nBundle:
    return I18nBundle(DEFAULT_BUNDLE_DIR)


@pytest.fixture(scope="module")
def japanese(bundle: I18nBundle) -> dict[str, Any]:
    return json.loads(bundle.body("poe2", "ja"))


@pytest.fixture(scope="module")
def seo(db: DbStore, bundle: I18nBundle) -> DbSeoService:
    return DbSeoService(db, i18n_bundle=bundle, seo_locales=_LOCALES)


def _render(seo: DbSeoService, path: str, raw: str, status: int = 200) -> str:
    lang = seo.resolve_lang(raw)
    page = (
        seo.render_home_page(_INDEX, lang)
        if path == "/"
        else seo.render_page(_INDEX, path, lang)
    )
    assert page is not None and page.status_code == status
    return bytes(page.body).decode()


def _alternates(url: str) -> dict[str, str]:
    return {"en": url, "ko": url + "?lang=ko", "ja": url + "?lang=ja", "x-default": url}


def _japanese_urls(seo: DbSeoService, shard: str) -> set[str]:
    """일본어 대체 링크가 있는 모든 URL에서 상호 참조를 확인한다."""
    result = seo.render_sitemap_shard(shard)
    assert result is not None
    entries = {
        entry.findtext("{*}loc"): {
            link.attrib["hreflang"]: link.attrib["href"]
            for link in entry.findall("{http://www.w3.org/1999/xhtml}link")
        }
        for entry in ET.fromstring(result[0])
    }
    urls = set()
    for loc, links in entries.items():
        assert loc
        if "ja" in links or loc.endswith("?lang=ja"):
            url = loc.partition("?")[0]
            expected = _alternates(url)
            assert links == expected
            assert all(entries.get(target) == expected for target in expected.values())
            urls.add(url)
    return urls


def test_japanese_seo_respects_locale_opt_in_and_default_stage1_beta(
    db: DbStore, seo: DbSeoService
) -> None:
    class NoJapaneseReads(I18nBundle):
        def dictionary(self, game: GameId, kind: BundleKind) -> DictionaryPayload:
            assert kind != "ja"
            return super().dictionary(game, kind)

    guarded = NoJapaneseReads(DEFAULT_BUNDLE_DIR)
    # 1) seo_locales에서 ja를 명시 비활성화하면 일본어 사전 접근 및 URL 발행이 0건이어야 한다.
    disabled = DbSeoService(db, i18n_bundle=guarded, seo_locales={"en", "ko"})
    assert disabled.resolve_lang("ja") == "en"
    assert seo.resolve_lang(" JA ") == "ja"
    for service in (disabled, seo):
        assert service.resolve_lang(" KO ") == "ko"
        assert service.resolve_lang("unknown") == "en"
    page = _render(disabled, "/db/poe2/items", "ja")
    assert "?lang=ja" not in page and "ja_JP" not in page
    assert not _japanese_urls(disabled, "core")
    assert not _japanese_urls(disabled, "poe2-items")

    # 2) Stage 1 Beta 기본 레지스트리(ja.seo=True)에서는 기본 DbSeoService가 PoE 2 한정 일본어 SEO를 활성화한다.
    default_live = DbSeoService(db, i18n_bundle=I18nBundle(DEFAULT_BUNDLE_DIR))
    assert default_live.resolve_lang("ja") == "ja"
    assert f"{_ORIGIN}/db/poe2/items" in _japanese_urls(default_live, "core")
    assert _japanese_urls(default_live, "poe2-items")

    # 3) PoE 1에는 일본어를 켜도 사전 접근이나 사이트맵 변경이 없다.
    enabled = DbSeoService(db, i18n_bundle=guarded, seo_locales=_LOCALES)
    for category in _CATEGORIES:
        shard = f"poe1-{category}"
        assert enabled.render_sitemap_shard(shard) == disabled.render_sitemap_shard(
            shard
        )
    assert _render(enabled, "/db/poe1/passives", "ja") == _render(
        disabled, "/db/poe1/passives", "en"
    )


def _html_lang(document: str) -> str | None:
    class RootLanguage(HTMLParser):
        lang: str | None = None

        def handle_starttag(
            self, tag: str, attrs: list[tuple[str, str | None]]
        ) -> None:
            if tag == "html":
                self.lang = dict(attrs).get("lang")

    parser = RootLanguage()
    parser.feed(document)
    parser.close()
    return parser.lang


def test_server_spa_route_wires_db_seo_resolve_lang_for_japanese(
    db: DbStore, tmp_path: Path
) -> None:
    """실제 Starlette spa_index 라우트가 ?lang=ja를 db_seo.resolve_lang으로 전달해 SSR한다."""
    from starlette.testclient import TestClient

    from pob_ai.web.server import create_app

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        _INDEX.read_text(encoding="utf-8"), encoding="utf-8"
    )
    app = create_app(
        public_mode=True,
        ui_dist_dir=dist,
        session_store_dir=tmp_path / "sessions",
        db_bundle_dir=db.bundle_dir,
        i18n_bundle_dir=DEFAULT_BUNDLE_DIR,
    )
    with TestClient(app) as client:
        res_list = client.get("/db/poe2/items?lang=ja")
        assert res_list.status_code == 200
        assert _html_lang(res_list.text) == "ja"
        assert (
            'rel="canonical" href="https://pobagent.com/db/poe2/items?lang=ja"'
            in res_list.text
        )
        assert 'property="og:locale" content="ja_JP"' in res_list.text

        res_item = client.get("/db/poe2/items/base--ruby-ring?lang=ja")
        assert res_item.status_code == 200
        assert "ルビーの指輪" in res_item.text
        assert (
            'rel="canonical" href="https://pobagent.com/db/poe2/items/base--ruby-ring?lang=ja"'
            in res_item.text
        )

        # PoE 1 / 홈 / 가이드는 ?lang=ja 요청이어도 영문 정규 URL을 유지한다.
        res_poe1 = client.get("/db/poe1/items?lang=ja")
        assert res_poe1.status_code == 200
        assert (
            'rel="canonical" href="https://pobagent.com/db/poe1/items"' in res_poe1.text
        )
        assert "?lang=ja" not in res_poe1.text

        res_core = client.get("/sitemaps/core.xml")
        assert res_core.status_code == 200
        assert "https://pobagent.com/db/poe2/items?lang=ja" in res_core.text
        assert 'hreflang="ja"' in res_core.text


def _localized_body(seo: DbSeoService, path: str, kind: str) -> str:
    links = _alternates(_ORIGIN + path)
    pages = {lang: _render(seo, path, lang).partition("</head>") for lang in _LOCALES}
    for lang, (head, _, body) in pages.items():
        assert _html_lang(head) == lang
        assert f'<link rel="canonical" href="{links[lang]}"' in head
        assert f'property="og:url" content="{links[lang]}"' in head
        for code, url in links.items():
            assert f'rel="alternate" hreflang="{code}" href="{url}"' in head
        assert f'href="{path}?lang=ja"' in body
    head, _, body = pages["ja"]
    assert 'property="og:locale" content="ja_JP"' in head
    scripts = re.findall(r'<script type="application/ld\+json">(.*?)</script>', head)
    data = {item["@type"]: item for item in map(json.loads, scripts)}
    page = data[kind]
    assert page["url"] == links["ja"] and page["inLanguage"] == "ja"
    assert re.search("[ぁ-んァ-ン一-龥]", page["description"])
    assert f'name="description" content="{escape(page["description"])}"' in head
    assert f"<title>{escape(page['name'])}" in head
    assert f"<h1>{escape(page['name'])}" in body
    crumbs = data["BreadcrumbList"]["itemListElement"]
    assert [item["item"] for item in crumbs[:2]] == [_ORIGIN + "/", _ORIGIN + "/db"]
    assert crumbs[-1]["item"] == links["ja"]
    return body


@pytest.mark.parametrize("category", _CATEGORIES)
def test_translated_lists_details_and_shards(
    db: DbStore, japanese: dict[str, Any], seo: DbSeoService, category: str
) -> None:
    path = f"/db/poe2/{category}"
    urls = _japanese_urls(seo, f"poe2-{category}")
    if category == "passives":
        tree = db.get_tree_layout_data("poe2")
        assert tree is not None
        tree_version, layout = tree
        rows = [
            node
            for node in layout["nodes"]
            if node["type"] in {"Keystone", "Notable", "Mastery", "AscendancyNotable"}
        ]
        assert urls <= {_ORIGIN + path + "/" + str(row["id"]) for row in rows}
        names = japanese["nodeNames"]
        row = next(
            r
            for r in rows
            if r["name"] in names
            and r.get("stats")
            and r["stats"][0] in japanese["exactStats"]
        )
    else:
        rows = json.loads(db.get_index_blob("poe2").raw)[category]
        names = japanese["gems" if category == "gems" else "items"]
        # 같은 영문 이름이 다른 사전에만 있거나 치환 토큰이 남은 항목은 제외한다.
        expected = {
            f"{_ORIGIN}{path}/{r['id']}"
            for r in rows
            if (label := names.get(r["name"]))
            and label != r["name"]
            and "{" not in label
        }
        if category == "items":
            expected.update(
                f"{_ORIGIN}{path}/{r['id']}"
                for r in rows
                if r["kind"] == "base"
                and r["name"] not in names
                and r["baseName"] in names
                and r["name"].startswith(r["baseName"] + " (")
                and r["name"].endswith(")")
            )
        assert urls == expected
        row = next(r for r in rows if r["name"] in names)
    name = escape(names[row["name"]])
    detail = f"{path}/{row['id']}"
    assert _ORIGIN + detail in urls
    listing = _localized_body(seo, path, "CollectionPage")
    assert f'href="{detail}?lang=ja">{name}' in listing
    body = _localized_body(seo, detail, "DefinedTerm")
    assert f"<h1>{name}" in body
    assert f'href="{path}?lang=ja"' in body
    if category == "passives":
        assert escape(japanese["exactStats"][row["stats"][0]]) in body
        versioned = f"{path}/{tree_version}:{row['id']}"
        assert _render(seo, versioned, "ja") == _render(seo, detail, "ja")


@pytest.mark.parametrize(
    ("game", "category", "item_id", "kind", "name"),
    [
        ("poe2", "items", "morior-invictus", "unique", "Morior Invictus"),
        ("poe1", "socketables", "jewel--watchers-eye", "jewel", "Watcher's Eye"),
    ],
)
def test_unique_mod_pool_summary_uses_active_examples_in_each_language(
    tmp_path: Path,
    bundle: I18nBundle,
    game: GameId,
    category: str,
    item_id: str,
    kind: str,
    name: str,
) -> None:
    directory = tmp_path / game
    row = {
        "id": item_id,
        "name": name,
        "kind": kind,
        "modPoolCount": 4,
    }
    detail = {
        "item": {"variants": ["Spirit (Pre 0.2.0)", "Spirit"]},
        "modPools": [
            {"options": [{"label": "Legacy Spirit", "legacy": True}]},
            {
                "options": [
                    {"label": "Spirit", "labelKo": "정신력", "labelJa": "スピリット"},
                    {"label": "Life & Mana"},
                    {
                        "label": "Movement Speed",
                        "lines": ["3% increased Movement Speed"],
                    },
                    {"label": "Fourth option"},
                ]
            },
        ],
    }
    manifest = {
        "game": game,
        "schemaVersion": SCHEMA_VERSION,
        "treeVersion": bundle.dictionary(game, "ko").tree_version,
        "files": {
            "index": _write_gzip_artifact(
                directory / "index.json.gz", {"game": game, category: [row]}
            ),
            category: _write_gzip_artifact(
                directory / f"{category}.json.gz", {item_id: detail}
            ),
        },
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    service = DbSeoService(DbStore(tmp_path), i18n_bundle=bundle, seo_locales=_LOCALES)
    for lang, label, count, example, stat in (
        ("ko", "부여 가능한 옵션", "4종", "정신력", "이동 속도 3% 증가"),
        ("en", "Possible modifiers", "4", "Spirit", "Movement Speed"),
        ("ja", "付与可能なモッド", "4種類", "スピリット", "移動スピードが3%増加する"),
    ):
        if lang == "ja" and game == "poe1":
            continue
        page = _render(service, f"/db/{game}/{category}/{item_id}", lang)
        assert f"<dt>{label}</dt><dd>{count}</dd>" in page
        assert f"<li>{example}</li>" in page
        assert f"<li>{stat}</li>" in page
        assert "<li>Life &amp; Mana</li>" in page
        assert "Fourth option" not in page
        assert "Legacy Spirit" not in page and "Pre 0.2.0" not in page


def test_japanese_stat_templates_on_db_details(
    db: DbStore, seo: DbSeoService, japanese: dict[str, Any]
) -> None:
    ring = "/db/poe2/items/base--ruby-ring"
    assert "<li>火耐性 +(20-30)%</li>" in _render(seo, ring, "ja")
    assert "<li>+(20-30)% to Fire Resistance</li>" in _render(seo, ring, "en")
    rune = _render(seo, "/db/poe2/socketables/rune--adept-rune", "ja")
    assert "<li>[caster] 器用さ +9</li>" in rune
    assert "[armour] 器用さ +9 / Bonded: +20 to maximum Life" in rune

    tree = db.get_tree_layout_data("poe2")
    assert tree is not None
    node = next(
        r
        for r in tree[1]["nodes"]
        if r["name"] in japanese["nodeNames"]
        and "3% increased Movement Speed" in r.get("stats", [])
    )
    passive = _render(seo, f"/db/poe2/passives/{node['id']}", "ja")
    assert "<li>移動スピードが3%増加する</li>" in passive


def test_japanese_stat_templates_preserve_exact_and_uncertain_lines(
    db: DbStore, tmp_path: Path
) -> None:
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    _write_ja(
        directory,
        items={"Abyssus": "アビサス"},
        exactStats={"(200-300)% increased Armour": "アーマー増加 (200-300)%"},
        statTemplates=[
            {"en": "#% increased Armour", "text": "アーマー +#%"},
            {"en": "#% increased Critical Hit Chance", "text": "クリティカル率 {1}%"},
            {"en": "+# to all Attributes", "text": "全能力 +#"},
            {"en": "+# to all Attributes", "text": "全属性 +#"},
            {
                "en": "Every Rage also grants # to # Added Physical Damage to Melee Attacks",
                "text": "憤怒ごとの近接追加物理ダメージの最大値 {1}、最小値 {0}",
            },
        ],
    )
    service = DbSeoService(db, i18n_bundle=I18nBundle(directory), seo_locales=_LOCALES)
    page = _render(service, "/db/poe2/items/abyssus", "ja")
    assert "<li>アーマー増加 (200-300)%</li>" in page
    assert "<li>(30-40)% increased Critical Hit Chance</li>" in page
    assert "<li>+(10-20) to all Attributes</li>" in page
    assert "<li>憤怒ごとの近接追加物理ダメージの最大値 3、最小値 1</li>" in page


def test_only_base_variants_inherit_a_translated_base_name(
    db: DbStore, tmp_path: Path
) -> None:
    rows = json.loads(db.get_index_blob("poe2").raw)["items"]
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    _write_ja(
        directory,
        items={
            "Golden Bracers": "黄金のブレーサー",
            "Golden Bracers (Level 1)": "レベル一の腕当て",
            "Prospero's Coin": "プロスペロのコイン",
            "Ascetic Garb": "衣 {0}",
            "Full Plate": "フルプレート",
        },
    )
    service = DbSeoService(db, i18n_bundle=I18nBundle(directory), seo_locales=_LOCALES)
    urls = _japanese_urls(service, "poe2-items")
    for name, label in (
        (
            "Golden Bracers (+(20-30) to maximum Life)",
            "黄金のブレーサー (+(20-30) to maximum Life)",
        ),
        ("Golden Bracers (Level 1)", "レベル一の腕当て"),
        ("Prospero's Coin (#1)", "プロスペロのコイン (#1)"),
        ("Ascetic Garb (Level 45)", None),
        ("Kingsguard", None),
    ):
        row = next(r for r in rows if r["name"] == name)
        path = f"/db/poe2/items/{row['id']}"
        assert (_ORIGIN + path in urls) == (label is not None)
        if label:
            assert f"<h1>{label} (" in _localized_body(service, path, "DefinedTerm")
        else:
            assert _render(service, path, "ja") == _render(service, path, "en")


def test_class_sitemap_and_abyssal_lich_notables(seo: DbSeoService) -> None:
    path = "/db/poe2/classes"
    urls = _japanese_urls(seo, "poe2-classes")
    assert f"{_ORIGIN}{path}/abyssal-lich" in urls
    assert f"{_ORIGIN}{path}/smith-of-kitava" in urls
    assert f"{_ORIGIN}{path}/witch" not in urls
    listing = _localized_body(seo, path, "CollectionPage")
    assert 'href="/db/poe2/classes/abyssal-lich?lang=ja">アビサルリッチ' in listing
    assert 'href="/db/poe2/classes/witch?lang=ja">ウィッチ' in listing

    abyssal = _localized_body(seo, f"{path}/abyssal-lich", "DefinedTerm")
    assert "ウィッチ" in abyssal
    assert "クーラマクの世話人 (Steward of Kulemak)" in abyssal
    assert "Price of Power" not in abyssal
    lich = _render(seo, f"{path}/lich", "ko")
    assert "권능의 대가 (Price of Power)" in lich
    assert "Steward of Kulemak" not in lich
    assert _render(seo, f"{path}/witch", "ja") == _render(
        seo, f"{path}/infernalist", "ja"
    )


def test_japanese_scope_and_missing_pages(seo: DbSeoService) -> None:
    assert _japanese_urls(seo, "core") == {
        f"{_ORIGIN}/db/poe2/{category}" for category in (*_CATEGORIES, "classes")
    }
    assert not _japanese_urls(seo, "poe1-items")
    for path in (
        "/",
        "/guides",
        "/db",
        "/db/poe2",
        "/db/poe1/items",
        "/db/poe2/affixes",
        "/db/poe2/history",
    ):
        page = _render(seo, path, "ja")
        assert page == _render(seo, path, "en")
        assert "?lang=ja" not in page and "ja_JP" not in page
    for path in (
        "/db/poe2/unknown",
        "/db/poe2/items/no-such-item",
        "/db/poe2/classes/chaos-bloodline",
        "/db/poe2/passives/0_0:1",
    ):
        missing = _render(seo, path, "ja", 404)
        assert 'content="noindex, follow"' in missing
        assert 'rel="canonical"' not in missing and "?lang=ja" not in missing


def test_guides_keep_their_existing_locales(db: DbStore, tmp_path: Path) -> None:
    store = GuidesStore(tmp_path)
    record = store.create_guide(
        author_user_id="author",
        game="poe2",
        source_session_id=None,
        document=empty_guide_document(title="Test guide"),
        stage_xml={},
    )
    store.publish(record.guide_id, visibility="public", check=lambda _: None)
    service = DbSeoService(db, guides_store=store, seo_locales=_LOCALES)
    path = f"/g/{record.guide_id}"
    listing = _render(service, "/guides", "ja")
    assert f'href="{path}"' in listing and "?lang=ja" not in listing
    # 가이드 상세 렌더는 GuidesApi 소유다.
    assert service.render_page(_INDEX, path, "ja") is None
    assert not _japanese_urls(service, "guides")


def test_missing_unchanged_and_unexpanded_names_are_not_indexed(
    db: DbStore, japanese: dict[str, Any], tmp_path: Path
) -> None:
    rows = json.loads(db.get_index_blob("poe2").raw)["items"]
    names = japanese["items"]
    valid, unchanged, template, missing = list(
        dict.fromkeys(r["name"] for r in rows if r["name"] in names)
    )[:4]
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    _write_ja(
        directory,
        items={valid: names[valid], unchanged: unchanged, template: "装備 {0}"},
    )
    service = DbSeoService(db, i18n_bundle=I18nBundle(directory), seo_locales=_LOCALES)
    assert _japanese_urls(service, "poe2-items") == {
        f"{_ORIGIN}/db/poe2/items/{r['id']}" for r in rows if r["name"] == valid
    }
    for name in (unchanged, template, missing):
        item_id = next(r["id"] for r in rows if r["name"] == name)
        path = f"/db/poe2/items/{item_id}"
        page = _render(service, path, "ja")
        assert page == _render(service, path, "en")
        assert f'rel="canonical" href="{_ORIGIN}{path}"' in page
        assert "?lang=ja" not in page and "ja_JP" not in page


def test_stale_dictionary_disables_japanese_urls(db: DbStore, tmp_path: Path) -> None:
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    _write_ja(directory, treeVersion="0_1")
    service = DbSeoService(db, i18n_bundle=I18nBundle(directory), seo_locales=_LOCALES)
    assert not _japanese_urls(service, "core")
    assert _render(service, "/db/poe2/items", "ja") == _render(
        service, "/db/poe2/items", "en"
    )
