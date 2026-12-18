"""제작 규칙 번들 및 게임 클립보드·PoB 장비의 제작 상태 복원."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from threading import Lock
from typing import Any
import zlib

from pob_ai.games import GameId

from . import item_clipboard_normalizer as clipboard


class CraftImportError(ValueError):
    """입력은 읽었지만 제작 가능한 장비로 확정하지 못했다."""


class CraftRulesUnavailable(RuntimeError):
    """설치한 제작 규칙 번들을 읽지 못했다."""


class CraftRulesStore:
    """프로세스 내에서 게임별 압축 응답과 반입용 검색 인덱스를 공유한다."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or Path(__file__).with_name("data") / "craft_rules"
        self._cache: dict[GameId, CraftRules] = {}
        self._lock = Lock()

    def load(self, game: GameId) -> CraftRules | None:
        with self._lock:
            if game not in self._cache:
                try:
                    data = (self.directory / f"{game}.json.gz").read_bytes()
                except FileNotFoundError:
                    return None
                except OSError as exc:
                    raise CraftRulesUnavailable(game) from exc
                try:
                    self._cache[game] = CraftRules(game, data)
                except (
                    gzip.BadGzipFile,
                    EOFError,
                    zlib.error,
                    ValueError,
                    KeyError,
                    TypeError,
                ) as exc:
                    raise CraftRulesUnavailable(game) from exc
            return self._cache[game]

    def resolve_usage_label(
        self, kind: str, key: str
    ) -> tuple[str, str | None] | None:
        """관리자 크래프팅 Top 10 표기를 위해 베이스·도구의 영문/한글 이름을 반환한다."""
        try:
            rules = self.load("poe2")
        except CraftRulesUnavailable:
            return None
        if rules is None:
            return None
        if kind == "base":
            return rules.base_labels.get(key)
        if kind == "tool":
            return rules.tool_labels.get(key)
        return None


_LANGS = ("en", "ko", "ja")
_NAMES = ("name", "nameKo", "nameJa")
_PLACEHOLDER = re.compile(r"\{(\d+)\}")
_UNSIGNED = r"\d{1,12}(?:\.\d{1,12})?"
_NUMBER = rf"-?{_UNSIGNED}"
_BOUNDS = rf"\(({_NUMBER})-({_NUMBER})\)"
_ROLL = re.compile(rf"([+-]?)({_UNSIGNED})?{_BOUNDS}")
_DIGITS = re.compile(r"[+-]?\d+(?:\.\d+)?")
_TAG = re.compile(r"^\{([^{}]+)\}")
_MARK = re.compile(r"\s*\(([^()]+)\)$")
_RUNE = re.compile(r"(?:Rune|룬|Soul Core|영혼 핵)(?:\s*(\d+))?:\s*(.+)", re.I)
_STAT_TAGS = {
    "range",
    "tags",
    "unscalable",
    "implicit",
    "prefix",
    "suffix",
    "fractured",
    "desecrated",
    "rune",
}
_CATALYSTS = {
    "Catalyst",
    *clipboard._POE2_CATALYST_QUALITY,
    *clipboard._POE2_CATALYST_QUALITY.values(),
}
_PROPERTIES = {
    *clipboard._POE2_PROPERTIES,
    *clipboard._POE2_PROPERTIES.values(),
    *clipboard._REQUIREMENTS,
    *clipboard._REQUIREMENTS.values(),
}
_META = re.compile(
    r"(?:Base (?:Type )?ID|Unique ID|Rare Name Word IDs|LevelReq|Requirements|요구 ?사항|CatalystQuality|"
    r"Requires|Evasion|Critical Strike Chance|Block Chance|한정|반경|League|Crafted|"
    r"ArmourBasePercentile|EvasionBasePercentile|EnergyShieldBasePercentile|Note|메모)\s*:",
    re.I,
)
_BREACH_DESECRATION_CLASSES = frozenset({"Amulet", "Ring", "Belt"})
# 접두·접미가 아직 드러나지 않은 고급 복사 헤더(예: { Desecrated Modifier }, { 훼손된 속성 }).
_DESECRATED_HEADER = re.compile(
    r"\{\s*(?:Desecrated|훼손(?:된|됨)?|모독(?:된|됨)?)"
    r"(?:\s+(?:Modifier|속성(?:\s*부여)?|옵션))?\s*\}",
    re.I,
)
# 영혼의 우물에서 아직 공개하지 않은 훼손 자리 표시자 줄(영문·한국어·PoB).
_UNREVEALED_DESECRATED = re.compile(
    r"^(?:"
    r"(?:unrevealed\s+)?desecrated\s+(?:(?P<en_side>prefix|suffix)(?:\s+modifier)?|modifier)"
    r"|unrevealed(?:\s+(?P<en_unrev_side>prefix|suffix))?(?:\s+modifier)?"
    r"|(?:(?:드러나지\s*않은|미공개)\s+)?(?:훼손(?:된|됨)?|모독(?:된|됨)?)\s*"
    r"(?:(?P<ko_side>접두어?|접미어?)(?:\s*속성(?:\s*부여)?)?|속성(?:\s*부여)?|옵션)"
    r"|(?:드러나지\s*않은|미공개)(?:\s*(?:(?P<ko_unrev_side>접두어?|접미어?)(?:\s*속성(?:\s*부여)?)?|속성(?:\s*부여)?|옵션))?"
    r")$",
    re.I,
)
_ADVICE = (
    "정확한 티어·복합 옵션 구분을 위해 PoE 2 인게임 Ctrl+C(고급 설명 복사) 원문을 권장합니다"
)


