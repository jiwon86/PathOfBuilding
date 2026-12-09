"""웹 PoB 인터랙티브 세션 관리, 정적 카탈로그/트리 레이아웃 캐시 및 스냅샷 직렬화."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Iterator
from uuid import uuid4

from pob_ai.engine import (
    Engine,
    EngineError,
    blocking_warnings,
    default_poe2_repo_root,
    resolve_repo_root,
)
from pob_ai.games import GameId
from pob_ai.validate import describe, judge

from .combat_presets import CONFIG_PRESETS
from .item_assets import ItemAssets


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


def has_poe2_checkout() -> bool:
    """로컬에 PoB2 헤드리스 체크아웃이 준비되어 있는지 확인한다."""
    return (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()


def _configured_worker_limit() -> int:
    """POB_AI_MAX_WORKERS 환경변수 기반 프로세스 워커 상한을 조회한다."""
    raw = os.environ.get("POB_AI_MAX_WORKERS")
    if raw is not None and raw.isascii() and raw.isdecimal():
        return max(1, min(12, int(raw)))
    return min(4, max(1, (os.cpu_count() or 1) // 4))


_FileStamp = tuple[int, int, int, int] | None
_TreeStamp = tuple[_FileStamp, ...]
_TREE_CHANGED = "패시브 트리 파일이 변경됐습니다. 다시 요청하세요."


def _file_stamp(path: Path) -> _FileStamp:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino


def _tree_data_stamp(game: GameId, tree_version: str) -> _TreeStamp:
    """Identify the installed version table and files a native tree depends on."""
    src = resolve_repo_root(game=game) / "src"
    tree_dir = src / "TreeData" / tree_version
    return (
        _file_stamp(src / "GameVersions.lua"),
        *(
            _file_stamp(tree_dir / name)
            for name in ("tree.lua", "tree.json", "sprites.lua")
        ),
    )


def _game_versions_stamp(game: GameId) -> _FileStamp:
    return _file_stamp(resolve_repo_root(game=game) / "src" / "GameVersions.lua")


def _initial_tree_stamp(
    game: GameId, tree_version: str, versions_before_boot: _FileStamp
) -> _TreeStamp:
    stamp = _tree_data_stamp(game, tree_version)
    if stamp[0] != versions_before_boot:
        raise EngineError(_TREE_CHANGED)
    return stamp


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
    engine: Engine | None = None
    summary_cache: dict[str, Any] = field(default_factory=dict)
    engine_tree_stamp: _TreeStamp | None = None
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def touch(self) -> None:
        self.updated_at = time.time()


class WebSessionManager:
    """워커 예산(`WorkerBudget`)을 존중하며 PoB 세션을 XML 패시베이션 LRU로 관리한다."""

    def __init__(
        self,
        *,
        max_sessions: int = 3,
        engine_factory: Callable[[GameId], Engine] | None = None,
        item_assets: ItemAssets | None = None,
    ) -> None:
        self._max_sessions = max(1, max_sessions)
        self._engine_factory = engine_factory or (
            lambda game: Engine(game=game, workers=1)
        )
        self._item_assets = item_assets if item_assets is not None else ItemAssets()
        self._sessions: OrderedDict[str, WebSession] = OrderedDict()
        self._lock = threading.RLock()
        self._layout_cache: dict[
            tuple[GameId, str], tuple[_TreeStamp, dict[str, Any]]
        ] = {}
        self._base_layout_cache: dict[
            GameId, tuple[str, _TreeStamp, dict[str, Any]]
        ] = {}
        self._catalogue_cache: dict[GameId, dict[str, Any]] = {}
        self._catalogue_locks = {"poe1": threading.Lock(), "poe2": threading.Lock()}

    def _effective_live_cap(self, *, reserve: int = 0) -> int:
        """예약 워커 수를 제외한 동시 활성 세션 엔진 상한을 계산한다."""
        worker_cap = max(1, _configured_worker_limit())
        budget_cap = max(0, worker_cap - reserve)
        return min(self._max_sessions, budget_cap)

    def _passivate_one_lru(self, *, exclude_sid: str | None = None) -> bool:
        """가장 오래된 유휴 활성 세션 1건의 XML을 보존하고 엔진 워커를 반납한다."""
        with self._lock:
            candidates = [
                s
                for sid, s in self._sessions.items()
                if sid != exclude_sid and s.engine is not None
            ]
        # 1차: 현재 요청이 실행 중이지 않은(락 즉시 획득 가능) 세션 우선 반납
        for cand in candidates:
            if not cand.lock.acquire(blocking=False):
                continue
            try:
                if cand.engine is not None:
                    self._passivate_locked(cand)
                    return True
            finally:
                cand.lock.release()
        # 2차: 모두 사용 중이면 가장 오래된 세션의 작업 완료를 기다려 안전 반납
        for cand in candidates:
            with cand.lock:
                if cand.engine is not None:
                    self._passivate_locked(cand)
                    return True
        return False

    def _passivate_locked(
        self, session: WebSession, *, require_snapshot: bool = False
    ) -> None:
        """`session.lock`을 보유한 상태에서 최신 XML을 저장하고 엔진을 닫는다."""
        eng = session.engine
        if eng is None:
            return
        try:
            session.xml = eng.save_xml()
            session.summary_cache = dict(eng.summary())
        except Exception:
            if require_snapshot:
                raise
        session.engine = None
        session.engine_tree_stamp = None
        try:
            eng.close()
        except Exception:
            if require_snapshot:
                raise

    def release_worker_slot(
        self, *, reserve: int = 1, exclude_sid: str | None = None
    ) -> None:
        """신규 엔진 기동 전 활성 세션 엔진 수를 줄여 WorkerBudget 대기를 방지한다."""
        cap = self._effective_live_cap(reserve=reserve)
        while True:
            with self._lock:
                live_count = sum(
                    1
                    for sid, s in self._sessions.items()
                    if sid != exclude_sid and s.engine is not None
                )
            if live_count <= cap:
                return
            if not self._passivate_one_lru(exclude_sid=exclude_sid):
                return

    @contextmanager
    def use_engine(self, session: WebSession) -> Iterator[Engine]:
        """세션 락을 보유한 채 활성 엔진을 보장하고 반환한다(패시베이션 시 자동 복원)."""
        with session.lock:
            if session.engine is None:
                self.release_worker_slot(reserve=1, exclude_sid=session.session_id)
                version = str(session.summary_cache["treeVersion"])
                stamp = _tree_data_stamp(session.game, version)
                engine = self._engine_factory(session.game)
                try:
                    summary = engine.load_xml(session.xml, session.name)
                    if summary["treeVersion"] != version:
                        raise EngineError(
                            f"세션의 패시브 트리 버전 {version}을(를) 다시 열지 못했습니다"
                        )
                    if _tree_data_stamp(session.game, version) != stamp:
                        raise EngineError(_TREE_CHANGED)
                except Exception:
                    engine.close()
                    raise
                session.engine = engine
                session.engine_tree_stamp = stamp
            with self._lock:
                if session.session_id in self._sessions:
                    self._sessions.move_to_end(session.session_id)
            session.touch()
            yield session.engine

    def create_from_xml(
        self, xml_text: str, *, game: GameId, name: str = "Imported Build"
    ) -> WebSession:
        """디코딩된 XML로 새 웹 PoB 세션을 열고 즉시 로드한다."""
        self.release_worker_slot(reserve=1)
        versions_stamp = _game_versions_stamp(game)
        engine = self._engine_factory(game)
        try:
            engine.load_xml(xml_text, name)
            saved_xml = engine.save_xml()
            summary = dict(engine.summary())
            stamp = _initial_tree_stamp(
                game, str(summary["treeVersion"]), versions_stamp
            )
        except Exception:
            engine.close()
            raise
        sid = uuid4().hex[:12]
        session = WebSession(
            session_id=sid,
            name=name,
            game=game,
            xml=saved_xml,
            engine=engine,
            summary_cache=summary,
            engine_tree_stamp=stamp,
        )
        with self._lock:
            self._sessions[sid] = session
        return session

    def create_new(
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
    ) -> WebSession:
        """빈 캐릭터 시드로 새 웹 PoB 세션을 생성한다."""
        self.release_worker_slot(reserve=1)
        versions_stamp = _game_versions_stamp(game)
        engine = self._engine_factory(game)
        try:
            engine.new_build(name)
            engine.set_class(class_name, ascendancy, bloodline)
            engine.set_level(level)
            groups = [*([] if main_skill is None else [main_skill]), *(other_skills or [])]
            if groups:
                engine.set_skills(groups)
            saved_xml = engine.save_xml()
            summary = dict(engine.summary())
            stamp = _initial_tree_stamp(
                game, str(summary["treeVersion"]), versions_stamp
            )
        except Exception:
            engine.close()
            raise
        sid = uuid4().hex[:12]
        session = WebSession(
            session_id=sid,
            name=name,
            game=game,
            xml=saved_xml,
            engine=engine,
            summary_cache=summary,
            engine_tree_stamp=stamp,
        )
        with self._lock:
            self._sessions[sid] = session
        return session

    def get(self, session_id: str) -> WebSession:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError(f"세션을 찾을 수 없습니다: {session_id}")
            self._sessions.move_to_end(session_id)
            session.touch()
            return session

    def rename(self, session: WebSession, name: str) -> None:
        """Keep the live display name and the metadata used to reopen the XML in sync."""
        with self.use_engine(session) as engine:
            session.summary_cache = engine.set_name(name)
            session.name = session.summary_cache["name"]

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._sessions.values())
        rows: list[dict[str, Any]] = []
        for s in items:
            with s.lock:
                if s.engine is not None:
                    summary = dict(s.engine.summary())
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

    def close_session(self, session_id: str) -> bool:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is None:
            return False
        with session.lock:
            if session.engine is not None:
                try:
                    session.engine.close()
                finally:
                    session.engine = None
        return True

    def close_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for s in sessions:
            with s.lock:
                if s.engine is not None:
                    try:
                        s.engine.close()
                    except Exception:
                        pass
                    finally:
                        s.engine = None

    def _native_catalogue(self, game: GameId) -> dict[str, Any]:
        """Share one native catalogue between the editor and its translations."""
        with self._catalogue_locks[game]:
            with self._lock:
                cached = self._catalogue_cache.get(game)
            if cached is not None:
                return cached
            self.release_worker_slot(reserve=1)
            with self._engine_factory(game) as engine:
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
            with self._lock:
                self._catalogue_cache[game] = data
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

    def cached_character_classes(self, game: GameId) -> dict[str, Any] | None:
        """Read native class metadata already loaded by the game's catalogue."""
        with self._lock:
            cached = self._catalogue_cache.get(game)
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

    def get_session_tree_layout(
        self, session: WebSession, *, include_dynamic: bool = False
    ) -> dict[str, Any]:
        """Read the session's saved tree version from its current installed data."""
        with session.lock:
            tree_ver = str(session.summary_cache["treeVersion"])
            key = (session.game, tree_ver)
            stamp = _tree_data_stamp(*key)
            if session.engine is not None and session.engine_tree_stamp != stamp:
                self._passivate_locked(session, require_snapshot=True)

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

    def add_item_icons(self, game: GameId, items: Iterable[dict[str, Any]]) -> None:
        """Attach local artwork URLs to native item and catalogue rows."""
        for item in items:
            item["iconUrl"] = self._item_assets.icon_url(game, item)

    def snapshot_state(self, session: WebSession) -> dict[str, Any]:
        """웹 PoB 5대 탭 렌더링에 필요한 전체 빌드 상태를 한 번에 직렬화한다."""
        with self.use_engine(session) as e:
            summary = e.summary()
            session.summary_cache = dict(summary)
            eval_all = e.evaluate("all")
            skills = e.get_skills(include_tooltips=True, include_support_state=True)
            slots = e.item_slots()
            config = e.get_config(include_view=True)
            alloc_nodes = e.nodes(allocated=True)
            prof = describe(e)
            findings = judge(prof)

            allocated_ids = sorted(n["id"] for n in alloc_nodes)
            mastery_selections = {
                str(n["id"]): n["masteryEffect"]
                for n in alloc_nodes
                if n.get("masteryEffect") is not None
            }
            weapon_sets = {
                str(n["id"]): int(n["allocMode"])
                for n in alloc_nodes
                if n.get("allocMode") in (1, 2)
            }
            attribute_choices = {
                str(n["id"]): {
                    "name": n["name"],
                    "icon": n.get("icon"),
                    "stats": list(n.get("stats") or ()),
                }
                for n in alloc_nodes
                if n.get("isAttribute")
            }
            has_dynamic = any(nid >= 0x10000 for nid in allocated_ids)

            raw_warnings = list(eval_all.get("warnings", ()))
            blocking = blocking_warnings(raw_warnings)
            advice = [w for w in raw_warnings if w not in blocking]

            state = {
                "sessionId": session.session_id,
                "game": e.game,
                "profile": {
                    "equipmentSlots": list(e.profile.equipment_slots),
                    "flaskSlots": list(e.profile.flask_slots),
                    "charmSlots": list(e.profile.charm_slots),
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
                "tree": {
                    "treeVersion": summary.get("treeVersion"),
                    "allocatedIds": allocated_ids,
                    "masterySelections": mastery_selections,
                    "weaponSets": weapon_sets,
                    "attributeChoices": attribute_choices,
                    "activeWeaponSet": summary.get("activeWeaponSet", 1),
                    "hasDynamicNodes": has_dynamic,
                    "points": summary.get("points", {}),
                },
                "config": config,
            }
            session.touch()
        self.add_item_icons(
            session.game, (slot["item"] for slot in slots if "item" in slot)
        )
        for group in skills["groups"]:
            for gem in group["gems"]:
                gem["iconUrl"] = self._item_assets.gem_icon_url(session.game, gem)
        return _clean_json(state)
