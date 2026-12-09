"""Korean descriptions for selected native options whose text depends on the build."""

from __future__ import annotations

import re

from .config_korean_text import CHOICES

_PERCENT = r"(\d+(?:\.\d+)?)%"
_FULL_LIFE = re.compile(
    r"You can be considered to be on Full Life if you have at least "
    + _PERCENT
    + r" Life left\. You will automatically be considered to be on Full Life if you have Chaos Inoculation,"
    r" but you can use this option to force it if necessary\."
)
_LOW_LIFE = re.compile(
    r"You will automatically be considered to be on Low Life if you have at least "
    + _PERCENT
    + r" Life reserved but you can use this option to force it if necessary\."
)
_BOSS_PRESET = re.compile(
    r"Used to fill in defaults for specific boss skills if the boss config is not set "
    r"Bosses' damage is modified by roll range configuration, defaulted at a "
    + _PERCENT
    + r" roll, at the normal monster level for your character level \(capped at (\d+)\)"
    r" Fill in the exact damage numbers if more precision is needed(?: (.+?): (.+))?"
)
_BOSS_SKILL_DETAILS = {
    "The Uber variant has 10 Fire penetration (Applied on Pinnacle And Uber)": "우버 버전의 화염 저항 관통은 10%입니다. PoB는 피나클과 우버 설정에 이 값을 적용합니다.",
    "Allocating Cosmic Wounds increases the penetration to 40% (Applied on Uber) and adds 2 projectiles": "‘우주의 상처’를 할당하면 관통이 40%가 되고 투사체가 2개 추가됩니다. PoB는 우버 설정에 관통을 적용합니다.",
    "Cannot be Evaded. Allocating Cosmic Wounds increases Damage by a further 100% (Applied on Uber) and cannot be blocked or dodged": "회피할 수 없습니다. ‘우주의 상처’를 할당하면 피해가 추가로 100% 증가하고 막기와 완벽회피도 불가능해집니다. PoB는 우버 설정에 피해 증가를 적용합니다.",
    "Damage Over Time skill": "지속 피해를 주는 스킬입니다.",
    "Earlier ones with less walls do less damage. Allocating The Perfect Storm increases Damage by a further 50% (Applied on Uber)": "벽이 적은 초반 유성은 피해가 더 낮습니다. ‘완벽한 폭풍’을 할당하면 피해가 추가로 50% 증가하며, PoB는 우버 설정에 이를 적용합니다.",
    "Spawns 8-18 waves of balls depending on which fight and which ball phase, Cannot be Blocked, Dodged, or Suppressed": "전투와 구체 단계에 따라 구체가 8~18차례 밀려옵니다. 막기, 완벽회피, 주문 피해 억제가 불가능합니다.",
    "Allocating Insatiable Appetite causes the beam to always shock for at least 30%": "‘끝없는 허기’를 할당하면 광선이 항상 효과가 30% 이상인 감전을 유발합니다.",
    "Allocating Throw the Gauntlet increases Damage by a further 100% (Applied on Uber) and causes the fireball to have 30 Fire penetration (Applied on Uber)": "‘결투 신청’을 할당하면 피해가 추가로 100% 증가하고 화염구가 화염 저항을 30% 관통합니다. PoB는 두 효과를 우버 설정에 적용합니다.",
    "Cannot be Blocked, Dodged, or Suppressed. It is three separate hits, and has a large DoT effect. Neither is taken into account here. i.e. Hits before death should be more than 3 to survive": "막기, 완벽회피, 주문 피해 억제가 불가능합니다. 실제로는 세 번의 개별 명중과 큰 지속 피해가 발생하지만 이 계산은 두 효과를 생략합니다. 생존하려면 사망까지의 피격 횟수가 3회를 넘어야 합니다.",
}
_BANDIT = {
    "Grants 1 Passive Skill Point": "패시브 스킬 포인트 1개를 얻습니다.",
    "+40 to Maximum Life": "최대 생명력 +40",
    "8% increased Movement Speed": "이동 속도 8% 증가",
    "+15% to all Elemental Resistances": "모든 원소 저항 +15%",
}


def korean_config_tooltip(text: str) -> str | None:
    source = " ".join(text.split())
    if match := _FULL_LIFE.fullmatch(source):
        return (
            f"생명력이 {match[1]}% 이상 남아 있으면 생명력 최대 상태로 간주할 수 있습니다. "
            "카오스 면역을 할당하면 PoB가 이 상태를 자동 적용합니다. 이 설정을 켜면 직접 적용할 수도 있습니다."
        )
    if match := _LOW_LIFE.fullmatch(source):
        return (
            f"생명력을 {match[1]}% 이상 점유하면 PoB가 낮은 생명력 상태를 자동 적용합니다. "
            "이 설정을 켜면 직접 적용할 수도 있습니다."
        )
    if match := _BOSS_PRESET.fullmatch(source):
        description = (
            "세부 피해를 직접 지정하지 않았을 때 선택한 보스 스킬의 기본값을 사용합니다. "
            f"캐릭터 레벨에 해당하는 일반 몬스터 레벨(최대 {match[2]})을 기준으로 하며, "
            f"피해 범위의 기본 위치는 {match[1]}%입니다. 정확한 피해를 알면 직접 입력할 수 있습니다."
        )
        if not match[3]:
            return description
        name, detail = CHOICES.get(match[3]), _BOSS_SKILL_DETAILS.get(match[4])
        if name and detail:
            return f"{description}\n\n{name}\n{detail}"
        return None
    return _BANDIT.get(source)
