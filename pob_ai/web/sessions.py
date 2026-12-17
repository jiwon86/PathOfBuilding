"""웹 PoB 인터랙티브 세션 관리, 정적 카탈로그/트리 레이아웃 캐시 및 스냅샷 직렬화."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
import gzip
from hashlib import file_digest, sha256
import hmac
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Iterator, NotRequired, TypedDict, Unpack
from uuid import uuid4
from weakref import WeakValueDictionary

from pob_ai.engine import (
    Engine,
    EngineCommandError,
    EngineError,
    EngineStartupError,
    blocking_warnings,
    case_refusal,
    default_poe2_repo_root,
    normalize_poe2_xml,
    resolve_repo_root,
    worker_limit,
    worker_status,
)
from pob_ai.games import GameId
from pob_ai.measurability import summarize_build_measurability
from pob_ai.validate import describe, judge

from .admin_error_logs import audit_session_rows_for_anomalies
from .combat_presets import CONFIG_PRESETS
from .db_store import DbStore, TREE_LAYOUT_SCHEMA_VERSION
from .item_assets import ItemAssets
from .item_clipboard_normalizer import verify_clipboard_runes
from .item_flavour import lookup_unique_flavour
from .session_history import (
    BuildSnapshot,
    HistoryConflict,
    HistoryDirection,
    LegacyFileStamp,
    SessionHistory,
    TreeStamp,
    stored_stamp,
)
from .session_store import (
    DEFAULT_USER_BUILD_LIMIT,
    SessionStore,
    UserBuildLimitExceeded,
)

DEFAULT_SESSION_IDLE_TTL = 900.0
_MIB = 1024**2
_LOG = logging.getLogger(__name__)
_SHARE_STATS = ("CombinedDPS", "TotalEHP", "Life", "EnergyShield")
_ITEM_STATS = {
    "dps": "CombinedDPS",
    "ehp": "TotalEHP",
    "life": "Life",
    "es": "EnergyShield",
    "fireRes": "FireResist",
    "coldRes": "ColdResist",
    "lightningRes": "LightningResist",
    "chaosRes": "ChaosResist",
}
_RESIST_ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")
_SLOT_STATS = (
    *_ITEM_STATS.values(),
    *(f"Missing{element}Resist" for element in _RESIST_ELEMENTS),
    *(f"{element}ResistOverCap" for element in _RESIST_ELEMENTS),
)


_MAX_STATE_BLOB_CACHE = 128
# v5: PoE 2 캐릭터 문신 룬 슬롯(characterRunes, 룬 경락) 추가
# v6: PoE 2 어쌔신 프로스페로의 동전 슬롯(kind="coin", profile.coinSlots) 추가
# v7: 외부 PoE 2 빌드에서 중복된 룬과 그 계산 결과를 담은 상태 캐시 무효화
_STATE_BLOB_SCHEMA_VERSION = "v7"


@dataclass(frozen=True)
class _StandbyEngine:
    """즉시 재사용할 수 있도록 초기화된 대기 Lua 엔진 항목."""

    engine: Engine
    install: _TreeInstall
    pooled_at: float


@dataclass(frozen=True)
class _EncodedBlob:
    """워커 스레드에서 사전 직렬화·압축된 JSON 응답 캐시 항목."""

    etag: str
    raw: bytes
    gzipped: bytes


def _encode_blob(payload: Any) -> _EncodedBlob:
    raw = json.dumps(
        _clean_json(payload), ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    etag = sha256(raw).hexdigest()
    gzipped = gzip.compress(raw, compresslevel=5, mtime=0)
    return _EncodedBlob(etag=etag, raw=raw, gzipped=gzipped)


def _clean_json(value: Any) -> Any:
    """JSON 직렬화 시 inf/nan을 안전 문자열로 변환한다."""
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return value
    if isinstance(value, dict):
        return {str(k): _clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_json(v) for v in value]
    return value


def _cached_summary(summary: dict[str, Any], stats: dict[str, Any]) -> dict[str, Any]:
    """Keep only the share card's numeric outputs alongside the build metadata."""
    return {
        **summary,
        "shareStats": {
            key: value
            for key in _SHARE_STATS
            if isinstance(value := stats.get(key), (int, float))
            and math.isfinite(value)
        },
    }


def _read_summary(engine: Engine) -> dict[str, Any]:
    return _cached_summary(engine.summary(), engine.evaluate(_SHARE_STATS)["stats"])


def _normalize_saved_xml(game: GameId, xml: str) -> str:
    if game != "poe2":
        return xml
    try:
        return normalize_poe2_xml(xml)
    except ValueError as exc:
        raise EngineError("저장된 PoE 2 빌드 XML을 복원할 수 없습니다") from exc


def _comparison_item(item: dict[str, Any], raw: str) -> dict[str, Any]:
    """Keep the original comparison keys alongside the equipment tooltip fields."""
    return {
        **item,
        "name": item.get("title") or item["name"],
        "base": item["baseName"],
        "rawText": raw,
        "mods": [*item["implicits"], *item["explicits"]],
        "imageUrl": item["iconUrl"],
    }


def _item_stats(stats: dict[str, Any]) -> dict[str, float]:
    values = {}
    for key, native in _ITEM_STATS.items():
        # PoB omits CombinedDPS when the selected skill has no damage output.
        value = stats.get(native, 0 if key == "dps" else None)
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise EngineError(f"PoB에서 {native} 수치를 비교할 수 없습니다")
        values[key] = value
    return values


def _resist_gap(stats: dict[str, Any]) -> dict[str, dict[str, float | None]]:
    def metric(native: str) -> float | None:
        value = stats.get(native)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return None
        return value if math.isfinite(value) else None

    return {
        element.lower(): {
            "missing": metric(f"Missing{element}Resist"),
            "overCap": metric(f"{element}ResistOverCap"),
        }
        for element in _RESIST_ELEMENTS
    }


def _item_delta(
    before: dict[str, float], after: dict[str, float]
) -> dict[str, float | None]:
    delta: dict[str, float | None] = {k: after[k] - v for k, v in before.items()}
    for key in ("dps", "ehp"):
        base = before[key]
        delta[key + "Pct"] = 100 * (after[key] - base) / abs(base) if base else None
    return delta


def _needs_equipped_item(preview: dict[str, Any]) -> bool:
    # A stat override cannot report emptied dependent slots or rebuild granted skills.
    return preview["hasDependentItems"] or any(
        entry
        and (
            entry.get("grantedSkills")
            or entry.get("changesPassiveTree")
            or entry.get("physicalJewel")
            or entry.get("grantedNodeIds")
            or entry.get("anoints")
            or entry.get("flaskApplicationRules")
        )
        for entry in (preview["item"], preview["currentItem"])
    )


def _item_identity(item: dict[str, Any]) -> dict[str, str]:
    return {
        "name": item.get("title") or item["name"],
        "base": item["baseName"],
        "rarity": item["rarity"],
    }


