"""Current-build evidence for Sin's keyword explanations."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pob_ai.engine import Engine


@dataclass(frozen=True)
class _Metric:
    key: str
    ko: str
    en: str
    unit: str = ""

    def describe(self, values: Mapping[str, Any], korean: bool) -> str | None:
        value = _number(values.get(self.key))
        if value is None:
            return None
        unit = (
            {"/s": "/초", "s": "초", "×": "배"}.get(self.unit, self.unit)
            if korean
            else (" m" if self.unit == "m" else self.unit)
        )
        return f"{self.ko if korean else self.en} {value}{unit}"


def _number(value: Any) -> str | None:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
    ):
        return None
    if 0 < abs(value) < 0.01:
        return f"{value:.3g}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


_RECHARGE = (
    _Metric("EnergyShieldRecharge", "초당 재충전", "Recharge rate", "/s"),
    _Metric("EnergyShieldRechargeDelay", "재충전 시작까지", "Recharge delay", "s"),
)
_BLOCK = (
    _Metric("BlockChance", "공격 막기 확률", "Attack block chance", "%"),
    _Metric("SpellBlockChance", "주문 막기 확률", "Spell block chance", "%"),
)
_CRITICAL = (
    _Metric("CritChance", "치명타 확률", "Critical hit chance", "%"),
    _Metric("CritMultiplier", "치명타 피해 배율", "Critical damage multiplier", "×"),
)
_LEECH = (
    _Metric("LifeLeechRate", "생명력 흡수", "Life leech", "/s"),
    _Metric("ManaLeechRate", "마나 흡수", "Mana leech", "/s"),
    _Metric("EnergyShieldLeechRate", "에너지 보호막 흡수", "Energy Shield leech", "/s"),
)
_CHILL = (
    _Metric(
        "CurrentChill",
        "적에게 적용된 냉각 효과",
        "Chill effect applied to the enemy",
        "%",
    ),
    _Metric(
        "ChillSourceEffect",
        "선택 스킬의 비명중 냉각 효과",
        "Selected skill non-hit chill effect",
        "%",
    ),
)
_METRICS = {
    "Armour": (
        _Metric("Armour", "방어도", "Armour"),
        _Metric(
            "PhysicalDamageReduction",
            "예상 물리 피해 감소",
            "Estimated physical damage reduction",
            "%",
        ),
    ),
    "Evasion": (
        _Metric("Evasion", "회피", "Evasion"),
        _Metric("EvadeChance", "예상 회피 확률", "Estimated evasion chance", "%"),
    ),
    "EnergyShield": (
        _Metric("EnergyShield", "에너지 보호막", "Energy Shield"),
        *_RECHARGE,
    ),
    "Block": _BLOCK,
    "ChanceToBlock": _BLOCK,
    "Accuracy": (
        _Metric("Accuracy", "정확도", "Accuracy rating"),
        _Metric("MainHand.Accuracy", "주 무기 정확도", "Main hand accuracy"),
        _Metric("OffHand.Accuracy", "보조 무기 정확도", "Off hand accuracy"),
        _Metric("HitChance", "공격 명중 확률", "Attack hit chance", "%"),
    ),
    "StunThreshold": (
        _Metric("StunThreshold", "플레이어 기절 한계치", "Player stun threshold"),
    ),
    "Rage": (
        _Metric("Rage", "적용 중인 격노", "Rage applied"),
        _Metric("MaximumRage", "최대 격노", "Maximum rage"),
    ),
    "Leech": _LEECH,
    "LifeLeech": (_LEECH[0],),
    "ManaLeech": (_LEECH[1],),
    "EnergyShieldLeech": (_LEECH[2],),
    "Recoup": (
        _Metric("LifeRecoup", "생명력 회생", "Life recoup", "%"),
        _Metric("ManaRecoup", "마나 회생", "Mana recoup", "%"),
        _Metric(
            "EnergyShieldRecoup", "에너지 보호막 회생", "Energy Shield recoup", "%"
        ),
    ),
    "ESRecharge": _RECHARGE,
    "ESRechargeRate": (_RECHARGE[0],),
    "FasterESRechargeStart": (_RECHARGE[1],),
}
_POE2 = {
    "Deflect": (
        _Metric("DeflectionRating", "튕겨내기 평점", "Deflection rating"),
        _Metric("DeflectChance", "튕겨내기 확률", "Deflect chance", "%"),
    ),
    "Surrounded": (
        _Metric("SurroundedMinimum", "필요한 적 수", "Enemies required"),
        _Metric("SurroundedRadiusMetres", "포위 반경", "Surrounded radius", "m"),
    ),
    "Presence": (_Metric("PresenceRadiusMetres", "접근 반경", "Presence radius", "m"),),
    "Spirit": (
        _Metric("Spirit", "전체 정신력", "Total Spirit"),
        _Metric("SpiritUnreserved", "점유되지 않은 정신력", "Unreserved Spirit"),
    ),
    "AilmentThreshold": (
        _Metric(
            "AilmentThreshold",
            "플레이어 원소 상태 이상 한계치",
            "Player elemental ailment threshold",
        ),
    ),
    "Critical": _CRITICAL,
    "CriticalDamageBonus": (_CRITICAL[1],),
    "Chill": (
        *_CHILL,
        _Metric(
            "ChillChanceOnHit",
            "선택 스킬의 일반 명중 시 냉각 확률",
            "Selected skill chance to chill on a non-critical hit",
            "%",
        ),
    ),
    "Freeze": (
        _Metric(
            "FreezeBuildupAvg",
            "선택 스킬의 명중당 평균 동결 축적",
            "Selected skill average freeze buildup per hit",
            "%",
        ),
    ),
    "Frozen": (),
    "OvercappedBlock": (
        _Metric(
            "BlockChanceOverCap",
            "공격 막기 확률 상한 초과분",
            "Attack block chance over cap",
            "%",
        ),
        _Metric(
            "SpellBlockChanceOverCap",
            "주문 막기 확률 상한 초과분",
            "Spell block chance over cap",
            "%",
        ),
    ),
}
_FORTIFICATION = (
    _Metric(
        "FortificationStacks",
        "적용 중인 방어 상승 중첩",
        "Fortification stacks applied",
    ),
    _Metric(
        "MaximumFortification", "최대 방어 상승 중첩", "Maximum fortification stacks"
    ),
)
_POE1 = {
    "CriticalStrike": _CRITICAL,
    "SpellSuppression": (
        _Metric(
            "EffectiveSpellSuppressionChance",
            "유효 주문 피해 억제 확률",
            "Effective spell suppression chance",
            "%",
        ),
    ),
    "Fortify": _FORTIFICATION,
    "Fortification": _FORTIFICATION,
}
_AILMENTS = {
    "Shock": (
        _Metric(
            "CurrentShock",
            "적에게 적용된 감전 효과",
            "Shock effect applied to the enemy",
            "%",
        ),
        _Metric(
            "ShockStackCount",
            "적에게 적용된 감전 중첩",
            "Shock stacks applied to the enemy",
        ),
        _Metric(
            "ShockChance",
            "선택 스킬의 감전 확률",
            "Selected skill chance to shock",
            "%",
        ),
    ),
    "Chill": _CHILL,
}
_CONFIG_IDS = frozenset(
    {
        "Surrounded",
        "Presence",
        "Shock",
        "Chill",
        "Frozen",
        "Rage",
        "Fortify",
        "Fortification",
    }
)
_FORTIFICATION_IDS = frozenset({"Fortify", "Fortification"})
_SKILL_STATS = frozenset(
    {
        "CritChance",
        "CritMultiplier",
        "ShockChance",
        "ChillChanceOnHit",
        "ChillSourceEffect",
        "FreezeBuildupAvg",
    }
)
_AILMENT_INPUTS = {
    "Shock": (
        "conditionEnemyShocked",
        "conditionShockEffect",
        ("conditionEnemyOnShockedGround",),
    ),
    "Chill": (
        "conditionEnemyChilled",
        "conditionEnemyChilledEffect",
        ("conditionEnemyChilledByYourHits", "conditionEnemyOnChilledGround"),
    ),
}


def _ailment_assumption(keyword: str, config: Mapping[str, Any], korean: bool) -> str:
    checkbox, setting, other_sources = _AILMENT_INPUTS[keyword]
    term = {"Shock": "감전", "Chill": "냉각"}[keyword] if korean else keyword.lower()
    if config.get(checkbox) is True:
        effect = _number(config.get(setting))
        if effect is not None:
            return (
                f"전투 설정에서 가정한 {term} 효과 {effect}%"
                if korean
                else f"{keyword} magnitude entered in Config {effect}%"
            )
        return (
            f"전투 설정에서 적 {term}을 가정함"
            if korean
            else f"Config assumes the enemy is affected by {term}"
        )
    if any(config.get(option) is True for option in other_sources):
        return (
            f"전투 설정에 {term} 발생 조건이 선택됨"
            if korean
            else f"A {term} source is selected in Config"
        )
    return (
        f"전투 설정에서 적 {term} 직접 지정 꺼짐"
        if korean
        else f"Enemy {term} checkbox off in Config"
    )


def _range_details(
    keyword: str, values: Mapping[str, Any], config: Mapping[str, Any], korean: bool
) -> list[str]:
    distance = values.get("base:Multiplier:enemyDistance")
    details = []
    if isinstance(distance, (int, float)) and math.isfinite(distance):
        metres = _number(max(distance, 0) / 10)
        details.append(
            f"설정된 대상 거리 {metres}m"
            if korean
            else f"Configured target distance {metres} m"
        )
    if keyword == "Presence":
        if values.get("condition:EnemyInPresence") is True:
            details.append(
                "PoB에서 대상이 접근 범위 안에 있음"
                if korean
                else "PoB places the target within Presence"
            )
        elif values.get("condition:EnemyInPresence") is False:
            details.append(
                "PoB에서 대상이 접근 범위 밖에 있음"
                if korean
                else "PoB places the target outside Presence"
            )
    elif values.get("condition:Surrounded") is True:
        if config.get("conditionSurrounded") is True:
            details.append(
                "수동 포위 설정 적용 중"
                if korean
                else "Surrounded applied with the manual setting enabled"
            )
        else:
            details.append(
                "PoB에서 포위 자동 적용 중"
                if korean
                else "PoB applies Surrounded automatically"
            )
    elif values.get("condition:Surrounded") is False:
        details.append(
            "현재 PoB에서 포위 미적용"
            if korean
            else "PoB currently leaves Surrounded inactive"
        )
    return details


def mechanic_build_context(
    engine: Engine, keyword_ids: list[str], lang: str
) -> dict[str, tuple[str, str | None]]:
    """Describe available native measurements for the requested mechanics without changing the build."""
    schemas = _METRICS | _AILMENTS | (_POE2 if engine.game == "poe2" else _POE1)
    requested = [
        keyword for keyword in dict.fromkeys(keyword_ids) if keyword in schemas
    ]
    if not requested:
        return {}

    keys = {metric.key for keyword in requested for metric in schemas[keyword]}
    inputs = ["flag:Attack"] if "Accuracy" in requested else []
    if "Surrounded" in requested:
        inputs.append("condition:Surrounded")
    if "Presence" in requested:
        inputs.append("condition:EnemyInPresence")
    if {"Surrounded", "Presence"}.intersection(requested):
        inputs.append("base:Multiplier:enemyDistance")
    if _FORTIFICATION_IDS.intersection(requested):
        inputs.append("condition:Fortified")

    evaluation = engine.evaluate(sorted(keys)) if keys else {}
    stats = evaluation.get("stats", {})
    main_skill = evaluation.get("mainSkill", {})
    skill_stats = (
        evaluation.get("minionStats", {}) if main_skill.get("minion") else stats
    )
    native = engine.modifier_inputs(inputs) if inputs else {}
    config = (
        engine.get_config()["values"]
        if _CONFIG_IDS.difference({"Presence"}).intersection(requested)
        else {}
    )
    korean = lang == "ko"
    result: dict[str, tuple[str, str | None]] = {}
    for keyword in requested:
        details = []
        for metric in schemas[keyword]:
            if metric.key == "HitChance" and (
                not native.get("flag:Attack") or main_skill.get("disabled")
            ):
                continue
            values = skill_stats if metric.key in _SKILL_STATS else stats
            if detail := metric.describe(values, korean):
                details.append(detail)
        if keyword in {"Surrounded", "Presence"}:
            details.extend(_range_details(keyword, native, config, korean))
        if keyword in _AILMENTS and details:
            details.append(_ailment_assumption(keyword, config, korean))
        if keyword == "Frozen":
            if config.get("conditionEnemyFrozen") is True:
                details.append(
                    "전투 설정에서 동결된 적을 가정함"
                    if korean
                    else "Config assumes the enemy is frozen"
                )
            else:
                details.append(
                    "전투 설정에서 적 동결 직접 지정 꺼짐"
                    if korean
                    else "Enemy frozen checkbox off in Config"
                )
        if (
            keyword == "Rage"
            and (rage := _number(config.get("multiplierRage"))) is not None
        ):
            details.append(
                f"전투 설정에 입력한 격노 {rage}"
                if korean
                else f"Rage entered in Config {rage}"
            )
        if keyword in _FORTIFICATION_IDS:
            if config.get("buffFortification") is True:
                details.append(
                    "전투 설정에서 방어 상승을 가정함"
                    if korean
                    else "Config assumes Fortification"
                )
            if native.get("condition:Fortified") is False:
                details.append(
                    "현재 PoB에서 방어 상승 미적용"
                    if korean
                    else "PoB currently leaves Fortification inactive"
                )
        if details:
            prefix = "현재 PoB 빌드" if korean else "Current PoB build"
            result[keyword] = (
                " · ".join([prefix, *details]),
                "config" if keyword in _CONFIG_IDS else "calcs",
            )
    return result
