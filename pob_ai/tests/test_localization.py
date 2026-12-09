"""Web Korean dictionary refresh and temporary-translation request contracts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.localization import LocalizationCatalog


def _offline(_url: str) -> Any:
    raise ValueError("test upstream is offline")


def test_korean_dictionary_cache_refreshes_when_client_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = tmp_path / "client"
    install.mkdir()
    archive = install / "Content.ggpk"
    archive.write_bytes(b"initial")
    export = tmp_path / "ko.json"
    export.write_text(
        json.dumps({"game": "poe2", "lang": "ko", "gems": {"Spark": "스파크"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("POE2_CLIENT_DIR", str(install))
    monkeypatch.setenv("POE2_KO_DICTIONARY", str(export))
    calls: list[str] = []

    def fail_remote(url: str) -> Any:
        calls.append(url)
        return _offline(url)

    cache = tmp_path / "i18n"
    with TestClient(
        create_app(localization=LocalizationCatalog(cache, fetch_json=fail_remote))
    ) as client:
        route = "/api/i18n/poe2/ko"
        first = client.get(route)
        assert first.status_code == 200
        assert first.json()["gems"] == {"Spark": "스파크"}
        assert first.json()["sources"] == ["local-extract"]
        assert first.json()["unavailableSources"] == ["online"]
        assert str(install) not in first.text
        started = len(calls)
        assert started > 0

        assert client.get(route).json() == first.json()
        assert (
            LocalizationCatalog(cache, fetch_json=fail_remote).get("poe2")
            == first.json()
        )
        assert len(calls) == started

        snapshot_path = cache / "poe2_ko.json"
        old_snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        assert old_snapshot["format"] == 3
        old_snapshot["format"] = 2
        old_snapshot["data"]["gems"] = {"Spark": "이전 번역"}
        snapshot_path.write_text(json.dumps(old_snapshot), encoding="utf-8")
        assert client.get(route).json()["gems"] == first.json()["gems"]
        migrated = len(calls)
        assert migrated > started
        assert json.loads(snapshot_path.read_text(encoding="utf-8"))["format"] == 3

        assert client.get(route + "?refresh=1").status_code == 200
        forced = len(calls)
        assert forced > migrated
        archive.write_bytes(b"patched file is larger")
        assert client.get(route).status_code == 200
        assert len(calls) > forced


def test_unavailable_dictionary_and_bad_translate_requests_fail_at_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE1_CLIENT_DIR", str(tmp_path))
    monkeypatch.delenv("POE1_KO_DICTIONARY", raising=False)
    catalog = LocalizationCatalog(tmp_path / "i18n", fetch_json=_offline)
    with TestClient(create_app(localization=catalog)) as client:
        no_sources = client.get("/api/i18n/poe1/ko")
        assert no_sources.status_code == 502 and no_sources.json()["error"]
        assert not catalog.cache_dir.exists()
        assert client.get("/api/i18n/unknown/ko").status_code == 400
        assert client.get("/api/i18n/poe1/ko?refresh=-1").status_code == 400

        url = "/api/i18n/translate"
        assert client.post(url, json={"texts": ["Spark"]}).status_code == 400
        assert (
            client.post(url, json={"game": "poe1", "texts": [False]}).status_code == 400
        )
        assert (
            client.post(url, content=b'{"game":"poe1","texts":[]}').status_code == 415
        )
        assert (
            client.post(url, json={"game": "poe1", "texts": ["x" * 25000]}).status_code
            == 413
        )
