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
        self.engine, self.prices = engine, prices
        self.total = Decimal(str(total)) if total is not None else None
        self.per_item = Decimal(str(per_item)) if per_item is not None else None
        self._levels = {g["name"]: g["maxLevel"] for g in engine.gems()}
        self._revision = -1
        self._holdings: dict[str, _Asset] = {}
        self._quotes: dict[_Asset, Decimal | None] = {}
        self._owned = Counter(self.holdings().values()) if owned else Counter()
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
            holdings = {
                s["name"]: self._item(s["item"])
                for s in self.engine.item_slots()
                if s.get("item")
            }
            for group in self.engine.get_skills()["groups"]:
                if not group.get("source"):
                    for index, gem in enumerate(group["gems"], 1):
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

    def item(
        self, slot: str, spec: Mapping[str, Any], info: Mapping[str, Any] | None = None
    ) -> bool:
        if "craft" in spec:
            asset = _Asset("base", spec["craft"]["base"])
        elif info is not None:
            asset = self._item(info)
        else:
            row = self.engine.item_candidates(slot, [spec])[0]
            asset = self._item(row)
        return self._bill({**self.holdings(), slot: asset}) is not None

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
