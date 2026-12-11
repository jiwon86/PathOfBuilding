#!/usr/bin/env python3
"""PoE1 / PoE2 로컬 게임 클라이언트 패치 한국어 자동 추출 · 번들 갱신 · 임시번역 감사/정리 CLI.

에이전트(Antigravity / Codex / Claude)와 운영자가 클라이언트 패치 후 임시 스크립트를 매번
작성하지 않고 단일 명령 한 번으로 다음 작업을 일관되게 완결하도록 설계되었습니다:
1. 격리 런타임(pob_ai/out/ggpk-extractor/) 및 pathofexile-dat 스키마 자동 준비
2. Content.ggpk(Standalone) / Bundles2(Steam) 공식 한국어·영문 테이블 및 .csd/.txt 파싱
3. <Client>/pob-ai-i18n/ko.json (및 PoE2 keywords_ko.json) 컴파일·검증·원자적 기록
4. pob_ai/web/data/unique_flavour.json.gz 누락 플레이버 보강
5. LocalizationCatalog / KeywordCatalog 갱신 및 정적 압축 i18n 번들 내보내기
6. mt_cache_ko.json 감사·공식 대체 항목 정리 + Config/Flavour/트리 누락분 액션 리포트 + pytest 검증

사용 예시:
  python pob_ai/scripts/sync_client_i18n.py check --game all --json
  python pob_ai/scripts/sync_client_i18n.py sync --game poe2 --force-extract --json
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Literal
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pob_ai.engine import (  # noqa: E402
    Engine,
    EngineError,
    default_poe2_repo_root,
    default_repo_root,
)
from pob_ai.games import GameId  # noqa: E402
from pob_ai.web.config_i18n import config_translations  # noqa: E402
from pob_ai.web.i18n_bundle import (  # noqa: E402
    DEFAULT_BUNDLE_DIR,
    export_bundle,
)
from pob_ai.web.item_flavour import _load_bundle as _load_flavour_bundle  # noqa: E402
from pob_ai.web.keywords import KeywordCatalog  # noqa: E402
from pob_ai.web.localization import LocalizationCatalog  # noqa: E402
from pob_ai.web.localization_io import DEFAULT_I18N_CACHE  # noqa: E402
from pob_ai.web.localization_local import (  # noqa: E402
    _MAX_EXPORT_BYTES,
    LocalInputs,
    _dictionary_data,
    discover_local_inputs,
)
from pob_ai.web.localization_sources import _indexed_stat_pair  # noqa: E402
from pob_ai.web.localization_templates import valid_stat_template  # noqa: E402

SCHEMA_URL = "https://github.com/poe-tool-dev/dat-schema/releases/download/latest/schema.min.json"
DEFAULT_RUNTIME_DIR = REPO_ROOT / "pob_ai" / "out" / "ggpk-extractor"
EXTRACTOR_SCRIPT = Path(__file__).resolve().with_name("ggpk_extract.mjs")
EXTRACTOR_PACKAGE_MANIFEST = (
    Path(__file__).resolve().with_name("ggpk_extractor.package.json")
)
DEFAULT_FLAVOUR_BUNDLE = (
    REPO_ROOT / "pob_ai" / "web" / "data" / "unique_flavour.json.gz"
)
DEFAULT_DB_OUT_DIR = REPO_ROOT / "pob_ai" / "web" / "data" / "db"

DEFAULT_VERIFY_TESTS: tuple[str, ...] = (
    "pob_ai/tests/test_sync_client_i18n.py",
    "pob_ai/tests/test_localization_local.py",
    "pob_ai/tests/test_localization_sources.py",
    "pob_ai/tests/test_i18n_bundle.py",
    "pob_ai/tests/test_config_i18n.py",
    "pob_ai/tests/test_keywords.py",
    "pob_ai/tests/test_keyword_aliases.py",
)

_HANGUL_RE = re.compile(r"[가-힣]")
_TIER_RE = re.compile(r" (I|II|III)$")
_ALNUM_SPACE_RE = re.compile(r"[^a-z0-9]+")
_LUA_BLOCK_RE = re.compile(r'\{\s*\[\s*"id"[\s\S]*?\n\t\},')
_LUA_NAME_RE = re.compile(r'\["name"\]\s*=\s*"((?:[^"\\]|\\.)*)"')
_LUA_TEXT_RE = re.compile(r'\["text"\]\s*=\s*\{([\s\S]*?)\n\t\t\},')
_LUA_STRING_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
_LUA_QUOTED_TEXT_RE = re.compile(r'"([^"\n]{3,300})"')
_STAT_NUM_RE = re.compile(
    r"\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|[+-]?\d+(?:\.\d+)?"
)
_ALLOCATES_RE = re.compile(r"^Allocates\s+(.+)$", re.IGNORECASE)
_FROM_NOTHING_RE = re.compile(
    r"^Passives in radius of (.+) can be Allocated\s+without being connected to your tree$",
    re.IGNORECASE,
)
_GRANTS_SKILL_RE = re.compile(
    r"^Grants Skill:\s*(?:Level\s+(\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|\d+)\s+)?(.+)$",
    re.IGNORECASE,
)
_POB_TAG_RE = re.compile(r"\{[^}]*\}")
_SUFFIX_TAG_RE = re.compile(r"\s+\((Local|Global|Implicit|Crafted)\)$", re.IGNORECASE)
_SUFFIX_KO = {
    "local": "(국소)",
    "global": "(전역)",
    "implicit": "(고정)",
    "crafted": "(제작)",
}


class ClientI18nError(RuntimeError):
    """클라이언트 패치 한국어 동기화 중 Fail-Loud 중단을 알리는 예외."""


def _log(message: str) -> None:
    """--json 표준 출력 오염을 막기 위해 진행 로그는 항상 stderr로 출력한다."""
    print(message, file=sys.stderr, flush=True)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """임시 파일에 먼저 기록한 뒤 원자적으로 교체한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _json_compact_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def _expand_games(choice: str) -> list[GameId]:
    if choice == "all":
        return ["poe1", "poe2"]
    if choice in ("poe1", "poe2"):
        return [choice]  # type: ignore[list-item]
    raise ClientI18nError(f"지원하지 않는 게임 옵션입니다: {choice!r}")


def _resolve_client_root(local_inputs: LocalInputs) -> Path | None:
    if local_inputs.archive is not None:
        if local_inputs.archive.name.casefold() == "_.index.bin":
            return local_inputs.archive.parent.parent
        return local_inputs.archive.parent
    if local_inputs.export is not None:
        parent = local_inputs.export.parent
        return parent.parent if parent.name == "pob-ai-i18n" else parent
    return None


def _lua_repo_root(game: GameId) -> Path:
    return default_poe2_repo_root() if game == "poe2" else default_repo_root()


def _flavour_lua_path(game: GameId) -> Path | None:
    candidate = _lua_repo_root(game) / "src" / "Data" / "FlavourText.lua"
    return candidate if candidate.is_file() else None


