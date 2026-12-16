"""Cached, exact-match reference prices from the public poe.ninja economy feeds."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import DecimalException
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


def _index(game: GameId, kind: str, category: str, league: str, data: Any) -> _Overview:
    index = _Overview()
    if category == "Currency":
        core = data["core"]
        if not isinstance(core, dict) or any(
            obj.get("league", league) != league for obj in (data, core)
        ):
            raise ValueError("invalid currency overview")
        index.rates = _reference_rates(core)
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
        if category == "Currency" and price > 0:
            slug = _CURRENCY_IDS.get(line["id"], line["id"])
            if slug in _TRADE_CURRENCIES:
                # Prefer the reference over the independently rounded quote.
                index.rates.setdefault(slug, price)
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
                PriceTable.overview_path(game, league, category),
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
        now = time()
        if (
            feed.failed
            or now - feed.checked_at > 86400
            or (
                feed.source_updated_at is not None
                and now - feed.source_updated_at > _STALE_AFTER
            )
        ):
            return {**result, "stale": True}
        if len(feed.data.rates) < 2:
            return result
        return {**result, "available": True, "ratesToDivine": feed.data.rates.copy()}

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
