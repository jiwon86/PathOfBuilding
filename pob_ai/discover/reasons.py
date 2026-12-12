"""Why a unique fits: what each of its lines is worth on the characters, and what it reacts to.

A line's worth is what the character loses when the unique is put in without that line
(``Engine.item_modifiers`` numbers the lines, a what-if item takes ``without``), judged as the
survey judges: nothing assumed, damage times the square root of the hit pool. What a line reacts
to is read from Path of Building's parse of it: the conditions, multipliers and stats its
modifiers depend on.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Mapping, Sequence

from pob_ai.engine import Engine, EngineCommandError, case_refusal
from pob_ai.ladder import Character
from pob_ai.validate import damage_stat, nothing_assumed

from .uniques import UniqueFit, measured_stats, weighed


@dataclass(frozen=True)
class LineWorth:
    """One explicit line of a unique and what it is worth."""

    index: int
    line: str
    #: The share of the weighed number lost without the line, the median over the characters
    #: using the skill; None where the line cannot be taken out by itself (``note`` says why).
    share: float | None
    #: What its modifiers depend on, in Path of Building's terms ("if enemy Cursed", "per Dex").
    reacts_to: tuple[str, ...]
    note: str = ""


@dataclass(frozen=True)
class Explanation:
    """A fit and what its lines are worth, the line worth most first."""

    fit: UniqueFit
    lines: list[LineWorth]
    #: How many characters using the skill the lines were measured on.
    characters: int
    #: Why there are no lines: the engine cannot put Path of Building's parse of them into words.
    note: str = ""


def explain(
    engine: Engine,
    characters: Sequence[Character],
    code: Callable[[str], str],
    skill: str,
    fits: Sequence[UniqueFit],
    progress: Callable[[str], None] | None = None,
) -> list[Explanation]:
    """What the lines of each of ``fits`` are worth on the characters using ``skill`` that can
    wear it. The engine is left holding the last character measured.
    """
    using = [c for c in characters if c.profile["mainSkill"]["name"] == skill]
    lines: dict[str, list[dict[str, Any]]] = {}
    unreadable: dict[str, str] = {}
    for fit in fits:
        try:
            lines[fit.title] = explicit_lines(engine, {"unique": fit.title})
        except EngineCommandError as error:
            if error.code != "unsupported_modifier":
                raise
            unreadable[fit.title] = error.message
    worth: dict[tuple[str, str], dict[int, list[float]]] = {}
    notes: dict[tuple[str, str], dict[int, str]] = {}
    counted: dict[tuple[str, str], int] = {}
    for number, character in enumerate(using, 1):
        if progress:
            progress(f"{number}/{len(using)}: why")
        engine.import_code(code(character.key))
        for fit in fits:
            if fit.title in unreadable:
                continue
            key = (fit.slot, fit.title)
            shares = _line_shares(
                engine,
                character.profile,
                fit.slot,
                {"unique": fit.title},
                lines[fit.title],
            )
            if shares is None:
                continue
            counted[key] = counted.get(key, 0) + 1
            for index, share in shares.items():
                if isinstance(share, str):
                    notes.setdefault(key, {})[index] = share
                else:
                    worth.setdefault(key, {}).setdefault(index, []).append(share)
    explanations = []
    for fit in fits:
        if fit.title in unreadable:
            explanations.append(
                Explanation(
                    fit, [], 0, f"its lines cannot be read: {unreadable[fit.title]}"
                )
            )
            continue
        key = (fit.slot, fit.title)
        described = [
            _worth(
                line,
                worth.get(key, {}).get(line["index"]),
                notes.get(key, {}).get(line["index"], ""),
            )
            for line in lines[fit.title]
        ]
        explanations.append(Explanation(fit, _by_worth(described), counted.get(key, 0)))
    return explanations


def line_worth(
    engine: Engine, profile: Mapping[str, Any], slot: str, item: Mapping[str, Any]
) -> list[LineWorth] | None:
    """What each explicit line of ``item`` (a unique or raw spec) is worth in ``slot`` on the
    build the engine holds, described by ``profile``, the line worth most first. None where the
    build has nothing to weigh with the item. Raises ``EngineCommandError`` with the code
    ``unsupported_modifier`` for an item whose parse the engine cannot put into words."""
    lines = explicit_lines(engine, item)
    shares = _line_shares(engine, profile, slot, item, lines)
    if shares is None:
        return None
    described = []
    for line in lines:
        share = shares[line["index"]]
        if isinstance(share, str):
            described.append(_worth(line, None, share))
        else:
            described.append(_worth(line, [share], ""))
    return _by_worth(described)


def _worth(
    line: Mapping[str, Any], measured: list[float] | None, note: str
) -> LineWorth:
    return LineWorth(
        index=line["index"],
        line=line["line"],
        share=statistics.median(measured) if measured and not note else None,
        reacts_to=reacts_to(line["modifiers"]),
        note=note,
    )


def _by_worth(lines: list[LineWorth]) -> list[LineWorth]:
    """The line worth most first; lines that could not be measured last."""
    return sorted(
        lines, key=lambda worth: (worth.share is None, -(worth.share or 0), worth.index)
    )


def reacts_to(modifiers: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    """What modifiers depend on, in words, each said once, in the order they come."""
    words: list[str] = []
    for outer in modifiers:
        for modifier in _within(outer):
            for tag in modifier["tags"]:
                word = _tag_words(tag)
                if word and word not in words:
                    words.append(word)
    return tuple(words)


def _within(modifier: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """A modifier and those it carries: what it gives the enemy, minions or an aura
    (``value.mod``), or a socket (``value.value``)."""
    yield modifier
    value = modifier.get("value")
    if not isinstance(value, Mapping):
        return
    for key in ("mod", "value"):
        inner = value.get(key)
        for nested in inner if isinstance(inner, list) else [inner]:
            if isinstance(nested, Mapping) and "tags" in nested:
                yield from _within(nested)


def _tag_words(tag: Mapping[str, Any]) -> str | None:
    kind = tag["type"]
    if kind == "Global":
        # Applies everywhere: no dependence.
        return None
    name = tag.get("var") or "/".join(tag.get("varList") or ())
    unless = tag.get("neg") is True
    if kind == "Condition":
        return f"{'unless' if unless else 'if'} {name}"
    if kind == "ActorCondition":
        return f"{'unless' if unless else 'if'} {tag.get('actor', 'player')} {name}"
    if kind == "Multiplier":
        return f"per {name}"
    if kind == "PerStat":
        return f"per {tag.get('stat') or '/'.join(tag.get('statList') or ())}"
    if kind == "StatThreshold":
        return f"with {tag.get('stat')} at {tag.get('threshold')}"
    if kind == "SkillType":
        # One type, or any of a list.
        types = tag.get("skillType") or "/".join(tag.get("skillTypeList") or ())
        return f"{'not ' if unless else ''}{types} skills"
    if kind == "SkillName":
        return f"{tag.get('skillName')}"
    # Any other kind is named as Path of Building names it.
    return str(kind)


def explicit_lines(engine: Engine, item: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The explicit lines an item spec keeps, numbered as the item without ``without`` numbers
    them: the numbers ``without`` takes."""
    removed = set(item.get("without") or ())
    whole = {name: value for name, value in item.items() if name != "without"}
    return [
        line
        for line in engine.item_modifiers(whole)["lines"]
        if line["kind"] == "explicit" and line["index"] not in removed
    ]


