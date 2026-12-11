"""PoE2 지난 패치 소급 백필 도구: 릴리즈 태그 선정, 보관된 태그 건너뛰기, 옛 태그 추출의 재현성."""

from __future__ import annotations

import copy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import shutil

import pytest

from pob_ai.engine import default_poe2_repo_root
from pob_ai.scripts import backfill_db_history as tool
from pob_ai.scripts.backfill_db_history import BackfillError, ReleaseTag
from pob_ai.web.db_history import encode_snapshot, load_archive, read_snapshot

_ARCHIVE = tool.REPO_ROOT / "pob_ai" / "web" / "data" / "db_history"
_PATCH_ENDS = ["v0.5.0", "v0.9.0", "v0.12.2", "v0.15.0", "v0.24.0"]


def _tag(name: str, tree: str) -> ReleaseTag:
    version = tuple(int(part) for part in name[1:].split("."))
    return ReleaseTag(name, version, name.ljust(40, "0"), 0, tree)


@pytest.fixture(scope="module")
def repo() -> Path:
    """릴리즈 태그 트리가 남아 있는 로컬 PoB2 체크아웃. 없으면 건너뛴다."""
    root = default_poe2_repo_root()
    if not (root / ".git").exists():
        pytest.skip("PoB2 체크아웃이 없습니다")
    try:
        tool._git(root, "rev-parse", "--verify", "v0.5.0^{tree}")
    except BackfillError:
        pytest.skip("PoB2 체크아웃에 v0.5.0 태그 트리가 없습니다")
    return root


def test_tree_versions_and_patch_end_selection() -> None:
    lua = 'treeVersionList = { "0_1", "0_2", "0_3", }\nlegacyTargetVersions = { }'
    assert tool.tree_versions(lua) == ["0_1", "0_2", "0_3"]
    with pytest.raises(BackfillError, match="treeVersionList"):
        tool.tree_versions("return { }")

    # 트리 버전(게임 패치)마다 마지막 태그를 고르고, 지금 패치는 실시간 캡처 몫이라 뺀다.
    tags = [
        _tag("v0.10.0", "0_3"),
        _tag("v0.2.0", "0_1"),
        _tag("v0.9.0", "0_2"),
        _tag("v0.5.0", "0_1"),
        _tag("v0.24.0", "1_0"),
    ]
    picked = tool.select_patch_ends(tags, "1_0")
    assert [tag.name for tag in picked] == ["v0.5.0", "v0.9.0", "v0.10.0"]
    assert picked[0].pob_version == "0.5.0"


@pytest.mark.poe2
def test_release_tags_follow_the_poe2_tree_list(repo: Path) -> None:
    tags = tool.release_tags(repo)
    by_name = {tag.name: tag for tag in tags}
    assert by_name["v0.5.0"].tree_version == "0_1"
    # PoE1 시절 태그(최신 트리 3_25 등)는 이 게임의 트리 목록에 없으므로 빠진다.
    assert all(not tag.tree_version.startswith("3_") for tag in tags)
    current = tool.current_tree_version(repo)
    picked = tool.select_patch_ends(tags, current)
    assert [tag.name for tag in picked] == _PATCH_ENDS
    assert [tag.committed_at for tag in picked] == sorted(
        tag.committed_at for tag in picked
    )


@pytest.mark.poe2
def test_backfill_skips_archived_tags_without_extracting(
    repo: Path, tmp_path: Path
) -> None:
    """보관소에 같은 커밋 스냅샷이 있으면 압축을 풀거나 엔진을 띄우지 않는다."""
    history_dir = tmp_path / "history"
    shutil.copytree(_ARCHIVE / tool.GAME, history_dir / tool.GAME)
    work_dir = tmp_path / "work"
    picked = tool.select_patch_ends(
        tool.release_tags(repo), tool.current_tree_version(repo)
    )
    results = tool.backfill(repo, history_dir, work_dir, picked)
    assert [(r["tag"], r["status"]) for r in results] == [
        (name, "exists") for name in _PATCH_ENDS
    ]
    assert not work_dir.exists()