def _slot_result(
    preview: dict[str, Any],
    base: dict[str, Any],
    measured: dict[str, Any],
    changed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    before, after = _item_stats(base), _item_stats(measured)
    current = preview["currentItem"]
    return {
        "slot": preview["slot"],
        "ok": True,
        "errorCode": None,
        "errorMessage": None,
        "before": before,
        "after": after,
        "delta": _item_delta(before, after),
        "resistGap": {"before": _resist_gap(base), "after": _resist_gap(measured)},
        "displaced": changed["displaced"] if changed else [],
        "item": _item_identity((changed or preview)["item"]),
        "currentItem": _item_identity(current) if current else None,
    }


def _slot_error(slot: str, code: str) -> dict[str, Any]:
    # Native parser errors may quote clipboard text.
    message = {
        "invalid_slot": "이 아이템을 장착할 수 있는 활성 슬롯이 아닙니다.",
        "invalid_item": "아이템 정보를 해석할 수 없습니다.",
    }[code]
    return {
        "slot": slot,
        "ok": False,
        "errorCode": code,
        "errorMessage": message,
        "before": None,
        "after": None,
        "delta": None,
        "resistGap": None,
        "displaced": [],
        "item": None,
        "currentItem": None,
    }


def has_poe2_checkout() -> bool:
    """로컬에 PoB2 헤드리스 체크아웃이 준비되어 있는지 확인한다."""
    return (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()


_TreeStamp = tuple[str | None, ...]
_TREE_CHANGED = "패시브 트리 파일이 변경됐습니다. 다시 요청하세요."


def _legacy_file_stamp(stat: os.stat_result) -> LegacyFileStamp:
    return stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino


@lru_cache(maxsize=64)
def _tree_file_digest(path: Path, stamp: LegacyFileStamp, device: int) -> str:
    try:
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            digest = file_digest(stream, "sha256").hexdigest()
        current = path.stat()
    except FileNotFoundError as exc:
        raise EngineError(_TREE_CHANGED) from exc
    if (
        _legacy_file_stamp(current) != stamp
        or current.st_dev != device
        or not os.path.samestat(opened, current)
    ):
        raise EngineError(_TREE_CHANGED)
    return digest


def _observe_tree_file(path: Path) -> tuple[str | None, LegacyFileStamp | None]:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None, None
    stamp = _legacy_file_stamp(stat)
    return _tree_file_digest(path, stamp, stat.st_dev), stamp


@dataclass(frozen=True)
class _TreeObservation:
    content: _TreeStamp
    legacy: tuple[LegacyFileStamp | None, ...]

    def matches(self, saved: TreeStamp) -> bool:
        return saved == self.content or saved == self.legacy


def _observe_tree(game: GameId, tree_version: str) -> _TreeObservation:
    """Identify the installed version table and files a native tree depends on."""
    src = resolve_repo_root(game=game) / "src"
    tree_dir = src / "TreeData" / tree_version
    paths = (
        src / "GameVersions.lua",
        *(tree_dir / name for name in ("tree.lua", "tree.json", "sprites.lua")),
    )
    files = tuple(map(_observe_tree_file, paths))
    return _TreeObservation(
        tuple(digest for digest, _ in files), tuple(stamp for _, stamp in files)
    )


def _tree_data_stamp(game: GameId, tree_version: str) -> _TreeStamp:
    return _observe_tree(game, tree_version).content


def _game_versions_stamp(game: GameId) -> str | None:
    return _observe_tree_file(
        resolve_repo_root(game=game) / "src" / "GameVersions.lua"
    )[0]


def _initial_tree_stamp(
    game: GameId, tree_version: str, versions_before_boot: str | None
) -> _TreeStamp:
    stamp = _tree_data_stamp(game, tree_version)
    if stamp[0] != versions_before_boot:
        raise EngineError(_TREE_CHANGED)
    return stamp


_TreeInstall = dict[Path, LegacyFileStamp]


def _installed_tree_files(game: GameId) -> _TreeInstall:
    """A worker can retain any loaded tree, including an inactive or earlier build's preset."""
    src = resolve_repo_root(game=game) / "src"
    trees = src / "TreeData"
    files = [src / "GameVersions.lua"]
    for name in ("tree.lua", "tree.json", "sprites.lua"):
        files.extend(trees.glob(f"*/{name}"))
    return {p: _legacy_file_stamp(p.stat()) for p in files if p.is_file()}


@dataclass
class WebSession:
    """웹 브라우저 탭에서 편집 중인 단일 PoB 세션.

    메모리·워커 상한에 도달하면 `xml` 스냅샷만 보존하고 `engine`을 반납(패시베이션)하며,
    재접근 시 투명하게 엔진을 다시 기동해 사용자 편집 상태를 유지한다.
    """

    session_id: str
    name: str
    game: GameId
    xml: str
    saved_tree_stamp: TreeStamp
    engine: Engine | None = None
    summary_cache: dict[str, Any] = field(default_factory=dict)
    engine_tree_stamp: _TreeStamp | None = None
    engine_install: _TreeInstall | None = None
    preset_tree_stamps: dict[str, _TreeStamp] = field(default_factory=dict)
    saved_engine_revision: int | None = None
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    engine_use_depth: int = field(default=0, init=False, repr=False)
    history: SessionHistory = field(default_factory=SessionHistory)
    verify_saved_stamp: bool = False
    has_uncommitted_snapshot: bool = False
    closed: bool = False
    owner_hash: str | None = None
    owner_user_id: str | None = None
    last_native_xml: tuple[int, int, str] | None = field(
        default=None, init=False, repr=False
    )
    _refresh_checkpoint: Callable[[WebSession], str] | None = field(
        default=None, init=False, repr=False
    )

    def is_owned_by(
        self,
        requester_hash: str | None,
        requester_user_id: str | None = None,
    ) -> bool:
        """계정 소유 빌드면 로그인 계정을, 게스트 빌드면 브라우저 쿠키 해시를 상수 시간으로 대조한다."""
        if self.owner_user_id is not None:
            if not requester_user_id:
                return False
            return hmac.compare_digest(self.owner_user_id, requester_user_id)
        if not self.owner_hash or not requester_hash:
            return False
        return hmac.compare_digest(self.owner_hash, requester_hash)

    def checkpoint(self) -> BuildSnapshot:
        with self.lock:
            if self.closed:
                raise KeyError(f"세션을 찾을 수 없습니다: {self.session_id}")
            if self._refresh_checkpoint is not None:
                self.xml = self._refresh_checkpoint(self)
                self._refresh_checkpoint = None
            return BuildSnapshot(
                self.xml,
                self.name,
                self.summary_cache["treeVersion"],
                self.saved_tree_stamp,
            )


@dataclass(frozen=True)
class _ItemSnapshot:
    """The original build to reload for each replacement that needs a real equip."""

    game: GameId
    xml: str
    name: str
    stamp: _TreeStamp | None

    @classmethod
    def capture(cls, session: WebSession, engine: Engine) -> _ItemSnapshot:
        return cls(
            session.game, engine.save_xml(), session.name, session.engine_tree_stamp
        )

    def restore(self, engine: Engine) -> None:
        loaded = engine.load_xml(self.xml, self.name)
        if _tree_data_stamp(self.game, loaded["treeVersion"]) != self.stamp:
            raise HistoryConflict("tree_data_changed", _TREE_CHANGED)


class _NewBuild(TypedDict):
    game: GameId
    class_name: str
    ascendancy: str
    level: int
    main_skill: NotRequired[dict[str, Any] | None]
    other_skills: NotRequired[list[dict[str, Any]] | None]
    bloodline: NotRequired[str | None]
    name: NotRequired[str]
    owner_hash: NotRequired[str | None]
    owner_user_id: NotRequired[str | None]


class WebSessionManager:
    """워커 예산(`WorkerBudget`)을 존중하며 PoB 세션을 XML 패시베이션 LRU로 관리한다."""

    def __init__(
        self,
        *,
        max_sessions: int = 3,
        engine_factory: Callable[[GameId], Engine] | None = None,
        item_assets: ItemAssets | None = None,
        session_store: SessionStore | None = None,
        db_store: DbStore | None = None,
        idle_ttl: float = DEFAULT_SESSION_IDLE_TTL,
        admission_timeout: float = 5.0,
        reclaim_idle_workers: Callable[[int], None] | None = None,
    ) -> None:
        if not math.isfinite(idle_ttl) or idle_ttl < 0:
            raise ValueError("idle_ttl must be finite and nonnegative")
        if not math.isfinite(admission_timeout) or admission_timeout <= 0:
            raise ValueError("admission_timeout must be finite and positive")
        self._admission_timeout = admission_timeout
        private_limit = os.environ.get("POB_WORKER_MAX_PRIVATE_MB", "700")
        if (
            not private_limit.isascii()
            or not private_limit.isdecimal()
            or int(private_limit) < 1
        ):
            raise ValueError(
                "POB_WORKER_MAX_PRIVATE_MB must be a positive integer in MiB"
            )
        self._max_private_bytes = int(private_limit) * _MIB
        self._max_sessions = max(1, max_sessions)
        standby_env = os.environ.get("POB_WARM_STANDBY_PER_GAME")
        if standby_env is None:
            # 4워커 이상 운영/다중 세션 구성에서만 게임별 1개 대기 풀을 자동 활성화해 소형 테스트 계약을 보존한다.
            self._standby_per_game = 1 if self._max_sessions >= 4 else 0
        else:
            if not standby_env.isascii() or not standby_env.isdecimal():
                raise ValueError(
                    "POB_WARM_STANDBY_PER_GAME must be a nonnegative integer"
                )
            self._standby_per_game = min(
                int(standby_env), max(0, self._max_sessions - 1)
            )
        self._engine_factory: Callable[[GameId], Engine] = (
            engine_factory
            if engine_factory is not None
            else lambda game: Engine(game=game, workers=1)
        )
        self._reclaim_idle_workers = reclaim_idle_workers
        self._item_assets = item_assets if item_assets is not None else ItemAssets()
        self._store = session_store
        self._db_store = db_store
        # Preserve identity while a request holds a cold session. Only live workers
        # and snapshots without a durable copy need to stay strongly referenced.
        self._sessions: WeakValueDictionary[str, WebSession] = WeakValueDictionary()
        self._resident_sessions: OrderedDict[str, WebSession] = OrderedDict()
        self._standby_engines: dict[GameId, list[_StandbyEngine]] = {
            "poe1": [],
            "poe2": [],
        }
        self._lock = threading.RLock()
        self._engine_changes = threading.Condition(self._lock)
        self._engine_epoch = 0
        self._opening_engines = 0
        self._idle_ttl = idle_ttl
        self._stop_reaper = threading.Event()
        self._reaper: threading.Thread | None = None
        self._layout_cache: dict[
            tuple[GameId, str], tuple[_TreeStamp, dict[str, Any]]
        ] = {}
        self._base_layout_cache: dict[
            GameId, tuple[str, _TreeStamp, dict[str, Any]]
        ] = {}
        self._catalogue_cache: dict[GameId, tuple[_TreeStamp, dict[str, Any]]] = {}
        self._catalogue_locks = {"poe1": threading.RLock(), "poe2": threading.RLock()}
        # 대용량 공개 JSON(카탈로그·정적 트리)과 읽기 전용 세션 상태의 사전 직렬화·gzip 캐시
        self._blob_cache: dict[
            tuple[str, str, str], tuple[_TreeStamp, _EncodedBlob]
        ] = {}
        self._state_blob_cache: OrderedDict[
            tuple[str, int, TreeStamp, str], _EncodedBlob
        ] = OrderedDict()

    def _effective_live_cap(self, *, reserve: int = 0) -> int:
        """예약 워커 수를 제외한 동시 활성 세션 엔진 상한을 계산한다."""
        budget_cap = max(0, worker_limit() - reserve)
        return min(self._max_sessions, budget_cap)

    def runtime_counts(self) -> dict[str, int | float]:
        with self._lock:
            live = [s for s in self._resident_sessions.values() if s.engine is not None]
            busy = sum(s.engine_use_depth > 0 for s in live)
            standby = sum(len(q) for q in self._standby_engines.values())
        workers = worker_status()
        return {
            "liveEngines": len(live),
            "standbyEngines": standby,
            "maxLiveEngines": self._effective_live_cap(),
            "busyEngines": busy,
            "sessionIdleTtlSec": self._idle_ttl,
            "workersActive": workers["active"],
            "workersLimit": workers["primaryLimit"],
            "workersWaiting": workers["waiting"],
            "persistedSessions": self._store.count() if self._store is not None else 0,
        }

    def _standby_count_locked(self) -> int:
        return sum(len(q) for q in self._standby_engines.values())

    def _pop_standby(self, game: GameId, install: _TreeInstall) -> Engine | None:
        """트리 스탬프·메모리가 정상인 동일 게임 대기 엔진을 꺼낸다."""
        while True:
            with self._lock:
                queue = self._standby_engines[game]
                if not queue:
                    return None
                entry = queue.pop()
            eng = entry.engine
            if eng.closed or entry.install != install:
                eng.close()
                self._worker_changed()
                continue
            dirty = eng.private_dirty_bytes()
            if dirty is not None and dirty > self._max_private_bytes:
                _LOG.info(
                    "Discarding standby %s worker with %.1f MiB private dirty",
                    game,
                    dirty / _MIB,
                )
                eng.close()
                self._worker_changed()
                continue
            self._worker_changed()
            return eng

    def _evict_one_standby(self, *, prefer_other_than: GameId | None = None) -> bool:
        """외부 워커 또는 타 게임 기동을 위해 대기 엔진 1개를 즉시 반납한다."""
        order: list[GameId] = ["poe1", "poe2"]
        if prefer_other_than is not None:
            order.sort(key=lambda g: g == prefer_other_than)
        evicted: _StandbyEngine | None = None
        with self._lock:
            for g in order:
                if self._standby_engines[g]:
                    evicted = self._standby_engines[g].pop(0)
                    break
        if evicted is None:
            return False
        evicted.engine.close()
        self._worker_changed()
        return True

    def _recycle_or_close_engine(
        self,
        game: GameId,
        engine: Engine,
        install: _TreeInstall | None,
        *,
        allow_standby: bool = True,
    ) -> None:
        """건강한 유휴 엔진을 초기화해 대기 풀에 보관하거나 상한 초과 시 종료한다."""
        if (
            not allow_standby
            or self._standby_per_game <= 0
            or self._stop_reaper.is_set()
            or engine.closed
            or install is None
        ):
            engine.close()
            self._worker_changed()
            return
        with self._lock:
            live = sum(s.engine is not None for s in self._resident_sessions.values())
            standby = self._standby_count_locked()
            has_room = (
                len(self._standby_engines[game]) < self._standby_per_game
                and live + standby + self._opening_engines < self._effective_live_cap()
            )
        if not has_room:
            engine.close()
            self._worker_changed()
            return
        dirty = engine.private_dirty_bytes()
        if (
            dirty is not None and dirty > self._max_private_bytes
        ) or install != _installed_tree_files(game):
            engine.close()
            self._worker_changed()
            return
        try:
            engine.disable_diagnostic_tail()
            # 빈 빌드로 리셋해 Lua GC를 수행하고 이전 세션 데이터를 완전히 지운다.
            engine.new_build("standby")
        except (EngineError, OSError):
            engine.close()
            self._worker_changed()
            return
        with self._lock:
            live = sum(s.engine is not None for s in self._resident_sessions.values())
            standby = self._standby_count_locked()
            if (
                not self._stop_reaper.is_set()
                and not engine.closed
                and len(self._standby_engines[game]) < self._standby_per_game
                and live + standby + self._opening_engines < self._effective_live_cap()
            ):
                self._standby_engines[game].append(
                    _StandbyEngine(
                        engine=engine, install=install, pooled_at=time.time()
                    )
                )
                self._worker_changed()
                return
        engine.close()
        self._worker_changed()

    def _start_reaper_locked(self) -> None:
        if self._idle_ttl and self._reaper is None:
            self._reaper = threading.Thread(
                target=self._reap_idle, name="pob-web-session-idle", daemon=True
            )
            self._reaper.start()

    def _reap_idle(self) -> None:
        interval = max(0.05, min(30.0, self._idle_ttl / 2))
        while not self._stop_reaper.wait(interval):
            self._passivate_idle()

    def _passivate_idle(self) -> None:
        cutoff = time.time() - self._idle_ttl
        with self._lock:
            candidates = [
                s
                for s in self._resident_sessions.values()
                if s.engine is not None
                and not s.engine_use_depth
                and s.updated_at <= cutoff
            ]
        # A request can refresh a candidate between the registry scan and its lock.
        for session in candidates:
            if self._stop_reaper.is_set():
                return
            if not session.lock.acquire(blocking=False):
                continue
            try:
                if not session.closed and session.updated_at <= cutoff:
                    self._passivate_locked(session, allow_standby=True)
            except (EngineError, OSError) as exc:
                # A failed snapshot must leave the live build available for a retry.
                _LOG.warning(
                    "Idle %s session passivation failed (%s)",
                    session.game,
                    type(exc).__name__,
                )
            finally:
                session.lock.release()

    def _worker_changed(self) -> None:
        with self._engine_changes:
            self._engine_epoch += 1
            self._engine_changes.notify_all()

    @staticmethod
    def _admission_remaining(deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise EngineStartupError("interactive worker slots are in use")
        return remaining

    def _passivate_one_lru(
        self,
        *,
        deadline: float,
        exclude_sid: str | None = None,
        reuse_game: GameId | None = None,
        install: _TreeInstall | None = None,
    ) -> tuple[bool, Engine | None]:
        """Detach one idle worker, preferring the oldest eligible worker of the requested game."""
        while True:
            self._admission_remaining(deadline)
            with self._lock:
                epoch = self._engine_epoch
                candidates = [
                    s
                    for sid, s in self._resident_sessions.items()
                    if sid != exclude_sid and s.engine is not None
                ]
            if reuse_game is not None:
                candidates.sort(key=lambda s: s.game != reuse_game)
            blocked = metadata_lock = False
            for cand in candidates:
                if not cand.lock.acquire(blocking=False):
                    blocked = True
                    metadata_lock |= not cand.engine_use_depth
                    continue
                try:
                    if cand.closed or cand.engine is None or cand.engine_use_depth:
                        # A reentrant holder cannot donate its own in-use worker.
                        continue
                    reuse = (
                        reuse_game == cand.game
                        and install == cand.engine_install
                        and not cand.engine.closed
                        and cand.engine_tree_stamp
                        == _tree_data_stamp(
                            cand.game, str(cand.summary_cache["treeVersion"])
                        )
                    )
                    if reuse:
                        dirty = cand.engine.private_dirty_bytes()
                        if dirty is not None and dirty > self._max_private_bytes:
                            _LOG.info(
                                "Replacing idle %s worker with %.1f MiB private dirty",
                                cand.game,
                                dirty / _MIB,
                            )
                            reuse = False
                    self._admission_remaining(deadline)
                    return True, self._passivate_locked(cand, reuse=reuse)
                finally:
                    cand.lock.release()
            if not blocked:
                return False, None
            # An external engine can return a slot while all of our donors are busy.
            # Its budget does not signal this manager's condition.
            with self._lock:
                can_grow = reuse_game is not None and (
                    sum(s.engine is not None for s in self._resident_sessions.values())
                    + self._opening_engines
                    <= self._effective_live_cap()
                )
            if can_grow:
                budget = worker_status()
                if budget["active"] < budget["primaryLimit"]:
                    return False, None
            with self._engine_changes:
                remaining = self._admission_remaining(deadline)
                # Metadata readers also take session.lock without checking out an engine.
                self._engine_changes.wait_for(
                    lambda: self._engine_epoch != epoch,
                    timeout=min(remaining, 0.1)
                    if metadata_lock or can_grow
                    else remaining,
                )

    def _passivate_locked(
        self,
        session: WebSession,
        *,
        reuse: bool = False,
        allow_standby: bool = False,
    ) -> Engine | None:
        """Snapshot the outgoing build before closing or transferring its worker."""
        eng = session.engine
        if eng is None:
            return None
        if eng.revision != session.saved_engine_revision:
            xml = eng.save_xml()
            summary = _read_summary(eng)
            session.xml, session.summary_cache = xml, summary
            session.has_uncommitted_snapshot = True
        return self._release_engine(session, reuse=reuse, allow_standby=allow_standby)

    def _release_engine(
        self,
        session: WebSession,
        *,
        reuse: bool = False,
        allow_standby: bool = False,
    ) -> Engine | None:
        """Detach a worker and release any snapshot already in SQLite."""
        engine = session.engine
        install = session.engine_install
        session.engine = None
        session.engine_tree_stamp = None
        session.engine_install = None
        session.last_native_xml = None
        session.preset_tree_stamps.clear()
        if self._store is not None and not session.has_uncommitted_snapshot:
            with self._lock:
                self._resident_sessions.pop(session.session_id, None)
        if engine is not None:
            if reuse:
                engine.disable_diagnostic_tail()
                self._worker_changed()
                return engine
            self._recycle_or_close_engine(
                session.game, engine, install, allow_standby=allow_standby
            )
        return None

    def release_worker_slot(
        self, *, reserve: int = 1, exclude_sid: str | None = None
    ) -> None:
        """신규 엔진 기동 전 활성 세션 엔진 수를 줄여 WorkerBudget 대기를 방지한다."""
        deadline = time.monotonic() + self._admission_timeout
        if self._reclaim_idle_workers is not None:
            self._reclaim_idle_workers(reserve)
        cap = self._effective_live_cap(reserve=reserve)
        while True:
            with self._lock:
                live_count = (
                    sum(
                        1
                        for sid, s in self._resident_sessions.items()
                        if sid != exclude_sid and s.engine is not None
                    )
                    + self._standby_count_locked()
                )
            budget = worker_status()
            free = budget["primaryLimit"] - budget["active"]
            if live_count <= cap and free >= reserve:
                return
            # 활성 세션을 내리기 전에 대기 풀 엔진을 먼저 반납해 불필요한 패시베이션을 피한다.
            if self._evict_one_standby():
                continue
            released, _ = self._passivate_one_lru(
                deadline=deadline, exclude_sid=exclude_sid
            )
            if not released:
                return

    @contextmanager
    def _acquire_engine(
        self,
        game: GameId,
        *,
        exclude_sid: str | None = None,
        wait_for_worker: bool = True,
    ) -> Iterator[tuple[Engine, _TreeInstall]]:
        """Keep an opening visible until its caller has reset and published the worker."""
        deadline = time.monotonic() + self._admission_timeout
        if wait_for_worker and self._reclaim_idle_workers is not None:
            self._reclaim_idle_workers(1)
        install = _installed_tree_files(game)
        # 동일 게임 대기 풀에 예열된 엔진이 있으면 프로세스 기동(약 2.8초) 없이 즉시 꺼낸다.
        standby_engine = self._pop_standby(game, install)
        if standby_engine is not None:
            try:
                yield standby_engine, install
            except BaseException:
                standby_engine.close()
                self._worker_changed()
                raise
            return
        while True:
            with self._engine_changes:
                remaining = self._admission_remaining(deadline)
                live = sum(
                    s.engine is not None for s in self._resident_sessions.values()
                )
                standby_total = self._standby_count_locked()
                pending = self._opening_engines
                budget = worker_status()
                free = budget["primaryLimit"] - budget["active"]
                can_start = (
                    live + standby_total + pending < self._effective_live_cap()
                    and free > pending
                )
                if not can_start and standby_total > 0 and not pending:
                    # 다른 게임 대기 엔진이 슬롯을 점유 중이면 활성 세션보다 먼저 반납한다.
                    pass
                elif not wait_for_worker and (not can_start or budget["waiting"]):
                    raise EngineStartupError("interactive worker slots are in use")
                if not can_start and pending:
                    # Only one opener selects a donor at a time. This also serializes
                    # oversized-worker replacements through cold startup and publication.
                    self._engine_changes.wait(timeout=remaining)
                    continue
                self._opening_engines += 1
            try:
                engine = None
                if not can_start and self._evict_one_standby(prefer_other_than=game):
                    # 대기 엔진을 반납해 슬롯을 확보했으므로 바로 새 엔진 기동으로 진행한다.
                    pass
                elif not can_start and live:
                    _, engine = self._passivate_one_lru(
                        deadline=deadline,
                        exclude_sid=exclude_sid,
                        reuse_game=game,
                        install=install,
                    )
                if engine is None:
                    with Engine.worker_admission(deadline, wait=wait_for_worker):
                        engine = self._engine_factory(game)
                try:
                    yield engine, install
                except BaseException:
                    engine.close()
                    raise
                return
            finally:
                with self._engine_changes:
                    self._opening_engines -= 1
                    self._worker_changed()

    @contextmanager
    def _engine_use_lock(self, session: WebSession) -> Iterator[None]:
        session.lock.acquire()
        try:
            yield
        finally:
            returned = not session.engine_use_depth
            session.lock.release()
            if returned:
                self._worker_changed()

    @contextmanager
    def use_engine(
        self,
        session: WebSession,
        *,
        wait_for_worker: bool = True,
        expected_revision: int | None = None,
        revalidate: Callable[[], None] | None = None,
    ) -> Iterator[Engine]:
        """세션 락을 보유한 채 활성 엔진을 보장하고 반환한다(패시베이션 시 자동 복원)."""
        with self._engine_use_lock(session):
            if session.closed:
                raise KeyError(f"세션을 찾을 수 없습니다: {session.session_id}")
            if revalidate:
                revalidate()
            if expected_revision is not None:
                if type(expected_revision) is not int or expected_revision < 0:
                    raise ValueError("expectedRevision은 0 이상의 정수여야 합니다")
                if expected_revision != session.history.revision:
                    raise HistoryConflict(
                        "stale_revision",
                        "다른 편집이 먼저 적용됐습니다. 최신 빌드를 다시 불러오세요",
                    )
            if session.engine is None:
                version = str(session.summary_cache["treeVersion"])
                observed = _observe_tree(session.game, version)
                stamp_matched = observed.matches(session.saved_tree_stamp)
                with self._acquire_engine(
                    session.game,
                    exclude_sid=session.session_id,
                    wait_for_worker=wait_for_worker,
                ) as (engine, install):
                    if revalidate:
                        revalidate()
                    try:
                        summary = engine.load_xml(session.xml, session.name)
                    except EngineCommandError as exc:
                        if not stamp_matched:
                            raise HistoryConflict(
                                "tree_data_changed",
                                "저장된 빌드와 설치된 패시브 트리 데이터가 다릅니다",
                            ) from exc
                        raise
                    if summary["treeVersion"] != version:
                        if not stamp_matched:
                            raise HistoryConflict(
                                "tree_data_changed",
                                "저장된 빌드와 설치된 패시브 트리 데이터가 다릅니다",
                            )
                        raise EngineError(
                            f"세션의 패시브 트리 버전 {version}을(를) 다시 열지 못했습니다"
                        )
                    if _tree_data_stamp(
                        session.game, version
                    ) != observed.content or install != _installed_tree_files(
                        session.game
                    ):
                        raise EngineError(_TREE_CHANGED)
                    session.engine = engine
                    session.engine_install = install
                    session.engine_tree_stamp = observed.content
                    session.saved_engine_revision = engine.revision
                    session.verify_saved_stamp = False
                    with self._lock:
                        self._resident_sessions[session.session_id] = session
            with self._lock:
                self._resident_sessions[session.session_id] = session
                self._resident_sessions.move_to_end(session.session_id)
                self._start_reaper_locked()
                session.engine_use_depth += 1
                session.updated_at = time.time()
            try:
                yield session.engine
            finally:
                with self._lock:
                    session.engine_use_depth -= 1
                    session.updated_at = time.time()

    def create_from_xml(
        self,
        xml_text: str,
        *,
        game: GameId,
        name: str = "Imported Build",
        owner_hash: str | None = None,
        owner_user_id: str | None = None,
    ) -> WebSession:
        """디코딩된 XML로 새 웹 PoB 세션을 열고 즉시 로드한다."""
        with self._opening_xml(
            xml_text,
            game,
            name,
            owner_hash=owner_hash,
            owner_user_id=owner_user_id,
        ) as (
            session,
            _,
        ):
            return session

    def create_state_from_xml(
        self,
        xml_text: str,
        *,
        game: GameId,
        name: str = "Imported Build",
        owner_hash: str | None = None,
        owner_user_id: str | None = None,
    ) -> dict[str, Any]:
        return self._initial_state(
            self._opening_xml(
                xml_text,
                game,
                name,
                owner_hash=owner_hash,
                owner_user_id=owner_user_id,
            )
        )

    def create_state_from_poe2_build(
        self,
        build_data: dict[str, Any],
        *,
        name: str = "Imported Build",
        owner_hash: str | None = None,
        owner_user_id: str | None = None,
    ) -> dict[str, Any]:
        """PoE 2 인게임 `.build` JSON을 복원해 새 웹 PoB2 세션을 생성한다."""
        report_box: dict[str, Any] = {}

        def load(engine: Engine) -> None:
            res = engine.import_poe2_build(build_data, name=name)
            if isinstance(res.get("importReport"), dict):
                report_box.update(res["importReport"])

        state = self._initial_state(
            self._creating_session(
                "poe2",
                name,
                load,
                owner_hash=owner_hash,
                owner_user_id=owner_user_id,
            )
        )
        if report_box:
            state["importNotice"] = {"kind": "poe2_build_planner", **report_box}
        return state

    def export_poe2_build(
        self,
        session: WebSession,
        *,
        lang: str | None = None,
        revalidate: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """활성 PoE 2 세션을 인게임 Build Planner(`.build` JSON)로 내보낸다."""
        if session.game != "poe2":
            raise ValueError(
                "PoE 2 Build Planner (.build) 내보내기는 PoE 2 빌드에서만 지원됩니다"
            )
        with self.use_engine(session, revalidate=revalidate) as engine:
            return engine.export_poe2_build(name=session.name, lang=lang)

    def fork_session_state(
        self,
        source: WebSession,
        *,
        owner_hash: str | None = None,
        owner_user_id: str | None = None,
    ) -> dict[str, Any]:
        """원본 세션의 현재 스냅샷 XML로 요청자 소유의 독립 복사본 세션을 생성한다."""
        build = source.checkpoint()
        return self.create_state_from_xml(
            build.xml,
            game=source.game,
            name=build.name,
            owner_hash=owner_hash,
            owner_user_id=owner_user_id,
        )

    def _opening_xml(
        self,
        xml_text: str,
        game: GameId,
        name: str,
        *,
        owner_hash: str | None = None,
        owner_user_id: str | None = None,
    ) -> AbstractContextManager[tuple[WebSession, Engine]]:
        return self._creating_session(
            game,
            name,
            lambda engine: engine.load_xml(xml_text, name),
            owner_hash=owner_hash,
            owner_user_id=owner_user_id,
        )

    @contextmanager
    def _creating_session(
        self,
        game: GameId,
        name: str,
        load: Callable[[Engine], object],
        *,
        owner_hash: str | None = None,
        owner_user_id: str | None = None,
    ) -> Iterator[tuple[WebSession, Engine]]:
        versions_stamp = _game_versions_stamp(game)
        with self._acquire_engine(game) as (engine, install):
            load(engine)
            saved_xml = engine.save_xml()
            summary = _read_summary(engine)
            stamp = _initial_tree_stamp(
                game, str(summary["treeVersion"]), versions_stamp
            )
            if install != _installed_tree_files(game):
                raise EngineError(_TREE_CHANGED)
            session = WebSession(
                session_id=uuid4().hex,
                name=name,
                game=game,
                xml=saved_xml,
                saved_tree_stamp=stamp,
                engine=engine,
                summary_cache=summary,
                engine_tree_stamp=stamp,
                engine_install=install,
                owner_hash=owner_hash,
                owner_user_id=owner_user_id,
            )
            # The initial HTTP state uses this same admission before the insert or eviction.
            yield session, engine
            evicted = self._register(session)
        # An evicted request can itself be waiting for the engine just published.
        for old in evicted:
            with old.lock:
                self._discard(old)

    @contextmanager
    def ephemeral_session(
        self,
        game: GameId,
        load: Callable[[Engine], object],
        *,
        name: str = "Guide Capture",
        preset: dict[str, Any] | None = None,
    ) -> Iterator[tuple[WebSession, Engine, list[str]]]:
        """저장소·사용자 빌드 한도를 건드리지 않는 임시 엔진 세션을 열어 캡처 후 즉시 반납한다."""
        versions_stamp = _game_versions_stamp(game)
        with self._acquire_engine(game) as (engine, install):
            load(engine)
            displaced: list[str] = []
            if preset is not None:
                changed = engine.select_preset(**preset)
                displaced = [str(slot) for slot in changed["displaced"]]
            saved_xml = engine.save_xml()
            summary = _read_summary(engine)
            stamp = _initial_tree_stamp(
                game, str(summary["treeVersion"]), versions_stamp
            )
            if install != _installed_tree_files(game):
                raise EngineError(_TREE_CHANGED)
            session = WebSession(
                session_id=f"ephemeral-{uuid4().hex}",
                name=name,
                game=game,
                xml=saved_xml,
                saved_tree_stamp=stamp,
                engine=engine,
                summary_cache=summary,
                engine_tree_stamp=stamp,
                engine_install=install,
            )
            failed = False
            try:
                yield session, engine, displaced
            except BaseException:
                failed = True
                raise
            finally:
                session.closed = True
                session.engine = None
                # 예외 경로는 _acquire_engine이 engine.close()를 수행하므로 정상 종료 시에만 반납한다.
                if not failed:
                    engine.close()
                    self._worker_changed()

    def create_new(self, **seed: Unpack[_NewBuild]) -> WebSession:
        with self._opening_new(**seed) as (session, _):
            return session

    def create_new_state(self, **seed: Unpack[_NewBuild]) -> dict[str, Any]:
        return self._initial_state(self._opening_new(**seed))

    def _opening_new(
        self,
        *,
        game: GameId,
        class_name: str,
        ascendancy: str,
        level: int,
        main_skill: dict[str, Any] | None = None,
        other_skills: list[dict[str, Any]] | None = None,
        bloodline: str | None = None,
        name: str = "New Build",
        owner_hash: str | None = None,
        owner_user_id: str | None = None,
    ) -> AbstractContextManager[tuple[WebSession, Engine]]:
        """빈 캐릭터 시드로 새 웹 PoB 세션을 생성한다."""

        def load(engine: Engine) -> None:
            engine.new_build(name)
            engine.set_class(class_name, ascendancy, bloodline)
            engine.set_level(level)
            if game == "poe2":
                # PoE 2 빈 빌드는 1~5장 고정 보상(기본 활성)에 더해 엔드게임 원정 은혜 3종도 기본 활성화한다.
                engine.set_config(
                    {
                        "questPoe2VoranasBoon": True,
                        "questPoe2UhtredsBoon": True,
                        "questPoe2MedvedsBoon": True,
                    }
                )
            groups = [
                *([] if main_skill is None else [main_skill]),
                *(other_skills or []),
            ]
            if groups:
                engine.set_skills(groups)

        return self._creating_session(
            game,
            name,
            load,
            owner_hash=owner_hash,
            owner_user_id=owner_user_id,
        )

    def _persist(
        self,
        session: WebSession,
        build: BuildSnapshot,
        history: SessionHistory,
        summary: dict[str, Any],
        updated_at: float,
        expected_revision: int | None,
    ) -> tuple[str, ...]:
        if self._store is None:
            return ()
        record: dict[str, Any] = {
            "sessionId": session.session_id,
            "game": session.game,
            "name": build.name,
            "xml": build.xml,
            "treeStamp": build.stamp,
            "summary": summary,
            "revision": history.revision,
            "history": history.record(),
            "createdAt": session.created_at,
            "updatedAt": updated_at,
        }
        if session.owner_hash is not None:
            record["ownerHash"] = session.owner_hash
        if session.owner_user_id is not None:
            record["ownerUserId"] = session.owner_user_id
        return self._store.save(
            record,
            expected_revision=expected_revision,
        )

    def _register(self, session: WebSession) -> list[WebSession]:
        assert session.engine is not None
        session.saved_engine_revision = session.engine.revision
        evicted = self._persist(
            session,
            session.checkpoint(),
            session.history,
            session.summary_cache,
            session.updated_at,
            None,
        )
        with self._lock:
            self._sessions[session.session_id] = session
            self._resident_sessions[session.session_id] = session
            self._start_reaper_locked()
            return [
                old for sid in evicted if (old := self._sessions.get(sid)) is not None
            ]

    def _discard(self, session: WebSession) -> None:
        """Release a cached session under its lock, leaving durable storage to the caller."""
        with self._lock:
            if self._sessions.get(session.session_id) is session:
                del self._sessions[session.session_id]
                self._resident_sessions.pop(session.session_id, None)
        session.closed = True
        if session.engine is not None:
            session.engine.close()
            session.engine = None
            self._worker_changed()

    def _refresh_saved_xml(self, session: WebSession) -> str:
        with self.use_engine(session) as engine:
            xml = engine.save_xml()
            session.last_native_xml = (id(engine), engine.revision, xml)
            return xml

    def get(self, session_id: str, *, touch: bool = True) -> WebSession:
        store = self._store
        while True:
            with self._lock:
                session = self._sessions.get(session_id)
            if session is not None:
                with session.lock:
                    if session.closed:
                        continue
                    if (
                        store is None
                        or store.access(session_id, touch=touch)
                        == session.history.revision
                    ):
                        with self._lock:
                            if session_id in self._resident_sessions:
                                self._resident_sessions.move_to_end(session_id)
                        return session
                    self._discard(session)
                    continue

            row = store.get(session_id, touch=touch) if store is not None else None
            if store is None or row is None:
                break
            restored = WebSession(
                session_id=session_id,
                game=row["game"],
                name=row["name"],
                xml=_normalize_saved_xml(row["game"], row["xml"]),
                saved_tree_stamp=stored_stamp(row["treeStamp"]),
                summary_cache=row["summary"],
                created_at=row["createdAt"],
                updated_at=row["updatedAt"],
                verify_saved_stamp=True,
                owner_hash=row.get("ownerHash"),
                owner_user_id=row.get("ownerUserId"),
                history=SessionHistory.from_record(row["revision"], row["history"]),
            )
            # 헤더를 복원해도 룬 수치와 PlayerStat은 예전 값이다. 상태 캐시 조회는
            # 워커 없이 처리하고, 내보내기나 편집에 XML이 필요할 때 한 번만 갱신한다.
            if restored.xml != row["xml"]:
                restored._refresh_checkpoint = self._refresh_saved_xml
            with self._lock:
                if session_id in self._sessions:
                    continue
                # The snapshot was decompressed without holding the registry lock.
                # A deletion or another process's edit may have raced this read.
                revision = store.access(session_id, touch=False)
                if revision is None:
                    break
                if revision == restored.history.revision:
                    self._sessions[session_id] = restored
                    return restored
        raise KeyError(f"세션을 찾을 수 없습니다: {session_id}")

    def get_owner_hash(self, session_id: str) -> tuple[bool, str | None]:
        """세션 존재 여부와 소유자 해시만 가볍게 조회한다 (엔진 기동·XML 복호화 없음)."""
        exists, owner_hash, _ = self.get_ownership(session_id)
        return exists, owner_hash

    def get_ownership(self, session_id: str) -> tuple[bool, str | None, str | None]:
        """세션 존재 여부·브라우저 소유자 해시·계정 ID를 가볍게 조회한다."""
        with self._lock:
            session = self._sessions.get(session_id)
        if session is not None:
            with session.lock:
                if not session.closed:
                    return True, session.owner_hash, session.owner_user_id
        if self._store is not None:
            return self._store.ownership(session_id)
        return False, None, None

    def owns_account_build(self, user_id: str, session_id: str) -> bool:
        """Verify persisted ownership even when another server deleted a cached build."""
        exists, _, owner = (
            self._store.ownership(session_id)
            if self._store is not None
            else self.get_ownership(session_id)
        )
        return exists and bool(user_id) and owner == user_id

    def user_build_limit(self) -> int:
        """계정당 저장 가능한 빌드 수 상한을 반환한다."""
        return (
            self._store.user_limit
            if self._store is not None
            else DEFAULT_USER_BUILD_LIMIT
        )

    def user_build_stats(self, user_id: str) -> tuple[int, int]:
        """특정 계정이 보유한 빌드 수와 허용 상한을 반환한다."""
        if self._store is not None:
            return self._store.count_by_user(user_id), self._store.user_limit
        with self._lock:
            count = sum(
                1
                for s in self._sessions.values()
                if not s.closed and s.owner_user_id == user_id
            )
        return count, DEFAULT_USER_BUILD_LIMIT

    def count_user_builds_map(self, user_ids: list[str]) -> dict[str, int]:
        """여러 계정의 보유 빌드 수를 {user_id: count} 맵으로 반환한다."""
        if self._store is not None:
            return self._store.count_by_users(user_ids)
        target = set(user_ids)
        counts: dict[str, int] = {}
        with self._lock:
            sessions = list(self._sessions.values())
        for s in sessions:
            with s.lock:
                if not s.closed and s.owner_user_id in target:
                    uid = s.owner_user_id
                    if uid is not None:
                        counts[uid] = counts.get(uid, 0) + 1
        return counts

    def total_account_builds(self) -> int:
        """모든 로그인 계정에 귀속된 전체 빌드 수를 반환한다."""
        if self._store is not None:
            return self._store.count_all_account_builds()
        with self._lock:
            sessions = list(self._sessions.values())
        total = 0
        for s in sessions:
            with s.lock:
                if not s.closed and s.owner_user_id is not None:
                    total += 1
        return total

    def delete_user_build(self, user_id: str, session_id: str) -> bool:
        """지정한 사용자가 소유한 빌드 세션을 상수 시간 검증 후 안전하게 삭제한다."""
        exists, _, owner_uid = self.get_ownership(session_id)
        if not exists or not owner_uid or not hmac.compare_digest(owner_uid, user_id):
            return False
        return self.close_session(session_id)

    def delete_all_user_builds(self, user_id: str) -> int:
        """특정 사용자가 소유한 모든 빌드 세션을 메모리와 저장소에서 일괄 삭제한다."""
        sids: set[str] = set()
        if self._store is not None:
            sids.update(self._store.list_session_ids_by_user(user_id))
        with self._lock:
            mem_sessions = list(self._sessions.values())
        for s in mem_sessions:
            with s.lock:
                if not s.closed and s.owner_user_id == user_id:
                    sids.add(s.session_id)
        deleted = 0
        for sid in sorted(sids):
            if self.close_session(sid):
                deleted += 1
        return deleted

    def list_user_builds(self, user_id: str) -> list[dict[str, Any]]:
        """특정 계정에 귀속된 빌드 메타데이터 목록을 최근 수정순으로 반환한다."""
        if self._store is not None:
            return self._store.list_by_user(user_id)
        rows: list[dict[str, Any]] = []
        with self._lock:
            sessions = list(self._sessions.values())
        for s in sessions:
            with s.lock:
                if s.closed or s.owner_user_id != user_id:
                    continue
                rows.append(
                    {
                        "sessionId": s.session_id,
                        "revision": s.history.revision,
                        "name": s.name,
                        "game": s.game,
                        "summary": dict(s.summary_cache),
                        "createdAt": s.created_at,
                        "updatedAt": s.updated_at,
                    }
                )
        rows.sort(key=lambda r: r["updatedAt"], reverse=True)
        return rows

    def claim_guest_sessions(self, owner_hash: str, user_id: str) -> list[str]:
        """현재 브라우저 쿠키로 만든 게스트 세션들을 로그인 계정으로 일괄 귀속한다."""
        if not owner_hash or not user_id:
            return []
        claimed_ids: list[str] = []
        if self._store is not None:
            claimed_ids = self._store.claim_by_owner_hash(owner_hash, user_id)
            claimed_set = set(claimed_ids)
            with self._lock:
                targets = [
                    self._sessions[sid] for sid in claimed_set if sid in self._sessions
                ]
            for s in targets:
                with s.lock:
                    if not s.closed and s.owner_user_id is None:
                        s.owner_user_id = user_id
            return claimed_ids
        # 메모리 전용 모드(테스트 등)
        with self._lock:
            all_sessions = list(self._sessions.values())
        owned = sum(
            1 for s in all_sessions if not s.closed and s.owner_user_id == user_id
        )
        remaining = max(0, DEFAULT_USER_BUILD_LIMIT - owned)
        candidates = sorted(
            (
                s
                for s in all_sessions
                if not s.closed
                and s.owner_user_id is None
                and s.owner_hash
                and hmac.compare_digest(s.owner_hash, owner_hash)
            ),
            key=lambda s: s.updated_at,
            reverse=True,
        )[:remaining]
        for s in candidates:
            with s.lock:
                if not s.closed and s.owner_user_id is None:
                    s.owner_user_id = user_id
                    claimed_ids.append(s.session_id)
        return claimed_ids

    def claim_session(
        self, session_id: str, *, owner_hash: str | None, user_id: str
    ) -> str:
        """단일 게스트 세션을 로그인 계정으로 귀속한다."""
        if self._store is not None:
            status = self._store.claim_session(
                session_id, owner_hash=owner_hash, user_id=user_id
            )
            if status == "claimed":
                with self._lock:
                    session = self._sessions.get(session_id)
                if session is not None:
                    with session.lock:
                        if not session.closed and session.owner_user_id is None:
                            session.owner_user_id = user_id
            return status
        with self._lock:
            session = self._sessions.get(session_id)
            owned = sum(
                1
                for s in self._sessions.values()
                if not s.closed and s.owner_user_id == user_id
            )
        if session is None:
            return "not_found"
        with session.lock:
            if session.closed:
                return "not_found"
            if session.owner_user_id is not None:
                return (
                    "already_owned"
                    if hmac.compare_digest(session.owner_user_id, user_id)
                    else "forbidden"
                )
            if (
                not session.owner_hash
                or not owner_hash
                or not hmac.compare_digest(session.owner_hash, owner_hash)
            ):
                return "forbidden"
            if owned >= DEFAULT_USER_BUILD_LIMIT:
                raise UserBuildLimitExceeded(
                    f"계정당 저장 가능한 빌드 상한({DEFAULT_USER_BUILD_LIMIT}개)에 도달했습니다."
                )
            session.owner_user_id = user_id
            return "claimed"

    def share_metadata(self, session_id: str) -> dict[str, Any] | None:
        """Read the last saved summary without touching session activity or a worker."""
        if self._store is not None:
            return self._store.metadata(session_id)
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            return None
        with session.lock:
            if session.closed:
                return None
            return {
                "sessionId": session_id,
                "game": session.game,
                "name": session.name,
                "summary": session.summary_cache,
            }

    def list_sessions(self) -> list[dict[str, Any]]:
        if self._store is not None:
            metadata = self._store.list_metadata()
            with self._lock:
                active = {
                    sid
                    for sid, s in self._resident_sessions.items()
                    if s.engine is not None
                }
            return [
                {
                    "sessionId": row["sessionId"],
                    "game": row["game"],
                    "name": row["name"],
                    "className": row["summary"].get("className"),
                    "ascendClassName": row["summary"].get("ascendClassName"),
                    "level": row["summary"].get("level"),
                    "active": row["sessionId"] in active,
                    "updatedAt": row["updatedAt"],
                }
                for row in metadata
            ]
        with self._lock:
            items = list(self._resident_sessions.values())
        rows: list[dict[str, Any]] = []
        for s in items:
            with s.lock:
                if s.engine is not None:
                    summary = _read_summary(s.engine)
                    s.summary_cache = summary
                else:
                    summary = s.summary_cache
                rows.append(
                    {
                        "sessionId": s.session_id,
                        "name": summary.get("name", s.name),
                        "game": s.game,
                        "className": summary.get("className"),
                        "ascendClassName": summary.get("ascendClassName"),
                        "level": summary.get("level"),
                        "active": s.engine is not None,
                        "updatedAt": s.updated_at,
                    }
                )
        return rows

    def _purge_state_blob(self, session_id: str) -> None:
        with self._lock:
            for key in [k for k in self._state_blob_cache if k[0] == session_id]:
                self._state_blob_cache.pop(key, None)

    def close_session(self, session_id: str) -> bool:
        self._purge_state_blob(session_id)
        while True:
            with self._lock:
                session = self._sessions.get(session_id)
                if session is None:
                    return self._store is not None and self._store.delete(session_id)
            with session.lock:
                if session.closed:
                    continue
                deleted = (
                    self._store.delete(session_id) if self._store is not None else True
                )
                self._discard(session)
                return deleted

    def close(self) -> None:
        """Stop idle reclamation before releasing the remaining sessions."""
        self._stop_reaper.set()
        with self._lock:
            reaper = self._reaper
        if reaper is not None:
            reaper.join()
        with self._lock:
            standby_list: list[_StandbyEngine] = []
            for queue in self._standby_engines.values():
                standby_list.extend(queue)
                queue.clear()
            sessions = list(self._sessions.values())
        for entry in standby_list:
            entry.engine.close()
        for s in sessions:
            with s.lock:
                self._discard(s)

    def close_all(self) -> None:
        self.close()
        # Legacy callers can clear the registry and create more sessions later.
        with self._lock:
            self._reaper = None
            self._stop_reaper.clear()

    @contextmanager
    def _edit_engine(
        self,
        session: WebSession,
        expected_revision: int | None,
        *,
        action: str | None = None,
    ) -> Iterator[tuple[Engine, BuildSnapshot, str]]:
        """Keep a composite change, its response and the durable write under one lock."""
        with self.use_engine(session, expected_revision=expected_revision) as engine:
            previous = session.checkpoint()
            if action == "tree.batch" and session.engine_tree_stamp != _tree_data_stamp(
                session.game, previous.tree_version
            ):
                raise HistoryConflict("tree_data_changed", _TREE_CHANGED)
            previous_summary = session.summary_cache
            # 직전 편집·저장과 동일한 엔진 리비전이면 중복 save_xml 호출(약 17ms)을 생략한다.
            cached_xml = session.last_native_xml
            if (
                cached_xml is not None
                and cached_xml[0] == id(engine)
                and cached_xml[1] == engine.revision
            ):
                native_xml = cached_xml[2]
            else:
                native_xml = engine.save_xml()
                session.last_native_xml = (id(engine), engine.revision, native_xml)
            native_revision = engine.revision
            try:
                yield engine, previous, native_xml
            except Exception as exc:
                session.summary_cache = previous_summary
                # Indexed tree.batch rejections are emitted before mutation or after
                # verified restoration, including the unsaved attribute brush. Reloading
                # native XML can normalize defaults. Unindexed bridge errors and a failed
                # restore have no such guarantee and still take the usual recovery path.
                if (
                    action == "tree.batch"
                    and isinstance(exc, EngineCommandError)
                    and isinstance(exc.details, dict)
                    and type(exc.details.get("opIndex")) is int
                    and engine.revision == native_revision
                ):
                    session.saved_engine_revision = native_revision
                    raise
                # A rejected first command leaves the worker intact. If any part
                # of a composite edit ran, reopen the last committed XML on demand.
                try:
                    intact = (
                        engine.save_xml() == native_xml
                        and engine.summary()["name"] == previous.name
                    )
                except EngineError:
                    intact = False
                if intact:
                    session.saved_engine_revision = engine.revision
                else:
                    session.verify_saved_stamp = True
                    self._release_engine(session)
                raise

    def _commit(
        self,
        session: WebSession,
        build: BuildSnapshot,
        history: SessionHistory,
        state: dict[str, Any],
        observed: _TreeObservation,
    ) -> None:
        updated_at = time.time()
        history = history.replace_tree_stamp(
            build.tree_version, observed.legacy, observed.content
        )
        self._persist(
            session,
            build,
            history,
            session.summary_cache,
            updated_at,
            session.history.revision,
        )
        session.xml, session.name = build.xml, build.name
        session.saved_tree_stamp = build.stamp
        session.engine_tree_stamp = observed.content
        session.updated_at = updated_at
        session.history = history
        session.has_uncommitted_snapshot = False
        state["history"] = history.view()

    def edit(
        self,
        session: WebSession,
        action: str,
        apply: Callable[[Engine], dict[str, Any] | None],
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        with self._edit_engine(session, expected_revision, action=action) as (
            engine,
            previous,
            native_before,
        ):
            extra = apply(engine)
            state = self.snapshot_state(session)
            if extra:
                state.update(extra)
            xml = engine.save_xml()
            session.last_native_xml = (id(engine), engine.revision, xml)
            name = state["summary"]["name"]
            if xml != native_before or name != previous.name:
                version = state["summary"]["treeVersion"]
                observed = _observe_tree(session.game, version)
                expected_stamp = session.engine_tree_stamp
                if action == "preset" and version != previous.tree_version:
                    if expected_stamp != _tree_data_stamp(
                        session.game, previous.tree_version
                    ):
                        raise HistoryConflict("tree_data_changed", _TREE_CHANGED)
                    expected_stamp = session.preset_tree_stamps.get(version)
                if expected_stamp != observed.content:
                    raise HistoryConflict("tree_data_changed", _TREE_CHANGED)
                # A rename can change the build name independently of its XML.
                build = BuildSnapshot(
                    previous.xml if xml == native_before else xml,
                    name,
                    version,
                    observed.content,
                )
                # 업스트림 PoB 업데이트 이후 콜드 복원된 빌드를 편집할 때는 직전 스냅샷을
                # 편집 전 검증된 트리 지문(session.engine_tree_stamp)으로 기준화해 크로스 버전
                # 프리셋 전환을 포함해 방금 수행한 편집의 실행 취소가 깨지지 않도록 한다.
                prev_observed = (
                    observed
                    if previous.tree_version == version
                    else _observe_tree(session.game, previous.tree_version)
                )
                previous_step = (
                    replace(previous, stamp=session.engine_tree_stamp)
                    if session.engine_tree_stamp is not None
                    and not prev_observed.matches(previous.stamp)
                    else previous
                )
                self._commit(
                    session,
                    build,
                    session.history.record_edit(action, previous_step),
                    state,
                    observed,
                )
            session.saved_engine_revision = engine.revision
            return state

    def _read_presets(self, session: WebSession, engine: Engine) -> dict[str, Any]:
        presets = engine.presets()
        # PoB loads inactive specs into the same worker. Pin their data until
        # the worker is released, even if the installed files change meanwhile.
        if not session.preset_tree_stamps:
            versions = {spec["treeVersion"] for spec in presets["treeSpecs"]}
            session.preset_tree_stamps = {
                version: _tree_data_stamp(session.game, version) for version in versions
            }
        return presets

    def select_preset(
        self,
        session: WebSession,
        *,
        loadout: str | None = None,
        tree_spec_id: int | None = None,
        skill_set_id: int | None = None,
        item_set_id: int | None = None,
        config_set_id: int | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        def apply(engine: Engine) -> None:
            # A PATCH can be the first request after restoring a cold session.
            if not session.preset_tree_stamps:
                self._read_presets(session, engine)
            engine.select_preset(
                loadout=loadout,
                tree_spec_id=tree_spec_id,
                skill_set_id=skill_set_id,
                item_set_id=item_set_id,
                config_set_id=config_set_id,
            )

        return self.edit(session, "preset", apply, expected_revision)

    def manage_preset(
        self,
        session: WebSession,
        *,
        scope: str,
        action: str,
        name: str | None = None,
        target_id: int | None = None,
        target_loadout: str | None = None,
        keep_class: bool = True,
        activate: bool = True,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        def apply(engine: Engine) -> None:
            if not session.preset_tree_stamps:
                self._read_presets(session, engine)
            result = engine.manage_preset(
                scope=scope,
                action=action,
                name=name,
                target_id=target_id,
                target_loadout=target_loadout,
                keep_class=keep_class,
                activate=activate,
            )
            # 새 프리셋이 최신 트리 버전으로 생성된 경우 트리 스탬프 맵에 추가해 히스토리 검증을 유지한다.
            for spec in result.get("presets", {}).get("treeSpecs", []):
                ver = spec.get("treeVersion")
                if ver and ver not in session.preset_tree_stamps:
                    session.preset_tree_stamps[ver] = _tree_data_stamp(
                        session.game, ver
                    )

        return self.edit(session, "preset", apply, expected_revision)

    def move_history(
        self,
        session: WebSession,
        direction: HistoryDirection,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        with self._edit_engine(session, expected_revision) as (engine, current, _):
            current_observed = _observe_tree(session.game, current.tree_version)
            if session.engine_tree_stamp != current_observed.content:
                raise HistoryConflict("tree_data_changed", _TREE_CHANGED)
            # 업스트림 트리 갱신 뒤 콜드 복원된 현재 상태를 역방향 이력에 넣을 때는
            # 검증 완료된 현재 엔진 지문으로 기준화해 직후 redo가 거짓 409로 막히지 않게 한다.
            current_step = (
                replace(current, stamp=session.engine_tree_stamp)
                if session.engine_tree_stamp is not None
                and not current_observed.matches(current.stamp)
                else current
            )
            target, history = session.history.move(direction, current_step)
            observed = _observe_tree(session.game, target.tree_version)
            if not observed.matches(target.stamp):
                raise HistoryConflict(
                    "tree_data_changed",
                    "기록을 저장할 때와 설치된 패시브 트리 데이터가 다릅니다",
                )
            # 과거의 모든 단계를 미리 열지 않고 실제로 복원하는 단계만 갱신한다.
            xml = _normalize_saved_xml(session.game, target.xml)
            summary = engine.load_xml(xml, target.name)
            if summary[
                "treeVersion"
            ] != target.tree_version or observed.content != _tree_data_stamp(
                session.game, target.tree_version
            ):
                raise HistoryConflict(
                    "tree_data_changed",
                    "기록에 저장된 패시브 트리 버전을 복원하지 못했습니다",
                )
            state = self.snapshot_state(session)
            if xml != target.xml:
                target = replace(target, xml=engine.save_xml())
            self._commit(
                session,
                replace(target, stamp=observed.content),
                history,
                state,
                observed,
            )
            session.saved_engine_revision = engine.revision
            return state

    def _cached_catalogue(self, game: GameId) -> dict[str, Any] | None:
        with self._lock:
            cached = self._catalogue_cache.get(game)
        if cached is not None:
            stamp, data = cached
            if stamp == _tree_data_stamp(game, data["info"]["latestTreeVersion"]):
                return data
        return None

    def _native_catalogue(self, game: GameId) -> dict[str, Any]:
        """Share one native catalogue between the editor and its translations."""
        with self._catalogue_locks[game]:
            cached = self._cached_catalogue(game)
            if cached is not None:
                return cached
            self.release_worker_slot(reserve=1)
            versions_stamp = _game_versions_stamp(game)
            with self._engine_factory(game) as engine:
                version = str(engine.info["latestTreeVersion"])
                stamp = _initial_tree_stamp(game, version, versions_stamp)
                engine.new_build("catalogue")
                data = {
                    "game": engine.game,
                    "info": engine.info,
                    "classes": engine.classes(),
                    "gems": engine.gems(types=True),
                    "uniques": engine.uniques(),
                    "configOptions": engine.config_options(),
                    "configPresets": list(CONFIG_PRESETS),
                }
            if _tree_data_stamp(game, version) != stamp:
                raise EngineError(_TREE_CHANGED)
            with self._lock:
                self._catalogue_cache[game] = (stamp, data)
            return data

    def get_config_options(self, game: GameId) -> list[dict[str, Any]]:
        return self._native_catalogue(game)["configOptions"]

    def get_catalogue(self, game: GameId) -> dict[str, Any]:
        cached = self._native_catalogue(game)
        return {
            **cached,
            "gems": [
                {**gem, "iconUrl": self._item_assets.gem_icon_url(game, gem)}
                for gem in cached["gems"]
            ],
        }

    def get_catalogue_blob(self, game: GameId) -> _EncodedBlob:
        """카탈로그 JSON을 워커 스레드에서 1회 직렬화·gzip 압축해 이벤트 루프 블로킹을 제거한다."""
        cached = self._native_catalogue(game)
        version = str(cached["info"]["latestTreeVersion"])
        stamp = _tree_data_stamp(game, version)
        blob_key = ("catalogue", game, version)
        with self._lock:
            hit = self._blob_cache.get(blob_key)
            if hit is not None and hit[0] == stamp:
                return hit[1]
        blob = _encode_blob(self.get_catalogue(game))
        with self._lock:
            self._blob_cache[blob_key] = (stamp, blob)
        return blob

    def _bundled_tree_layout_blob(
        self, game: GameId, version: str | None = None
    ) -> tuple[str, _TreeStamp, _EncodedBlob] | None:
        """설치된 트리 파일 지문과 일치하는 정적 도감 번들 트리 레이아웃을 워커 없이 로드한다."""
        if self._db_store is None or not self._db_store.has_game(game):
            return None
        try:
            manifest = self._db_store.manifest(game)
        except Exception:
            return None
        bundled_ver = manifest.get("treeVersion")
        if not isinstance(bundled_ver, str) or not bundled_ver:
            return None
        if version is not None and bundled_ver != version:
            return None
        try:
            stamp = _tree_data_stamp(game, bundled_ver)
        except EngineError:
            return None
        found = self._db_store.get_tree_layout_blob(
            game,
            expected_version=bundled_ver,
            expected_stamp=stamp,
            expected_schema=TREE_LAYOUT_SCHEMA_VERSION,
        )
        if found is None:
            return None
        ver, db_blob = found
        return (
            ver,
            stamp,
            _EncodedBlob(etag=db_blob.etag, raw=db_blob.raw, gzipped=db_blob.gzipped),
        )

    def get_static_tree_layout_blob(
        self, game: GameId, version: str | None = None
    ) -> _EncodedBlob | None:
        """세션 워커 없이 정적 패시브 트리 레이아웃의 사전 인코딩·gzip 바이트를 반환한다."""
        # 완전 콜드 기동에서도 정적 DB 번들 스냅샷이 설치된 트리 파일과 일치하면 Lua 워커를 띄우지 않는다.
        bundled = self._bundled_tree_layout_blob(game, version)
        if bundled is not None:
            ver, stamp, blob = bundled
            with self._lock:
                self._blob_cache[("layout", game, ver)] = (stamp, blob)
            return blob
        if version is None:
            layout = self.get_base_tree_layout(game)
            ver = str(layout["treeVersion"])
            stamp = _tree_data_stamp(game, ver)
        else:
            stamp = _tree_data_stamp(game, version)
            with self._lock:
                cached = self._layout_cache.get((game, version))
            if cached is not None and cached[0] == stamp:
                ver, layout = version, cached[1]
            else:
                base = self.get_base_tree_layout(game)
                if str(base["treeVersion"]) != version:
                    return None
                ver, layout = version, base
                stamp = _tree_data_stamp(game, ver)
        blob_key = ("layout", game, ver)
        with self._lock:
            hit = self._blob_cache.get(blob_key)
            if hit is not None and hit[0] == stamp:
                return hit[1]
        blob = _encode_blob(layout)
        with self._lock:
            self._blob_cache[blob_key] = (stamp, blob)
        return blob

    def cached_character_classes(self, game: GameId) -> dict[str, Any] | None:
        """Read native class metadata already loaded by the game's catalogue."""
        cached = self._cached_catalogue(game)
        return cached["classes"] if cached is not None else None

    def get_base_tree_layout(self, game: GameId) -> dict[str, Any]:
        """게임의 최신 기본 패시브 트리 레이아웃을 세션 구버전과 분리해 캐시한다."""
        with self._lock:
            cached = self._base_layout_cache.get(game)
        if cached is not None:
            old_version, old_stamp, layout_cached = cached
            observed = _tree_data_stamp(game, old_version)
            if observed == old_stamp:
                return layout_cached
        bundled = self._bundled_tree_layout_blob(game, None)
        if bundled is not None:
            ver, stamp, blob = bundled
            try:
                layout_data = json.loads(blob.raw)
            except (ValueError, RecursionError):
                layout_data = None
            if isinstance(layout_data, dict):
                with self._lock:
                    self._base_layout_cache[game] = (ver, stamp, layout_data)
                    self._layout_cache[(game, ver)] = (stamp, layout_data)
                    self._blob_cache[("layout", game, ver)] = (stamp, blob)
                return layout_data
        self.release_worker_slot(reserve=1)
        versions_stamp = _game_versions_stamp(game)
        stamp_before_boot = (
            _tree_data_stamp(game, cached[0]) if cached is not None else None
        )
        with self._engine_factory(game) as engine:
            ver = str(engine.info["latestTreeVersion"])
            stamp = _initial_tree_stamp(game, ver, versions_stamp)
            if cached is not None and ver == cached[0] and stamp != stamp_before_boot:
                raise EngineError(_TREE_CHANGED)
            engine.new_build("layout")
            layout = engine.tree_layout(include_dynamic=False)
        if _tree_data_stamp(game, ver) != stamp:
            raise EngineError(_TREE_CHANGED)
        with self._lock:
            self._base_layout_cache[game] = (ver, stamp, layout)
            self._layout_cache[(game, ver)] = (stamp, layout)
        return layout

    def prewarm_game(self, game: GameId) -> bool:
        """서버 기동 시 1회 엔진 부팅으로 카탈로그·정적 트리·대기 풀을 한꺼번에 예열한다."""
        if self._stop_reaper.is_set():
            return False
        if game == "poe2" and not has_poe2_checkout():
            return False
        with self._catalogue_locks[game]:
            if self._stop_reaper.is_set():
                return False
            cat_ready = self._cached_catalogue(game) is not None
            with self._lock:
                base_cached = self._base_layout_cache.get(game)
                standby_ready = (
                    self._standby_per_game <= 0
                    or len(self._standby_engines[game]) >= self._standby_per_game
                )
            layout_ready = False
            if base_cached is not None:
                old_ver, old_stamp, _ = base_cached
                layout_ready = _tree_data_stamp(game, old_ver) == old_stamp
            if cat_ready and layout_ready and standby_ready:
                return True

            self.release_worker_slot(reserve=1)
            versions_stamp = _game_versions_stamp(game)
            install = _installed_tree_files(game)
            engine = self._engine_factory(game)
            recycled = False
            try:
                version = str(engine.info["latestTreeVersion"])
                stamp = _initial_tree_stamp(game, version, versions_stamp)
                engine.new_build("prewarm")
                if not cat_ready:
                    cat_data: dict[str, Any] = {
                        "game": engine.game,
                        "info": engine.info,
                        "classes": engine.classes(),
                        "gems": engine.gems(types=True),
                        "uniques": engine.uniques(),
                        "configOptions": engine.config_options(),
                        "configPresets": list(CONFIG_PRESETS),
                    }
                    if _tree_data_stamp(game, version) != stamp:
                        raise EngineError(_TREE_CHANGED)
                    with self._lock:
                        self._catalogue_cache[game] = (stamp, cat_data)
                    cat_with_icons = {
                        **cat_data,
                        "gems": [
                            {
                                **gem,
                                "iconUrl": self._item_assets.gem_icon_url(game, gem),
                            }
                            for gem in cat_data["gems"]
                        ],
                    }
                    cat_blob = _encode_blob(cat_with_icons)
                    with self._lock:
                        self._blob_cache[("catalogue", game, version)] = (
                            stamp,
                            cat_blob,
                        )
                if not layout_ready:
                    layout = engine.tree_layout(include_dynamic=False)
                    if _tree_data_stamp(game, version) != stamp:
                        raise EngineError(_TREE_CHANGED)
                    layout_blob = _encode_blob(layout)
                    with self._lock:
                        self._base_layout_cache[game] = (version, stamp, layout)
                        self._layout_cache[(game, version)] = (stamp, layout)
                        self._blob_cache[("layout", game, version)] = (
                            stamp,
                            layout_blob,
                        )
                # 예열에 사용한 엔진을 바로 대기 풀에 안착시켜 첫 번째 빌드 생성/임포트 지연을 제거한다.
                self._recycle_or_close_engine(game, engine, install, allow_standby=True)
                recycled = True
                return True
            finally:
                if not recycled:
                    engine.close()
                    self._worker_changed()

    def get_session_tree_layout(
        self, session: WebSession, *, include_dynamic: bool = False
    ) -> dict[str, Any]:
        """Read the session's saved tree version from its current installed data."""
        with session.lock:
            tree_ver = str(session.summary_cache["treeVersion"])
            key = (session.game, tree_ver)
            stamp = _tree_data_stamp(*key)
            if session.engine is not None and session.engine_tree_stamp != stamp:
                self._passivate_locked(session)
            # 정적 트리 레이아웃이 현재 스탬프로 캐시돼 있으면 Lua 워커를 깨우지 않고 즉시 반환한다.
            if not include_dynamic:
                with self._lock:
                    cached = self._layout_cache.get(key)
                    if cached is not None and cached[0] == stamp:
                        return cached[1]

            with self.use_engine(session) as engine:
                if not include_dynamic:
                    with self._lock:
                        cached = self._layout_cache.get(key)
                        if (
                            cached is not None
                            and cached[0] == session.engine_tree_stamp
                        ):
                            return cached[1]
                layout = engine.tree_layout(include_dynamic=include_dynamic)
                stamp = _tree_data_stamp(*key)
                if stamp != session.engine_tree_stamp:
                    raise EngineError(_TREE_CHANGED)
                if not include_dynamic:
                    with self._lock:
                        self._layout_cache[key] = (stamp, layout)
                return layout

    def get_session_tree_layout_blob(
        self, session: WebSession, *, include_dynamic: bool = False
    ) -> _EncodedBlob:
        """세션 트리 레이아웃을 워커 스레드에서 직렬화·압축하며 정적 레이아웃은 전역 캐시를 공유한다."""
        if not include_dynamic:
            with session.lock:
                tree_ver = str(session.summary_cache["treeVersion"])
                stamp = _tree_data_stamp(session.game, tree_ver)
                if session.engine is not None and session.engine_tree_stamp != stamp:
                    self._passivate_locked(session)
                blob_key = ("layout", session.game, tree_ver)
                with self._lock:
                    hit = self._blob_cache.get(blob_key)
                    if hit is not None and hit[0] == stamp:
                        return hit[1]
            layout = self.get_session_tree_layout(session, include_dynamic=False)
            ver = str(layout["treeVersion"])
            stamp = _tree_data_stamp(session.game, ver)
            blob = _encode_blob(layout)
            with self._lock:
                self._blob_cache[("layout", session.game, ver)] = (stamp, blob)
            return blob
        layout = self.get_session_tree_layout(session, include_dynamic=True)
        return _encode_blob(layout)

    def add_item_icons(self, game: GameId, items: Iterable[dict[str, Any]]) -> None:
        """Attach local artwork URLs and unique flavour text to native item and catalogue rows."""
        for item in items:
            item["iconUrl"] = self._item_assets.icon_url(game, item)
            if game == "poe2" and "runes" in item:
                item["runeIcons"] = [
                    self._item_assets.rune_icon_url(game, name)
                    for name in item["runes"]
                ]
            if not item.get("flavourText"):
                flavour = lookup_unique_flavour(game, item)
                if flavour is not None:
                    flavour_en, flavour_ko = flavour
                    item["flavourText"] = flavour_en
                    if flavour_ko:
                        item["flavourTextKo"] = flavour_ko

    @contextmanager
    def standalone_craft_engine(self, game: GameId) -> Iterator[Engine]:
        """Borrow a clean worker for clipboard crafting without creating a web session."""
        with self._acquire_engine(game) as (engine, install):
            engine.disable_diagnostic_tail()
            engine.new_build()
            yield engine
            # On errors _acquire_engine closes the worker instead of pooling it.
            self._recycle_or_close_engine(game, engine, install)

    @contextmanager
    def _comparison_worker(self, session: WebSession) -> Iterator[Engine]:
        # Never hold a visitor's lock while waiting for an independent worker.
        deadline = time.monotonic() + self._admission_timeout
        self.release_worker_slot(reserve=1, exclude_sid=session.session_id)
        with Engine.worker_admission(deadline, wait=True):
            worker = self._engine_factory(session.game)
        with worker:
            yield worker

    def craft_affixes(
        self,
        session: WebSession,
        slot: str,
        craft: dict[str, Any],
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """List the remaining affixes and the rolled tooltip for this slot."""
        with self.use_engine(session, expected_revision=expected_revision) as engine:
            revision = session.history.revision
            pool = engine.affixes(craft, slot=slot)
        self.add_item_icons(session.game, (pool["item"],))
        return _clean_json(
            {
                "slot": slot,
                "revision": revision,
                "prefixes": pool["prefixes"],
                "suffixes": pool["suffixes"],
                "affixes": pool["affixes"],
                "item": pool["item"],
            }
        )

    def compare_item(
        self,
        session: WebSession,
        raw: str | None = None,
        slot: str | None = None,
        *,
        craft: dict[str, Any] | None = None,
        expected_revision: int | None = None,
        no_input_cache: bool = False,
        rune_lines: Sequence[str] = (),
    ) -> dict[str, Any]:
        """Measure an item on one build revision without equipping it on the live session."""
        stats = tuple(_ITEM_STATS.values())
        with self.use_engine(session, expected_revision=expected_revision) as engine:
            revision = session.history.revision
            if raw is not None and craft is None:
                parsed = engine.preview_item(raw, slot, no_input_cache=no_input_cache)
                verify_clipboard_runes(rune_lines, parsed["item"])
                spec: dict[str, Any] = {"raw": raw}
            elif craft is not None and raw is None and slot and not rune_lines:
                parsed = engine.preview_craft(craft, slot)
                spec = {"craft": craft}
            else:
                raise ValueError(
                    "아이템 원문 또는 제작할 슬롯과 제작 정보가 필요합니다"
                )
            selected = parsed["slot"]
            item = parsed["item"]
            current = parsed["currentItem"]
            comparison = None
            if not _needs_equipped_item(parsed):
                try:
                    comparison = engine.what_if(
                        [{"item": {"slot": selected, **spec}}],
                        stats=stats,
                        no_input_cache=no_input_cache,
                    )
                except EngineCommandError as exc:
                    if exc.code != "unsupported_what_if":
                        raise
            if comparison is None:
                snapshot = _ItemSnapshot.capture(session, engine)
                before = _item_stats(engine.evaluate(stats)["stats"])
            else:
                before = _item_stats(comparison["base"]["stats"])
                after = _item_stats(comparison["results"][0]["stats"])

        displaced: list[str] = []
        if comparison is None:
            with self._comparison_worker(session) as preview:
                snapshot.restore(preview)
                changed = preview.equip(selected, **spec)
                item = changed["item"]
                item.pop("id", None)  # The temporary worker's ID is not a live item.
                displaced = changed["displaced"]
                after = _item_stats(preview.evaluate(stats)["stats"])
        self.add_item_icons(session.game, (item, current) if current else (item,))
        result: dict[str, Any] = {
            "slot": selected,
            "item": item,
            "currentItem": current,
            "before": before,
            "after": after,
            "delta": _item_delta(before, after),
            "displaced": displaced,
        }
        if raw is None:
            result["revision"] = revision
        else:
            result["candidateSlots"] = parsed["candidateSlots"]
            result["item"] = _comparison_item(item, raw)
            if current:
                result["currentItem"] = _comparison_item(current, current["raw"])
        return _clean_json(result)

    def compare_item_slots(
        self,
        session: WebSession,
        raw: str,
        *,
        expected_revision: int | None = None,
        slots: list[str] | None = None,
        max_slots: int = 2,
        no_input_cache: bool = True,
        rune_lines: Sequence[str] = (),
        revalidate: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Measure independent replacements of a normalized item on one revision."""
        if type(max_slots) is not int or not 1 <= max_slots <= 2:
            raise ValueError("maxSlots는 1 또는 2여야 합니다")
        if slots is not None and not 1 <= len(set(slots)) == len(slots) <= max_slots:
            raise ValueError(
                "slots는 maxSlots 이내의 중복 없는 슬롯 이름 배열이어야 합니다"
            )

        previews: dict[str, dict[str, Any]] = {}
        rows: dict[str, dict[str, Any]] = {}
        candidates: list[str] = []
        with self.use_engine(
            session, expected_revision=expected_revision, revalidate=revalidate
        ) as engine:
            revision = session.history.revision
            version = session.summary_cache["treeVersion"]
            if slots is None:
                first = engine.preview_item(raw, no_input_cache=no_input_cache)
                candidates = first["candidateSlots"]
                previews[first["slot"]] = first
                # 반지나 쌍수 가능한 한손무기(Weapon 1/2 쌍)는 두 슬롯을 함께 비교한다.
                is_dual_weapon = len(candidates) >= 2 and frozenset(candidates[:2]) in (
                    frozenset({"Weapon 1", "Weapon 2"}),
                    frozenset({"Weapon 1 Swap", "Weapon 2 Swap"}),
                )
                slots = (
                    candidates[:max_slots]
                    if first["item"]["type"] == "Ring" or is_dual_weapon
                    else [first["slot"]]
                )
            for slot in slots:
                if slot in previews:
                    continue
                try:
                    parsed = engine.preview_item(
                        raw, slot, no_input_cache=no_input_cache
                    )
                except EngineCommandError as exc:
                    if exc.code not in {"invalid_slot", "invalid_item"}:
                        raise
                    rows[slot] = _slot_error(slot, exc.code)
                    if not candidates and isinstance(exc.details, dict):
                        candidates = exc.details.get("candidateSlots", [])
                else:
                    previews[slot] = parsed
                    candidates = parsed["candidateSlots"]

            simulated: list[str] = []
            fallback: list[str] = []
            for slot, parsed in previews.items():
                verify_clipboard_runes(rune_lines, parsed["item"])
                if _needs_equipped_item(parsed):
                    fallback.append(slot)
                else:
                    simulated.append(slot)
            if simulated:
                if revalidate:
                    revalidate()
                comparison = engine.what_if(
                    [{"item": {"slot": slot, "raw": raw}} for slot in simulated],
                    stats=_SLOT_STATS,
                    per_case_status=True,
                    no_input_cache=no_input_cache,
                )
                base = comparison["base"]["stats"]
                for slot, result in zip(simulated, comparison["results"], strict=True):
                    refusal = case_refusal(
                        result,
                        expected={
                            "invalid_slot",
                            "invalid_item",
                            "unsupported_what_if",
                        },
                    )
                    if refusal is None:
                        rows[slot] = _slot_result(previews[slot], base, result["stats"])
                    elif result["code"] == "unsupported_what_if":
                        fallback.append(slot)
                    else:
                        rows[slot] = _slot_error(slot, result["code"])
            if fallback:
                snapshot = _ItemSnapshot.capture(session, engine)
                if not simulated:
                    base = engine.evaluate(_SLOT_STATS)["stats"]

        if fallback:
            if revalidate:
                revalidate()
            with self._comparison_worker(session) as worker:
                for slot in fallback:
                    if revalidate:
                        revalidate()
                    snapshot.restore(worker)
                    try:
                        changed = worker.equip(slot, raw=raw)
                    except EngineCommandError as exc:
                        if exc.code not in {"invalid_slot", "invalid_item"}:
                            raise
                        rows[slot] = _slot_error(slot, exc.code)
                    else:
                        after = worker.evaluate(_SLOT_STATS)["stats"]
                        rows[slot] = _slot_result(previews[slot], base, after, changed)
        response = {
            "game": session.game,
            "revision": revision,
            "treeVersion": version,
            "candidateSlots": candidates,
            "results": [rows[slot] for slot in slots],
        }
        unsupported = dict.fromkeys(
            line
            for parsed in previews.values()
            for line in parsed["item"]["unsupportedLines"]
        )
        if unsupported:
            response["unsupportedLines"] = list(unsupported)
        return _clean_json(response)

    def _add_rune_tooltip_data(
        self, game: GameId, choices: Iterable[dict[str, Any]]
    ) -> None:
        """검색 엔진의 숫자 제한을 웹 응답에서만 도감과 같은 툴팁 문구로 바꾼다."""
        for rune in choices:
            rune["iconUrl"] = self._item_assets.rune_icon_url(game, rune["name"])
            limit = rune.get("limit")
            if type(limit) is int:
                rune["limit"] = f"Limited to: {limit}"
            elif not isinstance(limit, str) or not limit:
                rune.pop("limit", None)

    def slot_detail(self, session: WebSession, slot: str) -> dict[str, Any]:
        """Read the equipped item and its socketable choices from one build state."""
        with self.use_engine(session) as engine:
            detail = engine.get_item(slot)
            available: dict[str, Any] = (
                engine.runes(slot=slot)
                if engine.profile.has_runes
                else {"sockets": 0, "runes": []}
            )
        if (item := detail.get("item")) is not None:
            self.add_item_icons(session.game, (item,))
        self._add_rune_tooltip_data(session.game, available["runes"])
        result = {"slot": detail, "availableRunes": available}
        if "slotMeta" in detail:
            result["slotMeta"] = detail["slotMeta"]
        return _clean_json(result)

    def character_runes(
        self, session: WebSession, *, choices: bool = True
    ) -> dict[str, Any]:
        """PoE 2 캐릭터 문신 룬 슬롯(Runic Meridians)과 슬롯별 장착 가능 룬 목록을 조회한다."""
        with self.use_engine(session) as engine:
            data = engine.character_runes(choices=choices)
        for slot in data.get("slots", ()):
            rune_name = slot.get("rune")
            slot["iconUrl"] = (
                self._item_assets.rune_icon_url(session.game, rune_name)
                if rune_name
                else None
            )
            self._add_rune_tooltip_data(session.game, slot.get("choices", ()))
        return _clean_json(data)

    def slot_bases(self, session: WebSession, slot: str) -> dict[str, Any]:
        """Project native legal crafting bases, unique items and offhand metadata."""
        with self.use_engine(session) as engine:
            bases = engine.item_bases(slot)
            uniques = engine.uniques(slot=slot)
            result: dict[str, Any] = {"bases": bases, "uniques": uniques}
            if slot in ("Weapon 2", "Weapon 2 Swap", "Weapon 2 Set 3"):
                result["slotMeta"] = engine.get_item(slot)["slotMeta"]
        for base in bases:
            base.setdefault("weaponForm", None)
        self.add_item_icons(session.game, (*bases, *uniques))
        return _clean_json(result)

    def snapshot_state(self, session: WebSession) -> dict[str, Any]:
        """웹 PoB 5대 탭 렌더링에 필요한 전체 빌드 상태를 한 번에 직렬화한다."""
        with self.use_engine(session) as engine:
            state = self._native_state(session, engine)
        return self._state_with_icons(session.game, state)

    @staticmethod
    def _state_blob_storage_key(
        game: GameId, tree_ver: str, observed_content: _TreeStamp, session_name: str
    ) -> str:
        """SQLite 영속 상태 캐시 무효화 키(스키마·게임·트리 지문·빌드명 포함)를 계산한다."""
        raw = json.dumps(
            [
                _STATE_BLOB_SCHEMA_VERSION,
                game,
                tree_ver,
                list(observed_content),
                session_name,
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        return sha256(raw).hexdigest()

    def _store_state_blob_locked(
        self,
        session: WebSession,
        tree_ver: str,
        observed_content: _TreeStamp,
        blob: _EncodedBlob,
    ) -> None:
        cache_key = (
            session.session_id,
            session.history.revision,
            observed_content,
            session.name,
        )
        with self._lock:
            self._state_blob_cache[cache_key] = blob
            self._state_blob_cache.move_to_end(cache_key)
            while len(self._state_blob_cache) > _MAX_STATE_BLOB_CACHE:
                self._state_blob_cache.popitem(last=False)
        if self._store is not None:
            storage_key = self._state_blob_storage_key(
                session.game, tree_ver, observed_content, session.name
            )
            try:
                self._store.put_state_blob(
                    session.session_id,
                    revision=session.history.revision,
                    cache_key=storage_key,
                    etag=blob.etag,
                    gzipped=blob.gzipped,
                )
            except Exception:
                _LOG.debug(
                    "Could not persist state blob cache for %s",
                    session.session_id,
                    exc_info=True,
                )

    def get_session_state_blob(self, session: WebSession) -> _EncodedBlob:
        """읽기 전용 GET 세션 상태를 RAM·SQLite 캐시로 서빙해 재시작 후 공유 빌드 조회도 워커 없이 처리한다."""
        with session.lock:
            if session.closed:
                raise KeyError(f"세션을 찾을 수 없습니다: {session.session_id}")
            tree_ver = str(session.summary_cache.get("treeVersion") or "")
            clean_live = (
                session.engine is None
                or session.saved_engine_revision == session.engine.revision
            )
            if tree_ver and clean_live and not session.has_uncommitted_snapshot:
                observed = _observe_tree(session.game, tree_ver)
                if (
                    session.engine is None
                    or session.engine_tree_stamp == observed.content
                ):
                    cache_key = (
                        session.session_id,
                        session.history.revision,
                        observed.content,
                        session.name,
                    )
                    with self._lock:
                        cached = self._state_blob_cache.get(cache_key)
                        if cached is not None:
                            self._state_blob_cache.move_to_end(cache_key)
                            return cached
                    # RAM 캐시 미스(예: 배포·재시작 직후) 시 현재 트리 지문(observed.content)이 일치하는 SQLite 캐시만 사용한다.
                    if self._store is not None:
                        storage_key = self._state_blob_storage_key(
                            session.game, tree_ver, observed.content, session.name
                        )
                        stored = self._store.get_state_blob(
                            session.session_id,
                            revision=session.history.revision,
                            cache_key=storage_key,
                        )
                        if stored is not None:
                            etag, gz = stored
                            try:
                                raw = gzip.decompress(gz)
                                restored_blob = _EncodedBlob(
                                    etag=etag, raw=raw, gzipped=gz
                                )
                            except OSError:
                                restored_blob = None
                            if restored_blob is not None:
                                with self._lock:
                                    self._state_blob_cache[cache_key] = restored_blob
                                    self._state_blob_cache.move_to_end(cache_key)
                                    while (
                                        len(self._state_blob_cache)
                                        > _MAX_STATE_BLOB_CACHE
                                    ):
                                        self._state_blob_cache.popitem(last=False)
                                return restored_blob
            state = self.snapshot_state(session)
            blob = _encode_blob(state)
            tree_ver = str(state["summary"].get("treeVersion") or "")
            clean_after = (
                session.engine is None
                or session.saved_engine_revision == session.engine.revision
            )
            if tree_ver and clean_after and not session.has_uncommitted_snapshot:
                observed = _observe_tree(session.game, tree_ver)
                if session.engine_tree_stamp == observed.content:
                    self._store_state_blob_locked(
                        session, tree_ver, observed.content, blob
                    )
            return blob

    def _initial_state(
        self, opening: AbstractContextManager[tuple[WebSession, Engine]]
    ) -> dict[str, Any]:
        with opening as (session, engine):
            state = self._native_state(session, engine)
        result = self._state_with_icons(session.game, state)
        # 생성·임포트 직후 상태도 영속 캐시에 적재해 배포·재시작 후 첫 공유 링크 조회 지연을 없앤다.
        with session.lock:
            tree_ver = str(result["summary"].get("treeVersion") or "")
            if tree_ver and not session.closed and not session.has_uncommitted_snapshot:
                observed = _observe_tree(session.game, tree_ver)
                if observed.matches(session.saved_tree_stamp):
                    self._store_state_blob_locked(
                        session, tree_ver, observed.content, _encode_blob(result)
                    )
        return result

    def _native_state(self, session: WebSession, e: Engine) -> dict[str, Any]:
        summary = e.summary()
        eval_all = e.evaluate("all")
        session.summary_cache = _cached_summary(summary, eval_all["stats"])
        skills = e.get_skills(include_tooltips=True, include_support_state=True)
        slots = e.item_slots()
        config = e.get_config(include_view=True)
        allocated_tree = e.allocated_tree()
        alloc_nodes = allocated_tree["nodes"]
        prof = describe(e)
        findings = judge(prof)

        allocated_ids = sorted(n["id"] for n in alloc_nodes)
        mastery_selections = {
            str(n["id"]): n["selectedEffect"]
            for n in alloc_nodes
            if n.get("selectedEffect") is not None
        }
        # 할당된 노드의 무기 세트만 담는다. Manifold Master 해제로 잠긴(할당이 풀린)
        # 세트 배정은 dormantWeaponSets로 따로 내보낸다.
        weapon_sets = {
            str(n["id"]): int(n["allocMode"])
            for n in alloc_nodes
            if n.get("allocMode") in (1, 2, 3)
        }
        weapon_set_state: dict[str, Any] = {}
        character_runes: dict[str, Any] | None = None
        if e.game == "poe2":
            # PoE 2 엔진 계약이 보장하는 키라 기본값 없이 읽는다.
            weapon_set_state = {
                "dormantWeaponSets": allocated_tree["dormantWeaponSets"],
                "weaponSetCount": summary["weaponSetCount"],
            }
            character_runes = e.character_runes(choices=False)
        attribute_choices = {
            str(n["id"]): {
                "name": n["name"],
                "icon": n.get("icon"),
                "stats": list(n.get("stats") or ()),
            }
            for n in alloc_nodes
            if n.get("isAttribute")
        }
        variant_choices = {
            str(n["id"]): {
                "effectId": int(n["variantEffect"]),
                "name": n["name"],
                "icon": n.get("icon"),
                "stats": list(n.get("stats") or ()),
            }
            for n in alloc_nodes
            if n.get("variantEffect") is not None
        }
        has_dynamic = bool(summary.get("hasDynamicNodes")) or any(
            nid >= 0x10000 for nid in allocated_ids
        )

        raw_warnings = list(eval_all.get("warnings", ()))
        blocking = blocking_warnings(raw_warnings)
        advice = [w for w in raw_warnings if w not in blocking]
        unmodelled_map = prof.get("unmodelled", {})
        summary = {
            **summary,
            "measurability": summarize_build_measurability(unmodelled_map).to_dict(),
        }

        return {
            "sessionId": session.session_id,
            "history": session.history.view(),
            "presets": self._read_presets(session, e),
            "game": e.game,
            "profile": {
                "equipmentSlots": list(e.profile.equipment_slots),
                "flaskSlots": list(e.profile.flask_slots),
                "charmSlots": list(e.profile.charm_slots),
                "coinSlots": list(e.profile.coin_slots),
                "hasClusters": e.profile.has_clusters,
                "hasSpirit": e.profile.has_spirit,
                "hasRunes": e.profile.has_runes,
                "hasBloodline": e.profile.has_bloodline,
                "equipmentLinksSkills": e.profile.equipment_links_skills,
                "maxSupports": e.profile.max_supports,
            },
            "summary": summary,
            "mainSkill": eval_all.get("mainSkill", {}),
            "stats": eval_all.get("stats", {}),
            "warnings": {"blocking": blocking, "advice": advice},
            "validation": {
                "canBePlayedAsCalculated": not any(
                    f.weight == "error" for f in findings
                ),
                "findings": [asdict(f) for f in findings],
                "assumptions": prof.get("assumptions", []),
                "unmodelled": prof.get("unmodelled", {}),
                "emptySlots": prof.get("emptySlots", []),
                "charms": prof.get("charms", []),
            },
            "skills": skills,
            "slots": slots,
            **(
                {"characterRunes": character_runes}
                if character_runes is not None
                else {}
            ),
            "tree": {
                "treeVersion": summary.get("treeVersion"),
                "allocatedIds": allocated_ids,
                "masterySelections": mastery_selections,
                "weaponSets": weapon_sets,
                **weapon_set_state,
                "attributeChoices": attribute_choices,
                "variantChoices": variant_choices,
                "activeWeaponSet": summary.get("activeWeaponSet", 1),
                "hasDynamicNodes": has_dynamic,
                "points": summary.get("points", {}),
            },
            "config": config,
        }

    def _state_with_icons(self, game: GameId, state: dict[str, Any]) -> dict[str, Any]:
        self.add_item_icons(
            game,
            (slot["item"] for slot in state["slots"] if slot.get("item") is not None),
        )
        for group in state["skills"]["groups"]:
            for gem in group["gems"]:
                gem["iconUrl"] = self._item_assets.gem_icon_url(game, gem)
        if char_runes := state.get("characterRunes"):
            for slot in char_runes.get("slots", ()):
                rune_name = slot.get("rune")
                slot["iconUrl"] = (
                    self._item_assets.rune_icon_url(game, rune_name)
                    if rune_name
                    else None
                )
        return _clean_json(state)

    def get_session_xml_if_loaded(self, session_id: str) -> str | None:
        """현재 메모리에 적재된 세션의 최신 저장 XML을 디스크 재조회 없이 반환한다."""
        with self._lock:
            session = self._sessions.get(session_id)
        if session is not None:
            with session.lock:
                if not session.closed and isinstance(session.xml, str) and session.xml:
                    return session.xml
        if self._store is not None:
            blob = self._store.load_snapshot_bytes(session_id)
            if blob:
                try:
                    import zlib

                    obj = json.loads(zlib.decompress(blob).decode("utf-8"))
                    xml_text = obj.get("xml") if isinstance(obj, dict) else None
                    if isinstance(xml_text, str):
                        return xml_text
                except (zlib.error, ValueError, UnicodeDecodeError):
                    return None
        return None

    def audit_recent_session_anomalies(
        self, *, game: str = "poe2", limit: int = 200
    ) -> dict[str, Any]:
        """최근 저장된 빌드들의 무기 누락·주 스킬 비활성·무기세트 전환 이상을 감사한다."""
        if game not in ("all", "poe1", "poe2"):
            raise ValueError("지원하지 않는 게임 필터입니다")
        bounded_limit = max(20, min(300, int(limit)))
        game_filter = None if game == "all" else game
        if self._store is not None:
            rows = self._store.recent_sessions_for_audit(
                game=game_filter, limit=bounded_limit
            )
            store = self._store
            return audit_session_rows_for_anomalies(
                rows,
                fetch_snapshot=store.load_snapshot_bytes,
            )

        # 저장소 없이 메모리 모드(테스트 등)로 동작할 때는 워커를 기동하지 않고
        # 이미 캐시된 현재 revision·트리·이름 일치 _state_blob_cache 항목만 스캔한다.
        import zlib

        with self._lock:
            sessions = list(self._sessions.values())
            cached_blobs = list(self._state_blob_cache.items())
        mem_rows: list[dict[str, Any]] = []
        mem_snapshots: dict[str, bytes] = {}
        for s in sorted(sessions, key=lambda item: item.updated_at, reverse=True):
            with s.lock:
                if s.closed or (game_filter and s.game != game_filter):
                    continue
                tree_ver = str(s.summary_cache.get("treeVersion") or "")
                expected_stamp = s.engine_tree_stamp
                if expected_stamp is None:
                    if tree_ver:
                        observed = _observe_tree(s.game, tree_ver)
                        if not observed.matches(s.saved_tree_stamp):
                            continue
                        expected_stamp = observed.content
                    else:
                        expected_stamp = s.saved_tree_stamp
                blob: _EncodedBlob | None = None
                for key, cand in reversed(cached_blobs):
                    sid_k, rev_k, stamp_k, name_k = key
                    if (
                        sid_k == s.session_id
                        and rev_k == s.history.revision
                        and name_k == s.name
                        and stamp_k == expected_stamp
                    ):
                        blob = cand
                        break
                if blob is None:
                    continue
                mem_rows.append(
                    {
                        "session_id": s.session_id,
                        "game": s.game,
                        "created_at": s.created_at,
                        "updated_at": s.updated_at,
                        "summary": dict(s.summary_cache),
                        "state_gzip": blob.gzipped,
                    }
                )
                if isinstance(s.xml, str) and s.xml:
                    mem_snapshots[s.session_id] = zlib.compress(
                        json.dumps(
                            {"xml": s.xml, "history": s.history.record()}
                        ).encode("utf-8"),
                        1,
                    )
                if len(mem_rows) >= bounded_limit:
                    break
        return audit_session_rows_for_anomalies(
            mem_rows,
            fetch_snapshot=mem_snapshots.get,
        )
