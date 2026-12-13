"""Judging a described build: can it be played as it was calculated?

Every rule reads a description (``profile.describe``) and says what it found, in three weights:

- ``error``: the character cannot work as calculated. Real characters do not have these.
- ``caution``: it works as calculated only if something the numbers do not show holds, or it lacks
  what characters usually have. Some real characters have these.
- ``note``: what to know when reading the numbers: how much of them the flasks, the configuration
  and unmodelled lines account for. Nearly every real character has these.

Which weight a rule has was settled on real characters (``python -m pob_ai.ladder judge``): a rule
that real characters break is not an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterator

from pob_ai.engine import blocking_warnings

from .cadence import average_skill_cost
from .profile import LIKE_FOR_LIKE, MIND_OVER_MATTER, damage, damage_stat, share_lost

ERROR, CAUTION, NOTE = "error", "caution", "note"
#: The resistance a character is expected to reach against each element.
ELEMENTAL_RESISTANCE = 75
# A share of a number below which a dependence is not worth a line.
_WORTH_SAYING = 0.05
# How much of the effective hit pool may be gone after the first hit before it is a caution.
_FIRST_HIT_SHARE = 0.15
_COST_WARNING = "You do not have enough "
_MANA_COST_WARNING = f"{_COST_WARNING}Mana to use: "
# The belt whose magic utility flasks apply for good.
_KEEPS_FLASKS_UP = "Mageblood,"
# Path of Building's warnings (Modules/Build.lua, Modules/BuildDisplayStats.lua) about something
# that cannot be as the build has it: more reserved than there is, more gems than sockets, more
# jewels of a kind than allowed.
_CANNOT_BE = (
    "Your unreserved ",
    "You have too many ",
    "You are exceeding jewel limit",
    "You do not meet the ",
    # PoB2: 무기 세트 패시브를 무기 세트 포인트보다 많이 할당함
    # ("You have allocated N too many weapon set 1 passives", Modules/Build.lua).
    "You have allocated ",
)
_ATTRIBUTES = (
    ("Str", "strength", "Strength"),
    ("Dex", "dexterity", "Dexterity"),
    ("Int", "intelligence", "Intelligence"),
    # What every requirement becomes with Crystallised Omniscience (CalcPerform, "ReqOmni").
    ("Omni", "omniscience", "Omniscience"),
)
# Options that switch a limit of the game off in Path of Building, and what then counts.
_LIMITS_OFF = (
    ("ignoreItemDisablers", "items count that the game would disable"),
    ("ignoreJewelLimits", "jewels count beyond the number of them the game allows"),
    (
        "EVBypass",
        "unblocked hits do not bypass energy shield, as Emperor's Vigilance says they do",
    ),
)
_ELEMENTS = (("Fire", "fire"), ("Cold", "cold"), ("Lightning", "lightning"))
# Each pool: what the skill spends from it per second, its regeneration, its net regeneration (less
# what the build does to itself; Path of Building works that out only for a build that damages
# itself) and its leech. Life comes first: it is the pool that cannot run dry.
_RECOVERY = (
    (
        "life",
        "LifePerSecondCost",
        "LifeRegenRecovery",
        "NetLifeRegen",
        "LifeLeechGainRate",
    ),
    (
        "mana",
        "ManaPerSecondCost",
        "ManaRegenRecovery",
        "NetManaRegen",
        "ManaLeechGainRate",
    ),
    (
        "energy shield",
        "ESPerSecondCost",
        "EnergyShieldRegenRecovery",
        "NetEnergyShieldRegen",
        "EnergyShieldLeechGainRate",
    ),
)
# The budgets of points: what a finding calls each, where a description has it, and what Path
# of Building calls it in its warning.
_POOLS = (
    ("passive", "used", "available", "passive"),
    ("ascendancy", "ascendancyUsed", "ascendancyAvailable", "ascendancy"),
    (
        "bloodline",
        "secondaryAscendancyUsed",
        "secondaryAscendancyAvailable",
        "secondary ascendancy",
    ),
)
# How many examples of a kind a finding lists before it only counts.
_EXAMPLES = 6


@dataclass(frozen=True)
class Finding:
    """One thing a rule found: which rule, how much it weighs, and what it is in words."""

    rule: str
    weight: str
    message: str


def judge(
    profile: dict[str, Any], *, effective_interval_sec: float | None = None
) -> list[Finding]:
    """Judge the saved setup, optionally spacing out main-skill payments.

    The live caller accounts for cooldown before passing an interval. Historical
    profiles do not carry cooldowns and retain their original basis by default.
    """
    findings: list[Finding] = []
    for rule in _RULES:
        if rule is _upkeep:
            findings.extend(_upkeep(profile, effective_interval_sec))
        else:
            findings.extend(rule(profile))
    order = {ERROR: 0, CAUTION: 1, NOTE: 2}
    return sorted(findings, key=lambda finding: order[finding.weight])


def passes(findings: list[Finding]) -> bool:
    """Whether a build can be played as calculated: it has no finding that weighs as an error."""
    return not any(finding.weight == ERROR for finding in findings)


# --------------------------------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------------------------------


def _skill(profile: dict[str, Any]) -> Iterator[Finding]:
    skill = profile["mainSkill"]
    name = skill["name"] or "the main skill"
    if skill.get("disabled"):
        reason = skill["disabled"] if isinstance(skill["disabled"], str) else None
        yield Finding(
            "skill", ERROR, f"{name} cannot be used" + (f": {reason}" if reason else "")
        )
    elif damage(profile) <= 0:
        # Real characters have this: a minion skill without its minion chosen in Path of
        # Building, or an aura set as the main skill, shows no damage at all.
        yield Finding(
            "skill",
            CAUTION,
            f"Path of Building shows no damage for {name}; unless it is a skill that deals "
            "none itself (a minion skill needs its minion chosen), the build does not work",
        )


def _points(profile: dict[str, Any]) -> Iterator[Finding]:
    points = profile["points"]
    is_poe2 = profile.get("game") == "poe2"
    for pool, used, available, _ in _POOLS:
        if is_poe2 and pool == "bloodline":
            continue
        if points[used] > points[available]:
            yield Finding(
                "points",
                ERROR,
                f"{points[used]} {pool} points are spent and a level {profile['level']} "
                f"character has {points[available]}",
            )


def _spirit(profile: dict[str, Any]) -> Iterator[Finding]:
    """PoE2 스피릿 점유 초과를 오류로 판정한다."""
    if profile.get("game") != "poe2":
        return
    stats = profile["stats"]
    unreserved = stats.get("SpiritUnreserved", 0)
    if unreserved < 0:
        total = stats.get("Spirit", 0)
        yield Finding(
            "spirit",
            ERROR,
            f"unreserved spirit is {unreserved:.0f} out of {total:.0f} total spirit",
        )


def _lineage_supports(profile: dict[str, Any]) -> Iterator[Finding]:
    """PoE2 Lineage 보조 젬의 캐릭터 전체 MaxLineageCount 초과를 오류로 판정한다."""
    exceeded = (profile.get("lineageLimits") or {}).get("exceeded") or ()
    for entry in exceeded:
        yield Finding(
            "lineage-limit",
            ERROR,
            f"{entry['name']} lineage support is used {entry['count']} times "
            f"(max allowed is {entry['limit']})",
        )


def _manual_granted_skills(profile: dict[str, Any]) -> Iterator[Finding]:
    """PoE2에서 아이템/패시브가 부여하지 않았는데 수동 장착된 부여 전용 스킬을 오류로 판정한다."""
    for entry in profile.get("manualGrantedSkills") or ():
        yield Finding(
            "granted-skill",
            ERROR,
            f"{entry['name']} in skill group {entry['group']} is granted only by an "
            f"{entry['origin']} and cannot be socketed manually",
        )


def _gem_levels(profile: dict[str, Any]) -> Iterator[Finding]:
    """PoE2 수동 젬 레벨이 캐릭터 레벨 요구치를 초과하면 오류로 판정한다."""
    char_level = profile.get("level", 1)
    for entry in profile.get("gemLevelViolations") or ():
        yield Finding(
            "gem-level",
            ERROR,
            f"{entry['name']} level {entry['level']} in skill group {entry['group']} "
            f"requires character level {entry['requiredLevel']} (character is level {char_level})",
        )


def _attributes(profile: dict[str, Any]) -> Iterator[Finding]:
    stats = profile["stats"]
    for stat, name, _ in _ATTRIBUTES:
        have, needed = stats.get(stat, 0), stats.get(f"Req{stat}", 0)
        if have < needed:
            yield Finding(
                "attributes",
                ERROR,
                f"{have:.0f} {name} where the gear and gems ask for {needed:.0f}",
            )


def _said_with_numbers(profile: dict[str, Any], warning: str) -> bool:
    """Whether a rule of its own states what a warning is about, with the numbers.

    Only then is the warning left out. One about an attribute or a budget that the description
    has no numbers for, or other numbers than Path of Building went by, stays.
    """
    stats, points = profile["stats"], profile["points"]
    for stat, _, called in _ATTRIBUTES:
        if warning.startswith(f"You do not meet the {called} requirement"):
            return stats.get(stat, 0) < stats.get(f"Req{stat}", 0)
    for _, used, available, called in _POOLS:
        if warning == f"You have too many {called} points allocated":
            return points[used] > points[available]
    if profile.get("game") == "poe2":
        if warning == "Your unreserved Spirit is negative":
            return stats.get("SpiritUnreserved", 0) < 0
        if " lineage support gems allocated." in warning:
            exceeded = (profile.get("lineageLimits") or {}).get("exceeded") or ()
            return any(
                f"You have too many {entry['name']} lineage support gems" in warning
                for entry in exceeded
            )
    return False


def _pob_warnings(profile: dict[str, Any]) -> Iterator[Finding]:
    main_skill = profile["mainSkill"]
    main = main_skill["name"]
    stats = profile["stats"]
    for warning in blocking_warnings(profile["warnings"]):
        if _said_with_numbers(profile, warning):
            continue
        if warning.startswith(_COST_WARNING) and ":" in warning:
            # "You do not have enough Mana to use: Skill, Other Skill"
            # A skill has to be paid for with every use when it deals its damage itself, or when
            # its minions do not stay (raging spirits, skeletons). A summon whose minions stay,
            # or an aura, may be used once and paid for by other means than what is left.
            skills = [name.strip() for name in warning.split(":", 1)[1].split(",")]
            if (
                warning.startswith(_MANA_COST_WARNING)
                and main_skill.get("defyManaException")
                and skills.count(main) == 1
                and 0 <= stats.get("ManaUnreserved", -1) < stats.get("ManaCost", 0)
            ):
                available, cost = stats["ManaUnreserved"], stats["ManaCost"]
                yield Finding(
                    "conditional-mana-use",
                    CAUTION,
                    f"{main} normally costs {cost:g} mana per use with {available:g} unreserved. "
                    "Defy II allows this skill to be used with insufficient Mana while Surrounded, "
                    "an effect PoB does not model.",
                )
                skills.remove(main)
                if not skills:
                    continue
                warning = _MANA_COST_WARNING + ", ".join(skills)
            again = (
                stats.get("CombinedDPS", 0) > 0
                or main_skill.get("minions") == "temporary"
            )
            weight = ERROR if main in skills and again else CAUTION
        else:
            # What cannot be as the build has it is an error. The rest of what Path of Building
            # warns about (a number above the game's limit, a mechanic that will not work as
            # configured) leaves a character that can be played.
            weight = ERROR if warning.startswith(_CANNOT_BE) else CAUTION
        yield Finding("pob-warning", weight, f"Path of Building warns: {warning}")


# --------------------------------------------------------------------------------------------------
# Cautions
# --------------------------------------------------------------------------------------------------


def _chaos_flask_gap(profile: dict[str, Any]) -> Iterator[Finding]:
    if profile.get("game") == "poe2":
        return
    off = profile["circumstances"].get("withoutUnsustainedChaosFlasks")
    if not off:
        return
    stats = profile["stats"]
    life = stats["LifeUnreserved"]
    low = life <= stats["Life"] * stats["LowLifePercentage"] / 100
    if life >= 250 and not (low and stats["EnergyShield"] > life):
        return
    protected_hit = float(stats["ChaosMaximumHitTaken"])
    exposed_hit = float(off["ChaosMaximumHitTaken"])
    if (
        off["ChaosEnergyShieldBypass"] <= stats["ChaosEnergyShieldBypass"]
        or exposed_hit >= protected_hit
    ):
        return
    for flask in profile["flasks"]:
        if (
            flask.get("preventsChaosBypass")
            and flask["applied"]
            and flask["minUptime"] < 100
        ):
            yield Finding(
                "chaos-flask-uptime",
                CAUTION,
                f"{flask['name']} has {flask['minUptime']:.1f}% minimum and {flask['avgUptime']:.1f}% average boss uptime. "
                f"With {life:.0f} unreserved life, losing flask protection lowers the chaos maximum hit "
                f"from {protected_hit:.0f} to {exposed_hit:.0f}.",
            )


def _returned(stats: dict[str, Any], gross: str, net: str, leech: str) -> float:
    """What a pool gets back per second: its net regeneration where Path of Building works one
    out, else its regeneration, and its leech. The search's default goal counts the same way."""
    return (stats[net] if net in stats else stats.get(gross, 0)) + stats.get(leech, 0)


