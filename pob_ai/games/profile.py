"""PoE1과 PoE2 사이의 게임 규칙 경계를 정의하는 불변 GameProfile 계층."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Mapping

GameId = Literal["poe1", "poe2"]
GameSelection = Literal["auto", "poe1", "poe2"]


@dataclass(frozen=True)
class GameProfile:
    """한 게임(PoE1 또는 PoE2)의 슬롯·자원·제약·검증 기준을 묶어 표현한다."""

    game: GameId
    # 기본 장비 슬롯 (양 게임 공통 착용 부위)
    equipment_slots: tuple[str, ...]
    # 플라스크 및 참(Charm) 슬롯
    flask_slots: tuple[str, ...]
    charm_slots: tuple[str, ...]
    # PoE1 3.30 위커맨 비세라 등 게임별 추가 특수 장비 슬롯
    extra_equipment_slots: tuple[str, ...]
    # 게임 메커니즘 지원 플래그
    has_clusters: bool
    has_mageblood: bool
    has_tinctures: bool
    has_bloodline: bool
    has_viscera: bool
    has_companion: bool
    has_spirit: bool
    has_runes: bool
    has_weapon_set_passives: bool
    has_spell_suppression: bool
    # 스킬·보조 젬 제약 (PoE2 0.3+/0.5 원본 규칙: 동일 그룹 gemFamily 배타 + Lineage만 전역 MaxLineageCount 제한)
    equipment_links_skills: bool
    max_supports: int
    unique_support_family_per_group: bool
    lineage_global_limit: bool
    # 저항 기대치 및 정직한 보스전 기본 Config
    elemental_resistance_cap: int
    honest_combat_config: Mapping[str, Any]
    # PoB 경고 중 해당 게임에서 무시하거나 별도 해석할 보조 식별자
    poe1_only_limit_flags: frozenset[str]


# PoE1 (3.30 Covens) 기준 프로파일 — 기존 동작과 100% 동일한 값 유지
POE1_PROFILE = GameProfile(
    game="poe1",
    equipment_slots=(
        "Weapon 1",
        "Weapon 2",
        "Helmet",
        "Body Armour",
        "Gloves",
        "Boots",
        "Amulet",
        "Ring 1",
        "Ring 2",
        "Belt",
    ),
    flask_slots=("Flask 1", "Flask 2", "Flask 3", "Flask 4", "Flask 5"),
    charm_slots=(),
    extra_equipment_slots=("Head", "Body", "Arm", "Leg"),
    has_clusters=True,
    has_mageblood=True,
    has_tinctures=True,
    has_bloodline=True,
    has_viscera=True,
    has_companion=True,
    has_spirit=False,
    has_runes=False,
    has_weapon_set_passives=False,
    has_spell_suppression=True,
    equipment_links_skills=True,
    max_supports=5,
    unique_support_family_per_group=False,
    lineage_global_limit=False,
    elemental_resistance_cap=75,
    honest_combat_config={
        "DisableEHPGainOnBlock": True,
        "conditionBeenHitRecently": True,
        "conditionBeenHitByAttackRecently": True,
    },
    poe1_only_limit_flags=frozenset({"EVBypass"}),
)


# PoE2 (0.5 기준) 프로파일 — 2플라스크·3참·스피릿·룬·동일 그룹 gemFamily 배타·Lineage 전역 상한
POE2_PROFILE = GameProfile(
    game="poe2",
    equipment_slots=(
        "Weapon 1",
        "Weapon 2",
        "Helmet",
        "Body Armour",
        "Gloves",
        "Boots",
        "Amulet",
        "Ring 1",
        "Ring 2",
        "Belt",
    ),
    flask_slots=("Flask 1", "Flask 2"),
    charm_slots=("Charm 1", "Charm 2", "Charm 3"),
    extra_equipment_slots=(),
    has_clusters=False,
    has_mageblood=False,
    has_tinctures=False,
    has_bloodline=False,
    has_viscera=False,
    has_companion=False,
    has_spirit=True,
    has_runes=True,
    has_weapon_set_passives=True,
    has_spell_suppression=False,
    equipment_links_skills=False,
    max_supports=5,
    unique_support_family_per_group=True,
    lineage_global_limit=True,
    elemental_resistance_cap=75,
    honest_combat_config={
        "DisableEHPGainOnBlock": True,
        "conditionBeenHitRecently": True,
        "conditionBeenHitByAttackRecently": True,
    },
    poe1_only_limit_flags=frozenset(),
)

PROFILES: Mapping[GameId, GameProfile] = {
    "poe1": POE1_PROFILE,
    "poe2": POE2_PROFILE,
}


def get_profile(game: GameId) -> GameProfile:
    """게임 식별자에 대응하는 불변 GameProfile을 반환한다."""
    try:
        return PROFILES[game]
    except KeyError as exc:
        raise ValueError(f"지원하지 않는 게임 식별자입니다: {game!r}") from exc


def detect_game_from_info(info: Mapping[str, Any]) -> GameId:
    """엔진의 `engine.info` 응답에서 PoE1/PoE2를 판별한다."""
    explicit = info.get("game")
    if explicit in ("poe1", "poe2"):
        return explicit
    live = str(info.get("liveTargetVersion") or "")
    if live.startswith("0_"):
        return "poe2"
    return "poe1"


def detect_game_from_checkout(repo_root: Path) -> GameId:
    """체크아웃 디렉터리의 manifest.xml 또는 GameVersions.lua에서 게임을 판별한다."""
    root = Path(repo_root)
    manifest = root / "manifest.xml"
    if manifest.is_file():
        head = manifest.read_text(encoding="utf-8", errors="ignore")[:1024]
        if "PathOfBuilding-PoE2" in head:
            return "poe2"
    versions = root / "src" / "GameVersions.lua"
    if versions.is_file():
        text = versions.read_text(encoding="utf-8", errors="ignore")
        if 'liveTargetVersion = "0_' in text:
            return "poe2"
    return "poe1"
