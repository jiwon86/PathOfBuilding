"""Backend language pack contracts and isolation."""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path
from typing import Any, get_args

import pytest

from pob_ai.scripts.extract_locale_labels import LABEL_IDS, build_label_bundle
from pob_ai.web.locales import registry
from pob_ai.web.locales.base import Capability

_LOCALES = Path(__file__).resolve().parents[1] / "web" / "locales"
_PACKAGE = "pob_ai.web.locales"
_LATIN_HEADERS = {
    "fr": ("Classe d'objet", "Rareté"),
    "de": ("Gegenstandsklasse", "Seltenheit"),
    "es": ("Clase de objeto", "Rareza"),
    "pt": ("Classe do Item", "Raridade"),
}


def _cross_pack_imports(
    path: Path, source: str, packs: set[str]
) -> list[tuple[int, str]]:
    package = ".".join((_PACKAGE, *path.parent.parts))
    violations = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            prefix = module + "."
        elif isinstance(node, ast.Import):
            prefix = ""
        else:
            continue
        for alias in node.names:
            target = prefix + alias.name
            if target.startswith(_PACKAGE + "."):
                pack = target.removeprefix(_PACKAGE + ".").split(".", 1)[0]
                if pack in packs and pack != path.parts[0]:
                    violations.append((node.lineno, target))
    return violations


def test_language_packs_do_not_import_each_other() -> None:
    files = sorted(path.relative_to(_LOCALES) for path in _LOCALES.glob("*/**/*.py"))
    packs = {path.parts[0] for path in files}
    assert packs, "No Python language packs found"
    for path in files:
        source = (_LOCALES / path).read_text(encoding="utf-8")
        assert not _cross_pack_imports(path, source, packs), path


def test_boundary_detects_aliased_imports_and_allows_shared_and_local_code() -> None:
    source = """\
from ...base import LanguagePack
from . import labels
from ... import ja as other
from ...ru.grammar import parse
import pob_ai.web.locales.ko, pob_ai.web.locales.en as english
from pob_ai.web.locales import zh_tw
"""
    packs = {"ko", "ja", "ru", "en", "zh_tw"}
    assert _cross_pack_imports(Path("ko/items/parser.py"), source, packs) == [
        (3, "pob_ai.web.locales.ja"),
        (4, "pob_ai.web.locales.ru.grammar.parse"),
        (5, "pob_ai.web.locales.en"),
        (6, "pob_ai.web.locales.zh_tw"),
    ]


def test_registered_sources_are_independent_of_public_features() -> None:
    sources = {
        "en": ("", None),
        "ko": ("Korean", "Korean"),
        "ja": ("Japanese", "Japanese"),
        "zh-tw": ("Traditional Chinese", "Traditional Chinese"),
        "ru": ("Russian", "Russian"),
    }
    assert registry.REGISTERED_LOCALES == tuple(sources)
    assert registry.supported_locales() == ("en", "ko")
    for code, (folder, csd_language) in sources.items():
        spec = registry.get_locale_spec(code)
        assert spec.code == code
        enabled = code in {"en", "ko"}
        assert spec.maturity == ("ga" if enabled else "internal")
        assert registry.resolve_dat_folder(code) == folder
        assert registry.resolve_csd_lang(code) == csd_language
        for capability in get_args(Capability):
            assert getattr(spec.capabilities, capability) is enabled
            assert registry.is_capability_enabled(code, capability) is enabled
    for capability in get_args(Capability):
        assert registry.supported_locales(capability) == ("en", "ko")
    assert registry.get_locale_spec("zh-TW").code == "zh-tw"
    assert registry.get_locale_spec("zh_tw").code == "zh-tw"
    assert not registry.is_capability_enabled("zh-cn", "clipboard")
    with pytest.raises(KeyError):
        registry.resolve_dat_folder("zh-cn")


def test_duplicate_locale_rejected_before_registration() -> None:
    ko = registry.get_language_pack("ko")
    with pytest.raises(ValueError, match="Duplicate locale code: ko"):
        registry._index_packs([ko, ko])


def test_detection_only_headers_do_not_register_language_packs() -> None:
    assert registry.UNREGISTERED_CLIPBOARD_HEADERS == _LATIN_HEADERS
    for code in _LATIN_HEADERS:
        assert code not in registry.REGISTERED_LOCALES
        assert not registry.is_capability_enabled(code, "clipboard")
        with pytest.raises(KeyError):
            registry.get_language_pack(code)


