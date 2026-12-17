"""PoE 1 · PoE 2 정적 DB 및 공개 가이드의 다국어 SSR과 동적 사이트맵."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from functools import cached_property
from hashlib import sha256
from html import escape
import json
import logging
import math
from pathlib import Path
import re
import threading
import time
from typing import Any, Literal
from urllib.parse import quote

from starlette.responses import HTMLResponse

from pob_ai.games import GameId

from .db_store import (
    VALID_DB_ID,
    DbAscendancy,
    DbBaseClass,
    DbCategory,
    DbStore,
    DbUnavailableError,
    InvalidDbIdError,
    to_class_slug,
)
from .guides_store import GuidesStore
from .i18n_bundle import (
    DEFAULT_BUNDLE_DIR,
    I18nBundle,
    I18nBundleError,
    default_locale_dictionary,
)
from .locales.registry import is_capability_enabled
from .localization import LocalizationCatalog, character_names
from .localization_templates import INDEXED_SLOT, valid_stat_template

LangCode = Literal["en", "ko", "ja"]
_LANGS: tuple[LangCode, ...] = ("en", "ko", "ja")
_GAMES: tuple[GameId, ...] = ("poe2", "poe1")
_LOCALES = {"en": "en_US", "ko": "ko_KR", "ja": "ja_JP"}
_LANG_LABELS = {"en": "English", "ko": "한국어", "ja": "日本語"}

_PUBLIC_ORIGIN = "https://pobagent.com"
_HEAD_SEO_RE = re.compile(
    r"""<title\b[^>]*>.*?</title\s*>"""
    r"""|<meta\b[^>]*\b(?:name|property)\s*=\s*["'](?:og:(?:title|description|url|type|image|locale(?::alternate)?)|twitter:(?:title|description|image)|description|robots)["'][^>]*>"""
    r"""|<link\b[^>]*\brel\s*=\s*["'](?:canonical|alternate)["'][^>]*>""",
    re.IGNORECASE | re.DOTALL,
)
_HTML_LANG_RE = re.compile(r'(<html\b[^>]*\blang\s*=\s*["\'])([^"\']*)(["\'])', re.I)
_EMPTY_ROOT_MARKER = '<div id="root"></div>'
_VALID_CATEGORIES = (
    "items",
    "gems",
    "classes",
    "passives",
    "socketables",
    "affixes",
    "history",
)
_HIGH_VALUE_PASSIVE_TYPES = frozenset(
    {"Keystone", "Notable", "Mastery", "AscendancyNotable"}
)
_INDEXED_CATEGORIES: tuple[DbCategory, ...] = ("items", "gems", "socketables")
_JA_CATEGORIES = ("items", "gems", "classes", "passives", "socketables")
_JA_SCRIPT = re.compile("[ぁ-ゖァ-ヺ一-鿿々]")
_STAT_NUMBER = r"[0-9]+(?:\.[0-9]+)?"
_STAT_VALUE = re.compile(rf"\([+-]?{_STAT_NUMBER}-[+-]?{_STAT_NUMBER}\)|{_STAT_NUMBER}")
_MAX_COLLECTION_LINKS = 60
_MAX_DESCRIPTION_CHARS = 158
_GUIDES_SITEMAP_TTL_SEC = 60.0
_DB_PAGE_CACHE_CONTROL = "public, max-age=300, stale-while-revalidate=600"
_SITEMAP_CACHE_CONTROL = "public, max-age=3600"
_SHARD_NAME_RE = re.compile(
    r"^(?:core|guides|(?:poe1|poe2)-(?:items|gems|classes|socketables|passives))$"
)

_GAME_LABELS: dict[GameId, tuple[str, str]] = {
    "poe2": ("Path of Exile 2", "패스 오브 엑자일 2"),
    "poe1": ("Path of Exile 1", "패스 오브 엑자일 1"),
}

_SECTION_META: dict[str, dict[str, str]] = {
    "items": {
        "ko": "장비",
        "en": "Items & Uniques",
        "ja": "装備とユニークアイテム",
        "desc_ja": "ユニークアイテムとベースアイテムの性能、必要レベル、バリエーション、変更履歴を確認できます。",
        "desc_ko": "유니크 장비와 베이스 아이템의 능력치·요구 레벨·변형·패치 이력을 한국어와 영어로 검색하세요.",
        "desc_en": "Browse unique items and base equipment with stats, level requirements, variants, and patch history.",
    },
    "gems": {
        "ko": "스킬 젬",
        "en": "Skill & Support Gems",
        "ja": "スキルジェムとサポートジェム",
        "desc_ja": "ジェムのレベルごとのダメージ、消費コスト、品質による効果、タグを確認できます。",
        "desc_ko": "액티브 스킬 젬과 보조 젬의 레벨별 피해·마나 소모·품질 효과·태그를 한국어와 영어로 확인하세요.",
        "desc_en": "Browse active and support gems with level scaling, resource cost, quality bonuses, and tags.",
    },
    "classes": {
        "ko": "클래스",
        "en": "Classes & Ascendancies",
        "ja": "クラス・アセンダンシー",
        "desc_ja": "各クラスのアセンダンシーを比較し、専用ツリーと重要なパッシブスキルを確認できます。",
        "desc_ko": "기본 직업별 전직을 비교하고 전직마다 달라지는 패시브 트리와 주요 스킬을 확인하세요.",
        "desc_en": "Compare the ascendancies available to each class and explore their passive trees and notable skills.",
    },
    "passives": {
        "ko": "패시브 노드",
        "en": "Passive Skill Tree Nodes",
        "ja": "パッシブスキルツリー",
        "desc_ja": "キーストーンや重要なパッシブスキル、アセンダンシーの効果とツリー上の位置を調べられます。",
        "desc_ko": "키스톤·주요 패시브(노터블)·숙련·전직 노드의 상세 효과와 트리 위치를 검색하세요.",
        "desc_en": "Explore keystones, notables, masteries, and ascendancy passives from the passive skill tree.",
    },
    "socketables": {
        "ko": "룬·주얼",
        "en": "Runes, Soul Cores & Jewels",
        "ja": "ルーン・ソウルコア・ジュエル",
        "desc_ja": "ルーン、ソウルコア、偶像、ジュエルの効果を装備部位ごとに比較できます。",
        "desc_ko": "장착 슬롯별 룬·영혼 핵·우상·유니크 주얼 옵션을 한눈에 비교하세요.",
        "desc_en": "Browse runes, soul cores, idols, and jewels with slot-specific socket effects.",
    },
    "affixes": {
        "ko": "어픽스",
        "en": "Item Affixes & Crafting Modifiers",
        "desc_ko": "장비 부위별 접두/접미어, 티어 가중치, 태그 및 크래프팅 풀을 확인하세요.",
        "desc_en": "Inspect equipment prefixes, suffixes, mod tiers, tags, and crafting pools.",
    },
    "history": {
        "ko": "패치 이력",
        "en": "Patch Change History",
        "desc_ko": "업데이트별 아이템·스킬 젬·패시브 노드 변경 내역과 수치 비교(Diff)를 확인하세요.",
        "desc_en": "Track patch-by-patch changes across items, gems, and passive nodes.",
    },
}

_KIND_LABELS: dict[str, tuple[str, str]] = {
    "unique": ("고유", "Unique"),
    "base": ("베이스", "Base Item"),
    "active": ("액티브 스킬 젬", "Active Skill Gem"),
    "support": ("보조 젬", "Support Gem"),
    "rune": ("룬", "Rune"),
    "soul_core": ("영혼 핵", "Soul Core"),
    "idol": ("우상", "Idol"),
    "jewel": ("주얼", "Jewel"),
    "Keystone": ("핵심(키스톤)", "Keystone"),
    "Notable": ("주요(노터블)", "Notable"),
    "Mastery": ("숙련(마스터리)", "Mastery"),
    "AscendancyNotable": ("전직 주요", "Ascendancy Notable"),
    "Normal": ("일반 패시브", "Passive"),
}


_JA_KIND_LABELS = {
    "unique": "ユニークアイテム",
    "base": "ベースアイテム",
    "active": "スキルジェム",
    "support": "サポートジェム",
    "rune": "ルーン",
    "soul_core": "ソウルコア",
    "idol": "偶像",
    "jewel": "ジュエル",
    "Keystone": "キーストーン",
    "Notable": "重要なパッシブスキル",
    "Mastery": "マスタリー",
    "AscendancyNotable": "アセンダンシーパッシブ",
}

# -- 상세 SSR 보강용 다국어 메타데이터 매핑 ---------------------------------

_COLOR_LABELS: dict[str, dict[LangCode, str]] = {
    "str": {"en": "Strength", "ko": "힘", "ja": "筋力"},
    "dex": {"en": "Dexterity", "ko": "민첩", "ja": "器用さ"},
    "int": {"en": "Intelligence", "ko": "지능", "ja": "知性"},
}

_DEFENCE_LABELS: dict[str, dict[LangCode, str]] = {
    "ar": {"en": "Armour", "ko": "방어도", "ja": "アーマー"},
    "ev": {"en": "Evasion", "ko": "회피", "ja": "回避力"},
    "es": {"en": "Energy Shield", "ko": "에너지 보호막", "ja": "エナジーシールド"},
    "ward": {"en": "Ward", "ko": "수호", "ja": "ワード"},
    "ar_ev": {"en": "Armour & Evasion", "ko": "방어도 및 회피", "ja": "アーマー・回避力"},
    "ar_es": {"en": "Armour & Energy Shield", "ko": "방어도 및 에너지 보호막", "ja": "アーマー・エナジーシールド"},
    "ev_es": {"en": "Evasion & Energy Shield", "ko": "회피 및 에너지 보호막", "ja": "回避力・エナジーシールド"},
    "ar_ev_es": {
        "en": "Armour, Evasion & Energy Shield",
        "ko": "방어도, 회피 및 에너지 보호막",
        "ja": "アーマー・回避力・エナジーシールド",
    },
}

_SLOT_GROUP_LABELS: dict[str, dict[LangCode, str]] = {
    "weapon": {"en": "Weapon", "ko": "무기", "ja": "武器"},
    "offhand": {"en": "Off-hand", "ko": "보조 장비", "ja": "オフハンド"},
    "helmet": {"en": "Helmet", "ko": "투구", "ja": "兜"},
    "body": {"en": "Body Armour", "ko": "갑옷", "ja": "鎧"},
    "gloves": {"en": "Gloves", "ko": "장갑", "ja": "手袋"},
    "boots": {"en": "Boots", "ko": "장화", "ja": "靴"},
    "amulet": {"en": "Amulet", "ko": "목걸이", "ja": "アミュレット"},
    "ring": {"en": "Ring", "ko": "반지", "ja": "指輪"},
    "belt": {"en": "Belt", "ko": "허리띠", "ja": "ベルト"},
    "quiver": {"en": "Quiver", "ko": "화살통", "ja": "矢筒"},
    "flask": {"en": "Flask", "ko": "플라스크", "ja": "フラスコ"},
    "jewel": {"en": "Jewel Socket", "ko": "주얼 슬롯", "ja": "ジュエルソケット"},
    "charm": {"en": "Charm", "ko": "호신부", "ja": "チャーム"},
    "other": {"en": "Other", "ko": "기타", "ja": "その他"},
}

_ITEM_TYPE_LABELS: dict[str, dict[LangCode, str]] = {
    "Amulet": {"en": "Amulet", "ko": "목걸이", "ja": "アミュレット"},
    "Belt": {"en": "Belt", "ko": "허리띠", "ja": "ベルト"},
    "Body Armour": {"en": "Body Armour", "ko": "갑옷", "ja": "鎧"},
    "Boots": {"en": "Boots", "ko": "장화", "ja": "靴"},
    "Bow": {"en": "Bow", "ko": "활", "ja": "弓"},
    "Buckler": {"en": "Buckler", "ko": "버클러", "ja": "バックラー"},
    "Charm": {"en": "Charm", "ko": "호신부", "ja": "チャーム"},
    "Claw": {"en": "Claw", "ko": "클로", "ja": "爪"},
    "Crossbow": {"en": "Crossbow", "ko": "석궁", "ja": "クロスボウ"},
    "Dagger": {"en": "Dagger", "ko": "단검", "ja": "短剣"},
    "Fishing Rod": {"en": "Fishing Rod", "ko": "낚싯대", "ja": "釣り竿"},
    "Flail": {"en": "Flail", "ko": "도리깨", "ja": "フレイル"},
    "Flask": {"en": "Flask", "ko": "플라스크", "ja": "フラスコ"},
    "Focus": {"en": "Focus", "ko": "집중구", "ja": "フォーカス"},
    "Gloves": {"en": "Gloves", "ko": "장갑", "ja": "手袋"},
    "Graft": {"en": "Graft", "ko": "이식편", "ja": "グラフト"},
    "Helmet": {"en": "Helmet", "ko": "투구", "ja": "兜"},
    "Jewel": {"en": "Jewel", "ko": "주얼", "ja": "ジュエル"},
    "One Hand Axe": {"en": "One Hand Axe", "ko": "한손 도끼", "ja": "片手斧"},
    "One Handed Axe": {"en": "One Handed Axe", "ko": "한손 도끼", "ja": "片手斧"},
    "One Hand Mace": {"en": "One Hand Mace", "ko": "한손 철퇴", "ja": "片手メイス"},
    "One Handed Mace": {"en": "One Handed Mace", "ko": "한손 철퇴", "ja": "片手メイス"},
    "One Hand Sword": {"en": "One Hand Sword", "ko": "한손 검", "ja": "片手剣"},
    "One Handed Sword": {"en": "One Handed Sword", "ko": "한손 검", "ja": "片手剣"},
    "Quarterstaff": {"en": "Quarterstaff", "ko": "육척봉", "ja": "クォータースタッフ"},
    "Quiver": {"en": "Quiver", "ko": "화살통", "ja": "矢筒"},
    "Ring": {"en": "Ring", "ko": "반지", "ja": "指輪"},
    "Sceptre": {"en": "Sceptre", "ko": "셉터", "ja": "セプター"},
    "Shield": {"en": "Shield", "ko": "방패", "ja": "盾"},
    "Spear": {"en": "Spear", "ko": "창", "ja": "槍"},
    "Staff": {"en": "Staff", "ko": "지팡이", "ja": "スタッフ"},
    "Talisman": {"en": "Talisman", "ko": "부적", "ja": "タリスマン"},
    "Tincture": {"en": "Tincture", "ko": "팅크", "ja": "チンキ"},
    "Trap": {"en": "Trap", "ko": "덫", "ja": "トラップ"},
    "Two Hand Axe": {"en": "Two Hand Axe", "ko": "양손 도끼", "ja": "両手斧"},
    "Two Handed Axe": {"en": "Two Handed Axe", "ko": "양손 도끼", "ja": "両手斧"},
    "Two Hand Mace": {"en": "Two Hand Mace", "ko": "양손 철퇴", "ja": "両手メイス"},
    "Two Handed Mace": {"en": "Two Handed Mace", "ko": "양손 철퇴", "ja": "両手メイス"},
    "Two Hand Sword": {"en": "Two Hand Sword", "ko": "양손 검", "ja": "両手剣"},
    "Two Handed Sword": {"en": "Two Handed Sword", "ko": "양손 검", "ja": "両手剣"},
    "Wand": {"en": "Wand", "ko": "마법봉", "ja": "ワンド"},
}

_SOCK_SLOT_KO: dict[str, str] = {
    "armour": "방어구",
    "body armour": "갑옷",
    "boots": "장화",
    "bow": "활",
    "buckler": "버클러",
    "caster": "시전자 무기",
    "crest shield": "문장 방패",
    "crossbow": "석궁",
    "dagger": "단검",
    "focus": "집중구",
    "gloves": "장갑",
    "helmet": "투구",
    "jewel socket": "주얼 슬롯",
    "one hand mace": "한손 철퇴",
    "one hand sword": "한손 검",
    "quarterstaff": "육척봉",
    "sceptre": "셉터",
    "spear": "창",
    "staff": "지팡이",
    "sword": "검",
    "talisman": "부적",
    "targe": "타지",
    "tower shield": "타워 방패",
    "trap": "덫",
    "two hand mace": "양손 철퇴",
    "two hand sword": "양손 검",
    "wand": "마법봉",
    "weapon": "무기",
}

_PASSIVE_KIND_EXPLANATIONS: dict[str, dict[LangCode, str]] = {
    "Keystone": {
        "en": "Keystone passive skill that significantly alters build mechanics with a distinct trade-off.",
        "ko": "빌드의 핵심 메커니즘을 크게 변화시키는 대신 고유한 제약이나 대가가 따르는 키스톤 패시브입니다.",
        "ja": "ビルドの仕組みを大きく変える代わりに特有のトレードオフを伴うキーストーンパッシブです。",
    },
    "Notable": {
        "en": "Notable passive skill anchoring a cluster on the passive skill tree with specialized stat bonuses.",
        "ko": "패시브 스킬 트리 클러스터의 핵심 효과를 제공하는 주요(노터블) 패시브입니다.",
        "ja": "パッシブスキルツリーのクラスターを締めくくる重要なパッシブスキルです。",
    },
    "Mastery": {
        "en": "Mastery passive node allowing you to choose one specialized mastery effect when allocating a notable in the same cluster.",
        "ko": "같은 클러스터의 주요 패시브를 할당한 뒤 원하는 전문 효과를 선택할 수 있는 숙련(마스터리) 노드입니다.",
        "ja": "同じクラスター内の重要なパッシブを取得した後に専用効果を選択できるマスタリーノードです。",
    },
    "AscendancyNotable": {
        "en": "Ascendancy notable passive exclusive to its ascendancy class tree.",
        "ko": "해당 전직 클래스 전용 패시브 트리에서만 획득할 수 있는 전직 주요 패시브입니다.",
        "ja": "特定のアセンダンシークラス専用ツリーでのみ取得できるアセンダンシーパッシブです。",
    },
    "Normal": {
        "en": "Passive skill tree node providing foundational attributes or cluster pathing bonuses.",
        "ko": "패시브 스킬 트리의 경로 연결 및 기본 능력치를 제공하는 패시브 노드입니다.",
        "ja": "パッシブスキルツリーの経路および基礎ステータスを強化するパッシブノードです。",
    },
}

