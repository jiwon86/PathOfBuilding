"""Shipped dictionaries work without game installations or upstream services."""

from __future__ import annotations

import gzip
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, NoReturn

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import default_poe2_repo_root
from pob_ai.web import create_app, keywords, localization
from pob_ai.web.i18n_bundle import (
    DEFAULT_BUNDLE_DIR,
    I18nBundle,
    I18nBundleError,
    StaleDictionaryError,
    load_clipboard_dictionary,
    load_locale_bundle,
)
from pob_ai.web.localization_io import publish_snapshot


def _unavailable(*args: Any, **kwargs: Any) -> NoReturn:
    raise AssertionError(
        "static endpoints must not start engines or touch live sources"
    )


def test_bundled_endpoints_have_stable_game_specific_offline_payloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(localization, "discover_local_inputs", _unavailable)
    monkeypatch.setattr(keywords, "discover_local_inputs", _unavailable)
    monkeypatch.setattr(localization.LocalizationCatalog, "get", _unavailable)
    monkeypatch.setattr(keywords.KeywordCatalog, "get", _unavailable)
    manifest = json.loads((DEFAULT_BUNDLE_DIR / "manifest.json").read_bytes())
    with TestClient(
        create_app(
            engine_factory=_unavailable,
            i18n_bundle_dir=DEFAULT_BUNDLE_DIR,
        )
    ) as client:
        for game in ("poe1", "poe2"):
            game_record = manifest["games"][game]
            paths = {
                "ko": f"/api/i18n/{game}/ko",
                "keywords": f"/api/games/{game}/keywords",
                "config-i18n": f"/api/games/{game}/config-i18n",
            }
            for kind, path in paths.items():
                entry = game_record["dictionaries"][kind]
                response = client.get(path)
                assert response.status_code == 200
                assert response.headers["content-type"] == "application/json"
                assert hashlib.sha256(response.content).hexdigest() == entry["sha256"]
                payload = response.json()
                assert (payload["game"], payload["treeVersion"]) == (
                    game,
                    game_record["treeVersion"],
                )
                assert payload["sources"] == entry["sources"]
                assert payload["unavailableSources"] == entry["unavailableSources"]
                refreshed = client.get(path, params={"refresh": "1"})
                assert refreshed.content == response.content
                fingerprint = entry.get("fingerprint", entry["sha256"])
                assert (
                    refreshed.headers["etag"]
                    == response.headers["etag"]
                    == f'"{fingerprint}"'
                )
                if kind == "ko":
                    assert len(payload["gems"]) == entry["coverage"]["gems"] > 0
                    if game == "poe1":
                        assert payload["nodeNames"]["Nine Lives"] == "아홉 목숨"
                    else:
                        assert (
                            payload["nodeNames"]["Invoker"]
                            == payload["classes"]["Invoker"]
                        )
                        assert payload["gems"]["Moonbeams"] == "달의 광선"
                        assert payload["gems"]["Toxic Pustules"] == "맹독성 농포"
                elif kind == "keywords":
                    assert len(payload["keywords"]) == entry["coverage"]["keywords"]
                    assert bool(payload["keywords"]) is (game == "poe2")
                else:
                    assert payload["fingerprint"] == fingerprint
                    assert (
                        len(payload["subSections"])
                        == entry["coverage"]["subSectionsKo"]
                        > 0
                    )
                    if game == "poe2":
                        options = payload["options"].values()
                        labels = sum(bool(o.get("label")) for o in options)
                        tooltips = sum(bool(o.get("tooltip")) for o in options)
                        assert labels == entry["coverage"]["labels"]
                        assert tooltips == entry["coverage"]["staticTooltips"]


def test_bundle_rejects_a_mismatched_dictionary(tmp_path: Path) -> None:
    copied = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    (copied / "poe2-keywords.json.gz").write_bytes(gzip.compress(b"{}"))
    with pytest.raises(I18nBundleError, match="poe2-keywords"):
        create_app(i18n_bundle_dir=copied)


def test_shipped_japanese_dictionary_works_with_live_korean_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(localization.LocalizationCatalog, "get", _unavailable)
    with TestClient(create_app(engine_factory=_unavailable)) as client:
        response = client.get("/api/i18n/poe2/ja?refresh=1")
        response.raise_for_status()
        data = response.json()
        assert (data["game"], data["lang"]) == ("poe2", "ja")
        assert data["sources"] == ["ggg-cdn"]
        assert data["items"] and data["gems"] and data["nodesById"]
        assert data["statTemplates"] and all(
            "text" in row and "ko" not in row for row in data["statTemplates"]
        )
        assert response.content == gzip.decompress(
            (DEFAULT_BUNDLE_DIR / "poe2-ja.json.gz").read_bytes()
        )
        assert not data.keys() & {"clipboard", "baseCandidates", "affixNames"}
        assert client.get("/api/i18n/poe2/ja-clipboard").status_code == 404


