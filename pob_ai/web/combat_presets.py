"""Web workspace presets for the active PoB combat configuration."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import honest_combat_config

CONFIG_PRESETS = (
    {
        "id": "honest",
        "labelKo": "정직한 전투",
        "labelEn": "Honest Combat",
        "descriptionKo": "피격 상태를 적용하고 막기 회복으로 인한 유효 체력 증가를 제외합니다.",
        "descriptionEn": "Models recent hits and excludes recovery on block from EHP.",
    },
    {
        "id": "pinnacle",
        "labelKo": "피나클 보스",
        "labelEn": "Pinnacle Boss",
        "descriptionKo": "정직한 전투 기준으로 피나클 보스의 기본 레벨과 공격을 적용합니다.",
        "descriptionEn": "Applies honest combat with the default pinnacle boss level and damage.",
    },
    {
        "id": "mapping",
        "labelKo": "일반 매핑",
        "labelEn": "Mapping",
        "descriptionKo": "일반 적을 대상으로 보스 스킬과 강제 적 레벨 설정을 초기화합니다.",
        "descriptionEn": "Uses a normal enemy and clears boss skills and enemy level overrides.",
    },
    {
        "id": "boss",
        "labelKo": "일반 보스",
        "labelEn": "Standard Boss",
        "descriptionKo": "일반 보스를 대상으로 삼고 적 레벨과 보스 스킬을 자동값으로 돌립니다.",
        "descriptionEn": "Uses a standard boss with its default level and boss skill.",
    },
    {
        "id": "uber",
        "labelKo": "우버 피나클 보스",
        "labelEn": "Uber Pinnacle Boss",
        "descriptionKo": "우버 피나클 보스를 대상으로 삼고 적 레벨과 보스 스킬을 자동값으로 돌립니다.",
        "descriptionEn": "Uses an Uber Pinnacle boss with its default level and boss skill.",
    },
    {
        "id": "reset_combat",
        "labelKo": "전투 설정만 초기화",
        "labelEn": "Reset Combat",
        "descriptionKo": "현재 세트의 전투 설정을 초기화합니다. 퀘스트 보상, 저항 페널티, 도적, 판테온, 커스텀 모드는 유지합니다.",
        "descriptionEn": "Resets combat settings in the current set and keeps quest rewards, resistance penalties, bandit, Pantheon and custom modifiers.",
    },
    {
        "id": "reset",
        "labelKo": "기본값으로 초기화",
        "labelEn": "Restore Defaults",
        "descriptionKo": "변경한 전투 설정을 PoB 기본값으로 되돌립니다.",
        "descriptionEn": "Restores changed combat options to their PoB defaults.",
    },
)

_ENEMY_SCENARIO_DEFAULTS = {
    "enemyLevel": None,
    "presetBossSkills": None,
    "enemyDamageRollRange": None,
    "conditionEnemyRareOrUnique": None,
}
_TARGET_TIERS = {
    "mapping": "None",
    "boss": "Boss",
    "pinnacle": "Pinnacle",
    "uber": "Uber",
}
_PROGRESSION = {"bandit", "pantheonMajorGod", "pantheonMinorGod", "resistancePenalty"}


def combat_preset(engine: Engine, preset: str) -> dict[str, Any]:
    """Resolve a preset to the active engine's config option patch."""
    if preset == "honest":
        return honest_combat_config(engine.game)
    if preset in _TARGET_TIERS:
        return {
            **(honest_combat_config(engine.game) if preset == "pinnacle" else {}),
            **_ENEMY_SCENARIO_DEFAULTS,
            "enemyIsBoss": _TARGET_TIERS[preset],
        }
    if preset == "reset_combat":
        changed = engine.get_config()["changed"]
        return {
            row["var"]: None
            for row in engine.config_options()
            if row["var"] in changed
            and row["var"] not in _PROGRESSION
            and row["section"] not in ("Quest Rewards", "Custom Modifiers")
        }
    if preset == "reset":
        return dict.fromkeys(engine.get_config()["changed"])
    raise ValueError(f"Unknown combat preset: {preset!r}")
