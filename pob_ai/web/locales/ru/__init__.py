"""Russian language pack."""

from ..base import LocaleCapabilities, LocaleSpec, basic_search_key

SPEC = LocaleSpec(
    code="ru",
    dat_folder="Russian",
    csd_lang="Russian",
    maturity="internal",
    capabilities=LocaleCapabilities(),
)
CLIPBOARD_HEADERS = ("Класс предмета", "Редкость")
normalize_search = basic_search_key