_ANOINT_OILS: dict[str, tuple[str, str]] = {
    "ClearOil": ("Clear Oil", "투명한 성유"),
    "SepiaOil": ("Sepia Oil", "황갈색 성유"),
    "AmberOil": ("Amber Oil", "호박색 성유"),
    "VerdantOil": ("Verdant Oil", "신록색 성유"),
    "TealOil": ("Teal Oil", "청록색 성유"),
    "AzureOil": ("Azure Oil", "하늘색 성유"),
    "IndigoOil": ("Indigo Oil", "남색 성유"),
    "VioletOil": ("Violet Oil", "보라색 성유"),
    "CrimsonOil": ("Crimson Oil", "진홍색 성유"),
    "BlackOil": ("Black Oil", "검은색 성유"),
    "OpalescentOil": ("Opalescent Oil", "유백색 성유"),
    "SilverOil": ("Silver Oil", "은빛 성유"),
    "GoldenOil": ("Golden Oil", "황금 성유"),
    "PrismaticOil": ("Prismatic Oil", "분광 성유"),
}

_ANOINT_EMOTIONS: dict[str, tuple[str, str]] = {
    "Ire": ("Diluted Liquid Ire", "희석된 액체 진노"),
    "Guilt": ("Diluted Liquid Guilt", "희석된 액체 죄책감"),
    "Greed": ("Diluted Liquid Greed", "희석된 액체 탐욕"),
    "Paranoia": ("Liquid Paranoia", "액체 집착"),
    "Envy": ("Liquid Envy", "액체 선망"),
    "Disgust": ("Liquid Disgust", "액체 혐오"),
    "Despair": ("Liquid Despair", "액체 절망"),
    "Fear": ("Concentrated Liquid Fear", "농축된 액체 두려움"),
    "Suffering": ("Concentrated Liquid Suffering", "농축된 액체 고통"),
    "Isolation": ("Concentrated Liquid Isolation", "농축된 액체 고립"),
    "Contempt": ("Potent Liquid Contempt", "강력한 액체 경멸"),
    "Ferocity": ("Potent Liquid Ferocity", "강력한 액체 흉포"),
    "Melancholy": ("Potent Liquid Melancholy", "강력한 액체 우울"),
}

_CLASS_START_SECTORS: dict[GameId, dict[str, dict[LangCode, str]]] = {
    "poe1": {
        "MARAUDER": {"en": "Marauder (Strength)", "ko": "머라우더 (힘)", "ja": "マローダー"},
        "RANGER": {"en": "Ranger (Dexterity)", "ko": "레인저 (민첩)", "ja": "レンジャー"},
        "WITCH": {"en": "Witch (Intelligence)", "ko": "위치 (지능)", "ja": "ウィッチ"},
        "DUELIST": {"en": "Duelist (Strength & Dexterity)", "ko": "듀얼리스트 (힘/민첩)", "ja": "デュエリスト"},
        "TEMPLAR": {"en": "Templar (Strength & Intelligence)", "ko": "템플러 (힘/지능)", "ja": "テンプラー"},
        "SIX": {"en": "Shadow (Dexterity & Intelligence)", "ko": "섀도우 (민첩/지능)", "ja": "シャドウ"},
        "Seven": {"en": "Scion (Center)", "ko": "사이온 (중앙)", "ja": "サイオン"},
    },
    "poe2": {
        "MARAUDER": {"en": "Warrior (Strength)", "ko": "워리어 (힘)", "ja": "ウォーリアー (筋力)"},
        "RANGER": {"en": "Ranger / Huntress (Dexterity)", "ko": "레인저 · 헌트리스 (민첩)", "ja": "レンジャー・ハントレス (器用さ)"},
        "WITCH": {"en": "Witch / Sorceress (Intelligence)", "ko": "위치 · 소서리스 (지능)", "ja": "ウィッチ・ソーサレス (知性)"},
        "DUELIST": {"en": "Mercenary / Duelist (Strength & Dexterity)", "ko": "용병 · 결투가 (힘/민첩)", "ja": "マーセナリー・デュエリスト (筋力・器用さ)"},
        "TEMPLAR": {"en": "Druid (Strength & Intelligence)", "ko": "드루이드 (힘/지능)", "ja": "ドルイド (筋力・知性)"},
        "SIX": {"en": "Monk / Shadow (Dexterity & Intelligence)", "ko": "몽크 · 섀도우 (민첩/지능)", "ja": "モンク・シャドウ (器用さ・知性)"},
    },
}

_HISTORY_DIR_LABELS: dict[str, dict[LangCode, str]] = {
    "buff": {"en": "Buff", "ko": "상향", "ja": "強化"},
    "nerf": {"en": "Nerf", "ko": "하향", "ja": "弱体化"},
    "added": {"en": "Added", "ko": "추가", "ja": "追加"},
    "removed": {"en": "Removed", "ko": "삭제", "ja": "削除"},
    "changed": {"en": "Changed", "ko": "변경", "ja": "変更"},
}


def _build_stat_templates(rows: Any, *, text_key: str) -> dict[str, str]:
    """원문 스탯 템플릿 목록을 (영문 패턴 -> 번역 패턴) 매핑으로 색인한다."""
    templates: dict[str, str] = {}
    if not isinstance(rows, list):
        return templates
    for row in rows:
        if not isinstance(row, dict):
            continue
        en = row.get("en")
        text = row.get(text_key)
        if not isinstance(en, str) or not isinstance(text, str) or not en or not text:
            continue
        if templates.setdefault(en, text) != text:
            templates[en] = ""
    return templates


def _translate_stat_line(
    line: str,
    exact_stats: Mapping[str, Any] | None,
    stat_templates: Mapping[str, str],
    *,
    require_script: re.Pattern[str] | None = None,
) -> str:
    """정확 일치 사전과 숫자 슬롯 템플릿으로 단일 능력치 문장을 번역한다."""
    if isinstance(exact_stats, Mapping):
        exact = exact_stats.get(line)
        if isinstance(exact, str) and exact:
            return exact
    # +(20-30)%는 +#% 한 칸이다. 부호와 나머지 문구는 영문 틀과 같아야 한다.
    values = _STAT_VALUE.findall(line)
    if not values or "#" in line:
        return line
    key = _STAT_VALUE.sub("#", line)
    text = stat_templates.get(key)
    if (
        not text
        or (require_script is not None and not require_script.search(text))
        or not valid_stat_template(key, text)
    ):
        return line
    if "{" in text:
        return INDEXED_SLOT.sub(lambda m: values[int(m[1])], text)
    captures = iter(values)
    return re.sub("#", lambda _: next(captures), text)


@dataclass(frozen=True)
class _JapaneseDb:
    """같은 PoE 2 스냅샷에서 SSR과 사이트맵이 공유하는 번역 판정."""

    fingerprint: str
    data: dict[str, Any]

    @cached_property
    def _stat_templates(self) -> dict[str, str]:
        # 상세 스탯을 처음 요청할 때만 색인한다. 같은 원문의 번역이 여럿이면 쓰지 않는다.
        return _build_stat_templates(self.data["statTemplates"], text_key="text")

    def stat(self, line: str) -> str:
        return _translate_stat_line(
            line,
            self.data["exactStats"],
            self._stat_templates,
            require_script=_JA_SCRIPT,
        )

    def name(self, category: str, row: dict[str, Any]) -> str | None:
        english = str(row.get("name") or "").strip()
        if not english:
            return None
        suffix = ""
        if category == "classes":
            label = self.data["classes"].get(english)
        elif category == "passives":
            node_id = str(row.get("variantId") or row["id"])
            node = self.data["nodesById"].get(node_id)
            label = (
                node["name"]
                if node and node["en"].strip() == english
                else self.data["nodeNames"].get(english)
            )
        else:
            # 젬과 아이템 사전에 같은 영문으로 다른 이름이 있다(Idle Hands 등).
            names = self.data["gems" if category == "gems" else "items"]
            label = names.get(english)
            # DB가 동명 베이스를 구분하려고 붙인 레벨·옵션·번호는 보존한다.
            # 고유 아이템의 baseName은 그 고유 아이템 자체의 이름이 아니다.
            if label is None and category == "items" and row.get("kind") == "base":
                base = str(row.get("baseName") or "").strip()
                if base and english.startswith(base):
                    suffix = english[len(base) :]
                    if re.fullmatch(r" \(.+\)", suffix):
                        english, label = base, names.get(base)
        if not label or label.strip() == english or not _JA_SCRIPT.search(label):
            return None
        # Soul Crystal: {0} 등 치환되지 않은 템플릿은 완성된 번역명이 아니다.
        name = label.strip() + suffix
        return None if "{" in name or "}" in name else name


@dataclass(frozen=True)
class CachedXmlPayload:
    """ETag와 사전 직렬화된 XML 바이트를 보관하는 사이트맵 캐시 항목."""

    fingerprint: str
    etag: str
    body: bytes
    built_at: float


def _compact_text(text: str, limit: int = _MAX_DESCRIPTION_CHARS) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _display_name(english: str, local: str | None, lang: LangCode) -> str:
    if not local or local == english:
        return english
    return f"{english} ({local})" if lang == "en" else f"{local} ({english})"


def _lang_path(path: str, lang: LangCode) -> str:
    if lang == "en":
        return path
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}lang={lang}"


def _absolute_url(origin: str, path: str, lang: LangCode) -> str:
    clean_path = path if path.startswith("/") else f"/{path}"
    return origin.rstrip("/") + _lang_path(clean_path, lang)


def _xml_url_entry(
    origin: str,
    path: str,
    langs: tuple[LangCode, ...],
    *,
    changefreq: str,
    priority: str,
) -> str:
    urls = {code: escape(_absolute_url(origin, path, code)) for code in langs}
    alt_links = (
        "".join(
            f'<xhtml:link rel="alternate" hreflang="{code}" href="{url}"/>'
            for code, url in urls.items()
        )
        + f'<xhtml:link rel="alternate" hreflang="x-default" href="{urls["en"]}"/>'
    )
    return "".join(
        f"<url><loc>{url}</loc>{alt_links}"
        f"<changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>"
        for url in urls.values()
    )


def _json_ld_tag(payload: Any) -> str:
    # HTML </script> 조기 종료 인젝션을 막기 위해 `<`를 이스케이프한다.
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return f'<script type="application/ld+json">{raw}</script>\n'


def _html_escape_attr(value: str) -> str:
    return escape(value, quote=True)


