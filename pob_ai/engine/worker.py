"""Engine worker process: ``python -m pob_ai.engine.worker --repo-root <path> --game <poe1|poe2>``.

Protocol (UTF-8, one JSON document per line):

* the worker first writes ``{"event": "ready"}`` or ``{"event": "startup_failed", "error": "..."}``;
* then every request line read from stdin is answered by exactly one response line (see
  ``lua/bridge.lua`` for their shape);
* ``{"event": "fatal", "error": "..."}`` is written if the Lua side itself breaks, after which the
  worker exits;
* closing stdin ends the worker.

Everything Path of Building prints goes to stderr.
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import os
import sys
from pathlib import Path
from typing import BinaryIO, Sequence

from .host import EngineHost
from .lua_runtime import LuaError


def _claim_protocol_stream() -> BinaryIO:
    """Reserve the real stdout for the protocol and point file descriptor 1 at stderr.

    Anything that still writes to stdout afterwards, from Python or from native code, lands in the
    diagnostics stream instead of corrupting a response.
    """
    sys.stdout.flush()
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    return protocol


def _send_line(stream: BinaryIO, line: bytes) -> None:
    stream.write(line + b"\n")
    stream.flush()


def _send_event(stream: BinaryIO, event: str, error: str | None = None) -> None:
    message: dict[str, str] = {"event": event}
    if error is not None:
        message["error"] = error
    _send_line(stream, json.dumps(message).encode("utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Path of Building engine worker")
    parser.add_argument(
        "--repo-root", required=True, type=Path, help="Path of Building checkout to run"
    )
    parser.add_argument(
        "--game",
        required=True,
        choices=("poe1", "poe2"),
        help="the game of the checkout, as pob_ai.games.detect_game_from_checkout tells it",
    )
    arguments = parser.parse_args(argv)

    # LuaJIT raises every Lua error as a Windows structured exception and catches it itself. Python's
    # fault handler (inherited through PYTHONFAULTHANDLER or -X dev) would report each one as fatal.
    if sys.platform == "win32":
        faulthandler.disable()
    protocol = _claim_protocol_stream()
    host = EngineHost(arguments.repo_root, arguments.game)
    try:
        host.boot()
    except Exception as error:  # every start-up failure is reported to the client, then the worker exits
        _send_event(protocol, "startup_failed", f"{type(error).__name__}: {error}")
        return 1
    _send_event(protocol, "ready")

    requests = sys.stdin.buffer
    while True:
        line = requests.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            response = host.dispatch(line)
        except LuaError as error:
            _send_event(protocol, "fatal", str(error))
            return 2
        _send_line(protocol, response)
        # 긴 카탈로그 응답이나 빌드 XML을 다음 요청이 도착할 때까지 보관하지 않는다.
        del line, response
    host.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