def _unrevealed_desecrated_side(match: re.Match[str]) -> str:
    en = (match.group("en_side") or match.group("en_unrev_side") or "").casefold()
    if en == "prefix":
        return "Prefix"
    if en == "suffix":
        return "Suffix"
    ko = match.group("ko_side") or match.group("ko_unrev_side") or ""
    if ko.startswith("접두"):
        return "Prefix"
    if ko.startswith("접미"):
        return "Suffix"
    return ""


def _key(text: str) -> str:
    return " ".join(
        text.replace("−", "-").replace("–", "-").replace("’", "'").split()
    ).casefold()


def _shape(text: str) -> str:
    return _DIGITS.sub("#", _ROLL.sub("0", _PLACEHOLDER.sub("0", _key(text))))


def _mod_shapes(mod: dict[str, Any], lang: str) -> set[str]:
    return {
        _shape(line)
        for spec in mod["lines"]
        for form in (spec, *spec.get("fixedTexts", ()))
        for line in (form.get(lang) or "").splitlines()
    }


def _tier_series(mod: dict[str, Any]) -> tuple[str, str, str, str]:
    return mod["domain"], mod["affixType"], mod["group"], mod.get("warpingTag", "")


def _rounded(value: float, decimals: int) -> float:
    # PoB ItemTools.applyRange는 정확히 절반인 정수도 위로 반올림한다.
    scale = 10**decimals
    return math.floor(value * scale + 0.5) / scale


@dataclass
class _Line:
    original: str
    text: str
    rolls: tuple[float, ...] = ()
    fractured: bool = False
    desecrated: bool = False
    special: bool = False
    side: str = ""
    position: int = 0


@dataclass
class _Group:
    side: str = ""
    name: str = ""
    tier: int | None = None
    fractured: bool = False
    desecrated: bool = False
    special: bool = False
    lines: list[_Line] = field(default_factory=list)


def _split_line(raw: str) -> tuple[_Line, set[str]]:
    text = clipboard._UNSCALABLE.sub("", raw)
    tags: set[str] = set()
    rolls: tuple[float, ...] = ()
    while tag := _TAG.match(text):
        key, _, value = tag[1].partition(":")
        if key == "range":
            try:
                rolls = tuple(float(part) for part in value.split(","))
            except ValueError:
                raise CraftImportError("잘못된 PoB 옵션 수치입니다") from None
            if not all(0 <= v <= 1 for v in rolls):
                raise CraftImportError("PoB 옵션 범위는 0~1이어야 합니다")
        tags.add(key.casefold())
        text = text[tag.end() :].strip()
    while mark := _MARK.search(text):
        kind = clipboard._POE2_MARKS.get(mark[1].casefold())
        if not kind:
            break
        tags.add(kind)
        text = text[: mark.start()].strip()
    return _Line(
        raw,
        text,
        rolls,
        "fractured" in tags,
        "desecrated" in tags,
        bool(tags - _STAT_TAGS),
        "Prefix" if "prefix" in tags else "Suffix" if "suffix" in tags else "",
    ), tags


@lru_cache(maxsize=8192)
def _pattern(template: str) -> tuple[re.Pattern[str], list[int]]:
    # 번역문의 위치가 달라져도 값은 규칙 팩의 원래 인덱스로 반환한다.
    parts = _PLACEHOLDER.split(_key(template))
    indices = [int(index) for index in parts[1::2]]
    bounds = rf"\({_NUMBER}-{_NUMBER}\)"
    pattern = rf"([+-]?(?:{_UNSIGNED}(?:{bounds})?|{bounds}))".join(
        re.escape(s.removesuffix("+")) for s in parts[::2]
    )
    return re.compile(pattern), indices


