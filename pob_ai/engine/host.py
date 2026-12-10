"""Boots Path of Building's Lua engine inside the current process.

Only the worker process uses this module. Booting changes process-wide state: the working directory
becomes PoB's ``src/`` folder (the engine resolves everything relative to it for as long as it runs)
and Windows puts ``runtime/`` on the DLL search path. That is why the engine always gets a process of its own.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from .lua_runtime import LuaRuntime

_LUA_SOURCE_DIR = Path(__file__).with_name("lua")
_MODULE_PREFIX = "pob_ai"
_DISPATCH_FUNCTION = "__pob_ai_dispatch"
_REQUIRED_FILES = (
    Path("src", "HeadlessWrapper.lua"),
    Path("runtime", "lua", "dkjson.lua"),
)
_WINDOWS_RUNTIME = (
    Path("runtime", "lua51.dll"),
    Path("runtime", "zlib1.dll"),
)


class EngineHostError(RuntimeError):
    """The engine cannot be hosted here: unsupported platform or not a Path of Building checkout."""


def bridge_sources() -> dict[str, str]:
    """Lua source of every bridge module, keyed by the name it is required under."""
    sources: dict[str, str] = {}
    for path in sorted(_LUA_SOURCE_DIR.rglob("*.lua")):
        relative = path.relative_to(_LUA_SOURCE_DIR)
        if relative == Path("boot.lua"):
            continue
        module_name = ".".join((_MODULE_PREFIX, *relative.with_suffix("").parts))
        sources[module_name] = path.read_text(encoding="utf-8")
    return sources


class EngineHost:
    """Owns the Lua state that runs Path of Building."""

    def __init__(self, repo_root: Path, game: str) -> None:
        if game not in ("poe1", "poe2"):
            raise EngineHostError(f"the game must be 'poe1' or 'poe2' (got {game!r})")
        self._repo_root = Path(repo_root).resolve()
        self._game = game
        self._runtime: LuaRuntime | None = None
        self._zlib: ctypes.CDLL | None = None

    def boot(self) -> None:
        """Start Path of Building headlessly and install the bridge. Raises on any start-up failure."""
        if sys.platform not in ("win32", "linux"):
            raise EngineHostError(
                f"the engine bridge supports Windows and Linux (running on {sys.platform})"
            )
        required_files: tuple[Path, ...] = _REQUIRED_FILES
        if sys.platform == "win32":
            required_files += _WINDOWS_RUNTIME
        missing = [
            str(path)
            for path in required_files
            if not (self._repo_root / path).is_file()
        ]
        if missing:
            raise EngineHostError(
                f"{self._repo_root} is not a Path of Building checkout (missing: {', '.join(missing)})"
            )
        library: str | Path
        if sys.platform == "win32":
            runtime_dir = self._repo_root / "runtime"
            # Lua C modules in runtime/ import lua51.dll and their siblings by name.
            os.environ["PATH"] = (
                str(runtime_dir) + os.pathsep + os.environ.get("PATH", "")
            )
            os.add_dll_directory(str(runtime_dir))
            self._zlib = ctypes.CDLL(str(runtime_dir / "zlib1.dll"))
            library = runtime_dir / "lua51.dll"
        else:
            library = "libluajit-5.1.so.2"
        os.chdir(self._repo_root / "src")

        runtime = LuaRuntime(library)
        try:
            runtime.set_string_table("__pob_ai_sources", bridge_sources())
            runtime.set_string_table("__pob_ai_checkout", {"game": self._game})
            runtime.execute(
                (_LUA_SOURCE_DIR / "boot.lua").read_text(encoding="utf-8"),
                "@pob_ai/boot.lua",
            )
        except Exception:
            runtime.close()
            raise
        self._runtime = runtime

    def dispatch(self, request: bytes) -> bytes:
        """Run one JSON request through the bridge and return its JSON response."""
        if self._runtime is None:
            raise EngineHostError("the engine has not been booted")
        return self._runtime.call(_DISPATCH_FUNCTION, request)

    def close(self) -> None:
        if self._runtime is not None:
            self._runtime.close()
            self._runtime = None
