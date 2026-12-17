"""정복전의 공식 전황을 검증하고 한 번의 수집 결과를 모든 요청에서 공유한다."""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import json
import logging
import sqlite3
from time import monotonic
from typing import Any

import httpx

from .war_store import WarStore

_LOG = logging.getLogger(__name__)
_LEAGUE = "Conquerors of Wraeclast"
_URL = "https://web.poecdn.com/api/endgame-castles/Conquerors%20of%20Wraeclast"
_FACTIONS = ("Ezomyte", "Maraketh", "Karui")
POLL_SECONDS = 45
WarFetcher = Callable[[], Awaitable[dict[str, Any]]]


class WarUnavailable(Exception):
    """표시할 수 있는 정상 전황이 아직 없다."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("정복전 시각에 시간대가 없습니다")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


async def _fetch(transport: httpx.AsyncBaseTransport | None) -> dict[str, Any]:
    async with httpx.AsyncClient(
        timeout=8,
        transport=transport,
        headers={
            "User-Agent": "POB-AGENT/1.0 (War Map; https://pobagent.com)",
            "Accept": "application/json",
        },
    ) as client:
        async with client.stream("GET", _URL) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > 1024 * 1024:
                    raise ValueError("성채 응답 크기 초과")
                body.extend(chunk)
    return json.loads(body)


def _valid_index(index: Any) -> bool:
    return type(index) is int and 0 <= index <= 99


def _castle(row: dict[str, Any]) -> dict[str, Any]:
    index = row["index"]
    adjacent = row["adjacent_castle_indices"]
    strength = row["relative_strength"]
    flags = row.get("flags")
    if flags is None:
        flags = {}
    if (
        not _valid_index(index)
        or type(row["block_x"]) is not int
        or type(row["block_y"]) is not int
        or row["faction"] not in _FACTIONS
        or not isinstance(row["account"], str)
        or not row["account"].strip()
        or type(row["commanders"]) is not int
        or row["commanders"] < 0
        or type(strength) not in (int, float)
        or not 0 <= strength <= 1
        or not isinstance(adjacent, list)
        or any(not _valid_index(i) or i == index for i in adjacent)
        or not isinstance(flags, dict)
        or not all(isinstance(v, bool) for v in flags.values())
    ):
        raise ValueError("성채 데이터 형식 오류")
    return {
        "index": index,
        "blockX": row["block_x"],
        "blockY": row["block_y"],
        "isEstimatedCoords": False,
        "captured": _timestamp(datetime.fromisoformat(row["captured"])),
        "faction": row["faction"],
        "account": row["account"],
        "relativeStrength": strength,
        "commanders": row["commanders"],
        "adjacentIndices": adjacent,
        "flags": flags,
        "underAttack": bool(flags.get("UnderAttack")),
        "isNeutral": False,
    }


def _graph(
    rows: list[dict[str, Any]], confirmed: dict[int, tuple[float, float]]
) -> list[dict[str, Any]]:
    castles = {}
    edges: dict[int, set[int]] = defaultdict(set)
    for row in rows:
        castle = _castle(row)
        index = castle["index"]
        if index in castles:
            raise ValueError("중복된 성채 번호")
        castles[index] = castle
        for neighbor in castle["adjacentIndices"]:
            edges[index].add(neighbor)
            edges[neighbor].add(index)

    # 다른 성채가 가리키는 미점령지만 복원한다. 과거에 확정한 좌표가 보간보다 우선한다.
    for index in edges.keys() - castles.keys():
        adjacent = edges[index]
        if index in confirmed:
            x, y = confirmed[index]
        else:
            x = sum(castles[i]["blockX"] for i in adjacent) / len(adjacent)
            y = sum(castles[i]["blockY"] for i in adjacent) / len(adjacent)
        castles[index] = {
            "index": index,
            "blockX": x,
            "blockY": y,
            "isEstimatedCoords": index not in confirmed,
            "captured": None,
            "faction": "Neutral",
            "account": None,
            "relativeStrength": 0,
            "commanders": 0,
            "flags": {},
            "underAttack": False,
            "isNeutral": True,
        }
    for index, castle in castles.items():
        castle["adjacentIndices"] = sorted(edges[index])
        # 중립지는 어느 세력의 전선이나 후방에도 포함하지 않는다.
        neighbors = Counter(
            castles[i]["faction"] for i in edges[index] if not castles[i]["isNeutral"]
        )
        friendly = neighbors[castle["faction"]]
        enemies = 0 if castle["isNeutral"] else sum(neighbors.values()) - friendly
        castle.update(
            isFrontline=enemies > 0,
            enemyNeighborCount=enemies,
            friendlyNeighborCount=friendly,
        )
    return [castles[i] for i in sorted(castles)]


def _lords(captured: list[dict[str, Any]]) -> list[dict[str, Any]]:
    holdings: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in captured:
        holdings[c["account"]].append(c)
    lords = []
    for account, owned in holdings.items():
        counts = Counter(c["faction"] for c in owned)
        lords.append(
            {
                "account": account,
                "castleCount": len(owned),
                "primaryFaction": counts.most_common(1)[0][0],
                "factions": dict(counts),
                "totalCommanders": sum(c["commanders"] for c in owned),
                "avgStrength": sum(c["relativeStrength"] for c in owned) / len(owned),
                "castleIndices": [c["index"] for c in owned],
                "underAttackCount": sum(c["underAttack"] for c in owned),
            }
        )
    lords.sort(
        key=lambda lord: (
            -lord["castleCount"],
            -lord["totalCommanders"],
            lord["account"],
        )
    )
    return [dict(lord, rank=i) for i, lord in enumerate(lords[:50], 1)]


def _build_state(
    raw: dict[str, Any], confirmed: dict[int, tuple[float, float]], now: datetime
) -> dict[str, Any]:
    rows = raw["data"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError("성채 목록이 없거나 크기가 잘못되었습니다")
    last_update = _timestamp(datetime.fromisoformat(raw["meta"]["last_update"]))
    castles = _graph(rows, confirmed)
    captured = [c for c in castles if not c["isNeutral"]]
    counts = Counter(c["faction"] for c in castles)
    front = sum(c["isFrontline"] for c in captured)
    fields = (
        "index",
        "faction",
        "account",
        "commanders",
        "relativeStrength",
        "isFrontline",
        "underAttack",
        "captured",
    )
    summaries = [{k: c[k] for k in fields} for c in captured]
    strongest = sorted(
        summaries, key=lambda c: (-c["commanders"], -c["relativeStrength"], c["index"])
    )
    recent = sorted(
        summaries, key=lambda c: datetime.fromisoformat(c["captured"]), reverse=True
    )
    return {
        "meta": {
            "league": _LEAGUE,
            "lastUpdate": last_update,
            "fetchedAt": _timestamp(now),
            "nextPollSec": POLL_SECONDS,
            "stale": False,
            "totalCastles": len(castles),
            "capturedCastles": len(captured),
            "frontlineCount": front,
            "interiorCount": len(captured) - front,
            "underAttackCount": sum(c["underAttack"] for c in captured),
            "totalCommanders": sum(c["commanders"] for c in captured),
            "bounds": {
                "minX": min(c["blockX"] for c in castles),
                "maxX": max(c["blockX"] for c in castles),
                "minY": min(c["blockY"] for c in castles),
                "maxY": max(c["blockY"] for c in castles),
            },
        },
        "factions": {f: counts[f] for f in (*_FACTIONS, "Neutral")},
        "castles": castles,
        "lords": _lords(captured),
        "fortresses": [dict(c, rank=i) for i, c in enumerate(strongest[:30], 1)],
        "recentCaptures": recent[:25],
    }


class WarService:
    """앱당 한 수집기만 두고 저장에 성공한 전황을 한 번에 교체한다."""

    def __init__(
        self,
        store: WarStore,
        *,
        fetcher: WarFetcher | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], datetime] = _utc_now,
        allow_on_demand_fetch: bool = False,
    ) -> None:
        self._store = store
        self._fetcher = fetcher or (lambda: _fetch(transport))
        self._clock = clock
        self._on_demand = allow_on_demand_fetch
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._next_poll = 0.0
        self._current: dict[str, Any] | None = None
        self._loaded = False

    def start(self, *, immediate: bool = True) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(immediate), name="war-atlas")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self, immediate: bool) -> None:
        if not immediate:
            await asyncio.sleep(POLL_SECONDS)
        while True:
            await self.poll_once(only_if_due=True)
            await asyncio.sleep(max(0.0, self._next_poll - monotonic()))

    def _with_history(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            **state,
            "recentEvents": self._store.events(40),
            "historySummary": self._store.summary(),
        }

    def _restore(self) -> dict[str, Any] | None:
        state = self._store.latest()
        if state is None:
            return None
        # 재시작 직후에는 다음 공식 조회가 성공하기 전까지 저장본임을 밝힌다.
        state["meta"]["stale"] = True
        return self._with_history(state)

    def _save(self, raw: dict[str, Any]) -> dict[str, Any]:
        state = _build_state(raw, self._store.coords(), self._clock())
        self._store.save(state)
        return self._with_history(state)

    async def poll_once(self, *, only_if_due: bool = False) -> bool:
        async with self._lock:
            if only_if_due and monotonic() < self._next_poll:
                return self._current is not None and not self._current["meta"]["stale"]
            try:
                raw = await asyncio.wait_for(self._fetcher(), timeout=12)
                self._current = await asyncio.to_thread(self._save, raw)
                self._loaded = True
                return True
            except (
                httpx.HTTPError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                OverflowError,
                RecursionError,
                sqlite3.Error,
            ) as exc:
                _LOG.warning("정복전 수집 실패 (%s)", type(exc).__name__)
                if self._current is not None:
                    self._current = {
                        **self._current,
                        "meta": {**self._current["meta"], "stale": True},
                    }
                return False
            finally:
                self._next_poll = monotonic() + POLL_SECONDS

    async def state(self) -> dict[str, Any]:
        # 주기 수집 중에는 이미 확보한 전황을 외부 요청 완료까지 기다리지 않고 제공한다.
        if (
            self._on_demand
            and (self._task is None or self._current is None)
            and monotonic() >= self._next_poll
        ):
            await self.poll_once(only_if_due=True)
        if not self._loaded:
            async with self._lock:
                if not self._loaded:
                    self._current = await asyncio.to_thread(self._restore)
                    self._loaded = True
        if self._current is None:
            raise WarUnavailable
        return self._current

    async def history(self, window: str) -> bytes:
        return await asyncio.to_thread(self._store.history_json, window, self._clock())

    async def castle(self, index: int) -> dict[str, Any] | None:
        state = await self.state()
        castles = {c["index"]: c for c in state["castles"]}
        castle = castles.get(index)
        if castle is None:
            return None
        return {
            "castle": castle,
            "neighbors": [castles[i] for i in castle["adjacentIndices"]],
            "events": await asyncio.to_thread(self._store.events, 50, index),
            "lordCastles": [
                i
                for i, c in castles.items()
                if castle["account"] and c["account"] == castle["account"]
            ],
        }
