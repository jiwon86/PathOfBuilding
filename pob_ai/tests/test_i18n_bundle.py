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

from pob_ai.web import create_app, keywords, localization
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundleError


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


def test_bundle_rejects_a_mismatched_dictionary(tmp_path: Path) -> None:
    copied = shutil.copytree(DEFAULT_BUNDLE_DIR, tmp_path / "bundle")
    (copied / "poe2-keywords.json.gz").write_bytes(gzip.compress(b"{}"))
    with pytest.raises(I18nBundleError, match="poe2-keywords"):
        create_app(i18n_bundle_dir=copied)