def _upkeep(
    profile: dict[str, Any], effective_interval_sec: float | None = None
) -> Iterator[Finding]:
    stats = profile["stats"]
    for pool, cost, gross, net, leech in _RECOVERY:
        spent = (
            stats.get(cost, 0)
            if effective_interval_sec is None
            else average_skill_cost(stats, cost, effective_interval_sec)
        )
        recovered = _returned(stats, gross, net, leech)
        if spent > 0 and spent > recovered:
            after = " after what the build does to itself" if net in stats else ""
            if (
                effective_interval_sec is not None
                and stats.get(cost.removesuffix("PerSecondCost") + "Cost", 0) > 0
            ):
                note = (
                    " Defy II's conditional mana permission is outside this estimate."
                    if pool == "mana" and profile["mainSkill"].get("defyManaException")
                    else ""
                )
                yield Finding(
                    "upkeep",
                    CAUTION,
                    f"One main-skill use every {effective_interval_sec:g} s costs "
                    f"{spent:.2f} {pool} per second on average. Regeneration and leech "
                    f"return {recovered:.2f}{after}.{note}",
                )
                continue
            if pool == "mana" and profile["mainSkill"].get("defyManaException"):
                yield Finding(
                    "upkeep",
                    CAUTION,
                    f"PoB estimates a nominal cost of {spent:.0f} mana per second and "
                    f"{recovered:.0f} mana per second from regeneration and leech{after}. "
                    "Defy II's conditional permission to use the skill is outside that estimate.",
                )
                continue
            yield Finding(
                "upkeep",
                CAUTION,
                f"the skill costs {spent:.0f} {pool} per second and regeneration and leech "
                f"return {recovered:.0f}{after}; whatever covers the rest is not in the numbers",
            )


