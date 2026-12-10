"""Shared fixtures. The tests drive the real Path of Building engine; nothing is mocked."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root, default_repo_root
from pob_ai.games import GameId
from pob_ai.validate import describe

from . import real_characters
from .complete_build import CompleteBuild, assemble
from .ladder_site import LadderSite

ARC_LINKS = [
    {"name": "Arc"},
    {"name": "Spell Echo"},
    {"name": "Controlled Destruction"},
    {"name": "Added Lightning Damage"},
]


_HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
_TESTS_ROOT = Path(__file__).resolve().parent
_SLOW_DIRS = frozenset({"search", "improve", "discover", "agent", "companion"})
_SLOW_ROOT_FILES = frozenset(
    {"test_poe2_search.py", "test_poe2_discover.py", "test_poe2_agent.py"}
)
_SLOW_ENGINE_FILES = frozenset({"test_lossless_speedup.py"})
_WEB_ROOT_PREFIXES = (
    "test_web_",
    "test_admin_",
    "test_feedback_",
    "test_i18n_",
    "test_localization",
    "test_keyword",
    "test_sin_",
    "test_item_assets",
    "test_tree_asset",
    "test_session_store",
    "test_share_build_import",
    "test_config_i18n",
)


_SHARED_ENGINE_FIXTURES = frozenset(
    {
        "shared_engine",
        "engine",
        "witch",
        "veteran",
        "complete_build",
        "described",
        "shared_poe2_engine",
        "poe2_engine",
        "engine_for_game",
    }
)


class _SharedEnginePool:
    """테스트 간에는 최대 1개의 유휴 공유 엔진만 유지해 워커 상한(primary_limit=2) 교착을 차단한다.

    한 테스트가 `engine`(PoE 1)과 `poe2_engine`(PoE 2)을 동시에 요청하면 활성 참조 카운트 덕분에
    두 엔진이 모두 살아있으며, 테스트가 끝나면 유휴 엔진을 최대 1개로 정리한다.
    독립 엔진/TestClient 테스트 진입 전에는 유휴 슬롯을 즉시 회수한다.
    """

    def __init__(self) -> None:
        self._engines: dict[GameId, Engine] = {}
        self._active_refs: dict[GameId, int] = {"poe1": 0, "poe2": 0}
        self._last_game: GameId | None = None
        self._last_module: Path | None = None

    def _close_game(self, game: GameId) -> None:
        eng = self._engines.pop(game, None)
        if eng is not None and not eng.closed:
            eng.close()

    def _trim_idle(self, *, keep: GameId | None) -> None:
        for game in list(self._engines):
            if game != keep and self._active_refs[game] == 0:
                self._close_game(game)

    def acquire(self, game: GameId) -> Engine:
        if game == "poe2" and not _HAS_POE2:
            pytest.skip("PathOfBuilding-PoE2 checkout required")
        self._trim_idle(keep=game)
        eng = self._engines.get(game)
        if eng is not None and eng.closed:
            self._engines.pop(game, None)
            eng = None
        if eng is None:
            eng = Engine(game=game)
            self._engines[game] = eng
        self._last_game = game
        return eng

    @contextmanager
    def checkout(self, game: GameId) -> Iterator[Engine]:
        eng = self.acquire(game)
        self._active_refs[game] += 1
        try:
            yield eng
        finally:
            self._active_refs[game] -= 1
            if len(self._engines) > 1:
                self._trim_idle(keep=self._last_game)

    def release(self) -> None:
        for game in list(self._engines):
            if self._active_refs[game] == 0:
                self._close_game(game)

    def close_all(self) -> None:
        for game in list(self._engines):
            self._close_game(game)

    def prepare_for_test(self, module_path: Path, fixturenames: set[str]) -> None:
        uses_shared = bool(_SHARED_ENGINE_FIXTURES & fixturenames)
        if not uses_shared and self._engines:
            # 독립 엔진/TestClient/모듈 픽스처(pair·toolbox 등) 진입 전에 유휴 슬롯 반환
            if (
                self._last_module != module_path
                or "tmp_path" in fixturenames
                or "monkeypatch" in fixturenames
            ):
                self.release()
        self._last_module = module_path


_PROCESS_ENGINE_POOL = _SharedEnginePool()


def _game_sort_bucket(item: pytest.Item) -> int:
    """모듈 내에서 순수 파이썬(0) -> PoE1(1) -> PoE2(2) 순으로 모아 게임 전환 횟수를 최대 1회로 줄인다."""
    callspec = getattr(item, "callspec", None)
    params = getattr(callspec, "params", {}) if callspec is not None else {}
    str_values = (
        {v for v in params.values() if isinstance(v, str)}
        if isinstance(params, dict)
        else set()
    )
    fnames = set(getattr(item, "fixturenames", ()))
    if (
        "poe2" in str_values
        or "poe2_engine" in fnames
        or "shared_poe2_engine" in fnames
    ):
        return 2
    if (
        "poe1" in str_values
        or "engine" in fnames
        or "shared_engine" in fnames
        or "witch" in fnames
        or "veteran" in fnames
    ):
        return 1
    return 0


def pytest_configure(config: pytest.Config) -> None:
    # pytest-xdist 병렬 워커 실행 시 호출자가 명시하지 않았으면 워커당 LuaJIT 상한을 3으로 제한
    # (reference + fast + isolated_copy 등 동시 주 엔진 3개 계약을 유지하면서 기본 4 대비 RAM 절감)
    if "PYTEST_XDIST_WORKER" in os.environ and "POB_AI_MAX_WORKERS" not in os.environ:
        os.environ["POB_AI_MAX_WORKERS"] = "3"


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    unsupported_os = sys.platform not in ("win32", "linux")
    skip_os = pytest.mark.skip(reason="the engine bridge supports Windows and Linux")
    slow_mark = pytest.mark.slow
    web_mark = pytest.mark.web
    engine_mark = pytest.mark.engine
    poe2_mark = pytest.mark.poe2

    module_order: dict[Path, int] = {}
    for item in items:
        if unsupported_os:
            item.add_marker(skip_os)
        item_path = Path(str(item.path)).resolve()
        if item_path not in module_order:
            module_order[item_path] = len(module_order)
        try:
            rel = item_path.relative_to(_TESTS_ROOT)
        except ValueError:
            continue
        parts = rel.parts
        top = parts[0] if parts else ""
        fname = parts[-1] if parts else ""
        if (
            top in _SLOW_DIRS
            or (len(parts) == 1 and fname in _SLOW_ROOT_FILES)
            or (top == "engine" and fname in _SLOW_ENGINE_FILES)
        ):
            item.add_marker(slow_mark)
        if top == "engine":
            item.add_marker(engine_mark)
        if len(parts) == 1 and fname.startswith(_WEB_ROOT_PREFIXES):
            item.add_marker(web_mark)
        if "poe2" in fname or fname in ("test_rune_sockets.py", "test_base_names.py"):
            item.add_marker(poe2_mark)

    # 모듈 순서는 유지하되 각 모듈 내부에서 같은 게임 엔진을 쓰는 테스트를 인접 정렬해 핑퐁 재부팅 방지
    items.sort(
        key=lambda item: (
            module_order[Path(str(item.path)).resolve()],
            _game_sort_bucket(item),
        )
    )


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    # module/package 스코프 독립 픽스처(pair, toolbox 등)가 열리기 전에 유휴 공유 엔진을 선제 회수한다.
    _PROCESS_ENGINE_POOL.prepare_for_test(
        Path(str(item.path)).resolve(),
        set(getattr(item, "fixturenames", ())),
    )


@pytest.fixture(scope="session")
def engine_pool() -> Iterator[_SharedEnginePool]:
    """세션당 최대 1개의 유휴 PoB 엔진을 재사용·회수하는 공용 풀 (모듈/세션 픽스처용)."""
    try:
        yield _PROCESS_ENGINE_POOL
    finally:
        _PROCESS_ENGINE_POOL.close_all()


@pytest.fixture
def release_shared_engines(engine_pool: _SharedEnginePool) -> Callable[[], None]:
    """공유 엔진으로 픽스처 XML을 만든 뒤 독립 엔진 2개 이상을 동시에 띄워야 하는 테스트용 명시 반환 헬퍼."""
    return engine_pool.close_all


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return default_repo_root()


@pytest.fixture
def shared_engine(engine_pool: _SharedEnginePool) -> Iterator[Engine]:
    """재사용되는 PoE 1 공유 엔진 (매 테스트마다 풀에서 살아있는 인스턴스 보장)."""
    with engine_pool.checkout("poe1") as eng:
        yield eng


@pytest.fixture
def engine(engine_pool: _SharedEnginePool) -> Iterator[Engine]:
    """The shared engine, holding a fresh empty build."""
    with engine_pool.checkout("poe1") as eng:
        eng.new_build()
        yield eng


@pytest.fixture
def shared_poe2_engine(engine_pool: _SharedEnginePool) -> Iterator[Engine]:
    """재사용되는 PoE 2 공유 엔진 (PoB2 체크아웃이 없으면 건너뜀)."""
    with engine_pool.checkout("poe2") as eng:
        yield eng


@pytest.fixture
def poe2_engine(engine_pool: _SharedEnginePool) -> Iterator[Engine]:
    """새 빈 빌드로 초기화된 공유 PoE 2 엔진."""
    with engine_pool.checkout("poe2") as eng:
        eng.new_build()
        yield eng


@pytest.fixture
def engine_for_game(
    engine_pool: _SharedEnginePool,
) -> Iterator[Callable[[GameId], Engine]]:
    """요청된 게임('poe1'/'poe2')에 맞는 공유 엔진을 반환한다."""
    checked_out: list[GameId] = []

    def _get(game: GameId) -> Engine:
        eng = engine_pool.acquire(game)
        if game not in checked_out:
            engine_pool._active_refs[game] += 1
            checked_out.append(game)
        eng.new_build()
        return eng

    try:
        yield _get
    finally:
        for game in checked_out:
            engine_pool._active_refs[game] -= 1
        if len(engine_pool._engines) > 1:
            engine_pool._trim_idle(keep=engine_pool._last_game)


@pytest.fixture
def witch(engine: Engine) -> Engine:
    """A level 90 Elementalist casting a four-link Arc and facing PoB's default (pinnacle boss) enemy."""
    engine.set_class("Witch", "Elementalist")
    engine.set_level(90)
    engine.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    return engine


@pytest.fixture(scope="session")
def complete_build(engine_pool: _SharedEnginePool) -> CompleteBuild:
    """A finished character on the latest tree, built once through the bridge (see complete_build.py)."""
    return assemble(engine_pool.acquire("poe1"))


@pytest.fixture
def veteran(engine: Engine, complete_build: CompleteBuild) -> Engine:
    """The shared engine holding the finished character, loaded from its saved XML."""
    engine.load_xml(complete_build.xml)
    return engine


@pytest.fixture(scope="session")
def described(engine_pool: _SharedEnginePool) -> dict[str, dict[str, Any]]:
    """The real characters of ``real_characters``, each described once by ``pob_ai.validate``."""
    eng = engine_pool.acquire("poe1")
    profiles = {}
    for name in real_characters.NAMES:
        eng.import_code(real_characters.code(name))
        profiles[name] = describe(eng)
    return profiles


@pytest.fixture(scope="session")
def ladder_site() -> Iterator[LadderSite]:
    """A stand-in for poe.ninja on this machine that knows the real characters."""
    site = LadderSite()
    yield site
    site.close()
