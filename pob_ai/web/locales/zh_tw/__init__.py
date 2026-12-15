"""Traditional Chinese language pack."""

from ..base import LocaleCapabilities, LocaleSpec, basic_search_key

SPEC = LocaleSpec(
    code="zh-tw",
    dat_folder="Traditional Chinese",
    csd_lang="Traditional Chinese",
    maturity="internal",
    capabilities=LocaleCapabilities(),
)
CLIPBOARD_HEADERS = ("物品種類", "稀有度")
normalize_search = basic_search_key
