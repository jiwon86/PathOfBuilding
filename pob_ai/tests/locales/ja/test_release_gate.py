"""PoE 2 일본어(ja) 출시 품질 게이트(계획서 6장)를 실제 번들·DB로 점검한다.

두 가지를 단언한다.
- 불변식: 출시 전에도 늘 지켜야 한다. 사전의 원천(GGG 클라이언트·PoB만, 한국어 원천 0),
  일본어 팩의 import 격리, 백엔드·프론트 검색 정규화 일치, 구성 표본 전부 정답,
  실물 표본의 조용한 오판 0, DB 번역 커버리지 하한(회귀 방지), SSR과 같은 번역 판정.
- 출시 잠금: 지원 대상 고유 실물 쌍 100건·정확 일치 95%·조용한 오판 0과 DB 번역 공백 0이
  채워지기 전에는 레지스트리가 ja를 internal로, 모든 기능 플래그를 False로 잠가 둔다.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

import pytest

from pob_ai.games import GameId
from pob_ai.web.db_seo import DbSeoService
from pob_ai.web.db_store import DbStore
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from pob_ai.web.item_clipboard_normalizer import ItemClipboardNormalizer
from pob_ai.web.locales.ja.search import normalize_search
from pob_ai.web.locales.registry import get_locale_spec

from pob_ai.tests.locales.harness import (
    LOCALES_DIR,
    RELEASE_MIN_EXACT,
    Expectation,
    Sample,
    canonical_text,
    load_samples,
    score,
)

_REPO = Path(__file__).resolve().parents[4]
_JA_PACK = _REPO / "pob_ai" / "web" / "locales" / "ja"
_JA_UI_PACK = _REPO / "pob_ai" / "web" / "ui" / "src" / "locales" / "ja"
_HANGUL = re.compile("[가-힣ㄱ-ㅎㅏ-ㅣ]")
# 계획서 6장: 게임·언어별 지원 대상 고유 실물(일반·고급 복사) EN/JA 쌍 100건 이상.
RELEASE_MIN_INGAME = 100
# ja 사전이 쓸 수 있는 원천: GGG 클라이언트 데이터와 PoB 베이스 정의(ID·요구 레벨).
_JA_SOURCES = {"ggg-cdn", "pob2"}
# 측정값(2026-12-15, ja 번들 1.0.0.4) 바로 아래의 회귀 하한. 공백이 메워지면 올린다.
_COVERAGE_FLOOR = {
    ("dictionary", "items"): 0.994,
    ("dictionary", "socketables"): 1.0,
    ("dictionary", "gems"): 0.997,
    ("dictionary", "passives"): 1.0,
    ("indexed", "items"): 0.991,
    ("indexed", "socketables"): 1.0,
    ("indexed", "gems"): 0.997,
    ("indexed", "passives"): 1.0,
}

_REQUIRES_DB = pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)


@pytest.fixture(scope="module")
def bundle() -> I18nBundle:
    return I18nBundle(DEFAULT_BUNDLE_DIR)


@pytest.fixture(scope="module")
def body(bundle: I18nBundle) -> dict[str, Any]:
    return dict(json.loads(bundle.body("poe2", "ja")))


@pytest.fixture(scope="module")
def clipboard(bundle: I18nBundle) -> dict[str, Any]:
    return bundle.clipboard_dictionary("poe2", "ja")


def _fixtures() -> list[Sample]:
    return load_samples("fixtures", LOCALES_DIR / "ja")


def _manifest(name: str) -> dict[str, Any]:
    return dict(json.loads((DEFAULT_BUNDLE_DIR / name).read_text(encoding="utf-8")))


# --- 원천 격리 -------------------------------------------------------------


def _korean_sources() -> set[str]:
    """한국어 사전들이 밝힌 원천 이름(외부 사전·거래소·MT 등)."""
    names: set[str] = set()
    for record in _manifest("manifest.json")["games"].values():
        for dictionary in record["dictionaries"].values():
            names.update(dictionary["sources"])
    return names


def test_ja_dictionaries_come_only_from_the_game_client(
    body: dict[str, Any], clipboard: dict[str, Any]
) -> None:
    korean = _korean_sources()
    # 비교 대상이 비어 있으면 아래 단언이 아무것도 막지 못한다.
    assert {"kakao-trade", "poe-game-data-ko"} <= korean
    records = _manifest("manifest-ja.json")["games"]["poe2"]["dictionaries"]
    assert set(records) == {"ja", "ja-clipboard"}
    for record in records.values():
        assert set(record["sources"]) <= _JA_SOURCES
        assert not record["unavailableSources"]
    assert body["sources"] == ["ggg-cdn"] and not body["unavailableSources"]
    assert not (_JA_SOURCES & korean)


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def test_ja_data_has_no_korean_text(
    body: dict[str, Any], clipboard: dict[str, Any]
) -> None:
    for data in (body, clipboard):
        assert not [text for text in _strings(data) if _HANGUL.search(text)]


def _python_imports(path: Path) -> Iterator[tuple[int, str]]:
    """(상대 단계, 모듈 이름). 절대 import는 단계 0."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield 0, alias.name
        elif isinstance(node, ast.ImportFrom):
            yield node.level, node.module or ""


