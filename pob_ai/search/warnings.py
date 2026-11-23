"""Path of Building's own warnings about a build, as far as a search has to respect them."""

from __future__ import annotations

from typing import Iterable

from pob_ai.engine import blocking_warnings


def introduced(before: Iterable[str], after: Iterable[str]) -> list[str]:
    """Blocking warnings that a change brought about."""
    known = set(before)
    return [warning for warning in blocking_warnings(after) if warning not in known]