@pytest.fixture
def client_strings() -> dict[str, Any]:
    tables = {}
    for code in registry.REGISTERED_LOCALES:
        item_class, rarity = registry.get_language_pack(code).CLIPBOARD_HEADERS
        texts = {key: f"{code} {key}" for key in LABEL_IDS}
        texts["ItemDisplayStringClass"] = item_class
        texts["ItemDisplayStringRarity"] = rarity
        if code == "ko":
            texts["ItemDisplayWeaponPhysicalDamage"] = "[Physical|물리] 피해"
        if code == "en":
            texts["Quality"] = "[Quality]"
        texts.update(
            getattr(registry.get_language_pack(code), "POE2_CLIPBOARD_LABELS", {})
        )
        rows = [[key, text] for key, text in texts.items()]
        if code != "en":
            rows.reverse()
        tables[code] = {"file": f"{code}/ClientStrings.datc64", "rows": rows}
    for code, (item_class, rarity) in _LATIN_HEADERS.items():
        tables[code] = {
            "file": f"{code}/ClientStrings.datc64",
            "rows": [
                ["ItemDisplayStringRarity", rarity],
                ["ItemDisplayStringClass", item_class],
            ],
        }
    return {"indexSha256": "a" * 64, "tables": tables}


def test_labels_join_on_id_and_preserve_link_markup(
    client_strings: dict[str, Any],
) -> None:
    bundle = build_label_bundle("poe2", "1.0.0.4", client_strings)
    assert bundle["game"] == "poe2" and bundle["cdnVersion"] == "1.0.0.4"
    assert bundle["indexSha256"] == "a" * 64
    locales = bundle["locales"]
    assert tuple(locales) == registry.REGISTERED_LOCALES
    assert locales["en"]["labels"]["Quality"] == {"raw": "[Quality]", "text": "Quality"}
    assert locales["ko"]["labels"]["ItemDisplayWeaponPhysicalDamage"] == {
        "raw": "[Physical|물리] 피해",
        "text": "물리 피해",
    }
    assert locales["ja"]["labels"]["ItemDisplayStringClass"]["text"] == "アイテムクラス"
    assert locales["zh-tw"]["labels"]["ItemDisplayStringRarity"]["text"] == "稀有度"
    assert "ItemPopupCorrupted" in locales["ru"]["labels"]


@pytest.mark.parametrize("code", _LATIN_HEADERS)
def test_changed_detection_header_stops_publication(
    client_strings: dict[str, Any], code: str
) -> None:
    client_strings["tables"][code]["rows"][0][1] = "Rarity"
    with pytest.raises(ValueError, match=f"{code}: clipboard headers"):
        build_label_bundle("poe1", "3.30.0.9.2", client_strings)


@pytest.mark.parametrize("problem", ["missing", "duplicate", "markup", "space"])
def test_poe2_clipboard_labels_are_checked_verbatim_without_expanding_exports(
    client_strings: dict[str, Any], monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    key = "ItemDisplayArmourWard"
    raw = "[Ward|ルーンワード]"
    monkeypatch.setattr(
        registry.get_language_pack("ja"),
        "POE2_CLIPBOARD_LABELS",
        {key: raw},
        raising=False,
    )
    table = client_strings["tables"]["ja"]
    rows = [row for row in table["rows"] if row[0] != key]
    table["rows"] = rows
    rows.append([key, raw])
    bundle = build_label_bundle("poe2", "1.0.0.4", client_strings)
    assert key not in bundle["locales"]["ja"]["labels"]
    if problem == "missing":
        rows.pop()
    elif problem == "duplicate":
        rows.append([key, raw])
    elif problem == "space":
        rows[-1][1] += " "
    else:
        rows[-1][1] = "ルーンワード"
    with pytest.raises(ValueError, match=key):
        build_label_bundle("poe2", "1.0.0.4", client_strings)
    build_label_bundle("poe1", "3.30.0.9.2", client_strings)


@pytest.mark.parametrize("code", ["ja", "de"])
@pytest.mark.parametrize(
    "problem", ["duplicate", "missing", "broken", "wrong_locale", "absent"]
)
def test_invalid_locale_stops_label_publication(
    client_strings: dict[str, Any], problem: str, code: str
) -> None:
    tables = client_strings["tables"]
    rows = tables[code]["rows"]
    header = next(row for row in rows if row[0] == "ItemDisplayStringRarity")
    if problem == "duplicate":
        rows.append(header.copy())
    elif problem == "missing":
        rows.remove(header)
    elif problem == "broken":
        header[1] = "[Unclosed"
    elif problem == "wrong_locale":
        tables[code] = tables["en"]
    else:
        del tables[code]
    with pytest.raises(ValueError, match="ClientStrings|clipboard headers"):
        build_label_bundle("poe1", "3.30.0.9.2", client_strings)
