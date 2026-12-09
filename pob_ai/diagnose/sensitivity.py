"""Marginal returns on a fixed, configured PoB character."""

from __future__ import annotations

from dataclasses import dataclass
from math import isclose, isfinite
from typing import Any

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.validate import DAMAGE_STATS, damage_stat, share_lost

_DEFENCES = (
    "+500 to maximum Life",
    "30% increased maximum Life",
    "+500 to maximum Energy Shield",
    "30% increased maximum Energy Shield",
    "+3000 to Armour",
    "+3000 to Evasion Rating",
)
_MANA = ("ManaRegenRecovery", "NetManaRegen", "ManaLeechGainRate", "ManaPerSecondCost")
_SCENARIO_STATS = (
    "TotalEHP",
    "PhysicalMaximumHitTaken",
    "EffectiveMovementSpeedMod",
    "ManaRegenRecovery",
    "EnergyShieldRechargeDelay",
    "EnergyShield",
    "ShockStackCount",
    "CurrentShock",
    "CurrentChill",
    "ElusiveEffectMod",
    "FortificationStacks",
    "SpiritInfusions",
)
_SURROUNDED_EXTRA_STATS = (
    "AilmentThreshold",
    "StunThreshold",
    "DeflectionRating",
    "DeflectChance",
    "BlockChance",
    "SpellBlockChance",
    "Accuracy",
    "MainHand.Accuracy",
    "OffHand.Accuracy",
    "HitChance",
    "LifeRegenRecovery",
)
_SURROUNDED_UTILITY = ("EffectiveMovementSpeedMod", *_SURROUNDED_EXTRA_STATS)


@dataclass(frozen=True)
class _Scenario:
    kind: str
    config: dict[str, bool | int]
    condition: str
    label: str | None = None
    surrounded: dict[str, Any] | None = None


def _probes(game: GameId, minions: bool) -> tuple[str, ...]:
    specific: tuple[str, ...]
    if game == "poe2":
        critical = (
            "100% increased Critical Hit Chance",
            "30% increased Critical Damage Bonus",
        )
        skill_levels = "+2 to Level of all Skills"
        specific = ("+500 to Deflection Rating", "+20 to Spirit")
    else:
        critical = (
            "100% increased Critical Strike Chance",
            "+30% to Critical Strike Multiplier",
        )
        skill_levels = "+2 to Level of all Skill Gems"
        specific = ("+20% chance to Suppress Spell Damage",)
    probes: tuple[str, ...] = (
        "100% increased Damage",
        "20% more Damage",
        "20% increased Attack and Cast Speed",
        *critical,
        "Damage Penetrates 15% Elemental Resistances",
        skill_levels,
        "+500 to Accuracy Rating",
        *_DEFENCES,
        *specific,
        "+5% to all maximum Elemental Resistances",
        "Regenerate 50 Mana per second",
    )
    if minions:
        probes += (
            "Minions deal 100% increased Damage",
            "Minions deal 20% more Damage",
            "Minions have 20% increased Attack and Cast Speed",
            *(f"Minions have {line}" for line in critical),
            "Minions Penetrate 15% Elemental Resistances",
            "Minions have +500 to Accuracy Rating",
        )
    return probes


def _gain(base: dict[str, Any], changed: dict[str, Any], stat: str) -> float | None:
    loss = share_lost(base, changed, stat)
    return -loss if loss is not None else None


def _mana_margin(stats: dict[str, Any]) -> float | None:
    regen = stats.get("NetManaRegen", stats.get("ManaRegenRecovery"))
    if regen is None:
        return None
    return regen + stats.get("ManaLeechGainRate", 0) - stats.get("ManaPerSecondCost", 0)


def _active_shocks(stats: dict[str, Any]) -> int:
    # PoB still outputs the selected stack count when the target is unshocked.
    return (
        int(stats.get("ShockStackCount", 0)) if stats.get("CurrentShock", 0) > 0 else 0
    )