def _match_line(
    rule: dict[str, Any], line: _Line, template: str, lang: str
) -> dict[int, float] | None:
    ranges = rule["ranges"]
    decimals = rule.get("decimals") or [0] * len(ranges)
    pattern, indices = _pattern(template)
    text = _key(line.text)
    match = pattern.fullmatch(text)
    if not match:
        # 특정 수치에서만 문구가 바뀐다(예: 1 second / 2 seconds).
        for fixed in rule.get("fixedTexts", ()):
            if fixed.get(lang) and _key(fixed[lang]) == text:
                return dict(enumerate(fixed["values"]))
        return None
    values: dict[int, float] = {}
    for pos, (i, raw) in enumerate(zip(indices, match.groups())):
        low, high = ranges[i]
        # 분당→초당 변환 등으로 소수 표시가 달라질 수 있다. 정수 티어는 엄격히 구분한다.
        transforms = rule.get("rolls") or ()
        tolerance = (
            0.02 if i < len(transforms) and (transforms[i] or {}).get("divide") else 0
        )
        if roll := _ROLL.fullmatch(raw):
            start, end = float(roll[3]), float(roll[4])
            if roll[1] == "-":
                start, end = -start, -end
            if abs(start - low) > tolerance or abs(end - high) > tolerance:
                return None
            if roll[2] is not None:
                value = float(roll[1] + roll[2])
            elif line.rolls:
                value = _rounded(
                    start + (end - start) * _ratio(line.rolls, pos), decimals[i]
                )
            else:
                return None
        else:
            value = float(raw)
        if (
            not min(low, high) - tolerance <= value <= max(low, high) + tolerance
            or values.setdefault(i, value) != value
        ):
            return None
    return values


def _ratio(rolls: tuple[float, ...], pos: int) -> float:
    # PoB applyRange는 단일 비율은 공유하고 배열에서 누락된 값은 0.5로 계산한다.
    if len(rolls) == 1:
        return rolls[0]
    return rolls[pos] if pos < len(rolls) else 0.5


def _render(rule: dict[str, Any], lang: str, values: list[float]) -> str:
    return _PLACEHOLDER.sub(
        lambda m: f"{values[int(m[1])]:g}", rule.get(lang) or rule["en"]
    )


def _domain(base: dict[str, Any]) -> str:
    return base.get("domain") or {
        "Flask": "flask",
        "Charm": "charm",
        "Jewel": "jewel",
    }.get(base["itemClass"], "item")