def _degeneration(profile: dict[str, Any]) -> Iterator[Finding]:
    # Path of Building shares what the build does to itself out between energy shield, mana (by
    # Mind over Matter) and life as though no pool ran dry (CalcDefence, "degens"). A pool given
    # more of it than it gets back does run dry, and what it cannot take goes on to the pools
    # behind it. That counts against life where nothing else can take it: the pool would hold
    # without the damage (a drain of its own, The Agnostic's sacrifice say, is no damage and goes
    # nowhere), and for energy shield, no damage is taken from mana before life.
    # Twelve of the first forty real characters damage themselves, and none loses a pool by it.
    stats = profile["stats"]
    if not stats.get("TotalBuildDegen"):
        return
    burned = stats["TotalBuildDegen"]
    mana_takes_damage = any(stats.get(name, 0) > 0 for name in MIND_OVER_MATTER)
    # Path of Building works out all three net regenerations for a build that damages itself.
    life = stats["NetLifeRegen"] + stats.get("LifeLeechGainRate", 0)
    to_life: dict[str, float] = {}
    unsure: dict[str, tuple[float, str]] = {}
    for pool, _, gross, net, leech in _RECOVERY[1:]:
        lost = -(stats[net] + stats.get(leech, 0))
        if stats[gross] - stats[net] <= 0 or lost <= 0:
            continue  # It is given none of the damage, or it holds.
        if stats[gross] + stats.get(leech, 0) < 0:
            unsure[pool] = (
                lost,
                "it drains by more than it regenerates without the damage",
            )
        elif pool == "energy shield" and mana_takes_damage:
            unsure[pool] = (lost, "part of the rest is taken from mana before life")
        else:
            to_life[pool] = lost
    reaching_life = life - sum(to_life.values())
    if reaching_life < 0:
        yield Finding(
            "degeneration",
            ERROR,
            f"the build damages itself by {burned:.0f} per second and loses "
            f"{-reaching_life:.0f} life per second after regeneration and leech"
            + (
                f", counting what {' and '.join(to_life)} cannot take"
                if to_life
                else ""
            ),
        )
        return

    def ran_dry(pool: str, lost: float) -> str:
        return (
            f"the build damages itself by {burned:.0f} per second; {pool} loses {lost:.0f} "
            "per second after regeneration and leech and runs dry"
        )

    for pool, lost in to_life.items():
        yield Finding(
            "degeneration",
            CAUTION,
            ran_dry(pool, lost)
            + f", and life takes the rest and still gains {reaching_life:.0f} per second",
        )
    for pool, (lost, why) in unsure.items():
        yield Finding(
            "degeneration",
            CAUTION,
            ran_dry(pool, lost)
            + f"; {why}, so how much of it reaches life is not worked out (life gains "
            f"{reaching_life:.0f} per second without it)",
        )


