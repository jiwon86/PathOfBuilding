"""Japanese language pack."""

from ..base import LocaleCapabilities, LocaleSpec
from .clipboard import POE2_CLIPBOARD_LABELS
from .search import normalize_search

SPEC = LocaleSpec(
    code="ja",
    dat_folder="Japanese",
    csd_lang="Japanese",
    maturity="internal",
    capabilities=LocaleCapabilities(),
)
CLIPBOARD_HEADERS = ("アイテムクラス", "レアリティ")
__all__ = ["CLIPBOARD_HEADERS", "POE2_CLIPBOARD_LABELS", "SPEC", "normalize_search"]