class CraftRules:
    def __init__(self, game: GameId, gzipped: bytes) -> None:
        self.gzipped = gzipped
        self.raw = gzip.decompress(gzipped)
        self.etag = sha256(self.raw).hexdigest()
        data = json.loads(self.raw)
        if (
            data["schemaVersion"] != 1
            or data["game"] != game
            or data["weightModel"] != "binary_equal"
        ):
            raise ValueError("잘못된 제작 규칙 번들입니다")
        self.materials = [
            row
            for section in ("currencies", "omens", "essences", "socketables")
            for row in data[section]
        ]
        self.bases = {base["id"]: base for base in data["bases"]}
        self.base_labels: dict[str, tuple[str, str | None]] = {
            base["name"]: (base["name"], base.get("nameKo"))
            for base in data["bases"]
            if isinstance(base.get("name"), str)
        }
        self.tool_labels: dict[str, tuple[str, str | None]] = {}
        for cur in data["currencies"]:
            if isinstance(cur.get("id"), str) and isinstance(cur.get("name"), str):
                prefix = "desecrate" if cur.get("kind") == "desecrate" else "currency"
                self.tool_labels[f"{prefix}:{cur['id']}"] = (cur["name"], cur.get("nameKo"))
        for ess in data["essences"]:
            if isinstance(ess.get("id"), str) and isinstance(ess.get("name"), str):
                self.tool_labels[f"essence:{ess['id']}"] = (ess["name"], ess.get("nameKo"))
        for sock in data["socketables"]:
            if isinstance(sock.get("id"), str) and isinstance(sock.get("name"), str):
                self.tool_labels[f"rune:{sock['id']}"] = (sock["name"], sock.get("nameKo"))
        for omen in data["omens"]:
            if isinstance(omen.get("id"), str) and isinstance(omen.get("name"), str):
                self.tool_labels[f"omen:{omen['id']}"] = (omen["name"], omen.get("nameKo"))
        self.valid_base_names = frozenset(self.base_labels)
        self.valid_tool_ids = frozenset(self.tool_labels)
        self.names: dict[str, set[str]] = defaultdict(set)
        for base in data["bases"]:
            for field_name in (*_NAMES, "pobName"):
                if name := base.get(field_name):
                    self.names[_key(name)].add(base["id"])
        self.socketables = data["socketables"]
        self.runes = {
            _key(row[k]): row["id"]
            for row in data["socketables"]
            for k in (*_NAMES, "id")
            if row.get(k)
        }
        self.mods = {row["id"]: row for row in data["mods"]}
        # 플라스크와 호신부의 공통 접사는 PoB에 동일한 clientId로 기록된다.
        self.client_mods = {
            (mod["domain"], mod["clientId"]): mod["id"]
            for mod in data["mods"]
            if mod.get("clientId")
        }
        self.essence_mods: dict[str, set[str]] = defaultdict(set)
        for essence in data["essences"]:
            for family, mod_id in essence.get("guaranteedModsByClass", {}).items():
                self.essence_mods[family].add(mod_id)
            for family, choices in essence.get("outcomesByClass", {}).items():
                self.essence_mods[family].update(entry["mod"] for entry in choices)
        self.by_line: dict[str, list[tuple[dict[str, Any], str]]] = defaultdict(list)
        self.tiers: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(
            list
        )
        for mod in self.mods.values():
            if not mod.get("essenceOnly"):
                self.tiers[_tier_series(mod)].append(mod)
            for lang in _LANGS:
                for shape in _mod_shapes(mod, lang):
                    self.by_line[shape].append((mod, lang))

    def tier(self, base: dict[str, Any], mod: dict[str, Any]) -> int | None:
        # 번들은 모든 장비군을 한데 묶어 티어를 계산한다. 게임 설명에서는
        # 이 베이스에 나올 수 없는 상위 레벨을 빼야 한다 (예: 반지 생명력).
        if mod.get("tier") is None:
            return None
        higher = [
            other
            for other in self.tiers[_tier_series(mod)]
            if other["level"] > mod["level"]
        ]
        levels = {other["level"] for other in higher}
        eligible = {other["level"] for other in higher if self.allowed(base, other)}
        return int(mod["tier"]) - len(levels - eligible)

    def allowed(self, base: dict[str, Any], mod: dict[str, Any]) -> bool:
        kind = base["itemClass"]
        domain = _domain(base)
        if mod["domain"] == "desecrated":
            if domain not in ("item", "jewel"):
                return False
        elif mod["domain"] != domain:
            return False
        if mod.get("essenceOnly"):
            return mod["id"] in self.essence_mods.get(kind, ())
        # 뒤바뀐 빗장뼈(Altered Collarbone)로 장신구에 부여되는 균열 훼손 속성을 허용한다.
        tags = (
            (*base["tags"], "breach_desecration")
            if mod["domain"] == "desecrated" and kind in _BREACH_DESECRATION_CLASSES
            else base["tags"]
        )
        for tag, weight in mod["spawnWeights"]:
            if tag in tags:
                return weight > 0
        return False

    def base(
        self,
        name: str,
        base_id: str,
        magic: bool,
        implicits: list[_Line],
        grants: set[str],
    ) -> dict[str, Any]:
        if base_id in self.bases:
            return self.bases[base_id]
        key = _key(name)
        ids = self.names.get(key, set())
        if not ids:
            key = re.sub(r"^(?:superior|상급|고급) ", "", key)
            ids = self.names.get(key, set())
        if not ids and magic:
            words = " " + key + " "
            matched = [s for s in self.names if " " + s + " " in words]
            if matched:
                longest = max(map(len, matched))
                ids = {i for s in matched if len(s) == longest for i in self.names[s]}
        if len(ids) > 1 and grants:
            # Shrine Sceptre의 세 베이스는 이름이 같고 부여 스킬만 다르다.
            by_skill = {
                key
                for key in ids
                if any(
                    _shape(skill[lang].replace("{level}", "0")) in grants
                    for skill in self.bases[key].get("grantedSkills", ())
                    for lang in _LANGS
                    if skill.get(lang)
                )
            }
            if by_skill:
                ids = by_skill
        if len(ids) > 1 and implicits:
            # 같은 이름의 룬제작 방어구도 고정 저항 종류로 구분할 수 있다.
            ids = {
                key
                for key in ids
                if any(
                    _matches(
                        implicits,
                        [
                            spec
                            for imp in self.bases[key]["implicits"]
                            for spec in imp["lines"]
                        ],
                        lang,
                    )
                    is not None
                    for lang in _LANGS
                )
            }
        if len(ids) != 1:
            raise CraftImportError(
                "장비 베이스를 하나로 확인할 수 없습니다 / Unknown or ambiguous base"
            )
        return self.bases[next(iter(ids))]

    def import_item(
        self,
        text: str,
        *,
        equipped: dict[str, Any] | None = None,
        character_level: int | None = None,
    ) -> dict[str, Any]:
        return _Import(self, text, equipped or {}, character_level).result()


def _number(text: str, pattern: str, default: int = 0) -> int:
    found = re.search(rf"^(?:{pattern})\s*:\s*\+?(\d{{1,3}})\b", text, re.I | re.M)
    return int(found[1]) if found else default


def _line_count(specs: list[dict[str, Any]], lang: str) -> int:
    return sum(len((spec.get(lang) or "").splitlines()) for spec in specs)


