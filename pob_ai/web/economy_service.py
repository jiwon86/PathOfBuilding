"""Cached, exact-match reference prices from the public poe.ninja economy feeds."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal, DecimalException
from email.utils import parsedate_to_datetime
from functools import partial
from http.client import HTTPException
import json
import math
import re
from threading import Lock
from time import time
from typing import Any, Generic, TypeVar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pob_ai.games import GameId, PROFILES
from pob_ai.ladder import PriceTable

from .i18n_bundle import I18nBundle, I18nBundleError, canonical_item_name

_ORIGIN = "https://poe.ninja"
_AGENT = "POB-AGENT/1.0 (economy reference; https://pobagent.com)"
_MAX_BYTES = 16 * 1024 * 1024
_STALE_AFTER = 6 * 3600
_UNAVAILABLE = "poe.ninja 시세를 확인할 수 없습니다."
_T = TypeVar("_T")
_TRADE_CURRENCIES = {
    "divine",
    "exalted",
    "chaos",
    "alch",
    "regal",
    "annul",
    "vaal",
    "mirror",
    "chance",
    "gcp",
    "aug",
    "transmute",
    "alt",
    "scour",
    "fusing",
    "jewellers",
    "chromatic",
    "chisel",
    "blessed",
    "artificer",
    "lesser-jewellers",
    "greater-jewellers",
    "perfect-jewellers",
    "fracturing",
    "hinekoras-lock",
}
_CURRENCY_IDS = {
    "chrome": "chromatic",
    "artificers": "artificer",
    "fracturing-orb": "fracturing",
    "lesser-jewellers-orb": "lesser-jewellers",
    "greater-jewellers-orb": "greater-jewellers",
    "perfect-jewellers-orb": "perfect-jewellers",
}
_CRAFT_FEEDS = {
    "omen": "Ritual",
    "essence": "Essences",
    "rune": "Runes",
    "soul_core": "SoulCores",
    "idol": "Idols",
    "desecrate": "Abyss",
    "abyssal_eye": "Abyss",
}
_CRAFT_NAME_HINTS = {
    "omen": "Ritual",
    "essence": "Essences",
    "rune": "Runes",
    "soul core": "SoulCores",
    "idol": "Idols",
    "jawbone": "Abyss",
    "rib": "Abyss",
    "collarbone": "Abyss",
    "cranium": "Abyss",
}
# PriceTable 기본 거래소 조회 목록 밖의 PoE 2 제작 전용 거래소 분류(심연 뼈 등).
_POE2_CRAFT_EXCHANGE_FEEDS = frozenset({"Abyss"})
_REFERENCE_ORBS = {
    "divine orb": "divine",
    "exalted orb": "exalted",
    "chaos orb": "chaos",
}
_VARIANT_FIELDS = (
    "variant",
    "links",
    "corrupted",
    "divineValue",
    "exaltedValue",
    "chaosValue",
    "listingCount",
    "lowSample",
)


def _http_time(header: str | None) -> int | None:
    if not header:
        return None
    try:
        return int(parsedate_to_datetime(header).timestamp())
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass
class _Feed(Generic[_T]):
    """Keep the last valid representation across revalidation and transient failures."""

    data: _T | None = None
    etag: str | None = None
    checked_at: int | None = None
    source_updated_at: int | None = None
    refresh_at: int = 0
    failed: bool = False
    lock: Lock = field(default_factory=Lock)

    def stale(self, now: float) -> bool:
        return (
            self.failed
            or self.checked_at is None
            or now - self.checked_at > 86400
            or (
                self.source_updated_at is not None
                and now - self.source_updated_at > _STALE_AFTER
            )
        )

    def refresh(self, path: str, decode: Callable[[Any], _T], ttl: int) -> None:
        now = int(time())
        if now < self.refresh_at:
            return
        headers = {"User-Agent": _AGENT, "Accept": "application/json"}
        if self.etag:
            headers["If-None-Match"] = self.etag
        try:
            with urlopen(
                Request(_ORIGIN + path, headers=headers), timeout=4
            ) as response:
                body = response.read(_MAX_BYTES + 1)
                if len(body) > _MAX_BYTES:
                    raise ValueError("economy response too large")
                data = decode(json.loads(body))
                metadata = response.headers
                self.source_updated_at = _http_time(metadata.get("Last-Modified"))
                self.etag = metadata.get("ETag")
                self.data = data
        except HTTPError as exc:
            exc.close()
            if exc.code != 304 or self.data is None:
                retry = exc.headers.get("Retry-After", "")
                wait_until = now + int(retry) if retry.isdigit() else _http_time(retry)
                self.refresh_at = max(now + 300, wait_until or 0)
                self.failed = True
                return
            metadata = exc.headers
            self.etag = metadata.get("ETag", self.etag)
        except (
            OSError,
            HTTPException,
            KeyError,
            ValueError,
            TypeError,
            DecimalException,
            OverflowError,
            RecursionError,
        ):
            self.refresh_at = now + 300
            self.failed = True
            return
        age = re.search(r"\bmax-age=(\d+)", metadata.get("Cache-Control", ""))
        self.checked_at = int(time())
        self.refresh_at = self.checked_at + max(ttl, int(age[1]) if age else 0)
        self.failed = False


def _leagues(data: Any) -> tuple[str, ...]:
    # Each league can populate every overview, so bound the registry as well as each body.
    if not isinstance(data, list) or not 1 <= len(data) <= 16:
        raise ValueError("invalid league response size")
    ids = tuple(row["id"] for row in data)
    if not all(_field(league) == league for league in ids):
        raise ValueError("invalid league id")
    return ids


def _number(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    if isinstance(value, bool) or not math.isfinite(number) or number < 0:
        raise ValueError("invalid quote")
    return number


@dataclass
class _Overview:
    by_name: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    rates: dict[str, float] = field(default_factory=dict)


def _reference_rates(core: dict[str, Any]) -> dict[str, float]:
    # core.rates[c] is units of c per primary, whereas line.primaryValue is
    # units of primary per item. The primary itself can be absent from lines.
    primary = core["primary"]
    rates = core.get("rates", {})
    if primary not in {"divine", "exalted", "chaos"} or not isinstance(rates, dict):
        raise ValueError("invalid currency reference")
    divine = 1.0 if primary == "divine" else _number(rates.get("divine"))
    if not divine:
        raise ValueError("missing divine conversion rate")
    values = {"divine": 1.0, primary: divine}
    for currency, raw in rates.items():
        slug = _CURRENCY_IDS.get(currency, currency)
        if slug in _TRADE_CURRENCIES and slug not in values:
            units = _number(raw)
            if units and (price := _number(divine / units)):
                values[slug] = price
    return values


def _overview_path(game: GameId, league: str, kind: str, category: str) -> str:
    # PriceTable 기본 목록 밖의 PoE 2 제작 전용 거래소 분류는 직접 거래소 경로를 만든다.
    if (
        kind == "exchange"
        and category in _POE2_CRAFT_EXCHANGE_FEEDS
        and category not in PriceTable.overview_categories(game, "exchange")
    ):
        query = urlencode({"league": league, "type": category})
        return f"/{game}/api/economy/exchange/current/overview?{query}"
    return PriceTable.overview_path(game, league, category)


def _decode_exchange_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """PriceTable 기본 조회 목록 밖의 PoE 2 거래소 개요(Abyss 등)를 표준 행으로 변환한다."""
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
        if isinstance(raw, bool):
            raise ValueError(f"invalid {currency} conversion rate")
        factor = Decimal(str(raw))
        if not factor.is_finite() or factor <= 0:
            raise ValueError(f"invalid {currency} conversion rate")
        return factor

    divine, chaos, exalted = rate("divine"), rate("chaos"), rate("exalted")
    if divine is None:
        raise ValueError("missing divine conversion rate")
    items = data["items"] if "items" in data else core["items"]
    names = {item["id"]: item["name"] for item in items}
    rows: list[dict[str, Any]] = []
    for line in lines:
        raw = line["primaryValue"]
        if isinstance(raw, bool):
            raise ValueError("invalid quote")
        value = Decimal(str(raw)) if raw is not None else None
        rows.append(
            {
                "name": names[line["id"]],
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
                "listingCount": None,
                "volumePrimaryValue": line.get("volumePrimaryValue"),
                "priceChange7d": None,
                "sparkline": None,
            }
        )
    return rows


def _index(game: GameId, kind: str, category: str, league: str, data: Any) -> _Overview:
    index = _Overview()
    line_rates: dict[str, float | None] = {}
    if kind == "exchange":
        if not isinstance(data, dict):
            raise ValueError("invalid exchange overview")
        core = data.get("core", {})
        if not isinstance(core, dict) or any(
            obj.get("league", league) != league for obj in (data, core)
        ):
            raise ValueError("invalid exchange league")
        if category == "Currency":
            index.rates = _reference_rates(core)
    if (
        kind == "exchange"
        and category in _POE2_CRAFT_EXCHANGE_FEEDS
        and category not in PriceTable.overview_categories(game, "exchange")
    ):
        rows = _decode_exchange_rows(data)
    else:
        rows = PriceTable.overview_rows(game, category, data, include_trends=True)
    for row, line in zip(rows, data["lines"], strict=True):
        name = row["name"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("missing item name")
        price = _number(row["divineValue"])
        if price is None:
            continue
        count = row.get("listingCount") if kind == "unique" else None
        if count is not None and (type(count) is not int or count < 0):
            raise ValueError("invalid listing count")
        if any(
            v is not None and not isinstance(v, str)
            for v in (row.get("baseType"), row.get("variant"))
        ):
            raise ValueError("invalid item identity")
        if row.get("corrupted") is not None and not isinstance(row["corrupted"], bool):
            raise ValueError("invalid corruption flag")
        links = row.get("links")
        if links is not None and (type(links) is not int or links < 0):
            raise ValueError("invalid link count")
        if (
            category == "Currency"
            and not row.get("variant")
            and not row.get("corrupted")
        ):
            slug = _CURRENCY_IDS.get(line["id"], line["id"])
            if slug in _TRADE_CURRENCIES and slug not in index.rates:
                # Only a single plain observation can supply a missing core rate.
                line_rates[slug] = None if slug in line_rates else price
        index.by_name.setdefault(name.casefold(), []).append(
            {
                "name": name,
                "baseType": row.get("baseType") or None,
                "variant": row.get("variant") or None,
                "links": links,
                "corrupted": row.get("corrupted"),
                "kind": kind,
                "divineValue": price,
                "chaosValue": _number(row.get("chaosValue")),
                "exaltedValue": _number(row.get("exaltedValue")),
                "priceChange7d": row["priceChange7d"],
                "sparkline": row["sparkline"],
                "listingCount": count,
                "volumePrimaryValue": _number(row.get("volumePrimaryValue"))
                if kind == "exchange"
                else None,
                "lowSample": count is not None and count < 5,
            }
        )
    index.rates.update({key: value for key, value in line_rates.items() if value})
    return index


def _field(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 128
        or not value.isprintable()
    ):
        raise ValueError("시세 조회에는 한 줄의 이름과 분류만 입력할 수 있습니다.")
    return value.strip()


def _craft_materials(
    materials: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, str], set[str]]:
    names: dict[str, str] = {}
    duplicates: set[str] = set()
    categories: set[str] = set()
    for material in materials:
        key = _field(material.get("id", ""))
        name = _field(
            material.get("economyName") or material.get("name", "")
        ).casefold()
        if key in names:
            duplicates.add(key)
        names[key] = name
        # 고유 이름이 있는 소켓류·훼손 뼈는 번들의 kind를 우선 사용한다.
        category = _CRAFT_FEEDS.get(material.get("kind", ""))
        if category:
            categories.add(category)
        elif match := re.search(
            r"\b(omen|essence|rune|soul core|idol|jawbone|rib|collarbone|cranium)\b",
            name,
        ):
            categories.add(_CRAFT_NAME_HINTS[match[1]])
    for key in duplicates:
        del names[key]
    return names, categories


def _quote_rank(
    item: dict[str, Any], variant: str | None
) -> tuple[bool, int, str, int]:
    """Prefer the requested plain quote, then the best represented actual row."""
    name = (item["variant"] or "").casefold()
    links = item["links"]
    count = item["listingCount"]
    return (
        name != (variant or "") or links is not None,
        -count if count is not None else 1,
        name,
        links if links is not None else -1,
    )


class EconomyService:
    """One cache per app. Only provider-advertised leagues and fixed categories are keys."""

    def __init__(self, *, bundle: I18nBundle | None = None) -> None:
        self._bundle = bundle
        self._lists = {game: _Feed[tuple[str, ...]]() for game in PROFILES}
        self._feeds: dict[GameId, dict[tuple[str, str], _Feed[_Overview]]] = {
            game: {} for game in PROFILES
        }
        self._locks = {game: Lock() for game in PROFILES}
        # Bound parallel cold-cache requests across all crafting clients.
        self._craft_pool = ThreadPoolExecutor(
            max_workers=3, thread_name_prefix="craft-prices"
        )

    def close(self) -> None:
        self._craft_pool.shutdown()

    def _league_ids(self, game: GameId) -> tuple[str, ...]:
        # Share a single registry refresh without waiting for item overview downloads.
        registry = self._lists[game]
        with registry.lock:
            previous = registry.data
            registry.refresh(f"/{game}/api/economy/leagues", _leagues, 900)
            if registry.data and registry.data != previous:
                feeds = self._feeds[game]
                for key in list(feeds):
                    if key[0] not in registry.data:
                        del feeds[key]
            return registry.data if registry.data and not registry.failed else ()

    def leagues(self, game: GameId) -> dict[str, Any]:
        if game not in PROFILES:
            raise ValueError("잘못된 게임입니다.")
        ids = self._league_ids(game)
        return {
            "game": game,
            "defaultLeague": ids[0] if ids else None,
            "leagues": list(ids),
        }

    def _overview(
        self, game: GameId, league: str, kind: str, category: str
    ) -> _Feed[_Overview]:
        with self._lists[game].lock:
            feeds = self._feeds[game]
            key = (league, category)
            if key not in feeds:
                feeds[key] = _Feed()
            feed = feeds[key]
        # A craft quote shares the Currency refresh with ordinary lookups,
        # without queueing behind downloads of unrelated item categories.
        with feed.lock:
            feed.refresh(
                _overview_path(game, league, kind, category),
                partial(_index, game, kind, category, league),
                1800 if game == "poe2" else 900,
            )
        return feed

    def currency_rates(self, game: GameId, league: str | None = None) -> dict[str, Any]:
        if game not in PROFILES:
            raise ValueError("잘못된 게임입니다.")
        if league is not None:
            league = _field(league)
        result: dict[str, Any] = {
            "available": False,
            "league": league,
            "baseCurrency": "divine",
            "ratesToDivine": {},
            "source": "poe.ninja",
            "checkedAtUnix": None,
            "sourceUpdatedAtUnix": None,
            "stale": False,
        }
        leagues = self._league_ids(game)
        if not leagues:
            return result
        league = league or leagues[0]
        if league not in leagues:
            return result
        feed = self._overview(game, league, "exchange", "Currency")
        result.update(
            league=league,
            checkedAtUnix=feed.checked_at,
            sourceUpdatedAtUnix=feed.source_updated_at,
        )
        if feed.data is None or feed.checked_at is None:
            return result
        if feed.stale(time()):
            return {**result, "stale": True}
        if len(feed.data.rates) < 2:
            return result
        return {**result, "available": True, "ratesToDivine": feed.data.rates.copy()}

    def craft_prices(
        self,
        game: GameId,
        materials: Iterable[Mapping[str, Any]],
        league: str | None = None,
    ) -> dict[str, Any]:
        """Quote one bundle against a common, fresh Divine/Exalted rate."""
        if game not in PROFILES:
            raise ValueError("잘못된 게임입니다.")
        if league is not None:
            league = _field(league)
        names, categories = _craft_materials(materials)
        leagues = self._league_ids(game)
        if league is None and leagues:
            league = leagues[0]
        prices: dict[str, dict[str, float]] = {}
        result: dict[str, Any] = {
            "game": game,
            "league": league,
            "updatedAt": None,
            "divineToExalted": None,
            "prices": prices,
        }
        if league is None or league not in leagues:
            return result
        overview = partial(self._overview, game, league, "exchange")
        currency = overview("Currency")
        if (
            currency.data is None
            or currency.checked_at is None
            or currency.stale(time())
        ):
            return result
        rates = currency.data.rates
        exalted = rates.get("exalted")
        if not exalted or not math.isfinite(1 / exalted):
            return result

        allowed_categories = set(PriceTable.overview_categories(game, "exchange"))
        if game == "poe2":
            allowed_categories.update(_POE2_CRAFT_EXCHANGE_FEEDS)
        categories.intersection_update(allowed_categories)
        feeds = [currency, *self._craft_pool.map(overview, sorted(categories))]
        now = time()
        if currency.stale(now):
            return result
        # Index each needed feed once. A repeated ordinary name is ambiguous
        # even if the provider quotes the same price for both observations.
        requested = set(names.values())
        quotes: dict[str, tuple[float, int]] = {}
        ambiguous: set[str] = set()
        for feed in feeds:
            if feed.data is None or feed.checked_at is None or feed.stale(now):
                continue
            stamp = feed.source_updated_at or feed.checked_at
            for name in requested.intersection(feed.data.by_name):
                for row in feed.data.by_name[name]:
                    if row["variant"] or row["corrupted"]:
                        continue
                    if name in quotes:
                        ambiguous.add(name)
                    quotes[name] = row["divineValue"], stamp

        rate_stamp = currency.source_updated_at or currency.checked_at
        updated_at = rate_stamp
        exalted_unit = Decimal(str(exalted))
        for key, name in names.items():
            if name in ambiguous:
                continue
            # The provider may omit its primary orb from the item list.
            rate = rates.get(_REFERENCE_ORBS.get(name, key))
            if rate is None and name not in quotes:
                continue
            divine, stamp = (rate, rate_stamp) if rate is not None else quotes[name]
            value = float(Decimal(str(divine)) / exalted_unit)
            if value > 0 and math.isfinite(value):
                prices[key] = {"divine": divine, "exalted": value}
                updated_at = min(updated_at, stamp)
        result.update(updatedAt=updated_at, divineToExalted=1 / exalted)
        return result

    def lookup(
        self,
        game: GameId,
        *,
        name: str,
        base: str | None = None,
        kind: str = "unique",
        corrupted: bool = False,
        league: str | None = None,
        variant: str | None = None,
    ) -> dict[str, Any]:
        if (
            game not in PROFILES
            or kind not in ("unique", "exchange")
            or not isinstance(corrupted, bool)
        ):
            raise ValueError("잘못된 게임, 시세 분류 또는 타락 여부입니다.")
        name = _field(name)
        if base is not None:
            base = _field(base)
        if variant is not None:
            variant = _field(variant).casefold()
        if league is not None:
            league = _field(league)
        result: dict[str, Any] = {
            "available": False,
            "source": "poe.ninja",
            "game": game,
            "league": league,
            "checkedAt": None,
            "sourceUpdatedAt": None,
            "stale": False,
            "warning": None,
            "item": None,
        }
        # Never queue a second item lookup behind the game's category scan.
        lock = self._locks[game]
        if not lock.acquire(blocking=False):
            return {**result, "warning": "시세를 갱신하고 있습니다."}
        try:
            try:
                canonical_name = canonical_item_name(game, name, self._bundle)
                canonical_base = (
                    canonical_item_name(game, base, self._bundle)
                    if base is not None
                    else None
                )
            except I18nBundleError:
                return {**result, "warning": "한글 아이템 사전을 불러오지 못했습니다."}
            if not canonical_name or (base is not None and not canonical_base):
                return {
                    **result,
                    "warning": "한글 이름을 하나의 항목으로 확정할 수 없습니다.",
                }
            leagues = self._league_ids(game)
            if not leagues:
                return {**result, "warning": _UNAVAILABLE}
            league = league or leagues[0]
            if league not in leagues:
                return {**result, "warning": "해당 리그의 시세를 제공하지 않습니다."}
            result["league"] = league
            candidates = []
            interrupted = False
            for category in PriceTable.overview_categories(game, kind):
                feed = self._overview(game, league, kind, category)
                if feed.data is None:
                    return {**result, "warning": _UNAVAILABLE}
                interrupted |= feed.failed
                for item in feed.data.by_name.get(canonical_name, ()):
                    # Unmarked observations can support only the ordinary lookup.
                    if (item["corrupted"] is True) != corrupted:
                        continue
                    if (
                        canonical_base is not None
                        and (item["baseType"] or "").casefold() != canonical_base
                    ):
                        continue
                    candidates.append((feed, item))
            matches = [
                (source, row)
                for source, row in candidates
                if (kind == "unique" and variant is None)
                or (row["variant"] or "").casefold() == (variant or "")
            ]
            if not matches:
                return {
                    **result,
                    "warning": _UNAVAILABLE
                    if interrupted
                    else "해당 조건과 일치하는 참고 시세가 없습니다.",
                }
            feed, first = matches[0]
            matched_base = (first["baseType"] or "").casefold()
            # A single reference must not blend different bases, sources or
            # duplicate observations with no distinguishing variant/link count.
            keys = {
                ((row["variant"] or "").casefold(), row["links"]) for _, row in matches
            }
            if (
                (kind == "exchange" and len(matches) > 1)
                or len(keys) != len(matches)
                or any(
                    source is not feed
                    or (row["baseType"] or "").casefold() != matched_base
                    for source, row in matches
                )
            ):
                return {
                    **result,
                    "warning": "시세 후보가 여러 개입니다. 베이스와 변형을 확인하세요.",
                }
            result.update(
                checkedAt=feed.checked_at, sourceUpdatedAt=feed.source_updated_at
            )
            now = time()
            if feed.checked_at is None or now - feed.checked_at > 86400:
                return {
                    **result,
                    "stale": True,
                    "warning": "시세 갱신이 중단되었습니다.",
                }
            stale = interrupted or (
                feed.source_updated_at is not None
                and now - feed.source_updated_at > _STALE_AFTER
            )
            item = min(
                (row for _, row in matches), key=lambda row: _quote_rank(row, variant)
            )
            if kind == "unique":
                variants = [
                    {key: row[key] for key in _VARIANT_FIELDS}
                    for source, row in candidates
                    if source is feed
                    and (row["baseType"] or "").casefold() == matched_base
                ]
                if len(variants) > 1:
                    result["variants"] = variants
            if stale:
                result["warning"] = (
                    "최신 시세를 확인하지 못했습니다. 이전 참고값입니다."
                )
            elif len(matches) > 1 and (
                item["links"] is not None or (item["variant"] and not variant)
            ):
                result["warning"] = (
                    "대표 후보의 참고 시세입니다. 변형과 링크 수를 확인하세요."
                )
            elif item["lowSample"]:
                result["warning"] = "매물 수가 적어 참고용으로만 사용하세요."
            quote = item.copy()
            if quote["sparkline"] is not None:
                quote["sparkline"] = quote["sparkline"].copy()
            return {**result, "available": True, "item": quote, "stale": stale}
        finally:
            lock.release()
