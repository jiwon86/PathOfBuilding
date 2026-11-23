"""Judging finished builds: can this be played as it was calculated, and how does it stand next to
real characters?

    from pob_ai.validate import describe, judge

    profile = describe(engine)          # what the build is, read from the engine once
    findings = judge(profile)           # errors, cautions and notes

Only ``describe`` needs an engine. A description is plain data, so the rules and the comparison
work on characters that were described long ago as well, as long as the same version of the
description made them (``DESCRIPTION_VERSION``).
"""

from .compare import COMPARED, compare, comparison_findings, peers_in_words, similar
from .profile import (
    CIRCUMSTANCE_STATS,
    DESCRIPTION_VERSION,
    LIKE_FOR_LIKE,
    STATS,
    damage,
    damage_stat,
    describe,
    nothing_assumed,
    share_lost,
)
from .rules import CAUTION, ELEMENTAL_RESISTANCE, ERROR, NOTE, Finding, judge, passes

__all__ = [
    "CAUTION",
    "CIRCUMSTANCE_STATS",
    "COMPARED",
    "DESCRIPTION_VERSION",
    "ELEMENTAL_RESISTANCE",
    "ERROR",
    "Finding",
    "LIKE_FOR_LIKE",
    "NOTE",
    "STATS",
    "compare",
    "comparison_findings",
    "damage",
    "damage_stat",
    "describe",
    "judge",
    "nothing_assumed",
    "passes",
    "peers_in_words",
    "share_lost",
    "similar",
]