def _resistance_exposure(stats: dict[str, Any], element: str) -> str | None:
    # Older descriptions have no conversion data. Keep their original judgement.
    if stats.get(element + "ResistMitigatesHits", 1):
        return ""
    if stats.get(element + "ResistMitigatesDots", 1):
        return " against damage over time"
    return None


def _resistances(profile: dict[str, Any]) -> Iterator[Finding]:
    stats = profile["stats"]
    low = [
        f"{name} {stats.get(f'{stat}Resist', 0):.0f}%{exposure}"
        for stat, name in _ELEMENTS
        if stats.get(f"{stat}Resist", 0) < ELEMENTAL_RESISTANCE
        and (exposure := _resistance_exposure(stats, stat)) is not None
    ]
    if low:
        yield Finding(
            "resistances",
            CAUTION,
            f"below {ELEMENTAL_RESISTANCE}% resistance: {', '.join(low)}",
        )


def _resistances_without_flasks(profile: dict[str, Any]) -> Iterator[Finding]:
    # Three of the first forty real characters keep a resistance at 75% only through a flask. The
    # rule goes by 75%, as the one above does, not by a character's own maximum.
    unticked = profile["circumstances"].get("flasksNotInUse")
    if unticked is None:
        return
    stats = profile["stats"]
    lost = [
        f"{name} {unticked.get(f'{stat}Resist', 0):.0f}%{exposure}"
        for stat, name in _ELEMENTS
        if stats.get(f"{stat}Resist", 0)
        >= ELEMENTAL_RESISTANCE
        > unticked.get(f"{stat}Resist", 0)
        and (exposure := _resistance_exposure(unticked, stat)) is not None
    ]
    if lost:
        yield Finding(
            "resistances-without-flasks",
            CAUTION,
            f"at {ELEMENTAL_RESISTANCE}% or more only while the flasks are up; with their "
            f"in-use boxes unticked: {', '.join(lost)}",
        )
    exposed = [
        name
        for stat, name in _ELEMENTS
        if stats.get(f"{stat}Resist", 0) < ELEMENTAL_RESISTANCE
        and unticked.get(f"{stat}Resist", 0) < ELEMENTAL_RESISTANCE
        and any(
            stats.get(stat + field) == 0 and unticked.get(stat + field) == 1
            for field in ("ResistMitigatesHits", "ResistMitigatesDots")
        )
    ]
    if exposed:
        yield Finding(
            "resistances-without-flasks",
            CAUTION,
            "With temporary flasks off, damage reaches these low resistances: "
            + ", ".join(exposed),
        )


