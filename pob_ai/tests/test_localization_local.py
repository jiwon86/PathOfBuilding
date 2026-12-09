from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from pob_ai.web.localization_local import LocalDictionaryError, discover_local_inputs


def test_local_export_tracks_installed_game_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE1_CLIENT_DIR", str(tmp_path))
    monkeypatch.delenv("POE1_KO_DICTIONARY", raising=False)
    archive = tmp_path / "Content.ggpk"
    archive.touch()
    os.utime(archive, (1_700_000_000, 1_700_000_000))
    export = tmp_path / "pob-ai-i18n" / "ko.json"
    export.parent.mkdir()
    export.write_text(
        json.dumps(
            {
                "game": "poe1",
                "lang": "ko",
                "nodesById": {"123": {"name": "전투"}},
                "gems": {"Spark": "스파크"},
                "statTemplates": [
                    {"en": "+#% to Cold Resistance", "ko": "냉기 저항 +#%"}
                ],
            }
        ),
        encoding="utf-8-sig",
    )
    os.utime(export, (1_700_000_010, 1_700_000_010))

    local = discover_local_inputs("poe1")
    first = local.fingerprint()
    assert len(first) == 2
    dictionary = local.dictionary()
    assert dictionary is not None
    assert dictionary["sources"] == ["local-extract"]
    assert dictionary["nodesById"]["123"]["name"] == "전투"
    assert dictionary["gems"]["Spark"] == "스파크"

    os.utime(archive, (1_700_000_020, 1_700_000_020))
    patched = discover_local_inputs("poe1")
    second = patched.fingerprint()
    assert second != first
    assert patched.dictionary() is None
    os.utime(export, (1_700_000_030, 1_700_000_030))
    refreshed = discover_local_inputs("poe1")
    assert refreshed.fingerprint() != second
    assert refreshed.dictionary() == dictionary


def test_local_export_accepts_sequential_and_indexed_stat_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export = tmp_path / "ko.json"
    monkeypatch.setenv("POE2_KO_DICTIONARY", str(export))
    monkeypatch.setenv("POE2_CLIENT_DIR", str(tmp_path))
    templates = [
        {"en": "+#% to Cold Resistance", "ko": "냉기 저항 +#%"},
        {"en": "Adds # to # Cold Damage", "ko": "냉기 피해 #~# 추가"},
        {
            "en": "#% increased Movement Speed for # seconds",
            "ko": "{1}초 동안 이동 속도 +{0}%",
        },
    ]
    payload = {"game": "poe2", "lang": "ko", "statTemplates": templates}
    export.write_text(json.dumps(payload), encoding="utf-8")
    local = discover_local_inputs("poe2")
    dictionary = local.dictionary()
    assert dictionary is not None and dictionary["statTemplates"] == templates

    templates[-1] = {"en": "#% for # seconds", "ko": "{2}초 동안 {0}%"}
    export.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(LocalDictionaryError, match="statTemplates"):
        local.dictionary()


def test_local_export_uses_steam_index_and_validates_explicit_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = tmp_path / "game"
    index = client / "Bundles2" / "_.index.bin"
    index.parent.mkdir(parents=True)
    index.write_bytes(b"placeholder for bundle-index metadata")
    exports = tmp_path / "exports"
    exports.mkdir()
    export = exports / "ko.json"
    export.write_text('{"game":"poe1","lang":"ko"}', encoding="utf-8")
    monkeypatch.setenv("POE2_CLIENT_DIR", str(client))
    monkeypatch.setenv("POE2_KO_DICTIONARY", str(exports))

    local = discover_local_inputs("poe2")
    assert local.archive == index
    assert local.export == export
    assert len(local.fingerprint()) == 2
    with pytest.raises(LocalDictionaryError, match="identify its game"):
        local.dictionary()
