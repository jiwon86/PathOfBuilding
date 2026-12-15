"""Numeric capture rules for localized stat dictionaries."""

from __future__ import annotations

import re

INDEXED_SLOT = re.compile(r"\{([0-9]+)\}")


def valid_stat_template(en: str, ko: str) -> bool:
    """Require exactly one translated reference to each English capture."""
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


def indexed_stat_pair(en: str, text: str) -> tuple[str, str] | None:
    """Map the client's numeric slot IDs to left-to-right English captures."""
    if not en or not text or "#" in en or "#" in text:
        return None
    order_en = INDEXED_SLOT.findall(en)
    order_text = INDEXED_SLOT.findall(text)
    positions = {index: pos for pos, index in enumerate(order_en)}
    if len(positions) != len(order_en) or sorted(order_en) != sorted(order_text):
        return None
    if not positions:
        if any(char in en or char in text for char in "{}"):
            return None
        return en, text
    source = INDEXED_SLOT.sub("#", en)
    if order_en == order_text:
        target = INDEXED_SLOT.sub("#", text)
    else:
        target = INDEXED_SLOT.sub(lambda match: f"{{{positions[match[1]]}}}", text)
    return (source, target) if valid_stat_template(source, target) else None