def test_the_ja_pack_imports_only_itself_the_pack_contract_and_stdlib() -> None:
    """다른 언어팩도, 한국어 사전을 읽는 웹 모듈도 쓰지 않는다."""
    allowed_relative = {(1, ""), (1, "clipboard"), (1, "search"), (2, "base")}
    files = sorted(_JA_PACK.glob("*.py"))
    assert files
    for path in files:
        for level, module in _python_imports(path):
            if level:
                assert (level, module) in allowed_relative, (path.name, module)
            else:
                assert module.split(".")[0] in sys.stdlib_module_names, (
                    path.name,
                    module,
                )


_TS_IMPORT = re.compile(
    r"""(?:^|\n)\s*(?:import|export)\b[^"';]*?from\s*["']([^"']+)["']"""
)


def test_the_ja_ui_pack_imports_no_other_language_pack() -> None:
    others = {"en", "ko", "zh_tw", "zh-tw", "ru"}
    files = sorted(_JA_UI_PACK.glob("*.ts"))
    assert files
    for path in files:
        for target in _TS_IMPORT.findall(path.read_text(encoding="utf-8")):
            parts = target.split("/")
            assert not (target.startswith(".") and others & set(parts)), (
                path.name,
                target,
            )


# --- 검색 정규화 ------------------------------------------------------------

_NODE_RUNNER = """
import fs from "node:fs";
import { pathToFileURL } from "node:url";
const { normalizeJaSearchKey } = await import(pathToFileURL(process.env.JA_SEARCH_TS).href);
const words = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(words.map(normalizeJaSearchKey)));
"""


def _search_corpus(bundle: I18nBundle) -> list[str]:
    """두 게임 ja 사전의 이름·옵션 문장 전부와 그 영문 키."""
    words: set[str] = set()
    for game in ("poe1", "poe2"):
        data = json.loads(bundle.body(game, "ja"))
        for field in ("items", "gems", "nodeNames", "classes"):
            for english, name in data[field].items():
                words.update((english, name))
        words.update(node["name"] for node in data["nodesById"].values())
        words.update(row["text"] for row in data["statTemplates"])
        words.update(data["exactStats"].values())
    return sorted(word for word in words if word)


