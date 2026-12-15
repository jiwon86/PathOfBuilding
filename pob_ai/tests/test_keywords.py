"""Keyword snapshots retain usable source data across outages and game patches."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.keywords import KeywordCatalog
from pob_ai.web.localization_io import fetch_json, fetch_keyword_page


class GlossarySource:
    def __init__(self) -> None:
        self.definition = "Deflects a hit."
        self.unavailable: set[str] = set()
        self.calls: list[str] = []

    def json(self, url: str) -> Any:
        name = url.rsplit("/", 1)[-1].removesuffix(".min.json")
        self.calls.append(name)
        if name in self.unavailable:
            raise OSError("Source unavailable")
        if name == "keywords":
            return {"Deflect": {"term": "Deflect", "definition": self.definition}}
        return [{"ids": ["deflect"], "English": [{"string": "Chance to [Deflect]"}]}]

    def html(self, url: str) -> str:
        language = url.split("/")[-2]
        self.calls.append(language)
        if language in self.unavailable:
            return "<html>Maintenance</html>"
        title, body = (
            ("튕겨내기", "명중을 튕겨냅니다.")
            if language == "kr"
            else ("Deflect", self.definition)
        )
        return (
            f'<a class="strong fontinSmallCaps" href="Deflect">{title}</a>'
            f'<div class="fontinRegular">{body}</div>'
        )


@pytest.mark.parametrize("archive_name", ["Content.ggpk", "Bundles2/_.index.bin"])
def test_patch_refresh_preserves_offline_snapshot_until_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_name: str
) -> None:
    install = tmp_path / "client"
    archive = install / archive_name
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"one")
    monkeypatch.setenv("POE2_CLIENT_DIR", str(install))
    source = GlossarySource()
    cache = tmp_path / "cache"
    catalog = KeywordCatalog(cache, fetch_json=source.json, fetch_html=source.html)
    first = catalog.get("poe2")
    path = cache / "poe2_keywords.json"
    original = path.read_bytes()
    assert first["unavailableSources"] == []
    assert str(install) not in json.dumps(first)

    source.calls.clear()
    source.unavailable.add("keywords")
    reopened = KeywordCatalog(cache, fetch_json=source.json, fetch_html=source.html)
    assert reopened.get("poe2") == first
    assert not source.calls

    archive.write_bytes(b"game patched")
    offline = reopened.get("poe2")
    assert source.calls == ["keywords"]
    assert offline["keywords"] == first["keywords"]
    assert offline["updatedAt"] == first["updatedAt"]
    assert offline["stale"] and offline["unavailableSources"] == ["repoe-keywords"]
    assert path.read_bytes() == original
    assert reopened.get("poe2") == offline and source.calls == ["keywords"]

    source.unavailable = {"kr"}
    partial = reopened.get("poe2", refresh=True)
    assert partial["stale"] and partial["unavailableSources"] == ["poe2db-ko-keywords"]
    assert partial["keywords"]["Deflect"]["definitionKo"] == "명중을 튕겨냅니다."
    assert path.read_bytes() == original

    source.unavailable.clear()
    source.definition = "The patched definition."
    patched = reopened.get("poe2", refresh=True)
    assert patched["unavailableSources"] == [] and "stale" not in patched
    assert patched["keywords"]["Deflect"]["definitionEn"] == source.definition
    assert (
        json.loads(path.read_bytes())["localFingerprint"]
        != json.loads(original)["localFingerprint"]
    )


def test_concurrent_cold_requests_share_a_partial_then_refresh_all_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE2_CLIENT_DIR", str(tmp_path))
    source = GlossarySource()
    source.unavailable = {"kr", "passive_skill_stat_descriptions"}
    catalog = KeywordCatalog(tmp_path, fetch_json=source.json, fetch_html=source.html)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(catalog.get, ["poe2"] * 3))
    assert results[0] == results[1] == results[2]
    assert source.calls.count("keywords") == 1
    partial = results[0]
    assert partial["unavailableSources"] == [
        "poe2db-ko-keywords",
        "repoe-stat-translations/passive_skill_stat_descriptions",
    ]
    assert partial["sources"] == ["repoe-keywords", "repoe-stat-translations"]
    entry = partial["keywords"]["Deflect"]
    assert entry["termKo"] == entry["definitionKo"] == ""
    assert entry["definitionEn"] == source.definition and entry["autoMatch"]
    source.unavailable.clear()
    recovered = catalog.get("poe2", refresh=True)
    assert recovered["unavailableSources"] == []
    assert recovered["keywords"]["Deflect"]["termKo"] == "튕겨내기"


def test_unusable_disk_and_offline_base_return_http_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE2_CLIENT_DIR", str(tmp_path))
    path = tmp_path / "poe2_keywords.json"
    path.write_text("{broken", encoding="utf-8")
    source = GlossarySource()
    source.unavailable.add("keywords")
    catalog = KeywordCatalog(tmp_path, fetch_json=source.json, fetch_html=source.html)
    with TestClient(create_app(keywords=catalog)) as client:
        result = client.get("/api/games/poe2/keywords")
    assert result.status_code == 502 and result.json()["error"]
    assert source.calls == ["keywords"]
    assert path.read_text(encoding="utf-8") == "{broken"


def test_local_keywords_override_and_extend_repoe_and_ignore_stale_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = tmp_path / "client"
    install.mkdir()
    archive = install / "Content.ggpk"
    archive.write_bytes(b"1.0.0")
    os.utime(archive, (1_700_000_020, 1_700_000_020))

    kw_file = install / "pob-ai-i18n" / "keywords_ko.json"
    kw_file.parent.mkdir()
    kw_file.write_text(
        json.dumps(
            {
                "game": "poe2",
                "lang": "ko",
                "keywords": {
                    "Deflect": {
                        "termEn": "Deflect",
                        "termKo": "굴절",
                        "definitionEn": "Updated 1.0 definition [MissingRef|fallback].",
                        "definitionKo": "1.0 공식 굴절 설명 [Snare|속박]",
                    },
                    "Snare": {
                        "termEn": "Snare",
                        "termKo": "속박",
                        "definitionEn": "Immobilises an enemy.",
                        "definitionKo": "적을 움직이지 못하게 합니다.",
                    },
                },
            }
        ),
        encoding="utf-8-sig",
    )
    # 아카이브보다 오래된 로컬 키워드 파일은 무시된다
    os.utime(kw_file, (1_700_000_010, 1_700_000_010))
    monkeypatch.setenv("POE2_CLIENT_DIR", str(install))
    monkeypatch.delenv("POE2_KO_DICTIONARY", raising=False)

    source = GlossarySource()
    cache = tmp_path / "cache"
    catalog = KeywordCatalog(cache, fetch_json=source.json, fetch_html=source.html)
    stale_ignored = catalog.get("poe2")
    assert "local-extract-keywords" not in stale_ignored["sources"]
    assert "Snare" not in stale_ignored["keywords"]
    assert stale_ignored["keywords"]["Deflect"]["termKo"] == "튕겨내기"

    # 최신 타임스탬프로 갱신하면 핑거프린트가 바뀌며 1.0.0 공식 키워드가 병합된다
    os.utime(kw_file, (1_700_000_030, 1_700_000_030))
    merged = catalog.get("poe2")
    assert "local-extract-keywords" in merged["sources"]
    assert str(install) not in json.dumps(merged)
    assert merged["keywords"]["Deflect"]["termKo"] == "굴절"
    assert (
        merged["keywords"]["Deflect"]["definitionEn"]
        == "Updated 1.0 definition fallback."
    )
    assert merged["keywords"]["Snare"]["termKo"] == "속박"
    assert merged["keywords"]["Snare"]["definitionKo"] == "적을 움직이지 못하게 합니다."

    # poe2db가 응답하지 않아도 로컬 1.0.0 공식 키워드가 있으면 stale로 되돌리지 않고 최신 캐시를 유지한다
    source.unavailable = {"kr"}
    local_only_ko = catalog.get("poe2", refresh=True)
    assert "stale" not in local_only_ko
    assert "local-extract-keywords" in local_only_ko["sources"]
    assert local_only_ko["keywords"]["Deflect"]["termKo"] == "굴절"


def test_local_csd_links_supply_aliases_without_repoe_stat_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE2_CLIENT_DIR", str(tmp_path))
    monkeypatch.setenv("POE2_KO_DICTIONARY", str(tmp_path / "ko.json"))
    payload = {
        "game": "poe2",
        "lang": "ko",
        "keywords": {
            "Snare": {
                "termEn": "Snare",
                "termKo": "속박",
                "definitionEn": "Stops enemies.",
                "definitionKo": "적을 멈춥니다.",
            }
        },
        "keywordStats": [
            {
                "ids": ["snare_on_hit"],
                "English": [{"string": "Chance to [Snare]"}],
                "Korean": [{"string": "명중 시 [Snare|속박 효과]"}],
            }
        ],
    }
    (tmp_path / "keywords_ko.json").write_text(json.dumps(payload), encoding="utf-8")
    source = GlossarySource()
    catalog = KeywordCatalog(
        tmp_path / "cache", fetch_json=source.json, fetch_html=source.html
    )
    data = catalog.get("poe2", refresh=True)
    assert "local-extract-csd" in data["sources"]
    assert "repoe-stat-translations" not in data["sources"]
    assert not any("stat_descriptions" in name for name in source.calls)
    assert data["keywords"]["Snare"]["autoMatch"]
    assert "속박 효과" in data["keywords"]["Snare"]["aliasesKo"]
    assert catalog.read_cached_snapshot()["data"] == data


def test_allowlist_limits_each_source_type_to_its_expected_urls() -> None:
    for url in (
        "http://poe2db.tw/kr/Keywords",
        "https://poe2db.tw/kr/Other",
        "https://example.org/us/Keywords",
    ):
        with pytest.raises(ValueError, match="Unexpected keyword source"):
            fetch_keyword_page(url)
    with pytest.raises(ValueError, match="Unexpected localization source"):
        fetch_json("https://poe2db.tw/kr/Keywords")
