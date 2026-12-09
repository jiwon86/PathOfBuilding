"""Explore PoB's modifier dependencies before there is a character to optimise."""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Iterator
from copy import deepcopy
from functools import cache
from typing import Any

from pob_ai.engine import Engine

from .errors import DiscoverError


# Families organise the index for browsing. Membership never establishes an interaction.
FAMILIES = {
    "offence": "Damage, accuracy and critical strikes",
    "defence": "Defences and damage taken",
    "resources": "Resource pools, recovery and costs",
    "attributes": "Attributes and requirements",
    "skills": "Skills, supports and delivery",
    "conditions": "Character, enemy and combat conditions",
    "scaling": "Charges, stacks and other counters",
    "settings": "Encounter and configuration assumptions",
    "other": "Other PoB modifiers",
}
SOURCE_KINDS = (
    "skill",
    "support",
    "unique",
    "ascendancy",
    "passive",
    "mastery",
    "config",
)
PARSE_STATES = ("parsed", "unmodelled", "disabled", "gemDescription", "configuration")
_NAMES = {"Str": "Strength", "Dex": "Dexterity", "Int": "Intelligence"}
# Query conveniences. English text, entity names and engine keys use the same unrestricted index.
_KOREAN = {
    "방어도": "armour",
    "회피": "evasion",
    "막기": "block",
    "저항": "resist",
    "생명력": "life",
    "마나": "mana",
    "정신력": "spirit",
    "혈통 보조": "lineage",
    "룬": "rune",
    "에너지 보호막": "energy shield",
    "재생": "regen",
    "흡수": "leech",
    "점유": "reserv",
    "회복": "recover",
    "힘": "strength",
    "민첩": "dexterity",
    "지능": "intelligence",
    "화염": "fire",
    "냉기": "cold",
    "번개": "lightning",
    "카오스": "chaos",
    "물리": "physical",
    "피해": "damage",
    "치명타": "crit",
    "투사체": "projectile",
    "소환수": "minion",
    "토템": "totem",
    "덫": "trap",
    "지뢰": "mine",
    "주문": "spell",
    "공격": "attack",
    "오라": "aura",
    "충전": "charge",
    "중독": "poison",
    "출혈": "bleed",
    "점화": "ignite",
    "감전": "shock",
    "저주": "curse",
    "성소": "shrine",
    "플라스크": "flask",
}
_WORD_BREAK = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_KOREAN_TERM = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, _KOREAN)) + r")(?!\w)")


@cache
def _label(key: str) -> str:
    value = key.partition(":")[2]
    return _NAMES.get(value) or _WORD_BREAK.sub(" ", value).replace("_", " ")


@cache
def _family(key: str) -> str:
    namespace, _, name = key.partition(":")
    if namespace != "stat":
        return {
            "tag": "skills",
            "skillType": "skills",
            "skill": "skills",
            "condition": "conditions",
            "count": "scaling",
            "setting": "settings",
        }[namespace]
    if name in _NAMES or "Attribute" in name or "Requirement" in name:
        return "attributes"
    if re.search(
        "Regen|Recharge|Recoup|Recover|Leech|Cost|Reserv|Mana|Flask|LifeOn", name
    ):
        return "resources"
    if re.search(
        "Armour|Evasion|EnergyShield|Ward|Block|Suppress|Resist|Taken|Avoid|Mitigat|Reduction|Immune|^Life",
        name,
    ):
        return "defence"
    if re.search(
        "Damage|Crit|Speed|Accuracy|Penetrat|HitChance|Stun|Cull|Bleed|Poison|Ignit|Impale|(?:Fire|Cold|Lightning|Physical|Chaos)(?:Min|Max)",
        name,
    ):
        return "offence"
    if re.search(
        "Skill|Support|Gem|Socket|Projectile|Minion|Trap|Mine|Totem|AreaOfEffect|Vaal",
        name,
    ):
        return "skills"
    return "other"


def _round_robin(groups: Iterable[Iterable[int]]) -> Iterator[int]:
    pending = deque(map(iter, groups))
    while pending:
        group = pending.popleft()
        first = next(group, None)
        if first is not None:
            yield first
            pending.append(group)


def _normal(text: str) -> str:
    return " ".join(text.casefold().replace("’", "'").split())


