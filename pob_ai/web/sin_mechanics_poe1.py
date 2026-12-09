"""Offline PoE1 mechanic definitions for Sin."""

from __future__ import annotations

from typing import TypedDict


class _Mechanic(TypedDict):
    id: str
    termEn: str
    termKo: str
    definitionEn: str
    definitionKo: str
    aliasesEn: list[str]
    aliasesKo: list[str]
    autoMatch: bool


class _MechanicPack(TypedDict):
    keywords: dict[str, _Mechanic]


def _mechanic(
    keyword_id: str,
    term_en: str,
    term_ko: str,
    definition_en: str,
    definition_ko: str,
    *,
    aliases_en: tuple[str, ...] = (),
    aliases_ko: tuple[str, ...] = (),
) -> _Mechanic:
    return {
        "id": keyword_id,
        "termEn": term_en,
        "termKo": term_ko,
        "definitionEn": definition_en,
        "definitionKo": definition_ko,
        "aliasesEn": [term_en, *aliases_en],
        "aliasesKo": [term_ko, *aliases_ko],
        "autoMatch": True,
    }


# Base values match the PoE1 data and calculations in src/Modules.
_POE1_ROWS = (
    _mechanic(
        "Shock",
        "Shock",
        "감전",
        "Shock increases the damage the target takes. Shock from a hit normally scales "
        "with its Lightning damage relative to the target's ailment threshold. The "
        "base maximum is 50% increased damage taken.",
        "감전은 대상이 받는 피해를 증가시킵니다. 일반적인 적중으로 유발한 감전은 "
        "번개 피해량과 대상의 상태 이상 한계치에 따라 효과가 달라집니다. "
        "기본 상한은 받는 피해 50% 증가입니다.",
        aliases_en=("Shocked", "Shock effect"),
        aliases_ko=("감전 효과",),
    ),
    _mechanic(
        "Chill",
        "Chill",
        "냉각",
        "Chill reduces the target's action speed. Chill from a hit normally scales "
        "with its Cold damage relative to the target's ailment threshold. The "
        "base maximum is 30% reduced action speed.",
        "냉각은 대상의 행동 속도를 감소시킵니다. 일반적인 적중으로 유발한 냉각은 "
        "냉기 피해량과 대상의 상태 이상 한계치에 따라 효과가 달라집니다. "
        "기본 상한은 행동 속도 30% 감소입니다.",
        aliases_en=("Chilled", "Chill effect"),
        aliases_ko=("냉각 효과",),
    ),
    _mechanic(
        "Armour",
        "Armour",
        "방어도",
        "Armour reduces physical damage from hits. With the same Armour value, "
        "larger physical hits are reduced by a smaller percentage.",
        "방어도는 적중으로 받는 물리 피해를 줄입니다. 방어도가 같으면 한 번에 받는 "
        "물리 피해가 클수록 방어도로 줄이는 비율이 낮아집니다.",
        aliases_en=("Armor",),
    ),
    _mechanic(
        "Evasion",
        "Evasion",
        "회피",
        "Evasion Rating and the attacker's Accuracy determine the chance to evade "
        "an attack. Evading makes that attack miss. Spell hits use separate defenses.",
        "회피 수치와 공격자의 정확도가 공격을 회피할 확률을 결정합니다. "
        "회피에 성공하면 그 공격은 빗나갑니다. 주문 적중에는 별도의 방어가 적용됩니다.",
        aliases_en=("Evasion Rating", "Evade"),
        aliases_ko=("회피 수치", "회피 확률"),
    ),
    _mechanic(
        "EnergyShield",
        "Energy Shield",
        "에너지 보호막",
        "Energy Shield normally absorbs damage before Life. Chaos damage bypasses "
        "Energy Shield by default. Recharge can begin after a period without taking "
        "damage.",
        "에너지 보호막은 일반적으로 생명력보다 먼저 피해를 받아냅니다. "
        "카오스 피해는 기본적으로 에너지 보호막을 우회합니다. "
        "일정 시간 동안 피해를 받지 않으면 에너지 보호막이 재충전을 시작할 수 있습니다.",
        aliases_en=("Energy Shield recharge",),
        aliases_ko=("에너지 보호막 재충전", "에쉴"),
    ),
    _mechanic(
        "SpellSuppression",
        "Spell Suppression",
        "주문 피해 억제",
        "Each spell hit has a chance to be suppressed. A successful suppression "
        "prevents 40% of its damage by default. Suppression chance and the amount "
        "of damage prevented are separate stats.",
        "주문 피해 억제는 주문 적중마다 확률에 따라 적용됩니다. 억제에 성공하면 "
        "기본적으로 해당 피해의 40%를 방지합니다. 억제 확률과 방지하는 피해의 비율은 "
        "서로 다른 능력치입니다.",
        aliases_en=("Spell Suppression Chance", "Spell Suppression Effect"),
        aliases_ko=("주문 억제", "주문 피해 억제 확률", "주문 피해 억제 효과"),
    ),
    _mechanic(
        "Fortification",
        "Fortification",
        "방어 상승",
        "Fortification gives 1% less damage taken from hits per stack, with a base "
        "maximum of 20 stacks. Eligible melee hits and effects that explicitly "
        "grant Fortification can supply stacks.",
        "방어 상승은 중첩당 적중으로 받는 피해를 1% 감폭하며 기본 최대치는 "
        "20중첩입니다. 방어 상승을 부여하는 근접 적중이나 별도의 효과로 중첩을 얻습니다.",
        aliases_en=("Fortify", "Fortification stacks", "Fortified"),
        aliases_ko=("방어 상승 중첩",),
    ),
    _mechanic(
        "Leech",
        "Leech",
        "흡수",
        "A leech modifier converts a share of eligible hit damage into recovery of "
        "Life, Mana, or Energy Shield. Each leech instance normally recovers its "
        "resource over time, and each resource has a total leech recovery rate cap.",
        "흡수 속성이 적용되는 적중은 피해의 일부를 생명력, 마나 또는 에너지 보호막 "
        "회복으로 전환합니다. 한 번의 흡수는 일반적으로 시간에 걸쳐 회복하며 "
        "자원별로 흡수의 총 회복 속도에 상한이 있습니다.",
        aliases_en=("Life Leech", "Mana Leech", "Energy Shield Leech"),
        aliases_ko=("생명력 흡수", "마나 흡수", "에너지 보호막 흡수"),
    ),
    _mechanic(
        "Block",
        "Block",
        "막기",
        "Attacks and spells have separate block chances. A successful block "
        "normally prevents the hit's damage. Specific modifiers can change the "
        "amount of damage taken from blocked hits.",
        "공격과 주문의 막기 확률은 따로 계산합니다. 막기에 성공하면 기본적으로 "
        "그 적중의 피해를 받지 않습니다. 일부 속성은 막은 적중으로 받는 피해를 바꿉니다.",
        aliases_en=("Block Chance", "Attack Block", "Spell Block"),
        aliases_ko=("막기 확률", "공격 막기", "주문 막기"),
    ),
    _mechanic(
        "CriticalStrike",
        "Critical Strike",
        "치명타",
        "Critical strike chance controls how often a hit is critical. Critical "
        "strike multiplier scales the damage of a critical hit.",
        "치명타 확률은 적중이 치명타가 될 확률을 결정합니다. 치명타 피해 배율은 "
        "치명타로 적중했을 때의 피해에 적용됩니다.",
        aliases_en=(
            "Crit",
            "Crit Chance",
            "Crit Multi",
            "Critical Strike Chance",
            "Critical Strike Multiplier",
        ),
        aliases_ko=("치명타 확률", "치명타 피해 배율", "치명타 배율"),
    ),
)

