#!/usr/bin/env python3
"""PoB 릴리즈 태그로 DB 버전 이력에 지난 게임 패치 스냅샷을 소급해 채우는 CLI (PoE2).

게임 패치(패시브 트리 버전)마다 마지막 PoB2 릴리즈 태그를 고른다. 원본 체크아웃은 건드리지 않고
`git archive`로 작업 폴더에 풀어, 태그마다 별도 프로세스(엔진 워커 1개)로 DB를 추출한 뒤 태그 커밋
시각 순서대로 `pob_ai/web/data/db_history/poe2/`에 끼워 넣는다. 같은 커밋의 스냅샷이 이미 있으면
추출하지 않고 건너뛰므로 몇 번이고 다시 실행해도 된다. 지금 패치(체크아웃 HEAD의 트리 버전)는
`build_db_bundle --capture-history`가 맡는다. PoE1은 엔진이 PoE1 체크아웃 경로를 바꿀 수 없어 아직 지원하지 않는다.

스냅샷 투영에 새 경로가 더해지면(예: 젬링 추가 퀄리티 `altQuality`) 그 전에 보관된 스냅샷은
`migrate`로 같은 커밋을 다시 추출해 제자리에서 형식을 옮긴다. ID·라벨·캡처 시각은 그대로이고,
새 형식 경로 밖에서 하나라도 다르면 아무것도 쓰지 않고 실패한다.

사용 예시:
  python pob_ai/scripts/backfill_db_history.py plan
  python pob_ai/scripts/backfill_db_history.py run
  python pob_ai/scripts/backfill_db_history.py run --tags v0.12.2 v0.15.0
  python pob_ai/scripts/backfill_db_history.py migrate --snapshots poe2-0.24.0-0_5 poe2-0.24.0-1_0
  python pob_ai/scripts/backfill_db_history.py report
번들 반영: python -m pob_ai.web.build_db_bundle --from-bundle pob_ai/out/db --out pob_ai/out/db --games poe2
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pob_ai.engine import default_poe2_repo_root  # noqa: E402
from pob_ai.games import GameId  # noqa: E402
from pob_ai.web.db_diff import CATEGORIES, diff_snapshots  # noqa: E402
from pob_ai.web.db_history import (  # noqa: E402
    DEFAULT_HISTORY_DIR,
    HistoryArchiveError,
    backfill_snapshot,
    encode_snapshot,
    load_archive,
    migrate_snapshot_format,
    project_snapshot,
    read_snapshot,
)

GAME: GameId = "poe2"
DEFAULT_WORK_DIR = REPO_ROOT / "pob_ai" / "out" / "tmp_pob2_backfill"
EXPORT_TIMEOUT_SECONDS = 1800
GIT_TIMEOUT_SECONDS = 300
GAME_VERSIONS_PATH = "src/GameVersions.lua"

_BUNDLE_HINT = (
    "번들에 반영하려면: python -m pob_ai.web.build_db_bundle "
    "--from-bundle pob_ai/out/db --out pob_ai/out/db --games poe2"
)
_RELEASE_TAG = re.compile(r"^v(\d+(?:\.\d+)+)$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_TREE_LIST = re.compile(r"treeVersionList\s*=\s*\{([^}]*)\}")
_TREE_VERSION = re.compile(r'"(\d+_\d+)"')


class BackfillError(RuntimeError):
    """백필을 계속할 수 없는 실패(git·압축 풀기·엔진 추출). 건너뛰지 않고 명령을 멈춘다."""


@dataclass(frozen=True)
class ReleaseTag:
    """릴리즈 태그 하나. tree_version은 그 태그의 최신 패시브 트리(= 게임 패치)다."""

    name: str
    version: tuple[int, ...]
    commit: str
    committed_at: int
    tree_version: str

    @property
    def pob_version(self) -> str:
        return ".".join(str(part) for part in self.version)


# ---------------------------------------------------------------------------
# 태그 조회와 선정
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str, stdin: bytes | None = None) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            input=stdin,
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BackfillError(f"git {args[0]}을 실행하지 못했습니다: {exc}") from exc
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip()[:400]
        raise BackfillError(f"git {' '.join(args[:3])} 실패: {message}")
    return result.stdout


def tree_versions(game_versions_lua: str) -> list[str]:
    """GameVersions.lua의 treeVersionList를 적힌 순서(오래된 것 먼저)대로 돌려준다."""
    match = _TREE_LIST.search(game_versions_lua)
    versions = _TREE_VERSION.findall(match.group(1)) if match else []
    if not versions:
        raise BackfillError("GameVersions.lua에서 treeVersionList를 찾지 못했습니다")
    return versions


def _blobs(repo: Path, specs: Sequence[str]) -> list[str | None]:
    """`커밋:경로` 목록의 파일 내용을 한 번의 git 호출로 읽는다. 그 커밋에 파일이 없으면 None."""
    output = _git(repo, "cat-file", "--batch", stdin=("\n".join(specs) + "\n").encode())
    contents: list[str | None] = []
    position = 0
    for spec in specs:
        end = output.index(b"\n", position)
        header = output[position:end].decode("utf-8", "replace")
        position = end + 1
        if header == f"{spec} missing":
            contents.append(None)
            continue
        parts = header.split(" ")
        if len(parts) != 3 or parts[1] != "blob":
            raise BackfillError(
                f"git cat-file이 {spec}에 예상 밖의 응답을 했습니다: {header}"
            )
        size = int(parts[2])
        contents.append(output[position : position + size].decode("utf-8"))
        position += size + 1
    return contents


def _objects_exist(repo: Path, specs: Sequence[str]) -> list[bool]:
    """git 객체 이름 목록이 로컬에 있는지 한 번의 git 호출로 확인한다."""
    output = _git(
        repo, "cat-file", "--batch-check", stdin=("\n".join(specs) + "\n").encode()
    )
    lines = output.decode("utf-8", "replace").splitlines()
    if len(lines) != len(specs):
        raise BackfillError("git cat-file --batch-check 응답 줄 수가 요청과 다릅니다")
    return [not line.endswith(" missing") for line in lines]


def _commit_times(repo: Path, commits: Sequence[str]) -> dict[str, int]:
    if not commits:
        return {}
    output = _git(repo, "log", "--no-walk=unsorted", "--format=%H %ct", *commits)
    times = {}
    for line in output.decode("utf-8").splitlines():
        commit, _, stamp = line.partition(" ")
        times[commit] = int(stamp)
    missing = [commit for commit in commits if commit not in times]
    if missing:
        raise BackfillError(f"커밋 시각을 읽지 못했습니다: {missing[:3]}")
    return times


def current_tree_version(repo: Path) -> str:
    """체크아웃 HEAD의 최신 트리 버전(= 지금 패치)."""
    [content] = _blobs(repo, [f"HEAD:{GAME_VERSIONS_PATH}"])
    if content is None:
        raise BackfillError(f"{repo}의 HEAD에 {GAME_VERSIONS_PATH}가 없습니다")
    return tree_versions(content)[-1]


def release_tags(repo: Path) -> list[ReleaseTag]:
    """이 체크아웃 게임의 릴리즈 태그(버전 순).

    최신 트리가 HEAD의 트리 목록에 없는 태그(포크 이전 PoE1 태그)와 트리 버전 파일이 없던
    시절의 태그는 이 게임의 패치가 아니므로 뺀다. 태그 커밋이 로컬에 없으면(얕은 clone)
    어느 태그가 패치의 마지막인지 알 수 없으므로 실패한다.
    """
    [head_versions] = _blobs(repo, [f"HEAD:{GAME_VERSIONS_PATH}"])
    if head_versions is None:
        raise BackfillError(f"{repo}의 HEAD에 {GAME_VERSIONS_PATH}가 없습니다")
    known = set(tree_versions(head_versions))
    refs = _git(
        repo,
        "for-each-ref",
        "--format=%(refname:short)%09%(objecttype)%09%(objectname)%09%(*objectname)",
        "refs/tags",
    ).decode("utf-8")
    candidates: list[tuple[str, tuple[int, ...], str]] = []
    for line in refs.splitlines():
        name, kind, target, peeled = line.split("\t")
        match = _RELEASE_TAG.fullmatch(name)
        commit = peeled if kind == "tag" else target
        if match and _COMMIT.fullmatch(commit):
            version = tuple(int(part) for part in match.group(1).split("."))
            candidates.append((name, version, commit))
    present = _objects_exist(
        repo, [f"{commit}^{{tree}}" for _, _, commit in candidates]
    )
    absent = [
        name for (name, _, _), ok in zip(candidates, present, strict=True) if not ok
    ]
    if absent:
        raise BackfillError(
            f"태그 커밋이 로컬에 없습니다(얕은 clone): {absent[:5]}. 원본 체크아웃에서 태그를 받으세요."
        )
    lua_files = _blobs(
        repo, [f"{commit}:{GAME_VERSIONS_PATH}" for _, _, commit in candidates]
    )
    dated = [
        (name, version, commit, tree_versions(lua)[-1])
        for (name, version, commit), lua in zip(candidates, lua_files, strict=True)
        if lua is not None
    ]
    ours = [entry for entry in dated if entry[3] in known]
    times = _commit_times(repo, [commit for _, _, commit, _ in ours])
    return sorted(
        (
            ReleaseTag(name, version, commit, times[commit], tree)
            for name, version, commit, tree in ours
        ),
        key=lambda tag: tag.version,
    )


def select_patch_ends(
    tags: Sequence[ReleaseTag], current_tree: str
) -> list[ReleaseTag]:
    """트리 버전(게임 패치)마다 마지막 릴리즈 태그. 지금 패치는 실시간 캡처가 맡으므로 뺀다."""
    last: dict[str, ReleaseTag] = {}
    for tag in sorted(tags, key=lambda tag: tag.version):
        last[tag.tree_version] = tag
    return sorted(
        (tag for tree, tag in last.items() if tree != current_tree),
        key=lambda tag: tag.version,
    )


# ---------------------------------------------------------------------------
# 태그 추출
# ---------------------------------------------------------------------------


def extract_commit(repo: Path, commit: str, target: Path, *, label: str) -> None:
    """원본 체크아웃은 그대로 두고 커밋의 파일을 target에 푼다. label은 오류 메시지용 이름이다."""
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            ["git", "-C", str(repo), "archive", "--format=tar", commit],
            stdout=subprocess.PIPE,
            stderr=errors,
        )
        assert process.stdout is not None
        try:
            with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
                archive.extractall(target, filter="data")
        finally:
            process.stdout.close()
            code = process.wait(timeout=GIT_TIMEOUT_SECONDS)
        errors.seek(0)
        message = errors.read().decode("utf-8", "replace").strip()[:400]
    if code != 0:
        raise BackfillError(f"git archive {label} 실패: {message}")
    if not (target / "src" / "Launch.lua").is_file():
        raise BackfillError(f"{label} 압축을 풀었지만 src/Launch.lua가 없습니다")


def _export_child(out: Path) -> int:
    """(자식 프로세스) POB2_REPO_ROOT 체크아웃에서 DB를 추출해 스냅샷 파일을 쓰고 요약 JSON을 출력한다."""
    from pob_ai.web.build_db_bundle import export_game_sections

    sections = export_game_sections(GAME, include_icons=False)
    content = project_snapshot(
        GAME,
        items=sections.details["items"],
        gems=sections.details["gems"],
        socketables=sections.details["socketables"],
        tree_layout=sections.tree_layout,
    )
    out.write_bytes(gzip.compress(encode_snapshot(content), compresslevel=6, mtime=0))
    summary = {
        "pobVersion": sections.pob_version,
        "treeVersion": sections.tree_version,
        "exportErrors": sections.export_errors or [],
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def export_tag(root: Path, out: Path) -> dict[str, Any]:
    """풀어 둔 체크아웃 하나를 별도 프로세스(엔진 워커 1개)로 추출한다."""
    env = {**os.environ, "POB2_REPO_ROOT": str(root), "PYTHONIOENCODING": "utf-8"}
    try:
        result = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "export",
                "--out",
                str(out),
            ],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=EXPORT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BackfillError(
            f"{root.name} 추출 프로세스를 실행하지 못했습니다: {exc}"
        ) from exc
    lines = result.stdout.strip().splitlines()
    if result.returncode != 0 or not lines or not out.is_file():
        raise BackfillError(f"{root.name} 추출 실패:\n{result.stderr.strip()[-2000:]}")
    summary: dict[str, Any] = json.loads(lines[-1])
    return summary


# ---------------------------------------------------------------------------
# 백필
# ---------------------------------------------------------------------------


def extract_snapshot(
    repo: Path, commit: str, label: str, work_dir: Path, *, keep_work: bool = False
) -> tuple[dict[str, Any], dict[str, Any]]:
    """커밋 하나를 작업 폴더에 풀어 별도 프로세스로 추출하고 (스냅샷 내용, 추출 요약)을 돌려준다."""
    target = work_dir / label
    out = work_dir / f"{label}.snapshot.json.gz"
    try:
        extract_commit(repo, commit, target, label=label)
        summary = export_tag(target, out)
        if summary["exportErrors"]:
            # 빠진 항목은 다음 스냅샷과 비교할 때 거짓 '추가/제거'가 되므로 저장하지 않는다.
            raise BackfillError(
                f"{label} 추출에서 {len(summary['exportErrors'])}건이 빠졌습니다: "
                f"{summary['exportErrors'][:3]}"
            )
        content: dict[str, Any] = json.loads(gzip.decompress(out.read_bytes()))
    finally:
        # 압축을 풀다 실패해도 반쯤 풀린 폴더를 남기지 않는다.
        if not keep_work:
            if target.exists():
                shutil.rmtree(target)
            out.unlink(missing_ok=True)
    return content, summary


def _remove_empty_work_dir(work_dir: Path, keep_work: bool) -> None:
    if not keep_work and work_dir.is_dir() and not any(work_dir.iterdir()):
        work_dir.rmdir()


def backfill(
    repo: Path,
    history_dir: Path,
    work_dir: Path,
    tags: Sequence[ReleaseTag],
    *,
    keep_work: bool = False,
) -> list[dict[str, Any]]:
    """태그마다 스냅샷을 소급 캡처한다. 같은 커밋 스냅샷이 이미 있으면 추출하지 않는다."""
    results = []
    for tag in tags:
        archived = {
            meta["sourceRevision"]: meta for meta in load_archive(history_dir, GAME)
        }
        existing = archived.get(tag.commit)
        if existing is not None:
            results.append(
                {
                    "tag": tag.name,
                    "status": "exists",
                    "snapshotId": existing["snapshotId"],
                }
            )
            continue
        content, summary = extract_snapshot(
            repo, tag.commit, tag.name, work_dir, keep_work=keep_work
        )
        if summary["treeVersion"] != tag.tree_version:
            raise BackfillError(
                f"{tag.name}의 엔진 트리 {summary['treeVersion']}가 태그 트리 {tag.tree_version}와 다릅니다"
            )
        result = backfill_snapshot(
            history_dir,
            GAME,
            content,
            pob_version=tag.pob_version,
            tree_version=tag.tree_version,
            source_revision=tag.commit,
            captured_at=tag.committed_at,
        )
        results.append(
            {
                "tag": tag.name,
                "status": "created" if result.created else "same-content",
                "snapshotId": result.meta["snapshotId"],
                "manifestVersion": summary["pobVersion"],
                "counts": result.meta["counts"],
            }
        )
    _remove_empty_work_dir(work_dir, keep_work)
    return results


def migrate(
    repo: Path,
    history_dir: Path,
    work_dir: Path,
    snapshot_ids: Sequence[str],
    *,
    keep_work: bool = False,
) -> list[dict[str, Any]]:
    """보관된 스냅샷마다 그 커밋을 지금 코드로 다시 추출해 제자리에서 형식을 옮긴다.

    형식 추가 경로 밖에서 하나라도 다르면 그 스냅샷은 쓰지 않고 멈춘다(앞서 옮긴 것은 남는다).
    """
    metas = {meta["snapshotId"]: meta for meta in load_archive(history_dir, GAME)}
    unknown = [snapshot_id for snapshot_id in snapshot_ids if snapshot_id not in metas]
    if unknown:
        raise BackfillError(f"{GAME} 보관소에 없는 스냅샷입니다: {unknown}")
    results = []
    for snapshot_id in dict.fromkeys(snapshot_ids):
        meta = metas[snapshot_id]
        content, summary = extract_snapshot(
            repo, meta["sourceRevision"], snapshot_id, work_dir, keep_work=keep_work
        )
        result = migrate_snapshot_format(
            history_dir,
            GAME,
            snapshot_id,
            content,
            pob_version=summary["pobVersion"],
            tree_version=summary["treeVersion"],
            source_revision=meta["sourceRevision"],
        )
        results.append(
            {
                "snapshotId": snapshot_id,
                "status": "migrated" if result.migrated else "unchanged",
                "added": result.added,
                "sha256": result.meta["sha256"],
            }
        )
    _remove_empty_work_dir(work_dir, keep_work)
    return results


def interval_counts(history_dir: Path) -> list[dict[str, Any]]:
    """보관소의 인접 스냅샷 구간마다 카테고리별 buff/nerf/adjusted/added/removed 건수."""
    metas = load_archive(history_dir, GAME)
    game_dir = history_dir / GAME
    rows: list[dict[str, Any]] = []
    if not metas:
        return rows
    previous = read_snapshot(game_dir, metas[0], GAME)
    for before_meta, after_meta in zip(metas, metas[1:], strict=False):
        current = read_snapshot(game_dir, after_meta, GAME)
        per_category: dict[str, Counter[str]] = {
            category: Counter() for category in CATEGORIES
        }
        for entry in diff_snapshots(previous, current)["entries"]:
            per_category[entry["category"]][entry["direction"]] += 1
        previous = current
        rows.append(
            {
                "from": before_meta["snapshotId"],
                "to": after_meta["snapshotId"],
                "fromLabel": before_meta["label"],
                "toLabel": after_meta["label"],
                "categories": {
                    category: dict(sorted(counts.items()))
                    for category, counts in per_category.items()
                },
            }
        )
    return rows


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _date(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%d")


def _selected(repo: Path, names: Sequence[str] | None) -> list[ReleaseTag]:
    tags = release_tags(repo)
    if not names:
        return select_patch_ends(tags, current_tree_version(repo))
    by_name = {tag.name: tag for tag in tags}
    unknown = [name for name in names if name not in by_name]
    if unknown:
        raise BackfillError(f"이 게임의 릴리즈 태그가 아닙니다: {unknown}")
    return sorted((by_name[name] for name in names), key=lambda tag: tag.version)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("plan", "패치별 마지막 태그와 보관 여부를 보여준다(읽기 전용)"),
        ("run", "고른 태그를 추출해 보관소에 시간순으로 넣는다"),
    ):
        command = sub.add_parser(name, help=text)
        command.add_argument(
            "--repo", type=Path, default=None, help="PoB2 git 체크아웃"
        )
        command.add_argument("--history-dir", type=Path, default=DEFAULT_HISTORY_DIR)
        command.add_argument(
            "--tags", nargs="+", default=None, help="자동 선정 대신 쓸 태그"
        )
    run = sub.choices["run"]
    migrate_command = sub.add_parser(
        "migrate",
        help="보관된 스냅샷을 같은 커밋을 지금 형식으로 다시 추출해 제자리에서 바꾼다",
    )
    migrate_command.add_argument(
        "--repo", type=Path, default=None, help="PoB2 git 체크아웃"
    )
    migrate_command.add_argument(
        "--history-dir", type=Path, default=DEFAULT_HISTORY_DIR
    )
    migrate_command.add_argument(
        "--snapshots", nargs="+", required=True, help="형식을 옮길 스냅샷 ID"
    )
    for command in (run, migrate_command):
        command.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
        command.add_argument(
            "--keep-work", action="store_true", help="풀어 둔 체크아웃 폴더를 남긴다"
        )
    report = sub.add_parser(
        "report", help="보관소 구간별 변경 건수를 보여준다(읽기 전용)"
    )
    report.add_argument("--history-dir", type=Path, default=DEFAULT_HISTORY_DIR)
    export = sub.add_parser(
        "export", help="(내부용) POB2_REPO_ROOT를 추출해 스냅샷 파일을 쓴다"
    )
    export.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "export":
            return _export_child(args.out)
        if args.command == "report":
            for row in interval_counts(args.history_dir):
                print(f"{row['fromLabel']} → {row['toLabel']}")
                for category, counts in row["categories"].items():
                    print(f"  {category:12} {counts}")
            return 0
        repo = (args.repo or default_poe2_repo_root()).resolve()
        if args.command == "migrate":
            for result in migrate(
                repo,
                args.history_dir,
                args.work_dir,
                args.snapshots,
                keep_work=args.keep_work,
            ):
                print(json.dumps(result, ensure_ascii=False))
            print(_BUNDLE_HINT)
            return 0
        tags = _selected(repo, args.tags)
        if args.command == "plan":
            archived = {
                meta["sourceRevision"]: meta["snapshotId"]
                for meta in load_archive(args.history_dir, GAME)
            }
            for tag in tags:
                status = archived.get(tag.commit, "not archived")
                print(
                    f"{tag.tree_version:6} {tag.name:9} {tag.commit[:12]} "
                    f"{_date(tag.committed_at)}  {status}"
                )
            return 0
        for result in backfill(
            repo, args.history_dir, args.work_dir, tags, keep_work=args.keep_work
        ):
            print(json.dumps(result, ensure_ascii=False))
        print(_BUNDLE_HINT)
        return 0
    except (BackfillError, HistoryArchiveError) as exc:
        print(f"backfill_db_history: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
