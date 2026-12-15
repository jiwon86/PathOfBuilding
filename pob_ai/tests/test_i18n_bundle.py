"""The shipped Korean release files work without game installations or upstream services."""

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
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundleError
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
