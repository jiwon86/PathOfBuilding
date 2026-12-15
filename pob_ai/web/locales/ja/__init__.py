"""Japanese language pack."""

from ..base import LocaleCapabilities, LocaleSpec
from .clipboard import POE2_CLIPBOARD_LABELS
from .search import normalize_search

SPEC = LocaleSpec(
    code="ja",
    dat_folder="Japanese",
    csd_lang="Japanese",
    maturity="beta",
    # 1단계(Soft Launch): PoE 2 공식 일본어 DB(99.58%)·핵심 UI·한정 SEO 공개.
    # 클립보드·오버레이는 실클라이언트 EN/JA 100쌍 수집 및 RealGate 통과 후 2단계에서 활성화한다.
    capabilities=LocaleCapabilities(db=True, ui=True, seo=True),
)
CLIPBOARD_HEADERS = ("アイテムクラス", "レアリティ")
__all__ = ["CLIPBOARD_HEADERS", "POE2_CLIPBOARD_LABELS", "SPEC", "normalize_search"]
