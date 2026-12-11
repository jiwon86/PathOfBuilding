"""Pair PoE2 keyword definitions by native IDs and verified hover links."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
import re
from typing import TypedDict
from urllib.parse import unquote, urlsplit

_KEYWORD_ID = re.compile(r"[A-Za-z0-9_-]+")
KEYWORD_LINK = re.compile(r"\[([A-Za-z0-9_-]+)(?:\|([^\[\]\n]+))?\]")
_KOREAN = re.compile(r"[가-힣]")
_HTML_WHITESPACE = re.compile(r"\s+")


class KeywordSourceError(ValueError):
    """A glossary source did not provide the expected keyword data."""


class KeywordDefinition(TypedDict):
    id: str
    termEn: str
    termKo: str
    definitionEn: str
    definitionKo: str


def is_valid_keyword_id(keyword_id: str) -> bool:
    """키워드 식별자 허용 문자 패턴 여부를 확인한다."""
    return bool(_KEYWORD_ID.fullmatch(keyword_id))


def strip_dangling_links(text: str, ids: Collection[str]) -> str:
    """정의 사전에 없는 키워드 링크 토큰은 표시 텍스트만 남긴다."""
    return KEYWORD_LINK.sub(
        lambda match: match[0] if match[1] in ids else match[2] or match[1], text
    )


_strip_dangling_links = strip_dangling_links


def parse_repoe_keywords(raw: object) -> dict[str, KeywordDefinition]:
    """Load the English glossary under stable RePoE keyword IDs."""
    if not isinstance(raw, dict):
        raise KeywordSourceError("Unexpected RePoE keyword glossary format")
    result: dict[str, KeywordDefinition] = {}
    for keyword_id, entry in raw.items():
        if not (
            isinstance(keyword_id, str)
            and _KEYWORD_ID.fullmatch(keyword_id)
            and isinstance(entry, dict)
        ):
            continue
        term, definition = entry.get("term"), entry.get("definition")
        if not (
            isinstance(term, str)
            and term.strip()
            and isinstance(definition, str)
            and definition.strip()
        ):
            continue
        result[keyword_id] = {
            "id": keyword_id,
            "termEn": term.strip(),
            "termKo": "",
            "definitionEn": definition.replace("\r\n", "\n")
            .replace("\r", "\n")
            .strip(),
            "definitionKo": "",
        }
    if not result:
        raise KeywordSourceError("RePoE returned no usable keyword definitions")
    for row in result.values():
        row["definitionEn"] = _strip_dangling_links(row["definitionEn"], result)
    return result


@dataclass(frozen=True)
class _Reference:
    token: str
    text: str


@dataclass(frozen=True)
class _GlossaryEntry:
    title: str
    content: tuple[str | _Reference, ...]


def _slug(href: str) -> str:
    try:
        parsed = urlsplit(href)
    except ValueError:
        return ""
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return ""
    path = unquote(parsed.path.lstrip("/")).removeprefix("us/").removeprefix("kr/")
    return path if path not in {".", ".."} and "/" not in path else ""


class _GlossaryPage(HTMLParser):
    """Read named glossary cards and explicit keyword spans from a PoE2DB index."""

    def __init__(self) -> None:
        super().__init__()
        self.entries: dict[str, list[_GlossaryEntry]] = {}
        self._slug = ""
        self._title: list[str] | None = None
        self._pending_title = ""
        self._body: list[str | _Reference] = []
        self._body_depth = 0
        self._skip_depth = 0
        self._reference_depth = 0
        self._token = ""
        self._reference_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if self._body_depth:
            if tag in {"script", "style"}:
                self._skip_depth += 1
                return
            if self._skip_depth:
                return
            if tag == "div":
                self._body_depth += 1
            if self._reference_depth:
                if tag == "span":
                    self._reference_depth += 1
                return
            if tag == "span" and "KeywordPopups" in classes:
                self._token = attributes.get("data-hover") or ""
                self._reference_text = []
                self._reference_depth = 1
            elif tag in {"br", "p"}:
                self._body.append("\n")
        elif tag == "a" and {"strong", "fontinSmallCaps"}.issubset(classes):
            self._slug = _slug(attributes.get("href") or "")
            self._title = [] if self._slug else None
            self._pending_title = ""
        elif tag == "div" and "fontinRegular" in classes and self._pending_title:
            self._body = []
            self._body_depth = 1

    def handle_endtag(self, tag: str) -> None:
        if self._body_depth:
            if self._skip_depth:
                if tag in {"script", "style"}:
                    self._skip_depth -= 1
                return
            if self._reference_depth and tag == "span":
                self._reference_depth -= 1
                if not self._reference_depth:
                    self._body.append(
                        _Reference(self._token, "".join(self._reference_text))
                    )
            if tag == "div":
                self._body_depth -= 1
                if not self._body_depth:
                    self._save_entry()
        elif tag == "a" and self._title is not None:
            self._pending_title = "".join(self._title).strip()
            self._title = None

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._title is not None:
            self._title.append(data)
        elif self._reference_depth:
            self._reference_text.append(data)
        elif self._body_depth:
            # HTML source wrapping is whitespace, while explicit <br> retains line breaks.
            self._body.append(_HTML_WHITESPACE.sub(" ", data))

    def _save_entry(self) -> None:
        entry = _GlossaryEntry(self._pending_title, tuple(self._body))
        entries = self.entries.setdefault(self._slug, [])
        if entry not in entries:
            entries.append(entry)
        self._pending_title = ""
        self._reference_depth = 0


def _parse_page(page: str) -> dict[str, list[_GlossaryEntry]]:
    parser = _GlossaryPage()
    parser.feed(page)
    parser.close()
    if not parser.entries:
        raise KeywordSourceError("PoE2DB returned no recognizable keyword entries")
    return parser.entries


def _normalized(text: str) -> str:
    return " ".join(text.split()).casefold()


def _single(ids: set[str]) -> str | None:
    return next(iter(ids)) if len(ids) == 1 else None


def _entry_text(entry: _GlossaryEntry) -> str:
    return "".join(
        part if isinstance(part, str) else part.text for part in entry.content
    )


def _tokens(entry: _GlossaryEntry) -> set[str]:
    return {
        part.token
        for part in entry.content
        if isinstance(part, _Reference) and part.token
    }


def _pair_cards(
    english: Mapping[str, Sequence[_GlossaryEntry]],
    korean: Mapping[str, Sequence[_GlossaryEntry]],
) -> Iterator[tuple[_GlossaryEntry, _GlossaryEntry, bool]]:
    shared_tokens = {
        token
        for entries in english.values()
        for entry in entries
        for token in _tokens(entry)
    } & {
        token
        for entries in korean.values()
        for entry in entries
        for token in _tokens(entry)
    }

    def by_signature(
        entries: Sequence[_GlossaryEntry],
    ) -> dict[frozenset[str], list[_GlossaryEntry]]:
        signatures: dict[frozenset[str], list[_GlossaryEntry]] = defaultdict(list)
        for entry in entries:
            if signature := frozenset(_tokens(entry) & shared_tokens):
                signatures[signature].append(entry)
        return signatures

    for slug, candidates_en in english.items():
        candidates_ko = korean.get(slug, ())
        if len(candidates_en) == len(candidates_ko) == 1:
            yield candidates_en[0], candidates_ko[0], False
        elif candidates_ko:
            by_en, by_ko = by_signature(candidates_en), by_signature(candidates_ko)
            for signature, entries_en in by_en.items():
                entries_ko = by_ko.get(signature, [])
                if len(entries_en) == len(entries_ko) == 1:
                    # A repeated slug needs a distinctive shared reference set. Card order is not identity.
                    yield entries_en[0], entries_ko[0], True


def add_korean(
    rows: dict[str, KeywordDefinition], english_page: str, korean_page: str
) -> dict[str, KeywordDefinition]:
    """Pair Korean entries by shared slug and preserve only evidenced keyword links."""
    english = _parse_page(english_page)
    korean = _parse_page(korean_page)
    english_ids: dict[str, set[str]] = defaultdict(set)
    for keyword_id, row in rows.items():
        english_ids[_normalized(row["termEn"])].add(keyword_id)

    def label(match: re.Match[str]) -> str:
        # Native [Hit] displays "Hit", even though the card is titled "Hit Damage".
        return match[2] or match[1]

    paired: list[tuple[str, _GlossaryEntry, _GlossaryEntry]] = []
    korean_ids: dict[str, set[str]] = defaultdict(set)
    korean_titles = Counter(
        _normalized(entry.title) for entries in korean.values() for entry in entries
    )
    for entry_en, entry_ko, duplicate_slug in _pair_cards(english, korean):
        ids = english_ids.get(_normalized(entry_en.title), set())
        if duplicate_slug or len(ids) > 1:
            visible = _normalized(_entry_text(entry_en))
            ids = {
                kid
                for kid in ids
                if _normalized(KEYWORD_LINK.sub(label, rows[kid]["definitionEn"]))
                == visible
            }
        matched_id = _single(ids)
        if matched_id is not None:
            paired.append((matched_id, entry_en, entry_ko))
            korean_ids[_normalized(entry_ko.title)].add(matched_id)
    if not paired:
        raise KeywordSourceError(
            "PoE2DB keyword slugs did not match the RePoE glossary"
        )

    source_tokens: dict[str, set[str]] = defaultdict(set)
    local_tokens: dict[str, set[str]] = defaultdict(set)
    for keyword_id, entry_en, entry_ko in paired:
        link_labels: dict[str, set[str]] = defaultdict(set)
        for match in KEYWORD_LINK.finditer(rows[keyword_id]["definitionEn"]):
            if match[1] in rows:
                link_labels[_normalized(label(match))].add(match[1])
        linked_ids: set[str] = set()
        for part in entry_en.content:
            if isinstance(part, _Reference) and part.token:
                targets = link_labels.get(_normalized(part.text), set())
                source_tokens[part.token].update(targets)
                linked_ids.update(targets)
        for part in entry_ko.content:
            if isinstance(part, _Reference) and part.token:
                # Some CDN tokens differ by locale. Exact, unambiguous titles corroborated by
                # a matching English reference in this card can identify the local token.
                key = _normalized(part.text)
                targets = korean_ids.get(key, set())
                if (
                    korean_titles[key] == 1
                    and len(targets) == 1
                    and targets <= linked_ids
                ):
                    local_tokens[part.token].update(targets)

    result = dict(rows)
    translations: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for keyword_id, _, entry_ko in paired:
        parts = []
        for part in entry_ko.content:
            if isinstance(part, str):
                # The index sometimes exposes raw brackets for references it could not render.
                parts.append(_strip_dangling_links(part, rows))
                continue
            text = " ".join(part.text.split())
            targets = source_tokens.get(part.token, set()) | local_tokens.get(
                part.token, set()
            )
            linked_id = _single(targets)
            if linked_id and text and not any(char in text for char in "[]|"):
                parts.append(f"[{linked_id}|{text}]")
            else:
                parts.append(text)
        body = "\n".join(
            " ".join(line.split()) for line in "".join(parts).split("\n")
        ).strip()
        title = " ".join(entry_ko.title.split())
        term_ko = title if _KOREAN.search(title) else ""
        definition_ko = body if _KOREAN.search(body) else ""
        if term_ko or definition_ko:
            translations[keyword_id].add((term_ko, definition_ko))
    updated = False
    for keyword_id, candidates in translations.items():
        if len(candidates) == 1:
            term_ko, definition_ko = next(iter(candidates))
            result[keyword_id] = {
                **rows[keyword_id],
                "termKo": term_ko,
                "definitionKo": definition_ko,
            }
            updated = True
    if not updated:
        raise KeywordSourceError("PoE2DB returned no identified Korean keyword text")
    return result
