"""언어팩 등록과 기능별 공개 정책. 추출기는 내부 언어의 원본에도 접근한다."""

from __future__ import annotations

from collections.abc import Iterable
from types import MappingProxyType
from typing import get_args

from . import en, ja, ko, ru, zh_tw
from .base import Capability, LanguagePack, LocaleSpec


def _index_packs(packs: Iterable[LanguagePack]) -> dict[str, LanguagePack]:
    index: dict[str, LanguagePack] = {}
    for pack in packs:
        code = pack.SPEC.code
        if code in index:
            raise ValueError(f"Duplicate locale code: {code}")
        if not code or code != code.strip().lower().replace("_", "-"):
            raise ValueError(f"Noncanonical locale code: {code}")
        index[code] = pack
    return index


_PACKS = MappingProxyType(_index_packs((en, ko, ja, zh_tw, ru)))
REGISTERED_LOCALES = tuple(_PACKS)

# 영문과 문자 체계가 같은 미등록 클라이언트를 구별하는 공식 클래스·희귀도 라벨.
# 두 게임의 ClientStrings와 대조하며, 언어팩으로 등록할 때는 이 목록에서 뺀다.
UNREGISTERED_CLIPBOARD_HEADERS = MappingProxyType(
    {
        "fr": ("Classe d'objet", "Rareté"),
        "de": ("Gegenstandsklasse", "Seltenheit"),
        "es": ("Clase de objeto", "Rareza"),
        "pt": ("Classe do Item", "Raridade"),
    }
)


def get_language_pack(code: str) -> LanguagePack:
    """공식 코드의 대소문자와 Python 디렉터리 구분자만 정규화한다."""
    return _PACKS[code.strip().lower().replace("_", "-")]


def get_locale_spec(code: str) -> LocaleSpec:
    return get_language_pack(code).SPEC


def is_capability_enabled(code: str, capability: Capability) -> bool:
    if capability not in get_args(Capability):
        raise ValueError(f"Unknown locale capability: {capability}")
    try:
        spec = get_locale_spec(code)
    except KeyError:
        return False
    return spec.maturity != "internal" and getattr(spec.capabilities, capability)


def supported_locales(capability: Capability | None = None) -> tuple[str, ...]:
    """공개 언어 코드만 등록 순서로 반환한다."""
    return tuple(
        code
        for code, pack in _PACKS.items()
        if (
            pack.SPEC.maturity != "internal"
            if capability is None
            else is_capability_enabled(code, capability)
        )
    )


def resolve_dat_folder(code: str) -> str:
    """영어 DAT는 게임별 데이터 루트에 있어 빈 문자열을 반환한다."""
    return get_locale_spec(code).dat_folder


def resolve_csd_lang(code: str) -> str | None:
    """기본 영문 블록에는 lang 지시자가 없다."""
    return get_locale_spec(code).csd_lang
