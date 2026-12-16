"""Exercise the public reference endpoint against a local economy provider."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Event, Thread
from typing import Any, NoReturn
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.testclient import TestClient

from pob_ai.games import GameId
from pob_ai.web import create_app, economy_service
from pob_ai.web.economy_service import EconomyService
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR

_START = 1_800_000_000
_LOOKUP = "/api/economy/poe2/lookup"
_LEAGUES = "/api/economy/poe2/leagues"
_UPSTREAM_LEAGUES = "/poe2/api/economy/leagues"
_CORE = {"primary": "exalted", "rates": {"divine": 0.01, "chaos": 0.25}}
_EXCHANGE_ITEMS = {
    "Fragments": ("Ancient Crisis Fragment", "고대 위기 조각"),
    "Essences": ("Essence of Haste", "가속의 에센스"),
    "Ritual": ("Omen of Whittling", "절사의 징조"),
    "Delirium": ("Ancient Diluted Liquid Ire", "고대 희석된 액체 진노"),
    "Breach": ("Adaptive Catalyst", "적응형 기폭제"),
    "Expedition": ("Blazing Flux", "맹렬한 유동체"),
}


def _overview(category: str) -> object:
    if category == "leagues":
        return [{"id": "Trial League"}, {"id": "Standard"}]
    if category == "UniqueAccessories":
        item = {"name": "Astramentis", "baseType": "Stellar Amulet", "listingCount": 3}
        return {
            "core": _CORE,
            "lines": [
                {
                    **item,
                    "primaryValue": 20,
                    "volumePrimaryValue": 99,
                    "sparkLine": {
                        "totalChange": -2.5,
                        "data": [0, None, True, "4", float("inf"), 10**400, 1.25, -2.5],
                    },
                },
                {
                    **item,
                    "primaryValue": 10,
                    "corrupted": True,
                    "sparkLine": {"totalChange": float("nan"), "data": [False, 4]},
                },
                {**item, "primaryValue": 3, "variant": "Alternate"},
                {**item, "primaryValue": 2, "baseType": "Other Amulet"},
            ],
        }
    if category == "Currency":
        return {
            "core": {
                "primary": "divine",
                "rates": {"chaos": 25, "exalted": 100},
                "items": [{"id": "chaos", "name": "Chaos Orb"}],
            },
            "lines": [
                {
                    "id": "chaos",
                    "primaryValue": 0.04,
                    "volumePrimaryValue": 42.5,
                    "listingCount": 999,
                    "sparkline": {"totalChange": 0, "data": [None, *range(20)]},
                }
            ],
        }
    if category in _EXCHANGE_ITEMS:
        return {
            "core": _CORE,
            "items": [{"id": "key", "name": _EXCHANGE_ITEMS[category][0]}],
            "lines": [{"id": "key", "primaryValue": 7, "volumePrimaryValue": 35}],
        }
    if category == "UniqueAccessory":
        return {
            "lines": [
                {
                    "name": "Mageblood",
                    "baseType": "Heavy Belt",
                    "divineValue": 7,
                    "chaosValue": 1020,
                    "count": 20,
                    "listingCount": 8,
                    "sparkline": {"totalChange": 3.25, "data": [None, 3.25]},
                },
                {
                    "name": "Mageblood",
                    "baseType": "Heavy Belt",
                    "variant": "4 Flasks",
                    "divineValue": 13,
                    "listingCount": 80,
                },
            ]
        }
    if category == "UniqueArmour":
        armour = {"name": "Daresso's Defiance", "baseType": "Full Dragonscale"}
        variant = {"name": "Replica Armour", "baseType": "Plate"}
        return {
            "lines": [
                {
                    **armour,
                    "links": 6,
                    "divineValue": 4,
                    "listingCount": 10,
                    "chaosValue": 400,
                    "exaltedValue": 30,
                },
                {
                    **armour,
                    "links": 5,
                    "divineValue": 2,
                    "listingCount": 2,
                    "corrupted": False,
                },
                {**armour, "divineValue": 1, "listingCount": 6},
                {**armour, "links": 6, "divineValue": 3, "corrupted": True},
                {**variant, "variant": "Ice", "divineValue": 5, "listingCount": 6},
                {**variant, "variant": "Fire", "divineValue": 3, "listingCount": 19},
                {"name": "Ambiguous", "divineValue": 1, "links": 5},
                {"name": "Ambiguous", "divineValue": 3, "links": 5},
            ]
        }
    return {"lines": []}


@dataclass
class _Market:
    now: int = _START
    failed: str | None = None
    currency: object = field(default_factory=lambda: _overview("Currency"))
    currency_updated: int | None = None
    currency_max_age: int | None = None
    requests: list[tuple[str, str | None]] = field(default_factory=list)
    overview_started: Event = field(default_factory=Event)
    resume_overview: Event | None = None


@contextmanager
def market_site(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Market]:
    site = _Market()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            category = parse_qs(parts.query).get("type", ["leagues"])[0]
            etag = self.headers.get("If-None-Match")
            site.requests.append((self.path, etag))
            if category == "UniqueAccessories" and site.resume_overview is not None:
                site.overview_started.set()
                site.resume_overview.wait(timeout=5)
            if category == site.failed:
                self.send_error(503)
                return
            if etag == '"current"':
                self.send_response(304)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("ETag", '"current"')
            if category == "Currency" and site.currency_max_age is not None:
                self.send_header("Cache-Control", f"max-age={site.currency_max_age}")
            if category == "UniqueAccessories":
                self.send_header("Last-Modified", formatdate(_START - 60, usegmt=True))
            if category == "Currency" and site.currency_updated is not None:
                self.send_header(
                    "Last-Modified", formatdate(site.currency_updated, usegmt=True)
                )
            self.end_headers()
            data = site.currency if category == "Currency" else _overview(category)
            self.wfile.write(json.dumps(data).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        monkeypatch.setattr(
            economy_service, "_ORIGIN", f"http://127.0.0.1:{server.server_port}"
        )
        monkeypatch.setattr(economy_service, "time", lambda: site.now)
        try:
            yield site
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def market(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Market]:
    with market_site(monkeypatch) as site:
        yield site


def test_currency_rates_use_only_currency_and_share_item_quotes(
    market: _Market,
) -> None:
    service = EconomyService()
    assert not service.currency_rates("poe2", "Missing")["available"]
    assert market.requests == [(_UPSTREAM_LEAGUES, None)]
    result = service.currency_rates("poe2")
    assert result == {
        "available": True,
        "league": "Trial League",
        "baseCurrency": "divine",
        "ratesToDivine": {"divine": 1.0, "exalted": 0.01, "chaos": 0.04},
        "source": "poe.ninja",
        "checkedAtUnix": _START,
        "sourceUpdatedAtUnix": None,
        "stale": False,
    }
    result["ratesToDivine"].clear()
    assert service.currency_rates("poe2")["ratesToDivine"]["chaos"] == 0.04
    path = (
        "/poe2/api/economy/exchange/current/overview?league=Trial+League&type=Currency"
    )
    assert market.requests == [(_UPSTREAM_LEAGUES, None), (path, None)]
    assert (
        service.lookup("poe2", name="Chaos Orb", kind="exchange")["item"]["divineValue"]
        == 0.04
    )
    assert market.requests.count((path, None)) == 1


@pytest.mark.parametrize(
    ("game", "primary", "other"),
    [("poe1", "chaos", "exalted"), ("poe2", "exalted", "chaos")],
)
def test_currency_primary_omitted_from_lines_and_distinct_trade_ids(
    market: _Market, game: GameId, primary: str, other: str
) -> None:
    quotes = {
        "divine": 99.99,
        "alch": 0.1,
        "artificers": 2,
        "greater-jewellers-orb": 10,
        "chrome": 0.05,
        "fracturing-orb": 400,
        "greater-exalted-orb": 9,
        "mavens-chisel-of-avarice": 2,
        "vaal": 0,
        "mirror": None,
    }
    market.currency = {
        "core": {"primary": primary, "rates": {"divine": 0.01, other: 0.25}},
        "items": [{"id": k, "name": k} for k in quotes],
        "lines": [{"id": k, "primaryValue": v} for k, v in quotes.items()],
    }
    result = EconomyService().currency_rates(game, "Standard")
    assert result["available"] and result["league"] == "Standard"
    assert result["ratesToDivine"] == {
        "divine": 1,
        primary: 0.01,
        other: 0.04,
        "alch": 0.001,
        "artificer": 0.02,
        "greater-jewellers": 0.1,
        "chromatic": 0.0005,
        "fracturing": 4,
    }
    assert len(market.requests) == 2
    assert (
        market.requests[-1][0]
        == f"/{game}/api/economy/exchange/current/overview?league=Standard&type=Currency"
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"core": {"primary": "exalted", "rates": {}}, "lines": []},
        {"core": {"primary": "chaos", "rates": {"divine": float("nan")}}, "lines": []},
        {"core": {"primary": "divine", "rates": {"exalted": -1}}, "lines": []},
        {
            "core": {"primary": "divine", "rates": {"exalted": 1}},
            "lines": [],
            "league": "Standard",
        },
        {"core": None, "lines": []},
    ],
)
def test_invalid_currency_feed_cannot_supply_craft_rates(
    market: _Market, bad: object
) -> None:
    market.currency = bad
    result = EconomyService().currency_rates("poe2", "Trial League")
    assert not result["available"] and result["ratesToDivine"] == {}


def test_currency_rates_never_convert_with_failed_or_old_quotes(
    market: _Market,
) -> None:
    market.currency_updated = _START - 60
    service = EconomyService()
    assert service.currency_rates("poe2")["available"]
    market.now += 1801
    market.failed = "Currency"
    interrupted = service.currency_rates("poe2")
    assert not interrupted["available"] and interrupted["stale"]
    assert interrupted["ratesToDivine"] == {} and interrupted["checkedAtUnix"] == _START
    market.failed = None
    market.now += 301
    assert service.currency_rates("poe2")["available"]
    assert market.requests[-1][1] == '"current"'
    market.now += 6 * 3600
    old = service.currency_rates("poe2")
    assert (
        old["checkedAtUnix"] == market.now and old["sourceUpdatedAtUnix"] == _START - 60
    )
    assert not old["available"] and old["stale"] and old["ratesToDivine"] == {}


def test_exchange_rates_expire_even_when_provider_advertises_longer_ttl(
    market: _Market,
) -> None:
    market.currency_max_age = 2 * 86400
    service = EconomyService()
    assert service.currency_rates("poe1")["available"]
    market.now += 86401
    expired = service.currency_rates("poe1")
    assert expired["checkedAtUnix"] == _START and expired["sourceUpdatedAtUnix"] is None
    assert (
        expired["stale"] and not expired["available"] and expired["ratesToDivine"] == {}
    )


def test_active_leagues_share_lookup_cache_and_never_assume_standard(
    market: _Market, tmp_path: Path
) -> None:
    def no_worker(game: str) -> NoReturn:
        raise AssertionError(f"unexpected engine for {game}")

    app = create_app(
        public_mode=True, engine_factory=no_worker, session_store_dir=tmp_path
    )
    with TestClient(app) as client:
        assert client.get("/api/economy/poe3/leagues").status_code == 400
        assert client.get(_LEAGUES + "?league=Standard").status_code == 400
        assert not market.requests
        response = client.get(_LEAGUES)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "public, max-age=300"
        assert response.json() == {
            "game": "poe2",
            "defaultLeague": "Trial League",
            "leagues": ["Trial League", "Standard"],
        }
        assert market.requests == [(_UPSTREAM_LEAGUES, None)]
        lookup = client.get(_LOOKUP, params={"name": "Chaos Orb", "kind": "exchange"})
        assert lookup.json()["league"] == "Trial League"
        assert lookup.headers["cache-control"] == "no-store"
        assert client.get(_LEAGUES).json() == response.json()
        assert sum(path == _UPSTREAM_LEAGUES for path, _ in market.requests) == 1
        assert client.get("/api/economy/poe1/leagues").json()["game"] == "poe1"
        market.now += 901
        market.failed = "leagues"
        unavailable = client.get(_LEAGUES)
        assert unavailable.status_code == 200
        assert unavailable.json() == {
            "game": "poe2",
            "defaultLeague": None,
            "leagues": [],
        }
        assert market.requests[-1] == (_UPSTREAM_LEAGUES, '"current"')
        market.failed = None
        market.now += 301
        assert client.get(_LEAGUES).json() == response.json()


def test_leagues_remain_available_while_quotes_load(market: _Market) -> None:
    service = EconomyService()
    market.resume_overview = Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        quote = pool.submit(
            service.lookup, "poe2", name="Astramentis", base="Stellar Amulet"
        )
        try:
            assert market.overview_started.wait(timeout=3)
            leagues = pool.submit(service.leagues, "poe2").result(timeout=2)
            assert leagues["defaultLeague"] == "Trial League"
            assert pool.submit(service.currency_rates, "poe2").result(timeout=2)[
                "available"
            ]
            assert market.requests.count((_UPSTREAM_LEAGUES, None)) == 1
        finally:
            market.resume_overview.set()
        assert quote.result()["available"]


def test_public_lookup_is_exact_and_worker_free(
    market: _Market, tmp_path: Path
) -> None:
    def no_worker(game: str) -> NoReturn:
        raise AssertionError(f"unexpected engine for {game}")

    app = create_app(
        public_mode=True,
        engine_factory=no_worker,
        session_store_dir=tmp_path,
        i18n_bundle_dir=DEFAULT_BUNDLE_DIR,
    )
    with TestClient(app) as client:
        for path in (
            "/api/economy/poe3/lookup?name=A",
            _LOOKUP + "?name=A&name=B",
            _LOOKUP + "?name=A&text=raw",
            _LOOKUP + "?name=A&corrupted=1",
            _LOOKUP + "?name=A&kind=rare",
            _LOOKUP + "?name=A%0A%0DB",
            _LOOKUP + "?name=A&base=B%00",
            _LOOKUP + "?base=B",
        ):
            assert client.get(path).status_code == 400, path
        assert not market.requests
        response = client.get(
            _LOOKUP, params={"name": "별의 보석", "base": "별의 목걸이"}
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        data = response.json()
        assert data["available"] and data["warning"] and not data["stale"]
        assert data["league"] == "Trial League"
        assert data["item"] == {
            "name": "Astramentis",
            "baseType": "Stellar Amulet",
            "kind": "unique",
            "variant": None,
            "corrupted": None,
            "links": None,
            "divineValue": 0.2,
            "chaosValue": 5,
            "exaltedValue": 20,
            "priceChange7d": -2.5,
            "sparkline": [0, 1.25, -2.5],
            "lowSample": True,
            "listingCount": 3,
            "volumePrimaryValue": None,
        }
        assert [row["variant"] for row in data["variants"]] == [None, "Alternate"]
        paths = [p for p, _ in market.requests]
        assert paths[0] == _UPSTREAM_LEAGUES
        assert all(
            p.startswith(
                "/poe2/api/economy/stash/current/item/overview?league=Trial+League&type="
            )
            for p in paths[1:]
        )
        query = {"name": "astramentis", "base": "Stellar Amulet"}
        for key, value, expected in (
            ("variant", "alternate", 0.03),
            ("corrupted", "true", 0.1),
        ):
            match = client.get(_LOOKUP, params={**query, key: value}).json()
            assert match["item"]["divineValue"] == expected
            assert match["item"]["priceChange7d"] is None
            assert match["item"]["sparkline"] is None
        for params in (
            {"name": "Astramentis"},
            {**query, "base": "Heavy Belt"},
            {**query, "variant": "missing"},
            {**query, "league": "unknown"},
        ):
            missing = client.get(_LOOKUP, params=params).json()
            assert (
                not missing["available"]
                and missing["warning"]
                and missing["item"] is None
            )
        assert len(market.requests) == len(paths)


def test_currency_volume_and_game_specific_items(market: _Market) -> None:
    service = EconomyService()
    ambiguous = service.lookup("poe2", kind="exchange", name="분해의 수호하는 룬")
    assert not ambiguous["available"] and not market.requests
    result = service.lookup(
        "poe2", kind="exchange", name="카오스 오브", league="Standard"
    )
    assert result["sourceUpdatedAt"] is None and result["checkedAt"] == _START
    item = result["item"]
    assert item["volumePrimaryValue"] == 42.5 and item["listingCount"] is None
    assert item["divineValue"] == 0.04 and item["chaosValue"] == 1
    assert item["exaltedValue"] == 4
    assert item["corrupted"] is None and not result.get("variants")
    assert item["priceChange7d"] == 0 and item["sparkline"] == list(range(14))
    item["sparkline"].clear()
    cached = service.lookup(
        "poe2", kind="exchange", name="Chaos Orb", league="Standard"
    )
    assert cached["item"]["sparkline"] == list(range(14))
    assert (
        "/poe2/api/economy/exchange/current/overview?league=Standard&type=Currency",
        None,
    ) in market.requests
    belt = service.lookup("poe1", name="Mageblood")["item"]
    assert belt["exaltedValue"] is None
    assert belt["corrupted"] is None
    assert belt["priceChange7d"] == 3.25 and belt["sparkline"] is None
    assert (belt["divineValue"], belt["chaosValue"], belt["listingCount"]) == (
        7,
        1020,
        8,
    )


def test_poe2_exchange_materials_share_one_cached_scan(market: _Market) -> None:
    service = EconomyService()
    for category, (english, korean) in _EXCHANGE_ITEMS.items():
        quote = service.lookup("poe2", kind="exchange", name=korean)
        assert quote["available"], category
        item = quote["item"]
        assert item["name"] == english and item["kind"] == "exchange"
        assert item["divineValue"] == 0.07 and item["volumePrimaryValue"] == 35
        assert item["priceChange7d"] is None and item["sparkline"] is None
        path = "/poe2/api/economy/exchange/current/overview?league=Trial+League&type="
        assert market.requests.count((path + category, None)) == 1
    assert len(market.requests) == 1 + 5 + len(_EXCHANGE_ITEMS)


def test_unique_variants_preserve_link_and_corruption_identity(market: _Market) -> None:
    service = EconomyService()
    name = "Daresso's Defiance"
    result = service.lookup("poe1", name=name, base="Full Dragonscale")
    assert result["available"] and result["checkedAt"] == _START
    assert result["item"]["divineValue"] == 1
    assert result["item"]["corrupted"] is None and result["item"]["links"] is None
    by_links = {v["links"]: v for v in result["variants"]}
    assert set(by_links) == {None, 5, 6}
    assert by_links[6] == {
        "variant": None,
        "links": 6,
        "corrupted": None,
        "divineValue": 4,
        "chaosValue": 400,
        "exaltedValue": 30,
        "listingCount": 10,
        "lowSample": False,
    }
    assert by_links[5]["corrupted"] is False and by_links[5]["lowSample"]
    assert by_links[None]["divineValue"] == 1
    requests = len(market.requests)
    corrupted = service.lookup("poe1", name=name, corrupted=True)
    assert corrupted["item"]["corrupted"] is True and corrupted["item"]["links"] == 6
    assert corrupted["item"]["divineValue"] == 3 and not corrupted.get("variants")
    assert not service.lookup("poe1", name="Mageblood", corrupted=True)["available"]
    assert not service.lookup("poe1", name="Ambiguous")["available"]
    assert len(market.requests) == requests


def test_named_variants_respect_explicit_choice_and_cache_expiry(
    market: _Market,
) -> None:
    service = EconomyService()
    representative = service.lookup("poe1", name="Replica Armour")
    assert representative["available"] and representative["warning"]
    assert representative["item"]["variant"] == "Fire"
    assert len(representative["variants"]) == 2
    representative["variants"][0]["divineValue"] = 100
    exact = service.lookup("poe1", name="Replica Armour", variant="ice")
    assert exact["item"]["divineValue"] == 5
    assert {v["divineValue"] for v in exact["variants"]} == {3, 5}
    assert not service.lookup("poe1", name="Replica Armour", variant="unknown")[
        "available"
    ]
    market.now += 86401
    market.failed = "UniqueArmour"
    expired = service.lookup("poe1", name="Replica Armour")
    assert expired["stale"] and expired["item"] is None and not expired.get("variants")


def test_revalidation_and_interrupted_supply(market: _Market) -> None:
    service = EconomyService()

    def lookup() -> dict[str, Any]:
        return service.lookup("poe2", name="Astramentis", base="Stellar Amulet")

    initial = lookup()
    assert initial["checkedAt"] == _START
    market.now += 1801
    checked = lookup()
    assert market.requests[-1][1] == '"current"'
    assert checked["checkedAt"] == market.now
    assert checked["sourceUpdatedAt"] == initial["sourceUpdatedAt"] == _START - 60
    market.now += 1801
    market.failed = "UniqueAccessories"
    stale = lookup()
    assert stale["stale"] and stale["warning"] and stale["item"] == initial["item"]
    assert stale["checkedAt"] == checked["checkedAt"]
    count = len(market.requests)
    assert lookup() == stale and len(market.requests) == count
    market.now += 86401
    expired = lookup()
    assert expired["stale"] and not expired["available"] and expired["item"] is None
    market.now += 301
    market.failed = None
    old_source = lookup()
    assert old_source["available"] and old_source["stale"]
    assert old_source["checkedAt"] == market.now
    assert old_source["sourceUpdatedAt"] == _START - 60
