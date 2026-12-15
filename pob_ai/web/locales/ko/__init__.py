"""Korean language pack."""

from ..base import LocaleCapabilities, LocaleSpec, basic_search_key

SPEC = LocaleSpec(
    code="ko",
    dat_folder="Korean",
    csd_lang="Korean",
    maturity="ga",
    capabilities=LocaleCapabilities(
        db=True, clipboard=True, ui=True, seo=True, overlay=True
    ),
)
CLIPBOARD_HEADERS = ("아이템 종류", "아이템 희귀도")
normalize_search = basic_search_key
