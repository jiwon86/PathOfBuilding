"""Offline verification of CDN locale publication through the unified CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pob_ai.scripts import sync_client_data, sync_locale_bundle
from pob_ai.scripts.ggpk_runtime import atomic_write, read_json, write_json


def _sync(root: Path, version: str = "1.0.0.4") -> dict[str, Any]:
    args = sync_client_data.build_parser().parse_args(
        [
            "sync",
            "--targets",
            "i18n",
            "--from-cdn",
            "--game",
            "poe2",
            "--locale",
            "ja",
            "--cdn-version",
            version,
            "--runtime-dir",
            str(root / "runtime"),
            "--bundle-dir",
            str(root),
        ]
    )
    return sync_client_data.run(args)


@pytest.fixture
def extraction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    write_json(
        tmp_path / "manifest.json",
        {"format": 1, "games": {"poe2": {"treeVersion": "1_0"}}},
    )
    raw: dict[str, Any] = {
        "meta": {
            "game": "poe2",
            "lang": "ja",
            "format": "cdn",
            "cdnVersion": "1.0.0.4",
            "cdnUrl": "https://patch-poe2.poecdn.com/1.0.0.4/",
            "indexSha256": "a" * 64,
            "schemaVersion": 7,
        },
        "nodesById": {"4": {"en": "Shock Chance", "name": "感電付与確率"}},
        "nodeNames": {"Shock Chance": "感電付与確率"},
        "classes": {"Witch": "ウィッチ"},
        "items": {"Iron Ring": "鉄の指輪"},
        "gems": {"Fireball": "ファイヤーボール"},
        "statPairs": [
            ["+{0} to maximum Life", "最大ライフ +{0}"],
            ["Damage", "ダメージ"],
            ["Reward", "[Unique|]"],
        ],
    }

    def extract(
        game: str, archive: None, runtime: Path, out: Path, **opts: Any
    ) -> None:
        assert game == "poe2" and archive is None and opts["locales"] == ("ja",)
        assert opts["cdn_url"] == "https://patch-poe2.poecdn.com/1.0.0.4/"
        write_json(out, {"locales": {"ja": raw}})

    monkeypatch.setattr(sync_locale_bundle, "run_ggpk_extract", extract)
    return raw


def test_publishes_only_validated_locale_and_reuses_timestamp(
    tmp_path: Path, extraction: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "manifest.json"
    original = base.read_bytes()
    assert _sync(tmp_path)["status"] == "ok"
    payload = tmp_path / "poe2-ja.json.gz"
    first = payload.read_bytes()
    data = read_json(payload)
    assert data["statTemplates"] == [
        {"en": "+# to maximum Life", "text": "最大ライフ +#"}
    ]
    assert data["exactStats"] == {"Damage": "ダメージ"}
    record = read_json(tmp_path / "manifest-ja.json")["games"]["poe2"]["dictionaries"][
        "ja"
    ]
    assert record["excludedMalformedLinks"]["exactStats"] == 1
    monkeypatch.setattr(sync_locale_bundle.time, "time", lambda: data["updatedAt"] + 60)
    assert _sync(tmp_path)["status"] == "ok"
    assert payload.read_bytes() == first
    assert base.read_bytes() == original


def test_refuses_invalid_pin_or_wrong_source(
    tmp_path: Path, extraction: dict[str, Any]
) -> None:
    assert _sync(tmp_path, "")["status"] == "error"
    assert _sync(tmp_path, "0.4.0.1")["status"] == "error"
    extraction["meta"]["lang"] = "ko"
    assert _sync(tmp_path)["status"] == "error"
    assert not list(tmp_path.glob("*-ja.*"))


def test_failed_manifest_write_restores_published_dictionary(
    tmp_path: Path, extraction: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _sync(tmp_path)["status"] == "ok"
    before = {p.name: p.read_bytes() for p in tmp_path.glob("*-ja.*")}
    extraction["items"]["Gold Ring"] = "金の指輪"

    def locked(path: Path, data: bytes) -> None:
        if path.name == "manifest-ja.json":
            raise PermissionError("manifest is locked")
        atomic_write(path, data)

    monkeypatch.setattr(sync_locale_bundle, "atomic_write", locked)
    result = _sync(tmp_path)
    assert result["status"] == "error" and "locked" in result["error"]["message"]
    assert {p.name: p.read_bytes() for p in tmp_path.glob("*-ja.*")} == before
