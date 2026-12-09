"""Acquisition limits for a proposed loadout, priced before the engine measures a change."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping, Protocol, Sequence

from pob_ai.engine import Engine

from .errors import SearchError


class PriceSource(Protocol):
    """A single market's quotes. None means the purchase cannot be priced."""

    league: str

    def unique(self, name: str, variant: str | None = None) -> Decimal | None: ...
    def base(self, name: str) -> Decimal | None: ...
    def gem(
        self,
        name: str,
        level: int | None = None,
        quality: int | None = None,
        max_level: int | None = None,
    ) -> Decimal | None: ...


def check_prices(
    prices: PriceSource | None, total: float | None, per_item: float | None
) -> None:
    for cap in (total, per_item):
        if cap is not None:
            if prices is None:
                raise SearchError("a divine budget requires a price snapshot")
            if isinstance(cap, bool) or not Decimal(str(cap)).is_finite() or cap < 0:
                raise SearchError("divine limits must be finite and non-negative")


@dataclass(frozen=True)
class _Asset:
    kind: str
    name: str
    variant: str = ""
    level: int = 0
    quality: int = 0


@dataclass(frozen=True)
class Purchase:
    slot: str
    kind: str
    name: str
    variant: str
    divines: float


class AcquisitionBudget:
    """The current loadout owns the ledger. A restored PoB checkpoint restores its bill too."""

    def __init__(
        self,
        engine: Engine,
        prices: PriceSource,
        total: float | None,
        per_item: float | None,
        *,
        owned: bool,
    ):
        if getattr(prices, "game", "poe1") != engine.game:
            raise SearchError(f"the price snapshot must be for {engine.game}")
        self.engine, self.prices = engine, prices
        self.total = Decimal(str(total)) if total is not None else None
        self.per_item = Decimal(str(per_item)) if per_item is not None else None
        self._levels = {g["name"]: g["maxLevel"] for g in engine.gems()}
        self._revision = -1
        self._holdings: dict[str, _Asset] = {}
        self._quotes: dict[_Asset, Decimal | None] = {}
        self._owned = Counter(self.holdings().values()) if owned else Counter()
        self._owned_titles = {a.name for a in self._owned if a.kind == "unique"}
        self.receipt()

    def _item(self, row: Mapping[str, Any]) -> _Asset:
        if row["rarity"] in ("UNIQUE", "RELIC"):
            variant = row.get("variant") or ""
            if count := row.get("leftFlaskCount"):
                variant = f"{count} Flasks"
            return _Asset("unique", row["title"], variant)
        return _Asset("base", row["baseName"])

    def _gem(self, gem: Mapping[str, Any]) -> _Asset:
        name = gem["name"]
        return _Asset(
            "gem",
            name,
            level=gem.get("level", self._levels.get(name, 0)),
            quality=gem.get("quality", 0),
        )

    def holdings(self) -> dict[str, _Asset]:
        if self._revision != self.engine.revision:
            slots = self.engine.item_slots()
            holdings = {
                s["name"]: self._item(s["item"]) for s in slots if s.get("item")
            }
            if self.engine.profile.has_runes:
                for s in slots:
                    self._set_runes(
                        holdings, s["name"], s.get("item", {}).get("runes", ())
                    )
            for group in self.engine.get_skills()["groups"]:
                for index, gem in enumerate(group["gems"], 1):
                    if not group.get("source") or (
                        not self.engine.profile.equipment_links_skills
                        and gem["support"]
                    ):
                        holdings[f"Gem {group['index']}.{index}"] = self._gem(gem)
            self._holdings, self._revision = holdings, self.engine.revision
        return self._holdings

    def _price(self, asset: _Asset) -> Decimal | None:
        if asset not in self._quotes:
            if asset.kind == "unique":
                price = self.prices.unique(asset.name, asset.variant or None)
                # PoB version labels often identify a patch rather than a market variant.
                if price is None and not asset.variant.endswith(" Flasks"):
                    price = self.prices.unique(asset.name)
            elif asset.kind == "gem":
                price = self.prices.gem(
                    asset.name, asset.level, asset.quality, self._levels.get(asset.name)
                )
            elif asset.kind == "rune":
                quote = getattr(self.prices, "rune", None)
                price = quote(asset.name) if quote else None
            else:
                price = self.prices.base(asset.name)
            self._quotes[asset] = price
        return self._quotes[asset]

    def _bill(
        self, holdings: dict[str, _Asset], *, detail: bool = False
    ) -> tuple[Decimal, list[Purchase]] | None:
        owned = self._owned.copy()
        total = Decimal(0)
        purchases = []
        for slot, asset in holdings.items():
            if owned[asset]:
                owned[asset] -= 1
                continue
            price = self._price(asset)
            if price is None or self.per_item is not None and price > self.per_item:
                return None
            total += price
            if self.total is not None and total > self.total:
                return None
            if detail:
                variant = (
                    f"{asset.level}/{asset.quality}"
                    if asset.kind == "gem"
                    else asset.variant
                )
                purchases.append(
                    Purchase(slot, asset.kind, asset.name, variant, float(price))
                )
        return total, purchases

    def receipt(self) -> tuple[float, list[Purchase]]:
        holdings = self.holdings()
        bill = self._bill(holdings, detail=True)
        if bill is None:
            raise SearchError(
                "the loadout exceeds its divine limits or contains an unquoted acquisition"
            )
        return float(bill[0]), bill[1]

    def admits_unique_title(self, title: str) -> bool:
        """Rule out every form before expansion only when the market provides a price floor."""
        floor = getattr(self.prices, "lowest_unique_price", None)
        if title in self._owned_titles or floor is None:
            return True
        price = floor(title)
        return (
            price is not None
            and (self.total is None or price <= self.total)
            and (self.per_item is None or price <= self.per_item)
        )

    def item(
        self, slot: str, spec: Mapping[str, Any], info: Mapping[str, Any] | None = None
    ) -> bool:
        row = info
        if "craft" in spec:
            asset = _Asset("base", spec["craft"]["base"])
        elif info is not None:
            asset = self._item(info)
        else:
            row = self.engine.item_candidates(slot, [spec])[0]
            asset = self._item(row)
        holdings = {**self.holdings(), slot: asset}
        if self.engine.profile.has_runes:
            self._set_runes(
                holdings, slot, spec.get("runes", (row or {}).get("runes", ()))
            )
        return self._bill(holdings) is not None

    @staticmethod
    def _set_runes(
        holdings: dict[str, _Asset], slot: str, names: Sequence[str]
    ) -> None:
        prefix = slot + " rune "
        for key in tuple(holdings):
            if key.startswith(prefix):
                del holdings[key]
        for i, name in enumerate(names, 1):
            if name and name != "None":
                holdings[f"{prefix}{i}"] = _Asset("rune", name)

    def gems(
        self,
        gems: Sequence[Mapping[str, Any]],
        group: int | None = None,
        index: int = 1,
    ) -> bool:
        holdings = self.holdings().copy()
        for offset, gem in enumerate(gems, index):
            holdings[f"Gem {group if group is not None else 'new'}.{offset}"] = (
                self._gem(gem)
            )
        return self._bill(holdings) is not None