def test_shipped_clipboard_preserves_pob_identities_and_real_affixes() -> None:
    bundle = I18nBundle(DEFAULT_BUNDLE_DIR)
    clip = bundle.clipboard_dictionary("poe2", "ja")
    assert clip == load_clipboard_dictionary("poe2", "ja")
    assert clip["localeSha256"] == bundle.fingerprint("poe2", "ja")
    assert {
        (row["en"], row["levelReq"])
        for row in clip["baseCandidates"]
        if row["ja"] == "禁欲の衣"
    } == {("Ascetic Garb", 45), ("Austere Garb", 80)}
    assert {
        row["levelReq"] for row in clip["baseCandidates"] if row["en"] == "Ascetic Garb"
    } == {45, 51}
    assert any(
        row["en"] == "Gloves" and row["ja"] == "手袋" for row in clip["itemClasses"]
    )
    assert {"en": "The Everlasting Gaze", "ja": "不朽の眼差し"} in clip["uniques"]
    assert not any(row["en"] == "Ruby Ring" for row in clip["uniques"])
    mods = {r["id"]: (r["en"], r["ja"], r["type"]) for r in clip["affixNames"]}
    assert mods["IncreasedLife3"] == ("Sanguine", "血色良い", "Prefix")
    assert mods["FireResist4"] == ("of the Kiln", "窯の", "Suffix")
    with pytest.raises(I18nBundleError, match="Missing clipboard"):
        bundle.clipboard_dictionary("poe1", "ja")


def test_clipboard_requires_the_matching_public_release_and_tree(
    tmp_path: Path,
) -> None:
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    path = directory / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["games"]["poe2"]["treeVersion"] = "0_1"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StaleDictionaryError):
        load_clipboard_dictionary("poe2", "ja", directory=directory)
    sidecar = directory / "manifest-ja.json"
    manifest = json.loads(sidecar.read_bytes())
    files = manifest["games"]["poe2"]["dictionaries"]
    files["ja-clipboard"]["indexSha256"] = "0" * 64
    sidecar.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(I18nBundleError, match="Invalid clipboard"):
        load_locale_bundle(directory, "ja")


def _write_ja(directory: Path, **fields: Any) -> bytes:
    tree = json.loads((directory / "manifest.json").read_bytes())["games"]["poe2"][
        "treeVersion"
    ]
    data = {
        "game": "poe2",
        "lang": "ja",
        "treeVersion": tree,
        "sources": ["ggg-cdn"],
        "unavailableSources": [],
        "updatedAt": 1,
        "nodesById": {"1": {"en": "Life", "name": "ライフ"}},
        "nodeNames": {"Life": "ライフ"},
        "classes": {"Witch": "ウィッチ"},
        "gems": {"Arc": "アーク"},
        "items": {"Ruby Ring": "ルビーの指輪"},
        "exactStats": {"Life": "ライフ"},
        "statTemplates": [{"en": "+# to Life", "text": "ライフ +#"}],
        **fields,
    }
    raw = json.dumps(data, ensure_ascii=False).encode()
    (directory / "poe2-ja.json.gz").write_bytes(gzip.compress(raw, mtime=0))
    entry = {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "sources": data["sources"],
        "unavailableSources": data["unavailableSources"],
    }
    record = {"treeVersion": data["treeVersion"], "dictionaries": {"ja": entry}}
    (directory / "manifest-ja.json").write_text(
        json.dumps({"format": 1, "games": {"poe2": record}}), encoding="utf-8"
    )
    return raw


def test_public_locale_api_is_scoped_to_published_dictionaries(tmp_path: Path) -> None:
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    raw = _write_ja(directory)
    app = create_app(
        public_mode=True,
        session_store_dir=tmp_path / "sessions",
        engine_factory=_unavailable,
        i18n_bundle_dir=directory,
    )
    with TestClient(app) as client:
        path = "/api/i18n/poe2/ja"
        response = client.get(path, headers={"Accept-Encoding": "gzip"})
        assert response.status_code == 200
        assert response.content == raw
        assert response.headers["content-encoding"] == "gzip"
        assert response.headers["cache-control"] == (
            "public, max-age=300, stale-while-revalidate=600"
        )
        etag = response.headers["etag"]
        assert etag == f'"{hashlib.sha256(raw).hexdigest()}"'
        cached = client.get(path, headers={"If-None-Match": etag})
        assert cached.status_code == 304 and cached.content == b""
        assert client.get(path + "?refresh=-1").status_code == 400
        assert client.get("/api/i18n/bad/ja").status_code == 400
        for suffix in ("poe1/ja", "poe2/keywords", "poe2/config-i18n", "poe2/fr"):
            missing = client.get(f"/api/i18n/{suffix}")
            assert missing.status_code == 404
            assert missing.headers["cache-control"] == "no-store"

    (directory / "manifest-ja.json").unlink()
    with TestClient(create_app(i18n_bundle_dir=directory)) as client:
        assert client.get(path).status_code == 404
        assert client.get("/api/i18n/poe2/ko").json()["lang"] == "ko"


@pytest.mark.parametrize(
    "fields",
    [
        {"lang": "ko"},
        {"game": "poe1"},
        {"treeVersion": "bad"},
        {"sources": ["mt_cache_ko"]},
        {"statTemplates": [{"en": "# to Life", "ko": "생명력 #"}]},
    ],
)
def test_rejects_invalid_locale_even_with_matching_digest(
    tmp_path: Path, fields: dict[str, Any]
) -> None:
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    _write_ja(directory, **fields)
    with pytest.raises(I18nBundleError, match="poe2-ja"):
        I18nBundle(directory)


