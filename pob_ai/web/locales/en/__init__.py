"""English language pack."""

from ..base import LocaleCapabilities, LocaleSpec, basic_search_key

SPEC = LocaleSpec(
    code="en",
    dat_folder="",
    csd_lang=None,
    maturity="ga",
    capabilities=LocaleCapabilities(
        db=True, clipboard=True, ui=True, seo=True, overlay=True
    ),
)
CLIPBOARD_HEADERS = ("Item Class", "Rarity")
normalize_search = basic_search_key