def _scenarios(
    game: GameId,
    current: dict[str, Any],
    inputs: dict[str, Any],
    settings: dict[str, Any],
    *,
    fortify_support: bool,
) -> list[_Scenario]:
    scenarios = []
    if game == "poe2":
        shocks = _active_shocks(current)
        if (
            "ShockStackCount" in current
            and shocks < 2
            and not (shocks and "ShockStacks" in settings)
        ):
            scenarios.append(
                _Scenario(
                    "shock_stacks",
                    {"conditionEnemyShocked": True, "ShockStacks": 2},
                    "Use two shock stacks only if the build can maintain them on the target.",
                )
            )
        if inputs["effect:ChillCanStack"] and (
            not current.get("CurrentChill") or "ChillStacks" not in settings
        ):
            scenarios.append(
                _Scenario(
                    "chill_stacks",
                    {"conditionEnemyChilled": True, "ChillStacks": 2},
                    "Use two chill stacks only if the build can maintain them on the target.",
                )
            )
        if (
            inputs["condition:CanHaveTailwind"]
            and not inputs["count:Tailwind"]
            and "multiplierTailwind" not in settings
        ):
            scenarios.append(
                _Scenario(
                    "tailwind",
                    {"multiplierTailwind": 1},
                    "One Tailwind stack is a comparison. Use the count you actually retain.",
                )
            )
        if (
            inputs["effect:EldritchEmpowerment"]
            and inputs["type:Spell"]
            and current.get("EnergyShield", 0) > 0
            and not settings.get("eldritchEmpowermentSacrifice")
        ):
            scenarios.append(
                _Scenario(
                    "eldritch_empowerment",
                    {"eldritchEmpowermentSacrifice": True},
                    "Compare only when you can pay the Energy Shield sacrifice on the cast.",
                )
            )
    elif (
        inputs["condition:CanGainSpiritInfusion"]
        and inputs["type:Spell"]
        and inputs["type:Channel"]
        and "overrideSpiritInfusion" not in settings
        and not current.get("SpiritInfusions", 0)
    ):
        scenarios.append(
            _Scenario(
                "spirit_infusion",
                {"overrideSpiritInfusion": 1},
                "One Spirit Infusion is a comparison. Use the count your channelled spell maintains.",
            )
        )

    if (
        inputs["condition:CanHaveSoulEater"]
        and not inputs["count:SoulEaterStack"]
        and "multiplierSoulEater" not in settings
    ):
        scenarios.append(
            _Scenario(
                "soul_eater",
                {"multiplierSoulEater": 1},
                "One eaten soul is a comparison. Use the count you can gain in this encounter.",
            )
        )
    if inputs["condition:CanBeElusive"] and not (
        current.get("ElusiveEffectMod", 0) or settings.get("buffElusive")
    ):
        scenarios.append(
            _Scenario(
                "elusive",
                {"buffElusive": True},
                "The comparison uses PoB's average Elusive effect while the buff is active.",
            )
        )
    # PoE1 keeps the Fortify Support's on-hit generation separate from its checkbox.
    # Check the applied support before forcing a one-stack comparison.
    fortification = max(1, int(inputs["base:MinimumFortification"]))
    if fortify_support:
        scenarios.append(
            _Scenario(
                "fortification",
                {"buffFortification": True, "overrideFortification": fortification},
                "One Fortification stack is a comparison. Use the count your hits sustain on this target.",
            )
        )
    elif (
        current.get("FortificationStacks", 0) > fortification
        and not inputs["effect:Condition:HaveMaxFortification"]
        and not settings.get("overrideFortification")
        and not settings.get("buffFortification")
    ):
        scenarios.append(
            _Scenario(
                "fortification",
                {"overrideFortification": fortification},
                "Compare current Fortification with a lower stack count before assuming full uptime.",
            )
        )

    return scenarios


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and isfinite(value)


def _changed(before: Any, after: Any) -> bool:
    return (
        _finite_number(before)
        and _finite_number(after)
        and not isclose(before, after, abs_tol=1e-9)
    )


def _effective(
    scenario: _Scenario, base: dict[str, Any], after: dict[str, Any]
) -> bool:
    if scenario.kind == "shock_stacks":
        return _active_shocks(after) >= 2
    if scenario.kind == "chill_stacks":
        return after.get("CurrentChill", 0) > base.get("CurrentChill", 0)
    return any(
        _changed(base[key], after[key])
        for key in base.keys() & after.keys()
        if key not in _SURROUNDED_EXTRA_STATS or scenario.kind == "surrounded"
    ) or (scenario.kind == "elusive" and after.get("ElusiveEffectMod", 0) > 0)


