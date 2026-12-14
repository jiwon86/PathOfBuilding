"""Public poe.ninja item-overview snapshots and their acquisition prices in divines."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pob_ai.games import GameId, PROFILES

from .errors import LadderError

CATEGORIES = (
    "UniqueWeapon",
    "UniqueArmour",
    "UniqueAccessory",
    "UniqueFlask",
    "UniqueJewel",
    "SkillGem",
    "BaseType",
)
_FIELDS = (
    "name",
    "baseType",
    "variant",
    "links",
    "gemLevel",
    "gemQuality",
    "corrupted",
    "chaosValue",
    "divineValue",
    "exaltedValue",
    "count",
    "listingCount",
)
_POE2_STASH = (
    "UniqueWeapons",
    "UniqueArmours",
    "UniqueAccessories",
    "UniqueFlasks",
    "UniqueCharms",
    "UniqueJewels",
)
_POE2_EXCHANGE = ("Currency", "Runes", "SoulCores", "Idols", "LineageSupportGems")
# These additional materials are for reference only, outside build price snapshots.
_POE2_EXCHANGE_LOOKUP = (
    *_POE2_EXCHANGE,
    "Fragments",
    "Essences",
    "Ritual",
    "Delirium",
    "Breach",
    "Expedition",
)
_USER_AGENT = "pob-ai (public economy snapshots; https://github.com/jiwon86/AI_POB)"


def _trend_number(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _price_trend(line: dict[str, Any]) -> tuple[float | None, list[float] | None]:
    trend = line.get("sparkLine")
    if not isinstance(trend, dict):
        trend = line.get("sparkline")
    if not isinstance(trend, dict):
        return None, None
    points = []
    data = trend.get("data")
    if isinstance(data, list):
        for value in data:
            if (point := _trend_number(value)) is not None:
                points.append(point)
                if len(points) == 14:
                    break
    return _trend_number(trend.get("totalChange")), points if len(points) >= 2 else None


def _primary_rows(category: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """PoE2 stash and both games' exchange prices are in the league's primary currency."""
    lines = data["lines"]
    if not isinstance(lines, list):
        raise ValueError("invalid overview lines")
    if not lines:
        return []
    core = data["core"]
    primary = core["primary"]
    rates = core.get("rates", {})
    if not isinstance(rates, dict):
        raise ValueError("invalid exchange rates")

    def rate(currency: str) -> Decimal | None:
        if primary == currency:
            return Decimal(1)
        raw = rates.get(currency)
        if raw is None:
            return None
        factor = Decimal(str(raw))
        if not factor.is_finite() or factor <= 0:
            raise ValueError(f"invalid {currency} conversion rate")
        return factor

    divine, chaos, exalted = rate("divine"), rate("chaos"), rate("exalted")
    if divine is None:
        raise ValueError("missing divine conversion rate")
    exchange = category in _POE2_EXCHANGE_LOOKUP
    names = {}
    if exchange:
        items = data["items"] if "items" in data else core["items"]
        names = {item["id"]: item["name"] for item in items}
    rows = []
    for line in lines:
        raw = line["primaryValue"]
        value = Decimal(str(raw)) if raw is not None else None
        rows.append(
            {
                "name": names[line["id"]] if exchange else line["name"],
                "baseType": line.get("baseType"),
                "divineValue": str(value * divine) if value is not None else None,
                "chaosValue": str(value * chaos)
                if value is not None and chaos is not None
                else None,
                "exaltedValue": str(value * exalted)
                if value is not None and exalted is not None
                else None,
                "variant": line.get("variant"),
                "corrupted": line.get("corrupted"),
                "listingCount": None if exchange else line.get("listingCount"),
                "volumePrimaryValue": line.get("volumePrimaryValue")
                if exchange
                else None,
            }
        )
    return rows


class PriceTable:
    """One league snapshot. A missing quote is None, including an unknown Foulborn title."""

    def __init__(
        self,
        league: str,
        categories: dict[str, list[dict[str, Any]]],
        *,
        game: GameId = "poe1",
    ):
        if (
            not isinstance(league, str)
            or not league.strip()
            or not isinstance(categories, dict)
            or game not in PROFILES
        ):
            raise LadderError("an economy snapshot needs a league and item categories")
        self.league = league
        self.game = game
        self._categories = categories
        self._uniques: dict[str, dict[str, Decimal]] = defaultdict(dict)
        self._bases: dict[str, Decimal] = {}
        self._runes: dict[str, Decimal] = {}
        self._gems: dict[str, list[tuple[int, int, bool, Decimal]]] = defaultdict(list)
        preferred: dict[str, dict[str, int]] = defaultdict(dict)
        for category, rows in categories.items():
            allowed = CATEGORIES if game == "poe1" else (*_POE2_STASH, *_POE2_EXCHANGE)
            if category not in allowed or not isinstance(rows, list):
                raise LadderError(f"invalid economy category {category!r}")
            for row in rows:
                try:
                    name = row["name"]
                    if not isinstance(name, str) or not name:
                        raise ValueError("missing item name")
                    if row["divineValue"] is None:
                        continue
                    price = Decimal(str(row["divineValue"]))
                    if not price.is_finite() or price < 0:
                        raise ValueError("invalid divineValue")
                    corrupted = bool(row.get("corrupted"))
                    variant = row.get("variant") or ""
                    if category == "Currency":
                        # Currency rows are kept for reference, never priced as equipment.
                        continue
                    if category in ("Runes", "SoulCores", "Idols"):
                        self._runes[name] = price
                    elif category == "LineageSupportGems":
                        self._gems[name].append((1, 0, False, price))
                    elif category == "BaseType":
                        if not variant and not corrupted:
                            self._bases[name] = min(self._bases.get(name, price), price)
                    elif category == "SkillGem":
                        self._gems[name].append(
                            (
                                int(row["gemLevel"]),
                                int(row.get("gemQuality") or 0),
                                corrupted,
                                price,
                            )
                        )
                    else:
                        tier = 2 * corrupted + int(row.get("links") == 6)
                        for key in {variant, ""}:
                            rank = preferred[name].get(key, tier + 1)
                            if tier < rank or (
                                tier == rank and price < self._uniques[name][key]
                            ):
                                self._uniques[name][key] = price
                                preferred[name][key] = tier
                except (TypeError, KeyError, ValueError, InvalidOperation) as exc:
                    raise LadderError(
                        f"invalid price row in {category}: {exc}"
                    ) from exc

    def unique(self, name: str, variant: str | None = None) -> Decimal | None:
        quotes = self._uniques.get(name, {})
        if variant and variant.startswith("Current (") and variant.endswith(")"):
            return quotes.get(variant, quotes.get(variant[9:-1]))
        return quotes.get(variant or "")

    def base(self, name: str) -> Decimal | None:
        """Lowest non-influenced, uncorrupted base price. Crafting materials are separate."""
        return self._bases.get(name)

    def lowest_unique_price(self, name: str) -> Decimal | None:
        """Cheapest quoted form of a title, including all market variants."""
        return min(self._uniques.get(name, {}).values(), default=None)

    def rune(self, name: str) -> Decimal | None:
        """League exchange quote for a socketable augment."""
        return self._runes.get(name)

    def gem(
        self,
        name: str,
        level: int | None = None,
        quality: int | None = None,
        max_level: int | None = None,
    ) -> Decimal | None:
        """Price the stated gem. Uncorrupted gems can earn XP up to their natural level cap."""
        rows = self._gems.get(name) or self._gems.get(name + " Support", [])
        return min(
            (
                price
                for lvl, qual, corrupted, price in rows
                if (quality is None or qual == quality)
                and (
                    level is None
                    or level == lvl
                    or self.game == "poe1"
                    and not corrupted
                    and max_level is not None
                    and lvl < level <= max_level
                )
            ),
            default=None,
        )

    @classmethod
    def load(cls, path: str | Path) -> PriceTable:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            return cls(
                data["league"], data["categories"], game=data.get("game", "poe1")
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise LadderError(f"cannot load economy snapshot {path}: {exc}") from exc

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
        try:
            temporary.write_text(
                json.dumps(
                    {
                        "league": self.league,
                        "categories": self._categories,
                        "game": self.game,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def overview_categories(game: GameId, kind: str) -> tuple[str, ...]:
        """Documented categories for a unique-item or exchange reference lookup."""
        if kind == "exchange":
            return ("Currency",) if game == "poe1" else _POE2_EXCHANGE_LOOKUP
        if kind == "unique":
            return (
                tuple(c for c in CATEGORIES if c.startswith("Unique"))
                if game == "poe1"
                else _POE2_STASH
            )
        raise ValueError("unknown economy lookup kind")

    @staticmethod
    def overview_path(game: GameId, league: str, category: str) -> str:
        endpoint = (
            "exchange/current/overview"
            if category in _POE2_EXCHANGE_LOOKUP
            else "stash/current/item/overview"
        )
        query = urlencode({"league": league, "type": category})
        return f"/{game}/api/economy/{endpoint}?{query}"

    @staticmethod
    def overview_rows(
        game: GameId,
        category: str,
        data: dict[str, Any],
        *,
        include_trends: bool = False,
    ) -> list[dict[str, Any]]:
        """Return each observation before the build budget's variant/price preference."""
        lines = data["lines"]
        if game == "poe2" or category == "Currency":
            rows = _primary_rows(category, data)
        else:
            if not isinstance(lines, list) or not all(
                isinstance(r, dict) for r in lines
            ):
                raise ValueError("invalid item overview rows")
            rows = [{k: line.get(k) for k in _FIELDS} for line in lines]
        if include_trends:
            for row, line in zip(rows, lines, strict=True):
                row["priceChange7d"], row["sparkline"] = _price_trend(line)
        return rows

    @classmethod
    def fetch(cls, league: str, *, game: GameId = "poe1") -> PriceTable:
        if game not in PROFILES:
            raise LadderError("invalid economy game")
        categories = {}
        for category in (
            CATEGORIES if game == "poe1" else (*_POE2_STASH, *_POE2_EXCHANGE)
        ):
            request = Request(
                "https://poe.ninja" + cls.overview_path(game, league, category),
                headers={"User-Agent": _USER_AGENT},
            )
            try:
                with urlopen(request, timeout=30) as response:
                    data = json.load(response)
                rows = cls.overview_rows(game, category, data)
                if game == "poe1" and not rows:
                    raise ValueError("no item overview rows")
                categories[category] = rows
            except (
                URLError,
                OSError,
                KeyError,
                ValueError,
                TypeError,
                InvalidOperation,
            ) as exc:
                raise LadderError(
                    f"could not fetch {league} {category}: {exc}"
                ) from exc
        if not any(categories.values()):
            raise LadderError(f"no economy observations for {game} {league}")
        return cls(league, categories, game=game)