def _first_hit(profile: dict[str, Any]) -> Iterator[Finding]:
    lost = _share_lost(profile, "afterBeingHit", "TotalEHP")
    if lost is not None and lost > _FIRST_HIT_SHARE:
        yield Finding(
            "first-hit",
            CAUTION,
            f"{lost:.0%} of the effective hit pool holds only until the character is hit: "
            "Path of Building counts bonuses for not having been hit recently unless the "
            "configuration says it has been",
        )


def _limits_off(profile: dict[str, Any]) -> Iterator[Finding]:
    for option, what in _LIMITS_OFF:
        if not profile["config"].get(option):
            continue
        owed: dict[str, Any] = next(
            (entry for entry in profile["assumptions"] if entry["option"] == option), {}
        )
        effects = ", ".join(
            f"{name} {-owed[key]:+.0%}"
            for key, name in (("damage", "damage"), ("hitPool", "hit pool"))
            if abs(owed.get(key, 0)) >= _WORTH_SAYING
        )
        yield Finding(
            "limits-off",
            CAUTION,
            f"the configuration switches a limit of the game off ({option}): {what}"
            + (f". With the limit in force: {effects}" if effects else ""),
        )


def _custom_mods(profile: dict[str, Any]) -> Iterator[Finding]:
    lines = profile["customMods"]
    if not lines:
        return
    shown = "; ".join(lines[:_EXAMPLES]) + (
        f"; and {len(lines) - _EXAMPLES} more" if len(lines) > _EXAMPLES else ""
    )
    shares = _lost_shares(profile, "withoutCustomMods")
    counted = f"{len(lines)} modifier{'' if len(lines) == 1 else 's'}"
    yield Finding(
        "custom-mods",
        CAUTION,
        f"the numbers count {counted} added by hand in the configuration, which nothing the "
        f"character wears, allocates or links gives: {shown}"
        + (
            f". Without {'it' if len(lines) == 1 else 'them'}: {shares}"
            if shares
            else ""
        ),
    )