POE1_MECHANICS: _MechanicPack = {"keywords": {row["id"]: row for row in _POE1_ROWS}}


def _poe2_scope_term(
    keyword_id: str,
    term_en: str,
    term_ko: str,
    *,
    aliases_en: tuple[str, ...] = (),
    aliases_ko: tuple[str, ...] = (),
) -> _Mechanic:
    return _mechanic(
        keyword_id,
        term_en,
        term_ko,
        "Path of Exile 2 glossary term.",
        "Path of Exile 2 게임 규칙을 가리키는 용어입니다.",
        aliases_en=aliases_en,
        aliases_ko=aliases_ko,
    )


# Used for explicit mechanic queries. Some of these words also appear in
# ordinary text and names, so the entries describe their glossary sense.
_POE2_SCOPE_ROWS = (
    _poe2_scope_term("Surrounded", "Surrounded", "포위", aliases_en=("Surrounding",)),
    _poe2_scope_term("Spirit", "Spirit", "정신력"),
    _poe2_scope_term("Deflect", "Deflect", "튕겨내기", aliases_en=("Deflection",)),
    _poe2_scope_term(
        "HeavyStun", "Heavy Stun", "강력 기절", aliases_ko=("강력한 기절",)
    ),
    _poe2_scope_term(
        "ElementalInfusion",
        "Elemental Infusions",
        "원소 주입",
        aliases_en=("Elemental Infusion",),
    ),
    _poe2_scope_term("Presence", "Presence", "접근"),
)

POE2_ONLY_TERMS: _MechanicPack = {
    "keywords": {row["id"]: row for row in _POE2_SCOPE_ROWS}
}
