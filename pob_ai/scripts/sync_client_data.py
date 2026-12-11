#!/usr/bin/env python3
"""로컬 PoE 클라이언트 데이터의 한국어 번들과 젬 오버레이를 점검하거나 동기화한다."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Literal

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pob_ai.games import GameId  # noqa: E402
from pob_ai.scripts import sync_client_gems, sync_client_i18n  # noqa: E402
from pob_ai.scripts.ggpk_runtime import (  # noqa: E402
    DEFAULT_RUNTIME_DIR,
    GgpkRuntimeError,
    discover_client_archive,
    discover_client_inputs,
)

Target = Literal["i18n", "gems"]
TARGETS: tuple[Target, ...] = ("i18n", "gems")
GAMES: tuple[GameId, ...] = ("poe1", "poe2")


def _parse_targets(value: str) -> tuple[Target, ...]:
    requested = [part.strip() for part in value.split(",")]
    invalid = set(requested).difference(TARGETS)
    if invalid:
        raise argparse.ArgumentTypeError("대상은 i18n, gems 중에서 선택하세요.")
    if len(requested) != len(set(requested)):
        raise argparse.ArgumentTypeError("같은 대상을 한 번만 지정하세요.")
    # 젬 이름의 한국어 사전이 먼저 준비되도록 실행 순서를 고정한다.
    return tuple(target for target in TARGETS if target in requested)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("check", "아카이브, 사전 및 PoB와 클라이언트 젬 차이 점검"),
        ("sync", "한국어 번들과 젬 오버레이의 순차 동기화"),
    ):
        subparser = commands.add_parser(command, help=help_text)
        subparser.add_argument("--game", choices=(*GAMES, "all"), default="poe2")
        subparser.add_argument(
            "--targets",
            type=_parse_targets,
            default=TARGETS,
            metavar="i18n,gems",
            help="쉼표로 나눈 대상 목록 (기본값: i18n,gems)",
        )
        subparser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
        subparser.add_argument(
            "--bundle-dir", type=Path, help="i18n용 한국어 번들 경로"
        )
        subparser.add_argument(
            "--flavour-bundle", type=Path, help="i18n용 플레이버 번들 경로"
        )
        subparser.add_argument("--cache-dir", type=Path, help="i18n용 한국어 캐시 경로")
        subparser.add_argument("--json", action="store_true", help="JSON 리포트 출력")
        if command == "sync":
            subparser.epilog = (
                "PoE 2 젬 동기화에 필요한 0.5 PoB 기준 번들은 "
                "POB_GEM_BASELINE_DIR 환경변수로 지정할 수 있습니다."
            )
            subparser.add_argument(
                "--force-extract",
                action="store_true",
                help="기존 추출 결과가 최신이어도 선택한 데이터를 다시 추출",
            )
    return parser


def _run_i18n(args: argparse.Namespace, games: Sequence[GameId]) -> dict[str, Any]:
    argv = [args.command, "--game", args.game, "--runtime-dir", str(args.runtime_dir)]
    for option in ("bundle_dir", "flavour_bundle", "cache_dir"):
        value = getattr(args, option)
        if value is not None:
            argv.extend(("--" + option.replace("_", "-"), str(value)))
    if args.command == "sync" and args.force_extract:
        argv.append("--force-extract")
    options = sync_client_i18n.build_parser().parse_args(argv)
    if args.command == "sync":
        return sync_client_i18n.run_sync(options)
    return sync_client_i18n.audit_coverage(
        games,
        runtime_dir=options.runtime_dir.expanduser().resolve(),
        bundle_dir=options.bundle_dir.expanduser().resolve(),
        flavour_path=options.flavour_bundle.expanduser().resolve(),
        cache_dir=options.cache_dir.expanduser().resolve(),
    )


def run(args: argparse.Namespace) -> dict[str, Any]:
    games = tuple(game for game in GAMES if args.game in (game, "all"))
    runtime_dir = args.runtime_dir.expanduser().resolve()
    report: dict[str, Any] = {
        "schemaVersion": 1,
        "command": args.command,
        "game": args.game,
        "targets": list(args.targets),
        "status": "ok",
        "results": {},
    }
    stage = "preflight"
    try:
        if games == ("poe1",) and args.targets == ("gems",):
            raise GgpkRuntimeError(
                "PoE 1 젬 마이닝은 지원하지 않습니다. --targets i18n을 사용하세요."
            )
        # 번역 캐시와 새 젬이 같은 설치본을 보도록 통합 실행은 i18n 탐색 결과를 공유한다.
        archives = (
            {game: discover_client_inputs(game).archive for game in games}
            if "i18n" in args.targets
            else {"poe2": discover_client_archive("poe2")}
        )
        report["archives"] = {
            game: str(path) if path is not None else None
            for game, path in archives.items()
        }
        gem_baseline = None
        if args.command == "sync":
            # 다음 단계의 선행 조건을 먼저 확인해 아카이브 누락에 따른 부분 쓰기를 방지한다.
            for game, archive in archives.items():
                if archive is None:
                    raise GgpkRuntimeError(
                        f"{game} 클라이언트 아카이브를 찾을 수 없습니다. "
                        f"{game.upper()}_CLIENT_DIR 환경변수에 설치 폴더를 지정하세요."
                    )
            if "gems" in args.targets and "poe2" in games:
                gem_baseline = sync_client_gems.resolve_gem_baseline()

        if "i18n" in args.targets:
            stage = "i18n"
            report["results"]["i18n"] = _run_i18n(args, games)

        if "gems" in args.targets:
            stage = "gems"
            gems: dict[str, Any] = {}
            if "poe1" in games:
                gems["poe1"] = {
                    "status": "unsupported",
                    "reason": "클라이언트 젬 마이닝은 PoE 2만 지원합니다.",
                }
            if "poe2" in games:
                archive = archives["poe2"]
                if archive is None:
                    raise GgpkRuntimeError(
                        "PoE 2 클라이언트 아카이브를 찾을 수 없습니다. "
                        "POE2_CLIENT_DIR 환경변수에 설치 폴더를 지정하세요."
                    )
                if args.command == "sync":
                    result = sync_client_gems.sync_client_gems(
                        game="poe2",
                        archive=archive,
                        runtime_dir=runtime_dir,
                        force_extract=args.force_extract,
                        baseline=gem_baseline,
                    )
                else:
                    result = sync_client_gems.check_client_gems(
                        game="poe2", archive=archive, runtime_dir=runtime_dir
                    )
                client_only = result.get("clientOnlyGems")
                if not isinstance(client_only, list):
                    raise GgpkRuntimeError(
                        "젬 마이닝 결과에 클라이언트 전용 목록이 없습니다."
                    )
                gems["poe2"] = {
                    key: value
                    for key, value in result.items()
                    if key != "clientOnlyGems"
                }
                report["clientOnlyGems"] = client_only
                report["clientOnlyGemsCount"] = len(client_only)
            report["results"]["gems"] = gems
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        report["status"] = "error"
        report["error"] = {"stage": stage, "message": str(error)}
    return report


def _print_human(report: dict[str, Any]) -> None:
    if report["status"] == "error":
        error = report["error"]
        print(f"[오류] {error['stage']} 단계 — {error['message']}", file=sys.stderr)
    for game, archive in report.get("archives", {}).items():
        print(f"{game} 클라이언트 아카이브  {archive or '없음'}")
    for target in report["results"]:
        print(f"{target} {report['command']} 완료")
    i18n = report["results"].get("i18n", {})
    for action in i18n.get("actionRequired", []):
        print(f"확인 필요 {action.get('game', '')} {action.get('type', '')}".strip())
    for game, result in report["results"].get("gems", {}).items():
        if result.get("status") == "unsupported":
            print(f"{game} — {result['reason']}")
        if verification := result.get("overlayVerification"):
            print(
                f"{game} 1.0 이력 검증 · 젬 {verification['verifiedGemCount']}개 · "
                f"관측 {verification['verifiedObservationCount']}건 일치"
            )
            if verification["clientGemContentChanged"]:
                print(f"{game} 클라이언트 젬 데이터 해시 갱신")
    if "clientOnlyGemsCount" in report:
        print(f"PoB에 없는 클라이언트 젬 {report['clientOnlyGemsCount']}개")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = run(args)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        _print_human(report)
    return int(report["status"] == "error")


if __name__ == "__main__":
    raise SystemExit(main())