def _matches(
    lines: list[_Line], specs: list[dict[str, Any]], lang: str
) -> list[list[float]] | None:
    """복합 접사는 한 티어의 모든 줄이 맞아야 한다. 번역별 표시 순서를 허용한다."""
    remaining = list(lines)
    values = []
    for spec in specs:
        # CSD 블록의 줄바꿈은 언어별로 다르지만 {i}는 블록 전체에서 유일하다.
        if not spec.get(lang):
            return None
        block: dict[int, float] = {}
        for template in spec[lang].splitlines():
            for i, line in enumerate(remaining):
                if (row := _match_line(spec, line, template, lang)) is not None:
                    block.update(row)
                    remaining.pop(i)
                    break
            else:
                return None
        if len(block) != len(spec["ranges"]):
            return None
        values.append([block[i] for i in range(len(block))])
    return values if not remaining else None


def _advanced(header: re.Match[str]) -> _Group:
    qualifier, kind, name, tier = header.group(1, 2, 3, 4)
    side = (
        "Prefix"
        if kind.startswith(("접두", "Prefix"))
        else "Suffix"
        if kind.startswith(("접미", "Suffix"))
        else clipboard._POE2_MARKS.get(kind.casefold(), "special")
    )
    return _Group(
        side=side,
        name=(name or "").removeprefix("- ").strip(),
        tier=int(tier) if tier and len(tier) <= 3 else None,
        fractured=qualifier in ("분열된", "Fractured"),
        desecrated=bool(
            qualifier and qualifier.startswith(("모독", "훼손", "Desecrated"))
        ),
        special=qualifier in ("제작된", "Crafted"),
    )


