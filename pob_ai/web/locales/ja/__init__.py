"""Japanese language pack."""

from ..base import LocaleCapabilities, LocaleSpec, basic_search_key

SPEC = LocaleSpec(
    code="ja",
    dat_folder="Japanese",
    csd_lang="Japanese",
    maturity="internal",
    capabilities=LocaleCapabilities(),
)
CLIPBOARD_HEADERS = ("アイテムクラス", "レアリティ")
normalize_search = basic_search_key
