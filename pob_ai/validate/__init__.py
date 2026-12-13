"""Judging finished builds: can this be played as it was calculated, and how does it stand next to
real characters?

    from pob_ai.validate import describe, judge

    profile = describe(engine)          # what the build is, read from the engine once
    findings = judge(profile)           # errors, cautions and notes

Only ``describe`` needs an engine. A description is plain data, so the rules and the comparison
work on characters that were described long ago as well, as long as the same version of the
description made them (``DESCRIPTION_VERSION``).
"""

from .cadence import (
    CADENCE_COST_STATS,
    CADENCE_STATS,
    average_skill_cost,
    skill_cadence,
)
from .compare import COMPARED, compare, comparison_findings, peers_in_words, similar
from .passive_refunds import (
    REFUND_UTILITY_STATS,
    passive_refund_reasons,
    passive_utility_losses,
)
from .profile import (
    AFTER_BEING_HIT,
    CIRCUMSTANCE_STATS,
    COUNTED_ALIKE,
    DAMAGE_STATS,
    DESCRIPTION_VERSION,
    ELEMENTS,
    HONEST_COMBAT_CONFIG,
    LIKE_FOR_LIKE,
    RESISTANCE_MECHANICS,
    STATS,
    chaos_guard_flasks,
    damage,
    damage_stat,
    describe,
    empty_equipment_slots,
    honest_combat_config,
    nothing_assumed,
    share_lost,
    temporary_flask_slots,
)
from .rules import CAUTION, ELEMENTAL_RESISTANCE, ERROR, NOTE, Finding, judge, passes
from .skill_coverage import skill_coverage

__all__ = [
    "AFTER_BEING_HIT",
    "CADENCE_COST_STATS",
    "CADENCE_STATS",
    "CAUTION",
    "CIRCUMSTANCE_STATS",
    "COUNTED_ALIKE",
    "DAMAGE_STATS",
    "COMPARED",
    "DESCRIPTION_VERSION",
    "ELEMENTAL_RESISTANCE",
    "ELEMENTS",
    "ERROR",
    "Finding",
    "HONEST_COMBAT_CONFIG",
    "LIKE_FOR_LIKE",
    "NOTE",
    "RESISTANCE_MECHANICS",
    "REFUND_UTILITY_STATS",
    "STATS",
    "average_skill_cost",
    "chaos_guard_flasks",
    "compare",
    "comparison_findings",
    "damage",
    "damage_stat",
    "describe",
    "empty_equipment_slots",
    "honest_combat_config",
    "judge",
    "nothing_assumed",
    "passive_refund_reasons",
    "passive_utility_losses",
    "passes",
    "peers_in_words",
    "share_lost",
    "similar",
    "skill_cadence",
    "skill_coverage",
    "temporary_flask_slots",
]