def test_stale_locale_is_rejected_without_breaking_korean(tmp_path: Path) -> None:
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    _write_ja(directory, treeVersion="0_1")
    with pytest.raises(I18nBundleError, match="poe2-ja"):
        load_locale_bundle(directory, "ja", trees={"poe2": "1_0"})
    with TestClient(create_app(i18n_bundle_dir=directory)) as client:
        stale = client.get("/api/i18n/poe2/ja")
        assert stale.status_code == 503
        assert stale.json()["code"] == "i18n_tree_mismatch"
        assert stale.headers["cache-control"] == "no-store"
        assert client.get("/api/i18n/poe2/ko").json()["lang"] == "ko"
    (directory / "poe2-ja.json.gz").write_bytes(gzip.compress(b"{}"))
    with pytest.raises(I18nBundleError, match="poe2-ja"):
        I18nBundle(directory)


def test_export_reads_only_unambiguous_native_names_from_a_cached_source(
    tmp_path: Path,
) -> None:
    source = {
        "game": "poe2",
        "lang": "ko",
        "updatedAt": 1,
        "sources": ["local-extract"],
        "nodesById": {},
        "nodeNames": {},
        "classes": {},
        "items": {"Héra": "첫 번째", "Hèra": "두 번째", "Mjölner": "묠니르"},
        "gems": {"Arc": "연쇄 번개", "Árc": "별도 이름"},
        "exactStats": {
            "Grants Skill: Arc": "스킬 부여: 다른 이름",
            "Grants Skill: Raging Spirits": "스킬 부여: 격노의 혼백",
            "Grants Skill: Spark": "스킬 부여: 불꽃\n추가 효과",
        },
        "statTemplates": [],
    }
    publish_snapshot(tmp_path / "poe2_ko.json", 3, [], source)
    snapshot = localization.LocalizationCatalog(tmp_path).read_cached_snapshot("poe2")
    names = snapshot["data"]
    assert "Hera" not in names["items"]
    assert names["items"]["Mjolner"] == names["items"]["Mjölner"]
    assert names["gems"]["Arc"] == "연쇄 번개"
    assert names["gems"]["Raging Spirits"] == "격노의 혼백"
    assert "Spark" not in names["gems"]


def test_next_tree_version_uses_the_explicit_game_identity(tmp_path: Path) -> None:
    directory = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    manifest_file = directory / "manifest.json"
    manifest = json.loads(manifest_file.read_bytes())
    game_record = manifest["games"]["poe2"]
    game_record["treeVersion"] = "1_0"

    def update(kind: str, **fields: str) -> None:
        file = directory / f"poe2-{kind}.json.gz"
        data = json.loads(gzip.decompress(file.read_bytes()))
        data.update(fields)
        contents = json.dumps(data, ensure_ascii=False).encode()
        file.write_bytes(gzip.compress(contents, compresslevel=1, mtime=0))
        game_record["dictionaries"][kind].update(
            sha256=hashlib.sha256(contents).hexdigest(), bytes=len(contents)
        )
        manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

    for kind in game_record["dictionaries"]:
        update(kind, treeVersion="1_0")
    with TestClient(create_app(i18n_bundle_dir=directory)) as client:
        response = client.get("/api/i18n/poe2/ko")
        response.raise_for_status()
        assert (response.json()["game"], response.json()["treeVersion"]) == (
            "poe2",
            "1_0",
        )
    update("keywords", game="poe1")
    with pytest.raises(I18nBundleError, match="game or tree: poe2-keywords"):
        create_app(i18n_bundle_dir=directory)


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)
def test_advisor_uses_the_same_bundled_character_and_keyword_labels_as_the_editor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        localization.LocalizationCatalog, "cached_class_names", _unavailable
    )
    monkeypatch.setattr(keywords.KeywordCatalog, "get", _unavailable)
    with TestClient(create_app(i18n_bundle_dir=DEFAULT_BUNDLE_DIR)) as client:
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        created.raise_for_status()
        ask = f"/api/sessions/{created.json()['sessionId']}/sin/ask"
        ascendancy = "Acolyte of Chayula"
        localized = client.get("/api/i18n/poe2/ko").json()["classes"][ascendancy]
        character = client.post(
            ask, json={"prompt": f"{localized}로 전직해줘", "lang": "ko"}
        )
        character.raise_for_status()
        (card,) = character.json()["recommendations"]
        assert card["applyPayload"]["ascendancy"] == ascendancy
        entry = client.get("/api/games/poe2/keywords").json()["keywords"]["Shock"]
        mechanic = client.post(
            ask, json={"prompt": "Explain Shock mechanic", "lang": "ko"}
        )
        mechanic.raise_for_status()
        card = next(
            c for c in mechanic.json()["recommendations"] if c["keywordId"] == "Shock"
        )
        assert card["title"] == entry["termKo"]
        assert card["subtitle"] == entry["definitionKo"]