@pytest.mark.skipif(shutil.which("node") is None, reason="requires Node.js")
def test_search_keys_match_the_frontend_on_every_dictionary_string(
    bundle: I18nBundle,
) -> None:
    """공유 벡터 몇 개가 아니라 실제 사전 문자열 전부에서 두 구현이 같아야 한다."""
    corpus = _search_corpus(bundle)
    assert len(corpus) > 50_000
    run = subprocess.run(
        ["node", "--no-warnings", "--input-type=module", "-e", _NODE_RUNNER],
        input=json.dumps(corpus, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env={**os.environ, "JA_SEARCH_TS": str(_JA_UI_PACK / "search.ts")},
        timeout=300,
        check=True,
    )
    frontend = json.loads(run.stdout.decode("utf-8"))
    assert len(frontend) == len(corpus)
    differences = [
        (word, normalize_search(word), key)
        for word, key in zip(corpus, frontend)
        if normalize_search(word) != key
    ]
    assert not differences[:20], len(differences)


# --- 구성 표본 --------------------------------------------------------------

# 일반 장비 전 부위와 특수 경우. 구성 표본 영문 대응문에 반드시 나와야 하는 표지다.
_REQUIRED_CLASSES = {
    "Rings",
    "Amulets",
    "Belts",
    "Helmets",
    "Body Armours",
    "Gloves",
    "Boots",
    "One Hand Maces",
    "Two Hand Swords",
    "Bows",
    "Crest Shields",
    "Tower Shields",
    "Bucklers",
    "Foci",
    "Quivers",
    "Sceptres",
}
_REQUIRED_FEATURES = {
    "unique": "Rarity: Unique",
    "runeforged base id": "Base Type Id: Metadata/Items/Armours/Boots/FourBootsDex4CruelVerisium",
    "shared base id": "Base Type Id: Metadata/Items/Armours/BodyArmours/",
    "rune": " (rune)",
    "bonded": "Bonded: ",
    "advanced": '{ Prefix Modifier "',
    "superior": "Superior ",
    "corrupted": "\nCorrupted",
    "weapon properties": "Attacks per Second: ",
}


def _japanese_on() -> ItemClipboardNormalizer:
    return ItemClipboardNormalizer(
        I18nBundle(DEFAULT_BUNDLE_DIR),
        clipboard_languages=lambda lang: lang in ("en", "ko", "ja"),
    )


def _constructed() -> list[Sample]:
    return [s for s in _fixtures() if s.source == "constructed"]


def test_constructed_fixtures_cover_every_slot_and_case() -> None:
    # 실물(ingame)은 같은 폴더에 함께 둔다. 부위·경우 범위는 구성 표본만으로 채운다.
    assert {s.source for s in _fixtures()} <= {"constructed", "ingame"}
    samples = _constructed()
    english = "\n".join(s.english or "" for s in samples)
    classes = set(re.findall(r"^Item Class: (.+)$", english, re.M))
    assert _REQUIRED_CLASSES <= classes
    assert not [
        name for name, mark in _REQUIRED_FEATURES.items() if mark not in english
    ]
    blocked = {s.expect.block_category for s in samples if s.expect.status == "blocked"}
    assert {
        "unrecognized_base",
        "unrecognized_property",
        "unsupported_language",
        "other",
    } <= blocked


def test_constructed_fixtures_are_all_exact_with_japanese_on() -> None:
    result = score(_constructed(), _japanese_on().normalize, has_db=DbStore().has_game)
    assert not result.gate_failures(), result.summary()
    assert {o.verdict for o in result.scored} <= {"exact", "blocked_as_expected"}
    assert result.exact_rate == 1.0


def test_the_registry_blocks_every_japanese_fixture() -> None:
    """잠금이 실제로 작동한다: 기본 정책의 정규화기는 표본을 모두 미지원 언어로 막는다."""
    normalizer = ItemClipboardNormalizer(I18nBundle(DEFAULT_BUNDLE_DIR))
    for sample in _fixtures() + load_samples("ja"):
        result = normalizer.normalize(sample.game, sample.raw)
        assert (
            result["detectedLang"],
            result["status"],
            result.get("blockCategory"),
        ) == (
            "ja",
            "blocked",
            "unsupported_language",
        ), sample.id


# --- 실물 표본 --------------------------------------------------------------


@dataclass(frozen=True)
class RealGate:
    """계획서 6장의 실물 게이트.

    모수는 지원 대상(기대가 차단이 아닌) 고유 실물 EN/JA 쌍이다. 같은 아이템을 여러 번
    복사해도 한 쌍이다. 미지원·명시 차단을 기대한 실물은 모수에서 빼고 기대대로 막혔는지만
    따로 본다.
    """

    pairs: int
    exact_rate: float | None
    silent: tuple[str, ...]
    blocked: int
    blocked_misses: tuple[str, ...]

    def blockers(self, game: GameId) -> list[str]:
        found = []
        if self.pairs < RELEASE_MIN_INGAME:
            found.append(f"ingame {game} pairs {self.pairs} < {RELEASE_MIN_INGAME}")
        if self.exact_rate is not None and self.exact_rate < RELEASE_MIN_EXACT:
            found.append(f"ingame {game} exact {self.exact_rate:.1%}")
        if self.silent:
            found.append(f"ingame {game} silent: {', '.join(self.silent)}")
        if self.blocked_misses:
            found.append(f"ingame {game} not blocked: {', '.join(self.blocked_misses)}")
        return found


def _pair_key(sample: Sample) -> tuple[str, str]:
    return canonical_text(sample.raw), canonical_text(sample.english or "")


def _real_gate(samples: Iterable[Sample], game: GameId) -> RealGate:
    real = [s for s in samples if s.source == "ingame" and s.game == game]
    pairs: dict[tuple[str, str], Sample] = {}
    for sample in real:
        if sample.expect.status != "blocked":
            pairs.setdefault(_pair_key(sample), sample)
    normalize = _japanese_on().normalize
    has_db = DbStore().has_game
    supported = score(pairs.values(), normalize, has_db=has_db)
    rejected = score(
        (s for s in real if s.expect.status == "blocked"), normalize, has_db=has_db
    )
    return RealGate(
        pairs=len(supported.scored),
        exact_rate=supported.exact_rate,
        silent=tuple(o.sample.id for o in supported.silent + rejected.silent),
        blocked=len(rejected.scored),
        blocked_misses=tuple(
            o.sample.id for o in rejected.scored if o.verdict != "blocked_as_expected"
        ),
    )


def test_real_samples_belong_in_fixtures() -> None:
    """실물은 ja를 켜고 채점하는 fixtures/에서만 센다. 레지스트리 정책 폴더에 두면 게이트가 못 센다."""
    assert not [s.id for s in load_samples("ja") if s.source == "ingame"]


@_REQUIRES_DB
def test_the_real_sample_gate_counts_unique_supported_pairs() -> None:
    """게이트 계산 자체를 본다: 구성 표본을 실물로 바꿔 넣고, 중복·오판·뚫린 차단을 더한다."""
    as_real = [replace(s, source="ingame") for s in _constructed()]
    first = as_real[0]
    assert first.expect.status == "ok"
    again = replace(first, id="copied-twice", raw=first.raw + "\r\n")
    gate = _real_gate([*as_real, again], "poe2")
    poe2 = [s for s in as_real if s.game == "poe2"]
    supported = [s for s in poe2 if s.expect.status != "blocked"]
    assert gate.pairs == len(supported) and gate.exact_rate == 1.0
    assert gate.blocked == len(poe2) - len(supported) and not gate.blocked_misses
    assert gate.blockers("poe2") == [f"ingame poe2 pairs {len(supported)} < 100"]

    wrong = replace(supported[1], id="wrong-english", english=supported[2].english)
    open_block = replace(
        supported[1],
        id="expected-block",
        expect=Expectation("ja", "blocked", "unrecognized_base"),
    )
    broken = _real_gate([*as_real, wrong, open_block], "poe2")
    assert broken.pairs == len(supported) + 1
    assert broken.silent == ("wrong-english", "expected-block")
    assert broken.blocked_misses == ("expected-block",)


def test_real_samples_never_misjudge_silently() -> None:
    """실물은 출시 전에도 조용히 틀리면 안 되고, 차단을 기대한 실물은 기대대로 막혀야 한다."""
    for game in ("poe1", "poe2"):
        gate = _real_gate(_fixtures(), game)
        assert not gate.silent and not gate.blocked_misses, (game, gate)


def test_no_ingame_samples_are_counted_yet() -> None:
    """실물 표본은 아직 0건이다(계획서 6장의 100건에 못 미친다). 더하면 이 숫자를 고친다."""
    assert not [s.id for s in _fixtures() if s.source == "ingame"]
    assert (
        _real_gate(_fixtures(), "poe2").pairs,
        _real_gate(_fixtures(), "poe1").pairs,
    ) == (0, 0)


# --- DB 번역 커버리지 --------------------------------------------------------

_JA_SCRIPT = re.compile("[ぁ-ゖァ-ヺ一-鿿々]")
# SSR이 상세 페이지를 색인하는 패시브 종류(db_seo와 같다).
_INDEXED_PASSIVES = {"Keystone", "Notable", "Mastery", "AscendancyNotable"}


def _translated(english: str, label: str | None) -> bool:
    """SSR(db_seo)과 같은 기준: 일본어 문자가 있고, 영문과 다르고, 치환되지 않은 틀({0})이 아니다."""
    text = (label or "").strip()
    return (
        bool(text)
        and text != english.strip()
        and _JA_SCRIPT.search(text) is not None
        and "{" not in text
        and "}" not in text
    )


# DB 인덱스가 동명 베이스를 "Golden Blade (#1)"처럼 접미어로 구분한 행.
_BASE_SUFFIX = re.compile(r" \(.+\)")


def _item_label(items: Mapping[str, str], row: Mapping[str, Any]) -> str | None:
    """아이템 페이지 이름(SSR·SPA와 같은 규칙).

    사전에 행 이름이 있으면 그것을 쓴다. 없을 때만, 접미어로 구분된 베이스 행이고 베이스 이름의
    번역이 유효하면 그 번역에 원래 접미어를 붙인다. 고유 아이템은 넓히지 않는다.
    """
    name = str(row["name"])
    if items.get(name):
        return items[name]
    base = str(row.get("baseName") or "")
    suffix = name[len(base) :]
    if not (
        row.get("kind") == "base"
        and base
        and name.startswith(base)
        and _BASE_SUFFIX.fullmatch(suffix)
    ):
        return None
    label = items.get(base)
    return f"{label.strip()}{suffix}" if label and _translated(base, label) else None


def _passive_label(body: Mapping[str, Any], node: Mapping[str, Any]) -> str | None:
    """노드 ID(변형 노드면 variantId)로 찾되 영문이 같을 때만 쓰고, 아니면 영문 이름으로 찾는다."""
    english = str(node.get("name") or "").strip()
    entry = body["nodesById"].get(str(node.get("variantId") or node["id"]))
    if entry and entry["en"].strip() == english:
        return str(entry["name"])
    label = body["nodeNames"].get(english)
    return None if label is None else str(label)


def test_the_translation_rule_rejects_what_the_ssr_rejects() -> None:
    """지금 사전에 없는 경우도 판정한다(실제 데이터와 SSR 대조만으로는 못 잡는다)."""
    assert _translated("Archmage", " アークメイジ ")
    assert not _translated("Archmage", "Archmage")
    assert not _translated("Archmage", None)
    assert not _translated("Mjolner", "Mjölner")
    assert not _translated("Soul Crystal", "ソウルクリスタル: {0}")
    body = {
        "nodesById": {"7": {"name": "別名", "en": "Old Name"}},
        "nodeNames": {"New Name": "新しい名前"},
    }
    # ID 항목의 영문이 지금 노드와 다르면 영문 이름으로 찾는다.
    assert _passive_label(body, {"id": 7, "name": "New Name"}) == "新しい名前"
    assert (
        _passive_label(body, {"id": 9, "variantId": "7", "name": "Old Name"}) == "別名"
    )


@dataclass(frozen=True)
class Coverage:
    keys: frozenset[str]
    translated_keys: frozenset[str]
    # 클라이언트 데이터에서 영문 하나가 일본어 여럿으로 갈려 웹 사전이 하나를 고를 수 없는 이름.
    shared: tuple[str, ...]
    # 그 밖의 공백(영문 이름). 출시 전 메워야 한다.
    gaps: tuple[str, ...]

    @property
    def rate(self) -> float:
        return len(self.translated_keys) / len(self.keys)


def _measure(rows: list[tuple[str, str, str | None]], shared: set[str]) -> Coverage:
    """(키, 영문, 일본어) 줄마다 번역 여부를 판정한다. 공백은 영문 이름으로 모은다."""
    done = {key for key, english, label in rows if _translated(english, label)}
    missing = {english for key, english, _ in rows if key not in done}
    return Coverage(
        keys=frozenset(key for key, _, _ in rows),
        translated_keys=frozenset(done),
        shared=tuple(sorted(missing & shared)),
        gaps=tuple(sorted(missing - shared)),
    )


def _db_coverage(
    bundle: I18nBundle, body: Mapping[str, Any], clipboard: Mapping[str, Any]
) -> dict[str, dict[str, Coverage]]:
    """dictionary: DB의 모든 영문 이름(패시브는 노드). indexed: SSR이 색인하는 페이지(ID)."""
    db = DbStore()
    tree = str(db.manifest("poe2")["treeVersion"])
    # 사전이 DB와 같은 트리에서 나왔어야 한다(SSR과 같은 버전 검증). 다르면 예외로 멈춘다.
    bundle.dictionary("poe2", "ja").for_tree(tree)
    layout = db.get_tree_layout_blob("poe2")
    assert layout is not None and layout[0] == tree == body["treeVersion"]
    nodes = [n for n in json.loads(layout[1].raw)["nodes"] if n.get("name")]
    index = json.loads(db.get_index_blob("poe2").raw)
    japanese: dict[str, set[str]] = defaultdict(set)
    for row in clipboard["baseCandidates"]:
        japanese[row["en"]].add(row["ja"])
    shared = {en for en, names in japanese.items() if len(names) > 1}
    # 동명 베이스를 접미어로 나눈 행은 그 베이스와 같은 이유로 공백이다.
    shared |= {
        row["name"]
        for row in index["items"]
        if row.get("kind") == "base" and row.get("baseName") in shared
    }
    items, gems = body["items"], body["gems"]

    def by_name(table: Mapping[str, str], names: Iterable[str]) -> list[Any]:
        return [(name, name, table.get(name)) for name in set(names)]

    def by_page(table: Mapping[str, str], rows: list[dict[str, Any]]) -> list[Any]:
        return [(row["id"], row["name"], table.get(row["name"])) for row in rows]

    passives = [(str(n["id"]), n["name"], _passive_label(body, n)) for n in nodes]
    scopes = {
        "dictionary": {
            "items": by_name(
                items,
                [
                    *(e["name"] for e in index["items"] if e["kind"] == "unique"),
                    *(e["baseName"] for e in index["items"]),
                    *(e["baseName"] for e in index["hiddenBases"]),
                ],
            ),
            "socketables": by_name(items, (e["name"] for e in index["socketables"])),
            "gems": by_name(gems, (e["name"] for e in index["gems"])),
            "passives": passives,
        },
        "indexed": {
            "items": [
                (row["id"], row["name"], _item_label(items, row))
                for row in index["items"]
            ],
            "socketables": by_page(items, index["socketables"]),
            "gems": by_page(gems, index["gems"]),
            "passives": [
                row
                for row, node in zip(passives, nodes)
                if node.get("type") in _INDEXED_PASSIVES
            ],
        },
    }
    return {
        scope: {name: _measure(rows, shared) for name, rows in table.items()}
        for scope, table in scopes.items()
    }


@pytest.fixture(scope="module")
def coverage(
    bundle: I18nBundle, body: dict[str, Any], clipboard: dict[str, Any]
) -> dict[str, dict[str, Coverage]]:
    return _db_coverage(bundle, body, clipboard)


@_REQUIRES_DB
def test_db_translation_coverage_does_not_regress(
    coverage: dict[str, dict[str, Coverage]],
) -> None:
    rates = {
        (scope, name): round(c.rate, 4)
        for scope, table in coverage.items()
        for name, c in table.items()
    }
    assert all(rates[key] >= floor for key, floor in _COVERAGE_FLOOR.items()), rates
    # 영문 하나에 일본어가 여럿인 이름만 '설명된 공백'이다. 실제로 그런지 다시 본다.
    assert set(coverage["dictionary"]["items"].shared) == {
        "Ascetic Garb",
        "Golden Blade",
        "Montante",
        "Ornate Buckler",
        "Runeforged Ornate Buckler",
        "Runeforged Studded Boots",
        "Studded Boots",
    }


_SHARDS = {
    "items": "poe2-items",
    "socketables": "poe2-socketables",
    "gems": "poe2-gems",
    "passives": "poe2-passives",
}
_XHTML = "{http://www.w3.org/1999/xhtml}link"


def _sitemap_pages(seo: DbSeoService, shard: str) -> tuple[set[str], set[str]]:
    """(사이트맵의 페이지 ID, 그중 일본어 대체 링크가 있는 ID)."""
    rendered = seo.render_sitemap_shard(shard)
    assert rendered is not None, shard
    pages: set[str] = set()
    japanese: set[str] = set()
    for entry in ET.fromstring(rendered[0]).findall("{*}url"):
        url = urlsplit(entry.findtext("{*}loc") or "")
        if url.query:
            continue  # 언어별 사본은 같은 페이지다
        page = unquote(url.path.rsplit("/", 1)[1])
        pages.add(page)
        if any(link.get("hreflang") == "ja" for link in entry.findall(_XHTML)):
            japanese.add(page)
    return pages, japanese


@_REQUIRES_DB
def test_the_gate_and_the_ssr_translate_the_same_pages(
    bundle: I18nBundle, coverage: dict[str, dict[str, Coverage]]
) -> None:
    """게이트가 센 색인 페이지와 번역 판정이 SSR 사이트맵과 하나도 다르지 않다."""
    seo = DbSeoService(DbStore(), i18n_bundle=bundle, seo_locales={"ja"})
    for name, shard in _SHARDS.items():
        pages, japanese = _sitemap_pages(seo, shard)
        measured = coverage["indexed"][name]
        assert pages == measured.keys, (name, len(pages ^ measured.keys))
        assert japanese == measured.translated_keys, (
            name,
            len(japanese ^ measured.translated_keys),
        )


# --- 출시 잠금 --------------------------------------------------------------


def _release_blockers(coverage: Mapping[str, Mapping[str, Coverage]]) -> list[str]:
    blockers = _real_gate(_fixtures(), "poe2").blockers("poe2")
    for scope, table in coverage.items():
        blockers += [
            f"untranslated {scope} {name}: {len(c.gaps)} ({', '.join(c.gaps[:5])}...)"
            for name, c in table.items()
            if c.gaps
        ]
    return blockers


def _clipboard_locked() -> bool:
    """실물 EN/JA 100쌍 게이트 통과 전에는 클립보드·오버레이와 GA 승격을 반드시 잠근다."""
    spec = get_locale_spec("ja")
    return (
        spec.maturity != "ga"
        and not spec.capabilities.clipboard
        and not spec.capabilities.overlay
    )


@_REQUIRES_DB
def test_ja_stays_locked_until_the_release_gate_passes(
    coverage: dict[str, dict[str, Coverage]],
) -> None:
    blockers = _release_blockers(coverage)
    real_blockers = _real_gate(_fixtures(), "poe2").blockers("poe2")
    short = _real_gate(_fixtures(), "poe2").pairs < RELEASE_MIN_INGAME
    assert any(b.startswith("ingame poe2 pairs") for b in blockers) == short
    # 1단계(beta)에서 db/ui/seo를 한정 공개하더라도, 실물 클립보드 게이트 미충족 동안
    # clipboard·overlay는 반드시 False이고 maturity는 ga로 승격될 수 없다.
    assert not real_blockers or _clipboard_locked(), real_blockers
    # 전체 게이트(실물 100쌍 + DB 공백 0) 미충족 시 maturity는 ga가 될 수 없다.
    assert not blockers or get_locale_spec("ja").maturity != "ga", blockers
