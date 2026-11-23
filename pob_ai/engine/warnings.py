"""Path of Building's own warnings about a build, and which of them are more than advice."""

from __future__ import annotations

from typing import Iterable

# Advice rather than a defect: the build works as calculated without acting on these.
_ADVISORY_PREFIXES = ("You have eligible items missing an anoint",)


def blocking_warnings(warnings: Iterable[str]) -> list[str]:
    """The warnings that say something in the build does not work as calculated."""
    return [
        warning for warning in warnings if not warning.startswith(_ADVISORY_PREFIXES)
    ]