def ensure_extractor_runtime(
    runtime_dir: Path = DEFAULT_RUNTIME_DIR,
    *,
    reinstall: bool = False,
) -> Path:
    """격리된 런타임 디렉터리에 GGPK 추출용 Node 패키지(pathofexile-dat)를 준비한다."""
    if not EXTRACTOR_PACKAGE_MANIFEST.is_file():
        raise ClientI18nError(
            f"추출기 패키지 매니페스트가 없습니다: {EXTRACTOR_PACKAGE_MANIFEST}"
        )
    if not EXTRACTOR_SCRIPT.is_file():
        raise ClientI18nError(f"GGPK 추출 스크립트가 없습니다: {EXTRACTOR_SCRIPT}")

    manifest_bytes = EXTRACTOR_PACKAGE_MANIFEST.read_bytes()
    manifest_sha = sha256(manifest_bytes).hexdigest()
    stamp_path = runtime_dir / ".manifest.sha256"
    dat_pkg = runtime_dir / "node_modules" / "pathofexile-dat" / "package.json"
    schema_pkg = (
        runtime_dir / "node_modules" / "pathofexile-dat-schema" / "package.json"
    )

    needs_install = (
        reinstall
        or not dat_pkg.is_file()
        or not schema_pkg.is_file()
        or not stamp_path.is_file()
        or stamp_path.read_text(encoding="utf-8").strip() != manifest_sha
    )
    if not needs_install:
        return runtime_dir

    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    if shutil.which(npm_cmd) is None:
        raise ClientI18nError(
            f"Node 패키지 설치를 위한 '{npm_cmd}' 실행 파일을 찾을 수 없습니다."
        )

    runtime_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_bytes(runtime_dir / "package.json", manifest_bytes)
    _log(f"[런타임] {runtime_dir}에 GGPK 추출기 패키지 설치 중...")
    proc = subprocess.run(
        [npm_cmd, "install", "--no-audit", "--no-fund"],
        cwd=str(runtime_dir),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise ClientI18nError(
            f"GGPK 추출기 npm install 실패 (exit={proc.returncode}):\n{detail}"
        )
    if not dat_pkg.is_file() or not schema_pkg.is_file():
        raise ClientI18nError(
            f"npm install 완료 후에도 pathofexile-dat 패키지를 찾지 못했습니다: {runtime_dir}"
        )
    _atomic_write_bytes(stamp_path, (manifest_sha + "\n").encode("utf-8"))
    return runtime_dir


def ensure_schema_file(
    runtime_dir: Path = DEFAULT_RUNTIME_DIR,
    *,
    refresh: bool = False,
    schema_override: Path | None = None,
    max_age_hours: float = 24.0,
) -> tuple[Path, bool]:
    """dat-schema(schema.min.json)를 확보하고, (경로, 이번_호출에서_새로_받았는지)를 반환한다."""
    if schema_override is not None:
        resolved = schema_override.expanduser().resolve()
        if not resolved.is_file():
            raise ClientI18nError(f"지정한 스키마 파일이 없습니다: {resolved}")
        try:
            parsed = json.loads(resolved.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ClientI18nError(
                f"지정한 스키마 파일을 읽을 수 없습니다: {resolved}"
            ) from exc
        if not isinstance(parsed, dict) or "tables" not in parsed:
            raise ClientI18nError(
                f"유효하지 않은 schema.min.json 형식입니다: {resolved}"
            )
        return resolved, False

    schema_path = runtime_dir / "schema.min.json"
    is_fresh = False
    if schema_path.is_file() and not refresh:
        age_hours = (time.time() - schema_path.stat().st_mtime) / 3600.0
        if age_hours <= max_age_hours:
            is_fresh = True
    if is_fresh:
        return schema_path, False

    _log("[스키마] poe-tool-dev/dat-schema 최신 schema.min.json 다운로드 중...")
    req = urllib.request.Request(
        SCHEMA_URL,
        headers={
            "Accept": "application/json",
            "User-Agent": "pob-ai-sync-client-i18n/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw_bytes = resp.read()
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ) as exc:
        if schema_path.is_file() and not refresh:
            _log(
                f"[경고] 최신 스키마 다운로드 실패({exc}); 기존 캐시({schema_path})를 사용합니다."
            )
            return schema_path, False
        raise ClientI18nError(
            f"dat-schema(schema.min.json) 다운로드 또는 검증에 실패했습니다: {exc}"
        ) from exc

    if not isinstance(parsed, dict) or "tables" not in parsed:
        raise ClientI18nError("다운로드한 schema.min.json에 'tables' 키가 없습니다.")
    _atomic_write_bytes(schema_path, raw_bytes)
    return schema_path, True


def run_ggpk_extract(
    game: GameId,
    archive: Path,
    runtime_dir: Path,
    raw_out: Path,
    *,
    refresh_schema: bool = False,
    schema_override: Path | None = None,
    strict_schema: bool = False,
) -> dict[str, Any]:
    """Node GGPK 추출기를 실행하며, 스키마 불일치(exit=2) 시 최신 스키마 갱신 및 후행 확장 안전 재시도를 수행한다."""
    if shutil.which("node") is None:
        raise ClientI18nError(
            "'node' 실행 파일을 찾을 수 없습니다. Node.js(>=20)가 설치되어 있어야 합니다."
        )
    if not archive.exists():
        raise ClientI18nError(f"{game} 클라이언트 아카이브가 없습니다: {archive}")

    ensure_extractor_runtime(runtime_dir)
    schema_path, downloaded_now = ensure_schema_file(
        runtime_dir, refresh=refresh_schema, schema_override=schema_override
    )
    allow_trailing = False

    for _attempt in range(3):
        cmd = [
            "node",
            str(EXTRACTOR_SCRIPT),
            "--game",
            game,
            "--archive",
            str(archive),
            "--schema",
            str(schema_path),
            "--runtime-dir",
            str(runtime_dir),
            "--out",
            str(raw_out),
        ]
        if allow_trailing:
            cmd.append("--allow-trailing-columns")
        _log(f"[추출] {game} 클라이언트 데이터 추출 중 ({archive})...")
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
        )
        if proc.returncode == 0:
            summary: dict[str, Any] = {}
            for line in reversed(proc.stdout.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        summary = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        pass
            if not raw_out.is_file():
                raise ClientI18nError(
                    f"추출기가 성공 종료했지만 출력 파일이 없습니다: {raw_out}"
                )
            return {
                "rawOut": str(raw_out),
                "schemaPath": str(schema_path),
                **summary,
            }

        stderr_text = (proc.stderr or proc.stdout or "").strip()
        if proc.returncode == 2:
            if not downloaded_now and schema_override is None:
                _log(
                    f"[스키마 재시도] {game} .datc64 구조가 기존 스키마와 달라 최신 스키마를 받아 엄격 모드로 재시도합니다: {stderr_text}"
                )
                schema_path, downloaded_now = ensure_schema_file(
                    runtime_dir, refresh=True
                )
                continue
            if (
                not strict_schema
                and not allow_trailing
                and "SCHEMA_TRAILING_EXTENSION:" in stderr_text
                and "SCHEMA_MISMATCH:" not in stderr_text
                and "SCHEMA_VERSION_MISMATCH:" not in stderr_text
            ):
                _log(
                    f"[후행 확장 재시도] 최신 스키마 이후에도 테이블 끝부분 신규 컬럼만 추가되어 무결성 검증과 함께 재실행합니다: {stderr_text}"
                )
                allow_trailing = True
                continue

        raise ClientI18nError(
            f"{game} 클라이언트 추출 실패 (exit={proc.returncode}):\n{stderr_text}"
        )

    raise ClientI18nError(f"{game} 클라이언트 추출이 예상치 못하게 종료되었습니다.")


def _pick_best_variant(counts: Counter[str], first_val: str) -> str:
    if len(counts) == 1:
        return first_val
    best_count = max(counts.values())
    if counts[first_val] == best_count:
        return first_val
    return counts.most_common(1)[0][0]


def _clean_string_map(src: Mapping[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, val in src.items():
        ks, vs = str(key).strip(), str(val).strip()
        if ks and vs:
            out[ks] = vs
    return out


def _add_poe2_gem_stat_aliases(stats: dict[str, str]) -> None:
    """Adapt official client templates to the equivalent PoB tooltip wording."""
    retreat = (
        "Supported Skills deal #% more Projectile Damage if you have Damaged "
        "an Enemy with a Melee Hit in the past 8 seconds"
    )
    retreat_ko = stats.get(retreat, "")
    if retreat_ko.count("지난 8초") == 1 and retreat_ko.count("#") == 1:
        # PoB spells the same window with "last" and Retreat III has a 2s window.
        # Korean puts that second numeric slot before the damage percent.
        alias = retreat.replace("the past 8 seconds", "the last # seconds")
        translated = retreat_ko.replace("#", "{0}").replace("지난 8초", "지난 {1}초")
        if valid_stat_template(alias, translated):
            stats.setdefault(alias, translated)

    timing = "Skills have a #% longer Perfect Timing window"
    if timing_ko := stats.get(timing):
        stats.setdefault("#% longer Perfect Timing window", timing_ko)

    shockwave = "Shockwave radius is # metres"
    ground = "Shocked Ground radius is # metres"
    if (shockwave_ko := stats.get(shockwave)) and (ground_ko := stats.get(ground)):
        combined = f"{shockwave}\n{ground}"
        translated = f"{shockwave_ko}\n{ground_ko}"
        if valid_stat_template(combined, translated):
            stats.setdefault(combined, translated)


def _add_poe2_gem_name_aliases(gems: dict[str, str]) -> None:
    # PoB's generic labels identify the same gems as the client's instance names.
    for pob_name, client_name in (
        ("Summon Spectre", "Spectre: {0}"),
        ("Tamed Companion", "Companion: {0}"),
    ):
        native_name = gems.get(client_name, "")
        if native_name.endswith(": {0}"):
            gems.setdefault(pob_name, native_name.removesuffix(": {0}"))


def compile_raw_extraction(
    raw: Mapping[str, Any], game: GameId
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """원시 추출 JSON을 ko.json 규격(및 PoE2 keywords_ko.json)으로 컴파일하고 스키마 검증한다."""
    full_counts: dict[str, Counter[str]] = defaultdict(Counter)
    full_first: dict[str, str] = {}
    frag_counts: dict[str, Counter[str]] = defaultdict(Counter)
    frag_first: dict[str, str] = {}

    for row in raw.get("statPairs", ()):
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        en_raw, ko_raw = str(row[0] or ""), str(row[1] or "")
        if not en_raw or not ko_raw:
            continue
        if pair := _indexed_stat_pair(en_raw, ko_raw):
            e_norm, k_norm = pair
            full_counts[e_norm][k_norm] += 1
            full_first.setdefault(e_norm, k_norm)
        en_lines, ko_lines = en_raw.splitlines(), ko_raw.splitlines()
        if len(en_lines) == len(ko_lines) and len(en_lines) > 1:
            for left, right in zip(en_lines, ko_lines):
                if fpair := _indexed_stat_pair(left.strip(), right.strip()):
                    fe, fk = fpair
                    frag_counts[fe][fk] += 1
                    frag_first.setdefault(fe, fk)

    compiled_stats: dict[str, str] = {
        e_norm: _pick_best_variant(counts, full_first[e_norm])
        for e_norm, counts in full_counts.items()
    }
    for fe, counts in frag_counts.items():
        if fe not in compiled_stats:
            compiled_stats[fe] = _pick_best_variant(counts, frag_first[fe])

    if game == "poe2":
        _add_poe2_gem_stat_aliases(compiled_stats)

    exact_stats: dict[str, str] = {}
    stat_templates: list[dict[str, str]] = []
    for en, ko in compiled_stats.items():
        en_s, ko_s = en.strip(), ko.strip()
        if not en_s or not ko_s:
            continue
        if "#" in en_s:
            if valid_stat_template(en_s, ko_s):
                stat_templates.append({"en": en_s, "ko": ko_s})
        elif (
            "{" not in en_s
            and "}" not in en_s
            and "#" not in ko_s
            and "{" not in ko_s
            and "}" not in ko_s
        ):
            exact_stats.setdefault(en_s, ko_s)

    def add_exact_lines(source_pairs: Iterable[Any]) -> None:
        for pair_row in source_pairs:
            if not isinstance(pair_row, (list, tuple)) or len(pair_row) < 2:
                continue
            en_s = str(pair_row[0] or "").strip()
            ko_s = str(pair_row[1] or "").strip()
            if not en_s or not ko_s:
                continue
            if "#" not in en_s and "{" not in en_s and "}" not in en_s:
                exact_stats.setdefault(en_s, ko_s)
            en_lines = [ln.strip() for ln in en_s.splitlines() if ln.strip()]
            ko_lines = [ln.strip() for ln in ko_s.splitlines() if ln.strip()]
            if len(en_lines) == len(ko_lines) and len(en_lines) > 1:
                for l_en, l_ko in zip(en_lines, ko_lines):
                    if (
                        "#" not in l_en
                        and "{" not in l_en
                        and "}" not in l_en
                        and _HANGUL_RE.search(l_ko)
                    ):
                        exact_stats.setdefault(l_en, l_ko)

    add_exact_lines(raw.get("exactPairs", ()))
    add_exact_lines(raw.get("flavourPairs", ()))

    gems_map = _clean_string_map(raw.get("gems", {}))
    if game == "poe2":
        _add_poe2_gem_name_aliases(gems_map)
        # PoE2 등급제 보조 젬(I/II/III)의 기본명 및 1등급 별칭 보완
        for en_g, ko_g in list(gems_map.items()):
            if m_en := _TIER_RE.search(en_g):
                if (m_ko := _TIER_RE.search(ko_g)) and m_en.group(1) == m_ko.group(1):
                    base_en = en_g[: m_en.start()].strip()
                    base_ko = ko_g[: m_ko.start()].strip()
                    if base_en and base_ko:
                        gems_map.setdefault(base_en, base_ko)
                        gems_map.setdefault(f"{base_en} I", f"{base_ko} I")

    nodes_by_id: dict[str, dict[str, str]] = {}
    for k, v in (raw.get("nodesById") or {}).items():
        ks = str(k)
        if ks.isascii() and ks.isdecimal() and isinstance(v, dict):
            name = str(v.get("name", "")).strip()
            en = str(v.get("en", "")).strip()
            if name:
                entry = {"name": name}
                if en:
                    entry["en"] = en
                nodes_by_id[ks] = entry

    ko_payload: dict[str, Any] = {
        "game": game,
        "lang": "ko",
        "nodesById": nodes_by_id,
        "nodeNames": _clean_string_map(raw.get("nodeNames", {})),
        "classes": _clean_string_map(raw.get("classes", {})),
        "gems": gems_map,
        "items": _clean_string_map(raw.get("items", {})),
        "exactStats": exact_stats,
        "statTemplates": stat_templates,
    }

    # 웹 서버의 로컬 사전 로더와 동일한 스키마 검증 통과 필수
    _dictionary_data(ko_payload, game)

    kw_payload: dict[str, Any] | None = None
    if game == "poe2" and isinstance(raw.get("keywords"), dict) and raw["keywords"]:
        cleaned_kw: dict[str, dict[str, str]] = {}
        for kw_id, row in raw["keywords"].items():
            if (
                not isinstance(kw_id, str)
                or not kw_id.strip()
                or not isinstance(row, dict)
            ):
                continue
            term_en = str(row.get("termEn", "")).strip()
            def_en = str(row.get("definitionEn", "")).strip()
            if not term_en or not def_en:
                continue
            cleaned_kw[kw_id.strip()] = {
                "termEn": term_en,
                "termKo": str(row.get("termKo", "")).strip(),
                "definitionEn": def_en,
                "definitionKo": str(row.get("definitionKo", "")).strip(),
            }
        if cleaned_kw:
            kw_payload = {
                "game": "poe2",
                "lang": "ko",
                "keywords": cleaned_kw,
            }

    return ko_payload, kw_payload


def write_local_exports(
    client_root: Path,
    game: GameId,
    ko_payload: Mapping[str, Any],
    kw_payload: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """<client_root>/pob-ai-i18n/ 아래에 ko.json 및 선택적 keywords_ko.json을 원자적으로 저장한다."""
    export_dir = client_root / "pob-ai-i18n"
    ko_bytes = _json_compact_bytes(ko_payload)
    if len(ko_bytes) > _MAX_EXPORT_BYTES:
        raise ClientI18nError(
            f"{game} ko.json 크기({len(ko_bytes)} B)가 상한({_MAX_EXPORT_BYTES} B)을 초과했습니다."
        )
    ko_path = export_dir / "ko.json"
    _atomic_write_bytes(ko_path, ko_bytes)

    result: dict[str, Any] = {
        "koPath": str(ko_path),
        "koBytes": len(ko_bytes),
        "counts": {
            "nodesById": len(ko_payload["nodesById"]),
            "nodeNames": len(ko_payload["nodeNames"]),
            "classes": len(ko_payload["classes"]),
            "gems": len(ko_payload["gems"]),
            "items": len(ko_payload["items"]),
            "exactStats": len(ko_payload["exactStats"]),
            "statTemplates": len(ko_payload["statTemplates"]),
        },
    }
    if kw_payload is not None:
        kw_bytes = _json_compact_bytes(kw_payload)
        kw_path = export_dir / "keywords_ko.json"
        _atomic_write_bytes(kw_path, kw_bytes)
        result["keywordsPath"] = str(kw_path)
        result["keywordsBytes"] = len(kw_bytes)
        result["counts"]["keywords"] = len(kw_payload["keywords"])
    return result


def _norm_flavour(text: str, *, spell: bool = False, alnum_only: bool = False) -> str:
    cleaned = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    cleaned = " ".join(cleaned.split()).casefold()
    if spell:
        for british, american in (
            ("traveller", "traveler"),
            ("armour", "armor"),
            ("colour", "color"),
            ("honour", "honor"),
        ):
            cleaned = cleaned.replace(british, american)
    if alnum_only:
        cleaned = _ALNUM_SPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def _split_ko_lines(ko_text: str) -> list[str]:
    lines = [
        line.strip()
        for line in ko_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    return [line for line in lines if line]


def parse_lua_flavour_file(lua_path: Path) -> dict[str, list[str]]:
    """PoB src/Data/FlavourText.lua에서 아이템별 영문 플레이버 줄 목록을 파싱한다."""
    text = lua_path.read_text(encoding="utf-8", errors="replace")
    entries: dict[str, list[str]] = {}
    for blk in _LUA_BLOCK_RE.findall(text):
        m_name = _LUA_NAME_RE.search(blk)
        m_text = _LUA_TEXT_RE.search(blk)
        if not m_name or not m_text:
            continue
        name = bytes(m_name.group(1), "utf-8").decode("unicode_escape")
        lines = [
            bytes(m, "utf-8").decode("unicode_escape")
            for m in _LUA_STRING_RE.findall(m_text.group(1))
        ]
        if lines and name not in entries:
            entries[name] = lines
    return entries


def update_unique_flavour_bundle(
    bundle_path: Path,
    game: GameId,
    flavour_pairs: Sequence[Sequence[str]],
    lua_path: Path | None = None,
) -> dict[str, Any]:
    """unique_flavour.json.gz의 대상 게임 항목만 보강하고 상대 게임 데이터는 그대로 보존한다."""
    if bundle_path.is_file():
        bundle = json.loads(gzip.decompress(bundle_path.read_bytes()).decode("utf-8"))
    else:
        bundle = {"poe1": {}, "poe2": {}}

    other_game: GameId = "poe1" if game == "poe2" else "poe2"
    other_snapshot = json.dumps(
        bundle.get(other_game, {}), sort_keys=True, ensure_ascii=False
    )

    exact_idx: dict[str, str] = {}
    spell_idx: dict[str, str] = {}
    alnum_idx: dict[str, str] = {}
    for row in flavour_pairs:
        if len(row) < 2:
            continue
        en, ko = str(row[0] or ""), str(row[1] or "")
        if not en or not ko:
            continue
        exact_idx.setdefault(_norm_flavour(en), ko)
        spell_idx.setdefault(_norm_flavour(en, spell=True), ko)
        alnum_idx.setdefault(_norm_flavour(en, spell=True, alnum_only=True), ko)

    def find_ko(lines: Sequence[str]) -> list[str] | None:
        joined = "\n".join(lines)
        ko_raw = (
            exact_idx.get(_norm_flavour(joined))
            or spell_idx.get(_norm_flavour(joined, spell=True))
            or alnum_idx.get(_norm_flavour(joined, spell=True, alnum_only=True))
        )
        if not ko_raw:
            return None
        ko_lines = _split_ko_lines(ko_raw)
        return ko_lines or None

    entries = dict(bundle.get(game) or {})
    before_total = len(entries)
    before_ko = sum(1 for v in entries.values() if isinstance(v, dict) and v.get("ko"))

    filled_existing = 0
    for item_name, entry in entries.items():
        if not isinstance(entry, dict) or entry.get("ko"):
            continue
        en_lines = entry.get("en")
        if isinstance(en_lines, list) and en_lines:
            if ko_lines := find_ko(en_lines):
                entries[item_name] = {**entry, "ko": ko_lines}
                filled_existing += 1

    added_new = 0
    added_with_ko = 0
    if lua_path is not None and lua_path.is_file():
        for item_name, en_lines in parse_lua_flavour_file(lua_path).items():
            if item_name in entries:
                continue
            new_entry: dict[str, list[str]] = {"en": en_lines}
            if ko_lines := find_ko(en_lines):
                new_entry["ko"] = ko_lines
                added_with_ko += 1
            entries[item_name] = new_entry
            added_new += 1

    bundle[game] = dict(sorted(entries.items()))
    # 상대 게임 사전 무결성 검증
    if (
        json.dumps(bundle.get(other_game, {}), sort_keys=True, ensure_ascii=False)
        != other_snapshot
    ):
        raise ClientI18nError(
            f"unique_flavour.json.gz 갱신 중 상대 게임({other_game}) 데이터 변형이 감지되었습니다."
        )

    out_bytes = gzip.compress(
        json.dumps(
            bundle, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        ).encode("utf-8"),
        mtime=0,
    )
    _atomic_write_bytes(bundle_path, out_bytes)
    _load_flavour_bundle.cache_clear()

    after_ko = sum(
        1 for v in bundle[game].values() if isinstance(v, dict) and v.get("ko")
    )
    missing_names = [
        name
        for name, v in bundle[game].items()
        if isinstance(v, dict) and not v.get("ko")
    ]
    return {
        "game": game,
        "bundleBytes": len(out_bytes),
        "beforeTotal": before_total,
        "beforeWithKo": before_ko,
        "afterTotal": len(bundle[game]),
        "afterWithKo": after_ko,
        "filledExisting": filled_existing,
        "addedNew": added_new,
        "addedWithKo": added_with_ko,
        "missingKoCount": len(missing_names),
        "missingKoSample": missing_names[:20],
    }


def _norm_key(text: str) -> str:
    return " ".join(text.split()).casefold()


def _skeleton_key(text: str) -> str:
    return _norm_key(_STAT_NUM_RE.sub("#", text))


def _resolve_official_mt_candidate(
    en_text: str,
    compiled_games: list[dict[str, Any]],
    flavour_lines_by_norm: Mapping[str, str],
) -> tuple[str, str] | None:
    """UI(gameI18n.tsx)의 공식 번역 경로와 동일한 규칙으로 MT 원문 대체 가능 여부를 판정한다."""
    raw_stripped = _POB_TAG_RE.sub("", en_text).strip()
    if not raw_stripped:
        return None
    suffix_match = _SUFFIX_TAG_RE.search(raw_stripped)
    clean = (
        raw_stripped[: suffix_match.start()].strip() if suffix_match else raw_stripped
    )
    suffix_ko = f" {_SUFFIX_KO[suffix_match.group(1).lower()]}" if suffix_match else ""
    k_raw = _norm_key(raw_stripped)
    k_clean = _norm_key(clean)
    k_clean_nodot = k_clean.removesuffix(".")
    skel = _skeleton_key(clean)
    skel_nodot = skel.removesuffix(".")

    if ko_flavour := flavour_lines_by_norm.get(k_raw) or flavour_lines_by_norm.get(
        k_clean
    ):
        return ko_flavour, "unique_flavour"

    for comp in compiled_games:
        exact_map = comp["exactStats"]
        for cand_k in (k_clean, k_clean_nodot, k_raw):
            if cand_k in exact_map:
                return f"{exact_map[cand_k]}{suffix_ko}", "exactStats"
        for field_name in ("nodeNames", "gems", "items"):
            if hit := comp[field_name].get(k_raw) or comp[field_name].get(k_clean):
                return hit, field_name
        tpl_map = comp["statTemplates"]
        if ko_tpl := tpl_map.get(skel) or tpl_map.get(skel_nodot):
            return f"{ko_tpl}{suffix_ko}", "statTemplates"
        if m_alloc := _ALLOCATES_RE.match(clean):
            if ko_node := comp["nodeNames"].get(_norm_key(m_alloc.group(1))):
                return f"{ko_node} 할당{suffix_ko}", "allocates"
        if m_fn := _FROM_NOTHING_RE.match(clean):
            ks = m_fn.group(1).strip()
            ko_ks = comp["nodeNames"].get(_norm_key(ks), ks)
            return (
                f"{ko_ks} 반경 내 패시브 스킬을 트리에 연결하지 않고 할당 가능{suffix_ko}",
                "fromNothing",
            )
        if m_grant := _GRANTS_SKILL_RE.match(clean):
            lvl, sk_name = m_grant.group(1), m_grant.group(2).strip()
            sk_key = _norm_key(sk_name)
            if ko_skill := comp["gems"].get(sk_key) or comp["items"].get(sk_key):
                lvl_txt = f"{lvl}레벨 " if lvl else ""
                return f"스킬 부여: {lvl_txt}{ko_skill}{suffix_ko}", "grantsSkill"
    return None


def _compile_game_lookup(loc: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "exactStats": {
            _norm_key(k): v
            for k, v in (loc.get("exactStats") or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        },
        "nodeNames": {
            _norm_key(k): v
            for k, v in (loc.get("nodeNames") or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        },
        "gems": {
            _norm_key(k): v
            for k, v in (loc.get("gems") or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        },
        "items": {
            _norm_key(k): v
            for k, v in (loc.get("items") or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        },
        "statTemplates": {
            _norm_key(row["en"]): row["ko"]
            for row in (loc.get("statTemplates") or ())
            if isinstance(row, Mapping)
            and isinstance(row.get("en"), str)
            and isinstance(row.get("ko"), str)
        },
    }


def _build_hash_reverse_index(
    game_dicts: Mapping[GameId, Mapping[str, Any]],
    flavour_bundle: Mapping[str, Any],
    raw_files: Mapping[GameId, Path],
    lua_roots: Mapping[GameId, Path],
    extra_texts: Iterable[str] = (),
) -> dict[str, str]:
    candidates: set[str] = set(extra_texts)
    for loc in game_dicts.values():
        for field in ("exactStats", "nodeNames", "gems", "items"):
            candidates.update(
                k for k in (loc.get(field) or {}).keys() if isinstance(k, str)
            )
        for row in loc.get("statTemplates") or ():
            if isinstance(row, Mapping) and isinstance(row.get("en"), str):
                candidates.add(row["en"])
    for game_entries in flavour_bundle.values():
        if not isinstance(game_entries, Mapping):
            continue
        for entry in game_entries.values():
            if not isinstance(entry, Mapping):
                continue
            lines = [str(ln) for ln in (entry.get("en") or ()) if ln]
            candidates.update(lines)
            if lines:
                candidates.add(" ".join(lines))
    for raw_path in raw_files.values():
        if not raw_path.is_file():
            continue
        try:
            raw = json.loads(raw_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for pair_key in ("exactPairs", "flavourPairs"):
            for pair in raw.get(pair_key) or ():
                if isinstance(pair, (list, tuple)) and pair:
                    en = str(pair[0] or "")
                    if en:
                        candidates.add(en)
                        candidates.update(en.splitlines())
    for root in lua_roots.values():
        if not root.is_dir():
            continue
        for sub in (root / "src" / "Data" / "Skills", root / "src" / "TreeData"):
            if not sub.is_dir():
                continue
            for lua_file in sub.rglob("*.lua"):
                try:
                    txt = lua_file.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for m in _LUA_QUOTED_TEXT_RE.findall(txt):
                    candidates.add(m)

    reverse: dict[str, str] = {}
    for cand in candidates:
        for variant in (cand, cand.strip()):
            if not variant:
                continue
            digest = sha256(variant.encode("utf-8")).hexdigest()
            reverse.setdefault(digest, variant)
    return reverse


def audit_and_prune_mt_cache(
    mt_path: Path,
    game_dicts: Mapping[GameId, Mapping[str, Any]],
    flavour_bundle: Mapping[str, Any],
    raw_files: Mapping[GameId, Path] | None = None,
    lua_roots: Mapping[GameId, Path] | None = None,
    *,
    mode: Literal["audit", "prune", "clear"] = "audit",
    extra_candidates: Iterable[str] = (),
) -> dict[str, Any]:
    """mt_cache_ko.json의 임시 번역을 공식 사전과 대조해 감사하거나 대체된 항목을 제거한다."""
    if not mt_path.is_file():
        if mode == "clear":
            _atomic_write_bytes(mt_path, b"{}\n")
        return {
            "path": str(mt_path),
            "mode": mode,
            "beforeCount": 0,
            "afterCount": 0,
            "removedCount": 0,
            "replaced": [],
            "untranslatedKnown": [],
            "unidentifiedCount": 0,
        }

    raw_bytes = mt_path.read_bytes()
    try:
        mt_data = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ClientI18nError(
            f"mt_cache_ko.json 파싱에 실패했습니다 ({mt_path}): {exc}"
        ) from exc
    if not isinstance(mt_data, dict):
        raise ClientI18nError(
            f"mt_cache_ko.json 최상위 타입이 dict가 아닙니다: {mt_path}"
        )

    before_count = len(mt_data)
    if mode == "clear":
        _atomic_write_bytes(mt_path, b"{}\n")
        return {
            "path": str(mt_path),
            "mode": mode,
            "beforeCount": before_count,
            "afterCount": 0,
            "removedCount": before_count,
            "replaced": [],
            "untranslatedKnown": [],
            "unidentifiedCount": 0,
        }

    compiled_games = [_compile_game_lookup(loc) for loc in game_dicts.values()]
    flavour_lines_by_norm: dict[str, str] = {}
    for game_entries in flavour_bundle.values():
        if not isinstance(game_entries, Mapping):
            continue
        for entry in game_entries.values():
            if not isinstance(entry, Mapping):
                continue
            en_list = entry.get("en") or ()
            ko_list = entry.get("ko") or ()
            if not en_list or not ko_list:
                continue
            for idx, en_ln in enumerate(en_list):
                if idx < len(ko_list) and en_ln and ko_list[idx]:
                    flavour_lines_by_norm.setdefault(
                        _norm_key(str(en_ln)), str(ko_list[idx])
                    )
            if len(en_list) == len(ko_list):
                flavour_lines_by_norm.setdefault(
                    _norm_key(" ".join(str(x) for x in en_list)),
                    " ".join(str(x) for x in ko_list),
                )

    reverse_idx = _build_hash_reverse_index(
        game_dicts,
        flavour_bundle,
        raw_files or {},
        lua_roots or {},
        extra_texts=extra_candidates,
    )

    kept: dict[str, Any] = {}
    replaced: list[dict[str, str]] = []
    untranslated_known: list[dict[str, str]] = []
    unidentified_count = 0

    for digest, mt_ko in mt_data.items():
        en_orig = reverse_idx.get(digest)
        if en_orig is None:
            unidentified_count += 1
            kept[digest] = mt_ko
            continue
        hit = _resolve_official_mt_candidate(
            en_orig, compiled_games, flavour_lines_by_norm
        )
        if hit is not None:
            official_ko, source_kind = hit
            replaced.append(
                {
                    "hash": digest[:12],
                    "en": en_orig,
                    "mtKo": str(mt_ko),
                    "officialKo": official_ko,
                    "source": source_kind,
                }
            )
            if mode == "audit":
                kept[digest] = mt_ko
        else:
            untranslated_known.append(
                {"hash": digest[:12], "en": en_orig, "mtKo": str(mt_ko)}
            )
            kept[digest] = mt_ko

    removed_count = 0
    if mode == "prune" and len(kept) != before_count:
        _atomic_write_bytes(
            mt_path,
            (json.dumps(kept, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
                "utf-8"
            ),
        )
        removed_count = before_count - len(kept)

    return {
        "path": str(mt_path),
        "mode": mode,
        "beforeCount": before_count,
        "afterCount": len(kept),
        "removedCount": removed_count,
        "replaced": replaced,
        "untranslatedKnown": untranslated_known,
        "unidentifiedCount": unidentified_count,
    }


def audit_coverage(
    games: Sequence[GameId],
    *,
    runtime_dir: Path = DEFAULT_RUNTIME_DIR,
    bundle_dir: Path = DEFAULT_BUNDLE_DIR,
    flavour_path: Path = DEFAULT_FLAVOUR_BUNDLE,
    cache_dir: Path = DEFAULT_I18N_CACHE,
) -> dict[str, Any]:
    """게임별 클라이언트 최신성 · 번들 커버리지 · Config/Flavour/MT 누락 항목을 종합 점검한다."""
    manifest_path = bundle_dir / "manifest.json"
    manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = {}

    flavour_data: dict[str, Any] = {"poe1": {}, "poe2": {}}
    if flavour_path.is_file():
        flavour_data = json.loads(
            gzip.decompress(flavour_path.read_bytes()).decode("utf-8")
        )

    loc_catalog = LocalizationCatalog(cache_dir)
    kw_catalog = KeywordCatalog(cache_dir)

    report_games: dict[str, Any] = {}
    game_dicts: dict[GameId, Mapping[str, Any]] = {}
    raw_files: dict[GameId, Path] = {}
    lua_roots: dict[GameId, Path] = {}
    actions: list[dict[str, Any]] = []

    for game in games:
        local_inputs = discover_local_inputs(game)
        client_root = _resolve_client_root(local_inputs)
        archive_stat = (
            local_inputs.archive.stat()
            if local_inputs.archive and local_inputs.archive.is_file()
            else None
        )
        export_stat = (
            local_inputs.export.stat()
            if local_inputs.export and local_inputs.export.is_file()
            else None
        )
        kw_path = (
            (client_root / "pob-ai-i18n" / "keywords_ko.json")
            if client_root and game == "poe2"
            else None
        )
        kw_stat = kw_path.stat() if kw_path and kw_path.is_file() else None

        export_stale = bool(
            archive_stat
            and (
                export_stat is None
                or export_stat.st_mtime_ns < archive_stat.st_mtime_ns
            )
        )
        kw_stale = bool(
            game == "poe2"
            and archive_stat
            and (kw_stat is None or kw_stat.st_mtime_ns < archive_stat.st_mtime_ns)
        )
        if export_stale or kw_stale:
            actions.append(
                {
                    "game": game,
                    "type": "extract_required",
                    "reason": "클라이언트 아카이브가 로컬 추출 파일보다 최신입니다.",
                }
            )

        loc_data: Mapping[str, Any] = {}
        try:
            loc_data = loc_catalog.read_cached_snapshot(game)["data"]
            game_dicts[game] = loc_data
        except Exception:
            if (dict_local := local_inputs.dictionary()) is not None:
                loc_data = dict_local
                game_dicts[game] = dict_local

        kw_data: Mapping[str, Any] = {}
        if game == "poe2":
            try:
                kw_data = kw_catalog.read_cached_snapshot()["data"]
            except Exception:
                kw_data = {}

        # Config 누락 항목 점검 (엔진 기동 가능 시)
        config_missing: dict[str, Any] = {"available": False}
        try:
            with Engine(game=game) as eng:
                opts = eng.config_options()
            cfg = config_translations(game, opts, loc_data, kw_data)
            missing_sub = sorted(
                {
                    o["subSection"]
                    for o in opts
                    if o.get("subSection") and o["subSection"] not in cfg["subSections"]
                }
            )
            missing_lbl = [
                {"optionId": o["optionId"], "label": o["label"]}
                for o in opts
                if o.get("label")
                and "label" not in cfg["options"].get(o["optionId"], {})
            ]
            missing_tip = [
                {"optionId": o["optionId"], "tooltip": o["tooltip"]}
                for o in opts
                if o.get("tooltip")
                and "tooltip" not in cfg["options"].get(o["optionId"], {})
            ]
            config_missing = {
                "available": True,
                "missingSubSections": missing_sub,
                "missingLabels": missing_lbl,
                "missingTooltips": missing_tip,
            }
            if missing_sub or missing_lbl or missing_tip:
                actions.append(
                    {
                        "game": game,
                        "type": "config_translations_missing",
                        "count": len(missing_sub) + len(missing_lbl) + len(missing_tip),
                        "detail": config_missing,
                    }
                )
        except (EngineError, OSError) as exc:
            config_missing = {"available": False, "reason": str(exc)}

        # Flavour 현황 점검
        g_flavour = flavour_data.get(game) or {}
        flavour_total = len(g_flavour)
        flavour_with_ko = sum(
            1 for v in g_flavour.values() if isinstance(v, Mapping) and v.get("ko")
        )
        flavour_missing_names = [
            name
            for name, v in g_flavour.items()
            if isinstance(v, Mapping) and not v.get("ko")
        ]
        lua_path = _flavour_lua_path(game)
        unregistered_lua: list[str] = []
        if lua_path is not None:
            unregistered_lua = [
                name
                for name in parse_lua_flavour_file(lua_path)
                if name not in g_flavour
            ]

        lua_roots[game] = _lua_repo_root(game)
        raw_candidate = runtime_dir / f"raw_{game}.json"
        if raw_candidate.is_file():
            raw_files[game] = raw_candidate

        manifest_game = (manifest.get("games") or {}).get(game, {})
        report_games[game] = {
            "archivePresent": archive_stat is not None,
            "exportPresent": export_stat is not None,
            "exportStale": export_stale,
            "keywordsExportPresent": kw_stat is not None if game == "poe2" else None,
            "keywordsExportStale": kw_stale if game == "poe2" else None,
            "manifestTreeVersion": manifest_game.get("treeVersion"),
            "manifestDictionaries": manifest_game.get("dictionaries"),
            "flavour": {
                "total": flavour_total,
                "withKo": flavour_with_ko,
                "missingKo": len(flavour_missing_names),
                "missingKoSample": flavour_missing_names[:15],
                "unregisteredInLua": unregistered_lua[:15],
            },
            "configMissing": config_missing,
        }

    mt_report = audit_and_prune_mt_cache(
        cache_dir / "mt_cache_ko.json",
        game_dicts,
        flavour_data,
        raw_files=raw_files,
        lua_roots=lua_roots,
        mode="audit",
    )
    if mt_report["replaced"]:
        actions.append(
            {
                "type": "mt_cache_prune_recommended",
                "count": len(mt_report["replaced"]),
            }
        )

    return {
        "games": report_games,
        "mtCache": mt_report,
        "actionRequired": actions,
    }


def _run_verify_tests(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    existing = [rel for rel in DEFAULT_VERIFY_TESTS if (repo_root / rel).is_file()]
    if not existing:
        raise ClientI18nError("검증용 pytest 대상 파일을 하나도 찾을 수 없습니다.")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root)
    _log(f"[검증] pytest {len(existing)}개 파일 실행 중...")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *existing],
        cwd=str(repo_root),
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if proc.returncode != 0:
        detail = (proc.stdout or "") + "\n" + (proc.stderr or "")
        raise ClientI18nError(
            f"검증 게이트 pytest 실패 (exit={proc.returncode}):\n{detail.strip()}"
        )
    summary_line = ""
    for line in reversed(proc.stdout.splitlines()):
        if line.strip():
            summary_line = line.strip()
            break
    return {"files": existing, "summary": summary_line}


def run_sync(args: argparse.Namespace) -> dict[str, Any]:
    """추출 · 컴파일 · 플레이버 · 캐시 · 번들 · MT 정리 · 검증까지 일괄 실행한다."""
    games = _expand_games(args.game)
    runtime_dir = args.runtime_dir.expanduser().resolve()
    bundle_dir = args.bundle_dir.expanduser().resolve()
    flavour_path = args.flavour_bundle.expanduser().resolve()
    cache_dir = args.cache_dir.expanduser().resolve()
    schema_override = (
        args.schema.expanduser().resolve() if args.schema is not None else None
    )

    if args.reinstall_extractor:
        ensure_extractor_runtime(runtime_dir, reinstall=True)

    extract_results: dict[str, Any] = {}
    flavour_results: dict[str, Any] = {}
    refresh_results: dict[str, Any] = {}

    loc_catalog = LocalizationCatalog(cache_dir)
    kw_catalog = KeywordCatalog(cache_dir)

    for game in games:
        local_inputs = discover_local_inputs(game)
        client_root = _resolve_client_root(local_inputs)
        raw_out = runtime_dir / f"raw_{game}.json"

        archive = local_inputs.archive
        archive_stat = archive.stat() if archive and archive.is_file() else None
        export_stat = (
            local_inputs.export.stat()
            if local_inputs.export and local_inputs.export.is_file()
            else None
        )
        kw_path = (
            (client_root / "pob-ai-i18n" / "keywords_ko.json")
            if client_root and game == "poe2"
            else None
        )
        kw_stat = kw_path.stat() if kw_path and kw_path.is_file() else None

        needs_extract = args.force_extract or (
            archive_stat is not None
            and (
                export_stat is None
                or export_stat.st_mtime_ns < archive_stat.st_mtime_ns
                or (
                    game == "poe2"
                    and (
                        kw_stat is None
                        or kw_stat.st_mtime_ns < archive_stat.st_mtime_ns
                    )
                )
            )
        )

        if args.skip_extract:
            extract_results[game] = {"skipped": True, "reason": "--skip-extract"}
        elif archive_stat is None:
            raise ClientI18nError(
                f"{game} 클라이언트 아카이브(Content.ggpk 또는 Bundles2/_.index.bin)를 찾을 수 없습니다. "
                f"{game.upper()}_CLIENT_DIR 환경변수를 설정하거나 --skip-extract를 사용하세요."
            )
        elif not needs_extract:
            _log(
                f"[스킵] {game} 로컬 사전이 클라이언트 아카이브보다 최신이므로 GGPK 추출을 생략합니다 (--force-extract로 강제 가능)."
            )
            extract_results[game] = {"skipped": True, "reason": "up-to-date"}
        else:
            if client_root is None:
                raise ClientI18nError(
                    f"{game} 클라이언트 루트 디렉터리를 해석할 수 없습니다."
                )
            assert archive is not None
            extract_info = run_ggpk_extract(
                game,
                archive,
                runtime_dir,
                raw_out,
                refresh_schema=args.refresh_schema,
                schema_override=schema_override,
                strict_schema=args.strict_schema,
            )
            raw_payload = json.loads(raw_out.read_text(encoding="utf-8"))
            ko_payload, kw_payload = compile_raw_extraction(raw_payload, game)
            written = write_local_exports(client_root, game, ko_payload, kw_payload)
            extract_results[game] = {
                "skipped": False,
                "meta": extract_info.get("meta"),
                "warnings": extract_info.get("warnings", []),
                **written,
            }

        # 플레이버 번들 보강 (raw_<game>.json이 디스크에 있으면 반영)
        if args.skip_flavour:
            flavour_results[game] = {"skipped": True, "reason": "--skip-flavour"}
        elif raw_out.is_file():
            raw_payload = json.loads(raw_out.read_text(encoding="utf-8"))
            _log(f"[플레이버] {game} 고유 아이템 플레이버 텍스트 매칭 및 보강 중...")
            flavour_results[game] = update_unique_flavour_bundle(
                flavour_path,
                game,
                raw_payload.get("flavourPairs", ()),
                _flavour_lua_path(game),
            )
        else:
            flavour_results[game] = {
                "skipped": True,
                "reason": "raw 추출 파일이 없어 건너뜀",
            }

        # 캐시 강제 갱신
        _log(f"[캐시] {game} 한국어 사전 캐시 갱신 중...")
        loc_data = loc_catalog.get(game, refresh=True)
        refresh_entry: dict[str, Any] = {
            "sources": loc_data["sources"],
            "unavailableSources": loc_data["unavailableSources"],
        }
        if game == "poe2":
            _log("[캐시] PoE2 키워드 캐시 갱신 중...")
            kw_data = kw_catalog.get("poe2", refresh=True)
            refresh_entry["keywordSources"] = kw_data["sources"]
            refresh_entry["keywordUnavailableSources"] = kw_data["unavailableSources"]
            refresh_entry["keywordCount"] = len(kw_data["keywords"])
        refresh_results[game] = refresh_entry

    bundle_manifest: dict[str, Any] | None = None
    if not args.skip_bundle:
        _log("[번들] 정적 압축 i18n 번들 export 중...")
        bundle_manifest = export_bundle(cache_dir, bundle_dir)

    if args.build_db:
        _log("[DB] 정적 도감 번들(build_db_bundle) 재생성 중...")
        proc_db = subprocess.run(
            [
                sys.executable,
                "-m",
                "pob_ai.web.build_db_bundle",
                "--out",
                str(DEFAULT_DB_OUT_DIR),
                "--i18n-dir",
                str(bundle_dir),
            ],
            cwd=str(REPO_ROOT),
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
        )
        if proc_db.returncode != 0:
            raise ClientI18nError(
                f"build_db_bundle 실패:\n{(proc_db.stderr or proc_db.stdout).strip()}"
            )

    coverage_after = audit_coverage(
        games,
        runtime_dir=runtime_dir,
        bundle_dir=bundle_dir,
        flavour_path=flavour_path,
        cache_dir=cache_dir,
    )

    mt_mode: Literal["audit", "prune", "clear"] = (
        "clear" if args.clear_mt else ("audit" if args.keep_mt else "prune")
    )
    flavour_data = (
        json.loads(gzip.decompress(flavour_path.read_bytes()).decode("utf-8"))
        if flavour_path.is_file()
        else {}
    )
    game_dicts: dict[GameId, Mapping[str, Any]] = {}
    raw_files: dict[GameId, Path] = {}
    lua_roots: dict[GameId, Path] = {}
    for g in games:
        try:
            game_dicts[g] = loc_catalog.read_cached_snapshot(g)["data"]
        except Exception:
            pass
        if (rp := runtime_dir / f"raw_{g}.json").is_file():
            raw_files[g] = rp
        lua_roots[g] = _lua_repo_root(g)

    mt_result = audit_and_prune_mt_cache(
        cache_dir / "mt_cache_ko.json",
        game_dicts,
        flavour_data,
        raw_files=raw_files,
        lua_roots=lua_roots,
        mode=mt_mode,
    )

    verify_result: dict[str, Any] | None = None
    if not args.skip_verify:
        verify_result = _run_verify_tests(REPO_ROOT)

    return {
        "ok": True,
        "games": games,
        "extract": extract_results,
        "flavour": flavour_results,
        "refresh": refresh_results,
        "bundleExported": bundle_manifest is not None,
        "manifest": bundle_manifest,
        "mtCache": mt_result,
        "coverage": coverage_after["games"],
        "actionRequired": coverage_after["actionRequired"],
        "verify": verify_result,
    }


def _print_check_human(report: Mapping[str, Any]) -> None:
    print("=== 클라이언트 한국어 동기화 점검 리포트 ===")
    for game, info in report["games"].items():
        print(f"\n[{game.upper()}]")
        print(
            f"  아카이브: {'있음' if info['archivePresent'] else '없음'} | "
            f"로컬 ko.json: {'있음' if info['exportPresent'] else '없음'} "
            f"(stale={info['exportStale']})"
        )
        if game == "poe2":
            print(
                f"  로컬 keywords_ko.json: {'있음' if info['keywordsExportPresent'] else '없음'} "
                f"(stale={info['keywordsExportStale']})"
            )
        fl = info["flavour"]
        print(
            f"  고유 플레이버: {fl['withKo']}/{fl['total']} "
            f"(미번역 {fl['missingKo']}건, Lua 미등록 {len(fl['unregisteredInLua'])}건)"
        )
        cfg = info["configMissing"]
        if cfg.get("available"):
            print(
                "  Config 누락: "
                f"subSections={len(cfg['missingSubSections'])}, "
                f"labels={len(cfg['missingLabels'])}, "
                f"tooltips={len(cfg['missingTooltips'])}"
            )
    mt = report["mtCache"]
    print(
        f"\n[임시번역 mt_cache_ko.json] 총 {mt['beforeCount']}건 | "
        f"공식 대체 가능 {len(mt['replaced'])}건 | "
        f"공식 미매칭(확인됨) {len(mt['untranslatedKnown'])}건 | "
        f"미식별 해시 {mt['unidentifiedCount']}건"
    )
    if report["actionRequired"]:
        print("\n[후속 조치 필요 (actionRequired)]")
        for act in report["actionRequired"]:
            print(f"  - {act}")


def _print_sync_human(report: Mapping[str, Any]) -> None:
    print("=== 클라이언트 한국어 동기화 완료 ===")
    for game in report["games"]:
        ext = report["extract"].get(game, {})
        flv = report["flavour"].get(game, {})
        print(f"\n[{game.upper()}]")
        if ext.get("skipped"):
            print(f"  추출: 건너뜀 ({ext.get('reason')})")
        else:
            print(f"  추출·저장: {ext.get('koPath')} ({ext.get('counts')})")
        if not flv.get("skipped"):
            print(
                f"  플레이버: {flv['afterWithKo']}/{flv['afterTotal']} "
                f"(+{flv['filledExisting']} 채움, +{flv['addedNew']} 신규)"
            )
    mt = report["mtCache"]
    print(
        f"\n[MT 캐시 정리({mt['mode']})] {mt['beforeCount']} -> {mt['afterCount']}건 "
        f"(제거 {mt['removedCount']}건)"
    )
    if report["verify"]:
        print(f"[검증] {report['verify']['summary']}")
    if report["actionRequired"]:
        print("\n[에이전트 후속 수동 조치 필요 항목]")
        print(json.dumps(report["actionRequired"], ensure_ascii=False, indent=2))
    else:
        print("\n[후속 수동 조치] 없음 (Config/추출/번들/MT 모두 최신)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common_paths(target: argparse.ArgumentParser) -> None:
        target.add_argument(
            "--game",
            choices=("poe1", "poe2", "all"),
            default="poe2",
            help="대상 게임 (기본값: poe2)",
        )
        target.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
        target.add_argument("--bundle-dir", type=Path, default=DEFAULT_BUNDLE_DIR)
        target.add_argument(
            "--flavour-bundle", type=Path, default=DEFAULT_FLAVOUR_BUNDLE
        )
        target.add_argument("--cache-dir", type=Path, default=DEFAULT_I18N_CACHE)
        target.add_argument(
            "--json", action="store_true", help="에이전트 파싱용 JSON 출력"
        )

    add_common_paths(
        sub.add_parser("check", help="클라이언트 패치 · 번들 · 누락 항목 점검")
    )

    p_sync = sub.add_parser(
        "sync",
        help="클라이언트 GGPK 추출 + 플레이버 보강 + 번들 export + MT 정리 + 검증 일괄 실행",
    )
    add_common_paths(p_sync)
    p_sync.add_argument(
        "--force-extract",
        action="store_true",
        help="타임스탬프가 최신이어도 GGPK 재추출 강제",
    )
    p_sync.add_argument(
        "--skip-extract",
        action="store_true",
        help="GGPK 추출 생략 (기존 ko.json / raw JSON 사용)",
    )
    p_sync.add_argument(
        "--refresh-schema",
        action="store_true",
        help="dat-schema(schema.min.json) 강제 재다운로드",
    )
    p_sync.add_argument(
        "--schema",
        type=Path,
        default=None,
        help="사용자 지정 schema.min.json 경로",
    )
    p_sync.add_argument(
        "--strict-schema",
        action="store_true",
        help="테이블 후행 컬럼 확장(schemaLen < actualLen) 허용 없이 엄격 Fail-Loud 검증",
    )
    p_sync.add_argument(
        "--reinstall-extractor",
        action="store_true",
        help="격리 런타임 Node 패키지 재설치",
    )
    p_sync.add_argument("--skip-flavour", action="store_true")
    p_sync.add_argument("--skip-bundle", action="store_true")
    p_sync.add_argument(
        "--build-db",
        action="store_true",
        help="pob_ai/web/data/db 도감 번들도 함께 재생성",
    )
    mt_group = p_sync.add_mutually_exclusive_group()
    mt_group.add_argument(
        "--keep-mt",
        action="store_true",
        help="mt_cache_ko.json 감사만 하고 삭제하지 않음",
    )
    mt_group.add_argument(
        "--clear-mt",
        action="store_true",
        help="mt_cache_ko.json을 빈 객체({})로 초기화",
    )
    p_sync.add_argument(
        "--skip-verify",
        action="store_true",
        help="마지막 pytest 검증 게이트 생략",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            report = audit_coverage(
                _expand_games(args.game),
                runtime_dir=args.runtime_dir.expanduser().resolve(),
                bundle_dir=args.bundle_dir.expanduser().resolve(),
                flavour_path=args.flavour_bundle.expanduser().resolve(),
                cache_dir=args.cache_dir.expanduser().resolve(),
            )
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                _print_check_human(report)
            return 0
        if args.command == "sync":
            report = run_sync(args)
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                _print_sync_human(report)
            return 0
        parser.error(f"알 수 없는 명령입니다: {args.command}")
    except ClientI18nError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
