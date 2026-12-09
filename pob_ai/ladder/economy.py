"""Public poe.ninja item-overview snapshots and their acquisition prices in divines."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
import json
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
    "count",
)
_OVERVIEW = "https://poe.ninja/poe1/api/economy/stash/current/item/overview"
_POE2_STASH = (
    "UniqueWeapons",
    "UniqueArmours",
    "UniqueAccessories",
    "UniqueFlasks",
    "UniqueCharms",
    "UniqueJewels",
)
_POE2_EXCHANGE = ("Runes", "SoulCores", "Idols", "LineageSupportGems")
_USER_AGENT = "pob-ai (public economy snapshots; https://github.com/jiwon86/AI_POB)"


def _poe2_rows(category: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize the documented stash and exchange overviews to divine quotes."""
    lines = data["lines"]
    if not isinstance(lines, list):
        raise ValueError("invalid overview lines")
    if not lines:
        return []
    core = data["core"]
    rate = (
        Decimal(1)
        if core["primary"] == "divine"
        else Decimal(str(core["rates"]["divine"]))
    )
    if not rate.is_finite() or rate <= 0:
        raise ValueError("invalid divine conversion rate")
    exchange = category in _POE2_EXCHANGE
    names = {item["id"]: item["name"] for item in data["items"]} if exchange else {}
    rows = []
    for line in lines:
        value = line["primaryValue"]
        rows.append(
            {
                "name": names[line["id"]] if exchange else line["name"],
                "divineValue": str(Decimal(str(value)) * rate)
                if value is not None
                else None,
                "variant": line.get("variant"),
                "corrupted": line.get("corrupted", False),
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

    @classmethod
    def fetch(cls, league: str, *, game: GameId = "poe1") -> PriceTable:
        categories = {}
        for category in (
            CATEGORIES if game == "poe1" else (*_POE2_STASH, *_POE2_EXCHANGE)
        ):
            endpoint = _OVERVIEW
            if game == "poe2":
                kind = (
                    "exchange/current/overview"
                    if category in _POE2_EXCHANGE
                    else "stash/current/item/overview"
                )
                endpoint = f"https://poe.ninja/poe2/api/economy/{kind}"
            request = Request(
                endpoint + "?" + urlencode({"league": league, "type": category}),
                headers={"User-Agent": _USER_AGENT},
            )
            try:
                with urlopen(request, timeout=30) as response:
                    data = json.load(response)
                if game == "poe2":
                    categories[category] = _poe2_rows(category, data)
                    continue
                rows = data["lines"]
                if not isinstance(rows, list) or not rows:
                    raise ValueError("no item overview rows")
                categories[category] = [
                    {k: row.get(k) for k in _FIELDS} for row in rows
                ]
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
