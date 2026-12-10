"""POB AGENT 티어별 병렬 pytest 실행기 (실제 엔진 유지 · 안전 메모리 워커 수 자동 산정).

사용 예:
  python pob_ai/scripts/run_tests.py fast          # 단위·웹·엔진·진단·검증 빠른 회귀 (~700건)
  python pob_ai/scripts/run_tests.py unit          # 순수 파이썬 단위 테스트 (~300건, 수 초)
  python pob_ai/scripts/run_tests.py web           # 웹·관리자·번역·신(Sin) 테스트
  python pob_ai/scripts/run_tests.py engine        # PoB 1 / PoE 2 엔진 코어 테스트
  python pob_ai/scripts/run_tests.py compat        # 업스트림 동기화 호환성 게이트
  python pob_ai/scripts/run_tests.py full          # 전체 스위트(search/improve/discover/agent 포함)
  python pob_ai/scripts/run_tests.py fast -k rune  # 추가 pytest 인자 그대로 전달
"""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pob_ai.engine._workers import available_memory, memory_slots  # noqa: E402

_UNIT_TARGETS = (
    "pob_ai/tests/test_admin_analytics.py",
    "pob_ai/tests/test_config_i18n.py",
    "pob_ai/tests/test_feedback_inbox.py",
    "pob_ai/tests/test_feedback_webhook.py",
    "pob_ai/tests/test_i18n_bundle.py",
    "pob_ai/tests/test_item_assets.py",
    "pob_ai/tests/test_keyword_aliases.py",
    "pob_ai/tests/test_keyword_definitions.py",
    "pob_ai/tests/test_keywords.py",
    "pob_ai/tests/test_localization.py",
    "pob_ai/tests/test_localization_local.py",
    "pob_ai/tests/test_localization_mt.py",
    "pob_ai/tests/test_localization_sources.py",
    "pob_ai/tests/test_session_store.py",
    "pob_ai/tests/test_sin_character.py",
    "pob_ai/tests/test_sin_mechanic_query.py",
    "pob_ai/tests/test_sync_upstream.py",
    "pob_ai/tests/test_tree_asset_refresh.py",
    "pob_ai/tests/engine/test_build_input.py",
    "pob_ai/tests/validate/test_profile.py",
)

_COMPAT_TARGETS = (
    "pob_ai/tests/test_web_upstream_compat.py",
    "pob_ai/tests/test_i18n_bundle.py",
    "pob_ai/tests/test_sync_upstream.py",
    "pob_ai/tests/engine/test_base_names.py",
    "pob_ai/tests/engine/test_offhand.py",
    "pob_ai/tests/engine/test_rune_sockets.py",
    "pob_ai/tests/engine/test_game_detection.py",
)


def _has_xdist() -> bool:
    return importlib.util.find_spec("xdist") is not None


def _recommended_workers(mode: str) -> int:
    """가용 CPU 코어와 실제 여유 물리 메모리를 바탕으로 안전한 xdist 워커 수를 계산한다."""
    if not _has_xdist():
        return 0
    cpus = os.cpu_count() or 2
    if mode == "unit":
        return min(8, max(2, cpus // 2))
    # 엔진 테스트 워커는 각자 최대 1~2개 LuaJIT 프로세스(~0.4~0.8 GiB)를 띄우므로 여유 RAM에 맞춰 제한
    mem_cap = memory_slots(available_memory())
    if mem_cap <= 0:
        mem_cap = 2
    cpu_cap = max(2, cpus // 4)
    upper = 6 if mode in ("fast", "web", "engine", "compat") else 6
    return max(2, min(upper, cpu_cap, max(2, mem_cap)))


def build_pytest_command(
    mode: str,
    *,
    workers: int | None = None,
    serial: bool = False,
    extra_args: list[str] | None = None,
) -> list[str]:
    cmd = [sys.executable, "-m", "pytest", "-c", "pob_ai/pytest.ini"]

    if mode == "unit":
        cmd.extend(_UNIT_TARGETS)
    elif mode == "compat":
        cmd.extend(_COMPAT_TARGETS)
    else:
        cmd.append("pob_ai/tests")
        if mode == "fast":
            cmd.extend(["-m", "not slow"])
        elif mode == "web":
            cmd.extend(["-m", "web"])
        elif mode == "engine":
            cmd.extend(["-m", "engine"])
        elif mode == "full":
            pass
        else:
            raise ValueError(f"알 수 없는 실행 모드입니다: {mode}")

    resolved_workers = (
        0 if serial else (_recommended_workers(mode) if workers is None else workers)
    )
    if resolved_workers > 1 and _has_xdist():
        # 모듈/스코프 단위로 분배해 공유 PoB 엔진(PoE1/PoE2)과 complete_build·described 픽스처 재사용 극대화
        cmd.extend(["-n", str(resolved_workers), "--dist", "loadscope"])

    if extra_args:
        cmd.extend(extra_args)
    else:
        cmd.append("-q")
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="POB AGENT 티어별 병렬 pytest 실행기 (실제 PoB 엔진 유지)"
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="fast",
        choices=("fast", "unit", "web", "engine", "compat", "full"),
        help="실행 티어 (기본값: fast)",
    )
    parser.add_argument(
        "--workers",
        "-w",
        type=int,
        default=None,
        help="xdist 워커 수 직접 지정 (0 또는 1이면 직렬 실행)",
    )
    parser.add_argument(
        "--serial",
        action="store_true",
        help="xdist 병렬화를 끄고 단일 프로세스로 직렬 실행",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="실행할 pytest 명령만 출력하고 종료",
    )
    args, extra = parser.parse_known_args(argv)
    cmd = build_pytest_command(
        args.mode,
        workers=args.workers,
        serial=args.serial,
        extra_args=extra,
    )
    print(f"[run_tests] mode={args.mode} cmd={' '.join(cmd)}", flush=True)
    if args.dry_run:
        return 0
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    root_str = str(REPO_ROOT)
    if root_str not in existing_pp.split(os.pathsep):
        env["PYTHONPATH"] = f"{root_str}{os.pathsep}{existing_pp}" if existing_pp else root_str
    return subprocess.run(cmd, cwd=REPO_ROOT, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
