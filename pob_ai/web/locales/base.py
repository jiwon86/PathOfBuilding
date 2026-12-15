"""언어팩이 공유하는 불변 프로필과 작은 모듈 계약."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

Capability = Literal["db", "clipboard", "ui", "seo", "overlay"]
Maturity = Literal["ga", "beta", "internal"]


@dataclass(frozen=True)
class LocaleCapabilities:
    db: bool = False
    clipboard: bool = False
    ui: bool = False
    seo: bool = False
    overlay: bool = False


@dataclass(frozen=True)
class LocaleSpec:
    code: str
    dat_folder: str
    csd_lang: str | None
    maturity: Maturity
    capabilities: LocaleCapabilities


class LanguagePack(Protocol):
    """각 언어 모듈은 공식 클래스·희귀도 헤더와 검색 정규화 함수를 제공한다."""

    SPEC: LocaleSpec
    CLIPBOARD_HEADERS: tuple[str, str]

    def normalize_search(self, text: str) -> str: ...


def basic_search_key(text: str) -> str:
    return " ".join(text.casefold().split())
