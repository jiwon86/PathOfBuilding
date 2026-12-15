"""PoE 2 일본어(ja) 실물 인게임 클립보드 표본 수집·검증 CLI (계획서 6장 출시 게이트용).

실제 PoE 2 클라이언트에서 복사한 일본어 원문(`Ctrl+C` / `Ctrl+Alt+C`)과
동일 아이템의 영문 클라이언트 원문을 안전하게 짝지어
`pob_ai/tests/locales/ja/fixtures/`에 `"source": "ingame"` 표본으로 등록한다.

핵심 무결성 원칙:
1. `.en.txt` 정답 대응문은 절대 `ItemClipboardNormalizer` 출력에서 복사하지 않는다.
   반드시 실제 영문 클라이언트 원문에서 문서화된 결정적 규칙만 적용한다:
   - 말미 개인 보관함 메모(`Note:`) 제거
   - `Rarity: Rare`의 무작위 희귀 이름 줄을 `Rare Item`으로 치환
   - 착용 불가/화살통/주얼 안내 문구 제거(Rarity 직후 경고 블록은 구분선 포함 제거)
   - 정적 `unique_flavour` 사전(`lookup_unique_flavour`)과 완전 일치하는 고유 말미 서사 제거
   - 정적 `poe2-ja-clipboard` `baseCandidates`에서 PoB 영문 동명 베이스(`levelReq != None`,
     고유 ID 2개 이상)가 일본어 베이스명(+요구 레벨)으로 유일하게 확정되면 `Base Type Id:` 1줄 부여
2. 개인 보관함 가격 메모(`Note:` / `メモ:` / `メモ：`)는 수집·등록 시 자동 제거하며,
   중간 메모 차단 표본은 개인 문구를 `メモ: redacted`로 마스킹해 저장한다.
3. 2-pass 수집(`--phase ja` → 게임 언어 영어로 1회 전환 → `--phase en`) 완료 시
   `%TEMP%` 임시 스테이징 파일을 자동 삭제한다.
4. 등록 후 `harness.judge` 진단에서 `[DIFF]`가 발생하면 `.en.txt`를 정규화기에 맞춰
   고치거나 표본을 삭제하지 말고(선택 편향 금지), 정규화기 결함을 수정하거나
   문서화된 기준 규칙을 검토해야 한다.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Mapping
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import difflib
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Any, Literal

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pob_ai.tests.locales.harness import (  # noqa: E402
    LOCALES_DIR,
    Expectation,
    Sample,
    canonical_text,
    judge,
    load_samples,
)
from pob_ai.web.db_store import DbStore  # noqa: E402
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle  # noqa: E402
from pob_ai.web.item_clipboard_normalizer import ItemClipboardNormalizer  # noqa: E402
from pob_ai.web.item_flavour import lookup_unique_flavour  # noqa: E402
from pob_ai.web.locales.ja.clipboard import POE2_CLIPBOARD_LABELS, display_text  # noqa: E402

DEFAULT_FIXTURES_DIR = LOCALES_DIR / "ja" / "fixtures"
DEFAULT_STAGING_DIR = Path(tempfile.gettempdir()) / "pobagent_ja_ingame_staging"
TARGET_INGAME_PAIRS = 100

CopyMode = Literal["normal", "advanced"]

# 권장 수집 분포(계획서 6장: 일반·고급 복사 및 부위·희귀도 골고루 분포)
RECOMMENDED_CLASSES: tuple[str, ...] = (
    "Rings",
    "Amulets",
    "Belts",
    "Helmets",
    "Body Armours",
    "Gloves",
    "Boots",
    "One Hand Maces",
    "Two Hand Maces",
    "One Hand Swords",
    "Two Hand Swords",
    "Daggers",
    "Bows",
    "Crossbows",
    "Quarterstaves",
    "Spears",
    "Wands",
    "Staves",
    "Sceptres",
    "Shields",
    "Bucklers",
    "Foci",
    "Quivers",
    "Talismans",
)

_JA_CLASS_PREFIX = f"{display_text(POE2_CLIPBOARD_LABELS['ItemDisplayStringClass'])}:"
_JA_RARITY_PREFIX = f"{display_text(POE2_CLIPBOARD_LABELS['ItemDisplayStringRarity'])}:"
_JA_ILVL_PREFIX = f"{display_text(POE2_CLIPBOARD_LABELS['ItemDisplayStringItemLevel'])}:"
_JA_NOTE_LABEL = display_text(POE2_CLIPBOARD_LABELS["ItemDisplayStringNote"])
_JA_REQUIRES_LABEL = display_text(POE2_CLIPBOARD_LABELS["ItemRequirementsLabel"]).rstrip(":：")
_JA_LEVEL_LABEL = display_text(POE2_CLIPBOARD_LABELS["Level"])
_JA_SUPERIOR_PREFIX = display_text(POE2_CLIPBOARD_LABELS["QualityItem"]).split("{0}", 1)[0]
_JA_CANNOT_USE_RE = re.compile(
    rf"^{re.escape(display_text(POE2_CLIPBOARD_LABELS['ItemPopupCannotUseItem']))}。?$"
)

_NOTE_LINE_RE = re.compile(rf"^(?:Note|{re.escape(_JA_NOTE_LABEL)})\s*[:：].*$")
_JA_NOTE_LINE_RE = re.compile(rf"^{re.escape(_JA_NOTE_LABEL)}\s*[:：].*$")
_BASE_TYPE_ID_RE = re.compile(r"^Base Type Id:\s*.+$")

_JA_RARITY_MAP: dict[str, str] = {
    display_text(POE2_CLIPBOARD_LABELS["ItemDisplayStringNormal"]): "Normal",
    display_text(POE2_CLIPBOARD_LABELS["ItemDisplayStringMagic"]): "Magic",
    display_text(POE2_CLIPBOARD_LABELS["ItemDisplayStringRare"]): "Rare",
    display_text(POE2_CLIPBOARD_LABELS["ItemDisplayStringUnique"]): "Unique",
}

_EN_CANNOT_USE_RE = re.compile(
    r"^You cannot use this item\.?\s*Its stats will be ignored\.?$", re.IGNORECASE
)
_EN_STRIPPED_HINT_LINES = (
    _EN_CANNOT_USE_RE,
    re.compile(r"^Can only be equipped if you are wielding a Bow\.?$", re.IGNORECASE),
    re.compile(
        r"^Place into an allocated Jewel Socket on the Passive Skill Tree\."
        r"(?: Right click to remove from the Socket\.)?$",
        re.IGNORECASE,
    ),
)

_ADVANCED_HEADER_RE = re.compile(r"^\{.+\}$", re.MULTILINE)
_ADVANCED_INLINE_RANGE_RE = re.compile(r"[+-]?\d+(?:\.\d+)?\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_EN_REQ_LEVEL_RE = re.compile(r"\bLevel\s+(\d+)(?!\d)(?!\s*\(augmented\))", re.IGNORECASE)
_JA_REQ_LEVEL_RE = re.compile(
    rf"{re.escape(_JA_LEVEL_LABEL)}\s*(\d+)(?!\d)(?!\s*\(augmented\))", re.IGNORECASE
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")

_DIFF_POLICY_NOTICE = (
    "  [원칙 안내] .en.txt 정답을 정규화기 출력에 맞춰 고치거나 diff 표본을 삭제하지 마세요(선택 편향 금지).\n"
    "  정규화기 결함을 수정하거나 문서화된 기준 규칙(tests/locales/ja/README.md)을 검토하세요."
)


@dataclass(frozen=True)
class StaticBaseRow:
    """서버 전용 클립보드 사전의 정적 베이스 후보 행."""

    base_id: str
    en: str
    ja: str
    item_class: str | None
    level_req: int | None


@dataclass(frozen=True)
class StaticJaReferenceTables:
    """정규화기 없이 `poe2-ja-clipboard.json.gz`에서만 읽는 정적 대조 표."""

    # 일본어 아이템 클래스 표시명 -> 허용 영문 클래스명 집합(다의 클래스 포함)
    item_classes: Mapping[str, frozenset[str]]
    # 영문 베이스명 -> PoB에 존재하는(levelReq != None) 고유 Base Type Id 집합
    pob_ids_by_en: Mapping[str, frozenset[str]]
    # 일본어 베이스명 -> 후보 행 목록
    bases_by_ja: Mapping[str, tuple[StaticBaseRow, ...]]
    # 일본어 고유명 -> 허용 영문 고유명 집합
    uniques_by_ja: Mapping[str, frozenset[str]]


@dataclass(frozen=True)
class ClipboardMeta:
    """클립보드 원문에서 추출한 구조 메타데이터(짝짓기 정합성 대조용)."""

    lang: Literal["ja", "en"]
    item_class: str
    rarity: str
    item_level: int | None
    req_level: int | None
    copy_mode: CopyMode
    first_title: str
    base_name: str
    body_numbers: Counter[str]


@dataclass(frozen=True)
class PairValidation:
    """일본어·영문 실물 원문 짝짓기 정합성 검증 결과."""

    ok: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class RegisteredSample:
    """manifest.json에 등록된 실물 표본 요약."""

    sample_id: str
    ja_path: Path
    en_path: Path | None
    adjustments: tuple[str, ...]
    normalizer_verdict: str
    normalizer_detail: str = ""
    normalizer_diff: str = ""


def _norm_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _split_sections(text: str) -> list[list[str]]:
    """`--------` 구분선 기준으로 섹션 목록을 분리한다."""
    normalized = _norm_newlines(text).strip("\n")
    sections: list[list[str]] = [[]]
    for line in normalized.split("\n"):
        if line.strip() == "--------":
            sections.append([])
        else:
            sections[-1].append(line.rstrip())
    return sections


def _join_sections(sections: list[list[str]]) -> str:
    return "\n--------\n".join("\n".join(sec) for sec in sections)


def strip_trailing_note(text: str) -> tuple[str, bool]:
    """마지막 섹션이 개인 보관함 메모(`Note:` / `メモ:` / `メモ：`)인 경우만 제거한다."""
    sections = _split_sections(text)
    if len(sections) < 2:
        return text, False
    last = [line.strip() for line in sections[-1] if line.strip()]
    if len(last) == 1 and _NOTE_LINE_RE.match(last[0]):
        return _join_sections(sections[:-1]) + "\n", True
    return text, False


def redact_mid_item_notes(text: str) -> tuple[str, bool]:
    """차단 표본의 중간 `メモ:`/`メモ：` 개인 문구를 고정 문자열로 치환한다."""
    changed = False
    out_lines: list[str] = []
    for line in _norm_newlines(text).split("\n"):
        stripped = line.strip()
        if _JA_NOTE_LINE_RE.match(stripped) and stripped != f"{_JA_NOTE_LABEL}: redacted":
            out_lines.append(f"{_JA_NOTE_LABEL}: redacted")
            changed = True
        else:
            out_lines.append(line.rstrip())
    if not changed:
        return text, False
    return "\n".join(out_lines).rstrip("\n") + "\n", True


def has_remaining_note_line(text: str) -> bool:
    """말미 메모 제거 후 본문 중간에 개인 `Note:` / `メモ:` / `メモ：` 줄이 남아 있는지 검사한다."""
    return any(_NOTE_LINE_RE.match(line.strip()) for line in _norm_newlines(text).split("\n"))


def _extract_body_numbers(body_lines: list[str], *, rarity: str, title: str) -> Counter[str]:
    """헤더 이름·Base Type Id·고유 서사·메모를 제외한 본문 숫자 멀티셋을 추출한다."""
    sections = _split_sections("\n".join(body_lines)) if body_lines else []
    if rarity == "Unique" and len(sections) >= 2 and title:
        flavour = lookup_unique_flavour("poe2", {"rarity": "Unique", "title": title})
        if flavour:
            tail = [line.strip() for line in sections[-1] if line.strip()]
            if tail and tail == [line.strip() for line in flavour[0] if line.strip()]:
                sections.pop()

    counts: Counter[str] = Counter()
    for sec in sections:
        for line in sec:
            s = line.strip()
            if not s or _NOTE_LINE_RE.match(s) or _BASE_TYPE_ID_RE.match(s):
                continue
            counts.update(_NUMBER_RE.findall(s))
    return counts


def inspect_clipboard_meta(text: str) -> ClipboardMeta | None:
    """PoE 2 일본어 또는 영문 아이템 클립보드의 헤더·희귀도·iLvl·복사 모드·숫자 묶음을 판별한다."""
    cleaned, _ = strip_trailing_note(text)
    normalized = _norm_newlines(cleaned)
    raw_lines = [line.rstrip() for line in normalized.split("\n")]
    nonempty_idx = [i for i, line in enumerate(raw_lines) if line.strip()]
    if len(nonempty_idx) < 3:
        return None

    first_line = raw_lines[nonempty_idx[0]].strip()
    second_line = raw_lines[nonempty_idx[1]].strip()
    lang: Literal["ja", "en"] | None = None
    item_class = ""
    rarity = ""
    cannot_use_re: re.Pattern[str]

    if first_line.startswith(_JA_CLASS_PREFIX) and second_line.startswith(_JA_RARITY_PREFIX):
        lang = "ja"
        item_class = first_line[len(_JA_CLASS_PREFIX) :].strip()
        raw_rarity = second_line[len(_JA_RARITY_PREFIX) :].strip()
        rarity = _JA_RARITY_MAP.get(raw_rarity, raw_rarity)
        cannot_use_re = _JA_CANNOT_USE_RE
    elif first_line.startswith("Item Class:") and second_line.startswith("Rarity:"):
        lang = "en"
        item_class = first_line[len("Item Class:") :].strip()
        rarity = second_line[len("Rarity:") :].strip()
        cannot_use_re = _EN_CANNOT_USE_RE
    else:
        return None

    # Rarity 직후 구분선·착용 불가 경고 줄은 모두 건너뛴 뒤 이름·베이스 줄을 읽는다.
    pos = nonempty_idx[1] + 1
    while pos < len(raw_lines):
        s = raw_lines[pos].strip()
        if not s or s == "--------" or cannot_use_re.match(s):
            pos += 1
            continue
        break

    header_tail: list[str] = []
    while pos < len(raw_lines):
        s = raw_lines[pos].strip()
        if s == "--------":
            pos += 1
            break
        if s and not _BASE_TYPE_ID_RE.match(s):
            header_tail.append(s)
        pos += 1
    if not header_tail:
        return None

    first_title = header_tail[0]
    if rarity in ("Rare", "Unique") and len(header_tail) >= 2:
        base_name = header_tail[1]
    else:
        base_name = header_tail[0]
        if lang == "ja" and _JA_SUPERIOR_PREFIX and base_name.startswith(_JA_SUPERIOR_PREFIX):
            base_name = base_name[len(_JA_SUPERIOR_PREFIX) :].strip()
        elif lang == "en" and base_name.startswith("Superior "):
            base_name = base_name[len("Superior ") :].strip()

    body_lines = raw_lines[pos:]
    item_level: int | None = None
    req_level: int | None = None
    for line in body_lines:
        s = line.strip()
        if lang == "ja":
            if item_level is None and s.startswith(_JA_ILVL_PREFIX):
                m = re.search(r"\d+", s[len(_JA_ILVL_PREFIX) :])
                if m:
                    item_level = int(m.group(0))
            if req_level is None and s.startswith(_JA_REQUIRES_LABEL):
                m = _JA_REQ_LEVEL_RE.search(s)
                if m:
                    req_level = int(m.group(1))
        else:
            if item_level is None and s.startswith("Item Level:"):
                m = re.search(r"\d+", s[len("Item Level:") :])
                if m:
                    item_level = int(m.group(0))
            if req_level is None and s.startswith("Requires:"):
                m = _EN_REQ_LEVEL_RE.search(s)
                if m:
                    req_level = int(m.group(1))

    # CRLF가 정규화된 문자열에서 고급 복사 헤더와 인라인 범위 표기를 모두 확인한다.
    is_advanced = bool(
        _ADVANCED_HEADER_RE.search(normalized) or _ADVANCED_INLINE_RANGE_RE.search(normalized)
    )
    copy_mode: CopyMode = "advanced" if is_advanced else "normal"
    body_numbers = _extract_body_numbers(body_lines, rarity=rarity, title=first_title)
    return ClipboardMeta(
        lang=lang,
        item_class=item_class,
        rarity=rarity,
        item_level=item_level,
        req_level=req_level,
        copy_mode=copy_mode,
        first_title=first_title,
        base_name=base_name,
        body_numbers=body_numbers,
    )


@lru_cache(maxsize=4)
def load_static_ja_tables(bundle_dir: Path = DEFAULT_BUNDLE_DIR) -> StaticJaReferenceTables:
    """`poe2-ja-clipboard.json.gz`의 정적 테이블을 로드한다(오류 시 조용히 무시하지 않고 fail-loud)."""
    clip = I18nBundle(bundle_dir).clipboard_dictionary("poe2", "ja")
    raw_classes = clip["itemClasses"]
    if not isinstance(raw_classes, list) or not raw_classes:
        raise ValueError("poe2-ja-clipboard itemClasses 테이블이 비어 있거나 리스트 형식이 아닙니다.")
    classes_grouped: dict[str, set[str]] = defaultdict(set)
    for row in raw_classes:
        ja_name = str(row["ja"]).strip()
        en_name = str(row["en"]).strip()
        if ja_name and en_name:
            classes_grouped[ja_name].add(en_name)

    pob_ids_by_en: dict[str, set[str]] = defaultdict(set)
    bases_by_ja: dict[str, list[StaticBaseRow]] = defaultdict(list)
    for row in clip["baseCandidates"]:
        base_id = str(row["id"]).strip()
        en_name = str(row["en"]).strip()
        ja_name = str(row["ja"]).strip()
        item_class = row.get("itemClass")
        level_req = row.get("levelReq")
        if level_req is not None:
            pob_ids_by_en[en_name].add(base_id)
        if item_class is not None and ja_name and en_name:
            bases_by_ja[ja_name].append(
                StaticBaseRow(
                    base_id=base_id,
                    en=en_name,
                    ja=ja_name,
                    item_class=str(item_class),
                    level_req=int(level_req) if level_req is not None else None,
                )
            )

    uniques_by_ja: dict[str, set[str]] = defaultdict(set)
    for row in clip["uniques"]:
        ja_name = str(row["ja"]).strip()
        en_name = str(row["en"]).strip()
        if ja_name and en_name:
            uniques_by_ja[ja_name].add(en_name)

    return StaticJaReferenceTables(
        item_classes={k: frozenset(v) for k, v in classes_grouped.items()},
        pob_ids_by_en={k: frozenset(v) for k, v in pob_ids_by_en.items()},
        bases_by_ja={k: tuple(v) for k, v in bases_by_ja.items()},
        uniques_by_ja={k: frozenset(v) for k, v in uniques_by_ja.items()},
    )


def resolve_static_base_type_id(
    tables: StaticJaReferenceTables,
    *,
    en_base: str,
    ja_base: str | None,
    en_item_class: str | None = None,
    req_level: int | None = None,
) -> str | None:
    """PoB 영문 동명 베이스(`levelReq != None`, ID 2개 이상)의 정적 `Base Type Id`를 결정적으로 찾는다.

    정규화기를 호출하지 않고 공식 클립보드 사전 `baseCandidates`만 사용한다.
    유일하게 확정되지 않으면 추측하지 않고 `None`을 반환한다.
    """
    if not ja_base:
        return None
    pob_ids = tables.pob_ids_by_en.get(en_base)
    if not pob_ids or len(pob_ids) <= 1:
        return None

    candidates = [
        row
        for row in tables.bases_by_ja.get(ja_base, ())
        if row.en == en_base and row.level_req is not None
    ]
    if en_item_class and len(candidates) > 1:
        by_class = [row for row in candidates if row.item_class == en_item_class]
        if by_class:
            candidates = by_class
    if req_level is not None and len(candidates) > 1:
        by_level = [row for row in candidates if row.level_req == req_level]
        if by_level:
            candidates = by_level

    unique_ids = {row.base_id for row in candidates}
    return next(iter(unique_ids)) if len(unique_ids) == 1 else None


def check_pair_compatibility(
    ja_meta: ClipboardMeta,
    en_meta: ClipboardMeta,
    tables: StaticJaReferenceTables,
) -> PairValidation:
    """짝지으려는 일본어·영문 실물 원문이 실제로 같은 아이템인지 구조·이름·숫자 묶음을 대조한다."""
    warnings: list[str] = []
    if ja_meta.lang != "ja":
        warnings.append(f"일본어 원문이 아닙니다(감지: {ja_meta.lang})")
    if en_meta.lang != "en":
        warnings.append(f"영문 원문이 아닙니다(감지: {en_meta.lang})")
    if ja_meta.rarity != en_meta.rarity:
        warnings.append(f"희귀도 불일치: JA={ja_meta.rarity} vs EN={en_meta.rarity}")
    if ja_meta.copy_mode != en_meta.copy_mode:
        warnings.append(
            f"복사 모드 불일치: JA={ja_meta.copy_mode} vs EN={en_meta.copy_mode}"
        )
    if (
        ja_meta.item_level is not None
        and en_meta.item_level is not None
        and ja_meta.item_level != en_meta.item_level
    ):
        warnings.append(
            f"아이템 레벨 불일치: JA={ja_meta.item_level} vs EN={en_meta.item_level}"
        )

    allowed_en_classes = tables.item_classes.get(ja_meta.item_class)
    if not allowed_en_classes:
        warnings.append(f"일본어 아이템 종류 미등록: {ja_meta.item_class}")
    elif en_meta.item_class not in allowed_en_classes:
        allowed_str = "/".join(sorted(allowed_en_classes))
        warnings.append(
            f"아이템 종류 불일치: JA={ja_meta.item_class}({allowed_str}) vs EN={en_meta.item_class}"
        )

    # 같은 탭의 동레벨·동희귀도 희귀 아이템 오짝짓기를 막기 위해 본문 숫자 멀티셋을 대조한다.
    if ja_meta.body_numbers != en_meta.body_numbers:
        only_ja = dict(ja_meta.body_numbers - en_meta.body_numbers)
        only_en = dict(en_meta.body_numbers - ja_meta.body_numbers)
        warnings.append(
            f"본문 수치 묶음 불일치: JA에만={only_ja or '{}'}, EN에만={only_en or '{}'}"
        )

    # 베이스명 대응 검증(Normal·Rare·Unique 공통; Magic은 접사가 붙어 별도 처리)
    if ja_meta.rarity != "Magic":
        base_rows = tables.bases_by_ja.get(ja_meta.base_name, ())
        if base_rows:
            allowed_en_bases = {row.en for row in base_rows}
            if en_meta.base_name not in allowed_en_bases:
                warnings.append(
                    f"베이스명 불일치: JA={ja_meta.base_name}({', '.join(sorted(allowed_en_bases))}) "
                    f"vs EN={en_meta.base_name}"
                )

    # 고유 아이템 이름 대응 검증
    if ja_meta.rarity == "Unique":
        allowed_uniques = tables.uniques_by_ja.get(ja_meta.first_title)
        if allowed_uniques and en_meta.first_title not in allowed_uniques:
            warnings.append(
                f"고유명 불일치: JA={ja_meta.first_title}({', '.join(sorted(allowed_uniques))}) "
                f"vs EN={en_meta.first_title}"
            )

    return PairValidation(ok=not warnings, warnings=tuple(warnings))


def format_en_reference(
    en_raw: str,
    *,
    ja_meta: ClipboardMeta | None = None,
    tables: StaticJaReferenceTables | None = None,
) -> tuple[str, tuple[str, ...]]:
    """실제 영문 PoE 2 클라이언트 원문에서 정규화 정답(`.en.txt`) 기준을 결정적으로 생성한다.

    주의: 이 함수는 절대 `ItemClipboardNormalizer`를 호출하지 않는다.
    오직 `tests/locales/ja/README.md`에 문서화된 정적 규칙만 적용한다:
    1) 말미 개인 `Note:` 섹션 제거
    2) `Rarity:` 직후 `--------` + 착용 불가 경고 블록 제거
    3) `Rarity: Rare`의 무작위 희귀 이름 줄을 `Rare Item`으로 치환
    4) 본문의 착용 불가/활 전용 화살통/주얼 소켓 안내 문구 제거(구분선 유지)
    5) `Rarity: Unique`의 정적 사전(`lookup_unique_flavour`)과 완전 일치하는 말미 서사 제거
    6) PoB 영문 동명 베이스(`levelReq != None`, ID 2개 이상)가 `ja_meta`와 정적 `baseCandidates`로
       유일하게 확정되면 `Base Type Id:` 1줄 부여
    """
    adjustments: list[str] = []
    cleaned, stripped_note = strip_trailing_note(en_raw)
    if stripped_note:
        adjustments.append("말미 Note 제거")

    lines = [line.rstrip() for line in _norm_newlines(cleaned).strip("\n").split("\n")]
    nonempty = [i for i, line in enumerate(lines) if line.strip()]
    if len(nonempty) < 3:
        return "\n".join(lines).rstrip("\n") + "\n", tuple(adjustments)

    class_idx, rarity_idx = nonempty[0], nonempty[1]
    en_item_class = (
        lines[class_idx].strip()[len("Item Class:") :].strip()
        if lines[class_idx].strip().startswith("Item Class:")
        else ""
    )
    rarity = (
        lines[rarity_idx].strip()[len("Rarity:") :].strip()
        if lines[rarity_idx].strip().startswith("Rarity:")
        else ""
    )

    # Rarity 직후 구분선·착용 불가 경고 줄은 각 줄을 빈 줄로 치환해 원본 줄 구조를 보존한다.
    pos = rarity_idx + 1
    leading_cleared = 0
    while pos < len(lines):
        s = lines[pos].strip()
        if s == "--------" or _EN_CANNOT_USE_RE.match(s):
            lines[pos] = ""
            leading_cleared += 1
            pos += 1
            continue
        if not s:
            pos += 1
            continue
        break
    if leading_cleared:
        adjustments.append("Rarity 직후 착용 불가 경고 제거")

    # 헤더 이름·베이스 구간(다음 구분선 직전) 위치를 찾는다.
    header_indices: list[int] = []
    scan = pos
    while scan < len(lines) and lines[scan].strip() != "--------":
        if lines[scan].strip():
            header_indices.append(scan)
        scan += 1
    body_start = scan

    unique_name = ""
    if rarity == "Rare" and len(header_indices) >= 2:
        title_idx = header_indices[0]
        if lines[title_idx].strip() != "Rare Item":
            lines[title_idx] = "Rare Item"
            adjustments.append("희귀 이름 -> Rare Item")
        base_idx: int | None = header_indices[1]
    elif rarity == "Unique" and len(header_indices) >= 2:
        unique_name = lines[header_indices[0]].strip()
        base_idx = header_indices[1]
    elif header_indices:
        base_idx = header_indices[0]
    else:
        base_idx = None

    # 동명 베이스 정적 `Base Type Id:` 부여 (수정되지 않은 요구 레벨만 근거로 사용)
    has_base_id = any(_BASE_TYPE_ID_RE.match(lines[i].strip()) for i in header_indices)
    if not has_base_id and base_idx is not None and ja_meta is not None and tables is not None:
        en_base_line = lines[base_idx].strip()
        en_base = (
            en_base_line[len("Superior ") :].strip()
            if en_base_line.startswith("Superior ")
            else en_base_line
        )
        req_level = ja_meta.req_level
        if req_level is None:
            for line in lines[body_start:]:
                if line.strip().startswith("Requires:"):
                    m = _EN_REQ_LEVEL_RE.search(line)
                    if m:
                        req_level = int(m.group(1))
                        break
        resolved_id = resolve_static_base_type_id(
            tables,
            en_base=en_base,
            ja_base=ja_meta.base_name,
            en_item_class=en_item_class or None,
            req_level=req_level,
        )
        if resolved_id:
            lines.insert(base_idx + 1, f"Base Type Id: {resolved_id}")
            body_start += 1
            adjustments.append("동명 베이스 Base Type Id 부여")

    # 본문의 착용 불가/활 전용 화살통/주얼 안내 문구를 빈 줄로 치환한다(구분선 유지).
    removed_hints = 0
    for idx in range(body_start, len(lines)):
        if any(pat.match(lines[idx].strip()) for pat in _EN_STRIPPED_HINT_LINES):
            lines[idx] = ""
            removed_hints += 1
    if removed_hints:
        adjustments.append(f"클라이언트 안내 문구 {removed_hints}줄 제거")

    # 고유 아이템 말미의 검증된 플레이버 텍스트 섹션 제거(flavour[0] 줄 목록과 완전 일치 시에만)
    if rarity == "Unique" and unique_name:
        flavour = lookup_unique_flavour("poe2", {"rarity": "Unique", "title": unique_name})
        if flavour:
            en_flavour_lines = [line.strip() for line in flavour[0] if line.strip()]
            last_sep = next(
                (i for i in range(len(lines) - 1, body_start - 1, -1) if lines[i].strip() == "--------"),
                None,
            )
            if last_sep is not None and en_flavour_lines:
                tail_lines = [line.strip() for line in lines[last_sep + 1 :] if line.strip()]
                if tail_lines == en_flavour_lines:
                    lines = lines[:last_sep]
                    adjustments.append("검증된 고유 서사 제거")

    formatted = "\n".join(lines).rstrip("\n") + "\n"
    return formatted, tuple(adjustments)


def _slugify(value: str) -> str:
    slug = _SLUG_RE.sub("-", value.lower()).strip("-")
    return slug or "item"


def _next_sample_id(
    existing_ids: set[str],
    *,
    en_class: str,
    rarity: str,
    copy_mode: CopyMode,
) -> str:
    prefix = f"ingame-poe2-{_slugify(en_class)}-{_slugify(rarity)}-{copy_mode}"
    seq = 1
    while True:
        candidate = f"{prefix}-{seq:03d}"
        if candidate not in existing_ids:
            return candidate
        seq += 1


def _load_manifest_dict(fixtures_dir: Path) -> dict[str, Any]:
    manifest_path = fixtures_dir / "manifest.json"
    return dict(json.loads(manifest_path.read_text(encoding="utf-8")))


def _save_manifest_dict(fixtures_dir: Path, data: dict[str, Any]) -> None:
    """임시 파일 작성 후 atomic replace로 manifest.json 손상을 방지한다."""
    manifest_path = fixtures_dir / "manifest.json"
    tmp_path = fixtures_dir / ".manifest.json.tmp"
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp_path, manifest_path)


def _existing_ingame_keys(fixtures_dir: Path) -> set[tuple[str, str]]:
    samples = load_samples(fixtures_dir.name, fixtures_dir.parent)
    return {
        (canonical_text(s.raw), canonical_text(s.english or ""))
        for s in samples
        if s.source == "ingame"
    }


def _evaluate_with_harness(
    sample: Sample,
    *,
    bundle_dir: Path = DEFAULT_BUNDLE_DIR,
) -> tuple[str, str, str]:
    """등록 직후 저장된 Sample 그대로 `harness.judge`로 채점해 진단을 반환한다(정답 수정 금지)."""
    normalizer = ItemClipboardNormalizer(
        I18nBundle(bundle_dir),
        db_store=DbStore(),
        clipboard_languages=lambda lang: lang in ("en", "ko", "ja"),
    )
    result = normalizer.normalize(sample.game, sample.raw)
    outcome = judge(sample, result)
    diff = ""
    if (
        sample.expect.status != "blocked"
        and outcome.verdict != "exact"
        and isinstance(result.get("normalizedRaw"), str)
    ):
        expected = canonical_text(sample.english or "")
        got = canonical_text(result["normalizedRaw"])
        diff = "\n".join(
            difflib.unified_diff(
                expected.splitlines(),
                got.splitlines(),
                fromfile="en_ref(실물 영문 기준)",
                tofile="normalizer(현재 정규화 출력)",
                lineterm="",
            )
        )
    return outcome.verdict, outcome.detail, diff


def register_ingame_pair(
    ja_raw: str,
    en_raw: str | None,
    *,
    fixtures_dir: Path = DEFAULT_FIXTURES_DIR,
    bundle_dir: Path = DEFAULT_BUNDLE_DIR,
    expect_blocked: str | None = None,
    reason_code: str | None = None,
    requires_db: bool | None = None,
    note: str = "",
    allow_mismatch: bool = False,
) -> RegisteredSample:
    """실물 일본어·영문 원문 쌍을 검증·정리하고 `fixtures/manifest.json`에 등록한다."""
    tables = load_static_ja_tables(bundle_dir)
    ja_clean, ja_note_stripped = strip_trailing_note(ja_raw)
    ja_meta = inspect_clipboard_meta(ja_clean)
    if ja_meta is None or ja_meta.lang != "ja":
        raise ValueError("유효한 PoE 2 일본어 아이템 클립보드 원문이 아닙니다.")

    adjustments: list[str] = []
    if ja_note_stripped:
        adjustments.append("JA 말미 メモ 제거")

    if expect_blocked is not None:
        ja_clean, redacted_mid = redact_mid_item_notes(ja_clean)
        if redacted_mid:
            adjustments.append("중간 메모 개인정보 마스킹")
    else:
        if has_remaining_note_line(ja_clean):
            raise ValueError(
                "본문 중간에 개인 메모(メモ/Note)가 포함된 원문은 일반 표본으로 저장할 수 없습니다. "
                "의도적 차단 표본이면 `--import-blocked --expect-blocked other`를 사용하세요."
            )
        if ja_meta.rarity == "Magic":
            raise ValueError(
                "매직 아이템은 현재 1차 일본어 정규화기에서 차단(unrecognized_base) 대상입니다. "
                "통과 표본(100쌍)으로 등록하지 말고 `--import-blocked --expect-blocked unrecognized_base`를 사용하세요."
            )

    en_ref: str | None = None
    allowed_classes = tables.item_classes.get(ja_meta.item_class, frozenset())
    en_class_for_id = sorted(allowed_classes)[0] if allowed_classes else ja_meta.item_class

    if expect_blocked is None:
        if not en_raw:
            raise ValueError("통과 기대 표본에는 실제 영문 클라이언트 원문이 필요합니다.")
        en_clean, _ = strip_trailing_note(en_raw)
        if has_remaining_note_line(en_clean):
            raise ValueError(
                "영문 원문 본문 중간에 개인 Note 줄이 남아 있어 일반 표본으로 저장할 수 없습니다."
            )
        en_meta = inspect_clipboard_meta(en_clean)
        if en_meta is None or en_meta.lang != "en":
            raise ValueError("유효한 PoE 2 영문 아이템 클립보드 원문이 아닙니다.")
        validation = check_pair_compatibility(ja_meta, en_meta, tables)
        if not validation.ok and not allow_mismatch:
            raise ValueError("짝짓기 정합성 오류: " + "; ".join(validation.warnings))
        en_class_for_id = en_meta.item_class
        en_ref, en_adj = format_en_reference(en_raw, ja_meta=ja_meta, tables=tables)
        adjustments.extend(en_adj)
    elif en_raw:
        en_clean, _ = strip_trailing_note(en_raw)
        en_meta = inspect_clipboard_meta(en_clean)
        if en_meta and en_meta.lang == "en":
            en_class_for_id = en_meta.item_class

    pair_key = (canonical_text(ja_clean), canonical_text(en_ref or ""))
    if pair_key in _existing_ingame_keys(fixtures_dir):
        raise ValueError("이미 동일한 실물 표본 쌍이 fixtures/manifest.json에 등록되어 있습니다.")

    manifest = _load_manifest_dict(fixtures_dir)
    existing_ids = {str(item["id"]) for item in manifest.get("samples", [])}
    sample_id = _next_sample_id(
        existing_ids,
        en_class=en_class_for_id,
        rarity=ja_meta.rarity,
        copy_mode=ja_meta.copy_mode,
    )

    ja_text_saved = _norm_newlines(ja_clean).rstrip("\n") + "\n"
    ja_file = f"{sample_id}.txt"
    ja_path = fixtures_dir / ja_file
    ja_path.write_text(ja_text_saved, encoding="utf-8", newline="\n")

    # DB가 필요한 표본은 고유 아이템(베이스 검증)뿐이므로 기본값을 희귀도에 맞춰 최소화한다.
    resolved_requires_db = (ja_meta.rarity == "Unique") if requires_db is None else requires_db

    en_path: Path | None = None
    entry: dict[str, Any] = {
        "id": sample_id,
        "game": "poe2",
        "source": "ingame",
        "clipboard": ja_file,
    }
    if en_ref is not None:
        en_file = f"{sample_id}.en.txt"
        en_path = fixtures_dir / en_file
        en_path.write_text(en_ref, encoding="utf-8", newline="\n")
        entry["english"] = en_file
        entry["expect"] = {"detectedLang": "ja", "status": "ok"}
        expect_obj = Expectation(detected_lang="ja", status="ok")
    else:
        expect_dict: dict[str, Any] = {
            "detectedLang": "ja",
            "status": "blocked",
            "blockCategory": expect_blocked,
        }
        if reason_code:
            expect_dict["reasonCode"] = reason_code
        entry["expect"] = expect_dict
        expect_obj = Expectation(
            detected_lang="ja",
            status="blocked",
            block_category=expect_blocked,
            reason_code=reason_code,
        )

    if resolved_requires_db:
        entry["requiresDb"] = True

    note_parts = [part for part in (note.strip(), ", ".join(adjustments)) if part]
    if note_parts:
        entry["note"] = " | ".join(note_parts)

    manifest["samples"].append(entry)
    _save_manifest_dict(fixtures_dir, manifest)

    saved_sample = Sample(
        folder=fixtures_dir.name,
        id=sample_id,
        game="poe2",
        source="ingame",
        raw=ja_text_saved,
        expect=expect_obj,
        english=en_ref,
        requires_db=resolved_requires_db,
    )
    verdict, detail, diff = _evaluate_with_harness(saved_sample, bundle_dir=bundle_dir)
    return RegisteredSample(
        sample_id=sample_id,
        ja_path=ja_path,
        en_path=en_path,
        adjustments=tuple(adjustments),
        normalizer_verdict=verdict,
        normalizer_detail=detail,
        normalizer_diff=diff,
    )


def summarize_status(fixtures_dir: Path = DEFAULT_FIXTURES_DIR) -> dict[str, Any]:
    """현재 `fixtures/manifest.json`의 실물 표본 수집 현황을 집계한다."""
    samples: list[Sample] = load_samples(fixtures_dir.name, fixtures_dir.parent)
    ingame_poe2 = [s for s in samples if s.source == "ingame" and s.game == "poe2"]
    constructed_poe2 = [s for s in samples if s.source == "constructed" and s.game == "poe2"]

    unique_supported: dict[tuple[str, str], Sample] = {}
    blocked_ingame: list[Sample] = []
    for sample in ingame_poe2:
        if sample.expect.status == "blocked":
            blocked_ingame.append(sample)
        else:
            unique_supported.setdefault(
                (canonical_text(sample.raw), canonical_text(sample.english or "")),
                sample,
            )

    by_class: Counter[str] = Counter()
    by_rarity: Counter[str] = Counter()
    by_mode: Counter[str] = Counter()
    for sample in unique_supported.values():
        meta = inspect_clipboard_meta(sample.english or sample.raw)
        if meta:
            by_class[meta.item_class] += 1
            by_rarity[meta.rarity] += 1
            by_mode[meta.copy_mode] += 1

    missing_classes = [cls for cls in RECOMMENDED_CLASSES if by_class[cls] == 0]
    return {
        "targetPairs": TARGET_INGAME_PAIRS,
        "constructedCount": len(constructed_poe2),
        "ingameSupportedPairs": len(unique_supported),
        "remainingPairs": max(0, TARGET_INGAME_PAIRS - len(unique_supported)),
        "ingameBlockedCount": len(blocked_ingame),
        "byCopyMode": dict(by_mode),
        "byRarity": dict(by_rarity),
        "byClass": dict(by_class),
        "missingRecommendedClasses": missing_classes,
    }


def _read_windows_clipboard() -> str | None:
    """외부 패키지 없이 Win64 안전 HANDLE 폭으로 Windows 클립보드 UTF-16 텍스트를 읽는다."""
    if sys.platform != "win32":
        raise RuntimeError("실시간 클립보드 감시는 Windows 환경에서만 지원됩니다.")
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    cf_unicodetext = 13
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(cf_unicodetext)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _staging_index_path(staging_dir: Path) -> Path:
    return staging_dir / "staged_ja.json"


def _load_staging(staging_dir: Path) -> list[dict[str, Any]]:
    idx_path = _staging_index_path(staging_dir)
    if not idx_path.is_file():
        return []
    return list(json.loads(idx_path.read_text(encoding="utf-8")))


def _save_staging(staging_dir: Path, items: list[dict[str, Any]]) -> None:
    staging_dir.mkdir(parents=True, exist_ok=True)
    idx_path = _staging_index_path(staging_dir)
    tmp_path = staging_dir / ".staged_ja.json.tmp"
    tmp_path.write_text(
        json.dumps(items, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp_path, idx_path)


def _cleanup_staging_if_complete(staging_dir: Path, items: list[dict[str, Any]]) -> bool:
    """모든 임시 표본의 짝짓기가 완료되면 %TEMP% 스테이징 파일을 삭제한다."""
    if any(not item.get("paired") for item in items):
        return False
    idx_path = _staging_index_path(staging_dir)
    if idx_path.is_file():
        idx_path.unlink()
    try:
        staging_dir.rmdir()
    except OSError:
        pass
    return True


def run_phase_ja(
    *,
    staging_dir: Path,
    fixtures_dir: Path,
    poll_sec: float = 0.35,
) -> None:
    """Pass 1: 일본어 PoE 2 클라이언트에서 아이템을 순서대로 Ctrl+C / Ctrl+Alt+C로 수집한다."""
    tables = load_static_ja_tables()
    staged = _load_staging(staging_dir)
    seen_ja = {canonical_text(item["raw"]) for item in staged}
    seen_ja.update(raw for raw, _ in _existing_ingame_keys(fixtures_dir))

    print(
        f"[Pass 1: 일본어 수집] 현재 임시 보관 {len(staged)}건. "
        "PoE 2 일본어 화면에서 일반·희귀·고유 장비마다 Ctrl+C 또는 Ctrl+Alt+C를 누르세요. (종료: Ctrl+C)"
    )
    last_clip = _read_windows_clipboard() or ""
    try:
        while True:
            time.sleep(poll_sec)
            clip = _read_windows_clipboard()
            if not clip or clip == last_clip:
                continue
            last_clip = clip
            clean, note_stripped = strip_trailing_note(clip)
            if has_remaining_note_line(clean):
                print("  [중간 메모 거부] 본문 중간에 メモ/Note 줄이 남아 있어 개인정보 보호를 위해 저장하지 않습니다.")
                continue
            meta = inspect_clipboard_meta(clean)
            if meta is None or meta.lang != "ja":
                continue
            if meta.rarity == "Magic":
                print(
                    f"  [매직 건너뜀] {meta.first_title} — 매직은 1차 차단 대상입니다. "
                    "차단 표본 등록은 `--import-blocked --expect-blocked unrecognized_base`를 사용하세요."
                )
                continue
            key = canonical_text(clean)
            if key in seen_ja:
                print(f"  [중복 건너뜀] {meta.first_title} ({meta.item_class}, {meta.copy_mode})")
                continue
            seen_ja.add(key)
            idx = len(staged) + 1
            allowed = tables.item_classes.get(meta.item_class, frozenset())
            en_cls = "/".join(sorted(allowed)) if allowed else meta.item_class
            staged.append(
                {
                    "index": idx,
                    "raw": clean,
                    "itemClassJa": meta.item_class,
                    "itemClassEn": en_cls,
                    "rarity": meta.rarity,
                    "itemLevel": meta.item_level,
                    "copyMode": meta.copy_mode,
                    "title": meta.first_title,
                    "paired": False,
                }
            )
            _save_staging(staging_dir, staged)
            note_msg = " (メモ 제거)" if note_stripped else ""
            print(
                f"  [#{idx:03d} 저장] {en_cls} | {meta.rarity} | {meta.copy_mode} | "
                f"iLvl {meta.item_level or '-'} | {meta.first_title}{note_msg}"
            )
    except KeyboardInterrupt:
        print(f"\n[Pass 1 종료] 총 {len(staged)}건 보관 완료 ({staging_dir}).")
        print("이제 PoE 2 언어 설정을 English로 1회 변경한 뒤 `--phase en`을 실행하세요.")


def _sync_already_registered_staged(
    staged: list[dict[str, Any]], fixtures_dir: Path
) -> int:
    """이전 실행에서 manifest 저장 직후 중단된 항목이 이미 등록되어 있으면 paired로 동기화한다."""
    registered_by_ja: dict[str, str] = {
        canonical_text(s.raw): s.id
        for s in load_samples(fixtures_dir.name, fixtures_dir.parent)
        if s.source == "ingame"
    }
    synced = 0
    for item in staged:
        if item.get("paired"):
            continue
        matched_id = registered_by_ja.get(canonical_text(item["raw"]))
        if matched_id:
            item["paired"] = True
            item["sampleId"] = matched_id
            synced += 1
    return synced


def run_phase_en(
    *,
    staging_dir: Path,
    fixtures_dir: Path,
    poll_sec: float = 0.35,
) -> None:
    """Pass 2: 영문 PoE 2 클라이언트에서 보관된 일본어 아이템과 같은 순서로 짝지어 등록한다."""
    tables = load_static_ja_tables()
    staged = _load_staging(staging_dir)
    synced = _sync_already_registered_staged(staged, fixtures_dir)
    if synced:
        _save_staging(staging_dir, staged)
        print(f"[재개 동기화] 이미 manifest에 등록된 표본 {synced}건을 paired로 동기화했습니다.")
    pending = [item for item in staged if not item.get("paired")]
    if not pending:
        if staged and _cleanup_staging_if_complete(staging_dir, staged):
            print(f"모든 표본 짝짓기가 완료되어 임시 스테이징({staging_dir})을 정리했습니다.")
        else:
            print("짝지을 일본어 임시 표본이 없습니다. 먼저 `--phase ja`로 수집하세요.")
        return

    print(
        f"[Pass 2: 영문 짝짓기] 대기 중 {len(pending)}건. "
        "안내되는 아이템을 PoE 2 영문 화면에서 같은 모드(Ctrl+C / Ctrl+Alt+C)로 복사하세요. (종료: Ctrl+C)"
    )
    last_clip = _read_windows_clipboard() or ""

    try:
        for item in pending:
            ja_meta = inspect_clipboard_meta(item["raw"])
            if ja_meta is None:
                continue
            print(
                f"\n▶ 대상 #{item['index']:03d}: {item['itemClassEn']} | {item['rarity']} | "
                f"{item['copyMode'].upper()} | iLvl {item['itemLevel'] or '-'} | {item['title']}"
            )
            while True:
                time.sleep(poll_sec)
                clip = _read_windows_clipboard()
                if not clip or clip == last_clip:
                    continue
                last_clip = clip
                en_clean, _ = strip_trailing_note(clip)
                if has_remaining_note_line(en_clean):
                    print("  [중간 메모 거부] 본문 중간에 Note 줄이 남아 있어 등록하지 않습니다.")
                    continue
                en_meta = inspect_clipboard_meta(en_clean)
                if en_meta is None or en_meta.lang != "en":
                    print("  [무시] 영문 PoE 2 아이템 클립보드가 아닙니다.")
                    continue
                val = check_pair_compatibility(ja_meta, en_meta, tables)
                if not val.ok:
                    print("  [불일치 경고] " + " / ".join(val.warnings))
                    print("  → 올바른 아이템을 다시 복사하세요.")
                    continue
                try:
                    reg = register_ingame_pair(
                        item["raw"],
                        en_clean,
                        fixtures_dir=fixtures_dir,
                    )
                except ValueError as exc:
                    print(f"  [등록 건너뜀] {exc}")
                    break
                item["paired"] = True
                item["sampleId"] = reg.sample_id
                _save_staging(staging_dir, staged)
                detail_msg = f" ({reg.normalizer_detail})" if reg.normalizer_detail else ""
                print(
                    f"  [등록 완료] {reg.sample_id} | harness 판정: {reg.normalizer_verdict}{detail_msg}"
                )
                if reg.normalizer_verdict != "exact":
                    if reg.normalizer_diff:
                        print(reg.normalizer_diff)
                    print(_DIFF_POLICY_NOTICE)
                break
    except KeyboardInterrupt:
        print("\n[Pass 2 중단] 진행 상태가 저장되었습니다. 언제든 `--phase en`으로 이어서 짝지을 수 있습니다.")
        return

    if _cleanup_staging_if_complete(staging_dir, staged):
        print(f"\n[Pass 2 완료] 모든 표본 짝짓기 완료 — 임시 스테이징({staging_dir})을 정리했습니다.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="PoE 2 일본어(ja) 실물 인게임 클립보드 표본 수집·검증 CLI"
    )
    parser.add_argument("--status", action="store_true", help="실물 표본 100쌍 수집 진행 현황 출력")
    parser.add_argument(
        "--phase",
        choices=("ja", "en"),
        help="2-pass Windows 클립보드 감시 모드 (`ja`: Pass 1 일본어 수집, `en`: Pass 2 영문 짝짓기)",
    )
    parser.add_argument(
        "--import-pair",
        nargs=2,
        metavar=("JA_FILE", "EN_FILE"),
        help="일본어 원문 파일과 영문 원문 파일 1쌍을 직접 등록",
    )
    parser.add_argument(
        "--import-blocked",
        metavar="JA_FILE",
        help="차단 기대 실물 일본어 표본 1건을 직접 등록(`--expect-blocked` 필수)",
    )
    parser.add_argument("--expect-blocked", help="차단 기대 blockCategory (예: unrecognized_base, other)")
    parser.add_argument("--reason-code", help="차단 기대 reasonCode")
    parser.add_argument("--note", default="", help="manifest.json note 메모")
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=DEFAULT_FIXTURES_DIR,
        help=f"표본 저장 폴더 (기본값: {DEFAULT_FIXTURES_DIR})",
    )
    parser.add_argument(
        "--staging-dir",
        type=Path,
        default=DEFAULT_STAGING_DIR,
        help=f"2-pass 임시 보관 폴더 (기본값: {DEFAULT_STAGING_DIR})",
    )
    args = parser.parse_args(argv)

    if args.status:
        report = summarize_status(args.fixtures_dir)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.import_pair:
        ja_raw = Path(args.import_pair[0]).read_text(encoding="utf-8")
        en_raw = Path(args.import_pair[1]).read_text(encoding="utf-8")
        reg = register_ingame_pair(
            ja_raw,
            en_raw,
            fixtures_dir=args.fixtures_dir,
            note=args.note,
        )
        detail_msg = f" ({reg.normalizer_detail})" if reg.normalizer_detail else ""
        print(f"등록 완료: {reg.sample_id} (harness 판정: {reg.normalizer_verdict}{detail_msg})")
        if reg.normalizer_verdict != "exact":
            if reg.normalizer_diff:
                print(reg.normalizer_diff)
            print(_DIFF_POLICY_NOTICE)
        return 0

    if args.import_blocked:
        if not args.expect_blocked:
            parser.error("--import-blocked 사용 시 --expect-blocked를 지정해야 합니다.")
        ja_raw = Path(args.import_blocked).read_text(encoding="utf-8")
        reg = register_ingame_pair(
            ja_raw,
            None,
            fixtures_dir=args.fixtures_dir,
            expect_blocked=args.expect_blocked,
            reason_code=args.reason_code,
            note=args.note,
        )
        detail_msg = f" ({reg.normalizer_detail})" if reg.normalizer_detail else ""
        print(f"차단 표본 등록 완료: {reg.sample_id} (harness 판정: {reg.normalizer_verdict}{detail_msg})")
        return 0

    if args.phase == "ja":
        run_phase_ja(staging_dir=args.staging_dir, fixtures_dir=args.fixtures_dir)
        return 0

    if args.phase == "en":
        run_phase_en(staging_dir=args.staging_dir, fixtures_dir=args.fixtures_dir)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