class _Import:
    def __init__(
        self,
        rules: CraftRules,
        text: str,
        equipped: dict[str, Any],
        character_level: int | None,
    ) -> None:
        self.rules = rules
        self.warnings: list[str] = []
        rows = [s.strip() for s in text.lstrip("\ufeff").splitlines() if s.strip()]
        if len(rows) > 512 or any(len(row) > 2048 for row in rows):
            raise CraftImportError("아이템 원문이 너무 깁니다")
        index = next(
            (i for i, s in enumerate(rows) if clipboard._RARITY.fullmatch(s)), None
        )
        if index is None:
            raise CraftImportError("아이템 희귀도를 확인할 수 없습니다")
        rarity = re.split("[:：]", rows[index], maxsplit=1)[1].strip()
        self.rarity = clipboard._RARITIES.get(rarity, rarity).upper()
        if self.rarity in ("UNIQUE", "RELIC"):
            raise CraftImportError(
                "고유(유니크) 아이템은 화폐 크래프팅 대상이 아닙니다 / Unique items cannot be crafted"
            )
        if self.rarity not in ("NORMAL", "MAGIC", "RARE") or len(rows) <= index + 1:
            raise CraftImportError("일반·마법·희귀 장비를 복사해 주세요")
        if any(s in ("Unidentified", "미확인") for s in rows):
            raise CraftImportError("미확인 아이템은 먼저 감정해 주세요")
        text = "\n".join(rows)
        self.name = rows[index + 1]
        self.rows = rows[index + 2 :]
        base_name = self.name
        if (
            self.rarity == "RARE"
            and self.rows
            and not self.rows[0].startswith(("----", "{"))
            and ":" not in self.rows[0]
        ):
            base_name = self.rows.pop(0)
        self.runes: list[str | None] = []
        self.rune_sources: dict[int, _Line] = {}
        self.rune_lines: list[_Line] = []
        self.implicit_lines: list[_Line] = []
        self.implicits: list[dict[str, Any]] = []
        self.mods: list[dict[str, Any]] = []
        self.locked: dict[int, dict[str, Any]] = {}
        self.groups: list[_Group] = []
        self.native: dict[str, _Line] = {}
        self.grants: set[str] = set()
        native_lines = self._scan()
        base_id = re.search(r"^Base (?:Type )?Id:\s*(.+)$", text, re.M | re.I)
        self.base = rules.base(
            equipped.get("baseName") or base_name,
            base_id[1] if base_id else "",
            self.rarity == "MAGIC",
            self.implicit_lines,
            self.grants,
        )
        ilvl = re.search(
            r"^(?:Item Level|아이템 레벨)[ \t]*:[ \t]*(.*)$", text, re.M | re.I
        )
        if ilvl and not re.fullmatch(r"\d{1,3}", ilvl[1]):
            raise CraftImportError("아이템 레벨은 1~100이어야 합니다")
        self.level = int(ilvl[1]) if ilvl else equipped.get("itemLevel") or 0
        if not ilvl and not self.level:
            self.level = max(
                82, self.base.get("reqLevel") or 0, _number(text, "LevelReq|Level|레벨")
            )
            self.warnings.append(
                f"아이템 레벨이 없어 {self.level}로 가정했습니다"
                + (f" (캐릭터 레벨 {character_level})" if character_level else "")
            )
        if not 1 <= self.level <= 100:
            raise CraftImportError("아이템 레벨은 1~100이어야 합니다")
        self.quality = _number(
            text,
            r"(?:Quality|퀄리티|품질)(?: \([^()]+\))?|CatalystQuality",
            equipped.get("quality") or 0,
        )
        self.corrupted = bool(equipped.get("corrupted")) or any(
            s in ("타락", "두 번 타락", "Corrupted", "Twice Corrupted") for s in rows
        )
        sockets = re.search(r"^(?:Sockets|홈|소켓):[ \t]*(.*)$", text, re.M | re.I)
        self.sockets = (
            (len(re.findall("[A-Za-z]", sockets[1])) if sockets else 0)
            or equipped.get("runeSockets")
            or 0
        )
        if not self.runes:
            for name in equipped.get("runes") or ():
                self._rune(name or "None")
        # PoB 접사 ID도 장착된 룬으로 열리는 속성인지 먼저 확인해야 한다.
        self._socketables()
        self._native_affixes(native_lines)

    def _rune(
        self, name: str, position: int | None = None, *, source: int | None = None
    ) -> None:
        pos = position if position is not None else len(self.runes)
        if not 0 <= pos < 16:
            raise CraftImportError("룬 홈 번호가 유효하지 않습니다")
        self.runes.extend([None] * (pos + 1 - len(self.runes)))
        if name not in ("None", "없음"):
            self.runes[pos] = self.rules.runes.get(_key(name), name)
            self.rune_sources[pos] = (
                _Line(self.rows[source], name, position=source)
                if source is not None
                else _Line(name, name, position=len(self.rows) + pos)
            )

    def _scan(self) -> list[_Line]:
        native_lines = []
        implicit_count = 0
        group = None
        for position, raw in enumerate(self.rows):
            if raw.startswith("----"):
                group = None
                continue
            if raw in ("Corrupted", "Twice Corrupted", "타락", "두 번 타락"):
                continue
            if header := clipboard._ADVANCED.fullmatch(raw):
                group = _advanced(header)
                self.groups.append(group)
                continue
            if _DESECRATED_HEADER.fullmatch(raw):
                group = _Group(desecrated=True)
                self.groups.append(group)
                continue
            if clipboard._POE2_CORRUPTION.fullmatch(raw):
                group = _Group(special=True)
                continue
            if rune := _RUNE.fullmatch(raw):
                self._rune(
                    rune[2], int(rune[1]) - 1 if rune[1] else None, source=position
                )
                continue
            if affix := re.fullmatch(r"(Prefix|Suffix):\s*(.+)", raw):
                native, _ = _split_line(affix[2])
                if native.text == "None":
                    continue
                native.original = raw
                native.position = position
                native.side = affix[1]
                native_lines.append(native)
                continue
            if count := re.fullmatch(r"Implicits:\s*(\d{1,3})", raw):
                implicit_count = int(count[1])
                group = None
                continue
            label, colon, _ = raw.partition(":")
            if colon and label.strip() in _CATALYSTS:
                self._lock(_Line(raw, raw, position=position))
                continue
            if (
                (colon and label.strip() in _PROPERTIES)
                or _META.match(raw)
                or clipboard._CLASS.fullmatch(raw)
                or raw.startswith(("Requires Level ", "요구 레벨 "))
                or clipboard._POE2_QUIVER_HINT.fullmatch(raw)
                or clipboard._POE2_JEWEL_HINT.fullmatch(raw)
                or clipboard._POE2_CHARM_DISPLAY.fullmatch(raw)
                or clipboard._POE2_DESECRATION_HINT.fullmatch(raw)
            ):
                continue
            line, tags = _split_line(raw)
            line.position = position
            if line.text.startswith(("Grants Skill:", "스킬 부여:", "スキルを付与:")):
                self.grants.add(_shape(line.text))
            implicit = implicit_count > 0
            if implicit:
                implicit_count -= 1
            if "rune" in tags or group and group.side == "rune":
                self.rune_lines.append(line)
            elif line.special or group and group.special:
                self._lock(line, group)
            elif implicit or "implicit" in tags or group and group.side == "implicit":
                self.implicit_lines.append(line)
            elif unrevealed := _UNREVEALED_DESECRATED.fullmatch(line.text):
                line.desecrated = True
                if side := _unrevealed_desecrated_side(unrevealed):
                    line.side = side
                # 직전 일반 접사 그룹과 섞이지 않도록 훼손 헤더 그룹만 이어받는다.
                self._lock(line, group if group and group.desecrated else None)
                group = None
            else:
                if group is None:
                    group = _Group()
                    self.groups.append(group)
                group.lines.append(line)
        return native_lines

    def _native_affixes(self, lines: list[_Line]) -> None:
        if not lines:
            return
        shapes: set[tuple[str, str]] = set()
        for native in lines:
            key = self.rules.client_mods.get(
                (_domain(self.base), native.text), native.text
            )
            rule = self.rules.mods.get(key)
            if (
                not rule
                or native.special
                or key in self.native
                or rule["affixType"] != native.side
                or not self.rules.allowed(self.base, rule)
            ):
                self._lock(native)
                continue
            self.native[key] = native
            shapes.update((native.side, shape) for shape in _mod_shapes(rule, "en"))
        # PoB는 같은 스탯의 수치를 더해 {prefix}/{suffix} 행으로 표시한다.
        # 실제 접사는 Prefix:/Suffix: 원본에서 각각 한 번씩 복원한다.
        for group in self.groups:
            group.lines = [
                line
                for line in group.lines
                if (line.side, _shape(line.text)) not in shapes
            ]

    def _lock(self, line: _Line, group: _Group | None = None) -> None:
        self.locked[line.position] = {
            "line": line.original,
            "fractured": line.fractured or bool(group and group.fractured),
            "desecrated": line.desecrated or bool(group and group.desecrated),
            "affixType": group.side
            if group and group.side in ("Prefix", "Suffix")
            else line.side or None,
        }

    def _implicits(self) -> None:
        while self.implicit_lines:
            for implicit in self.base.get("implicits", []):
                specs = implicit["lines"]
                for lang in _LANGS:
                    n = _line_count(specs, lang)
                    if (
                        n
                        and (found := _matches(self.implicit_lines[:n], specs, lang))
                        is not None
                    ):
                        break
                else:
                    continue
                self.implicits.append(
                    {
                        "modId": implicit["id"],
                        "values": found,
                        "linesEn": [_render(s, "en", v) for s, v in zip(specs, found)],
                        "linesKo": [_render(s, "ko", v) for s, v in zip(specs, found)],
                    }
                )
                del self.implicit_lines[:n]
                break
            else:
                raw = self.implicit_lines.pop(0).original
                self.implicits.append({"linesEn": [raw], "linesKo": [raw]})
                self.warnings.append("베이스와 다른 고정 옵션을 원문으로 보존했습니다")

    def _socketables(self) -> None:
        # 고급 복사도 룬 이름 없이 효과만 제공하는 경우가 있다. 해당 부위의
        # 효과 묶음 전체가 유일하게 일치할 때만 룬으로 역변환한다.
        if self.rune_lines or any(self.runes):
            # 이름이 이미 있는 PoB 원문에서도 미식별 효과까지 버리면 안 된다.
            named = set(self.runes) - {None}
            slots = self.base.get("augmentTypes") or [
                self.base["itemClass"].casefold(),
                self.base["slotGroup"].casefold(),
            ]
            effects: dict[tuple[str, ...], set[str]] = defaultdict(set)
            bonded: dict[str, list[str]] = defaultdict(list)
            tags_by_rune: dict[str, list[str]] = {}
            for row in self.rules.socketables:
                if named and row["id"] not in named:
                    continue
                by_slot = row.get("statsBySlot", {})
                bundle = next((by_slot[key] for key in slots if key in by_slot), None)
                if not bundle and row.get("isSocketBound") and row["id"] in named:
                    for pos, rune_id in enumerate(self.runes):
                        if rune_id == row["id"]:
                            self._lock(self.rune_sources[pos])
                            self.runes[pos] = None
                if bundle:
                    if tags := bundle.get("addsTags"):
                        tags_by_rune[row["id"]] = tags
                    for lang in _LANGS:
                        if lines := bundle.get(lang):
                            effects[tuple(map(_key, lines))].add(row["id"])
                        if extra := bundle.get("bonded", {}).get(lang):
                            bonded[row["id"]].extend(map(_key, extra))
            # 결속 효과는 원래 룬의 표시 줄이며, 별도 소켓을 차지하지 않는다.
            secondary = [
                line
                for line in self.rune_lines
                if line.text.startswith(("Bonded:", "결속됨:"))
            ]
            self.rune_lines = [
                line
                for line in self.rune_lines
                if not line.text.startswith(("Bonded:", "결속됨:"))
            ]
            sizes = {len(key) for key in effects}
            while self.rune_lines:
                candidates = {
                    (rune, n)
                    for n in sizes
                    if n <= len(self.rune_lines)
                    for rune in effects.get(
                        tuple(_key(s.text) for s in self.rune_lines[:n]), ()
                    )
                }
                if len(candidates) == 1:
                    rune, length = candidates.pop()
                    if not named:
                        self._rune(rune)
                    del self.rune_lines[:length]
                else:
                    self._lock(self.rune_lines.pop(0))
            expected = Counter(
                text for rune_id in self.runes if rune_id for text in bonded[rune_id]
            )
            for line in secondary:
                effect = _key(line.text.partition(":")[2])
                if expected[effect]:
                    expected[effect] -= 1
                else:
                    self._lock(line)
            # 같은 베이스를 쓰는 다음 반입에는 이번 장비의 룬 태그가 남지 않는다.
            added = [
                tag
                for rune_id in self.runes
                if rune_id
                for tag in tags_by_rune.get(rune_id, ())
            ]
            if added:
                self.base = {**self.base, "tags": [*self.base["tags"], *added]}
        self.sockets = max(self.sockets, len(self.runes))
        if self.sockets > 16:
            raise CraftImportError("룬 홈 개수가 유효하지 않습니다")
        self.runes.extend([None] * (self.sockets - len(self.runes)))

    def _mod(
        self, group: _Group, lines: list[_Line]
    ) -> tuple[dict[str, Any] | None, int]:
        candidates: dict[str, tuple[tuple[bool, bool, bool], dict[str, Any], int]] = {}
        for mod, lang in self.rules.by_line.get(_shape(lines[0].text), ()):
            n = _line_count(mod["lines"], lang)
            if (
                n > len(lines)
                or group.side
                and (n != len(lines) or mod["affixType"] != group.side)
            ):
                continue
            native = self.native.get(mod["id"])
            if any(line.side and line.side != mod["affixType"] for line in lines[:n]):
                continue
            desecrated = (
                group.desecrated
                or bool(native and native.desecrated)
                or any(line.desecrated for line in lines[:n])
            )
            if not native and (
                mod["level"] > self.level or not self.rules.allowed(self.base, mod)
            ):
                continue
            if not native:
                if mod["domain"] == "desecrated" and not desecrated:
                    continue
                # 영혼의 우물에서는 심연 전용 외에 일반 장비·주얼 접사도 훼손 속성으로 등장한다.
                if desecrated and (
                    mod.get("essenceOnly")
                    or mod["domain"] not in ("desecrated", "item", "jewel")
                ):
                    continue
            values = _matches(lines[:n], mod["lines"], lang)
            if values is None:
                continue
            names = {_key(mod[k]).removeprefix("- ") for k in _NAMES if mod.get(k)}
            score = (
                native is not None,
                bool(group.name) and _key(group.name) in names,
                group.tier is not None
                and group.tier == self.rules.tier(self.base, mod),
            )
            candidates[mod["id"]] = (
                score,
                {
                    "modId": mod["id"],
                    "affixType": mod["affixType"],
                    "values": [v for row in values for v in row],
                    "fractured": group.fractured
                    or bool(native and native.fractured)
                    or any(line.fractured for line in lines[:n]),
                    "desecrated": desecrated or mod["domain"] == "desecrated",
                },
                n,
            )
        if not candidates:
            return None, len(lines) if group.side else 1
        best = max(score for score, _, _ in candidates.values())
        winners = [
            (entry, size) for score, entry, size in candidates.values() if score == best
        ]
        if len(winners) != 1:
            # 복합 접사 여부까지 모호하면 다음 줄만 단일 옵션으로 확정하지 않는다.
            return None, max(size for _, size in winners)
        if not best[0] and (
            (group.name and not best[1]) or (group.tier and not best[2])
        ):
            self.warnings.append(
                "접사 이름이나 티어가 규칙과 달라 효과와 수치로 확인했습니다"
            )
        return winners[0]

    def _explicit(self) -> None:
        for group in self.groups:
            lines = group.lines
            if (
                lines
                and not group.side
                and not self.native
                and not any(line.original.startswith("{") for line in lines)
            ):
                self.warnings.append(_ADVICE)
            while lines:
                mod, n = self._mod(group, lines)
                if mod is None:
                    for line in lines[:n]:
                        self._lock(line, group)
                else:
                    self.mods.append(mod)
                    self.native.pop(mod["modId"], None)
                del lines[:n]

        # PoB 수동 제작은 같은 능력치의 표시 줄을 합치기도 한다.
        for mod_id, native in self.native.items():
            rule = self.rules.mods[mod_id]
            values = []
            for spec in rule["lines"]:
                for i, (low, high) in enumerate(spec["ranges"]):
                    ratio = _ratio(native.rolls, i)
                    decimals = spec.get("decimals")
                    values.append(
                        _rounded(
                            low + (high - low) * ratio, decimals[i] if decimals else 0
                        )
                    )
            self.mods.append(
                {
                    "modId": mod_id,
                    "affixType": rule["affixType"],
                    "values": values,
                    "fractured": native.fractured,
                    "desecrated": native.desecrated or rule["domain"] == "desecrated",
                }
            )

    def result(self) -> dict[str, Any]:
        self._implicits()
        self._explicit()
        if self.locked:
            self.warnings.append(
                f"확정할 수 없는 속성 {len(self.locked)}줄을 원문으로 보존했습니다"
            )
        return {
            "ok": True,
            "confidence": "ambiguous" if self.warnings else "exact",
            "warnings": list(dict.fromkeys(self.warnings)),
            "item": {
                "name": self.name,
                "baseId": self.base["id"],
                "rarity": self.rarity,
                "itemLevel": self.level,
                "quality": self.quality,
                "sockets": self.sockets,
                "runes": self.runes,
                "corrupted": self.corrupted,
                "implicits": self.implicits,
                "mods": self.mods,
                "lockedLines": [self.locked[pos] for pos in sorted(self.locked)],
            },
        }