class DbSeoService:
    """정적 DB 번들·언어별 사전·공개 가이드로 SSR과 분할 사이트맵을 생성한다."""

    def __init__(
        self,
        db_store: DbStore,
        *,
        i18n_bundle: I18nBundle | None = None,
        localization: LocalizationCatalog | None = None,
        guides_store: GuidesStore | None = None,
        war_summary_fn: Callable[[], dict[str, Any] | None] | None = None,
        public_origin: str = _PUBLIC_ORIGIN,
        seo_locales: Collection[str] | None = None,
    ) -> None:
        self._db = db_store
        self._bundle = i18n_bundle
        self._localization = localization
        self._guides = guides_store
        self._war_summary_fn = war_summary_fn
        self._origin = public_origin.rstrip("/")
        self._langs = tuple(
            code
            for code in _LANGS
            if code == "en"
            or (
                is_capability_enabled(code, "seo")
                if seo_locales is None
                else code in seo_locales
            )
        )
        self._base_langs = tuple(code for code in self._langs if code != "ja")
        self._lock = threading.RLock()
        self._ko_cache: dict[GameId, dict[str, Any]] = {}
        self._ko_template_cache: dict[GameId, dict[str, str]] = {}
        self._index_cache: dict[GameId, tuple[str, dict[str, list[dict[str, Any]]]]] = {}
        self._tree_index_cache: dict[
            GameId,
            tuple[
                str,
                dict[str, Any],
                dict[str, dict[str, Any]],
                tuple[tuple[str, dict[str, Any]], ...],
                tuple[tuple[str, float, float], ...],
            ],
        ] = {}
        self._sitemap_cache: dict[str, CachedXmlPayload] = {}
        self._default_bundle_attempted = False

    def resolve_lang(self, raw_lang: str | None) -> LangCode:
        """공개 언어를 확인한다. 페이지별 번역 유무는 DB 행을 읽은 뒤 판정한다."""
        value = (raw_lang or "").strip().lower()
        return next((code for code in self._langs if code == value), "en")

    @cached_property
    def _japanese(self) -> _JapaneseDb | None:
        if "ja" not in self._langs or not self._db.has_game("poe2"):
            return None
        try:
            payload = (
                self._bundle.dictionary("poe2", "ja")
                if self._bundle is not None
                else default_locale_dictionary("poe2", "ja")
            )
            payload.for_tree(self._db.manifest("poe2")["treeVersion"])
        except (KeyError, I18nBundleError) as exc:
            # 선택 번들이 없거나 트리와 맞지 않으면 일본어 URL을 광고하지 않는다.
            logging.getLogger(__name__).warning(
                "PoE 2 Japanese SEO unavailable: %s", exc
            )
            return None
        return _JapaneseDb(payload.fingerprint, json.loads(payload.raw))

    def _page_langs(self, has_ja: bool) -> tuple[LangCode, ...]:
        return self._langs if has_ja else self._base_langs

    def _get_ko_dict(self, game: GameId) -> dict[str, Any]:
        """Lua/네트워크 호출 없이 번들 또는 로컬 스냅샷에서 한국어 사전을 로드·캐시한다."""
        with self._lock:
            cached = self._ko_cache.get(game)
            if cached is not None:
                return cached

        loaded: dict[str, Any] = {}
        bundle = self._bundle
        if bundle is None and not self._default_bundle_attempted:
            with self._lock:
                self._default_bundle_attempted = True
            if DEFAULT_BUNDLE_DIR.is_dir():
                try:
                    bundle = I18nBundle(DEFAULT_BUNDLE_DIR)
                    with self._lock:
                        self._bundle = bundle
                except I18nBundleError:
                    bundle = None

        if bundle is not None:
            try:
                parsed = json.loads(bundle.body(game, "ko"))
                if isinstance(parsed, dict):
                    loaded = parsed
            except (KeyError, ValueError, TypeError):
                loaded = {}

        if not loaded and self._localization is not None:
            try:
                snap = self._localization.read_cached_snapshot(game)
                data = snap.get("data") if isinstance(snap, dict) else None
                if isinstance(data, dict):
                    loaded = data
            except (OSError, ValueError, TypeError):
                loaded = {}

        if loaded:
            loaded["classes"] = character_names(loaded)
        with self._lock:
            self._ko_cache[game] = loaded
            return loaded

    def _ko_stat_templates(self, game: GameId) -> dict[str, str]:
        with self._lock:
            cached = self._ko_template_cache.get(game)
            if cached is not None:
                return cached
        ko = self._get_ko_dict(game)
        templates = _build_stat_templates(ko.get("statTemplates"), text_key="ko")
        with self._lock:
            self._ko_template_cache[game] = templates
            return templates

    def _translate_stat(self, game: GameId, line: str) -> str:
        ko = self._get_ko_dict(game)
        exact = ko.get("exactStats")
        templates = self._ko_stat_templates(game)
        translated = _translate_stat_line(line, exact, templates)
        if translated != line:
            return translated
        if "\n" in line:
            collapsed = " ".join(line.split())
            translated = _translate_stat_line(collapsed, exact, templates)
            if translated != collapsed:
                return translated
        return line

    def _translate_ko_socket_line(self, game: GameId, line: str) -> str:
        """소켓 라인의 'Bonded: ' 접두어를 포함해 한국어로 번역한다."""
        translated = self._translate_stat(game, line)
        if translated != line:
            return translated
        if line.startswith("Bonded: "):
            inner = line[len("Bonded: ") :]
            inner_ko = self._translate_stat(game, inner)
            return f"결속: {inner_ko}"
        return line

    def _passive_ko(
        self, game: GameId, node: dict[str, Any]
    ) -> tuple[str | None, str | None, list[str] | None]:
        ko = self._get_ko_dict(game)
        nodes_by_id = ko.get("nodesById")
        node_names = ko.get("nodeNames")
        classes = ko.get("classes")
        en_name = str(node.get("name") or "")
        vid = node.get("variantId") or node.get("id")
        ko_name: str | None = None
        ko_stats: list[str] | None = None
        if isinstance(nodes_by_id, dict) and vid is not None:
            entry = nodes_by_id.get(str(vid))
            if isinstance(entry, dict):
                entry_en = str(entry.get("en") or "")
                if not entry_en or entry_en.casefold() == en_name.casefold():
                    cand_name = entry.get("name")
                    if isinstance(cand_name, str) and cand_name:
                        ko_name = cand_name
                    cand_stats = entry.get("stats")
                    if isinstance(cand_stats, list) and cand_stats:
                        ko_stats = [str(s) for s in cand_stats if isinstance(s, str)]
        if ko_name is None and isinstance(node_names, dict) and en_name:
            cand = node_names.get(en_name)
            if isinstance(cand, str) and cand:
                ko_name = cand
        asc = node.get("ascendancy")
        asc_ko: str | None = None
        if isinstance(asc, str) and asc and isinstance(classes, dict):
            cand_asc = classes.get(asc)
            if isinstance(cand_asc, str) and cand_asc:
                asc_ko = cand_asc
        return ko_name, asc_ko, ko_stats

    def _get_tree_nodes(
        self, game: GameId
    ) -> (
        tuple[
            str,
            dict[str, Any],
            dict[str, dict[str, Any]],
            tuple[tuple[str, dict[str, Any]], ...],
            tuple[tuple[str, float, float], ...],
        ]
        | None
    ):
        """트리의 (treeVersion, meta, id -> node, 고가치 노드 목록, 시작 노드 좌표)를 캐시한다."""
        layout_meta = self._db.get_tree_layout_blob(game)
        if layout_meta is None:
            return None
        tree_version, blob = layout_meta
        with self._lock:
            cached = self._tree_index_cache.get(game)
            if cached is not None and cached[0] == tree_version:
                return cached
        try:
            data = json.loads(blob.raw)
        except (ValueError, RecursionError):
            return None
        nodes_raw = data.get("nodes") if isinstance(data, dict) else None
        if not isinstance(nodes_raw, list):
            return None
        by_id: dict[str, dict[str, Any]] = {}
        high_value: list[tuple[str, dict[str, Any]]] = []
        class_starts: list[tuple[str, float, float]] = []
        for node in nodes_raw:
            if isinstance(node, dict) and type(node.get("id")) is int:
                nid = str(node["id"])
                by_id[nid] = node
                node_type = str(node.get("type") or "")
                node_name = node.get("name")
                if (
                    isinstance(node_name, str)
                    and node_name
                    and node_type in _HIGH_VALUE_PASSIVE_TYPES
                ):
                    high_value.append((nid, node))
                elif (
                    node_type == "ClassStart"
                    and isinstance(node_name, str)
                    and isinstance(node.get("x"), (int, float))
                    and isinstance(node.get("y"), (int, float))
                ):
                    class_starts.append(
                        (node_name, float(node["x"]), float(node["y"]))
                    )
        res = (tree_version, data, by_id, tuple(high_value), tuple(class_starts))
        with self._lock:
            self._tree_index_cache[game] = res
            return res

    def _index_list(self, game: GameId, category: DbCategory) -> list[dict[str, Any]]:
        try:
            blob = self._db.get_index_blob(game)
        except DbUnavailableError:
            return []
        with self._lock:
            cached = self._index_cache.get(game)
            if cached is not None and cached[0] == blob.etag:
                rows = cached[1].get(category)
                return rows if isinstance(rows, list) else []
        try:
            parsed = json.loads(blob.raw)
            if not isinstance(parsed, dict):
                return []
            by_cat: dict[str, list[dict[str, Any]]] = {
                cat: rows
                for cat in _INDEXED_CATEGORIES
                if isinstance((rows := parsed.get(cat)), list)
            }
        except (ValueError, TypeError):
            return []
        with self._lock:
            self._index_cache[game] = (blob.etag, by_cat)
        return by_cat.get(category, [])

    def _index_row(
        self, game: GameId, category: DbCategory, item_id: str
    ) -> dict[str, Any] | None:
        if VALID_DB_ID.fullmatch(item_id) is None:
            return None
        try:
            return self._db._index_rows(game).get((category, item_id))
        except DbUnavailableError:
            return None

    def _detail_json(
        self, game: GameId, category: DbCategory, item_id: str
    ) -> dict[str, Any] | None:
        try:
            blob = self._db.get_detail_blob(game, category, item_id)
        except (DbUnavailableError, InvalidDbIdError, ValueError):
            return None
        if blob is None:
            return None
        try:
            parsed = json.loads(blob.raw)
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, RecursionError):
            return None

    # -- 동적 사이트맵 인덱스 & 분할 샤드 --------------------------------------

    def _game_fingerprint(self, game: GameId) -> str:
        if not self._db.has_game(game):
            return f"{game}:none"
        try:
            manifest = self._db.manifest(game)
            files = manifest.get("files", {})
            index_sha = (
                files.get("index", {}).get("sha256", "")
                if isinstance(files, dict)
                else ""
            )
            tree_ver = str(manifest.get("treeVersion") or "")
            pob_ver = str(manifest.get("pobVersion") or "")
            return f"{game}:{pob_ver}:{tree_ver}:{index_sha[:12]}"
        except DbUnavailableError:
            return f"{game}:err"

    def _has_public_guides(self) -> bool:
        if self._guides is None:
            return False
        try:
            _, total = self._guides.list_public(sort="latest", page=1, page_size=1)
            return total > 0
        except Exception:
            return False

    def available_shards(self) -> list[str]:
        shards = ["core"]
        for game in _GAMES:
            if self._db.has_game(game):
                if self._db.class_index(game):
                    shards.append(f"{game}-classes")
                shards.extend(
                    [
                        f"{game}-items",
                        f"{game}-gems",
                        f"{game}-socketables",
                        f"{game}-passives",
                    ]
                )
        # Sitemaps 규격상 빈 <urlset>은 Google Search Console 오류가 되므로
        # 공개 가이드가 1편 이상 발행된 경우에만 guides 샤드를 노출한다.
        if self._has_public_guides():
            shards.append("guides")
        return shards

    def render_sitemap_index(self) -> tuple[bytes, str]:
        """분할 사이트맵 목록을 담은 `<sitemapindex>` XML과 ETag를 반환한다."""
        shards = self.available_shards()
        fp = (
            "|".join(self._game_fingerprint(g) for g in _GAMES) + "|" + ",".join(shards)
        )
        with self._lock:
            cached = self._sitemap_cache.get("__index__")
            if cached is not None and cached.fingerprint == fp:
                return cached.body, cached.etag

        entries: list[str] = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        ]
        for name in shards:
            loc = escape(f"{self._origin}/sitemaps/{name}.xml")
            entries.append(f"<sitemap><loc>{loc}</loc></sitemap>")
        entries.append("</sitemapindex>\n")
        body = "".join(entries).encode("utf-8")
        etag = sha256(body).hexdigest()[:24]
        with self._lock:
            self._sitemap_cache["__index__"] = CachedXmlPayload(
                fingerprint=fp, etag=etag, body=body, built_at=time.monotonic()
            )
        return body, etag

    def render_sitemap_shard(self, name: str) -> tuple[bytes, str] | None:
        """개별 분할 사이트맵(`<urlset>` + 다국어 `hreflang`) XML과 ETag를 반환한다."""
        if _SHARD_NAME_RE.fullmatch(name) is None:
            return None

        if name == "guides":
            if self._guides is None:
                return None
            with self._lock:
                cached = self._sitemap_cache.get(name)
                if (
                    cached is not None
                    and time.monotonic() - cached.built_at < _GUIDES_SITEMAP_TTL_SEC
                ):
                    return cached.body, cached.etag
            urls: list[str] = []
            try:
                page = 1
                while page <= 25:
                    records, total = self._guides.list_public(
                        sort="latest", page=page, page_size=50
                    )
                    if not records:
                        break
                    for rec in records:
                        # 가이드 상세 페이지는 guides_api·GuideReaderPage에서 단일 영문 정규 URL만 발행한다.
                        urls.append(
                            _xml_url_entry(
                                self._origin,
                                f"/g/{quote(rec.guide_id, safe='')}",
                                ("en",),
                                changefreq="weekly",
                                priority="0.8",
                            )
                        )
                    if page * 50 >= total:
                        break
                    page += 1
            except Exception:
                urls = []
            if not urls:
                with self._lock:
                    self._sitemap_cache.pop(name, None)
                return None
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
                ' xmlns:xhtml="http://www.w3.org/1999/xhtml">'
                + "".join(urls)
                + "</urlset>\n"
            ).encode("utf-8")
            etag = sha256(xml).hexdigest()[:24]
            with self._lock:
                self._sitemap_cache[name] = CachedXmlPayload(
                    fingerprint="guides", etag=etag, body=xml, built_at=time.monotonic()
                )
            return xml, etag

        if name == "core":
            fp = "|".join(self._game_fingerprint(g) for g in _GAMES)
            ja = self._japanese
            if ja:
                fp += "|ja:" + ja.fingerprint
            with self._lock:
                cached = self._sitemap_cache.get(name)
                if cached is not None and cached.fingerprint == fp:
                    return cached.body, cached.etag
            core_paths: list[tuple[str, str, str, bool]] = [
                ("/", "daily", "1.0", False),
                ("/db", "weekly", "0.9", False),
                ("/war", "hourly", "0.9", False),
                ("/guides", "daily", "0.9", False),
            ]
            for core_game in _GAMES:
                if not self._db.has_game(core_game):
                    continue
                for cat in _VALID_CATEGORIES:
                    if cat == "classes" and not self._db.class_index(core_game):
                        continue
                    has_ja = (
                        core_game == "poe2" and cat in _JA_CATEGORIES and ja is not None
                    )
                    core_paths.append(
                        (f"/db/{core_game}/{cat}", "weekly", "0.85", has_ja)
                    )
            body_urls = [
                _xml_url_entry(
                    self._origin,
                    path,
                    self._page_langs(has_ja),
                    changefreq=freq,
                    priority=prio,
                )
                for path, freq, prio, has_ja in core_paths
            ]
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
                ' xmlns:xhtml="http://www.w3.org/1999/xhtml">'
                + "".join(body_urls)
                + "</urlset>\n"
            ).encode("utf-8")
            etag = sha256(xml).hexdigest()[:24]
            with self._lock:
                self._sitemap_cache[name] = CachedXmlPayload(
                    fingerprint=fp, etag=etag, body=xml, built_at=time.monotonic()
                )
            return xml, etag

        game_str, _, category = name.partition("-")
        game: GameId = "poe2" if game_str == "poe2" else "poe1"
        if not self._db.has_game(game):
            return None

        fp = self._game_fingerprint(game)
        ja = self._japanese if game == "poe2" else None
        if ja:
            fp += "|ja:" + ja.fingerprint
        with self._lock:
            cached = self._sitemap_cache.get(name)
            if cached is not None and cached.fingerprint == fp:
                return cached.body, cached.etag

        url_chunks: list[str] = []
        if category in _INDEXED_CATEGORIES:
            cat_typed: DbCategory = category  # type: ignore[assignment]
            for row in self._index_list(game, cat_typed):
                item_id = row.get("id")
                if (
                    not isinstance(item_id, str)
                    or VALID_DB_ID.fullmatch(item_id) is None
                ):
                    continue
                url_chunks.append(
                    _xml_url_entry(
                        self._origin,
                        f"/db/{game}/{category}/{quote(item_id, safe='')}",
                        self._page_langs(bool(ja and ja.name(category, row))),
                        changefreq="weekly",
                        priority="0.7",
                    )
                )
        elif category == "classes":
            for slug, entry in self._db.class_index(game).items():
                if isinstance(entry, DbAscendancy):
                    url_chunks.append(
                        _xml_url_entry(
                            self._origin,
                            f"/db/{game}/classes/{slug}",
                            self._page_langs(
                                bool(ja and ja.name("classes", {"name": entry.name}))
                            ),
                            changefreq="monthly",
                            priority="0.75",
                        )
                    )
            if not url_chunks:
                return None
        elif category == "passives":
            tree = self._get_tree_nodes(game)
            if tree is not None:
                _, _, _, high_value, _ = tree
                for node_id, node in high_value:
                    url_chunks.append(
                        _xml_url_entry(
                            self._origin,
                            f"/db/{game}/passives/{node_id}",
                            self._page_langs(bool(ja and ja.name(category, node))),
                            changefreq="monthly",
                            priority="0.65",
                        )
                    )
        else:
            return None

        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
            ' xmlns:xhtml="http://www.w3.org/1999/xhtml">'
            + "".join(url_chunks)
            + "</urlset>\n"
        ).encode("utf-8")
        etag = sha256(xml).hexdigest()[:24]
        with self._lock:
            self._sitemap_cache[name] = CachedXmlPayload(
                fingerprint=fp, etag=etag, body=xml, built_at=time.monotonic()
            )
        return xml, etag

    # -- 서버사이드 SEO 헤드 · JSON-LD · 시맨틱 본문 렌더 ----------------------

    def _inject_html(
        self,
        index_html: Path,
        *,
        lang: LangCode,
        title: str,
        description: str,
        canonical_path: str,
        langs: tuple[LangCode, ...] | None = None,
        og_type: str = "website",
        og_image: str | None = None,
        noindex: bool = False,
        json_lds: list[Any] | None = None,
        semantic_body_html: str | None = None,
        status_code: int = 200,
        cache_control: str = _DB_PAGE_CACHE_CONTROL,
    ) -> HTMLResponse:
        raw_html = index_html.read_text(encoding="utf-8")
        if "</head>" not in raw_html:
            # 최소 스텁 HTML을 쓰는 단위 테스트를 깨뜨리지 않는다.
            return HTMLResponse(
                raw_html,
                status_code=status_code,
                headers={"Cache-Control": cache_control},
            )

        langs = langs or self._base_langs
        urls = {
            code: _html_escape_attr(_absolute_url(self._origin, canonical_path, code))
            for code in langs
        }

        safe_title = escape(title)
        safe_desc = _html_escape_attr(_compact_text(description))
        safe_canon = urls["en" if noindex else lang]
        safe_img = _html_escape_attr(og_image or f"{self._origin}/og-card.png")

        head_tags = [
            f"<title>{safe_title}</title>\n",
            f'<meta name="description" content="{safe_desc}" />\n',
            f'<meta property="og:type" content="{escape(og_type)}" />\n',
            f'<meta property="og:locale" content="{_LOCALES[lang]}" />\n',
            *(
                f'<meta property="og:locale:alternate" content="{_LOCALES[code]}" />\n'
                for code in langs
                if code != lang
            ),
            f'<meta property="og:title" content="{safe_title}" />\n',
            f'<meta property="og:description" content="{safe_desc}" />\n',
            f'<meta property="og:url" content="{safe_canon}" />\n',
            f'<meta property="og:image" content="{safe_img}" />\n',
            f'<meta name="twitter:title" content="{safe_title}" />\n',
            f'<meta name="twitter:description" content="{safe_desc}" />\n',
            f'<meta name="twitter:image" content="{safe_img}" />\n',
        ]
        if noindex:
            head_tags.append('<meta name="robots" content="noindex, follow" />\n')
        else:
            head_tags.extend(
                [
                    f'<link rel="canonical" href="{safe_canon}" />\n',
                    *(
                        f'<link rel="alternate" hreflang="{code}" href="{url}" />\n'
                        for code, url in urls.items()
                    ),
                    f'<link rel="alternate" hreflang="x-default" href="{urls["en"]}" />\n',
                ]
            )
        if json_lds:
            for item in json_lds:
                head_tags.append(_json_ld_tag(item))

        head, sep, body = raw_html.partition("</head>")
        head = _HTML_LANG_RE.sub(rf"\g<1>{lang}\g<3>", head, count=1)
        head = _HEAD_SEO_RE.sub("", head)
        if semantic_body_html and _EMPTY_ROOT_MARKER in body:
            ssr_block = (
                '<div id="root">'
                '<main class="pob-ssr-shell" style="min-height:100vh;background:#08080a;color:#e4dfd3;padding:32px 24px;font-family:system-ui,sans-serif">'
                f"{semantic_body_html}"
                "</main></div>"
            )
            body = body.replace(_EMPTY_ROOT_MARKER, ssr_block, 1)

        return HTMLResponse(
            head + "".join(head_tags) + sep + body,
            status_code=status_code,
            headers={"Cache-Control": cache_control},
        )

    def _breadcrumb(self, items: list[tuple[str, str]]) -> dict[str, Any]:
        return {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": idx,
                    "name": name,
                    "item": f"{self._origin}{path}",
                }
                for idx, (name, path) in enumerate(items, start=1)
            ],
        }

    def _lang_switch_links(self, path: str, langs: tuple[LangCode, ...]) -> str:
        links = " · ".join(
            f'<a href="{escape(_lang_path(path, code))}" hreflang="{code}">{_LANG_LABELS[code]}</a>'
            for code in langs
        )
        return f'<nav aria-label="Language">{links}</nav>'

    def _render_not_found(
        self, index_html: Path, path: str, lang: LangCode
    ) -> HTMLResponse:
        if lang == "ja":
            lang = "en"
        title = (
            "DB 항목을 찾을 수 없습니다 | POB AGENT"
            if lang == "ko"
            else "Entry Not Found — PoE Database | POB AGENT"
        )
        desc = (
            "요청하신 Path of Exile DB 항목을 찾을 수 없습니다."
            if lang == "ko"
            else "The requested Path of Exile database entry could not be found."
        )
        body = (
            f"<h1>{escape(title)}</h1>"
            f"<p>{escape(desc)}</p>"
            '<p><a href="/db">POB AGENT DB</a></p>'
        )
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path=path,
            noindex=True,
            semantic_body_html=body,
            status_code=404,
            cache_control="no-store",
        )

    def _render_db_category_page(
        self,
        index_html: Path,
        *,
        game: GameId,
        category: str,
        lang: LangCode,
        is_root_db: bool = False,
        ja: _JapaneseDb | None = None,
    ) -> HTMLResponse:
        langs = self._page_langs(ja is not None)
        if lang not in langs:
            lang = "en"
        game_en, game_ko = _GAME_LABELS[game]
        sec = _SECTION_META[category]
        if is_root_db:
            canon = "/db"
            if lang == "ko":
                title = "PoE 2 · PoE 1 한글·영문 통합 DB — 장비·스킬 젬·패시브·룬·어픽스 | POB AGENT"
                desc = "Path of Exile 2 & 1 공식 패치 데이터 기반 장비, 스킬 젬, 패시브 트리, 룬/주얼, 어픽스, 패치 변경 이력 통합 데이터베이스."
            else:
                title = "PoE 2 & PoE 1 Database — Items, Gems, Passives, Runes & Affixes | POB AGENT"
                desc = "Complete Path of Exile 2 and PoE 1 database powered by native PoB game data: uniques, skill gems, passive tree nodes, runes, affixes, and patch diffs."
        else:
            canon = f"/db/{game}/{category}"
            if lang == "ja":
                title = f"{game_en} {sec['ja']} DB | POB AGENT"
                desc = f"{game_en}の{sec['ja']}。{sec['desc_ja']}"
            elif lang == "ko":
                title = f"{game_ko} {sec['ko']} DB ({sec['en']}) | POB AGENT"
                desc = f"{game_ko} {sec['ko']} DB — {sec['desc_ko']}"
            else:
                title = f"{game_en} {sec['en']} Database ({sec['ko']}) | POB AGENT"
                desc = f"{game_en} {sec['en']} — {sec['desc_en']}"

        if lang == "ja":
            nav_links = [
                f'<a href="/db/poe2/{c}?lang=ja">{escape(_SECTION_META[c]["ja"])}</a>'
                for c in _JA_CATEGORIES
            ]
        else:
            nav_links = [
                f'<a href="{escape(_lang_path(f"/db/{g}/{c}", lang))}">{escape(_GAME_LABELS[g][1 if lang == "ko" else 0])} {escape(_SECTION_META[c][lang])}</a>'
                for g in _GAMES
                if self._db.has_game(g)
                for c in _VALID_CATEGORIES
            ]

        sample_links: list[str] = []
        if category in _INDEXED_CATEGORIES and self._db.has_game(game):
            cat_typed: DbCategory = category  # type: ignore[assignment]
            rows = self._index_list(game, cat_typed)
            for row in rows:
                if len(sample_links) >= _MAX_COLLECTION_LINKS:
                    break
                item_id = row.get("id")
                if not isinstance(item_id, str):
                    continue
                en_n = str(row.get("name") or item_id)
                if lang == "ja" and ja:
                    local = ja.name(category, row)
                    if not local:
                        continue
                else:
                    local = str(row.get("nameKo") or "")
                label = _display_name(en_n, local, lang)
                href = _lang_path(
                    f"/db/{game}/{category}/{quote(item_id, safe='')}", lang
                )
                sample_links.append(
                    f'<li><a href="{escape(href)}">{escape(label)}</a></li>'
                )
        elif category == "classes":
            sample_links = self._class_links(game, lang, ja)
            if not sample_links:
                return self._render_not_found(index_html, canon, lang)
        elif category == "passives" and self._db.has_game(game):
            tree = self._get_tree_nodes(game)
            if tree is not None:
                _, _, _, high_value, _ = tree
                for node_id, node in high_value:
                    if len(sample_links) >= _MAX_COLLECTION_LINKS:
                        break
                    node_name = str(node.get("name") or "")
                    if lang == "ja" and ja:
                        local = ja.name(category, node)
                        if not local:
                            continue
                    else:
                        local, _, _ = self._passive_ko(game, node)
                    label = _display_name(node_name, local, lang)
                    href = _lang_path(f"/db/{game}/passives/{node_id}", lang)
                    sample_links.append(
                        f'<li><a href="{escape(href)}">{escape(label)}</a></li>'
                    )

        nav_label = (
            "DBのカテゴリー"
            if lang == "ja"
            else ("데이터베이스 분류" if lang == "ko" else "Database sections")
        )
        body = (
            f"<h1>{escape(title)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links(canon, langs)
            + f'<nav aria-label="{nav_label}">{" · ".join(nav_links)}</nav>'
            + (f"<ul>{''.join(sample_links)}</ul>" if sample_links else "")
        )
        crumbs = [("POB AGENT", "/"), ("DB", "/db")]
        if not is_root_db:
            crumbs.append((sec[lang], _lang_path(canon, lang)))
        json_lds = [
            {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": title,
                "description": desc,
                "url": _absolute_url(self._origin, canon, lang),
                **({"inLanguage": "ja"} if lang == "ja" else {}),
            },
            self._breadcrumb(crumbs),
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path=canon,
            langs=langs,
            json_lds=json_lds,
            semantic_body_html=body,
        )

    def _class_links(
        self, game: GameId, lang: LangCode, ja: _JapaneseDb | None
    ) -> list[str]:
        entries = self._db.class_index(game)
        names = self._get_ko_dict(game).get("classes", {}) if lang != "ja" else {}

        def link(slug: str) -> str:
            name = entries[slug].name
            local = names.get(name)
            if lang == "ja" and ja:
                local = ja.name("classes", {"name": name})
                if not local:
                    return escape(name)
            href = _lang_path(f"/db/{game}/classes/{slug}", lang)
            return f'<a href="{escape(href)}">{escape(_display_name(name, local, lang))}</a>'

        links = []
        bloodlines = []
        for slug, entry in entries.items():
            if isinstance(entry, DbBaseClass):
                children = "".join(
                    f"<li>{link(child)}</li>" for child in entry.ascendancies
                )
                links.append(f"<li>{link(slug)}<ul>{children}</ul></li>")
            elif entry.base_name is None:
                bloodlines.append(f"<li>{link(slug)}</li>")
        if bloodlines:
            heading = "혈통" if lang == "ko" else "Bloodlines"
            links.append(f"<li>{heading}<ul>{''.join(bloodlines)}</ul></li>")
        return links

    def _render_class_detail(
        self, index_html: Path, *, game: GameId, slug: str, lang: LangCode
    ) -> HTMLResponse:
        entries = self._db.class_index(game)
        entry = entries.get(slug)
        # 기본 직업 딥링크는 UI에서 선택되는 첫 전직의 정규 주소로 통일한다.
        if isinstance(entry, DbBaseClass):
            slug = entry.ascendancies[0]
            entry = entries[slug]
        canon = f"/db/{game}/classes/{slug}"
        if not isinstance(entry, DbAscendancy):
            return self._render_not_found(index_html, canon, lang)

        ja = self._japanese if game == "poe2" else None
        ja_name = ja.name("classes", {"name": entry.name}) if ja else None
        langs = self._page_langs(ja_name is not None)
        if lang not in langs:
            lang = "en"
        if lang == "ja" and ja:
            local = ja_name
            names = ja.data["classes"]
        else:
            names = self._get_ko_dict(game).get("classes", {})
            local = names.get(entry.name)
        display = _display_name(entry.name, local, lang)
        parent = entry.base_name
        if parent and lang != "en":
            parent = names.get(parent, parent)

        lines = []
        summary = []
        for node in entry.notables:
            name = node["name"].strip()
            node = {**node, "name": name}
            translated = (
                ja.name("passives", node)
                if lang == "ja" and ja
                else self._passive_ko(game, node)[0]
            )
            lines.append(_display_name(name, translated, lang))
            summary.append(translated if lang != "en" and translated else name)

        game_en, game_ko = _GAME_LABELS[game]
        if lang == "ja":
            title = f"{display} — {game_en} {parent} アセンダンシー | POB AGENT"
            desc = f"{game_en}の{parent}のアセンダンシー「{display}」のパッシブツリー。"
            if summary:
                desc += f"主なパッシブスキルは{'、'.join(summary[:3])}です。"
        elif lang == "ko":
            kind = f"{parent} 전직" if parent else "혈통"
            title = f"{display} — {game_ko} {kind} | POB AGENT"
            desc = f"{game_ko} {kind} {display} 패시브 트리"
            if summary:
                desc += f" — 주요 패시브 {', '.join(summary[:3])}"
        else:
            kind = f"{parent} Ascendancy" if parent else "Bloodline"
            title = f"{display} — {game_en} {kind} | POB AGENT"
            desc = f"Explore the {entry.name} passive tree in {game_en} ({kind})"
            if summary:
                desc += f" with notable skills including {', '.join(summary[:3])}"
            desc += "."
        return self._render_term(
            index_html,
            category="classes",
            canon=canon,
            lang=lang,
            langs=langs,
            en_name=entry.name,
            local_name=local,
            title=title,
            desc=desc,
            lines=lines,
        )

    def _localize_stat(
        self, game: GameId, line: str, lang: LangCode, ja: _JapaneseDb | None
    ) -> str:
        """선택된 언어에 맞춰 단일 능력치 문장을 번역한다."""
        if lang == "ja" and ja is not None:
            return ja.stat(line)
        if lang == "ko":
            return self._translate_stat(game, line)
        return line

    def _localize_term(
        self, table: Mapping[str, Mapping[LangCode, str]], key: str, lang: LangCode
    ) -> str:
        row = table.get(key)
        if row is not None:
            return row.get(lang) or row["en"]
        return key

    def _format_requirements(
        self, reqs: Any, req_level: Any, lang: LangCode
    ) -> str | None:
        """아이템/젬의 레벨·힘·민첩·지능 요구 조건을 언어별로 조합한다."""
        req_dict = reqs if isinstance(reqs, dict) else {}
        lvl = req_dict.get("level") or req_level
        parts: list[str] = []
        if isinstance(lvl, (int, float)) and lvl > 0:
            lvl_i = int(lvl)
            parts.append(
                f"레벨 {lvl_i}"
                if lang == "ko"
                else (f"レベル {lvl_i}" if lang == "ja" else f"Level {lvl_i}")
            )
        for attr_key, code in (("str", "str"), ("dex", "dex"), ("int", "int")):
            val = req_dict.get(attr_key)
            if isinstance(val, (int, float)) and val > 0:
                attr_label = _COLOR_LABELS[code][lang]
                parts.append(f"{attr_label} {int(val)}")
        return " · ".join(parts) if parts else None

    def _format_item_properties(
        self, item_obj: Mapping[str, Any], lang: LangCode
    ) -> list[tuple[str, str]]:
        """장비의 방어력·공격력·홈 등 핵심 수치 속성을 요약한다."""
        props = item_obj.get("properties")
        if not isinstance(props, dict):
            props = {}
        facts: list[tuple[str, str]] = []
        scalar_specs: tuple[tuple[str, dict[LangCode, str], str], ...] = (
            ("armour", {"en": "Armour", "ko": "방어도", "ja": "アーマー"}, ""),
            ("evasion", {"en": "Evasion Rating", "ko": "회피", "ja": "回避力"}, ""),
            (
                "energyShield",
                {"en": "Energy Shield", "ko": "에너지 보호막", "ja": "エナジーシールド"},
                "",
            ),
            ("ward", {"en": "Ward", "ko": "수호", "ja": "ワード"}, ""),
            ("blockChance", {"en": "Block Chance", "ko": "막기 확률", "ja": "ブロック率"}, "%"),
            (
                "critChance",
                {"en": "Critical Strike Chance", "ko": "치명타 확률", "ja": "クリティカル率"},
                "%",
            ),
            (
                "attackRate",
                {"en": "Attacks per Second", "ko": "초당 공격 횟수", "ja": "秒間攻撃回数"},
                "",
            ),
            (
                "weaponRange",
                {"en": "Weapon Range", "ko": "무기 사거리", "ja": "武器射程"},
                "",
            ),
            (
                "reloadTime",
                {"en": "Reload Time", "ko": "재장전 시간", "ja": "リロード時間"},
                "s",
            ),
            ("duration", {"en": "Duration", "ko": "지속시간", "ja": "持続時間"}, "s"),
        )
        for key, labels, suffix in scalar_specs:
            val = props.get(key)
            if isinstance(val, (int, float)) and val > 0:
                facts.append((labels[lang], f"{val}{suffix}"))

        dmg_ranges: tuple[tuple[str, str, dict[LangCode, str]], ...] = (
            ("physicalMin", "physicalMax", {"en": "Physical Damage", "ko": "물리 피해", "ja": "物理ダメージ"}),
            ("fireMin", "fireMax", {"en": "Fire Damage", "ko": "화염 피해", "ja": "火ダメージ"}),
            ("coldMin", "coldMax", {"en": "Cold Damage", "ko": "냉기 피해", "ja": "冷気ダメージ"}),
            ("lightningMin", "lightningMax", {"en": "Lightning Damage", "ko": "번개 피해", "ja": "雷ダメージ"}),
            ("chaosMin", "chaosMax", {"en": "Chaos Damage", "ko": "카오스 피해", "ja": "混沌ダメージ"}),
        )
        for min_k, max_k, labels in dmg_ranges:
            vmin, vmax = props.get(min_k), props.get(max_k)
            if isinstance(vmin, (int, float)) and isinstance(vmax, (int, float)) and vmax > 0:
                facts.append((labels[lang], f"{vmin}–{vmax}"))

        max_runes = item_obj.get("maxRuneSockets")
        if isinstance(max_runes, int) and max_runes > 0:
            label = (
                "최대 룬 슬롯"
                if lang == "ko"
                else ("最大ルーンソケット" if lang == "ja" else "Max Rune Sockets")
            )
            facts.append((label, str(max_runes)))
        return facts

    def _format_gem_facts(
        self,
        row: Mapping[str, Any],
        tip: Mapping[str, Any],
        detail: Mapping[str, Any],
        lang: LangCode,
    ) -> list[tuple[str, str]]:
        """스킬/보조 젬의 속성·태그·시전·레벨 정보를 요약한다."""
        facts: list[tuple[str, str]] = []
        color = str(row.get("color") or tip.get("color") or "")
        if color in _COLOR_LABELS:
            attr_label = "주 능력치" if lang == "ko" else ("属性" if lang == "ja" else "Attribute")
            facts.append((attr_label, _COLOR_LABELS[color][lang]))

        tag_str = str(row.get("tagString") or tip.get("tagString") or "").strip()
        if tag_str:
            tag_label = "태그" if lang == "ko" else ("タグ" if lang == "ja" else "Tags")
            facts.append((tag_label, tag_str))

        families = row.get("gemFamily") or tip.get("gemFamily")
        if isinstance(families, list) and families:
            fam_str = ", ".join(str(f) for f in families if isinstance(f, str) and f)
            if fam_str:
                fam_label = "계열" if lang == "ko" else ("系統" if lang == "ja" else "Gem Family")
                facts.append((fam_label, fam_str))

        max_lvl = row.get("maxLevel") or tip.get("maxLevel")
        if isinstance(max_lvl, int) and max_lvl > 0:
            lvl_label = "최대 레벨" if lang == "ko" else ("最大レベル" if lang == "ja" else "Max Level")
            facts.append((lvl_label, str(max_lvl)))

        props = tip.get("properties")
        if isinstance(props, dict):
            prop_specs: tuple[tuple[str, dict[LangCode, str], str], ...] = (
                ("castTime", {"en": "Cast Time", "ko": "시전 시간", "ja": "詠唱時間"}, "s"),
                ("attackTime", {"en": "Attack Time", "ko": "공격 시간", "ja": "攻撃時間"}, "s"),
                ("cooldown", {"en": "Cooldown", "ko": "재사용 대기시간", "ja": "クールダウン"}, "s"),
                ("cost", {"en": "Resource Cost", "ko": "자원 소모", "ja": "コスト"}, ""),
                ("costMultiplier", {"en": "Cost Multiplier", "ko": "마나 배율", "ja": "コスト倍率"}, "%"),
                ("reservation", {"en": "Reservation", "ko": "점유", "ja": "リザーブ"}, ""),
                ("critChance", {"en": "Critical Strike Chance", "ko": "치명타 확률", "ja": "クリティカル率"}, "%"),
                (
                    "damageEffectiveness",
                    {"en": "Effectiveness of Added Damage", "ko": "추가 피해 효과", "ja": "追加ダメージ効率"},
                    "%",
                ),
            )
            for key, labels, suffix in prop_specs:
                val = props.get(key)
                if val is not None and val != "" and val != 0:
                    facts.append((labels[lang], f"{val}{suffix}"))

        avail_lvls = detail.get("availableLevels")
        if isinstance(avail_lvls, list) and len(avail_lvls) > 1:
            span_label = (
                "지원 레벨 구간"
                if lang == "ko"
                else ("収録レベル範囲" if lang == "ja" else "Available Levels")
            )
            facts.append((span_label, f"{avail_lvls[0]} – {avail_lvls[-1]}"))
        return facts

    def _format_history_lines(self, history: Any, lang: LangCode) -> list[str]:
        """패치 변경 이력 목록을 간결한 문장으로 정리한다."""
        if not isinstance(history, list):
            return []
        field_labels: dict[str, dict[LangCode, str]] = {
            "energyShield": {"en": "Energy Shield", "ko": "에너지 보호막", "ja": "エナジーシールド"},
            "evasion": {"en": "Evasion", "ko": "회피", "ja": "回避力"},
            "armour": {"en": "Armour", "ko": "방어도", "ja": "アーマー"},
            "ward": {"en": "Ward", "ko": "수호", "ja": "ワード"},
            "level": {"en": "Req Level", "ko": "요구 레벨", "ja": "必要レベル"},
            "str": {"en": "Str", "ko": "힘", "ja": "筋力"},
            "dex": {"en": "Dex", "ko": "민첩", "ja": "器用さ"},
            "int": {"en": "Int", "ko": "지능", "ja": "知性"},
            "maxRuneSockets": {"en": "Max Rune Sockets", "ko": "최대 룬 슬롯", "ja": "最大ルーンソケット"},
        }
        out: list[str] = []
        for entry in history[:5]:
            if not isinstance(entry, dict):
                continue
            from_lbl = str(entry.get("fromLabel") or entry.get("fromVersion") or "")
            to_lbl = str(entry.get("toLabel") or entry.get("toVersion") or "")
            direction = str(entry.get("direction") or "changed")
            dir_lbl = _HISTORY_DIR_LABELS.get(direction, _HISTORY_DIR_LABELS["changed"])[lang]
            span = f"{from_lbl} → {to_lbl}".strip(" →")
            changes = entry.get("changes")
            change_parts: list[str] = []
            if isinstance(changes, list):
                for ch in changes[:3]:
                    if not isinstance(ch, dict):
                        continue
                    raw_field = str(ch.get("field") or "").split(".")[-1]
                    field = field_labels[raw_field][lang] if raw_field in field_labels else raw_field
                    before, after = ch.get("before"), ch.get("after")
                    if field and before is not None and after is not None:
                        change_parts.append(f"{field}: {before} → {after}")
            detail_txt = f" — {', '.join(change_parts)}" if change_parts else ""
            if span:
                out.append(f"[{dir_lbl}] {span}{detail_txt}")
        return out

    def _related_item_links(
        self,
        game: GameId,
        category: DbCategory,
        row: Mapping[str, Any],
        lang: LangCode,
        ja: _JapaneseDb | None,
    ) -> list[tuple[str, str]]:
        """같은 분류/부위의 형제 아이템·젬·소켓 아이템 내부 링크를 생성한다."""
        cur_id = str(row.get("id") or "")
        kind = row.get("kind")
        item_type = row.get("itemType")
        slot_group = row.get("slotGroup")
        support = row.get("support")
        color = row.get("color")

        candidates: list[tuple[int, dict[str, Any]]] = []
        for sib in self._index_list(game, category):
            sib_id = sib.get("id")
            if not isinstance(sib_id, str) or sib_id == cur_id:
                continue
            if lang == "ja":
                if not ja or not ja.name(category, sib):
                    continue
            # 동일 세부 유형일수록 우선순위를 높인다.
            score = 0
            if kind and sib.get("kind") == kind:
                score += 3
            if item_type and sib.get("itemType") == item_type:
                score += 4
            if slot_group and sib.get("slotGroup") == slot_group:
                score += 2
            if category == "gems" and support is not None and sib.get("support") == support:
                score += 3
            if category == "gems" and color and sib.get("color") == color:
                score += 2
            if lang == "ko" and sib.get("nameKo"):
                score += 1
            if score > 0:
                candidates.append((score, sib))
                if len(candidates) >= 80 and score >= 5:
                    break

        candidates.sort(key=lambda pair: -pair[0])
        links: list[tuple[str, str]] = []
        for _, sib in candidates[:6]:
            sib_id = str(sib["id"])
            en_n = str(sib.get("name") or sib_id)
            local = (
                ja.name(category, sib)
                if lang == "ja" and ja
                else str(sib.get("nameKo") or "")
            )
            label = _display_name(en_n, local, lang)
            href = _lang_path(f"/db/{game}/{category}/{quote(sib_id, safe='')}", lang)
            links.append((label, href))
        return links

    def _format_anoint_recipe(
        self,
        game: GameId,
        recipe: Any,
        lang: LangCode,
        ja: _JapaneseDb | None,
    ) -> str | None:
        """성유(PoE 1) 또는 액체 감정(PoE 2) 주입 레시피를 언어별로 변환한다."""
        if not isinstance(recipe, list) or not recipe:
            return None
        table = _ANOINT_EMOTIONS if game == "poe2" else _ANOINT_OILS
        names: list[str] = []
        for key in recipe:
            if not isinstance(key, str) or not key:
                continue
            pair = table.get(key)
            if pair is None:
                names.append(key)
                continue
            full_en, full_ko = pair
            if lang == "ko":
                names.append(full_ko)
            elif lang == "ja" and ja is not None:
                ja_item = ja.data.get("items", {}).get(full_en)
                names.append(str(ja_item) if ja_item else full_en)
            else:
                names.append(full_en)
        return " · ".join(names) if names else None

    def _nearest_tree_sector(
        self,
        game: GameId,
        node: Mapping[str, Any],
        class_starts: tuple[tuple[str, float, float], ...],
        lang: LangCode,
    ) -> str | None:
        """노드 좌표를 기준으로 가장 가까운 시작 클래스 영역을 반환한다."""
        nx, ny = node.get("x"), node.get("y")
        if not class_starts or not isinstance(nx, (int, float)) or not isinstance(ny, (int, float)):
            return None
        nearest_name = min(
            class_starts,
            key=lambda cs: math.hypot(float(nx) - cs[1], float(ny) - cs[2]),
        )[0]
        sector = _CLASS_START_SECTORS.get(game, {}).get(nearest_name)
        return sector[lang] if sector else None

    def _related_passive_links(
        self,
        game: GameId,
        nid: str,
        node: Mapping[str, Any],
        by_id: Mapping[str, dict[str, Any]],
        high_value: tuple[tuple[str, dict[str, Any]], ...],
        lang: LangCode,
        ja: _JapaneseDb | None,
    ) -> list[tuple[str, str]]:
        """연결된 이웃 및 동일 영역의 주요 패시브 노드 링크를 수집한다."""
        asc = node.get("ascendancy")
        seen: set[str] = {nid}
        picked: list[tuple[str, dict[str, Any]]] = []

        # 1) 그래프 연결 기준 4홉 이내의 고가치 노드를 우선 수집한다.
        queue: deque[tuple[str, int]] = deque([(nid, 0)])
        while queue and len(picked) < 6:
            cur_id, dist = queue.popleft()
            if dist >= 4:
                continue
            cur = by_id.get(cur_id)
            if not cur:
                continue
            for lid in cur.get("linked") or ():
                slid = str(lid)
                if slid in seen:
                    continue
                seen.add(slid)
                ln = by_id.get(slid)
                if not ln:
                    continue
                if ln.get("type") in _HIGH_VALUE_PASSIVE_TYPES and ln.get("name"):
                    picked.append((slid, ln))
                    if len(picked) >= 6:
                        break
                queue.append((slid, dist + 1))

        # 2) 주변에 고가치 노드가 부족하면 같은 전직 또는 메인 트리 좌표 거리순으로 보완한다.
        if len(picked) < 6 and isinstance(node.get("x"), (int, float)) and isinstance(node.get("y"), (int, float)):
            nx, ny = float(node["x"]), float(node["y"])
            same_scope = [
                (
                    math.hypot(nx - float(cand["x"]), ny - float(cand["y"])),
                    cid,
                    cand,
                )
                for cid, cand in high_value
                if cid not in seen
                and cand.get("ascendancy") == asc
                and isinstance(cand.get("x"), (int, float))
                and isinstance(cand.get("y"), (int, float))
            ]
            same_scope.sort(key=lambda item: item[0])
            for _, cid, cand in same_scope:
                if len(picked) >= 8:
                    break
                picked.append((cid, cand))

        links: list[tuple[str, str]] = []
        for cid, cand in picked:
            if len(links) >= 6:
                break
            en_n = str(cand.get("name") or "")
            if not en_n:
                continue
            if lang == "ja":
                local = ja.name("passives", cand) if ja else None
                if not local:
                    continue
            else:
                local, _, _ = self._passive_ko(game, cand)
            label = _display_name(en_n, local, lang)
            href = _lang_path(f"/db/{game}/passives/{cid}", lang)
            links.append((label, href))
        return links

    def _section_nav_links(self, game: GameId, lang: LangCode) -> list[tuple[str, str]]:
        """현재 게임 및 언어에 맞는 DB 섹션 탐색 링크를 생성한다."""
        cats: tuple[str, ...] = (
            _JA_CATEGORIES
            if lang == "ja"
            else tuple(
                c
                for c in _VALID_CATEGORIES
                if c != "classes" or bool(self._db.class_index(game))
            )
        )
        return [
            (_SECTION_META[c][lang], _lang_path(f"/db/{game}/{c}", lang))
            for c in cats
        ]

    def _mod_pool_examples(
        self,
        game: GameId,
        pools: list[dict[str, Any]],
        lang: LangCode,
        ja: _JapaneseDb | None,
    ) -> list[str]:
        # 대형 옵션 풀의 전체 목록은 상세 UI에서 제공한다. SSR은 현행 예시만 보여 준다.
        examples: list[str] = []
        suffix = {"ko": "Ko", "ja": "Ja", "en": ""}[lang]
        for pool in pools:
            for option in pool["options"]:
                if option.get("legacy"):
                    continue
                label = option.get(f"label{suffix}")
                lines = option.get(f"lines{suffix}")
                if not label and not lines:
                    lines = option.get("lines") or []
                    if lang == "ko":
                        lines = [self._translate_stat(game, line) for line in lines]
                    elif lang == "ja" and ja:
                        lines = [ja.stat(line) for line in lines]
                text = label or " / ".join(lines) or option["label"]
                example = _compact_text(text)
                if example and example not in examples:
                    examples.append(example)
                    if len(examples) == 3:
                        return examples
        return examples

    def _render_item_detail(
        self,
        index_html: Path,
        *,
        game: GameId,
        category: DbCategory,
        item_id: str,
        lang: LangCode,
    ) -> HTMLResponse:
        row = self._index_row(game, category, item_id)
        detail = self._detail_json(game, category, item_id)
        if row is None or detail is None:
            return self._render_not_found(
                index_html, f"/db/{game}/{category}/{item_id}", lang
            )

        game_en, game_ko = _GAME_LABELS[game]
        en_name = str(row.get("name") or detail.get("name") or item_id)
        ja = self._japanese if game == "poe2" else None
        ja_name = ja.name(category, row) if ja else None
        langs = self._page_langs(ja_name is not None)
        if lang not in langs:
            lang = "en"
        local_name = ja_name if lang == "ja" else str(row.get("nameKo") or "")
        disp_name = _display_name(en_name, local_name, lang)
        base_en = str(row.get("baseName") or "")
        base_ko = str(row.get("baseNameKo") or "")
        kind_key = str(
            row.get("kind")
            or (
                "support"
                if row.get("support")
                else "active"
                if category == "gems"
                else ""
            )
        )
        kind_ko, kind_en = _KIND_LABELS.get(kind_key, ("", ""))

        stat_lines: list[str] = []
        rendered_slots = False
        summary_facts: list[tuple[str, str]] = []
        extra_sections: list[tuple[str, list[str]]] = []

        kind_label_map = {
            "en": kind_en or _SECTION_META[category]["en"],
            "ko": kind_ko or _SECTION_META[category]["ko"],
            "ja": _JA_KIND_LABELS.get(kind_key, _SECTION_META[category]["ja"]),
        }
        game_label = game_ko if lang == "ko" else game_en
        summary_facts.append(
            ("게임" if lang == "ko" else ("ゲーム" if lang == "ja" else "Game"), game_label)
        )
        summary_facts.append(
            (
                "분류" if lang == "ko" else ("分類" if lang == "ja" else "Category"),
                kind_label_map[lang],
            )
        )

        item_obj = detail.get("item")
        if not isinstance(item_obj, dict):
            item_obj = {}

        count = row.get("modPoolCount")
        pools = detail.get("modPools") if count else None
        if category == "items":
            for key in ("implicits", "explicits", "enchantModifiers"):
                vals = item_obj.get(key)
                if isinstance(vals, list):
                    stat_lines.extend(str(v) for v in vals if isinstance(v, str))
            if not stat_lines:
                stat_lines = [
                    str(s)
                    for s in (row.get("summaryLines") or [])
                    if isinstance(s, str)
                ]

            if base_en and base_en != en_name:
                base_disp = (
                    str(ja.data["items"].get(base_en, base_en))
                    if lang == "ja" and ja
                    else (base_ko or base_en if lang == "ko" else base_en)
                )
                summary_facts.append(
                    (
                        "베이스 아이템"
                        if lang == "ko"
                        else ("ベースアイテム" if lang == "ja" else "Base Item"),
                        base_disp,
                    )
                )

            item_type = str(row.get("itemType") or detail.get("itemType") or "")
            if item_type:
                summary_facts.append(
                    (
                        "장비 유형"
                        if lang == "ko"
                        else ("アイテム種別" if lang == "ja" else "Item Type"),
                        self._localize_term(_ITEM_TYPE_LABELS, item_type, lang),
                    )
                )

            slot_group = str(row.get("slotGroup") or detail.get("slotGroup") or "")
            if slot_group and slot_group in _SLOT_GROUP_LABELS:
                summary_facts.append(
                    (
                        "장착 부위"
                        if lang == "ko"
                        else ("装備部位" if lang == "ja" else "Equipment Slot"),
                        self._localize_term(_SLOT_GROUP_LABELS, slot_group, lang),
                    )
                )

            defence_type = str(row.get("defenceType") or "")
            if defence_type and defence_type in _DEFENCE_LABELS:
                summary_facts.append(
                    (
                        "방어 유형"
                        if lang == "ko"
                        else ("防御タイプ" if lang == "ja" else "Defence Type"),
                        self._localize_term(_DEFENCE_LABELS, defence_type, lang),
                    )
                )

            req_str = self._format_requirements(
                item_obj.get("requirements"), row.get("reqLevel"), lang
            )
            if req_str:
                summary_facts.append(
                    (
                        "요구 조건"
                        if lang == "ko"
                        else ("必要条件" if lang == "ja" else "Requirements"),
                        req_str,
                    )
                )

            summary_facts.extend(self._format_item_properties(item_obj, lang))

            variants = item_obj.get("variants") or detail.get("variants")
            if not pools and isinstance(variants, list) and variants:
                var_labels = [
                    str(v.get("name") or v.get("label") or "")
                    if isinstance(v, dict)
                    else str(v)
                    for v in variants[:8]
                ]
                var_labels = [v for v in var_labels if v]
                if var_labels:
                    extra_sections.append(
                        (
                            "변형 옵션"
                            if lang == "ko"
                            else ("バリエーション" if lang == "ja" else "Variants"),
                            var_labels,
                        )
                    )

        elif category == "gems":
            tip = detail.get("tooltip")
            if not isinstance(tip, dict):
                tip = {}
            tip_desc = tip.get("description")
            if isinstance(tip_desc, str) and tip_desc:
                stat_lines.append(tip_desc)
            for st in tip.get("stats") or []:
                if isinstance(st, str) and st not in stat_lines:
                    stat_lines.append(st)
            # tooltip.stats가 비어 있는 젬은 statSets에서 실제 효과 문구를 수집한다.
            for stat_set in tip.get("statSets") or []:
                if not isinstance(stat_set, dict):
                    continue
                for st_row in stat_set.get("stats") or []:
                    st_text = (
                        st_row.get("text")
                        if isinstance(st_row, dict)
                        else (st_row if isinstance(st_row, str) else None)
                    )
                    if isinstance(st_text, str) and st_text and st_text not in stat_lines:
                        stat_lines.append(st_text)
            if not stat_lines and isinstance(row.get("summaryLine"), str):
                stat_lines.append(row["summaryLine"])

            req_str = self._format_requirements(
                tip.get("requirements"), row.get("reqLevel"), lang
            )
            if req_str:
                summary_facts.append(
                    (
                        "요구 조건"
                        if lang == "ko"
                        else ("必要条件" if lang == "ja" else "Requirements"),
                        req_str,
                    )
                )
            summary_facts.extend(self._format_gem_facts(row, tip, detail, lang))

            q_lines: list[str] = []
            for q_row in tip.get("qualityStats") or []:
                q_text = (
                    q_row.get("text")
                    if isinstance(q_row, dict)
                    else (q_row if isinstance(q_row, str) else None)
                )
                if isinstance(q_text, str) and q_text:
                    q_lines.append(self._localize_stat(game, q_text, lang, ja))
            if q_lines:
                extra_sections.append(
                    (
                        "퀄리티 보너스"
                        if lang == "ko"
                        else ("品質ボーナス" if lang == "ja" else "Quality Bonus"),
                        q_lines[:6],
                    )
                )

            flavour = tip.get("flavourText")
            if isinstance(flavour, list) and flavour:
                flavour_txt = " ".join(str(x).strip() for x in flavour if isinstance(x, str) and x.strip())
                if flavour_txt:
                    extra_sections.append(
                        (
                            "플레이버 텍스트"
                            if lang == "ko"
                            else ("フレーバーテキスト" if lang == "ja" else "Lore"),
                            [flavour_txt],
                        )
                    )

        else:
            rbs = detail.get("runeBySlot")
            if isinstance(rbs, dict):
                for slot_key, slot_info in list(rbs.items())[:6]:
                    if isinstance(slot_info, dict) and isinstance(
                        slot_info.get("lines"), list
                    ):
                        # 일본어는 테스트 계약("[armour] ... / Bonded: ...")을 유지하고,
                        # 한국어는 슬롯 라벨과 'Bonded: ' 접두어까지 번역해 원문 중복을 줄인다.
                        if lang == "ja" and ja:
                            lines_joined = " / ".join(
                                ja.stat(x) for x in slot_info["lines"] if isinstance(x, str)
                            )
                            slot_disp = slot_key
                        elif lang == "ko":
                            lines_joined = " / ".join(
                                self._translate_ko_socket_line(game, x)
                                for x in slot_info["lines"]
                                if isinstance(x, str)
                            )
                            slot_disp = _SOCK_SLOT_KO.get(slot_key.lower(), slot_key)
                        else:
                            lines_joined = " / ".join(
                                x for x in slot_info["lines"] if isinstance(x, str)
                            )
                            slot_disp = slot_key
                        if lines_joined:
                            stat_lines.append(f"[{slot_disp}] {lines_joined}")
                rendered_slots = bool(stat_lines)
            if not stat_lines and isinstance(item_obj.get("explicits"), list):
                stat_lines.extend(
                    str(v) for v in item_obj["explicits"] if isinstance(v, str)
                )
            if not stat_lines and isinstance(row.get("summaryLine"), str):
                stat_lines.append(row["summaryLine"])

            if base_en and base_en != en_name:
                base_disp = (
                    str(ja.data["items"].get(base_en, base_en))
                    if lang == "ja" and ja
                    else (base_ko or base_en if lang == "ko" else base_en)
                )
                summary_facts.append(
                    (
                        "베이스 유형"
                        if lang == "ko"
                        else ("ベース種別" if lang == "ja" else "Base Type"),
                        base_disp,
                    )
                )
            raw_slots = row.get("slots")
            if isinstance(raw_slots, list) and raw_slots:
                if lang == "ko":
                    slot_str = ", ".join(
                        _SOCK_SLOT_KO.get(str(s).lower(), str(s))
                        for s in raw_slots[:8]
                    )
                else:
                    slot_str = ", ".join(str(s) for s in raw_slots[:8])
                summary_facts.append(
                    (
                        "장착 가능 슬롯"
                        if lang == "ko"
                        else ("装着スロット" if lang == "ja" else "Compatible Slots"),
                        slot_str,
                    )
                )
            req_str = self._format_requirements(
                item_obj.get("requirements"), row.get("reqLevel"), lang
            )
            if req_str:
                summary_facts.append(
                    (
                        "요구 조건"
                        if lang == "ko"
                        else ("必要条件" if lang == "ja" else "Requirements"),
                        req_str,
                    )
                )
            if item_obj.get("corrupted"):
                summary_facts.append(
                    (
                        "상태" if lang == "ko" else ("状態" if lang == "ja" else "Status"),
                        "타락" if lang == "ko" else ("コラプト" if lang == "ja" else "Corrupted"),
                    )
                )
            variants = item_obj.get("variants")
            if not pools and isinstance(variants, list) and variants:
                var_labels = [str(v) for v in variants[:10] if isinstance(v, str) and v]
                if var_labels:
                    extra_sections.append(
                        (
                            "변형 옵션"
                            if lang == "ko"
                            else ("バリエーション" if lang == "ja" else "Variants"),
                            var_labels,
                        )
                    )

        if pools:
            label, value, heading = {
                "ko": ("부여 가능한 옵션", f"{count}종", "옵션 예시"),
                "ja": ("付与可能なモッド", f"{count}種類", "モッドの例"),
                "en": ("Possible modifiers", str(count), "Modifier examples"),
            }[lang]
            summary_facts.append((label, value))
            extra_sections.append(
                (heading, self._mod_pool_examples(game, pools, lang, ja))
            )

        if category == "items":
            flavour = item_obj.get("flavourText")
            if isinstance(flavour, list) and flavour:
                flavour_txt = " ".join(
                    str(x).strip() for x in flavour if isinstance(x, str) and x.strip()
                )
                if flavour_txt:
                    extra_sections.append(
                        (
                            "플레이버 텍스트"
                            if lang == "ko"
                            else ("フレーバーテキスト" if lang == "ja" else "Lore"),
                            [flavour_txt],
                        )
                    )

        history_lines = self._format_history_lines(detail.get("history"), lang)
        if history_lines:
            extra_sections.append(
                (
                    "패치 변경 이력"
                    if lang == "ko"
                    else ("パッチ変更履歴" if lang == "ja" else "Patch History"),
                    history_lines,
                )
            )

        if lang == "ja" and ja:
            kind = _JA_KIND_LABELS.get(kind_key, _SECTION_META[category]["ja"])
            title = f"{disp_name} — {game_en} {kind} DB | POB AGENT"
            rendered_lines = (
                stat_lines if rendered_slots else [ja.stat(s) for s in stat_lines[:12]]
            )
            desc = f"{game_en}の{kind}「{disp_name}」の性能と効果を確認できます。"
            if base_en and base_en != en_name:
                desc += (
                    f"ベースアイテムは{ja.data['items'].get(base_en, base_en)}です。"
                )
            if row.get("reqLevel"):
                desc += f"必要レベルは{row['reqLevel']}です。"
        elif lang == "ko":
            title = f"{disp_name} — {game_ko} {kind_ko or _SECTION_META[category]['ko']} DB | POB AGENT"
            rendered_lines = (
                stat_lines
                if rendered_slots
                else [self._translate_stat(game, s) for s in stat_lines[:12]]
            )
            base_part = f"{base_ko or base_en} · " if (base_ko or base_en) else ""
            req_part = f"요구 레벨 {row['reqLevel']} · " if row.get("reqLevel") else ""
            fact_snippet = " · ".join(f"{k} {v}" for k, v in summary_facts[2:5])
            desc = (
                f"{disp_name} ({game_ko}) — {base_part}{req_part}{' · '.join(rendered_lines[:4])}"
                if rendered_lines
                else (
                    f"{disp_name} ({game_ko} {kind_ko or _SECTION_META[category]['ko']}) — {fact_snippet} 상세 능력치 및 변경 이력."
                    if fact_snippet
                    else f"{disp_name} ({game_ko}) 상세 능력치, 장착 조건 및 변경 이력."
                )
            )
        else:
            title = f"{disp_name} — {game_en} {kind_en or _SECTION_META[category]['en']} | POB AGENT DB"
            rendered_lines = stat_lines[:12]
            base_part = f"{base_en} · " if base_en else ""
            req_part = f"Req Lv.{row['reqLevel']} · " if row.get("reqLevel") else ""
            fact_snippet = " · ".join(f"{k}: {v}" for k, v in summary_facts[2:5])
            desc = (
                f"{en_name} ({game_en}) — {base_part}{req_part}{' · '.join(rendered_lines[:4])}"
                if rendered_lines
                else (
                    f"{en_name} ({game_en} {kind_en or _SECTION_META[category]['en']}) — {fact_snippet} specifications and patch history."
                    if fact_snippet
                    else f"{en_name} ({game_en}) stats, requirements, variants, and patch history."
                )
            )

        # 카테고리별 고유 요약 문단으로 빈약한 베이스·젬·소켓 페이지를 보강한다.
        if category == "gems":
            if lang == "ko":
                overview_text = (
                    f"{disp_name}은(는) {game_ko}의 {kind_label_map['ko']}입니다. "
                    "POB AGENT 데이터베이스에서 스킬 설명, 레벨별 요구 능력치, 퀄리티 보너스, 태그 및 패치 변경 이력을 확인할 수 있습니다."
                )
            elif lang == "ja":
                overview_text = (
                    f"{disp_name}は{game_en}の{kind_label_map['ja']}です。"
                    "スキル効果、必要ステータス、タグ、品質ボーナス、パッチ変更履歴をPOB AGENTで確認できます。"
                )
            else:
                overview_text = (
                    f"{en_name} is a {kind_label_map['en']} in {game_en}. "
                    "Review its skill mechanics, requirements, quality bonuses, tags, and patch history in the POB AGENT database."
                )
        elif category == "socketables":
            if lang == "ko":
                overview_text = (
                    f"{disp_name}은(는) {game_ko}의 {kind_label_map['ko']}입니다. "
                    "POB AGENT 데이터베이스에서 장착 가능 슬롯별 효과, 변형 옵션 및 상세 능력치를 확인할 수 있습니다."
                )
            elif lang == "ja":
                overview_text = (
                    f"{disp_name}は{game_en}の{kind_label_map['ja']}です。"
                    "装着スロット別の効果、各種バリエーション、詳細ステータスをPOB AGENTで確認できます。"
                )
            else:
                overview_text = (
                    f"{en_name} is a {kind_label_map['en']} entry in {game_en}. "
                    "Review its slot-specific modifiers, variants, and detailed effects in the POB AGENT database."
                )
        else:
            if lang == "ko":
                overview_text = (
                    f"{disp_name}은(는) {game_ko}의 {kind_label_map['ko']}입니다. "
                    "POB AGENT 데이터베이스에서 요구 능력치, 기본 방어·공격 수치, 장착 부위 및 패치 변경 이력을 확인할 수 있습니다."
                )
            elif lang == "ja":
                overview_text = (
                    f"{disp_name}は{game_en}の{kind_label_map['ja']}です。"
                    "必要ステータス、基本防御・攻撃性能、装備部位、パッチ変更履歴をPOB AGENTで確認できます。"
                )
            else:
                overview_text = (
                    f"{en_name} is a {kind_label_map['en']} entry in {game_en}. "
                    "Review its requirements, base properties, modifiers, and patch history in the POB AGENT database."
                )

        canon = f"/db/{game}/{category}/{quote(item_id, safe='')}"
        icon_path = row.get("iconUrl")
        og_img = (
            f"{self._origin}{icon_path}"
            if isinstance(icon_path, str) and icon_path.startswith("/")
            else None
        )

        return self._render_term(
            index_html,
            category=category,
            canon=canon,
            lang=lang,
            langs=langs,
            en_name=en_name,
            local_name=local_name,
            title=title,
            desc=desc,
            lines=rendered_lines,
            og_image=og_img,
            summary_facts=summary_facts,
            overview_text=overview_text,
            extra_sections=extra_sections,
            related_links=self._related_item_links(game, category, row, lang, ja),
            extra_category_links=self._section_nav_links(game, lang),
            term_code=item_id,
        )

    def _render_passive_detail(
        self,
        index_html: Path,
        *,
        game: GameId,
        raw_id: str,
        lang: LangCode,
    ) -> HTMLResponse:
        tree = self._get_tree_nodes(game)
        if tree is None:
            return self._render_not_found(
                index_html, f"/db/{game}/passives/{raw_id}", lang
            )

        tree_version, _, by_id, high_value, class_starts = tree
        ver_part, sep, nid = raw_id.partition(":")
        if not sep:
            nid = ver_part
        elif ver_part != tree_version:
            return self._render_not_found(
                index_html, f"/db/{game}/passives/{raw_id}", lang
            )

        node = by_id.get(nid) if re.fullmatch(r"[0-9]+", nid) else None
        if node is None:
            return self._render_not_found(
                index_html, f"/db/{game}/passives/{raw_id}", lang
            )

        game_en, game_ko = _GAME_LABELS[game]
        en_name = str(node.get("name") or f"Node #{nid}")
        ja = self._japanese if game == "poe2" else None
        ja_name = ja.name("passives", node) if ja else None
        langs = self._page_langs(ja_name is not None)
        if lang not in langs:
            lang = "en"
        if lang == "ja":
            local_name, asc_ko, ko_stats = ja_name, None, None
        else:
            local_name, asc_ko, ko_stats = self._passive_ko(game, node)
        disp_name = _display_name(en_name, local_name, lang)
        node_type = str(node.get("type") or "Normal")
        kind_ko, kind_en = _KIND_LABELS.get(node_type, ("패시브", "Passive"))
        raw_stats = [str(s) for s in (node.get("stats") or []) if isinstance(s, str)]

        asc_raw = node.get("ascendancy")
        asc_en = str(asc_raw) if isinstance(asc_raw, str) and asc_raw else None
        asc_disp: str | None = None
        if asc_en:
            if lang == "ja" and ja:
                asc_disp = str(ja.data["classes"].get(asc_en, asc_en))
            elif lang == "ko":
                asc_disp = asc_ko or asc_en
            else:
                asc_disp = asc_en

        if lang == "ja" and ja:
            kind = _JA_KIND_LABELS.get(node_type, "パッシブスキル")
            asc_part = f"{asc_disp}の" if asc_disp else ""
            rendered_stats = [ja.stat(s) for s in raw_stats]
            title = f"{disp_name} — {game_en} {kind} DB | POB AGENT"
            desc = f"{game_en}の{asc_part}{kind}「{disp_name}」の効果とパッシブツリー上の位置を確認できます。"
            if rendered_stats and _JA_SCRIPT.search(rendered_stats[0]):
                desc += rendered_stats[0]
        elif lang == "ko":
            asc_part = f"{asc_disp} · " if asc_disp else ""
            rendered_stats = (
                ko_stats
                if ko_stats
                else [self._translate_stat(game, s) for s in raw_stats]
            )
            title = f"{disp_name} — {game_ko} {kind_ko} 패시브 DB | POB AGENT"
            desc = (
                f"{disp_name} ({game_ko} {asc_part}{kind_ko}) — {' · '.join(rendered_stats[:4])}"
                if rendered_stats
                else f"{disp_name} ({game_ko}) 패시브 노드 효과."
            )
        else:
            asc_part = f"{asc_en} · " if asc_en else ""
            rendered_stats = raw_stats
            title = f"{disp_name} — {game_en} {kind_en} Passive | POB AGENT DB"
            desc = (
                f"{en_name} ({game_en} {asc_part}{kind_en}) — {' · '.join(rendered_stats[:4])}"
                if rendered_stats
                else f"{en_name} ({game_en}) passive skill tree node effects."
            )

        # 패시브 상세 페이지가 Soft 404로 분류되지 않도록 노드 유형·영역·성유/감정 레시피·인접 노드 링크를 구성한다.
        kind_display = (
            _JA_KIND_LABELS.get(node_type, "パッシブスキル")
            if lang == "ja"
            else (kind_ko if lang == "ko" else kind_en)
        )
        summary_facts: list[tuple[str, str]] = [
            (
                "게임" if lang == "ko" else ("ゲーム" if lang == "ja" else "Game"),
                f"{game_ko if lang == 'ko' else game_en} ({tree_version.replace('_', '.')})",
            ),
            (
                "노드 유형" if lang == "ko" else ("ノード種別" if lang == "ja" else "Passive Type"),
                kind_display,
            ),
            (
                "노드 ID" if lang == "ko" else ("ノードID" if lang == "ja" else "Node ID"),
                nid,
            ),
        ]

        extra_category_links = self._section_nav_links(game, lang)
        if asc_disp and asc_en:
            summary_facts.append(
                (
                    "전직 클래스" if lang == "ko" else ("アセンダンシー" if lang == "ja" else "Ascendancy"),
                    asc_disp,
                )
            )
            asc_slug = to_class_slug(asc_en)
            if asc_slug in self._db.class_index(game) and (
                lang != "ja" or (ja and ja.name("classes", {"name": asc_en}))
            ):
                extra_category_links.insert(
                    0, (asc_disp, _lang_path(f"/db/{game}/classes/{asc_slug}", lang))
                )
        else:
            sector = self._nearest_tree_sector(game, node, class_starts, lang)
            if sector:
                summary_facts.append(
                    (
                        "트리 영역" if lang == "ko" else ("ツリー領域" if lang == "ja" else "Tree Region"),
                        sector,
                    )
                )

        recipe_str = self._format_anoint_recipe(game, node.get("recipe"), lang, ja)
        if recipe_str:
            recipe_label = (
                ("액체 감정 주입" if game == "poe2" else "목걸이 성유 인챈트")
                if lang == "ko"
                else ("アノイント" if lang == "ja" else ("Instillation Recipe" if game == "poe2" else "Anoint Recipe"))
            )
            summary_facts.append((recipe_label, recipe_str))

        if node.get("isAnointOnly"):
            anoint_lbl = "획득 방식" if lang == "ko" else ("取得方法" if lang == "ja" else "Acquisition")
            anoint_val = (
                "주입/성유 전용" if lang == "ko" else ("アノイント専用" if lang == "ja" else "Anoint Only")
            )
            summary_facts.append((anoint_lbl, anoint_val))

        extra_sections: list[tuple[str, list[str]]] = []
        mastery_effects = node.get("masteryEffects")
        if isinstance(mastery_effects, list) and mastery_effects:
            m_lines: list[str] = []
            for eff in mastery_effects[:12]:
                if not isinstance(eff, dict):
                    continue
                for st in eff.get("stats") or []:
                    if isinstance(st, str) and st:
                        m_lines.append(self._localize_stat(game, st, lang, ja))
            if m_lines:
                extra_sections.append(
                    (
                        "선택 가능한 숙련 효과"
                        if lang == "ko"
                        else ("選択可能なマスタリー効果" if lang == "ja" else "Mastery Options"),
                        m_lines,
                    )
                )

        # 직접 연결된 일반/연결 노드 이름도 맥락 정보로 제공한다.
        linked_labels: list[str] = []
        for lid in node.get("linked") or []:
            ln = by_id.get(str(lid))
            if not ln:
                continue
            l_en = str(ln.get("name") or "")
            if not l_en:
                continue
            if lang == "ja" and ja:
                l_loc = ja.name("passives", ln)
            elif lang == "ko":
                l_loc, _, _ = self._passive_ko(game, ln)
            else:
                l_loc = None
            linked_labels.append(_display_name(l_en, l_loc, lang))
        if linked_labels:
            extra_sections.append(
                (
                    "직접 연결된 패시브"
                    if lang == "ko"
                    else ("隣接パッシブノード" if lang == "ja" else "Connected Nodes"),
                    linked_labels[:8],
                )
            )

        flavour = node.get("flavourText")
        if isinstance(flavour, list) and flavour:
            flavour_txt = " ".join(
                str(x).strip() for x in flavour if isinstance(x, str) and x.strip()
            )
            if flavour_txt:
                extra_sections.append(
                    (
                        "플레이버 텍스트"
                        if lang == "ko"
                        else ("フレーバーテキスト" if lang == "ja" else "Lore"),
                        [flavour_txt],
                    )
                )

        kind_explain = _PASSIVE_KIND_EXPLANATIONS.get(
            node_type, _PASSIVE_KIND_EXPLANATIONS["Normal"]
        )[lang]
        if lang == "ko":
            extra_note = (
                f" 목걸이에 {recipe_str} 조합을 주입하여 트리 경로 연결 없이도 효과를 획득할 수 있습니다."
                if recipe_str
                else ""
            )
            overview_text = f"{disp_name}은(는) {game_ko} 패시브 스킬 트리의 {kind_display} 노드입니다. {kind_explain}{extra_note}"
        elif lang == "ja":
            extra_note = (
                f" アミュレットに「{recipe_str}」をアノイントすることでも獲得できます。"
                if recipe_str
                else ""
            )
            overview_text = f"{disp_name}は{game_en}の{kind_display}です。{kind_explain}{extra_note}"
        else:
            extra_note = (
                f" It can also be anointed onto an amulet using {recipe_str}."
                if recipe_str
                else ""
            )
            overview_text = f"{en_name} is a {kind_display} passive node in {game_en}. {kind_explain}{extra_note}"

        # 버전 프리픽스가 붙은 주소라도 현재 트리 노드의 영구 정규 URL은 /db/{game}/passives/{nid}
        canon = f"/db/{game}/passives/{nid}"
        return self._render_term(
            index_html,
            category="passives",
            canon=canon,
            lang=lang,
            langs=langs,
            en_name=en_name,
            local_name=local_name,
            title=title,
            desc=desc,
            lines=rendered_stats,
            summary_facts=summary_facts,
            overview_text=overview_text,
            extra_sections=extra_sections,
            related_links=self._related_passive_links(
                game, nid, node, by_id, high_value, lang, ja
            ),
            extra_category_links=extra_category_links,
            term_code=nid,
        )

    def _render_term(
        self,
        index_html: Path,
        *,
        category: str,
        canon: str,
        lang: LangCode,
        langs: tuple[LangCode, ...],
        en_name: str,
        local_name: str | None,
        title: str,
        desc: str,
        lines: list[str],
        og_image: str | None = None,
        summary_facts: list[tuple[str, str]] | None = None,
        overview_text: str | None = None,
        extra_sections: list[tuple[str, list[str]]] | None = None,
        related_links: list[tuple[str, str]] | None = None,
        extra_category_links: list[tuple[str, str]] | None = None,
        term_code: str | None = None,
    ) -> HTMLResponse:
        disp_name = _display_name(en_name, local_name, lang)
        name = local_name if lang != "en" and local_name else en_name
        section = _SECTION_META[category][lang]
        # 상세 페이지 내부 탐색 링크와 빵부스러기는 현재 페이지 언어를 유지한다.
        section_path = _lang_path(canon.rsplit("/", 1)[0], lang)
        li_html = "".join(f"<li>{escape(s)}</li>" for s in lines[:16])

        facts_html = ""
        if summary_facts:
            fact_items = "".join(
                f"<dt>{escape(k)}</dt><dd>{escape(v)}</dd>"
                for k, v in summary_facts
                if k and v
            )
            if fact_items:
                spec_heading = (
                    "기본 정보"
                    if lang == "ko"
                    else ("基本情報" if lang == "ja" else "Overview & Specifications")
                )
                facts_html = f"<section><h2>{spec_heading}</h2><dl>{fact_items}</dl></section>"

        overview_html = f"<p>{escape(overview_text)}</p>" if overview_text else ""

        stats_html = ""
        if li_html:
            stats_heading = (
                "주요 능력치 및 효과"
                if lang == "ko"
                else ("効果・ステータス" if lang == "ja" else "Stats & Modifiers")
            )
            stats_html = f"<section><h2>{stats_heading}</h2><ul>{li_html}</ul></section>"

        extra_html = ""
        if extra_sections:
            for sec_title, sec_lines in extra_sections:
                sec_items = "".join(f"<li>{escape(s)}</li>" for s in sec_lines if s)
                if sec_items:
                    extra_html += f"<section><h2>{escape(sec_title)}</h2><ul>{sec_items}</ul></section>"

        related_html = ""
        if related_links:
            rel_items = "".join(
                f'<li><a href="{escape(href)}">{escape(lbl)}</a></li>'
                for lbl, href in related_links
            )
            rel_heading = (
                "관련 항목"
                if lang == "ko"
                else ("関連項目" if lang == "ja" else "Related Entries")
            )
            related_html = f'<nav aria-label="{rel_heading}"><h2>{rel_heading}</h2><ul>{rel_items}</ul></nav>'

        cat_nav_html = f'<p><a href="{escape(section_path)}">{escape(section)}</a></p>'
        if extra_category_links:
            cat_links = " · ".join(
                f'<a href="{escape(href)}">{escape(lbl)}</a>'
                for lbl, href in extra_category_links
            )
            nav_lbl = (
                "데이터베이스 분류"
                if lang == "ko"
                else ("DBのカテゴリー" if lang == "ja" else "Database sections")
            )
            cat_nav_html += f'<nav aria-label="{nav_lbl}">{cat_links}</nav>'

        body = (
            f"<h1>{escape(disp_name)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links(canon, langs)
            + overview_html
            + facts_html
            + stats_html
            + extra_html
            + related_html
            + cat_nav_html
        )
        term_ld: dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "DefinedTerm",
            "name": name,
            "alternateName": en_name if name != en_name else (local_name or None),
            "description": _compact_text(desc),
            "url": _absolute_url(self._origin, canon, lang),
            "inDefinedTermSet": _absolute_url(
                self._origin, canon.rsplit("/", 1)[0], lang
            ),
            "inLanguage": lang,
        }
        if term_code:
            term_ld["termCode"] = term_code
        web_page_ld: dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": title,
            "description": _compact_text(overview_text or desc, limit=260),
            "url": _absolute_url(self._origin, canon, lang),
            "inLanguage": lang,
        }
        json_lds = [
            term_ld,
            web_page_ld,
            self._breadcrumb(
                [
                    ("POB AGENT", "/"),
                    ("DB", "/db"),
                    (section, section_path),
                    (name, _lang_path(canon, lang)),
                ]
            ),
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            langs=langs,
            title=title,
            description=desc,
            canonical_path=canon,
            og_type="article",
            og_image=og_image,
            json_lds=json_lds,
            semantic_body_html=body,
        )

    def _render_guides_directory_page(
        self, index_html: Path, lang: LangCode
    ) -> HTMLResponse:
        if lang == "ko":
            title = "PoE 2 · PoE 1 빌드 가이드 모음 — 실측 PoB 스탯·패시브·장비 공략 | POB AGENT"
            desc = "Path of Exile 2 & 1 유저들이 직접 검증된 PoB 스냅샷으로 작성한 빌드 가이드, 패시브 트리, 스킬·장비 공략을 검색하세요."
        else:
            title = "PoE 2 & PoE 1 Build Guides — Live PoB Trees, Gear & Gem Links | POB AGENT"
            desc = "Browse Path of Exile 2 and PoE 1 build guides with interactive passive trees, skill gem links, gear snapshots, and PoB calculations."

        guide_items_html: list[str] = []
        item_list_ld: list[dict[str, Any]] = []
        if self._guides is not None:
            try:
                records, _ = self._guides.list_public(
                    sort="latest", page=1, page_size=40
                )
                for pos, rec in enumerate(records, start=1):
                    meta = rec.published_meta or {}
                    g_title = str(meta.get("title") or rec.guide_id)
                    # 가이드 상세 페이지는 단일 영문 정규 URL(/g/{id})만 발행한다.
                    href = f"/g/{quote(rec.guide_id, safe='')}"
                    game_label = "PoE 2" if rec.game == "poe2" else "PoE 1"
                    asc = str(meta.get("ascendancy") or "")
                    cls_name = str(meta.get("className") or "")
                    main_skill = str(meta.get("mainSkill") or "")
                    patch_ver = str(meta.get("patchVersion") or "")
                    subtitle = str(meta.get("subtitle") or "")
                    tags = [
                        str(t)
                        for t in (meta.get("tags") or [])
                        if isinstance(t, str) and t
                    ][:5]
                    key_stats = meta.get("keyStats")
                    stat_parts: list[str] = []
                    if isinstance(key_stats, dict):
                        for stat_k, label in (
                            ("dps", "DPS"),
                            ("ehp", "EHP"),
                            ("life", "Life" if lang != "ko" else "생명력"),
                            ("es", "ES" if lang != "ko" else "에너지 보호막"),
                        ):
                            val = key_stats.get(stat_k)
                            if isinstance(val, (int, float)) and val > 0:
                                stat_parts.append(f"{label} {val:,.0f}")
                    meta_parts = [p for p in (game_label, asc or cls_name, main_skill, patch_ver) if p]
                    extra_bits: list[str] = []
                    if meta_parts:
                        extra_bits.append(f"<span>{escape(' · '.join(meta_parts))}</span>")
                    if subtitle:
                        extra_bits.append(f"<p>{escape(subtitle)}</p>")
                    if stat_parts:
                        extra_bits.append(f"<p>{escape(' · '.join(stat_parts))}</p>")
                    if tags:
                        extra_bits.append(f"<p>{escape(', '.join(tags))}</p>")
                    guide_items_html.append(
                        f'<li><a href="{escape(href)}">{escape(g_title)}</a>{"".join(extra_bits)}</li>'
                    )
                    item_list_ld.append(
                        {
                            "@type": "ListItem",
                            "position": pos,
                            "name": g_title,
                            "url": f"{self._origin}{href}",
                        }
                    )
            except Exception:
                guide_items_html = []
                item_list_ld = []

        if lang == "ko":
            overview = (
                "POB AGENT 빌드 가이드 디렉터리에서는 실제 Path of Building(PoB) 엔진으로 계산된 "
                "단계별 패시브 트리, 스킬 젬 세팅, 장비·룬 구성과 핵심 능력치(DPS, EHP, 생명력, 에너지 보호막)를 한눈에 비교할 수 있습니다."
            )
            nav_items = [
                ("PoE 2 정복전 실시간 지도", _lang_path("/war", lang)),
                ("PoE 2 장비 DB", _lang_path("/db/poe2/items", lang)),
                ("PoE 2 클래스 DB", _lang_path("/db/poe2/classes", lang)),
                ("PoE 1 장비 DB", _lang_path("/db/poe1/items", lang)),
            ]
            nav_label = "관련 서비스 탐색"
        else:
            overview = (
                "Explore community build guides powered by live Path of Building (PoB) snapshots, "
                "including leveling stages, passive skill tree progressions, gem links, gear choices, and verified DPS/EHP metrics."
            )
            nav_items = [
                ("PoE 2 War Map", "/war"),
                ("PoE 2 Items DB", "/db/poe2/items"),
                ("PoE 2 Classes DB", "/db/poe2/classes"),
                ("PoE 1 Items DB", "/db/poe1/items"),
            ]
            nav_label = "Explore POB AGENT"

        nav_html = " · ".join(
            f'<a href="{escape(href)}">{escape(lbl)}</a>' for lbl, href in nav_items
        )
        body = (
            f"<h1>{escape(title)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links("/guides", self._base_langs)
            + f"<p>{escape(overview)}</p>"
            + (f"<ul>{''.join(guide_items_html)}</ul>" if guide_items_html else "")
            + f'<nav aria-label="{nav_label}">{nav_html}</nav>'
        )
        json_lds: list[Any] = [
            {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": title,
                "description": desc,
                "url": _absolute_url(self._origin, "/guides", lang),
                "inLanguage": lang,
            },
            self._breadcrumb([("POB AGENT", "/"), ("Guides", _lang_path("/guides", lang))]),
        ]
        if item_list_ld:
            json_lds.append(
                {
                    "@context": "https://schema.org",
                    "@type": "ItemList",
                    "name": title,
                    "itemListElement": item_list_ld,
                }
            )
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path="/guides",
            json_lds=json_lds,
            semantic_body_html=body,
        )

    def _render_war_page(self, index_html: Path, lang: LangCode) -> HTMLResponse:
        if lang == "ko":
            name = "PoE 2 정복전 실시간 지도"
            desc = (
                "패스 오브 엑자일 2 레이클라스트의 정복자(Conquerors of Wraeclast) 정복전에서 세력별 영토와 전선, 공격받는 성채를 확인하세요. "
                "성주와 요새 순위를 비교하고 지난 7일간의 점령 기록을 지도에서 다시 볼 수 있습니다."
            )
            overview = (
                "POB AGENT 정복전 아틀라스는 패스 오브 엑자일 2 엔드게임 정복전 리그의 성채 점령 현황을 45초 주기로 추적합니다. "
                "에조마이트(Ezomyte), 마라케스(Maraketh), 카루이(Karui) 세 세력과 미점령 중립 성채의 영토 분포, 적과 인접한 전선(Frontline) 성채, "
                "내부 후방(Interior) 성채, 현재 교전 중인(UnderAttack) 거점을 실시간으로 확인할 수 있습니다."
            )
            features = [
                "세 세력(에조마이트 · 마라케스 · 카루이) 실시간 성채 점유율 및 전선/후방 분류",
                "교전 중(UnderAttack) 성채 필터 및 공격 대상 거점 탐색",
                "성주(Lord) 순위 — 보유 성채 수, 총 지휘관 수, 평균 방어 강도 비교",
                "요새(Fortress) 순위 및 최근 점령 피드 · 7일간 타임랩스 점령 기록 재생",
            ]
            faqs = [
                (
                    "레이클라스트의 정복자(Conquerors of Wraeclast) 정복전 지도는 무엇을 보여주나요?",
                    "PoE 2 엔드게임 정복전 아틀라스에 존재하는 모든 성채의 현재 점령 세력(에조마이트, 마라케스, 카루이, 중립), 전선 여부, 교전 상태 및 지휘관 배치를 실시간 지도와 순위표로 보여줍니다.",
                ),
                (
                    "전선 성채와 교전 중(UnderAttack) 상태는 어떻게 구분하나요?",
                    "인접한 연결 성채 중 적 세력이 점유한 성채가 하나 이상 있으면 전선(Frontline) 성채로 분류되며, 현재 전투가 진행 중인 거점은 교전 중(UnderAttack) 표시가 붙습니다.",
                ),
                (
                    "지난 점령 기록과 성주·요새 순위는 어떻게 추적되나요?",
                    "최근 7일간의 점령 및 세력 전환 이력을 시간순 타임라인으로 저장해 타임랩스 재생과 성주(보유 성채 수·지휘관 합계)·요새(방어 강도) 순위 비교를 제공합니다.",
                ),
            ]
            nav_items = [
                ("빌드 가이드 모음", "/guides"),
                ("PoE 2 장비 DB", _lang_path("/db/poe2/items", lang)),
                ("PoE 2 클래스 DB", _lang_path("/db/poe2/classes", lang)),
                ("PoE 2 스킬 젬 DB", _lang_path("/db/poe2/gems", lang)),
            ]
            faction_names = {
                "Ezomyte": "에조마이트 (Ezomyte)",
                "Maraketh": "마라케스 (Maraketh)",
                "Karui": "카루이 (Karui)",
                "Neutral": "중립 (Neutral)",
            }
            live_heading = "실시간 정복전 전황 요약"
            feat_heading = "주요 기능 및 세력 구조"
            lords_heading = "상위 성주 (Lords)"
            forts_heading = "상위 요새 (Fortresses)"
            faq_heading = "자주 묻는 질문"
            nav_label = "관련 페이지"
        else:
            name = "PoE 2 War Map — Conquerors of Wraeclast"
            desc = (
                "Track live frontlines and castles under siege in Path of Exile 2 Conquerors of Wraeclast. "
                "Compare lords and fortresses, then replay the last seven days of captures."
            )
            overview = (
                "The POB AGENT War Atlas tracks every castle in Path of Exile 2's Conquerors of Wraeclast endgame war every 45 seconds. "
                "Inspect territory control across the three factions — Ezomyte, Maraketh, and Karui — plus Neutral strongholds, "
                "identify active frontline and under-siege castles, and review live lord and fortress leaderboards."
            )
            features = [
                "Live territory control across Ezomyte, Maraketh, Karui, and Neutral castles",
                "Frontline vs. interior stronghold classification and UnderAttack siege target finder",
                "Lord rankings comparing castles held, total commanders, and average relative strength",
                "Fortress rankings, live capture feed, and 7-day interactive timelapse replay",
            ]
            faqs = [
                (
                    "What does the Conquerors of Wraeclast War Map track?",
                    "It tracks every castle on the Path of Exile 2 War Atlas, showing faction ownership (Ezomyte, Maraketh, Karui, or Neutral), frontline connections, active sieges, and commander counts.",
                ),
                (
                    "How are frontline and under-attack castles identified?",
                    "A captured castle adjacent to at least one enemy-held castle is classified as a frontline stronghold, while castles currently experiencing active combat are flagged as UnderAttack.",
                ),
                (
                    "Can I inspect lord rankings and past captures?",
                    "Yes. POB AGENT records 7 days of faction flips and siege events for timelapse replay alongside live lord and fortress leaderboards.",
                ),
            ]
            nav_items = [
                ("Build Guides", "/guides"),
                ("PoE 2 Items DB", "/db/poe2/items"),
                ("PoE 2 Classes DB", "/db/poe2/classes"),
                ("PoE 2 Skill Gems DB", "/db/poe2/gems"),
            ]
            faction_names = {
                "Ezomyte": "Ezomyte",
                "Maraketh": "Maraketh",
                "Karui": "Karui",
                "Neutral": "Neutral",
            }
            live_heading = "Live War Summary"
            feat_heading = "Factions & Map Mechanics"
            lords_heading = "Top Lords"
            forts_heading = "Top Fortresses"
            faq_heading = "Frequently Asked Questions"
            nav_label = "Explore POB AGENT"

        live_html = ""
        summary: dict[str, Any] | None = None
        if self._war_summary_fn is not None:
            try:
                summary = self._war_summary_fn()
            except Exception:
                summary = None
        if isinstance(summary, dict):
            meta = summary.get("meta") if isinstance(summary.get("meta"), dict) else {}
            factions = (
                summary.get("factions")
                if isinstance(summary.get("factions"), dict)
                else {}
            )
            lords = summary.get("lords") if isinstance(summary.get("lords"), list) else []
            forts = (
                summary.get("fortresses")
                if isinstance(summary.get("fortresses"), list)
                else []
            )
            dl_items: list[tuple[str, str]] = []
            for f_key in ("Ezomyte", "Maraketh", "Karui", "Neutral"):
                if f_key in factions:
                    dl_items.append((faction_names[f_key], str(factions[f_key])))
            if "capturedCastles" in meta and "totalCastles" in meta:
                lbl = "점령 성채" if lang == "ko" else "Captured Castles"
                dl_items.append((lbl, f"{meta['capturedCastles']} / {meta['totalCastles']}"))
            if "frontlineCount" in meta:
                lbl = "전선 성채" if lang == "ko" else "Frontline Castles"
                dl_items.append((lbl, str(meta["frontlineCount"])))
            if "underAttackCount" in meta:
                lbl = "교전 중 성채" if lang == "ko" else "Castles Under Attack"
                dl_items.append((lbl, str(meta["underAttackCount"])))
            if meta.get("lastUpdate"):
                lbl = "최근 갱신" if lang == "ko" else "Last Update"
                dl_items.append((lbl, str(meta["lastUpdate"])))

            if dl_items:
                live_html += (
                    f"<section><h2>{escape(live_heading)}</h2><dl>"
                    + "".join(
                        f"<dt>{escape(k)}</dt><dd>{escape(v)}</dd>"
                        for k, v in dl_items
                    )
                    + "</dl></section>"
                )
            if lords:
                lord_lis = []
                for ld in lords[:5]:
                    if not isinstance(ld, dict) or not ld.get("account"):
                        continue
                    fac = faction_names.get(str(ld.get("primaryFaction") or ""), str(ld.get("primaryFaction") or ""))
                    if lang == "ko":
                        lord_lis.append(
                            f"<li>#{ld.get('rank', '')} {escape(str(ld['account']))} — {escape(fac)} · 성채 {ld.get('castleCount', 0)}개 · 지휘관 {ld.get('totalCommanders', 0)}</li>"
                        )
                    else:
                        lord_lis.append(
                            f"<li>#{ld.get('rank', '')} {escape(str(ld['account']))} — {escape(fac)} · {ld.get('castleCount', 0)} castles · {ld.get('totalCommanders', 0)} commanders</li>"
                        )
                if lord_lis:
                    live_html += f"<section><h2>{escape(lords_heading)}</h2><ul>{''.join(lord_lis)}</ul></section>"
            if forts:
                fort_lis = []
                for ft in forts[:5]:
                    if not isinstance(ft, dict):
                        continue
                    fac = faction_names.get(str(ft.get("faction") or ""), str(ft.get("faction") or ""))
                    siege = (
                        (" [교전 중]" if lang == "ko" else " [Under Attack]")
                        if ft.get("underAttack")
                        else ""
                    )
                    acct = str(ft.get("account") or "")
                    if lang == "ko":
                        fort_lis.append(
                            f"<li>#{ft.get('rank', '')} 성채 #{ft.get('index', '')} ({escape(fac)}, {escape(acct)}) — 지휘관 {ft.get('commanders', 0)}{escape(siege)}</li>"
                        )
                    else:
                        fort_lis.append(
                            f"<li>#{ft.get('rank', '')} Castle #{ft.get('index', '')} ({escape(fac)}, {escape(acct)}) — {ft.get('commanders', 0)} commanders{escape(siege)}</li>"
                        )
                if fort_lis:
                    live_html += f"<section><h2>{escape(forts_heading)}</h2><ul>{''.join(fort_lis)}</ul></section>"

        feat_html = (
            f"<section><h2>{escape(feat_heading)}</h2>"
            f"<p>{escape(overview)}</p>"
            "<ul>"
            + "".join(f"<li>{escape(f)}</li>" for f in features)
            + "</ul></section>"
        )
        faq_html = (
            f"<section><h2>{escape(faq_heading)}</h2><dl>"
            + "".join(
                f"<dt>{escape(q)}</dt><dd>{escape(a)}</dd>" for q, a in faqs
            )
            + "</dl></section>"
        )
        nav_html = (
            f'<nav aria-label="{escape(nav_label)}">'
            + " · ".join(
                f'<a href="{escape(href)}">{escape(lbl)}</a>' for lbl, href in nav_items
            )
            + "</nav>"
        )
        body = (
            f"<h1>{escape(name)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links("/war", self._base_langs)
            + live_html
            + feat_html
            + faq_html
            + nav_html
        )
        faq_ld = {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {"@type": "Answer", "text": a},
                }
                for q, a in faqs
            ],
        }
        return self._inject_html(
            index_html,
            lang=lang,
            title=f"{name} | POB AGENT",
            description=desc,
            canonical_path="/war",
            json_lds=[
                {
                    "@context": "https://schema.org",
                    "@type": "WebApplication",
                    "applicationCategory": "GameApplication",
                    "operatingSystem": "Web",
                    "name": name,
                    "description": desc,
                    "url": _absolute_url(self._origin, "/war", lang),
                    "inLanguage": lang,
                },
                self._breadcrumb(
                    [("POB AGENT", "/"), (name, _lang_path("/war", lang))]
                ),
                faq_ld,
            ],
            semantic_body_html=body,
            cache_control="no-store",
        )

    def _render_craft_page(
        self, index_html: Path, lang: LangCode, *, private: bool
    ) -> HTMLResponse:
        if lang == "ko":
            name = "PoE 2 크래프팅 매니저"
            summary = (
                "PoE 2에서 제작 가능한 모든 장비 유형에 오브·징조·에센스를 적용해 보고 "
                "재료 시세를 확인한 뒤 활성 빌드와 비교하세요."
            )
            assumption = "균등 가중치 가정 · 서버 가중치 비공개"
        elif lang == "ja":
            name = "PoE 2 クラフトマネージャー"
            summary = (
                "PoE 2でクラフト可能なすべての装備種別でオーブ・お告げ・エッセンスを試し、"
                "素材の相場を調べて現在のビルドと比較できます。"
            )
            assumption = "均等な重みを仮定 · サーバー側の重みは非公開"
        else:
            name = "PoE 2 Crafting Manager"
            summary = (
                "Try orbs, omens and essences on all craftable PoE 2 gear. "
                "Check prices and compare with your active build."
            )
            assumption = "Equal weights assumed · Server weights undisclosed."
        desc = f"{summary} {assumption}"
        # 개별 작업 주소와 상태는 메타데이터나 검색용 본문에 포함하지 않는다.
        body = None
        json_lds = None
        if not private:
            body = (
                f"<h1>{escape(name)}</h1>"
                f"<p>{escape(summary)}</p><p>{escape(assumption)}</p>"
                + self._lang_switch_links("/craft", self._langs)
            )
            json_lds = [
                {
                    "@context": "https://schema.org",
                    "@type": "WebApplication",
                    "applicationCategory": "GameApplication",
                    "operatingSystem": "Web",
                    "name": name,
                    "description": desc,
                    "url": _absolute_url(self._origin, "/craft", lang),
                    "inLanguage": lang,
                },
                self._breadcrumb(
                    [("POB AGENT", "/"), (name, _lang_path("/craft", lang))]
                ),
            ]
        return self._inject_html(
            index_html,
            lang=lang,
            langs=self._langs,
            title=f"{name} | POB AGENT",
            description=desc,
            canonical_path="/craft",
            noindex=private,
            json_lds=json_lds,
            semantic_body_html=body,
            cache_control="no-store",
        )

    def _render_download_page(self, index_html: Path, lang: LangCode) -> HTMLResponse:
        if lang == "ko":
            title = "Windows용 POB AGENT 다운로드"
            desc = "Windows용 POB AGENT 앱으로 PoE 1과 PoE 2를 플레이하면서 단축키로 아이템 시세를 확인하세요."
        elif lang == "ja":
            title = "Windows 版 POB AGENT をダウンロード"
            desc = "Windows 版 POB AGENT なら、PoE 1 と PoE 2 のプレイ中にショートカットキーでアイテムの相場を確認できます。"
        else:
            title = "Download POB AGENT for Windows"
            desc = "Check item prices with a keyboard shortcut while playing PoE 1 or PoE 2 using the POB AGENT overlay for Windows."
        return self._inject_html(
            index_html,
            lang=lang,
            langs=self._langs,
            title=title,
            description=desc,
            canonical_path="/download",
            cache_control="no-store",
        )

    def render_home_page(self, index_html: Path, lang: LangCode) -> HTMLResponse:
        """홈(/)의 lang · hreflang · WebApplication JSON-LD 및 시맨틱 탐색 링크를 보강해 반환한다."""
        if lang not in self._base_langs:
            lang = "en"
        raw_html = index_html.read_text(encoding="utf-8")
        if "</head>" not in raw_html:
            return HTMLResponse(raw_html, headers={"Cache-Control": "no-store"})
        if lang == "ko":
            title = "POB AGENT (BETA) — PoE 1 & PoE 2 한글 웹 PoB · 빌드 분석 · 통합 DB"
            desc = "설치 없는 웹/모바일 Path of Building 1 & 2 — PoB 공유코드·pobb.in·Maxroll·인게임 .build 지원, 한글 패시브·장비·스킬 통합 DB 및 업그레이드 추천."
            overview = (
                "POB AGENT는 실제 Path of Building(PoB) 엔진을 웹과 모바일에서 바로 실행해 "
                "패스 오브 엑자일 1 & 2 빌드의 DPS, 유효 체력(EHP), 패시브 노드 비교(Diff), 장비·룬 업그레이드를 분석하고 "
                "빌드 가이드, 정복전 실시간 지도, 다국어 통합 DB를 제공합니다."
            )
            nav_items = [
                ("빌드 가이드 모음", "/guides"),
                ("PoE 2 정복전 실시간 지도", _lang_path("/war", lang)),
                ("PoE 1 & 2 통합 DB", _lang_path("/db", lang)),
                ("PoE 2 장비 DB", _lang_path("/db/poe2/items", lang)),
                ("PoE 2 스킬 젬 DB", _lang_path("/db/poe2/gems", lang)),
                ("PoE 2 클래스 DB", _lang_path("/db/poe2/classes", lang)),
                ("PoE 2 패시브 DB", _lang_path("/db/poe2/passives", lang)),
                ("PoE 1 장비 DB", _lang_path("/db/poe1/items", lang)),
                ("Windows 오버레이 다운로드", _lang_path("/download", lang)),
            ]
            nav_label = "주요 서비스"
        else:
            title = "POB AGENT (BETA) — Is Your Build Good? (PoE1 & PoE2)"
            desc = "No-install Web Path of Building for PoE 1 & 2 powered by the real upstream PoB engine — passive tree diff, gear/runes, item & gem DB, and upgrade recommendations."
            overview = (
                "POB AGENT runs the real Path of Building engine directly in your browser for Path of Exile 1 and 2 — "
                "supporting PoB share codes, pobb.in, Maxroll, and .build files with passive tree diffing, gear and rune optimization, "
                "community build guides, the live Conquerors of Wraeclast War Map, and a full static game database."
            )
            nav_items = [
                ("Build Guides", "/guides"),
                ("PoE 2 War Map", "/war"),
                ("PoE 1 & 2 Database", "/db"),
                ("PoE 2 Items DB", "/db/poe2/items"),
                ("PoE 2 Skill Gems DB", "/db/poe2/gems"),
                ("PoE 2 Classes DB", "/db/poe2/classes"),
                ("PoE 2 Passives DB", "/db/poe2/passives"),
                ("PoE 1 Items DB", "/db/poe1/items"),
                ("Download for Windows", "/download"),
            ]
            nav_label = "Explore POB AGENT"

        nav_html = (
            f'<nav aria-label="{escape(nav_label)}"><ul>'
            + "".join(
                f'<li><a href="{escape(href)}">{escape(lbl)}</a></li>'
                for lbl, href in nav_items
            )
            + "</ul></nav>"
        )
        body = (
            f"<h1>{escape(title)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links("/", self._base_langs)
            + f"<p>{escape(overview)}</p>"
            + nav_html
        )
        json_lds = [
            {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": "POB AGENT",
                "url": f"{self._origin}/",
                "inLanguage": self._base_langs,
            },
            {
                "@context": "https://schema.org",
                "@type": "WebApplication",
                "name": "POB AGENT",
                "applicationCategory": "GameApplication",
                "operatingSystem": "Web",
                "url": f"{self._origin}/",
                "description": desc,
            },
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path="/",
            json_lds=json_lds,
            semantic_body_html=body,
            cache_control="no-store",
        )

    def render_page(
        self, index_html: Path, path: str, lang: LangCode
    ) -> HTMLResponse | None:
        """DB, 제작, 정복전, 가이드 목록, 앱 다운로드 페이지의 언어별 SEO HTML을 반환한다."""
        clean = path.rstrip("/") or "/"
        lang = self.resolve_lang(lang)
        if clean == "/download":
            return self._render_download_page(index_html, lang)
        if clean == "/craft" or clean.startswith("/craft/"):
            return self._render_craft_page(index_html, lang, private=clean != "/craft")
        if clean == "/war" or clean.startswith("/war/"):
            return self._render_war_page(index_html, "en" if lang == "ja" else lang)
        if clean == "/guides":
            return self._render_guides_directory_page(
                index_html, "en" if lang == "ja" else lang
            )

        if clean == "/db":
            default_game: GameId = "poe2" if self._db.has_game("poe2") else "poe1"
            return self._render_db_category_page(
                index_html,
                game=default_game,
                category="items",
                lang=lang,
                is_root_db=True,
            )

        if not clean.startswith("/db/"):
            return None

        parts = [p for p in clean.split("/")[2:] if p]
        if not parts or parts[0] not in ("poe1", "poe2"):
            return self._render_not_found(index_html, clean, lang)
        game: GameId = parts[0]  # type: ignore[assignment]
        category = parts[1] if len(parts) >= 2 else "items"
        if category not in _VALID_CATEGORIES or len(parts) > 3:
            return self._render_not_found(index_html, clean, lang)

        if len(parts) <= 2:
            ja = (
                self._japanese
                if game == "poe2" and len(parts) == 2 and category in _JA_CATEGORIES
                else None
            )
            return self._render_db_category_page(
                index_html, game=game, category=category, lang=lang, ja=ja
            )

        item_id = parts[2]
        if category in ("affixes", "history"):
            return self._render_not_found(index_html, clean, lang)
        if category == "classes":
            return self._render_class_detail(
                index_html, game=game, slug=item_id, lang=lang
            )
        if category == "passives":
            return self._render_passive_detail(
                index_html, game=game, raw_id=item_id, lang=lang
            )
        cat_typed: DbCategory = category  # type: ignore[assignment]
        return self._render_item_detail(
            index_html, game=game, category=cat_typed, item_id=item_id, lang=lang
        )