def _setting_topics(option: dict[str, Any]) -> set[str]:
    """References that make a configuration control visible. They do not grant the condition."""
    keys = {"setting:" + option["var"]}
    namespaces = {
        "ifCond": "condition",
        "ifCondTrue": "condition",
        "ifEnemyCond": "condition",
        "ifMinionCond": "condition",
        "ifMult": "count",
        "ifEnemyMult": "count",
        "ifStat": "stat",
        "ifEnemyStat": "stat",
        "ifMod": "stat",
        "ifOption": "setting",
        "ifSkill": "skill",
    }
    for field, value in option["visibility"].items():
        for name in value if isinstance(value, list) else [value]:
            if field == "ifFlag":
                if name.startswith("Condition:"):
                    keys.add("condition:" + name.removeprefix("Condition:"))
                else:
                    keys.add("stat:" + name)
            elif field in namespaces:
                keys.add(namespaces[field] + ":" + name)
    return keys


class InteractionIndex:
    """Static evidence and directed inputs to effects, indexed once per engine version."""

    def __init__(self, engine: Engine) -> None:
        catalogue = engine.modifier_catalogue()
        self.version = {
            "game": engine.game,
            "pobVersion": catalogue["pobVersion"],
            "treeVersion": catalogue["treeVersion"],
        }
        self.sources: Counter[str] = Counter()
        self.unmodelled = 0
        self._without_lines: list[str] = []
        self._rows: list[dict[str, Any]] = []
        self._texts: list[str] = []
        self._keys: list[set[str]] = []
        self._postings: dict[str, list[int]] = defaultdict(list)
        self._connections: dict[tuple[str, str], dict[str, Any]] = {}
        for source in catalogue["sources"]:
            lines = source.pop("lines")
            self.sources[source["kind"]] += 1
            if not lines:
                self._without_lines.append(source["name"])
            for line in lines:
                self._add({**source, **line}, set())
        for gem in engine.gems(types=True):
            if gem["legacy"]:
                continue
            kind = "support" if gem["support"] else "skill"
            self.sources[kind] += 1
            rules = {
                k: gem[k]
                for k in ("skillTypes", "requiresTypes", "excludesTypes", "addsTypes")
                if k in gem
            }
            keys = {"tag:" + tag for tag in gem["tags"]}
            keys.add("skill:" + gem["name"])
            keys.update(
                "skillType:" + t
                for expr in rules.values()
                for t in expr
                if t not in {"AND", "OR", "NOT"}
            )
            self._add(
                {
                    "kind": kind,
                    "name": gem["name"],
                    "tags": gem["tags"],
                    "parse": "unmodelled" if gem["unsupported"] else "gemDescription",
                    "line": gem.get("description", ""),
                    "effects": [],
                    **rules,
                    **{
                        k: gem[k]
                        for k in (
                            "gemFamily",
                            "isLineage",
                            "tier",
                            "fromItem",
                            "fromTree",
                        )
                        if k in gem
                    },
                },
                keys,
            )
            scaling = catalogue["supportScaling"].get(gem["name"])
            if scaling:
                self._add(
                    {
                        "kind": kind,
                        "name": gem["name"],
                        "parse": "parsed",
                        "line": gem.get("description", ""),
                        "effects": scaling,
                        **rules,
                    },
                    keys.copy(),
                )
        for option in engine.config_options(visibility=True):
            self.sources["config"] += 1
            self._add(
                {
                    "kind": "config",
                    "name": option["var"],
                    "line": option.get("label") or option["var"],
                    "section": option.get("section", ""),
                    "parse": "configuration",
                    "effects": [],
                    "visibility": option["visibility"],
                },
                _setting_topics(option),
            )
        self._topic_names = {key.casefold(): key for key in self._postings}
        self._topics: dict[str, list[str]] = defaultdict(list)
        for key in sorted(self._postings, key=lambda k: (-len(self._postings[k]), k)):
            self._topics[_family(key)].append(key)

    def _add(self, row: dict[str, Any], keys: set[str]) -> None:
        row_id = len(self._rows)
        self._rows.append(row)
        pairs: set[tuple[str, str]] = set()
        for effect in row["effects"]:
            output = effect["stat"]
            keys.add(output)
            for dependency in effect["inputs"]:
                source = dependency["key"]
                keys.add(source)
                pair = (_family(source), _family(output))
                # The overview illustrates currently selected lines. Other options keep their
                # selectors and all their inputs/outputs in the searchable catalogue.
                if pair[0] != pair[1] and row.get("selected", True):
                    self._connection(
                        pair, row_id, effect, dependency, pair not in pairs
                    )
                    pairs.add(pair)
        self._keys.append(keys)
        for key in keys:
            self._postings[key].append(row_id)
        self.unmodelled += row["parse"] == "unmodelled"
        self._texts.append(
            _normal(
                " ".join(
                    [
                        row["name"],
                        row["line"],
                        row.get("ascendancy", ""),
                        row.get("itemType", ""),
                        row.get("section", ""),
                        *row.get("variants", []),
                        *row.get("versions", []),
                        *(_label(key) for key in keys),
                    ]
                )
            )
        )

    def _connection(
        self,
        pair: tuple[str, str],
        row_id: int,
        effect: dict[str, Any],
        dependency: dict[str, Any],
        count_line: bool,
    ) -> None:
        row = self._rows[row_id]
        entry = self._connections.setdefault(
            pair, {"fromFamily": pair[0], "toFamily": pair[1], "lines": 0}
        )
        entry["lines"] += count_line
        # Prefer visible game wording over an implicit implementation condition such as {Hand}Attack.
        rank = (
            not all(
                word in row["line"].casefold()
                for word in _label(dependency["key"]).lower().split()
            ),
            len(row["effects"]),
            len(effect["inputs"]),
            len(row["line"]),
            row["name"],
            row["line"],
            row_id,
        )
        if "rank" not in entry or rank < entry["rank"]:
            entry["rank"] = rank
            entry["example"] = {
                "input": dependency,
                "output": effect["stat"],
                "type": effect["type"],
                "kind": row["kind"],
                "name": row["name"],
                "line": row["line"],
            }
            if effect.get("within"):
                entry["example"]["within"] = effect["within"]

    def _topic(self, key: str, lines: int) -> dict[str, Any]:
        return {"key": key, "label": _label(key), "lines": lines}

    def _routes(self, family: str | None) -> list[dict[str, Any]]:
        routes = [
            r
            for pair, r in self._connections.items()
            if family is None or family in pair
        ]
        routes.sort(key=lambda r: (-r["lines"], r["fromFamily"], r["toFamily"]))
        if family is None:
            # Sample both ends. Taking only the most frequent pairs hides attribute scaling
            # and skill-specific interactions behind the many conditional combat modifiers.
            seen: Counter[str] = Counter()
            diverse: list[dict[str, Any]] = []
            while routes and len(diverse) < 8:
                route = min(
                    routes, key=lambda r: seen[r["fromFamily"]] + seen[r["toFamily"]]
                )
                diverse.append(route)
                seen.update([route["fromFamily"], route["toFamily"]])
                routes.remove(route)
            routes = diverse
        return [{k: v for k, v in r.items() if k != "rank"} for r in routes]

    def _browse(self, family: str | None, limit: int, offset: int) -> dict[str, Any]:
        if family is not None:
            keys = self._topics[family]
            return {
                **self.version,
                "mode": "topics",
                "family": family,
                "total": len(keys),
                "topics": [
                    self._topic(k, len(self._postings[k]))
                    for k in keys[offset : offset + limit]
                ],
                "nextOffset": offset + limit if offset + limit < len(keys) else None,
                "connections": self._routes(family),
            }
        return {
            **self.version,
            "mode": "overview",
            "sources": dict(self.sources),
            "lines": len(self._rows),
            "unmodelledLines": self.unmodelled,
            "sourcesWithoutModifierLines": {
                "total": len(self._without_lines),
                "names": self._without_lines[:12],
            },
            "scope": "Unique implicit and explicit lines across catalogue variants, the latest base tree and its "
            "masteries, non-legacy gems and configuration controls. Crafted rare affixes and generated "
            "jewel trees are outside this index.",
            "basis": "Catalogue evidence. Connections follow a named PoB modifier input to its output. "
            "Gem tags describe skills. Settings are assumptions. Build compatibility, DPS and uptime require a trial.",
            "families": [
                {
                    "id": f,
                    "label": title,
                    "total": len(self._topics[f]),
                    "topics": [
                        self._topic(k, len(self._postings[k]))
                        for k in self._topics[f][: min(3, limit)]
                    ],
                }
                for f, title in FAMILIES.items()
                if self._topics[f]
            ],
            "connections": self._routes(None),
        }

    def modifier_rows(self, query: str | None = None) -> Iterator[dict[str, Any]]:
        """Parsed equipment and passive evidence for constructing executable hypotheses."""
        phrase = _normal(_KOREAN_TERM.sub(lambda m: _KOREAN[m[0]], query or ""))
        for i, row in enumerate(self._rows):
            if row["parse"] != "parsed" or row["kind"] not in (
                "unique",
                "passive",
                "ascendancy",
                "support",
            ):
                continue
            if (
                not phrase
                or phrase in (k.casefold() for k in self._keys[i])
                or all(word in self._texts[i] for word in phrase.split())
            ):
                yield deepcopy(row)

    def explore(
        self,
        query: str | None = None,
        *,
        family: str | None = None,
        kind: str | None = None,
        role: str | None = None,
        parse: str | None = None,
        limit: int = 12,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Browse all families, list a family's topics, or follow evidence and its named dependencies."""
        for field, value, choices in (
            ("family", family, FAMILIES),
            ("kind", kind, SOURCE_KINDS),
            ("role", role, ("input", "output")),
            ("parse", parse, PARSE_STATES),
        ):
            if value is not None and value not in choices:
                raise DiscoverError(f"unknown {field} {value!r}")
        if not 1 <= limit <= 25 or offset < 0:
            raise DiscoverError(
                "limit must be 1 through 25 and offset must be nonnegative"
            )
        if query is not None and not query.strip():
            raise DiscoverError("give search text or omit query to browse")
        if all(value is None for value in (query, kind, role, parse)):
            if offset and family is None:
                raise DiscoverError("choose a family or evidence filter to use offset")
            return deepcopy(self._browse(family, limit, offset))
        phrase = _normal(_KOREAN_TERM.sub(lambda m: _KOREAN[m[0]], query or ""))
        key = self._topic_names.get(phrase)
        if role and not key:
            raise DiscoverError(
                "role needs an exact topic key from a family or related topics"
            )
        if key:
            matches: Iterable[int] = self._postings[key]
        elif phrase:
            terms = phrase.split()
            matches = (
                i for i, text in enumerate(self._texts) if all(t in text for t in terms)
            )
        else:
            matches = range(len(self._rows))
        found = [
            i
            for i in matches
            if (kind is None or self._rows[i]["kind"] == kind)
            and (parse is None or self._rows[i]["parse"] == parse)
            and (family is None or any(_family(k) == family for k in self._keys[i]))
        ]
        if role == "input":
            found = [
                i
                for i in found
                if any(
                    dep["key"] == key
                    for e in self._rows[i]["effects"]
                    for dep in e["inputs"]
                )
            ]
        elif role == "output":
            found = [
                i
                for i in found
                if any(e["stat"] == key for e in self._rows[i]["effects"])
            ]
        related = Counter(k for i in found for k in self._keys[i] if k != key)
        ordered = self._diverse(found, phrase)
        return {
            **self.version,
            "mode": "evidence",
            "query": query,
            "total": len(found),
            "byKind": dict(Counter(self._rows[i]["kind"] for i in found)),
            "evidence": [
                deepcopy(self._rows[i]) for i in ordered[offset : offset + limit]
            ],
            "nextOffset": offset + limit if offset + limit < len(found) else None,
            "related": [
                self._topic(k, related[k])
                for k in sorted(related, key=lambda k: (-related[k], k))[:12]
            ],
            "basis": "Each line is one source. Related topics occur on matching lines. Effects list PoB's named "
            "modifier inputs; the game text gives the full restrictions. Uptime and build performance are unmeasured.",
        }

    def _diverse(self, matches: list[int], phrase: str) -> list[int]:
        # Give exact names precedence. Within each rank rotate through kinds and names so variants
        # of a single unique, or duplicates of a small passive, do not fill the first page.
        ranked: dict[bool, dict[str, dict[str, list[int]]]] = {}
        for i in sorted(
            matches,
            key=lambda i: (
                not self._rows[i].get("selected", True),
                self._rows[i]["name"],
                self._rows[i]["line"],
                i,
            ),
        ):
            row = self._rows[i]
            by_kind = ranked.setdefault(_normal(row["name"]) != phrase, {})
            by_kind.setdefault(row["kind"], {}).setdefault(row["name"], []).append(i)
        ordered: list[int] = []
        for rank in sorted(ranked):
            groups = ranked[rank]
            ordered.extend(
                _round_robin(
                    _round_robin(groups[k].values())
                    for k in SOURCE_KINDS
                    if k in groups
                )
            )
        return ordered
