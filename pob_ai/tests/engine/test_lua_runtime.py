"""The ctypes binding to LuaJIT, on its own (no Path of Building involved)."""

from __future__ import annotations

import faulthandler
import sys
from pathlib import Path
from typing import Iterator

import pytest

from pob_ai.engine.host import bridge_sources
from pob_ai.engine.lua_runtime import LuaError, LuaRuntime


@pytest.fixture(autouse=True)
def no_fault_reports_for_lua_errors() -> Iterator[None]:
    """LuaJIT raises Lua errors as Windows structured exceptions and catches them itself.

    pytest's fault handler would print a "Windows fatal exception" report for each of them.
    """
    was_enabled = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was_enabled and sys.__stderr__ is not None:
        faulthandler.enable(file=sys.__stderr__)


@pytest.fixture
def lua_library(repo_root: Path) -> str | Path:
    if sys.platform == "win32":
        return repo_root / "runtime" / "lua51.dll"
    return "libluajit-5.1.so.2"


@pytest.fixture
def runtime(lua_library: str | Path) -> Iterator[LuaRuntime]:
    lua = LuaRuntime(lua_library)
    yield lua
    lua.close()


def test_call_passes_bytes_through_unchanged(runtime: LuaRuntime) -> None:
    runtime.execute("function reverse(text) return text:reverse() end", "@test.lua")
    payload = b"abc\x00\xff def"
    assert runtime.call("reverse", payload) == payload[::-1]


def test_string_table_becomes_a_lua_global(runtime: LuaRuntime) -> None:
    runtime.set_string_table("greetings", {"en": "hello", "ko": "안녕"})
    runtime.execute(
        "function greet(language) return greetings[language] end", "@test.lua"
    )
    assert runtime.call("greet", b"ko").decode("utf-8") == "안녕"


def test_runtime_error_carries_message_and_traceback(runtime: LuaRuntime) -> None:
    with pytest.raises(LuaError) as raised:
        runtime.execute(
            "local function boom() error('kaboom') end\nboom()", "@failing_chunk.lua"
        )
    message = str(raised.value)
    assert "kaboom" in message
    assert "failing_chunk.lua:1" in message
    assert "stack traceback" in message


def test_syntax_error_is_reported(runtime: LuaRuntime) -> None:
    with pytest.raises(LuaError, match="broken_chunk.lua"):
        runtime.execute("this is not lua", "@broken_chunk.lua")


def test_calling_a_missing_function_fails(runtime: LuaRuntime) -> None:
    with pytest.raises(LuaError):
        runtime.call("does_not_exist", b"")


def test_non_string_result_is_rejected(runtime: LuaRuntime) -> None:
    runtime.execute("function answer() return { } end", "@test.lua")
    with pytest.raises(LuaError, match="did not return a string"):
        runtime.call("answer", b"")


def test_runtime_stays_usable_after_an_error(runtime: LuaRuntime) -> None:
    runtime.execute("function echo(text) return text end", "@test.lua")
    with pytest.raises(LuaError):
        runtime.call("does_not_exist", b"")
    assert runtime.call("echo", b"still here") == b"still here"


def test_closed_runtime_refuses_work(lua_library: str | Path) -> None:
    lua = LuaRuntime(lua_library)
    lua.close()
    lua.close()
    with pytest.raises(LuaError, match="closed"):
        lua.execute("x = 1", "@test.lua")


def test_bridge_sources_are_named_like_lua_modules() -> None:
    sources = bridge_sources()
    assert "pob_ai.bridge" in sources
    assert "pob_ai.support" in sources
    assert "pob_ai.commands.build" in sources
    assert not any(name.endswith("boot") for name in sources)
    assert all(source.strip() for source in sources.values())
