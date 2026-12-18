"""PoE 2 클라이언트(GGPK)에서 장비 크래프팅 규칙 팩(schemaVersion 1)을 추출한다.

python pob_ai/scripts/extract_craft_rules_poe2.py [--archive ... | --cdn [URL]] [--out ...] [--icons-dir ...]

규칙 팩은 반입 파서(pob_ai/web/craft_api.py)와 브라우저 시뮬레이터가 함께 읽는다.
- 베이스·접사 자격(첫 일치 SpawnWeight)·태그는 ggpk_mods_extract.mjs 결과를 그대로 쓴다.
- 룬의 addsTags·접사 수 변화는 SoulCoreStats에서 슬롯별로 읽는다. 베이스 태그는 바꾸지 않는다.
- 클라이언트의 SpawnWeight는 0/1뿐이고 실제 가중치는 서버에만 있으므로 weightModel은
  binary_equal이다. 후보 풀은 정확하지만 확률은 균등 가정이다.
- 표시 줄은 스탯 설명(CSD)의 영어·한국어·일본어 원문에서 만든다. 굴리는 값은 {n} 자리로,
  고정값은 숫자로 넣는다. rolls는 원시 정수에서 표시값을 만드는 변환이다.
- pobName·장착 칸·허용 희귀도·룬 홈 수는 PoB 2 엔진(craft.bases, items.preview)에서 읽는다.
- 화폐·징조·에센스 아이콘은 GGPK의 DDS를 webp로 옮긴다. 베이스·룬 아이콘은 DB 색인을 쓴다.
CI에는 GGPK가 없으므로 결과(json.gz·webp)를 커밋하고 이 스크립트로 다시 만든다.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import gzip
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.engine import Engine
from pob_ai.engine.errors import EngineCommandError
from pob_ai.scripts import ggpk_runtime
from pob_ai.scripts.extract_db_random_mod_pools import (
    IGNORED_FUNCTIONS,
    LANGS,
    PLACEHOLDER,
    RULE,
    format_number,
    localized_rows,
    plain_text,
    read_client,
    table_rows,
)
from pob_ai.scripts.sync_client_icons import _encode_webp, extract_raw

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "pob_ai" / "web" / "data" / "craft_rules" / "poe2.json.gz"
DEFAULT_ICONS = ROOT / "pob_ai" / "web" / "ui" / "public" / "craft" / "poe2" / "icons"
DEFAULT_DB_INDEX = ROOT / "pob_ai" / "out" / "db" / "poe2" / "index.json.gz"
POB2_SRC = ROOT / "pob_ai" / "out" / "PathOfBuilding-PoE2" / "src"
ICON_URL = "/craft/poe2/icons/{}.webp"
CLIENT_VERSION = "1.0.0"
_MODS_EXTRACTOR = Path(__file__).with_name("ggpk_mods_extract.mjs")
_CSD_FILES = ("Data/StatDescriptions/stat_descriptions.csd",)

RARITIES = ("NORMAL", "MAGIC", "RARE")
# 클라이언트 Mods.Domain. 2(플라스크·호신부)는 접사가 붙는 베이스 계열로 나눈다.
_DESECRATED_DOMAIN = 28
_DOMAINS = {1: "item", 11: "jewel", _DESECRATED_DOMAIN: "desecrated"}
_FLASK_CHARM_DOMAIN = 2
# 암살자 동전 접사 도메인(장비 제작 대상이 아니다).
_COIN_DOMAIN = 40
# 뒤바뀐 빗장뼈(Altered Collarbone)가 별세계 훼손 접사를 붙일 수 있는 장신구 계열.
_JEWELLERY_CLASSES = frozenset({"Amulet", "Ring", "Belt"})
# 클라이언트 접사 도메인 → 그 접사가 붙을 수 있는 베이스 domain(ggpk_mods_extract buildPilot과 같다).
_BASE_DOMAINS = {
    1: ("item",),
    _FLASK_CHARM_DOMAIN: ("flask", "charm"),
    11: ("jewel",),
    28: ("item", "jewel"),
}
_PREFIX, _SUFFIX = 1, 2
# 내재 속성으로 접두·접미 한도를 바꾸는 스탯(Dusk Ring "+1 Prefix Modifier allowed" 등).
_MAX_SUFFIXES_STAT = "local_maximum_suffixes_allowed_+"
_AFFIX_LIMIT_STATS = {
    "local_maximum_prefixes_allowed_+": "prefix",
    _MAX_SUFFIXES_STAT: "suffix",
}
# PoB 2 ItemsTab makeItem에서 품질이 없는 종류(엔진 crafting.lua NO_QUALITY와 같다).
_NO_QUALITY = frozenset({"Amulet", "Belt", "Jewel", "Quiver", "Ring"})
_MAX_QUALITY = 20

_STAT_SLOTS = tuple(f"Stat{i}" for i in range(1, 9))
_TABLES: dict[str, list[str]] = {
    "BaseItemTypes": ["Id", "Name", "ItemClass"],
    "ItemClasses": ["Id"],
    "Mods": [
        "Id",
        "Name",
        "Domain",
        "GenerationType",
        "Level",
        "ModType",
        "Families",
        "Tags",
        "ImplicitTags",
        "SpawnWeight_Tags",
        "SpawnWeight_Values",
        *(c for slot in _STAT_SLOTS for c in (slot, slot + "Value")),
    ],
    "ModType": ["Name"],
    "ModFamily": ["Id"],
    "Tags": ["Id"],
    "Stats": ["Id"],
    "CurrencyItems": ["BaseItemType", "Description"],
    "TieredCurrency": [
        "BaseItemType",
        "Tier",
        "MinimumModLevel",
        "LowerTierBaseItemType",
    ],
    "AbyssBenchTicketTypes": [
        "BaseItemType",
        "UsableOnItemClasses",
        "MaximumItemLevel",
        "MinimumModLevel",
        "Tag",
    ],
    "Essences": ["BaseItemType", "Tier", "Perfect"],
    "EssenceMods": [
        "Essence",
        "TargetItemCategory",
        "Mod",
        "DisplayMod",
        "OutcomeMods",
        "OutcomeModWeights",
    ],
    "EssenceTargetItemCategories": ["Id", "ItemClasses"],
    "SoulCores": [
        "BaseItemType",
        "RequiredLevel",
        "Limit",
        "Type",
        "IsSocketBound",
        "CanSocketInMartialArtistSlots",
        "CanSocketInUniqueItems",
        "CanSocketInJewellery",
        "CanSocketInCorruptedSanctified",
    ],
    "SoulCoreStats": [
        "SoulCore",
        "StatCategory",
        "Stats",
        "StatsValues",
        "BondedStats",
        "BondedStatsValues",
    ],
    "SoulCoreStatCategories": ["Id"],
    "Expedition2WarpingRuneStatToTag": ["Stat", "Tag"],
    "SoulCoreTypes": ["Id"],
    "SoulCoreLimits": ["Id", "Limit", "Text"],
    # 베이스가 주는 스킬(PoB 2 Export/Scripts/bases.lua와 같은 원천).
    "CharacterSkillDisplayMods": ["Mod", "SkillGem", "OffHandOnly"],
    "ItemInherentSkills": ["BaseItemType", "SkillsGranted"],
    "SkillGems": ["BaseItemType", "ItemExperienceType", "GemEffects"],
    "GemEffects": ["GrantedEffect"],
    "GrantedEffects": ["ActiveSkill"],
    "ActiveSkills": ["DisplayedName"],
    "ItemExperiencePerLevel": ["ItemExperienceType"],
    "ClientStrings": ["Id", "Text"],
}
_LOCALIZED = (
    "BaseItemTypes",
    "Mods",
    "CurrencyItems",
    "SoulCoreLimits",
    "ActiveSkills",
    "ClientStrings",
)
# PoB 2 Export bases.lua: 호신부 슬롯 내재가 없는 허리띠에 붙이는 기본 내재.
_BELT_CHARM_SLOTS = "BeltImplicitCharmSlots3"

# 계약의 화폐 종류별 기본(normal) BaseItemType. 상위 등급은 TieredCurrency로 찾는다.
_CURRENCIES = {
    "transmute": "Metadata/Items/Currency/CurrencyUpgradeToMagic",
    "augment": "Metadata/Items/Currency/CurrencyAddModToMagic",
    "regal": "Metadata/Items/Currency/CurrencyUpgradeMagicToRare",
    "exalt": "Metadata/Items/Currency/CurrencyAddModToRare",
    "chaos": "Metadata/Items/Currency/CurrencyRerollRare",
    "alchemy": "Metadata/Items/Currency/CurrencyUpgradeToRare",
    "annul": "Metadata/Items/Currency/CurrencyRemoveMod",
    "divine": "Metadata/Items/Currency/CurrencyModValues",
    "fracture": "Metadata/Items/Currency/CurrencyFractureRare",
    "artificer": "Metadata/Items/Currency/CurrencyAddEquipmentSocket",
    "hinekora": "Metadata/Items/Currency/CurrencyHinekorasLock",
    "blessed": "Metadata/Items/Currency/CurrencyRerollImplicit",
}
_CURRENCY_TIERS = ("normal", "greater", "perfect")

# 계약의 징조 효과. 값은 (효과, 적용 대상 화폐 종류). essence는 희귀 교체형 에센스다.
_OMENS = {
    "OmenOnChaosLowestLevelMod": ("remove_lowest_level", "chaos"),
    "OmenOnChaosPrefix": ("sinistral_erasure", "chaos"),
    "OmenOnChaosSuffix": ("dextral_erasure", "chaos"),
    "OmenOnExaltAddPrefixes": ("sinistral_exalt", "exalt"),
    "OmenOnExaltAddSuffixes": ("dextral_exalt", "exalt"),
    "OmenOnExaltAddTwoMods": ("greater_exalt", "exalt"),
    "OmenOnAnnulRemovePrefixes": ("sinistral_annul", "annul"),
    "OmenOnAnnulRemoveSuffixes": ("dextral_annul", "annul"),
    "OmenOnAnnulRemoveTwoMods": ("greater_annul", "annul"),
    "OmenOnRegalPrefix": ("sinistral_coronation", "regal"),
    "OmenOnRegalSuffix": ("dextral_coronation", "regal"),
    "OmenOnAlchemyMaximumPrefixes": ("sinistral_alchemy", "alchemy"),
    "OmenOnAlchemyMaximumSuffixes": ("dextral_alchemy", "alchemy"),
    "OmenOnAnnulRemoveAbyssMod": ("remove_desecrated", "annul"),
    "OmenOnDivineRerollImplicits": ("blessed_implicit", "divine"),
    "OmenOnPerfectEssencePrefix": ("sinistral_crystallisation", "essence"),
    "OmenOnPerfectEssenceSuffix": ("dextral_crystallisation", "essence"),
    # 심연 훼손 제작 전용 징조 7종.
    "OmenOnAbyssAddPrefixes": ("sinistral_necromancy", "desecrate"),
    "OmenOnAbyssAddSuffixes": ("dextral_necromancy", "desecrate"),
    "OmenOnAbyssRerollOptions": ("abyssal_echoes", "desecrate"),
    "OmenOnAbyssGuarenteeLichTypeMod1": (
        "sovereign_ulaman",
        "desecrate_weapon_jewellery",
    ),
    "OmenOnAbyssGuarenteeLichTypeMod2": (
        "liege_amanamu",
        "desecrate_weapon_jewellery",
    ),
    "OmenOnAbyssGuarenteeLichTypeMod3": (
        "blackblooded_kurgal",
        "desecrate_weapon_jewellery",
    ),
    "OmenOnAbyssVeilAllAndCorrupt": ("putrefaction", "desecrate"),
}
_OMEN_PATH = "Metadata/Items/Currency/"

_ESSENCE_ID = re.compile(
    r"Currency(?:(?P<tier>Lesser|Greater|Perfect|Corrupted)?Essence(?P<name>\w+)"
    r"|VerisiumAlloy(?P<alloy>\d+))"
)
_SOCKETABLE_KINDS = {
    "Rune": "rune",
    "SoulCore": "soul_core",
    "Idol": "idol",
    "AbyssalEye": "abyssal_eye",
    "CongealedMist": "congealed_mist",
}
_CSD_LANG = {"en": "English", "ko": "Korean", "ja": "Japanese"}


class CraftRulesError(ValueError):
    """클라이언트 데이터가 규칙 팩 계약에 맞지 않는다."""


class _Straddle(CraftRulesError):
    """굴림 범위가 스탯 설명의 두 조건에 걸친다(단수·복수형 문장)."""


def pob_display_name(name: str) -> str:
    """PoB 2 Export(soulcores.lua base 지시어)가 DB 이름에 쓰는 표기: ö → o, 앞뒤 공백 제거."""
    return name.replace("\u00f6", "o").strip()


def slug(text: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", text.casefold().replace("'", "")).strip("-")
    if not value:
        raise CraftRulesError(f"슬러그를 만들 수 없습니다: {text!r}")
    return value


# ---------------------------------------------------------------- 클라이언트 읽기


@dataclass(frozen=True)
class ClientRuntime:
    archive: Path | str
    runtime_dir: Path = ggpk_runtime.DEFAULT_RUNTIME_DIR
    schema: Path | None = None

    def schema_path(self) -> Path:
        ggpk_runtime.ensure_extractor_runtime(self.runtime_dir)
        path, _ = ggpk_runtime.ensure_schema_file(
            self.runtime_dir, schema_override=self.schema
        )
        return path


def read_mods_pack(client: ClientRuntime) -> dict[str, Any]:
    """베이스 태그 상속·첫 일치 자격을 계산하는 기존 추출기를 그대로 실행한다."""
    with TemporaryDirectory(prefix="pob-craft-rules-") as tmp:
        out = Path(tmp) / "mods.json"
        subprocess.run(
            [
                "node",
                str(_MODS_EXTRACTOR),
                "--archive",
                str(client.archive),
                "--runtime-dir",
                str(client.runtime_dir),
                "--schema",
                str(client.schema_path()),
                "--out",
                str(out),
            ],
            check=True,
        )
        return json.loads(out.read_text(encoding="utf-8"))


def read_tables(client: ClientRuntime) -> dict[str, Any]:
    return read_client(
        "poe2",
        client.archive,
        tables=_TABLES,
        localized=_LOCALIZED,
        runtime_dir=client.runtime_dir,
        schema=client.schema,
    )


def read_descriptions(client: ClientRuntime, stats: Iterable[str]) -> list[dict]:
    return read_client(
        "poe2",
        client.archive,
        tables={},
        csd_files=_CSD_FILES,
        stats=stats,
        runtime_dir=client.runtime_dir,
        schema=client.schema,
    )["csd"]


# ---------------------------------------------------------------- 표시 줄 틀


@dataclass(frozen=True)
class Transform:
    """원시 정수 → 표시값. 부호 반전 → 나눗셈 → 반올림(또는 내림) 순서다."""

    negate: bool = False
    divide: int = 1
    decimals: int = 0
    floor: bool = False
    # passive_hash: 게임이 제작 때 고르는 패시브 이름. 숫자가 아니다.
    passive: bool = False

    def apply(self, raw: float) -> float:
        value = (-raw if self.negate else raw) / self.divide
        scale = 10**self.decimals
        # PoB StatDescriber round(0.5는 올림)·floor(per_minute_to_per_second)와 같다.
        if self.floor:
            return math.floor(value * scale) / scale
        return math.floor(value * scale + 0.5) / scale

    def roll(self, stat: int) -> dict[str, Any]:
        out: dict[str, Any] = {"stat": stat}
        if self.negate:
            out["negate"] = True
        if self.divide != 1:
            out["divide"] = self.divide
        if self.decimals:
            out["decimals"] = self.decimals
        if self.floor:
            out["floor"] = True
        return out


# PoB Modules/StatDescriber.lua applySpecial과 같은 뜻. 없는 함수는 실패시킨다.
# 반올림 없는 나눗셈(divide_by_one_hundred 등)은 정수를 나눈 값이 정확히 나오는 자릿수를 쓴다.
_SCALES: dict[str, tuple[int, int, bool]] = {
    "per_minute_to_per_second": (60, 1, True),
    "per_minute_to_per_second_0dp": (60, 0, False),
    "per_minute_to_per_second_1dp": (60, 1, False),
    "per_minute_to_per_second_2dp": (60, 2, False),
    "per_minute_to_per_second_2dp_if_required": (60, 2, False),
    "milliseconds_to_seconds": (1000, 3, False),
    "milliseconds_to_seconds_0dp": (1000, 0, False),
    "milliseconds_to_seconds_1dp": (1000, 1, False),
    "milliseconds_to_seconds_2dp": (1000, 2, False),
    "milliseconds_to_seconds_2dp_if_required": (1000, 2, False),
    "divide_by_two_0dp": (2, 0, False),
    "divide_by_four": (4, 2, False),
    "divide_by_five": (5, 1, False),
    "divide_by_ten_0dp": (10, 0, False),
    "divide_by_ten_1dp": (10, 1, False),
    "divide_by_ten_1dp_if_required": (10, 1, False),
    "divide_by_fifteen_0dp": (15, 0, False),
    "divide_by_fifty": (50, 2, False),
    "divide_by_one_hundred": (100, 2, False),
    "divide_by_one_hundred_0dp": (100, 0, False),
    "divide_by_one_hundred_1dp": (100, 1, False),
    "divide_by_one_hundred_2dp": (100, 2, False),
    "divide_by_one_hundred_2dp_if_required": (100, 2, False),
    "divide_by_one_thousand": (1000, 3, False),
}


# 제작 때 게임이 고르는 패시브 이름 자리(Essence of Delirium "Allocates {passive}").
PASSIVE_TOKEN = "{passive}"
# 장비가 아닌 문맥(젬 품질)에서만 쓰는 설명 변형의 표지. 장비 문구에서는 건너뛴다.
_CONTEXT_ONLY = frozenset({"gem_quality"})


def _covers(rule: str, low: float, high: float) -> str:
    """조건이 범위 전체(all)·일부(partial)·없음(none)에 맞는지."""
    if rule == "#":
        return "all"
    if rule.startswith("!"):
        excluded = int(rule[1:])
        if low <= excluded <= high:
            return "none" if low == high else "partial"
        return "all"
    left, bar, right = rule.partition("|")
    start = -math.inf if left == "#" else int(left)
    end = (math.inf if right == "#" else int(right)) if bar else int(left)
    if end < low or high < start:
        return "none"
    return "all" if start <= low and high <= end else "partial"


def _json_number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


class LineTemplates:
    """스탯 설명 블록으로 접사의 영어·한국어·일본어 표시 줄 틀을 만든다."""

    def __init__(self, csd: Sequence[Mapping[str, Any]]) -> None:
        # 설명이 없는 스탯은 게임 문구에도 나오지 않는다(무기 내재 숨김 스탯 등). 보고용으로 센다.
        self.undescribed: dict[str, set[str]] = defaultdict(set)
        self._blocks: dict[str, tuple[int, Mapping[str, Any]]] = {}
        order = 0
        for file in csd:
            for block in file["blocks"]:
                for stat in block["statIds"]:
                    # 같은 스탯을 두 블록이 설명하면(16개) 뒤 블록이 이긴다(PoB 2 Export/statdesc.lua).
                    self._blocks[stat] = (order, block)
                order += 1

    def first_order(self, stats: Sequence[Mapping[str, Any]]) -> int:
        """PoB 2 Export처럼 내재 정렬에 쓰는 첫 줄의 설명 순서. 줄이 없으면 0."""
        orders = [
            self._blocks[s["id"]][0]
            for s in stats
            if s["id"] in self._blocks and (s["min"], s["max"]) != (0, 0)
        ]
        return min(orders, default=0)

    def lines(self, owner: str, stats: Sequence[Mapping[str, Any]]) -> list[dict]:
        values = {s["id"]: (s["min"], s["max"]) for s in stats}
        if len(values) != len(stats):
            raise CraftRulesError(f"{owner}: 같은 스탯이 두 번 있습니다")
        index = {s["id"]: i for i, s in enumerate(stats)}
        blocks: dict[int, Mapping[str, Any]] = {}
        for stat, (low, high) in values.items():
            found = self._blocks.get(stat)
            if low == high == 0 and not (found and _passive_block(found[1])):
                # PoB Export describeStats처럼 0으로 고정된 스탯은 줄을 만들지 않는다.
                continue
            if found is None:
                self.undescribed[stat].add(owner)
                continue
            blocks.setdefault(found[0], found[1])
        out: list[dict] = []
        # 게임과 같이 설명 파일의 블록 순서로 줄을 놓는다.
        for _, block in sorted(blocks.items()):
            out.extend(self._block_lines(owner, block, values, index))
        return out

    def _block_lines(
        self,
        owner: str,
        block: Mapping[str, Any],
        values: Mapping[str, tuple[float, float]],
        index: Mapping[str, int],
    ) -> list[dict]:
        """설명 블록 하나가 줄 하나다. 여러 줄 설명은 원문처럼 \n을 품는다.

        번역마다 줄바꿈 위치가 달라 굴림 값이 다른 시각 줄에 놓일 수 있어 나누지 않는다.
        """
        stat_ids = block["statIds"]
        # PoB describeStats처럼 블록의 다른 스탯은 0이다.
        vals = [values.get(stat, (0, 0)) for stat in stat_ids]
        try:
            return [self._line(owner, block, vals, stat_ids, index)]
        except _Straddle:
            return [self._split_line(owner, block, vals, stat_ids, index)]

    def _line(
        self,
        owner: str,
        block: Mapping[str, Any],
        vals: Sequence[tuple[float, float]],
        stat_ids: Sequence[str],
        index: Mapping[str, int],
        forced: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        texts: dict[str, str] = {}
        slots: dict[str, list[int]] = {}
        shown: dict[int, tuple[float, float, Transform]] = {}
        for code in LANGS:
            variant = (forced or {}).get(code) or self._variant(
                owner, block, vals, code
            )
            transforms = self._transforms(owner, variant, len(stat_ids))
            texts[code], slots[code] = self._format(
                owner, variant, vals, transforms, shown
            )
        order = slots["en"]
        for code in LANGS:
            if sorted(slots[code]) != sorted(order):
                raise CraftRulesError(f"{owner}: {code} 줄의 굴림 자리가 다릅니다")
        line: dict[str, Any] = {
            code: self._number_slots(texts[code], order) for code in LANGS
        }
        line["ranges"] = [
            [_json_number(shown[s][0]), _json_number(shown[s][1])] for s in order
        ]
        line["decimals"] = [shown[s][2].decimals for s in order]
        line["rolls"] = [shown[s][2].roll(index[stat_ids[s]]) for s in order]
        if PASSIVE_TOKEN in line["en"]:
            line["choice"] = "passive"
        return line

    def _split_line(
        self,
        owner: str,
        block: Mapping[str, Any],
        vals: Sequence[tuple[float, float]],
        stat_ids: Sequence[str],
        index: Mapping[str, int],
    ) -> dict[str, Any]:
        """굴림 범위가 단수형("an additional Attack")과 복수형 조건에 걸친 줄.

        최댓값의 설명을 틀로 쓰고, 다른 설명이 걸리는 값은 fixedTexts(정확한 표시값 →
        완성 문장)로 둔다. 굴리는 스탯이 하나이고 다른 설명이 낱값일 때만 다룬다.
        """
        ranged = [i for i, (low, high) in enumerate(vals) if low != high]
        if len(ranged) != 1:
            raise CraftRulesError(f"{owner}: 굴림 범위가 설명 조건을 가로지릅니다")
        s = ranged[0]
        low, high = int(min(vals[s])), int(max(vals[s]))

        def at(value: int) -> list[tuple[float, float]]:
            return [(value, value) if i == s else v for i, v in enumerate(vals)]

        top = {code: self._variant(owner, block, at(high), code) for code in LANGS}
        line = self._line(owner, block, vals, stat_ids, index, forced=top)
        if len(line["rolls"]) != 1:
            raise CraftRulesError(f"{owner}: 최댓값 설명에 굴림 자리가 없습니다")
        transform = Transform(
            bool(line["rolls"][0].get("negate")),
            line["rolls"][0].get("divide", 1),
            line["rolls"][0].get("decimals", 0),
            bool(line["rolls"][0].get("floor")),
        )
        fixed = []
        for value in range(low, high + 1):
            if self._variant(owner, block, at(value), "en") is top["en"]:
                continue
            exact = self._line(owner, block, at(value), stat_ids, index)
            fixed.append(
                {
                    "values": [_json_number(abs(transform.apply(value)))],
                    **{code: exact[code] for code in LANGS},
                }
            )
        line["fixedTexts"] = fixed
        return line

    @staticmethod
    def _number_slots(text: str, order: list[int]) -> str:
        # _format은 블록 스탯 번호를 {{s}}로 남긴다. 줄마다 영어 순서로 0부터 번호를 매긴다.
        return re.sub(r"\{\{(\d+)\}\}", lambda m: "{%d}" % order.index(int(m[1])), text)

    def _variant(
        self,
        owner: str,
        block: Mapping[str, Any],
        vals: Sequence[tuple[float, float]],
        code: str,
    ) -> Mapping[str, Any]:
        variants = block["langs"].get(_CSD_LANG[code])
        if not variants:
            raise CraftRulesError(f"{owner}: {_CSD_LANG[code]} 설명이 없습니다")
        for variant in variants:
            rules = variant["prefix"].split()
            if _CONTEXT_ONLY & set(rules):
                continue
            if len(rules) != len(vals) or not all(RULE.fullmatch(r) for r in rules):
                raise CraftRulesError(f"{owner}: 설명 조건을 해석할 수 없습니다")
            covers = [_covers(r, min(v), max(v)) for r, v in zip(rules, vals)]
            if "none" in covers:
                continue
            if "partial" in covers:
                raise _Straddle(f"{owner}: 굴림 범위가 설명 조건을 가로지릅니다")
            return variant
        raise CraftRulesError(f"{owner}: 맞는 설명 조건이 없습니다 {list(vals)}")

    @staticmethod
    def _transforms(
        owner: str, variant: Mapping[str, Any], size: int
    ) -> list[Transform]:
        out = [Transform() for _ in range(size)]
        tokens = variant["suffix"].split()
        i = 0
        while i < len(tokens):
            name = tokens[i]
            if name in IGNORED_FUNCTIONS:
                i += 1 + IGNORED_FUNCTIONS[name]
                continue
            if i + 1 >= len(tokens) or not tokens[i + 1].isdigit():
                raise CraftRulesError(f"{owner}: 함수 {name}의 대상이 없습니다")
            target = int(tokens[i + 1]) - 1
            current = out[target]
            if name == "passive_hash" and current == Transform():
                out[target] = Transform(passive=True)
            elif name == "negate" and not current.negate and current.divide == 1:
                out[target] = Transform(negate=True)
            elif name in _SCALES and current.divide == 1:
                divide, decimals, floor = _SCALES[name]
                out[target] = Transform(current.negate, divide, decimals, floor)
            else:
                raise CraftRulesError(f"{owner}: 다룰 수 없는 설명 함수 {name}")
            i += 2
        return out

    @staticmethod
    def _format(
        owner: str,
        variant: Mapping[str, Any],
        vals: Sequence[tuple[float, float]],
        transforms: Sequence[Transform],
        shown: dict[int, tuple[float, float, Transform]],
    ) -> tuple[str, list[int]]:
        slots: list[int] = []
        passive: list[int] = []
        counter = iter(range(len(vals)))

        def replace(match: re.Match[str]) -> str:
            s = int(match[1]) if match[1] else next(counter)
            fmt = match[2] or ""
            if fmt not in ("", "d", "+d", "+%"):
                raise CraftRulesError(f"{owner}: 모르는 숫자 형식 {fmt}")
            transform = transforms[s]
            if transform.passive:
                passive.append(s)
                return "{passive}"
            a, b = (transform.apply(v) for v in vals[s])
            low, high = min(a, b), max(a, b)
            plus = "+" if fmt.startswith("+") else ""
            if low == high:
                return (plus if low >= 0 else "") + format_number(low)
            if low < 0 < high:
                raise CraftRulesError(f"{owner}: 굴림 범위가 0을 가로지릅니다")
            sign = plus
            if high <= 0:
                # "-(5-8)"처럼 음수 범위는 부호를 문장에 두고 양수로 굴린다.
                sign = "-"
                low, high = -high, -low
                transform = Transform(
                    not transform.negate,
                    transform.divide,
                    transform.decimals,
                    transform.floor,
                )
            previous = shown.setdefault(s, (low, high, transform))
            if previous != (low, high, transform):
                raise CraftRulesError(f"{owner}: 언어별 굴림 변환이 다릅니다")
            if s not in slots:
                slots.append(s)
            return sign + "{{%d}}" % s

        parts = [
            part.strip()
            for part in PLACEHOLDER.sub(replace, plain_text(variant["text"])).split(
                "\n"
            )
        ]
        text = "\n".join(parts)
        if passive and slots:
            raise CraftRulesError(f"{owner}: 패시브 자리와 굴림 자리가 함께 있습니다")
        if not all(parts) or re.search(r"[\[\]]", text) or _stray_brace(text):
            raise CraftRulesError(f"{owner}: 표시 줄을 만들 수 없습니다 {text!r}")
        return text, slots


def _stray_brace(text: str) -> bool:
    rest = re.sub(r"\{\{\d+\}\}", "", text).replace(PASSIVE_TOKEN, "")
    return bool(re.search(r"[{}]", rest))


def _passive_block(block: Mapping[str, Any]) -> bool:
    return any(
        "passive_hash" in v["suffix"].split() for v in block["langs"]["English"] or ()
    )


# ---------------------------------------------------------------- 접사


class ModCatalogue:
    """클라이언트 Mods 행을 계약의 mods[] 항목으로 바꾼다."""

    def __init__(self, client: Mapping[str, Any]) -> None:
        self.rows = localized_rows(client, "Mods")
        self.ids = {row["Id"]: i for i, row in enumerate(self.rows["en"])}
        self.stats = [r["Id"] for r in table_rows(client, "Stats")]
        self.tags = [r["Id"] for r in table_rows(client, "Tags")]
        self.mod_types = [r["Name"] for r in table_rows(client, "ModType")]
        self.families = [r["Id"] for r in table_rows(client, "ModFamily")]

    def row(self, mod_id: str) -> int:
        if mod_id not in self.ids:
            raise CraftRulesError(f"{mod_id}: Mods 표에 없습니다")
        return self.ids[mod_id]

    def stat_ranges(self, i: int) -> list[dict[str, Any]]:
        row = self.rows["en"][i]
        out = []
        for slot in _STAT_SLOTS:
            if row[slot] is None:
                continue
            low, high = row[slot + "Value"]
            out.append({"id": self.stats[row[slot]], "min": low, "max": high})
        return out

    def entry(
        self, i: int, domain: str, templates: LineTemplates, *, essence_only: bool
    ) -> dict[str, Any]:
        row = self.rows["en"][i]
        kind = row["GenerationType"]
        if kind not in (_PREFIX, _SUFFIX):
            raise CraftRulesError(f"{row['Id']}: 접두·접미 접사가 아닙니다")
        weights = row["SpawnWeight_Values"]
        if len(weights) != len(row["SpawnWeight_Tags"]):
            raise CraftRulesError(f"{row['Id']}: 태그와 가중치 수가 다릅니다")
        stats = self.stat_ranges(i)
        return {
            "id": row["Id"],
            "domain": domain,
            "affixType": "Prefix" if kind == _PREFIX else "Suffix",
            "group": self.mod_types[row["ModType"]],
            "families": [self.families[f] for f in row["Families"]],
            "tier": None,
            "totalTiers": None,
            "level": row["Level"],
            "name": self.rows["en"][i]["Name"],
            "nameKo": self.rows["ko"][i]["Name"] or None,
            "nameJa": self.rows["ja"][i]["Name"] or None,
            "tags": [self.tags[t] for t in row["ImplicitTags"]],
            "addsTags": [self.tags[t] for t in row["Tags"]],
            "spawnWeights": [
                [self.tags[t], w]
                for t, w in zip(row["SpawnWeight_Tags"], weights, strict=True)
            ],
            "essenceOnly": essence_only,
            "stats": stats,
            "lines": templates.lines(row["Id"], stats),
        }

    def group(self, mod_id: str) -> str:
        return self.mod_types[self.rows["en"][self.row(mod_id)]["ModType"]]

    def implicit(self, mod_id: str, templates: LineTemplates) -> dict[str, Any]:
        i = self.row(mod_id)
        return {"id": mod_id, "lines": templates.lines(mod_id, self.stat_ranges(i))}


class GrantedSkills:
    """베이스가 주는 스킬. PoB 2 Export/Scripts/bases.lua와 같은 두 원천을 쓴다.

    CharacterSkillDisplayMods: 내재 접사가 주는 스킬(검의 Parry 등), 레벨 없음.
    ItemInherentSkills: 베이스 고유 스킬. 둘 이상이면 게임이 하나를 고른다(Lament Amulet 등).
    문구는 클라이언트 ClientStrings(ItemDisplayGrantedSkill*)로 세 언어를 만든다.
    """

    LEVEL = "{level}"

    def __init__(self, client: Mapping[str, Any]) -> None:
        mods = table_rows(client, "Mods")
        self.items = localized_rows(client, "BaseItemTypes")
        self.active = localized_rows(client, "ActiveSkills")
        self.gems = table_rows(client, "SkillGems")
        self.gem_effects = table_rows(client, "GemEffects")
        self.effects = table_rows(client, "GrantedEffects")
        self.display = {
            mods[r["Mod"]]["Id"]: r
            for r in table_rows(client, "CharacterSkillDisplayMods")
        }
        self.inherent = {
            self.items["en"][r["BaseItemType"]]["Id"]: r["SkillsGranted"]
            for r in table_rows(client, "ItemInherentSkills")
        }
        self.max_levels: dict[int, int] = defaultdict(int)
        for r in table_rows(client, "ItemExperiencePerLevel"):
            self.max_levels[r["ItemExperienceType"]] += 1
        strings = localized_rows(client, "ClientStrings")
        ids = {r["Id"]: i for i, r in enumerate(strings["en"])}
        self.formats = {}
        for key in ("ItemDisplayGrantedSkill", "ItemDisplayGrantedSkillNoScaling"):
            if key not in ids:
                raise CraftRulesError(f"ClientStrings에 {key}가 없습니다")
            self.formats[key] = {
                code: strings[code][ids[key]]["Text"] for code in LANGS
            }

    def for_base(self, base_id: str, implicit_ids: Sequence[str]) -> dict[str, Any]:
        skills = [
            self._skill(
                self.display[mod_id]["SkillGem"],
                scaling=False,
                source=mod_id,
                off_hand=bool(self.display[mod_id]["OffHandOnly"]),
            )
            for mod_id in implicit_ids
            if mod_id in self.display
        ]
        inherent = self.inherent.get(base_id, [])
        skills += [
            self._skill(gem, scaling=True, source="inherent", off_hand=False)
            for gem in inherent
        ]
        return {
            "grantedSkills": skills,
            # 고유 스킬이 둘 이상이면 아이템마다 하나만 붙는다(PoB 2 variant).
            "grantedSkillChoice": len(inherent) > 1,
        }

    def _skill(
        self, gem: int, *, scaling: bool, source: str, off_hand: bool
    ) -> dict[str, Any]:
        row = self.gems[gem]
        if scaling:
            # PoB 2 Export와 같이 ActiveSkill 표시 이름과 젬 경험치 표의 단계 수를 쓴다.
            effect = self.gem_effects[row["GemEffects"][0]]["GrantedEffect"]
            skill = self.effects[effect]["ActiveSkill"]
            names = {code: self.active[code][skill]["DisplayedName"] for code in LANGS}
            max_level = self.max_levels.get(row["ItemExperienceType"], 0) or 1
        else:
            names = {
                code: self.items[code][row["BaseItemType"]]["Name"] for code in LANGS
            }
            max_level = 1
        key = (
            "ItemDisplayGrantedSkill"
            if max_level > 1
            else "ItemDisplayGrantedSkillNoScaling"
        )
        texts = {
            code: _granted_skill_text(self.formats[key][code], names[code], self.LEVEL)
            for code in LANGS
        }
        for code in LANGS:
            if not names[code]:
                raise CraftRulesError(f"{source}: {code} 스킬 이름이 없습니다")
        pob = texts["en"].replace(self.LEVEL, f"(1-{max_level})")
        return {
            "id": self.items["en"][row["BaseItemType"]]["Id"],
            "name": names["en"],
            "nameKo": names["ko"],
            "nameJa": names["ja"],
            "maxLevel": max_level,
            "offHandOnly": off_hand,
            "source": source,
            **texts,
            "pobLine": pob,
        }


def _granted_skill_text(fmt: str, name: str, level: str) -> str:
    """ClientStrings 형식("Grants Skill: <underline>{{Level {1} {0}}}")을 문장으로 만든다.

    {{ }}는 글자 그대로의 중괄호이고, 그 뒤 <underline>{...} 표시를 벗긴다.
    """
    marker = "\x00"

    def fill(match: re.Match[str]) -> str:
        if match[0] == "{{":
            return "{"
        if match[0] == "}}":
            return "}"
        return {"0": name, "1": marker}[match[1]]

    text = re.sub(r"\{\{|\}\}|\{(\d)\}", fill, fmt)
    text = re.sub(r"<[a-z]+>\{([^{}]*)\}", r"\1", text)
    if re.search(r"[<>{}]", text):
        raise CraftRulesError(f"스킬 부여 문구를 풀 수 없습니다 {fmt!r}")
    return text.replace(marker, level)


# PoB 2 Export bases.lua: 제네시스 나무 태그는 실행 중에 주어져 BaseItemTypes에 없다.
# 반지·허리띠 베이스에 다시 붙여야 genesis_tree_* 접사(반지·허리띠 시전·소환수)가 붙는다.
_GENESIS_TAGS = ("genesis_tree_caster", "genesis_tree_minion")


def runtime_base_tags(tags: Sequence[str]) -> tuple[list[str], list[str]]:
    """클라이언트 태그에 실행 중 태그를 더한 목록과, 더한 태그만의 목록."""
    added = []
    if "ring" in tags or "belt" in tags:
        added = [t for t in _GENESIS_TAGS if t not in tags]
    return sorted([*tags, *added]), added


def spawn_weight(weights: Sequence[Sequence[Any]], tags: Iterable[str]) -> int:
    """첫 일치 규칙: 목록 순서에서 처음 맞는 태그의 값을 쓴다."""
    present = tags if isinstance(tags, (set, frozenset)) else set(tags)
    return next((w for tag, w in weights if tag in present), 0)


def _spawn_pools(
    bases: Sequence[Mapping[str, Any]], socketables: Sequence[Mapping[str, Any]]
) -> dict[int, dict[str, set[frozenset[str]]]]:
    """각 도메인에서 도달 가능한 태그 조합. 룬 효과는 호환되는 홈에 장착할 때만 더한다."""
    rune_tags: dict[str, set[frozenset[str]]] = defaultdict(set)
    for rune in socketables:
        for slot, effects in rune["statsBySlot"].items():
            if tags := effects.get("addsTags"):
                rune_tags[slot].add(frozenset(tags))

    pools: dict[int, dict[str, set[frozenset[str]]]] = {}
    for client_domain, domains in _BASE_DOMAINS.items():
        pools[client_domain] = {domain: set() for domain in domains}
        for base in bases:
            if base["domain"] not in domains:
                continue
            pool = pools[client_domain][base["domain"]]
            base_tags = frozenset(base["tags"])
            pool.add(base_tags)
            if (
                client_domain == _DESECRATED_DOMAIN
                and base["itemClass"] in _JEWELLERY_CLASSES
            ):
                pool.add(base_tags | {"breach_desecration"})
            if base["maxSockets"]:
                for slot in base["augmentTypes"]:
                    for added in rune_tags.get(slot, ()):
                        pool.add(base_tags | added)
    return pools


def assign_tiers(mods: Sequence[dict[str, Any]]) -> None:
    """같은 그룹의 일반 접사와 룬 전용 접사는 서로 배타적이지만 티어는 따로 매긴다."""
    series: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for mod in mods:
        if not mod["essenceOnly"]:
            key = (
                mod["domain"],
                mod["affixType"],
                mod["group"],
                mod.get("warpingTag", ""),
            )
            series[key].append(mod)
    for group in series.values():
        levels = sorted({m["level"] for m in group}, reverse=True)
        for mod in group:
            mod["tier"] = levels.index(mod["level"]) + 1
            mod["totalTiers"] = len(levels)


# ---------------------------------------------------------------- PoB 2 연동


def pob2_bases(src: Path = POB2_SRC) -> dict[str, dict[str, Any]]:
    """PoB 2 Data/Bases의 무기·방어구 여부·세부 종류·태그(룬 슬롯 판정용)."""
    found: dict[str, dict[str, Any]] = {}
    entry = re.compile(r'^itemBases\["([^"]+)"\] = \{\n(.*?)^\}', re.M | re.S)
    for path in sorted((src / "Data" / "Bases").glob("*.lua")):
        for match in entry.finditer(path.read_text(encoding="utf-8")):
            body = match[2]
            sub = re.search(r'^\tsubType = "([^"]+)"', body, re.M)
            tags = re.search(r"^\ttags = \{([^}]*)\}", body, re.M)
            found[match[1]] = {
                "type": re.search(r'^\ttype = "([^"]+)"', body, re.M)[1],
                "subType": sub[1] if sub else None,
                "weapon": bool(re.search(r"^\tweapon = \{", body, re.M)),
                "armour": bool(re.search(r"^\tarmour = \{", body, re.M)),
                "hidden": bool(re.search(r"^\thidden = true", body, re.M)),
                "tags": set(re.findall(r"(\w+) = true", tags[1])) if tags else set(),
            }
    if not found:
        raise CraftRulesError(f"PoB 2 베이스 데이터를 찾지 못했습니다: {src}")
    return found


def augment_types(base: Mapping[str, Any]) -> list[str]:
    """PoB 2 Item:GetSocketedAugmentTypes와 같은 룬 효과 키 두 개."""
    sub = (base["subType"] or "").casefold()
    item_type = base["type"].casefold()
    tags = base["tags"]
    if base["weapon"]:
        general = "weapon"
    elif base["armour"]:
        general = "armour"
    elif tags & {"wand", "staff", "sceptre"}:
        general = "caster"
    else:
        general = None
    shields = {
        "armour": "tower shield",
        "evasion": "buckler",
        "armour/evasion": "targe",
        "armour/energy shield": "crest shield",
    }
    if sub == "warstaff":
        specific = "quarterstaff"
    elif item_type == "shield" and sub in shields:
        specific = shields[sub]
    else:
        specific = item_type
    return [k for k in (general, specific) if k]


def soulcore_slot_map(src: Path = POB2_SRC) -> dict[str, list[str]]:
    """PoB 2 Export/Scripts/soulcores.lua의 classMap(클라이언트 범주 → 룬 효과 키)."""
    text = (src / "Export" / "Scripts" / "soulcores.lua").read_text(encoding="utf-8")
    body = re.search(r"^classMap = \{\n(.*?)^\}", text, re.M | re.S)
    if not body:
        raise CraftRulesError("PoB 2 soulcores.lua classMap을 찾지 못했습니다")
    return {
        name: re.findall(r'"([^"]+)"', keys)
        for name, keys in re.findall(r'\["([^"]+)"\] = \{([^}]*)\}', body[1])
    }


@dataclass
class PobListing:
    pob_name: str
    allowed: list[str]
    rune_sockets: int
    slots: list[str]


def pob_listings(
    bases: Sequence[Mapping[str, Any]], pob_bases: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, PobListing], dict[str, list[str]]]:
    """PoB 2가 제작 목록에 올리는 이름(craftBase)과 장착 칸·허용 희귀도를 엔진에서 읽는다.

    PoB 2 데이터에 없거나 hidden인 베이스만 건너뛰고(이유별로 돌려준다), 나머지는 미리보기
    실패를 그대로 올린다. 주얼은 할당한 주얼 소켓, 화살통은 활을 든 Weapon 2가 받는다.
    """
    skipped: dict[str, list[str]] = defaultdict(list)
    shown: list[Mapping[str, Any]] = []
    for base in bases:
        pob = pob_bases.get(base["id"])
        if base["family"] == "Prospero's Coin":
            # 암살자 동전은 장비 제작 대상이 아니다(도메인 40 접사).
            skipped["bases:coin"].append(base["id"])
        elif pob is None:
            skipped["bases:not-in-pob2"].append(base["id"])
        elif pob["hidden"]:
            skipped["bases:hidden-in-pob2"].append(base["id"])
        else:
            shown.append(base)
    quivers = [b for b in shown if pob_bases[b["id"]]["type"] == "Quiver"]
    others = [b for b in shown if pob_bases[b["id"]]["type"] != "Quiver"]
    with Engine(game="poe2") as engine:
        engine.new_build()
        _allocate_jewel_socket(engine)
        listings = _preview_listings(engine, others)
        bow = next(
            b["name"] for b in engine.item_bases("Weapon 1") if b["type"] == "Bow"
        )
        engine.equip("Weapon 1", craft={"base": bow})
        listings.update(_preview_listings(engine, quivers))
    return listings, skipped


def _allocate_jewel_socket(engine: Engine) -> None:
    sockets = [s for s in engine.item_slots() if s.get("kind") == "jewel"]
    if not sockets:
        raise CraftRulesError("PoB 2 트리에 주얼 소켓이 없습니다")
    engine.allocate(sockets[0]["nodeId"])
    if not any(
        s.get("kind") == "jewel" and s.get("active") for s in engine.item_slots()
    ):
        raise CraftRulesError("주얼 소켓을 할당했지만 활성 주얼 칸이 없습니다")


def _preview_listings(
    engine: Engine, bases: Sequence[Mapping[str, Any]]
) -> dict[str, PobListing]:
    offered: dict[str, dict[str, Any]] = {}
    slots: dict[str, list[str]] = defaultdict(list)
    for slot in engine.item_slots():
        name, kind = slot["name"], slot.get("kind")
        if kind == "jewel":
            if not slot.get("active"):
                continue
            label = "Jewel"
        elif not slot.get("active") or kind not in ("equipment", "flask", "charm"):
            continue
        elif "Socket" in name or "Swap" in name:
            continue
        else:
            label = name
        for entry in engine.item_bases(name):
            offered.setdefault(entry["name"], entry)
            if label not in slots[entry["name"]]:
                slots[entry["name"]].append(label)
    listings: dict[str, PobListing] = {}
    for base in bases:
        raw = f"Rarity: NORMAL\n{base['name']}\nBase Type Id: {base['id']}"
        try:
            item = engine.call("items.preview", raw=raw)["item"]
        except EngineCommandError as error:
            raise CraftRulesError(
                f"{base['id']}: PoB 2 미리보기 실패 {error}"
            ) from error
        listed = item.get("craftBase")
        if not listed or item.get("baseName") != base["name"]:
            raise CraftRulesError(
                f"{base['id']}: PoB 2가 제작 이름을 주지 않습니다 "
                f"{listed!r} {item.get('baseName')!r}"
            )
        entry = offered.get(listed)
        if entry is None:
            raise CraftRulesError(f"{base['id']}: craft.bases에 없는 이름 {listed}")
        listings[base["id"]] = PobListing(
            listed,
            list(entry["allowedRarities"]),
            entry.get("runeSockets") or 0,
            slots[listed],
        )
    return listings


# ---------------------------------------------------------------- DB 색인


def read_db_index(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise CraftRulesError(f"DB 색인이 없습니다(build_db_bundle 먼저): {path}")
    return json.loads(gzip.decompress(path.read_bytes()))


# ---------------------------------------------------------------- 조립


class Extraction:
    def __init__(
        self,
        pack: Mapping[str, Any],
        client: Mapping[str, Any],
        csd: Sequence[Mapping[str, Any]],
        db_index: Mapping[str, Any],
        listings: Mapping[str, PobListing],
        unlisted: Mapping[str, Sequence[str]],
        pob_bases: Mapping[str, Mapping[str, Any]],
        slot_map: Mapping[str, list[str]],
    ) -> None:
        self.pack = pack
        self.client = client
        self.templates = LineTemplates(csd)
        self.mods = ModCatalogue(client)
        self.warping_tags = {
            row["Stat"]: self.mods.tags[row["Tag"]]
            for row in table_rows(client, "Expedition2WarpingRuneStatToTag")
        }
        self.skills = GrantedSkills(client)
        self.items = localized_rows(client, "BaseItemTypes")
        self.item_ids = {r["Id"]: i for i, r in enumerate(self.items["en"])}
        self.classes = [r["Id"] for r in table_rows(client, "ItemClasses")]
        self.db_index = db_index
        self.listings = listings
        self.pob_bases = pob_bases
        self.slot_map = slot_map
        self.skipped: dict[str, list[str]] = defaultdict(list)
        self.skipped.update({k: list(v) for k, v in unlisted.items()})
        self.unlisted = {i for ids in unlisted.values() for i in ids}

    def names(self, i: int) -> dict[str, str | None]:
        return {
            "name": self.items["en"][i]["Name"],
            "nameKo": self.items["ko"][i]["Name"] or None,
            "nameJa": self.items["ja"][i]["Name"] or None,
        }

    # ---- 베이스

    def bases(self) -> list[dict[str, Any]]:
        db = {
            row["name"]: row for row in self.db_index["items"] if row["kind"] == "base"
        }
        out = []
        for base in self.pack["bases"]:
            listing = self.listings.get(base["id"])
            if listing is None:
                if base["id"] not in self.unlisted:
                    raise CraftRulesError(f"{base['id']}: PoB 2 제작 이름이 없습니다")
                continue
            row = db.get(listing.pob_name)
            if row is None:
                raise CraftRulesError(
                    f"{listing.pob_name}: DB 색인에 베이스가 없습니다"
                )
            out.append(self._base(base, listing, row))
        return out

    def _base(
        self, base: Mapping[str, Any], listing: PobListing, row: Mapping[str, Any]
    ) -> dict[str, Any]:
        family = base["family"]
        domain = {"Flask": "flask", "Charm": "charm", "Jewel": "jewel"}.get(
            family, "item"
        )
        rare = 2 if domain == "jewel" else 3
        allowed = [r for r in RARITIES if r in listing.allowed]
        change = self._affix_limit_change(base)
        sides = {}
        for side in ("prefix", "suffix"):
            # PoB 2 Item.lua: 기본 한도에 내재 변경을 더하고 0과 두 배 사이로 자른다.
            sides[side] = {
                r: max(0, min(per + change[side], per * 2))
                for r, per in (("MAGIC", 1), ("RARE", rare))
                if r in allowed
            }
        req = base["requirements"]
        tags, runtime_tags = runtime_base_tags(base["tags"])
        return {
            "id": base["id"],
            **self.names(self.item_ids[base["id"]]),
            "pobName": listing.pob_name,
            "itemClass": family,
            "domain": domain,
            "slotGroup": row["slotGroup"],
            "equipSlots": listing.slots,
            "augmentTypes": augment_types(self.pob_bases[base["id"]]),
            "tags": tags,
            "runtimeTags": runtime_tags,
            "allowedRarities": allowed,
            "maxPrefixes": sides["prefix"],
            "maxSuffixes": sides["suffix"],
            "reqLevel": req["level"],
            "reqStr": req["str"],
            "reqDex": req["dex"],
            "reqInt": req["int"],
            "maxQuality": 0 if family in _NO_QUALITY else _MAX_QUALITY,
            "maxSockets": listing.rune_sockets,
            "iconUrl": row["iconUrl"],
            "implicits": [
                self.mods.implicit(mod_id, self.templates)
                for mod_id in self._implicit_ids(base)
            ],
            **self.skills.for_base(base["id"], self._implicit_ids(base)),
        }

    def _implicit_ids(self, base: Mapping[str, Any]) -> list[str]:
        ids = list(base["implicitModIds"])
        if base["family"] == "Belt" and not any(
            self.mods.group(mod_id) == "CharmSlots" for mod_id in ids
        ):
            ids.append(_BELT_CHARM_SLOTS)
        # PoB 2 Export처럼 첫 줄의 설명 순서로 내재를 놓는다.
        return sorted(
            ids,
            key=lambda mod_id: self.templates.first_order(
                self.mods.stat_ranges(self.mods.row(mod_id))
            ),
        )

    # ---- 접사

    def _affix_limit_change(self, base: Mapping[str, Any]) -> dict[str, int]:
        change = {"prefix": 0, "suffix": 0}
        for mod_id in base["implicitModIds"]:
            for stat in self.mods.stat_ranges(self.mods.row(mod_id)):
                side = _AFFIX_LIMIT_STATS.get(stat["id"])
                if side is None:
                    continue
                if stat["min"] != stat["max"]:
                    raise CraftRulesError(f"{mod_id}: 접사 한도 변경이 굴림값입니다")
                change[side] += int(stat["min"])
        return change

    def affixes(
        self,
        bases: Sequence[Mapping[str, Any]],
        socketables: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """자연 생성 접사. 클라이언트 도메인이 맞는 베이스에서만 첫 일치 자격을 본다.

        Mods 표에서 바로 고른다. ggpk_mods_extract의 묶음은 클라이언트 태그만으로 거르므로
        제네시스·룬처럼 실행 중 태그로만 붙는 접사가 빠져 있다.
        도메인 2 접사는 붙는 베이스(플라스크·호신부)로 나눈다. 둘 다에 붙는 행은 Id가
        전역 유일하도록 호신부 쪽을 charm:<Id>로 복제하고 clientId에 원래 Id를 둔다.
        """
        pools = _spawn_pools(bases, socketables)
        out = []
        for i, row in enumerate(self.mods.rows["en"]):
            client_domain = row["Domain"]
            if row["GenerationType"] not in (_PREFIX, _SUFFIX):
                continue
            if client_domain == _COIN_DOMAIN:
                self.skipped["mods:coin"].append(row["Id"])
                continue
            if client_domain not in _BASE_DOMAINS:
                continue
            weights = [
                [self.mods.tags[t], w]
                for t, w in zip(
                    row["SpawnWeight_Tags"], row["SpawnWeight_Values"], strict=True
                )
            ]
            domains = sorted(
                domain
                for domain, variants in pools[client_domain].items()
                if any(spawn_weight(weights, tags) > 0 for tags in variants)
            )
            if not domains:
                self.skipped["mods:no-listed-base"].append(row["Id"])
                continue
            if client_domain != _FLASK_CHARM_DOMAIN:
                entry = self.mods.entry(
                    i, _DOMAINS[client_domain], self.templates, essence_only=False
                )
                positive = {tag for tag, weight in weights if weight > 0}
                if len(positive) == 1 and positive.issubset(self.warping_tags.values()):
                    entry["warpingTag"] = next(iter(positive))
                out.append(entry)
                continue
            for domain in domains:
                entry = self.mods.entry(i, domain, self.templates, essence_only=False)
                if len(domains) > 1:
                    entry["clientId"] = entry["id"]
                    if domain == "charm":
                        entry["id"] = f"charm:{entry['id']}"
                out.append(entry)
        return out

    # ---- 화폐

    def currencies(self, bases: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        descriptions = localized_rows(self.client, "CurrencyItems")
        desc = {row["BaseItemType"]: i for i, row in enumerate(descriptions["en"])}
        tiers = {
            row["LowerTierBaseItemType"]: row
            for row in table_rows(self.client, "TieredCurrency")
        }
        out = []
        for kind, metadata in _CURRENCIES.items():
            current = self.item_ids[metadata]
            min_level = 0
            for tier in _CURRENCY_TIERS:
                names = self.names(current)
                if tier != "normal" and not names["name"].startswith(
                    tier.title() + " "
                ):
                    raise CraftRulesError(
                        f"{names['name']}: {tier} 등급 이름이 아닙니다"
                    )
                row = desc.get(current)
                if row is None:
                    raise CraftRulesError(
                        f"{names['name']}: CurrencyItems 설명이 없습니다"
                    )
                key = kind if tier == "normal" else f"{tier}-{kind}"
                out.append(
                    {
                        "id": key,
                        "kind": kind,
                        "tier": tier,
                        "minModLevel": min_level,
                        **names,
                        "descEn": plain_text(descriptions["en"][row]["Description"]),
                        "descKo": plain_text(descriptions["ko"][row]["Description"]),
                        "descJa": plain_text(descriptions["ja"][row]["Description"]),
                        "economyName": names["name"],
                        "baseId": self.items["en"][current]["Id"],
                        "iconUrl": ICON_URL.format(key),
                    }
                )
                upper = tiers.get(current)
                if upper is None:
                    break
                current = upper["BaseItemType"]
                min_level = upper["MinimumModLevel"]
            else:
                raise CraftRulesError(f"{kind}: perfect보다 높은 등급이 있습니다")

        # 훼손 화폐(심연의 뼈). 실제 제작 베이스가 없는 경로석용 뼈(Map)는 건너뛴다.
        classes = self._client_class_families(bases)
        for ticket in table_rows(self.client, "AbyssBenchTicketTypes"):
            current = ticket["BaseItemType"]
            metadata = self.items["en"][current]["Id"]
            usable: set[str] = set()
            for class_index in ticket["UsableOnItemClasses"]:
                usable |= classes.get(self.classes[class_index], set())
            if not usable:
                self.skipped["currencies:no-listed-class"].append(metadata)
                continue
            names = self.names(current)
            row = desc.get(current)
            if row is None or not descriptions["en"][row]["Description"]:
                raise CraftRulesError(f"{names['name']}: CurrencyItems 설명이 없습니다")
            max_ilvl = int(ticket["MaximumItemLevel"] or 0)
            min_mod_level = int(ticket["MinimumModLevel"] or 0)
            tag_index = ticket["Tag"]
            if max_ilvl > 0:
                tier = "lesser"
            elif min_mod_level > 0:
                tier = "perfect"
            elif tag_index is not None:
                tier = "special"
            else:
                tier = "normal"
            key = slug(names["name"])
            out.append(
                {
                    "id": key,
                    "kind": "desecrate",
                    "tier": tier,
                    "minModLevel": min_mod_level,
                    "maxItemLevel": max_ilvl,
                    "usableItemClasses": sorted(usable),
                    "extraTags": [self.mods.tags[tag_index]]
                    if tag_index is not None
                    else [],
                    **names,
                    "descEn": plain_text(descriptions["en"][row]["Description"]),
                    "descKo": plain_text(descriptions["ko"][row]["Description"]),
                    "descJa": plain_text(descriptions["ja"][row]["Description"]),
                    "economyName": names["name"],
                    "baseId": metadata,
                    "iconUrl": ICON_URL.format(key),
                }
            )
        return out

    # ---- 에센스

    def essences(
        self, bases: Sequence[Mapping[str, Any]], mods: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        descriptions = localized_rows(self.client, "CurrencyItems")
        desc = {row["BaseItemType"]: i for i, row in enumerate(descriptions["en"])}
        classes = self._client_class_families(bases)
        categories = table_rows(self.client, "EssenceTargetItemCategories")
        known = {mod["id"]: mod for mod in mods}
        by_essence: dict[int, list[dict]] = defaultdict(list)
        for row in table_rows(self.client, "EssenceMods"):
            by_essence[row["Essence"]].append(row)
        out = []
        for e, essence in enumerate(table_rows(self.client, "Essences")):
            item = essence["BaseItemType"]
            metadata = self.items["en"][item]["Id"]
            match = _ESSENCE_ID.fullmatch(metadata.rsplit("/", 1)[-1])
            if not match:
                raise CraftRulesError(f"{metadata}: 에센스 Id 형식이 아닙니다")
            tier, kind = self._essence_tier(match, essence)
            row = desc.get(item)
            text = descriptions["en"][row]["Description"] if row is not None else ""
            expected = "Upgrades a" if kind == "magic_to_rare" else "Removes a random"
            if not text.startswith(expected):
                raise CraftRulesError(f"{metadata}: 설명이 {kind}와 다릅니다")
            names = self.names(item)
            guaranteed: dict[str, str] = {}
            outcomes: dict[str, list[dict[str, Any]]] = {}
            displays = {
                self.mods.rows["en"][rule["DisplayMod"]]["Id"]
                for rule in by_essence[e]
                if rule["DisplayMod"] is not None
            }
            if len(displays) > 1:
                raise CraftRulesError(
                    f"{metadata}: 표시 접사가 둘 이상입니다 {sorted(displays)}"
                )
            for rule in by_essence[e]:
                targets = self._category_families(
                    categories[rule["TargetItemCategory"]], classes
                )
                if rule["Mod"] is not None:
                    mod_id = self._essence_mod(rule["Mod"], known, mods)
                    for family in targets:
                        if guaranteed.setdefault(family, mod_id) != mod_id:
                            raise CraftRulesError(
                                f"{metadata}: {family} 보장 접사가 둘입니다"
                            )
                elif rule["OutcomeMods"]:
                    weights = rule["OutcomeModWeights"] or [None] * len(
                        rule["OutcomeMods"]
                    )
                    if len(weights) != len(rule["OutcomeMods"]):
                        raise CraftRulesError(
                            f"{metadata}: 결과 접사와 가중치 수가 다릅니다"
                        )
                    choices = [
                        {"mod": self._essence_mod(m, known, mods), "weight": w}
                        for m, w in zip(rule["OutcomeMods"], weights, strict=True)
                    ]
                    for family in targets:
                        if outcomes.setdefault(family, choices) != choices:
                            raise CraftRulesError(
                                f"{metadata}: {family} 결과 목록이 둘입니다"
                            )
                else:
                    raise CraftRulesError(f"{metadata}: 보장 접사가 없는 규칙입니다")
            if not guaranteed and not outcomes:
                self.skipped["essences:no-listed-class"].append(metadata)
                continue
            key = slug(names["name"])
            out.append(
                {
                    "id": key,
                    "tier": tier,
                    "kind": kind,
                    **names,
                    "categoryTag": self._category_tag(match),
                    "guaranteedModsByClass": dict(sorted(guaranteed.items())),
                    "outcomesByClass": dict(sorted(outcomes.items())),
                    # 결과가 여럿인 에센스에서 게임이 보여 주는 문구(EssenceMods.DisplayMod).
                    "display": (
                        self.mods.implicit(displays.pop(), self.templates)
                        if displays
                        else None
                    ),
                    "economyName": names["name"],
                    "baseId": metadata,
                    "iconUrl": ICON_URL.format(key),
                }
            )
        return out

    @staticmethod
    def _essence_tier(
        match: re.Match[str], essence: Mapping[str, Any]
    ) -> tuple[str, str]:
        if match["alloy"]:
            tier = "alloy"
        elif essence["Perfect"]:
            tier = "perfect"
        else:
            tier = (match["tier"] or "normal").casefold()
        kind = "magic_to_rare" if essence["Tier"] == 0 else "rare_replace_one"
        if (tier in ("lesser", "normal", "greater")) != (kind == "magic_to_rare"):
            raise CraftRulesError(f"{match[0]}: 등급과 Tier가 맞지 않습니다")
        return tier, kind

    @staticmethod
    def _category_tag(match: re.Match[str]) -> str:
        if match["alloy"]:
            return f"alloy-{match['alloy']}"
        return re.sub(r"(?<!^)(?=[A-Z])", "-", match["name"]).casefold()

    def _client_class_families(
        self, bases: Sequence[Mapping[str, Any]]
    ) -> dict[str, set[str]]:
        """클라이언트 ItemClasses Id → 규칙 팩 itemClass(PoB 종류). 실제 베이스에서 읽는다."""
        out: dict[str, set[str]] = defaultdict(set)
        for base in bases:
            row = self.items["en"][self.item_ids[base["id"]]]
            out[self.classes[row["ItemClass"]]].add(base["itemClass"])
        return out

    def _category_families(
        self, category: Mapping[str, Any], classes: Mapping[str, set[str]]
    ) -> list[str]:
        found: set[str] = set()
        for i in category["ItemClasses"]:
            found |= classes.get(self.classes[i], set())
        return sorted(found)

    def _essence_mod(
        self, row: int, known: dict[str, dict[str, Any]], mods: list[dict[str, Any]]
    ) -> str:
        mod_id = self.mods.rows["en"][row]["Id"]
        if mod_id not in known:
            domain = _DOMAINS.get(self.mods.rows["en"][row]["Domain"])
            if domain is None:
                raise CraftRulesError(
                    f"{mod_id}: 에센스 접사의 도메인을 알 수 없습니다"
                )
            entry = self.mods.entry(row, domain, self.templates, essence_only=True)
            known[mod_id] = entry
            mods.append(entry)
        return mod_id

    # ---- 징조

    def omens(
        self,
        currencies: Sequence[Mapping[str, Any]],
        essences: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        descriptions = localized_rows(self.client, "CurrencyItems")
        desc = {row["BaseItemType"]: i for i, row in enumerate(descriptions["en"])}
        by_kind: dict[str, list[str]] = defaultdict(list)
        for currency in currencies:
            by_kind[currency["kind"]].append(currency["id"])
        # 공식 설명("Weapon or Jewellery")에 맞춰 무기(턱뼈)·장신구(빗장뼈) 훼손 화폐만 추린다.
        by_kind["desecrate_weapon_jewellery"] = [
            currency["id"]
            for currency in currencies
            if currency["kind"] == "desecrate"
            and ({"Ring", "Bow"} & set(currency.get("usableItemClasses", ())))
        ]
        by_kind["essence"] = [
            e["id"] for e in essences if e["kind"] == "rare_replace_one"
        ]
        out = []
        for name, (effect, target) in _OMENS.items():
            metadata = _OMEN_PATH + name
            if metadata not in self.item_ids:
                raise CraftRulesError(f"{metadata}: 징조가 클라이언트에 없습니다")
            item = self.item_ids[metadata]
            row = desc.get(item)
            if row is None or not descriptions["en"][row]["Description"]:
                raise CraftRulesError(f"{metadata}: 징조 설명이 없습니다")
            names = self.names(item)
            key = slug(names["name"])
            out.append(
                {
                    "id": key,
                    "effect": effect,
                    **names,
                    "descEn": plain_text(descriptions["en"][row]["Description"]),
                    "descKo": plain_text(descriptions["ko"][row]["Description"]),
                    "descJa": plain_text(descriptions["ja"][row]["Description"]),
                    "appliesTo": by_kind[target],
                    "economyName": names["name"],
                    "baseId": metadata,
                    "iconUrl": ICON_URL.format(key),
                }
            )
        return out

    # ---- 룬·영혼 핵

    def socketables(self) -> list[dict[str, Any]]:
        stats = self.mods.stats
        categories = [
            r["Id"] for r in table_rows(self.client, "SoulCoreStatCategories")
        ]
        types = [r["Id"] for r in table_rows(self.client, "SoulCoreTypes")]
        limits = localized_rows(self.client, "SoulCoreLimits")
        icons = {row["name"]: row["iconUrl"] for row in self.db_index["socketables"]}
        by_core: dict[int, list[dict]] = defaultdict(list)
        for row in table_rows(self.client, "SoulCoreStats"):
            by_core[row["SoulCore"]].append(row)
        out = []
        seen: set[str] = set()
        for c, core in enumerate(table_rows(self.client, "SoulCores")):
            names = self.names(core["BaseItemType"])
            key = slug(names["name"])
            if key in seen:
                raise CraftRulesError(f"{key}: 같은 이름의 룬이 둘입니다")
            seen.add(key)
            kind = _SOCKETABLE_KINDS.get(types[core["Type"]])
            if kind is None:
                raise CraftRulesError(
                    f"{names['name']}: 모르는 룬 종류 {types[core['Type']]}"
                )
            icon = icons.get(pob_display_name(names["name"]))
            if icon is None:
                raise CraftRulesError(
                    f"{names['name']}: DB 색인에 룬 아이콘이 없습니다"
                )
            by_slot: dict[str, dict[str, Any]] = {}
            for row in by_core[c]:
                category = categories[row["StatCategory"]]
                keys = self.slot_map.get(category, [category.casefold()])
                plain = self._fixed_lines(
                    names["name"], [stats[s] for s in row["Stats"]], row["StatsValues"]
                )
                bonded = self._fixed_lines(
                    names["name"],
                    [stats[s] for s in row["BondedStats"]],
                    row["BondedStatsValues"],
                )
                for slot_key in keys:
                    bundle = by_slot.setdefault(
                        slot_key,
                        {**{c: [] for c in LANGS}, "bonded": {c: [] for c in LANGS}},
                    )
                    # 제작 자격은 번역된 효과 문구가 아닌 일반 홈 스탯에서 읽는다.
                    for index, value in zip(
                        row["Stats"], row["StatsValues"], strict=True
                    ):
                        if index in self.warping_tags and value:
                            bundle.setdefault("addsTags", []).append(
                                self.warping_tags[index]
                            )
                        if stats[index] == _MAX_SUFFIXES_STAT:
                            bundle["maxSuffixesDelta"] = value
                        if stats[index] == "local_maximum_mods_allowed_+":
                            bundle["maxModsDelta"] = value
                    for code in LANGS:
                        bundle[code].extend(plain[code])
                        bundle["bonded"][code].extend(bonded[code])
            for bundle in by_slot.values():
                if not any(bundle["bonded"].values()):
                    del bundle["bonded"]
            limit = None
            if core["Limit"] is not None:
                i = core["Limit"]
                count = limits["en"][i]["Limit"]
                limit = {"id": limits["en"][i]["Id"], "count": count}
                for code in LANGS:
                    text = plain_text(limits[code][i]["Text"] or "")
                    limit[code] = text.replace("{0}", str(count)) or None
            out.append(
                {
                    "id": key,
                    "kind": kind,
                    **names,
                    "baseId": self.items["en"][core["BaseItemType"]]["Id"],
                    "reqLevel": core["RequiredLevel"],
                    "limit": limit,
                    "isSocketBound": bool(core["IsSocketBound"]),
                    # PoB 2 canSocketInChakraSlots와 같은 열.
                    "canSocketInMartialArtistSlots": bool(
                        core["CanSocketInMartialArtistSlots"]
                    ),
                    "canSocketInUniqueItems": bool(core["CanSocketInUniqueItems"]),
                    "canSocketInJewellery": bool(core["CanSocketInJewellery"]),
                    "canSocketInCorruptedSanctified": bool(
                        core["CanSocketInCorruptedSanctified"]
                    ),
                    "statsBySlot": by_slot,
                    "economyName": names["name"],
                    "iconUrl": icon,
                }
            )
        return out

    def _fixed_lines(
        self, owner: str, stat_ids: Sequence[str], values: Sequence[int]
    ) -> dict[str, list[str]]:
        if len(stat_ids) != len(values):
            raise CraftRulesError(f"{owner}: 룬 스탯과 값 수가 다릅니다")
        stats = [{"id": s, "min": v, "max": v} for s, v in zip(stat_ids, values)]
        lines = self.templates.lines(owner, stats) if stats else []
        if any(line["ranges"] for line in lines):
            raise CraftRulesError(f"{owner}: 룬 효과에 굴림 범위가 있습니다")
        return {code: [line[code] for line in lines] for code in LANGS}


# ---------------------------------------------------------------- 아이콘


def export_icons(
    client: ClientRuntime, rows: Sequence[Mapping[str, Any]], directory: Path
) -> list[str]:
    """화폐·징조·에센스의 GGPK DDS를 /craft/poe2/icons/<id>.webp로 쓴다."""
    ids = [row["id"] for row in rows]
    clashes = sorted({i for i in ids if ids.count(i) > 1})
    if clashes:
        raise CraftRulesError(f"아이콘 파일 이름이 겹칩니다: {clashes}")
    for row in rows:
        if row["iconUrl"] != ICON_URL.format(row["id"]):
            raise CraftRulesError(f"{row['id']}: iconUrl이 아이콘 파일과 다릅니다")
    targets = [
        {
            "map": "bases",
            "category": "items",
            "id": row["id"],
            "key": row["id"],
            "label": row["name"],
            "baseIds": [row["baseId"]],
            "effectIds": [],
            "names": [row["name"]],
            "ordinal": 0,
        }
        for row in rows
    ]
    with TemporaryDirectory(prefix="pob-craft-icons-") as tmp:
        stage = Path(tmp)
        extraction = extract_raw(
            "poe2", client.archive, client.runtime_dir, targets, stage
        )
        records = {r["id"]: r for r in extraction["records"]}
        missing = [t["id"] for t in targets if "digest" not in records.get(t["id"], {})]
        if missing:
            raise CraftRulesError(f"클라이언트 아이콘이 없습니다: {missing}")
        directory.mkdir(parents=True, exist_ok=True)
        written = []
        for target in targets:
            data = _encode_webp(stage, records[target["id"]]["digest"])
            path = directory / f"{target['id']}.webp"
            if not path.is_file() or path.read_bytes() != data:
                ggpk_runtime.atomic_write(path, data)
            written.append(path.name)
    return written


# ---------------------------------------------------------------- 검증·쓰기


_TEMPLATE_SLOT = re.compile(r"\{(\d+)\}")


def validate(rules: Mapping[str, Any]) -> None:
    """계약의 필수 필드와 표시 줄 자리 표시자를 확인한다. 실패하면 쓰지 않는다."""
    if (
        rules.get("schemaVersion") != 1
        or rules.get("game") != "poe2"
        or rules.get("weightModel") != "binary_equal"
    ):
        raise CraftRulesError("규칙 팩 머리말이 계약과 다릅니다")
    mod_ids = {mod["id"] for mod in rules["mods"]}
    if len(mod_ids) != len(rules["mods"]):
        raise CraftRulesError("접사 Id가 중복됩니다")
    for mod in rules["mods"]:
        if not mod["lines"]:
            raise CraftRulesError(f"{mod['id']}: 표시 줄이 없습니다")
        _check_lines(mod["id"], mod["lines"])
    for base in rules["bases"]:
        for implicit in base["implicits"]:
            _check_lines(base["id"], implicit["lines"])
    for essence in rules["essences"]:
        used = list(essence["guaranteedModsByClass"].values()) + [
            c["mod"] for choices in essence["outcomesByClass"].values() for c in choices
        ]
        if missing := [m for m in used if m not in mod_ids]:
            raise CraftRulesError(f"{essence['id']}: mods에 없는 접사 {missing}")
    for section in ("currencies", "omens", "essences", "socketables"):
        ids = [row["id"] for row in rules[section]]
        if len(set(ids)) != len(ids):
            raise CraftRulesError(f"{section}: Id가 중복됩니다")


def _check_lines(owner: str, lines: Sequence[Mapping[str, Any]]) -> None:
    for line in lines:
        size = len(line["ranges"])
        if not (len(line["decimals"]) == len(line["rolls"]) == size):
            raise CraftRulesError(f"{owner}: ranges·decimals·rolls 길이가 다릅니다")
        if (PASSIVE_TOKEN in line["en"]) != (line.get("choice") == "passive"):
            raise CraftRulesError(f"{owner}: 패시브 자리 표지가 맞지 않습니다")
        for code in LANGS:
            text = line[code].replace(PASSIVE_TOKEN, "")
            slots = sorted(int(m) for m in _TEMPLATE_SLOT.findall(text))
            if (
                slots != list(range(size))
                or re.search(r"[\[\]]", text)
                or re.search(r"[{}]", _TEMPLATE_SLOT.sub("", text))
            ):
                raise CraftRulesError(f"{owner}: {code} 줄 틀이 잘못됐습니다 {text!r}")


def build_rules(
    client: ClientRuntime, db_index_path: Path = DEFAULT_DB_INDEX
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    pack = read_mods_pack(client)
    tables = read_tables(client)
    soul_stats = {
        s
        for row in table_rows(tables, "SoulCoreStats")
        for s in row["Stats"] + row["BondedStats"]
    }
    stat_ids = [r["Id"] for r in table_rows(tables, "Stats")]
    wanted = {stat_ids[s] for s in soul_stats}
    for row in table_rows(tables, "Mods"):
        if (
            row["Domain"] in (*_DOMAINS, _FLASK_CHARM_DOMAIN)
            or row["GenerationType"] == 3
        ):
            wanted |= {
                stat_ids[row[slot]] for slot in _STAT_SLOTS if row[slot] is not None
            }
    mods_table = {r["Id"]: r for r in table_rows(tables, "Mods")}
    for base in pack["bases"]:
        for mod_id in base["implicitModIds"]:
            row = mods_table[mod_id]
            wanted |= {
                stat_ids[row[slot]] for slot in _STAT_SLOTS if row[slot] is not None
            }
    csd = read_descriptions(client, wanted)
    pob_bases = pob2_bases()
    listings, unlisted = pob_listings(pack["bases"], pob_bases)
    extraction = Extraction(
        pack,
        tables,
        csd,
        read_db_index(db_index_path),
        listings,
        unlisted,
        pob_bases,
        soulcore_slot_map(),
    )
    bases = extraction.bases()
    socketables = extraction.socketables()
    mods = extraction.affixes(bases, socketables)
    currencies = extraction.currencies(bases)
    essences = extraction.essences(bases, mods)
    omens = extraction.omens(currencies, essences)
    assign_tiers(mods)
    rules = {
        "schemaVersion": 1,
        "game": "poe2",
        "clientVersion": CLIENT_VERSION,
        "weightModel": "binary_equal",
        "bases": bases,
        "mods": mods,
        "currencies": currencies,
        "omens": omens,
        "essences": essences,
        "socketables": socketables,
    }
    validate(rules)
    skipped = dict(extraction.skipped)
    # 설명이 없어 줄을 만들지 않은 스탯(게임에서도 보이지 않는다). 보고용.
    skipped["stats:no-description"] = sorted(extraction.templates.undescribed)
    return rules, skipped


def write_rules(rules: Mapping[str, Any], out: Path) -> bytes:
    raw = json.dumps(rules, ensure_ascii=False, separators=(",", ":")).encode()
    data = gzip.compress(raw, compresslevel=9, mtime=0)
    ggpk_runtime.atomic_write(out, data)
    return data


def _resolve_archive(archive_arg: str | None, cdn_arg: str | None) -> Path | str:
    """CLI 인자(--archive, --cdn)에서 로컬 아카이브 경로 또는 PoE 2 CDN 주소를 고른다."""
    if archive_arg is not None and cdn_arg is not None:
        raise ggpk_runtime.GgpkRuntimeError(
            "--archive와 --cdn은 함께 지정할 수 없습니다"
        )
    if cdn_arg is not None:
        return (
            ggpk_runtime.validate_cdn_url("poe2", cdn_arg)
            if cdn_arg
            else ggpk_runtime.resolve_live_cdn("poe2")
        )
    if archive_arg is not None and archive_arg.startswith("https://"):
        return ggpk_runtime.validate_cdn_url("poe2", archive_arg)
    archive = ggpk_runtime.discover_client_archive(
        "poe2", Path(archive_arg) if archive_arg is not None else None
    )
    if archive is None:
        raise ggpk_runtime.GgpkRuntimeError(
            "PoE 2 클라이언트 아카이브를 찾지 못했습니다"
        )
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive")
    parser.add_argument(
        "--cdn",
        nargs="?",
        const="",
        default=None,
        help="로컬 GGPK 대신 PoE 2 CDN에서 추출한다(주소 생략 시 최신 라이브 CDN 조회).",
    )
    parser.add_argument(
        "--runtime-dir", type=Path, default=ggpk_runtime.DEFAULT_RUNTIME_DIR
    )
    parser.add_argument("--schema", type=Path)
    parser.add_argument("--db-index", type=Path, default=DEFAULT_DB_INDEX)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--icons-dir", type=Path, default=DEFAULT_ICONS)
    args = parser.parse_args()
    try:
        archive = _resolve_archive(args.archive, args.cdn)
        client = ClientRuntime(archive, args.runtime_dir, args.schema)
        rules, skipped = build_rules(client, args.db_index)
        icons = export_icons(
            client,
            [*rules["currencies"], *rules["omens"], *rules["essences"]],
            args.icons_dir,
        )
        write_rules(rules, args.out)
    except (
        ggpk_runtime.GgpkRuntimeError,
        subprocess.CalledProcessError,
        OSError,
        CraftRulesError,
    ) as error:
        parser.exit(1, f"{error}\n")
    for section in ("bases", "mods", "currencies", "omens", "essences", "socketables"):
        print(f"{section}: {len(rules[section])}")
    print(f"icons: {len(icons)}")
    for reason, ids in sorted(skipped.items()):
        print(f"skipped {reason}: {len(ids)} (e.g. {ids[:3]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