def _support_families(profile: dict[str, Any]) -> Iterator[Finding]:
    """PoE2 동일 스킬 그룹에 같은 gemFamily 보조 젬이 중복 장착된 경우 주의로 알린다."""
    for conflict in profile.get("supportFamilyConflicts") or ():
        yield Finding(
            "support-family",
            CAUTION,
            f"skill group {conflict['group']} has multiple supports from family "
            f"'{conflict['family']}' ({', '.join(conflict['gems'])}); PoB2 supersedes duplicates",
        )


def _charms(profile: dict[str, Any]) -> Iterator[Finding]:
    """PoE2 참(Charm 1..3) 활성 수와 CharmLimit 상한을 점검한다."""
    if profile.get("game") != "poe2":
        return
    charms = profile.get("charms") or []
    limit = int(profile["stats"].get("CharmLimit", 0))
    active = [charm for charm in charms if charm.get("inUse")]
    applied = [charm for charm in charms if charm.get("applied")]
    if limit > 0 and len(active) > limit:
        yield Finding(
            "charms",
            CAUTION,
            f"{len(active)} charms are ticked in use, but this character's charm limit is {limit}",
        )
    elif applied:
        yield Finding(
            "charms",
            NOTE,
            "active charms counted: " + ", ".join(charm["name"] for charm in applied),
        )


def _empty_slots(profile: dict[str, Any]) -> Iterator[Finding]:
    if profile["emptySlots"]:
        yield Finding(
            "empty-slots",
            CAUTION,
            "nothing is worn in: " + ", ".join(profile["emptySlots"]),
        )


# --------------------------------------------------------------------------------------------------
# Notes
# --------------------------------------------------------------------------------------------------