def combat_configuration_hints(engine: Engine) -> list[dict[str, Any]]:
    """Measure independent scenario settings for an existing native combat capability."""
    inputs = engine.modifier_inputs(
        [
            "effect:ChillCanStack",
            "effect:EldritchEmpowerment",
            "condition:CanHaveTailwind",
            "condition:CanHaveSoulEater",
            "condition:CanBeElusive",
            "condition:CanGainSpiritInfusion",
            "effect:Condition:HaveMaxFortification",
            "count:Tailwind",
            "count:SoulEaterStack",
            "base:MinimumFortification",
            "type:Spell",
            "type:Channel",
            "type:Melee",
        ]
    )
    evaluation = engine.evaluate((*DAMAGE_STATS, *_SCENARIO_STATS))
    current = evaluation["stats"]
    settings = engine.get_config()["values"]
    fortify_support = (
        engine.game == "poe1"
        and inputs["type:Melee"]
        and not evaluation["mainSkill"]["disabled"]
        and not (
            current.get("FortificationStacks") or settings.get("buffFortification")
        )
        and "Fortify" in engine.get_skills(applied_supports=True)["appliedSupports"]
    )
    scenarios = _scenarios(
        engine.game, current, inputs, settings, fortify_support=fortify_support
    )
    for check in engine.config_condition_checks():
        surrounded = check.get("surrounded")
        scenarios.append(
            _Scenario(
                "surrounded" if surrounded is not None else "conditional_effect",
                {check["var"]: True},
                "Use this comparison only when the stated combat condition is met.",
                check["label"],
                surrounded,
            )
        )
    if not scenarios:
        return []
    metric = damage_stat(current)
    surrounded_stats = (
        _SURROUNDED_EXTRA_STATS
        if any(s.surrounded is not None for s in scenarios)
        else ()
    )
    batch = engine.what_if(
        [{"config": scenario.config} for scenario in scenarios],
        stats=(metric, *_SCENARIO_STATS, *surrounded_stats),
        full_dps=metric == "FullDPS" and current.get(metric, 0) > 0,
    )
    base = batch["base"]["stats"]
    hints = []
    for scenario, result in zip(scenarios, batch["results"], strict=True):
        after = result["stats"]
        if not _effective(scenario, base, after):
            continue
        hint: dict[str, Any] = {
            "kind": scenario.kind,
            "test_config": scenario.config,
            "damage_stat": metric,
            "damage_gain": _gain(base, after, metric),
            "ehp_gain": _gain(base, after, "TotalEHP"),
            "condition": scenario.condition,
        }
        if scenario.label is not None:
            hint["label"] = scenario.label
        if scenario.kind == "shock_stacks":
            hint.update(
                current_stacks=_active_shocks(base),
                compared_stacks=_active_shocks(after),
            )
        if scenario.kind == "chill_stacks":
            hint.update(
                current_chill=base.get("CurrentChill", 0),
                compared_chill=after["CurrentChill"],
            )
        if scenario.kind == "fortification":
            hint.update(
                current_stacks=base.get("FortificationStacks", 0),
                compared_stacks=after["FortificationStacks"],
            )
        if scenario.surrounded is not None:
            hint["surrounded"] = scenario.surrounded
            hint["utility_changes"] = {
                key: {"before": base[key], "after": after[key]}
                for key in _SURROUNDED_UTILITY
                if _changed(base.get(key), after.get(key))
            }
            regen_before, regen_after = (
                base.get("LifeRegenRecovery"),
                after.get("LifeRegenRecovery"),
            )
            if _finite_number(regen_before) and _finite_number(regen_after):
                hint["life_regen_delta"] = regen_after - regen_before
        hints.append(hint)
    return hints


def probe_sensitivity(engine: Engine) -> dict[str, Any]:
    """Measure every probe in one batch, with the original config, flasks and main damage metric."""
    evaluation = engine.evaluate(DAMAGE_STATS)
    metric = damage_stat(evaluation["stats"])
    probes = _probes(engine.game, bool(evaluation["mainSkill"].get("minion")))
    batch = engine.what_if(
        [{"extraMods": [line]} for line in probes],
        stats=(metric, "TotalEHP", "PhysicalMaximumHitTaken", *_MANA),
        full_dps=metric == "FullDPS" and evaluation["stats"].get(metric, 0) > 0,
    )
    base = batch["base"]["stats"]
    margin = _mana_margin(base)
    rows: list[dict[str, Any]] = []
    for line, result in zip(probes, batch["results"], strict=True):
        stats = result["stats"]
        changed_margin = _mana_margin(stats)
        rows.append(
            {
                "line": line,
                "damage_gain": _gain(base, stats, metric),
                "ehp_gain": _gain(base, stats, "TotalEHP"),
                "phys_max_hit_gain": _gain(base, stats, "PhysicalMaximumHitTaken"),
                "mana_margin_delta": changed_margin - margin
                if changed_margin is not None and margin is not None
                else None,
            }
        )

    def ranked(field: str) -> list[str]:
        valid = [row for row in rows if row[field] is not None]
        return [
            row["line"] for row in sorted(valid, key=lambda r: r[field], reverse=True)
        ]

    return {
        "damage_stat": metric,
        "baseline": base,
        "mana_margin": margin,
        "probes": rows,
        "offence": ranked("damage_gain"),
        "defence": ranked("ehp_gain"),
        "physical_hit": ranked("phys_max_hit_gain"),
        "sustain": ranked("mana_margin_delta"),
    }
