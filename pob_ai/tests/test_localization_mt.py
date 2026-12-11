"""The temporary-translation boundary against a local HTTP provider."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Event, Semaphore, Thread
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from pob_ai.web import localization_mt
from pob_ai.web.localization_mt import (
    TranslationBusyError,
    TranslationError,
    TranslationInputError,
    translate_texts,
)


@pytest.fixture
def translation_site(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[dict[str, str | int], list[str], Event, Event]]:
    answers: dict[str, str | int] = {}
    calls = []
    received = Event()
    proceed = Event()
    proceed.set()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = parse_qs(urlsplit(self.path).query)
            assert {key: value for key, value in query.items() if key != "q"} == {
                "client": ["gtx"],
                "sl": ["en"],
                "tl": ["ko"],
                "dt": ["t"],
            }
            (text,) = query["q"]
            calls.append(text)
            received.set()
            assert proceed.wait(timeout=3)
            answer = answers[text]
            if isinstance(answer, int):
                self.send_error(answer)
                return
            data = json.dumps([[[answer, text]], None, "en"]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setattr(
            localization_mt,
            "_TRANSLATE_URL",
            f"http://127.0.0.1:{server.server_port}/translate_a/single",
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield answers, calls, received, proceed
        finally:
            proceed.set()
            server.shutdown()
            thread.join(timeout=3)


def test_click_uses_one_translation_and_caches_formatted_text(
    translation_site: tuple[dict[str, str | int], list[str], Event, Event],
    tmp_path: Path,
) -> None:
    answers, calls, _, _ = translation_site
    english = "Cold Resistance\r\n\r\nGain +#% of Fire Damage as {0}"
    korean = "냉기 저항\r\n\r\n화염 피해의 +#%를 {0}(으)로 획득"
    answers[english] = korean
    cache = tmp_path / "i18n" / "mt_cache_ko.json"
    original = f" {english}\r\n"
    expected = {original: f" {korean}\r\n"}
    assert translate_texts([original, original], cache_path=cache) == expected

    answers[english] = 503
    assert translate_texts([original], cache_path=cache) == expected
    assert calls == [english]
    assert list(json.loads(cache.read_text(encoding="utf-8")).values()) == list(
        expected.values()
    )
    assert english not in cache.read_text(encoding="utf-8")


def test_invalid_provider_result_never_publishes_partial_batch(
    translation_site: tuple[dict[str, str | int], list[str], Event, Event],
    tmp_path: Path,
) -> None:
    answers, calls, _, _ = translation_site
    answers.update(
        {"Mana": "마나", "Cold Resistance": "냉기 저항", "Gain {0} Life": "생명력 획득"}
    )
    cache = tmp_path / "mt_cache_ko.json"
    translate_texts(["Mana"], cache_path=cache)
    previous = cache.read_bytes()

    with pytest.raises(TranslationError, match="incomplete or invalid"):
        translate_texts(["Cold Resistance", "Gain {0} Life"], cache_path=cache)
    assert cache.read_bytes() == previous
    assert calls == ["Mana", "Cold Resistance", "Gain {0} Life"]

    answers["Cold Resistance"] = 429
    with pytest.raises(TranslationError, match="HTTP 429"):
        translate_texts(["Cold Resistance"], cache_path=cache)


def test_a_waiting_batch_reuses_the_lines_the_batch_ahead_translated(
    translation_site: tuple[dict[str, str | int], list[str], Event, Event],
    tmp_path: Path,
) -> None:
    answers, calls, received, proceed = translation_site
    answers["Cold Resistance"] = "냉기 저항"
    cache = tmp_path / "mt_cache_ko.json"
    proceed.clear()
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(translate_texts, ["Cold Resistance"], cache_path=cache)
        try:
            assert received.wait(timeout=3)
            second = executor.submit(
                translate_texts, ["Cold Resistance"], cache_path=cache
            )
            time.sleep(0.2)
            assert not second.done(), "the second batch waits for the first"
        finally:
            proceed.set()
        assert first.result(timeout=3) == {"Cold Resistance": "냉기 저항"}
        assert second.result(timeout=3) == {"Cold Resistance": "냉기 저항"}
    assert calls == ["Cold Resistance"]


def test_one_provider_batch_runs_at_a_time(
    translation_site: tuple[dict[str, str | int], list[str], Event, Event],
    tmp_path: Path,
) -> None:
    answers, calls, received, proceed = translation_site
    answers.update({"Cold Resistance": "냉기 저항", "Fire Resistance": "화염 저항"})
    cache = tmp_path / "mt_cache_ko.json"
    proceed.clear()
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(translate_texts, ["Cold Resistance"], cache_path=cache)
        try:
            assert received.wait(timeout=3)
            second = executor.submit(
                translate_texts, ["Fire Resistance"], cache_path=cache
            )
            time.sleep(0.2)
            assert calls == ["Cold Resistance"]
        finally:
            proceed.set()
        assert first.result(timeout=3) == {"Cold Resistance": "냉기 저항"}
        assert second.result(timeout=3) == {"Fire Resistance": "화염 저항"}
    assert calls == ["Cold Resistance", "Fire Resistance"]


def test_a_batch_waiting_past_its_limit_is_refused_as_busy(
    translation_site: tuple[dict[str, str | int], list[str], Event, Event],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers, calls, received, proceed = translation_site
    answers["Cold Resistance"] = "냉기 저항"
    cache = tmp_path / "mt_cache_ko.json"
    monkeypatch.setattr(localization_mt, "_SLOT_WAIT", 0.2)
    proceed.clear()
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(translate_texts, ["Cold Resistance"], cache_path=cache)
        try:
            assert received.wait(timeout=3)
            with pytest.raises(TranslationBusyError, match="busy"):
                translate_texts(["Fire Resistance"], cache_path=cache)
        finally:
            proceed.set()
        assert first.result(timeout=3) == {"Cold Resistance": "냉기 저항"}
    assert calls == ["Cold Resistance"]


def test_a_full_queue_refuses_at_once_but_cached_lines_still_answer(
    translation_site: tuple[dict[str, str | int], list[str], Event, Event],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers, calls, _, _ = translation_site
    answers["Cold Resistance"] = "냉기 저항"
    cache = tmp_path / "mt_cache_ko.json"
    translate_texts(["Cold Resistance"], cache_path=cache)
    monkeypatch.setattr(localization_mt, "_WAITING", Semaphore(0))
    started = time.monotonic()
    with pytest.raises(TranslationBusyError, match="busy"):
        translate_texts(["Fire Resistance"], cache_path=cache)
    assert time.monotonic() - started < localization_mt._SLOT_WAIT / 2
    assert translate_texts(["Cold Resistance"], cache_path=cache) == {
        "Cold Resistance": "냉기 저항"
    }
    assert calls == ["Cold Resistance"]


def test_the_cache_file_is_parsed_again_only_after_it_changes(
    translation_site: tuple[dict[str, str | int], list[str], Event, Event],
    tmp_path: Path,
) -> None:
    _, calls, _, _ = translation_site
    cache = tmp_path / "mt_cache_ko.json"
    key = sha256(b"Cold Resistance").hexdigest()
    cache.write_text(
        json.dumps({key: "냉기 저항"}, ensure_ascii=False), encoding="utf-8"
    )
    assert translate_texts(["Cold Resistance"], cache_path=cache) == {
        "Cold Resistance": "냉기 저항"
    }

    # Same size and modification time: the entries parsed before stand.
    before = cache.stat()
    cache.write_text(
        json.dumps({key: "냉기 내성"}, ensure_ascii=False), encoding="utf-8"
    )
    assert cache.stat().st_size == before.st_size
    os.utime(cache, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert translate_texts(["Cold Resistance"], cache_path=cache) == {
        "Cold Resistance": "냉기 저항"
    }

    os.utime(cache, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    assert translate_texts(["Cold Resistance"], cache_path=cache) == {
        "Cold Resistance": "냉기 내성"
    }

    cache.write_text("{not json", encoding="utf-8")
    with pytest.raises(TranslationError, match="cache could not be read"):
        translate_texts(["Cold Resistance"], cache_path=cache)
    assert calls == []


@pytest.mark.parametrize(
    "texts",
    [
        "not a batch",
        [],
        [None],
        ["   "],
        ["\ud800"],
        ["Life"] * 17,
        ["가" * 201],
        ["x" * 600] * 7,
    ],
)
def test_invalid_input_stops_before_provider(texts: Any, tmp_path: Path) -> None:
    cache = tmp_path / "mt_cache_ko.json"
    with pytest.raises(TranslationInputError):
        translate_texts(texts, cache_path=cache)
    assert not cache.exists()