def _line_shares(
    engine: Engine,
    profile: Mapping[str, Any],
    slot: str,
    spec: Mapping[str, Any],
    lines: Sequence[Mapping[str, Any]],
) -> dict[int, float | str] | None:
    """What each line is worth with the item in place on the character the engine holds; None
    where the character has nothing to weigh with it."""
    stat = damage_stat(profile["stats"])
    wanted = measured_stats(stat)
    basis = nothing_assumed(profile["config"])
    full_dps = stat == "FullDPS"
    item = {"slot": slot, **spec}
    (whole,) = (
        outcome["stats"]
        for outcome in engine.what_if(
            [{**basis, "item": item}], stats=wanted, full_dps=full_dps
        )["results"]
    )
    with_it = weighed(whole, stat)
    if with_it is None:
        return None
    shares: dict[int, float | str] = {}
    if not lines:
        return shares
    # Lines the item already goes without stay out.
    removed = sorted(set(spec.get("without") or ()))
    # 줄마다 한 케이스씩 한 배치로 잰다. 한 줄이 거절돼도 나머지 줄은 그대로 잰다.
    outcomes = engine.what_if(
        [
            {**basis, "item": {**item, "without": sorted({*removed, line["index"]})}}
            for line in lines
        ],
        stats=wanted,
        full_dps=full_dps,
        per_case_status=True,
    )["results"]
    for line, outcome in zip(lines, outcomes, strict=True):
        refusal = case_refusal(outcome, expected={"invalid_argument"})
        if refusal is not None:
            # Path of Building puts another option of a group in the place of one taken out
            # (Ralakesh's charges, say): the line cannot be judged by itself.
            shares[line["index"]] = f"cannot be taken out by itself: {refusal}"
            continue
        stats = outcome["stats"]
        without = weighed(stats, stat)
        if without is not None:
            shares[line["index"]] = 1 - without / with_it
        elif isinstance(stats.get(stat), (int, float)) and stats[stat] <= 0:
            # No damage is left without it: the line is all of it.
            shares[line["index"]] = 1.0
        else:
            shares[line["index"]] = "without it the hit pool cannot be weighed"
    return shares
