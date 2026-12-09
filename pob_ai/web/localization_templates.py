"""Numeric capture rules for the bilingual stat dictionary."""

from __future__ import annotations

import re

INDEXED_SLOT = re.compile(r"\{([0-9]+)\}")


def valid_stat_template(en: str, ko: str) -> bool:
    """Require exactly one Korean reference to each English capture."""
    count = en.count("#")
    if not count or "{" in en or "}" in en:
        return False
    indexes = INDEXED_SLOT.findall(ko)
    remaining = INDEXED_SLOT.sub("", ko)
    if "{" in remaining or "}" in remaining:
        return False
    if indexes:
        return (
            "#" not in ko
            and len(indexes) == count
            and set(indexes) == {str(index) for index in range(count)}
        )
    return ko.count("#") == count