def _flasks(profile: dict[str, Any]) -> Iterator[Finding]:
    # What the calculation applies: a ticked box, or Mageblood keeping a flask up. Tinctures go
    # into flask slots too and are said apart: the numbers without the flasks keep them.
    flasks = [flask for flask in profile["flasks"] if not flask["tincture"]]
    applied = [flask for flask in flasks if flask["applied"]]
    tinctures = [
        flask["name"]
        for flask in profile["flasks"]
        if flask["tincture"] and flask["applied"]
    ]
    active = (
        "The numbers count these tinctures as active, also with the flasks not in use: "
        + ", ".join(tinctures)
        if tinctures
        else ""
    )
    if not applied:
        if profile.get("game") == "poe2":
            if not flasks:
                yield Finding("flasks", NOTE, "no life or mana flask is equipped")
            return
        yield Finding(
            "flasks",
            NOTE,
            (
                "no flask is in use"
                if flasks
                else "the build has no flasks; characters usually owe part of their damage "
                "and defence to them"
            )
            + (f". {active}" if active else ""),
        )
        return
    shares = _lost_shares(profile, "flasksNotInUse")
    described = [
        flask["name"]
        + (f" ({'; '.join(flask['useLines'])})" if flask["useLines"] else "")
        for flask in applied
    ]
    kept_up = any(
        item["name"].startswith(_KEEPS_FLASKS_UP) for item in profile["items"]
    )
    yield Finding(
        "flasks",
        NOTE,
        (f"with the in-use boxes of the flasks unticked: {shares}. " if shares else "")
        + "The numbers count these as up: "
        + ", ".join(described)
        + (
            ". Mageblood is worn, which keeps the magic utility flasks among them up "
            "whatever their boxes say"
            if kept_up
            else ""
        )
        + (f". {active}" if active else ""),
    )


def _assumptions(profile: dict[str, Any]) -> Iterator[Finding]:
    # The basis builds are compared on also counts every build alike, so a build that assumes
    # nothing can owe something to how its numbers were counted.
    shares = _lost_shares(profile, "nothingAssumed")
    if not shares:
        return
    owed = []
    for entry in profile["assumptions"][:_EXAMPLES]:
        effects = ", ".join(
            f"{name} {-entry[key]:+.0%}"
            for key, name in (("damage", "damage"), ("hitPool", "hit pool"))
            if abs(entry.get(key, 0)) >= _WORTH_SAYING
        )
        if effects:
            owed.append(f"{entry['option']}={entry['value']} (without it: {effects})")
    yield Finding(
        "assumptions",
        NOTE,
        f"on the basis builds are compared on ({LIKE_FOR_LIKE}): {shares}."
        + (" What the numbers owe most to: " + ", ".join(owed) if owed else ""),
    )


def _unmodelled(profile: dict[str, Any]) -> Iterator[Finding]:
    lines = [
        line
        for kind in ("items", "passives", "gems")
        for line in profile["unmodelled"][kind]
    ]
    if lines:
        shown = "; ".join(lines[:_EXAMPLES]) + (
            f"; and {len(lines) - _EXAMPLES} more" if len(lines) > _EXAMPLES else ""
        )
        yield Finding(
            "unmodelled",
            NOTE,
            f"{len(lines)} lines are not in the numbers because Path of Building cannot "
            f"model them: {shown}",
        )


# --------------------------------------------------------------------------------------------------


def _share_lost(profile: dict[str, Any], circumstance: str, stat: str) -> float | None:
    """The share of a number that is gone under a circumstance; None when it cannot be told."""
    other = profile["circumstances"].get(circumstance)
    if other is None:
        return None
    return share_lost(profile["stats"], other, stat)


def _lost_shares(profile: dict[str, Any], circumstance: str) -> str:
    """In words, how much damage and effective hit pool a circumstance takes away."""
    offence = damage_stat(profile["stats"])
    parts = []
    for stat, name in ((offence, "damage"), ("TotalEHP", "effective hit pool")):
        lost = _share_lost(profile, circumstance, stat)
        if lost is not None and abs(lost) >= _WORTH_SAYING:
            parts.append(f"{name} {-lost:+.0%}")
    return ", ".join(parts)


_RULES: tuple[Callable[[dict[str, Any]], Iterator[Finding]], ...] = (
    _skill,
    _points,
    _spirit,
    _lineage_supports,
    _manual_granted_skills,
    _gem_levels,
    _attributes,
    _pob_warnings,
    _degeneration,
    _chaos_flask_gap,
    _upkeep,
    _support_families,
    _charms,
    _resistances,
    _resistances_without_flasks,
    _first_hit,
    _limits_off,
    _custom_mods,
    _empty_slots,
    _flasks,
    _assumptions,
    _unmodelled,
)
