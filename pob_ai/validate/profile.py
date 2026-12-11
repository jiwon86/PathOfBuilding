"""What a finished build is, in the facts a judgement needs.

``describe`` reads a build from the engine once: what it is, what it wears and has allocated, its
numbers as it stands, and the same numbers under other circumstances. Judging and comparing work on
that description alone, so a character described months ago can be judged without an engine.

A build is described as it is set up: with its flasks in use and its configuration. A build can be
made around a flask being up or a condition holding, so those are not taken away; what the numbers
owe to them is recorded next to the numbers.

One of the other circumstances is the basis builds are compared on (``nothingAssumed``): nothing
assumed about the fight, no modifiers added by hand, and everything counted the same way for
every build.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from threading import Lock
from types import MappingProxyType
from typing import Any

from pob_ai.engine import Engine
from pob_ai.games import GameId, get_profile

#: What a description holds changes now and then; descriptions of different versions are not
#: compared. 2: the like-for-like basis for every build, and minion damage. 3: whether the main
#: skill's minions stay, and custom modifiers, which the basis leaves out. 4: which flasks the
#: calculation applies, apart from which are ticked. 5: what the build does to itself. 6: how much
#: damage is taken from mana before life, and tinctures told from flasks (the numbers with the
#: flasks not in use keep them).
# 버전 7은 보스전 충전 유지율과 카오스 보호 플라스크가 끊겼을 때의 방어를 기록한다.
# Version 9 records Defy II's unmodelled conditional mana permission on the applied main skill.
DESCRIPTION_VERSION = 9
_DEFY_MANA_EXCEPTION = (
    "Insufficient Mana doesn't prevent the use of Supported Skills while Surrounded"
)
# Path of Building's item type for the tinctures that go into flask slots.
_TINCTURE = "Tincture"
#: How much of the damage the character takes is taken from mana before life (Mind over Matter):
#: of every kind, and of one kind on top, as Path of Building names the figures.
MIND_OVER_MATTER = (
    "sharedMindOverMatter",
    "PhysicalMindOverMatter",
    "LightningMindOverMatter",
    "ColdMindOverMatter",
    "FireMindOverMatter",
    "ChaosMindOverMatter",
)
#: The figures a build's damage can be read from: the sum over the skills chosen for it, the main
#: skill's own, and that of the minion the main skill has.
DAMAGE_STATS = ("FullDPS", "CombinedDPS", "Minion.CombinedDPS")
ELEMENTS = ("Fire", "Cold", "Lightning")
RESISTANCE_MECHANICS = tuple(
    element + field
    for element in ELEMENTS
    for field in (
        "ResistMitigatesHits",
        "ResistMitigatesDots",
        "EnemyResistEqualToYours",
    )
)
#: The numbers a description carries, as Path of Building names them.
STATS = (
    # What it deals.
    "CombinedDPS",
    "TotalDPS",
    "FullDPS",
    "TotalDotDPS",
    "Speed",
    "HitChance",
    "CritChance",
    "Minion.CombinedDPS",
    "Minion.Life",
    # What it survives.
    "TotalEHP",
    "Life",
    "LifeUnreserved",
    "LowLifePercentage",
    "EnergyShield",
    "Mana",
    "ManaUnreserved",
    "Spirit",
    "SpiritUnreserved",
    "CharmLimit",
    "EmptyCharms",
    "Ward",
    "Armour",
    "Evasion",
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
    *RESISTANCE_MECHANICS,
    "EffectiveBlockChance",
    "EffectiveSpellBlockChance",
    "EffectiveSpellSuppressionChance",
    "PhysicalMaximumHitTaken",
    "FireMaximumHitTaken",
    "ColdMaximumHitTaken",
    "LightningMaximumHitTaken",
    "ChaosMaximumHitTaken",
    "ChaosEnergyShieldBypass",
    # What the skill costs and what comes back.
    "ManaCost",
    "ManaPerSecondCost",
    "ManaRegenRecovery",
    "ManaLeechGainRate",
    "LifeCost",
    "LifePerSecondCost",
    "LifeRegenRecovery",
    "LifeLeechGainRate",
    "ESCost",
    "ESPerSecondCost",
    "EnergyShieldRegenRecovery",
    "EnergyShieldLeechGainRate",
    # What the build does to itself (Righteous Fire, say), and each pool's regeneration after it.
    # PoB works these out only for a build that damages itself.
    "TotalBuildDegen",
    "NetLifeRegen",
    "NetManaRegen",
    "NetEnergyShieldRegen",
    *MIND_OVER_MATTER,
    # What it has against what its gear and gems ask for.
    "Str",
    "Dex",
    "Int",
    "ReqStr",
    "ReqDex",
    "ReqInt",
    # With Crystallised Omniscience every requirement is one requirement of omniscience.
    "Omni",
    "ReqOmni",
)
#: The numbers that are worked out again under other circumstances.
CIRCUMSTANCE_STATS = (
    "CombinedDPS",
    "TotalDPS",
    "FullDPS",
    "Minion.CombinedDPS",
    "TotalEHP",
    "Life",
    "EnergyShield",
    "Mana",
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
    "PhysicalMaximumHitTaken",
    *(element + "MaximumHitTaken" for element in ELEMENTS),
    *RESISTANCE_MECHANICS,
)
# Configuration that says what the character is: it assumes nothing about a fight and stays as it
# is on every basis.
_CHARACTER_OPTIONS = frozenset(
    {
        "bandit",
        "pantheonMajorGod",
        "pantheonMinorGod",
        "resistancePenalty",
        "overrideEmptyRedSockets",
        "overrideEmptyGreenSockets",
        "overrideEmptyBlueSockets",
        "overrideEmptyWhiteSockets",
    }
)
# Configuration that says how Path of Building is to count, with the options named "...Mode": no
# assumption about a fight either, but a choice that is made alike for every build compared.
_COUNTING_OPTIONS = frozenset({"EHPUnluckyWorstOf", "DisableEHPGainOnBlock"})
# How everything is counted on the basis builds are compared on: every way of counting at Path of
# Building's default, except that nothing gained when hit (on block, on suppression, from Defiance
# of Destiny) counts into the hit pool. poe.ninja exports every character so, and counted in, the
# gains make the pool of a character behind full block boundless.
COUNTED_ALIKE = {"DisableEHPGainOnBlock": True}
#: That basis in words.
LIKE_FOR_LIKE = (
    "nothing assumed in the configuration, no custom modifiers, Path of Building's own ways of "
    "counting, nothing gained when hit counted into the hit pool"
)
# Weapons that leave no hand for anything else (data.weaponTypeInfo; a bow leaves room for a quiver).
_BOTH_HANDS = frozenset(
    {
        "Staff",
        "Warstaff",
        "Quarterstaff",
        "Crossbow",
        "Talisman",
        "Fishing Rod",
        "Two Handed Axe",
        "Two Handed Mace",
        "Two Handed Sword",
        "Two Hand Axe",
        "Two Hand Mace",
        "Two Hand Sword",
    }
)
AFTER_BEING_HIT = {
    "conditionBeenHitRecently": True,
    "conditionBeenHitByAttackRecently": True,
}
HONEST_COMBAT_CONFIG = {**COUNTED_ALIKE, **AFTER_BEING_HIT}


def honest_combat_config(game: GameId = "poe1") -> dict[str, Any]:
    """게임별 정직한 전투 비교 기본 설정을 반환한다."""
    return dict(get_profile(game).honest_combat_config)


# The numbers an assumption is weighed by, and how small a share of them is not worth keeping.
_DEPENDENT = (*DAMAGE_STATS, "TotalEHP")
_WORTH_KEEPING = 0.02
_MOST_ASSUMPTIONS = 8
# Lines of a flask that say when it is used without the player pressing a key.
_USE_LINE_STARTS = ("Used when", "Used at", "Reused at")


def describe(engine: Engine) -> dict[str, Any]:
    """Describe the build ``engine`` holds. The build is left as it is."""
    summary = engine.summary()
    evaluation = engine.evaluate(STATS)
    skills = engine.get_skills(applied_supports=engine.game == "poe2")
    slots = engine.item_slots()
    configuration = engine.get_config()
    # What was set, not the defaults a new build starts with.
    config = configuration["changed"]
    # Modifiers added by hand in the configuration: nothing in the game gives them.
    custom_mods = [
        line.strip()
        for line in configuration["customMods"].splitlines()
        if line.strip()
    ]
    diagnostics = engine.diagnostics()

    main_skill = _main_skill(skills, evaluation["mainSkill"])
    if _has_defy_mana_exception(engine, skills, main_skill):
        main_skill["defyManaException"] = True

    profile: dict[str, Any] = {
        "descriptionVersion": DESCRIPTION_VERSION,
        "game": engine.game,
        "pobVersion": engine.info["pobVersion"],
        "treeVersion": summary["treeVersion"],
        "class": summary["className"],
        "ascendancy": summary["ascendClassName"],
        "level": summary["level"],
        "points": {
            key: summary["points"][key]
            for key in (
                "used",
                "available",
                "ascendancyUsed",
                "ascendancyAvailable",
                "secondaryAscendancyUsed",
                "secondaryAscendancyAvailable",
            )
        },
        "mainSkill": main_skill,
        "otherSkills": _other_skills(skills),
        "stats": dict(evaluation["stats"]),
        "warnings": list(evaluation["warnings"]),
        "items": _items(slots),
        "emptySlots": empty_equipment_slots(slots, game=engine.game),
        "flasks": _flasks(engine, slots),
        "keystones": sorted(
            node["name"] for node in engine.nodes(allocated=True, types=["Keystone"])
        ),
        "config": dict(config),
        "customMods": custom_mods,
        "assumptions": _assumptions(engine, config, evaluation["stats"]),
        "unmodelled": _unmodelled(diagnostics["unsupported"]),
        "circumstances": _circumstances(
            engine, slots, config, bool(custom_mods), evaluation["stats"]
        ),
    }
    if summary["secondaryAscendClassName"] != "None":
        profile["bloodline"] = summary["secondaryAscendClassName"]
    if engine.profile.charm_slots:
        profile["charms"] = _charms(slots)
    if engine.profile.unique_support_family_per_group:
        family_conflicts = _support_family_conflicts(skills)
        if family_conflicts:
            profile["supportFamilyConflicts"] = family_conflicts
    if engine.profile.lineage_global_limit:
        lineage_limits = _lineage_limits(skills)
        if lineage_limits["exceeded"]:
            profile["lineageLimits"] = lineage_limits
    if engine.game == "poe2":
        manual_granted, level_violations = _poe2_gem_audit(
            engine, skills, summary["level"]
        )
        if manual_granted:
            profile["manualGrantedSkills"] = manual_granted
        if level_violations:
            profile["gemLevelViolations"] = level_violations
    return profile


def damage_stat(stats: dict[str, Any]) -> str:
    """Which of ``DAMAGE_STATS`` tells the damage of a build with these numbers: the one that
    covers the most of it. A minion skill deals its damage through the minion."""
    return max(DAMAGE_STATS, key=lambda stat: stats.get(stat, 0))


def damage(profile: dict[str, Any], circumstance: str | None = None) -> float:
    """What the build deals per second, as it is set up or under one of its circumstances.

    Every basis reads the figure that tells the build's damage as it is set up, so the numbers
    of one build stay comparable.
    """
    stats = profile["stats"]
    numbers = stats if circumstance is None else profile["circumstances"][circumstance]
    return numbers.get(damage_stat(stats), 0)


def _main_skill(skills: dict[str, Any], calculated: dict[str, Any]) -> dict[str, Any]:
    groups, main = skills["groups"], skills["mainSocketGroup"]
    group = groups[main - 1] if 1 <= main <= len(groups) else {"gems": []}
    described: dict[str, Any] = {
        "name": calculated.get("name"),
        "links": [gem["name"] for gem in group["gems"] if gem["enabled"]],
    }
    if calculated.get("disabled"):
        described["disabled"] = calculated.get("disableReason") or True
    if calculated.get("minion"):
        # Minions that do not stay have to be summoned again and again.
        described["minions"] = (
            "permanent" if calculated.get("permanentMinion") else "temporary"
        )
    return described


def _has_defy_mana_exception(
    engine: Engine, skills: dict[str, Any], main_skill: dict[str, Any]
) -> bool:
    if (
        engine.game != "poe2"
        or not main_skill["name"]
        or main_skill.get("disabled")
        or "Defy II" not in skills.get("appliedSupports", ())
        or not engine.modifier_inputs(["condition:Surrounded"])["condition:Surrounded"]
    ):
        return False
    tooltip = engine.gem_tooltip("Defy II", support=True)
    return any(
        row.get("unsupported") and row["text"] == _DEFY_MANA_EXCEPTION
        for stat_set in tooltip["statSets"]
        for row in stat_set["stats"]
    )


def _other_skills(skills: dict[str, Any]) -> list[list[str]]:
    others = []
    for index, group in enumerate(skills["groups"], start=1):
        gems = [gem["name"] for gem in group["gems"] if gem["enabled"]]
        if index != skills["mainSocketGroup"] and group["enabled"] and gems:
            others.append(gems)
    return others


def _worn(slot: dict[str, Any]) -> bool:
    """Whether what the slot holds counts: a weapon swap and an unallocated socket do not."""
    return "item" in slot and bool(slot["active"])


def _items(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items = []
    for slot in slots:
        if not _worn(slot) or slot["kind"] in ("flask", "charm"):
            continue
        item = slot["item"]
        described = {
            "slot": slot["name"],
            "name": item["name"],
            "rarity": item["rarity"],
            "kind": slot["kind"],
        }
        if item["unsupportedLines"]:
            described["unmodelled"] = item["unsupportedLines"]
        items.append(described)
    return items


def _charms(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """PoE2 참(Charm 1..3) 슬롯의 장착·활성 상태를 기록한다."""
    charms = []
    for slot in slots:
        if slot["kind"] != "charm" or "item" not in slot:
            continue
        item = slot["item"]
        charms.append(
            {
                "slot": slot["name"],
                "name": item["name"],
                "inUse": bool(slot.get("flaskActive")),
                "applied": bool(slot.get("flaskApplied")),
            }
        )
    return charms


def _support_family_conflicts(skills: dict[str, Any]) -> list[dict[str, Any]]:
    """PoE2 동일 스킬 그룹 내에서 gemFamily가 겹쳐 덮어쓰이는 보조 젬 충돌을 수집한다."""
    conflicts: list[dict[str, Any]] = []
    for group in skills.get("groups", ()):
        if not group.get("enabled", True):
            continue
        by_family: dict[str, list[str]] = {}
        for gem in group.get("gems", ()):
            if not gem.get("enabled", True) or not gem.get("support"):
                continue
            for family in gem.get("gemFamily") or ():
                by_family.setdefault(family, []).append(gem["name"])
        for family, names in sorted(by_family.items()):
            if len(names) > 1:
                conflicts.append(
                    {
                        "group": group["index"],
                        "family": family,
                        "gems": names,
                    }
                )
    return conflicts


def _lineage_limits(skills: dict[str, Any]) -> dict[str, Any]:
    """PoE2 Lineage 보조 젬의 캐릭터 전체 MaxLineageCount 초과 여부를 집계한다."""
    limit = int(skills.get("maxLineageCount") or 1)
    counts: dict[str, list[int]] = {}
    for group in skills.get("groups", ()):
        if not group.get("enabled", True):
            continue
        for gem in group.get("gems", ()):
            if gem.get("enabled", True) and gem.get("support") and gem.get("isLineage"):
                counts.setdefault(gem["name"], []).append(group["index"])
    exceeded = [
        {"name": name, "count": len(groups), "limit": limit, "groups": groups}
        for name, groups in sorted(counts.items())
        if len(groups) > limit
    ]
    return {"limit": limit, "exceeded": exceeded}


@dataclass(frozen=True)
class _GemFacts:
    """What the PoE2 gem audit reads about one catalogue gem."""

    #: "item" or "tree" when only equipment or a passive grants the skill.
    granted_by: str | None
    #: The character level each gem level requires.
    character_levels: Mapping[int, int]


#: A worker loads PoB's gem catalogue once, so a PoB release's catalogue never changes in a
#: running process. Reading it costs about 50 ms and 1.1 MB of JSON; the web editor described
#: every state it built and read it each time.
_GEM_FACTS: dict[tuple[str, str, int], Mapping[tuple[str, bool], _GemFacts]] = {}
_GEM_FACTS_LOCK = Lock()


def _poe2_gem_facts(engine: Engine) -> Mapping[tuple[str, bool], _GemFacts]:
    """The audit's read-only view of the gem catalogue, read once per PoB release."""
    info = engine.info
    key = (engine.game, str(info["pobVersion"]), int(info["counts"]["gems"]))
    facts = _GEM_FACTS.get(key)
    if facts is not None:
        return facts
    with _GEM_FACTS_LOCK:
        facts = _GEM_FACTS.get(key)
        if facts is None:
            listed: dict[tuple[str, bool], list[dict[str, Any]]] = {}
            for gem in engine.gems(types=True, requirements=True):
                listed.setdefault((gem["name"], bool(gem.get("support"))), []).append(
                    gem
                )
            facts = MappingProxyType(
                {name: _facts_of_name(gems) for name, gems in listed.items()}
            )
            _GEM_FACTS[key] = facts
    return facts