def test_export_fails_loudly_without_a_pob_checkout(tmp_path: Path) -> None:
    with pytest.raises(BackfillError, match="추출 실패|시간"):
        tool.export_tag(tmp_path / "no-pob", tmp_path / "out.json.gz")
    assert not (tmp_path / "out.json.gz").exists()


@pytest.mark.poe2
def test_oldest_tag_backfill_reproduces_the_archive(repo: Path, tmp_path: Path) -> None:
    """가장 오래된 태그를 다시 풀고 추출하면 보관된 스냅샷·매니페스트와 바이트까지 같다."""
    source = _ARCHIVE / tool.GAME
    history_dir = tmp_path / "history"
    shutil.copytree(source, history_dir / tool.GAME)
    manifest_path = history_dir / tool.GAME / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    oldest = manifest["snapshots"].pop(0)
    assert oldest["snapshotId"] == "poe2-0.5.0-0_1"
    manifest_path.write_bytes(
        json.dumps(manifest, ensure_ascii=False, indent=2).encode() + b"\n"
    )
    (history_dir / tool.GAME / oldest["file"]).unlink()
    [tag] = [tag for tag in tool.release_tags(repo) if tag.name == "v0.5.0"]

    [result] = tool.backfill(repo, history_dir, tmp_path / "work", [tag])
    assert (result["status"], result["snapshotId"]) == ("created", "poe2-0.5.0-0_1")
    assert result["manifestVersion"] == "0.5.0"
    assert (history_dir / tool.GAME / oldest["file"]).read_bytes() == (
        source / oldest["file"]
    ).read_bytes()
    assert load_archive(history_dir, tool.GAME) == load_archive(_ARCHIVE, tool.GAME)
    assert not (tmp_path / "work").exists()


@pytest.mark.poe2
def test_migrate_rewrites_an_old_format_snapshot_in_place(
    repo: Path, tmp_path: Path
) -> None:
    """altQuality 이전 형식으로 보관된 0.5 스냅샷을 v0.24.0 재추출로 제자리에서 지금 형식으로 바꾼다."""
    source = _ARCHIVE / tool.GAME
    history_dir = tmp_path / "history"
    game_dir = history_dir / tool.GAME
    shutil.copytree(source, game_dir)
    manifest_path = game_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    [entry] = [
        meta
        for meta in manifest["snapshots"]
        if meta["snapshotId"] == "poe2-0.24.0-0_5"
    ]
    current = read_snapshot(source, entry, tool.GAME)
    # 형식이 넓어지기 전에 보관된 모습: 같은 내용에서 젬의 altQuality 줄만 없다.
    old = copy.deepcopy(current)
    for gem in old["categories"]["gems"].values():
        gem["lines"].pop("altQuality", None)
    raw = encode_snapshot(old)
    assert raw != encode_snapshot(current)
    (game_dir / entry["file"]).write_bytes(gzip.compress(raw))
    entry.update(sha256=sha256(raw).hexdigest(), bytes=len(raw))
    manifest_path.write_bytes(
        json.dumps(manifest, ensure_ascii=False, indent=2).encode() + b"\n"
    )
    work_dir = tmp_path / "work"
    with pytest.raises(BackfillError, match="없는 스냅샷"):
        tool.migrate(repo, history_dir, work_dir, ["poe2-9.9.9-9_9"])

    [result] = tool.migrate(repo, history_dir, work_dir, [entry["snapshotId"]])
    gemling = sum(
        "altQuality" in gem["lines"] for gem in current["categories"]["gems"].values()
    )
    assert (result["status"], result["added"]) == (
        "migrated",
        {"gems.lines.altQuality": gemling},
    )
    assert (game_dir / entry["file"]).read_bytes() == (
        source / entry["file"]
    ).read_bytes()
    assert load_archive(history_dir, tool.GAME) == load_archive(_ARCHIVE, tool.GAME)
    assert not work_dir.exists()
