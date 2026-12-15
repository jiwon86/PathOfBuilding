"""Resolve advanced clipboard affixes and ask PoB which additions still fit."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.web.item_clipboard_normalizer import AffixItem

_SLOTS = {"Ring": "Ring 1", "Amulet": "Amulet", "Belt": "Belt"}

# Default order after the item's preferred groups. Use only single stats that
# PoB can model and the desktop can resolve to one global explicit trade ID.
# Spirit, all Attributes and generic critical chance have ambiguous IDs.
# Spell mana cost efficiency and the two Remnant modifiers fail PoB modelling.
_TARGETS = {
    "+# to maximum Life": ("생명력 최대치", "Maximum Life"),
    "+#% to Chaos Resistance": ("카오스 저항", "Chaos Resistance"),
    "+#% to all Elemental Resistances": ("모든 원소 저항", "All Elemental Resistances"),
    "+# to maximum Energy Shield": ("에너지 보호막 최대치", "Maximum Energy Shield"),
    "#% increased maximum Life": ("생명력 최대치 증가", "Increased Maximum Life"),
    "#% increased maximum Energy Shield": (
        "에너지 보호막 최대치 증가",
        "Increased Maximum Energy Shield",
    ),
    "+#% to Fire Resistance": ("화염 저항", "Fire Resistance"),
    "+#% to Cold Resistance": ("냉기 저항", "Cold Resistance"),
    "+#% to Lightning Resistance": ("번개 저항", "Lightning Resistance"),
    "#% increased Rarity of Items found": ("발견한 아이템 희귀도", "Item Rarity"),
    "+# to maximum Mana": ("마나 최대치", "Maximum Mana"),
    "+# to Level of all Spell Skills": (
        "모든 주문 스킬 레벨",
        "All Spell Skill Levels",
    ),
    "+# to Level of all Projectile Skills": (
        "모든 투사체 스킬 레벨",
        "All Projectile Skill Levels",
    ),
    "+# to Level of all Melee Skills": (
        "모든 근접 스킬 레벨",
        "All Melee Skill Levels",
    ),
    "+# to Level of all Minion Skills": (
        "모든 소환수 스킬 레벨",
        "All Minion Skill Levels",
    ),
    "+# to Level of all Trap Skills": ("모든 덫 스킬 레벨", "All Trap Skill Levels"),
    "#% increased Critical Damage Bonus": (
        "치명타 피해 보너스",
        "Critical Damage Bonus",
    ),
    "#% increased Critical Hit Chance for Spells": (
        "주문 치명타 명중 확률",
        "Spell Critical Hit Chance",
    ),
    "#% increased Critical Spell Damage Bonus": (
        "주문 치명타 피해 보너스",
        "Critical Spell Damage Bonus",
    ),
    "#% increased Cast Speed": ("시전 속도", "Cast Speed"),
    "#% increased Spell Damage": ("주문 피해", "Spell Damage"),
    "#% increased maximum Mana": ("마나 최대치 증가", "Increased Maximum Mana"),
    "#% increased Mana Regeneration Rate": ("마나 재생 속도", "Mana Regeneration Rate"),
    "+# to Strength": ("힘", "Strength"),
    "+# to Dexterity": ("민첩", "Dexterity"),
    "+# to Intelligence": ("지능", "Intelligence"),
    "+# to Accuracy Rating": ("정확도", "Accuracy Rating"),
    "#% increased Armour": ("방어도 증가", "Increased Armour"),
    "#% increased Evasion Rating": ("회피 증가", "Increased Evasion Rating"),
    "+# to Armour": ("방어도", "Armour"),
    "+# to Evasion Rating": ("회피", "Evasion Rating"),
    "# Life Regeneration per second": (
        "초당 생명력 재생",
        "Life Regeneration per Second",
    ),
    "#% of Damage taken Recouped as Life": (
        "받은 피해의 생명력 회생",
        "Damage Recouped as Life",
    ),
    "#% of Damage taken Recouped as Mana": (
        "받은 피해의 마나 회생",
        "Damage Recouped as Mana",
    ),
    "#% of Damage is taken from Mana before Life": (
        "생명력보다 마나로 먼저 받는 피해",
        "Damage Taken from Mana before Life",
    ),
    "+# to Stun Threshold": ("기절 한계치", "Stun Threshold"),
    "#% increased Charm Charges gained": (
        "획득하는 호신부 충전량",
        "Charm Charges Gained",
    ),
    "#% increased Charm Effect Duration": (
        "호신부 효과 지속시간",
        "Charm Effect Duration",
    ),
    "#% reduced Charm Charges used": (
        "호신부 충전 소모량 감소",
        "Reduced Charm Charges Used",
    ),
    "#% increased Flask Charges gained": (
        "획득하는 플라스크 충전량",
        "Flask Charges Gained",
    ),
    "#% reduced Flask Charges used": (
        "플라스크 충전 소모량 감소",
        "Reduced Flask Charges Used",
    ),
    "#% increased Flask Life Recovery rate": (
        "플라스크 생명력 회복 속도",
        "Flask Life Recovery Rate",
    ),
    "#% increased Flask Mana Recovery rate": (
        "플라스크 마나 회복 속도",
        "Flask Mana Recovery Rate",
    ),
    "Flasks gain # charges per Second": (
        "초당 플라스크 충전량",
        "Flask Charges per Second",
    ),
    "Spells have #% increased Cooldown Recovery Rate": (
        "주문 재사용 대기시간 회복 속도",
        "Spell Cooldown Recovery Rate",
    ),
    "#% increased Cast Speed during any Mana Flask Effect": (
        "마나 플라스크 효과 중 시전 속도",
        "Cast Speed during Mana Flask Effect",
    ),
    "#% increased Spell Damage during any Flask Effect": (
        "플라스크 효과 중 주문 피해",
        "Spell Damage during Flask Effect",
    ),
    "#% increased Fire Damage": ("화염 피해", "Fire Damage"),
    "#% increased Cold Damage": ("냉기 피해", "Cold Damage"),
    "#% increased Lightning Damage": ("번개 피해", "Lightning Damage"),
    "#% increased Chaos Damage": ("카오스 피해", "Chaos Damage"),
    "Spell Skills have #% increased Area of Effect": (
        "주문 스킬 효과 범위",
        "Spell Area of Effect",
    ),
    "#% increased Curse Magnitudes": ("저주 규모", "Curse Magnitudes"),
    "#% increased effect of Arcane Surge on you": (
        "자신에게 적용되는 비전 쇄도 효과",
        "Arcane Surge Effect on You",
    ),
    "Minions deal #% increased Damage": ("소환수 피해", "Minion Damage"),
    "Minions have #% increased Attack and Cast Speed": (
        "소환수 공격 및 시전 속도",
        "Minion Attack and Cast Speed",
    ),
    "Minions have #% increased Critical Hit Chance": (
        "소환수 치명타 명중 확률",
        "Minion Critical Hit Chance",
    ),
    "Minions have #% increased Critical Damage Bonus": (
        "소환수 치명타 피해 보너스",
        "Minion Critical Damage Bonus",
    ),
    "Minions have #% increased maximum Life": (
        "소환수 생명력 최대치 증가",
        "Increased Minion Maximum Life",
    ),
    "Minions have +#% to all Elemental Resistances": (
        "소환수 모든 원소 저항",
        "Minion Elemental Resistances",
    ),
    "Minions deal #% increased Damage with Command Skills": (
        "소환수 명령 스킬 피해",
        "Minion Command Skill Damage",
    ),
    "Minions have #% increased Movement Speed": (
        "소환수 이동 속도",
        "Minion Movement Speed",
    ),
    "Minions have #% increased Area of Effect": (
        "소환수 효과 범위",
        "Minion Area of Effect",
    ),
    "Minions Revive #% faster": ("소환수 부활 속도", "Minion Revive Speed"),
    "Minions have #% increased Immobilisation buildup": (
        "소환수 이동 불가 축적",
        "Minion Immobilisation Buildup",
    ),
    "Offering Skills have #% increased Duration": (
        "공물 스킬 지속시간",
        "Offering Skill Duration",
    ),
    "Leech #% of Physical Attack Damage as Life": (
        "물리 공격 피해의 생명력 흡수",
        "Physical Attack Damage Leeched as Life",
    ),
    "Leech #% of Physical Attack Damage as Mana": (
        "물리 공격 피해의 마나 흡수",
        "Physical Attack Damage Leeched as Mana",
    ),
    "Gain # Life per enemy killed": ("적 처치 시 생명력 획득", "Life per Enemy Killed"),
    "Gain # Mana per enemy killed": ("적 처치 시 마나 획득", "Mana per Enemy Killed"),
}
_SYNERGY_LABELS = {
    "defence": ("생존·저항 시너지", "Defence and resistance synergy"),
    "caster": ("주문·정신력 시너지", "Spell and Spirit synergy"),
    "attack": ("공격·명중 시너지", "Attack and accuracy synergy"),
    "minion": ("소환수 시너지", "Minion synergy"),
}
_PREFERRED_GROUPS = {
    "defence": (),
    "caster": (
        "GlobalIncreaseSpellSkillGemLevel",
        "SpellCriticalStrikeChance",
        "SpellCriticalStrikeMultiplier",
        "IncreasedCastSpeed",
        "SpellDamage",
        "SpellCooldownRecovery",
        "EnergyShield",
        "GlobalEnergyShieldPercent",
        "ChaosResistance",
        "AllResistances",
        "IncreasedMana",
        "MaximumManaIncreasePercent",
        "ManaRegeneration",
        "Intelligence",
        "DamageRemovedFromManaBeforeLife",
        "SpellDamageDuringManaFlaskEffect",
        "CastSpeedDuringManaFlaskEffect",
        "SpellAreaOfEffectPercent",
        "ArcaneSurgeEffect",
        "CurseEffectiveness",
    ),
    "attack": (
        "GlobalIncreaseMeleeSkillGemLevel",
        "GlobalIncreaseProjectileSkillGemLevel",
        "CriticalStrikeMultiplier",
        "IncreasedLife",
        "AllResistances",
        "ChaosResistance",
        "Strength",
        "Dexterity",
        "IncreasedAccuracy",
        "FireResistance",
        "ColdResistance",
        "LightningResistance",
        "LifeLeechPermyriad",
        "ManaLeechPermyriad",
        "FireDamagePercentage",
        "ColdDamagePercentage",
        "LightningDamagePercentage",
        "IncreasedChaosDamage",
    ),
    "minion": (
        "GlobalIncreaseMinionSpellSkillGemLevel",
        "MinionDamage",
        "MinionAttackSpeedAndCastSpeed",
        "MinionCriticalStrikeChanceIncrease",
        "MinionCriticalStrikeMultiplier",
        "MinionCommandSkillDamage",
        "MinionMovementSpeed",
        "MinionLife",
        "MinionElementalResistance",
        "IncreasedLife",
        "ChaosResistance",
        "AllResistances",
        "MinionReviveSpeed",
        "MinionAreaOfEffect",
        "MinionImmobilisationBuildup",
        "OfferingDuration",
    ),
}
_MAX_CANDIDATES = 24
_NUM = r"[0-9]{1,6}(?:\.[0-9]{1,4})?"
_ROLL = re.compile(rf"(?<![\d.])({_NUM})?(\(({_NUM})-({_NUM})\))")
_STAT_VALUE = re.compile(rf"\(({_NUM})-({_NUM})\)|({_NUM})")


def unsupported_result(game: str, league: str, reason: str) -> dict[str, Any]:
    return {
        "eligible": False,
        "unsupportedReason": reason,
        "game": game,
        "league": league,
        "baseTypeEn": None,
        "itemLevel": None,
        "prefixLimit": None,
        "prefixUsed": None,
        "suffixLimit": None,
        "suffixUsed": None,
        "openPrefixes": 0,
        "openSuffixes": 0,
        "materialCost": None,
        "synergyTag": None,
        "synergyLabelKo": None,
        "synergyLabelEn": None,
        "candidates": [],
        "allCandidates": [],
    }


def _matches(copied: Sequence[str], native: Sequence[str]) -> bool:
    """Check the whole block, including fixed lines and every signed interval."""
    if len(copied) != len(native):
        return False
    restored = []
    for line in copied:
        for roll in _ROLL.finditer(line):
            if not roll[1] or not float(roll[3]) <= float(roll[1]) <= float(roll[4]):
                return False
        rolled = _ROLL.sub(r"\2", line)
        # PoB's belt template is singular even when the client shows 2–3 slots.
        if rolled == "Has (1-3) Charm Slots":
            rolled = "Has (1-3) Charm Slot"
        restored.append(rolled.casefold())
    return sorted(restored) == sorted(line.casefold() for line in native)


def _rank(mod: dict[str, Any], catalogue: Sequence[dict[str, Any]]) -> tuple[int, int]:
    # Rank distinct unlock levels over the whole base, before item-level gating.
    levels = {
        row["level"]
        for row in catalogue
        if row["type"] == mod["type"]
        and row["group"] == mod["group"]
        and row["family"] == mod["family"]
    }
    return 1 + sum(level > mod["level"] for level in levels), len(levels)


def _synergy(groups: set[str]) -> str:
    """Use verified explicit groups only, counting a hybrid affix once."""
    if any("Minion" in group or group == "OfferingDuration" for group in groups):
        return "minion"
    caster = groups.intersection(
        {
            "GlobalIncreaseSpellSkillGemLevel",
            "SpellCriticalStrikeChance",
            "SpellCriticalStrikeMultiplier",
            "IncreasedCastSpeed",
            "SpellDamage",
            "SpellCooldownRecovery",
            "SpellAreaOfEffectPercent",
            "SpellDamageDuringManaFlaskEffect",
            "CastSpeedDuringManaFlaskEffect",
            "ArcaneSurgeEffect",
            "ManaRegeneration",
            "LightRadiusAndManaRegeneration",
            "IncreasedMana",
            "MaximumManaIncreasePercent",
            "Intelligence",
            "BaseSpirit",
            "EnergyShield",
            "GlobalEnergyShieldPercent",
            "DamageRemovedFromManaBeforeLife",
            "PercentDamageGoesToMana",
        }
    )
    attack = groups.intersection(
        {
            "GlobalIncreaseMeleeSkillGemLevel",
            "GlobalIncreaseProjectileSkillGemLevel",
            "IncreasedAccuracy",
            "Strength",
            "Dexterity",
            "PhysicalDamage",
            "FireDamage",
            "LightningDamage",
            "ColdDamage",
            "LifeLeechPermyriad",
            "ManaLeechPermyriad",
        }
    )
    if len(caster) > len(attack):
        return "caster"
    if len(attack) > len(caster):
        return "attack"
    return "defence"


def _targets(
    available: Sequence[dict[str, Any]],
    catalogue: Sequence[dict[str, Any]],
    occupied_lines: Sequence[str],
    synergy: str,
) -> list[dict[str, Any]]:
    occupied = {_STAT_VALUE.sub("#", line).casefold() for line in occupied_lines}
    best: dict[str, tuple[float, float, dict[str, Any]]] = {}
    for mod in available:
        if len(mod["lines"]) != 1 or not mod.get("group"):
            continue
        line = mod["lines"][0]
        template = _STAT_VALUE.sub("#", line)
        if template not in _TARGETS or template.casefold() in occupied:
            continue
        value = _STAT_VALUE.search(line)
        if not value:
            continue
        low, high = float(value[1] or value[3]), float(value[2] or value[3])
        if low <= 0 or high < low:
            continue
        if template not in best or (low, high) > best[template][:2]:
            best[template] = low, high, mod

    # Stable sort keeps the default order for groups outside the preferred list.
    priority = {group: i for i, group in enumerate(_PREFERRED_GROUPS[synergy])}
    templates = [template for template in _TARGETS if template in best]
    templates.sort(key=lambda key: priority.get(best[key][2]["group"], len(priority)))
    result = []
    for template in templates[:_MAX_CANDIDATES]:
        low, high, mod = best[template]
        tier, count = _rank(mod, catalogue)
        ko, en = _TARGETS[template]
        result.append(
            {
                "id": mod["id"],
                "side": mod["type"].lower(),
                "group": mod["group"],
                "tier": tier,
                "tierCount": count,
                "labelKo": ko,
                "labelEn": en,
                "templateEn": template,
                "scope": "explicit",
                "minValue": int(low) if low.is_integer() else low,
                "maxValue": int(high) if high.is_integer() else high,
                "unitSuffix": "%" if "#%" in template else "",
                "requiredLevel": mod["level"],
                "statId": None,
            }
        )
    return result


def craft_candidates(
    *, game: str, league: str, lang: str, item: AffixItem, engine: Engine
) -> dict[str, Any]:
    """Check existing groups and open slots without modifying the build."""

    def decline(ko: str, en: str) -> dict[str, Any]:
        return unsupported_result(game, league, ko if lang == "ko" else en)

    slot = _SLOTS.get(item.kind)
    if game != "poe2" or not slot:
        return decline(
            "PoE 2 희귀 반지, 목걸이, 허리띠만 지원합니다.",
            "Only rare PoE 2 rings, amulets and belts are supported.",
        )
    if not item.affixes or not 1 <= item.item_level <= 100:
        return decline(
            "아이템 레벨과 접사 정보를 확인할 수 없습니다.",
            "The item level and affixes could not be verified.",
        )
    bases = [
        base
        for base in engine.item_bases(slot)
        if base["baseName"] == item.base_type_en
        and base["type"] == item.kind
        and not base.get("scalesAffixes")
        and "RARE" in base["allowedRarities"]
        and _matches(item.implicit_lines, base["implicit"])
    ]
    if len(bases) != 1:
        return decline(
            "일반 베이스와 고정 속성을 확인할 수 없습니다.",
            "The ordinary base and its implicit modifiers could not be verified.",
        )

    spec: dict[str, Any] = {"base": bases[0]["name"], "rarity": "RARE"}
    catalogue = engine.affixes(spec, slot=slot)["affixes"]
    by_id = {row["id"]: row for row in catalogue}
    spec.update(itemLevel=item.item_level, prefixes=[], suffixes=[])
    occupied = list(bases[0]["implicit"])
    groups: set[str] = set()
    for header in item.affixes:
        matches = [
            by_id[key]
            for key in header.mod_ids
            if key in by_id
            and by_id[key]["type"] == header.side
            and by_id[key]["level"] <= item.item_level
            and _matches(header.lines, by_id[key]["lines"])
        ]
        if len(matches) != 1 or (
            header.tier is not None and header.tier != _rank(matches[0], catalogue)[0]
        ):
            return decline(
                "기존 접사의 등급이나 수치 범위를 확정할 수 없습니다.",
                "An existing affix, tier or roll range could not be verified.",
            )
        mod = matches[0]
        # Availability depends on mod identities, not the roll. In particular
        # two independent rolls in a hybrid need not share a PoB range slider.
        side = "prefixes" if header.side == "Prefix" else "suffixes"
        spec[side].append({"mod": mod["id"]})
        occupied.extend(mod["lines"])
        if mod.get("group"):
            groups.add(mod["group"])

    try:
        pool = engine.affixes(spec, slot=slot)
    except EngineCommandError as exc:
        if exc.code != "invalid_item":
            raise
        return decline(
            "현재 접사 조합을 PoB에서 확인할 수 없습니다.",
            "PoB could not verify the current affix combination.",
        )
    if pool["item"]["unsupportedLines"] or any(
        pool[side]["used"] != len(spec[side]) for side in ("prefixes", "suffixes")
    ):
        return decline(
            "PoB가 일부 기존 속성을 처리하지 못했습니다.",
            "PoB could not model all existing modifiers.",
        )
    prefixes, suffixes = pool["prefixes"], pool["suffixes"]
    synergy = _synergy(groups)
    candidates = _targets(pool["affixes"], catalogue, occupied, synergy)
    if not pool["affixes"]:
        result = decline(
            "추가할 수 있는 접사가 없습니다.",
            "No additional affixes are available.",
        )
    else:
        result = decline(
            "빈 접사 칸에 추가할 수 있는 비교 대상이 없습니다.",
            "No supported comparison fits the open affix slots.",
        )
    result.update(
        baseTypeEn=item.base_type_en,
        itemLevel=item.item_level,
        prefixLimit=prefixes["limit"],
        prefixUsed=prefixes["used"],
        suffixLimit=suffixes["limit"],
        suffixUsed=suffixes["used"],
        openPrefixes=prefixes["limit"] - prefixes["used"],
        openSuffixes=suffixes["limit"] - suffixes["used"],
    )
    if candidates:
        # A single attempt consumes one orb. No cross-currency valuation is implied.
        ko, en = _SYNERGY_LABELS[synergy]
        result.update(
            eligible=True,
            unsupportedReason=None,
            synergyTag=synergy,
            synergyLabelKo=ko,
            synergyLabelEn=en,
            candidates=candidates[:3],
            allCandidates=candidates,
            materialCost={
                "methodLabelKo": "엑잘티드 오브 1회",
                "methodLabelEn": "One Exalted Orb",
                "currency": "exalted",
                "amount": 1,
                "league": league,
                "stale": False,
            },
        )
    return result