def _facts_of_name(gems: list[dict[str, Any]]) -> _GemFacts:
    """One name's facts, whatever order the catalogue lists its entries in.

    PoE2 lists some names twice: Spark and Ember Fusillade are gems and also skills an item
    grants. A gem with the name can be socketed, so the name is no granted skill, and its
    level requirements are the gem's.
    """
    socketable = [
        gem for gem in gems if not gem.get("fromItem") and not gem.get("fromTree")
    ]
    if socketable:
        granted_by = None
    elif any(gem.get("fromItem") for gem in gems):
        granted_by = "item"
    else:
        granted_by = "tree"
    source = (socketable or gems)[0]
    return _GemFacts(
        granted_by=granted_by,
        character_levels=MappingProxyType(
            {
                int(entry["level"]): int(entry["character"])
                for entry in source.get("requirements", ())
                if "level" in entry and "character" in entry
            }
        ),
    )


def _poe2_gem_audit(
    engine: Engine, skills: dict[str, Any], character_level: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """PoE2 수동 스킬 그룹에 불법 추가된 아이템·트리 부여 스킬 및 캐릭터 레벨 초과 젬을 감사한다."""
    manual_granted: list[dict[str, Any]] = []
    level_violations: list[dict[str, Any]] = []
    groups = [
        group
        for group in skills.get("groups", ())
        if group.get("enabled", True) and not group.get("source")
    ]
    if not groups:
        return manual_granted, level_violations
    catalogue = _poe2_gem_facts(engine)
    for group in groups:
        for gem in group.get("gems", ()):
            if (
                not gem.get("enabled", True)
                or gem.get("sourceSlot")
                or gem.get("sourcePassive")
            ):
                continue
            facts = catalogue.get((gem["name"], bool(gem.get("support"))))
            if facts is None:
                continue
            if facts.granted_by is not None:
                manual_granted.append(
                    {
                        "group": group["index"],
                        "name": gem["name"],
                        "origin": facts.granted_by,
                    }
                )
            gem_level = int(gem.get("level") or 1)
            required_level = facts.character_levels.get(gem_level)
            if required_level is not None and required_level > character_level:
                level_violations.append(
                    {
                        "group": group["index"],
                        "name": gem["name"],
                        "level": gem_level,
                        "requiredLevel": required_level,
                    }
                )
    return manual_granted, level_violations


def empty_equipment_slots(
    slots: list[dict[str, Any]], *, game: GameId | None = None
) -> list[str]:
    """Active equipment slots still available, respecting the active two-handed weapon."""
    allowed: set[str] | None = None
    if game == "poe2":
        profile = get_profile("poe2")
        # PoE2 기본 착용 슬롯과 활성 무기 세트(스왑, Manifold Master로 열리는 세트 III)만
        # 일반 빈 슬롯으로 검사한다(인커전 Arm 1/2, Leg 1/2 제외).
        allowed = {
            *profile.equipment_slots,
            "Weapon 1 Swap",
            "Weapon 2 Swap",
            "Weapon 1 Set 3",
            "Weapon 2 Set 3",
        }
    empty = [
        slot["name"]
        for slot in slots
        if slot["kind"] == "equipment"
        and slot["active"]
        and "item" not in slot
        and (allowed is None or slot["name"] in allowed)
    ]
    for slot in slots:
        if (
            slot["active"]
            and slot["name"] in ("Weapon 1", "Weapon 1 Swap", "Weapon 1 Set 3")
            and slot.get("item", {}).get("type") in _BOTH_HANDS
        ):
            offhand = slot["name"].replace("Weapon 1", "Weapon 2")
            empty = [name for name in empty if name != offhand]
    return empty


def _flasks(engine: Engine, slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    flasks = []
    for slot in slots:
        if slot["kind"] != "flask" or "item" not in slot:
            continue
        detail = engine.get_item(slot["name"])["item"]
        lines = [
            *detail["implicits"],
            *detail["explicits"],
            *detail["unsupportedLines"],
        ]
        flasks.append(
            {
                "slot": slot["name"],
                "name": detail["name"],
                # A tincture goes into a flask slot too; it is no flask, and the numbers with the
                # flasks not in use keep it as it is.
                "tincture": slot["item"]["type"] == _TINCTURE,
                # The box ticked, and whether the calculation counts the flask: Mageblood applies
                # magic utility flasks whatever their boxes say.
                "inUse": slot["flaskActive"],
                "applied": slot["flaskApplied"],
                "minUptime": slot["minUptime"],
                "avgUptime": slot["avgUptime"],
                "flaskSustained": slot["flaskSustained"],
                "preventsChaosBypass": bool(detail.get("preventsChaosBypass")),
                # What the flask itself says about being used without a key press.
                "useLines": sorted(
                    {line for line in lines if line.startswith(_USE_LINE_STARTS)}
                ),
            }
        )
    return flasks


def chaos_guard_flasks(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Applied flask slots whose parsed modifiers keep chaos damage on energy shield."""
    return [
        slot
        for slot in slots
        if slot.get("flaskApplied") and slot.get("item", {}).get("preventsChaosBypass")
    ]


def temporary_flask_slots(
    slots: Iterable[dict[str, Any]], pinned_slots: Collection[str] = ()
) -> list[str]:
    """Ticked, equipped flasks whose effect requires the checkbox, apart from the caller's pins.

    PoE2 참(Charm 1..3)도 포함한다. 참은 조건을 만족할 때 몇 초간만 효과가 있으므로, 상자를 켠 참이
    채운 저항·면역도 플라스크와 마찬가지로 "켜 둔 동안"의 수치로 본다.
    """
    return [
        s["name"]
        for s in slots
        if s["kind"] in ("flask", "charm")
        and s.get("flaskActive")
        and "item" in s
        and s["item"]["type"] != _TINCTURE
        and not s.get("flaskPermanent")
        and s["name"] not in pinned_slots
    ]


def _unmodelled(unsupported: dict[str, Any]) -> dict[str, list[str]]:
    return {
        "items": [
            f"{entry['slot']}: {line}"
            for entry in unsupported["items"]
            for line in entry["lines"]
        ],
        "passives": sorted(
            {
                f"{entry['name']}: {line}"
                for entry in unsupported["passives"]
                for line in entry["lines"]
            }
        ),
        "gems": [
            f"{entry['gem']}: {entry['message']}" for entry in unsupported["gems"]
        ],
    }


def _assumed_options(config: dict[str, Any]) -> list[str]:
    """The options of a configuration that assume something about the fight.

    Switching a limit of the game off is among them: it is no way of counting.
    """
    return sorted(
        option
        for option in config
        if option not in _CHARACTER_OPTIONS and not _counting(option)
    )


def _counting(option: str) -> bool:
    """Whether an option says how Path of Building is to count."""
    return option in _COUNTING_OPTIONS or option.endswith("Mode")


def _like_for_like(config: dict[str, Any]) -> dict[str, Any]:
    """The changes that leave nothing assumed and count as every build is counted."""
    reset = {option: None for option in config if option not in _CHARACTER_OPTIONS}
    return {**reset, **COUNTED_ALIKE}


def nothing_assumed(config: dict[str, Any]) -> dict[str, Any]:
    """The what-if case (``Engine.what_if``) that puts a build on the basis builds are compared on
    (``LIKE_FOR_LIKE``). ``config`` is what the build's configuration changed, as a description
    keeps it (``profile["config"]``)."""
    return {"config": _like_for_like(config), "customMods": False}


def _assumptions(
    engine: Engine, config: dict[str, Any], stats: dict[str, float]
) -> list[dict[str, Any]]:
    """The assumptions the numbers owe the most to: what each one alone is worth.

    Every option is put back to its default by itself. ``damage`` and ``hitPool`` are the shares
    of the build's damage and effective hit pool that go with it.
    """
    assumed = _assumed_options(config)
    if not assumed:
        return []
    answer = engine.what_if(
        [{"config": {option: None}} for option in assumed],
        stats=_DEPENDENT,
        full_dps=_counts_several_skills(stats),
    )
    worth = []
    for option, outcome in zip(assumed, answer["results"]):
        without = outcome["stats"]
        entry = {"option": option, "value": config[option]}
        for name, stat in (("damage", damage_stat(stats)), ("hitPool", "TotalEHP")):
            share = share_lost(stats, without, stat)
            if share is not None:
                entry[name] = round(share, 4)
        if (
            max(abs(entry.get("damage", 0)), abs(entry.get("hitPool", 0)))
            >= _WORTH_KEEPING
        ):
            worth.append(entry)
    worth.sort(
        key=lambda entry: (
            -max(abs(entry.get("damage", 0)), abs(entry.get("hitPool", 0)))
        )
    )
    return worth[:_MOST_ASSUMPTIONS]


def _counts_several_skills(stats: dict[str, float]) -> bool:
    """Whether the build has the sum Path of Building calls Full DPS."""
    return stats.get("FullDPS", 0) > 0


def share_lost(stats: dict[str, Any], other: dict[str, Any], stat: str) -> float | None:
    """The share of a number that is gone in ``other``; None where no share can be given.

    That is where the build has none of it to begin with, and where Path of Building counts
    either side as boundless (a hit pool behind full block, say).
    """
    base, changed = stats.get(stat, 0), other.get(stat, 0)
    if not all(isinstance(value, (int, float)) for value in (base, changed)):
        return None
    if base <= 0 or not math.isfinite(base) or not math.isfinite(changed):
        return None
    return 1 - changed / base


def _circumstances(
    engine: Engine,
    slots: list[dict[str, Any]],
    config: dict[str, Any],
    has_custom_mods: bool,
    stats: dict[str, float],
) -> dict[str, dict[str, float]]:
    """The build's numbers when its flasks, its configuration, its custom modifiers or its luck
    are taken away.

    ``nothingAssumed`` is the basis builds are compared on, so every build has it, one that
    assumes nothing included: it is counted as every other build is, and without the modifiers
    added by hand.
    Full DPS is among them only for a build that has one: it costs a calculation per skill.
    """
    in_use = temporary_flask_slots(slots)
    cases: dict[str, dict[str, Any]] = {"afterBeingHit": {"config": AFTER_BEING_HIT}}
    if in_use or any(
        slot.get("flaskActive") and slot.get("flaskPermanent") for slot in slots
    ):
        cases["flasksNotInUse"] = {"flasks": {slot: False for slot in in_use}}
    if has_custom_mods:
        cases["withoutCustomMods"] = {"customMods": False}
    cases["nothingAssumed"] = nothing_assumed(config)
    answer = engine.what_if(
        list(cases.values()),
        stats=CIRCUMSTANCE_STATS,
        full_dps=_counts_several_skills(stats),
    )
    results = {
        name: outcome["stats"] for name, outcome in zip(cases, answer["results"])
    }
    guards = {
        s["name"]: False for s in chaos_guard_flasks(slots) if s["minUptime"] < 100
    }
    if guards:
        results["withoutUnsustainedChaosFlasks"] = engine.what_if(
            [{"flasks": guards}],
            stats=["ChaosEnergyShieldBypass", "ChaosMaximumHitTaken"],
        )["results"][0]["stats"]
    return results
