"""Minimal in-process binding to the worker's LuaJIT 5.1 library.

Only the worker process uses this module. It covers exactly what the worker needs: run a chunk of Lua,
hand Lua a table of strings, and call a global Lua function that maps one string to one string.
"""

from __future__ import annotations

import ctypes
from pathlib import Path
import sys
from typing import Mapping

_LUA_GLOBALSINDEX = -10002
_LUA_TSTRING = 4


class LuaError(RuntimeError):
    """A Lua chunk failed to compile or raised an error."""


class LuaRuntime:
    """One Lua state inside the current process. Not thread-safe; use it from a single thread."""

    def __init__(self, library_path: str | Path) -> None:
        # Linux Lua C modules resolve lua_* symbols from the embedding host.
        mode = ctypes.RTLD_GLOBAL if sys.platform == "linux" else ctypes.DEFAULT_MODE
        self._lib = ctypes.CDLL(str(library_path), mode=mode)
        self._declare_prototypes()
        self._state = self._lib.luaL_newstate()
        if not self._state:
            raise LuaError("LuaJIT could not allocate a Lua state")
        self._lib.luaL_openlibs(self._state)

    def _declare_prototypes(self) -> None:
        lib = self._lib
        state, text, size, integer = (
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_int,
        )
        lib.luaL_newstate.restype = state
        lib.luaL_newstate.argtypes = []
        lib.luaL_openlibs.restype = None
        lib.luaL_openlibs.argtypes = [state]
        lib.luaL_loadbuffer.restype = integer
        lib.luaL_loadbuffer.argtypes = [state, text, size, text]
        lib.lua_pcall.restype = integer
        lib.lua_pcall.argtypes = [state, integer, integer, integer]
        lib.lua_tolstring.restype = ctypes.c_void_p
        lib.lua_tolstring.argtypes = [state, integer, ctypes.POINTER(size)]
        lib.lua_type.restype = integer
        lib.lua_type.argtypes = [state, integer]
        lib.lua_gettop.restype = integer
        lib.lua_gettop.argtypes = [state]
        lib.lua_settop.restype = None
        lib.lua_settop.argtypes = [state, integer]
        lib.lua_remove.restype = None
        lib.lua_remove.argtypes = [state, integer]
        lib.lua_getfield.restype = None
        lib.lua_getfield.argtypes = [state, integer, text]
        lib.lua_setfield.restype = None
        lib.lua_setfield.argtypes = [state, integer, text]
        lib.lua_createtable.restype = None
        lib.lua_createtable.argtypes = [state, integer, integer]
        lib.lua_pushlstring.restype = None
        lib.lua_pushlstring.argtypes = [state, text, size]
        lib.lua_close.restype = None
        lib.lua_close.argtypes = [state]

    def _require_open(self) -> None:
        if not self._state:
            raise LuaError("the Lua state has been closed")

    def _pop_message(self) -> str:
        """Take the value on top of the stack as an error message and clear the stack."""
        length = ctypes.c_size_t()
        pointer = self._lib.lua_tolstring(self._state, -1, ctypes.byref(length))
        message = (
            ctypes.string_at(pointer, length.value).decode("utf-8", "replace")
            if pointer
            else "unknown Lua error"
        )
        self._lib.lua_settop(self._state, 0)
        return message

    def set_string_table(self, global_name: str, entries: Mapping[str, str]) -> None:
        """Define the global ``global_name`` as a table of string keys to string values."""
        self._require_open()
        lib, state = self._lib, self._state
        lib.lua_createtable(state, 0, len(entries))
        for key, value in entries.items():
            encoded = value.encode("utf-8")
            lib.lua_pushlstring(state, encoded, len(encoded))
            lib.lua_setfield(state, -2, key.encode("utf-8"))
        lib.lua_setfield(state, _LUA_GLOBALSINDEX, global_name.encode("utf-8"))

    def execute(self, source: str, chunk_name: str) -> None:
        """Run a chunk of Lua source. Errors carry a Lua traceback."""
        self._require_open()
        lib, state = self._lib, self._state
        lib.lua_getfield(state, _LUA_GLOBALSINDEX, b"debug")
        lib.lua_getfield(state, -1, b"traceback")
        lib.lua_remove(state, -2)
        handler_index = lib.lua_gettop(state)
        encoded = source.encode("utf-8")
        if (
            lib.luaL_loadbuffer(
                state, encoded, len(encoded), chunk_name.encode("utf-8")
            )
            != 0
        ):
            raise LuaError(self._pop_message())
        if lib.lua_pcall(state, 0, 0, handler_index) != 0:
            raise LuaError(self._pop_message())
        lib.lua_settop(state, 0)

    def call(self, function_name: str, argument: bytes) -> bytes:
        """Call the global Lua function ``function_name`` with one string and return the string it yields."""
        self._require_open()
        lib, state = self._lib, self._state
        lib.lua_getfield(state, _LUA_GLOBALSINDEX, function_name.encode("utf-8"))
        lib.lua_pushlstring(state, argument, len(argument))
        if lib.lua_pcall(state, 1, 1, 0) != 0:
            raise LuaError(self._pop_message())
        if lib.lua_type(state, -1) != _LUA_TSTRING:
            lib.lua_settop(state, 0)
            raise LuaError(f"Lua function {function_name} did not return a string")
        length = ctypes.c_size_t()
        pointer = lib.lua_tolstring(state, -1, ctypes.byref(length))
        result = ctypes.string_at(pointer, length.value)
        lib.lua_settop(state, 0)
        return result

    def close(self) -> None:
        """Release the Lua state. Further use raises ``LuaError``."""
        if self._state:
            self._lib.lua_close(self._state)
            self._state = None
