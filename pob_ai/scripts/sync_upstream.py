#!/usr/bin/env python3
"""원본 PoB 1 · PoB 2 업스트림 조회·동기화·POE2_REVISION 고정·한국어 번들 갱신·호환성 게이트·운영 배포 통합 CLI.

에이전트(Antigravity / Codex / Claude)와 운영자가 동일한 단일 명령으로
업스트림 업데이트를 누락 없이 안전하게 수행하도록 설계되었습니다.

사용 예시:
  python pob_ai/scripts/sync_upstream.py check
  python pob_ai/scripts/sync_upstream.py check --json
  python pob_ai/scripts/sync_upstream.py sync
  python pob_ai/scripts/sync_upstream.py sync --commit
  python pob_ai/scripts/sync_upstream.py sync --deploy
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import gzip
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile
import zlib


REPO_ROOT = Path(__file__).resolve().parents[2]
POE2_DEFAULT_DIR = REPO_ROOT / "pob_ai" / "out" / "PathOfBuilding-PoE2"
DOCKER_COMPOSE_PATH = REPO_ROOT / "docker-compose.yml"
DOCKERFILE_PATH = REPO_ROOT / "pob_ai" / "web" / "Dockerfile"
RUNBOOK_PATH = REPO_ROOT / "pob_ai" / "docs" / "BETA_LAUNCH_RUNBOOK.md"
I18N_MANIFEST_PATH = REPO_ROOT / "pob_ai" / "web" / "data" / "i18n" / "manifest.json"
DEPLOY_PS1_PATH = REPO_ROOT / "pob_ai" / "scripts" / "deploy_prod.ps1"

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
COMPOSE_POE2_RE = re.compile(
    r'(POE2_REVISION:\s*"\$\{POE2_REVISION:-)([0-9a-f]{40})(\}")'
)
DOCKERFILE_POE2_RE = re.compile(r"(ARG\s+POE2_REVISION=)([0-9a-f]{40})")
RUNBOOK_POE2_RE = re.compile(r"(^(?:#\s*)?POE2_REVISION=)([0-9a-f]{40})$", re.MULTILINE)

# 업스트림 반영 직후 자동 실행할 핵심 호환성 게이트 테스트 목록
# (존재하는 파일만 자동 수집하여 Codex/Claude가 추가한 스모크 테스트도 자동 포함)
DEFAULT_COMPAT_TESTS: tuple[str, ...] = (
    "pob_ai/tests/engine/test_base_names.py",
    "pob_ai/tests/engine/test_offhand.py",
    "pob_ai/tests/engine/test_rune_sockets.py",
    "pob_ai/tests/engine/test_worker_budget.py",
    "pob_ai/tests/test_web_equipment_projection.py",
    "pob_ai/tests/test_web_upstream_compat.py",
    "pob_ai/tests/test_web_db.py",
    "pob_ai/tests/test_web_db_history.py",
    "pob_ai/tests/test_poe2_weapon_set3.py",
    "pob_ai/tests/test_web_weapon_set3.py",
    "pob_ai/tests/test_poe2_weapon_set3_consumers.py",
    "pob_ai/tests/test_i18n_bundle.py",
    "pob_ai/tests/test_sync_upstream.py",
)

# PoE 2 1.0 신규 합류 주목 직업 (자동 하이라이트용)
WATCHED_POE2_CLASSES: tuple[str, ...] = ("Duelist", "Shadow", "Marauder", "Templar")


class SyncError(RuntimeError):
    """업스트림 동기화 단계에서 fail-loud 중단을 알리는 예외."""


@dataclass(frozen=True)
class TreeSummary:
    versions: list[str]
    latest_version: str | None
    classes: dict[str, list[str]]
    watched_present: list[str]


def _run(
    args: list[str],
    *,
    cwd: Path = REPO_ROOT,
    env: dict[str, str] | None = None,
    capture: bool = True,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=capture,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise SyncError(f"명령 실패 ({proc.returncode}): {' '.join(args)}\n{detail}")
    return proc


def _git(repo: Path, *args: str, check: bool = True) -> str:
    proc = _run(["git", "-C", str(repo), *args], cwd=repo, check=check)
    return proc.stdout.strip()


def validate_sha40(sha: str, label: str = "POE2_REVISION") -> str:
    cleaned = sha.strip()
    if not SHA40_RE.fullmatch(cleaned):
        raise SyncError(f"{label}은 40자 소문자 16진수 Git SHA여야 합니다: {sha!r}")
    return cleaned


def _version_sort_key(ver: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in ver.split("_"):
        if token.isdigit():
            parts.append(int(token))
        else:
            parts.append(-1)
    return tuple(parts)


def parse_tree_classes(tree_lua_text: str) -> dict[str, list[str]]:
    """PoB2 tree.lua의 classes 블록에서 직업 및 전직 목록을 추출한다."""
    match = re.search(r"\tclasses=\{(.+?)\n\t\},", tree_lua_text, re.DOTALL)
    if not match:
        return {}
    block = match.group(1)
    # 최상위 [1]={ ... } 블록 단위로 분리
    entries = re.split(r"\n\t\t\[\d+\]=\{", block)
    result: dict[str, list[str]] = {}
    for entry in entries:
        if not entry.strip():
            continue
        # 클래스 본체의 name="..."은 블록 말미에 들여쓰기 3탭(\t\t\tname="...")으로 위치
        cls_match = re.search(r'\n\t\t\tname="([^"]+)"', entry)
        if not cls_match:
            continue
        cls_name = cls_match.group(1)
        asc_names = re.findall(r'\n\t\t\t\t\tname="([^"]+)"', entry)
        result[cls_name] = asc_names
    return result


def inspect_poe2_tree(poe2_dir: Path) -> TreeSummary:
    """PoB2 체크아웃의 TreeData 버전들과 최신 트리의 직업/전직을 조회한다."""
    tree_root = poe2_dir / "src" / "TreeData"
    if not tree_root.is_dir():
        return TreeSummary(
            versions=[], latest_version=None, classes={}, watched_present=[]
        )
    versions = sorted(
        (
            p.name
            for p in tree_root.iterdir()
            if p.is_dir() and re.fullmatch(r"\d+_\d+", p.name)
        ),
        key=_version_sort_key,
    )
    latest = versions[-1] if versions else None
    classes: dict[str, list[str]] = {}
    if latest:
        tree_file = tree_root / latest / "tree.lua"
        if tree_file.is_file():
            classes = parse_tree_classes(
                tree_file.read_text(encoding="utf-8", errors="replace")
            )
    watched = [c for c in WATCHED_POE2_CLASSES if c in classes]
    return TreeSummary(
        versions=versions,
        latest_version=latest,
        classes=classes,
        watched_present=watched,
    )


def read_pinned_poe2_revisions(repo_root: Path = REPO_ROOT) -> dict[str, list[str]]:
    """docker-compose.yml / Dockerfile / BETA_LAUNCH_RUNBOOK.md에 고정된 POE2_REVISION 값을 읽는다."""
    compose = (repo_root / "docker-compose.yml").read_text(encoding="utf-8")
    dockerfile = (repo_root / "pob_ai" / "web" / "Dockerfile").read_text(
        encoding="utf-8"
    )
    runbook = (repo_root / "pob_ai" / "docs" / "BETA_LAUNCH_RUNBOOK.md").read_text(
        encoding="utf-8"
    )
    return {
        "docker-compose.yml": [m.group(2) for m in COMPOSE_POE2_RE.finditer(compose)],
        "pob_ai/web/Dockerfile": [
            m.group(2) for m in DOCKERFILE_POE2_RE.finditer(dockerfile)
        ],
        "pob_ai/docs/BETA_LAUNCH_RUNBOOK.md": [
            m.group(2) for m in RUNBOOK_POE2_RE.finditer(runbook)
        ],
    }


def update_pinned_poe2_revisions(
    new_sha: str, repo_root: Path = REPO_ROOT
) -> dict[str, int]:
    """모든 배포/문서 파일의 POE2_REVISION 고정 SHA를 일괄 갱신하고 사후 검증한다."""
    sha = validate_sha40(new_sha)
    targets: tuple[tuple[Path, re.Pattern[str], str, int], ...] = (
        (
            repo_root / "docker-compose.yml",
            COMPOSE_POE2_RE,
            rf"\g<1>{sha}\g<3>",
            1,
        ),
        (
            repo_root / "pob_ai" / "web" / "Dockerfile",
            DOCKERFILE_POE2_RE,
            rf"\g<1>{sha}",
            2,
        ),
        (
            repo_root / "pob_ai" / "docs" / "BETA_LAUNCH_RUNBOOK.md",
            RUNBOOK_POE2_RE,
            rf"\g<1>{sha}",
            1,
        ),
    )

    counts: dict[str, int] = {}
    for path, pattern, repl, min_expected in targets:
        if not path.is_file():
            raise SyncError(f"POE2_REVISION 대상 파일이 없습니다: {path}")
        original = path.read_text(encoding="utf-8")
        updated, n = pattern.subn(repl, original)
        if n < min_expected:
            raise SyncError(
                f"{path.relative_to(repo_root)}에서 POE2_REVISION 치환 횟수 부족 "
                f"(기대>={min_expected}, 실제={n})"
            )
        if updated != original:
            path.write_text(updated, encoding="utf-8", newline="\n")
        counts[str(path.relative_to(repo_root)).replace("\\", "/")] = n

    # 사후 검증: 모든 고정 지점이 새 SHA 하나와 100% 일치하는지 확인
    verify = read_pinned_poe2_revisions(repo_root)
    mismatched = {
        rel: vals
        for rel, vals in verify.items()
        if not vals or any(v != sha for v in vals)
    }
    if mismatched:
        raise SyncError(f"POE2_REVISION 사후 검증 불일치: {mismatched}")
    return counts


def _latest_tag(repo: Path, ref: str = "HEAD") -> str | None:
    proc = _run(
        ["git", "-C", str(repo), "describe", "--tags", "--abbrev=0", ref],
        cwd=repo,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def _commits_between(
    repo: Path, base_ref: str, target_ref: str, limit: int = 20
) -> tuple[int, list[str]]:
    count_str = _git(repo, "rev-list", "--count", f"{base_ref}..{target_ref}")
    count = int(count_str or "0")
    if count == 0:
        return 0, []
    log_out = _git(repo, "log", "--oneline", f"{base_ref}..{target_ref}", f"-n{limit}")
    lines = [ln for ln in log_out.splitlines() if ln.strip()]
    return count, lines


def _read_pob_manifest_version(root: Path) -> str | None:
    """PoB 저장소 루트의 manifest.xml에서 버전 번호 문자열을 읽는다."""
    try:
        elem = ET.parse(root / "manifest.xml").getroot()
    except (OSError, ET.ParseError, LookupError):
        return None
    version = elem.find("Version")
    if elem.tag != "PoBVersion" or version is None:
        return None
    return version.get("number", "").strip() or None


def _parse_semver(ver: str | None) -> tuple[int, ...] | None:
    if not isinstance(ver, str):
        return None
    parts = ver.strip().lstrip("vV").split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def inspect_client_overlays(
    repo_root: Path = REPO_ROOT,
    *,
    poe2_version: str | None = None,
    poe2_revision: str | None = None,
) -> list[dict[str, Any]]:
    """보관소의 GGPK 젬·어픽스 오버레이 활성 및 자동 승격 상태를 점검한다."""
    poe2_history = repo_root / "pob_ai" / "web" / "data" / "db_history" / "poe2"
    if not poe2_history.is_dir():
        return []
    cur_ver = _parse_semver(poe2_version)
    results: list[dict[str, Any]] = []
    kind_paths = [
        (kind, p)
        for kind, pattern in (
            ("gems", "client_gems_*.json.gz"),
            ("new_gems", "client_new_gems_*.json.gz"),
            ("affixes", "client_affixes_*.json.gz"),
        )
        for p in sorted(poe2_history.glob(pattern))
    ]
    for kind, path in kind_paths:
        try:
            payload = json.loads(gzip.decompress(path.read_bytes()))
            if not isinstance(payload, dict):
                raise ValueError("Expected a client overlay object")
            counts = payload.get("counts")
            if kind == "affixes":
                entries = payload.get("mods")
                if not isinstance(entries, dict):
                    raise ValueError("Expected an affix overlay with a mods object")
                if not isinstance(counts, dict) or any(
                    type(counts.get(field)) is not int
                    or not 0 <= counts[field] <= len(entries)
                    for field in ("modsWeighted", "modsChangedFromPob")
                ):
                    raise ValueError("Invalid modsWeighted or modsChangedFromPob count")
                entry_count = len(entries)
            elif kind == "new_gems":
                entries = payload.get("gems")
                if not isinstance(entries, list):
                    raise ValueError("Expected a new_gems overlay with a gems list")
                entry_count = len(entries)
            else:
                entries = payload.get("entries")
                entry_count = len(entries) if isinstance(entries, list) else 0
        except (OSError, EOFError, ValueError, zlib.error) as exc:
            results.append(
                {
                    "file": path.name,
                    "kind": kind,
                    "status": "invalid",
                    "reason": str(exc),
                }
            )
            continue
        policy = payload.get("overlayPolicy")
        status = "active"
        reason: str | None = None
        if isinstance(policy, dict):
            retires_at = policy.get("retiresAtPobVersion")
            base_ver = policy.get("basePobVersion")
            base_rev = policy.get("basePobRevision")
            retire_tuple = _parse_semver(str(retires_at)) if retires_at else None
            base_tuple = _parse_semver(str(base_ver)) if base_ver else None
            if cur_ver and retire_tuple and cur_ver >= retire_tuple:
                status = "retired"
                reason = (
                    f"pobVersion {poe2_version} >= retiresAtPobVersion {retires_at}"
                )
            elif cur_ver and base_tuple and cur_ver > base_tuple:
                status = "retired"
                reason = f"pobVersion {poe2_version} > basePobVersion {base_ver}"
            elif (
                isinstance(base_rev, str)
                and base_rev.strip()
                and poe2_revision
                and poe2_revision.split("+", 1)[0] != base_rev.strip()
            ):
                status = "stale_revision"
                reason = f"basePobRevision 불일치({base_rev.strip()[:10]} != {poe2_revision[:10]})"
        provenance = payload.get("provenance")
        alt_q = provenance.get("altQuality") if isinstance(provenance, dict) else None
        results.append(
            {
                "file": path.name,
                "kind": kind,
                "status": status,
                "reason": reason,
                "policy": policy if isinstance(policy, dict) else None,
                "entryCount": entry_count,
                "counts": counts if isinstance(counts, dict) else None,
                "matched": provenance.get("matched")
                if isinstance(provenance, dict)
                else None,
                "compared": provenance.get("compared")
                if isinstance(provenance, dict)
                else None,
                "altQualityChangedGems": alt_q.get("changedGems")
                if isinstance(alt_q, dict)
                else None,
            }
        )
    return results


def inspect_client_icon_packs(
    repo_root: Path = REPO_ROOT,
) -> dict[str, dict[str, Any]]:
    """정적 GGPK 클라이언트 아이콘 번들 ZIP(poe1/poe2)의 무결성과 수량을 점검한다."""
    assets_dir = repo_root / "pob_ai" / "web" / "data" / "item_assets"
    packs: dict[str, dict[str, Any]] = {}
    for game in ("poe1", "poe2"):
        candidates = (
            sorted(assets_dir.glob(f"{game}_client_icons_*.zip"))
            if assets_dir.is_dir()
            else []
        )
        if not candidates:
            packs[game] = {"status": "missing", "file": None, "webpFiles": 0}
            continue
        zip_path = candidates[-1]
        try:
            with ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                manifest = json.loads(zf.read("manifest.json"))
            if (
                not isinstance(manifest, dict)
                or manifest.get("schemaVersion") != 1
                or manifest.get("game") != game
            ):
                raise ValueError("Invalid icon pack manifest schema")
            webp_count = sum(1 for n in names if n.endswith(".webp"))
            by_id = (
                manifest.get("byId") if isinstance(manifest.get("byId"), dict) else {}
            )
            packs[game] = {
                "status": "active",
                "file": zip_path.name,
                "bytes": zip_path.stat().st_size,
                "webpFiles": webp_count,
                "targetGameVersion": manifest.get("targetGameVersion"),
                "byId": {k: len(v) for k, v in by_id.items() if isinstance(v, dict)},
            }
        except (OSError, BadZipFile, KeyError, ValueError) as exc:
            packs[game] = {
                "status": "invalid",
                "file": zip_path.name,
                "reason": str(exc),
                "webpFiles": 0,
            }
    return packs


def inspect_gap_dashboard(
    repo_root: Path = REPO_ROOT,
    *,
    client_overlays: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """GGPK 선행 데이터·엔진 격리 오버레이·i18n·스냅샷·골든 코퍼스의 간극 계기판을 집계한다."""
    overlays = client_overlays if client_overlays is not None else []
    overlay_status_counts: dict[str, int] = {
        "active": 0,
        "retired": 0,
        "stale_revision": 0,
        "invalid": 0,
    }
    active_changed_gems = 0
    active_new_gems = 0
    active_alt_quality_gems = 0
    mods_weighted = 0
    mods_changed = 0
    active_counts = {"buff": 0, "nerf": 0, "adjusted": 0, "added": 0, "removed": 0}
    matched_gems: int | None = None
    compared_gems: int | None = None
    for ov in overlays:
        st = str(ov.get("status") or "invalid")
        overlay_status_counts[st] = overlay_status_counts.get(st, 0) + 1
        if st == "active":
            if ov.get("kind") == "affixes":
                counts = ov.get("counts") or {}
                mods_weighted += int(counts.get("modsWeighted") or 0)
                mods_changed += int(counts.get("modsChangedFromPob") or 0)
                continue
            if ov.get("kind") == "new_gems":
                active_new_gems += int(ov.get("entryCount") or 0)
                continue
            active_changed_gems += int(ov.get("entryCount") or 0)
            if isinstance(ov.get("altQualityChangedGems"), int):
                active_alt_quality_gems += int(ov["altQualityChangedGems"])
            if isinstance(ov.get("counts"), dict):
                for key in active_counts:
                    active_counts[key] += int(ov["counts"].get(key) or 0)
            if isinstance(ov.get("matched"), int):
                matched_gems = int(ov["matched"])
            if isinstance(ov.get("compared"), int):
                compared_gems = int(ov["compared"])

    # PoE 2 격리 런타임 오버레이 파일 및 기능 그룹 수 집계 (Option B 승격 임계치 계측용)
    lua_dir = repo_root / "pob_ai" / "engine" / "lua"
    engine_overlay_files = (
        sorted(p.name for p in lua_dir.glob("poe2_*.lua") if p.is_file())
        if lua_dir.is_dir()
        else []
    )
    engine_overlay_set = set(engine_overlay_files)
    engine_overlay_groups = sorted(
        {
            (
                base
                if (
                    (base := re.sub(r"_(calc|items|skills|tree)\.lua$", "", name))
                    != name
                    and f"{base}.lua" in engine_overlay_set
                )
                else name.removesuffix(".lua")
            )
            for name in engine_overlay_files
        }
    )

    # 한국어 정적 i18n 커버리지 집계
    i18n_summary: dict[str, Any] = {}
    i18n_manifest_path = (
        repo_root / "pob_ai" / "web" / "data" / "i18n" / "manifest.json"
    )
    if i18n_manifest_path.is_file():
        try:
            i18n_manifest = json.loads(i18n_manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            i18n_manifest = {}
        for game in ("poe1", "poe2"):
            g = (i18n_manifest.get("games") or {}).get(game)
            if not isinstance(g, dict):
                continue
            dicts = g.get("dictionaries") or {}
            ko_cov = (dicts.get("ko") or {}).get("coverage") or {}
            cfg_cov = (dicts.get("config-i18n") or {}).get("coverage") or {}
            kw_cov = (dicts.get("keywords") or {}).get("coverage") or {}
            i18n_summary[game] = {
                "treeVersion": g.get("treeVersion"),
                "nativeTreeMatched": ko_cov.get("nativeTreeNamesMatched"),
                "nativeTreeNodes": ko_cov.get("nativeTreeNodes"),
                "items": ko_cov.get("items"),
                "gems": ko_cov.get("gems"),
                "exactStats": ko_cov.get("exactStats"),
                "configLabelsKo": cfg_cov.get("labelsKo"),
                "configLabels": cfg_cov.get("labels"),
                "keywordsDefinitionsKo": kw_cov.get("definitionsKo"),
                "keywordsTotal": kw_cov.get("keywords"),
            }

    # DB 버전 스냅샷 아카이브 수 집계
    snapshots: dict[str, Any] = {}
    for game in ("poe1", "poe2"):
        hist_manifest = (
            repo_root
            / "pob_ai"
            / "web"
            / "data"
            / "db_history"
            / game
            / "manifest.json"
        )
        if not hist_manifest.is_file():
            snapshots[game] = {"count": 0, "latestId": None}
            continue
        try:
            hm = json.loads(hist_manifest.read_text(encoding="utf-8"))
            snaps = hm.get("snapshots") or []
            latest = snaps[-1] if snaps and isinstance(snaps[-1], dict) else None
            latest_id = (
                latest.get("snapshotId") or latest.get("id")
                if isinstance(latest, dict)
                else None
            )
            snapshots[game] = {"count": len(snaps), "latestId": latest_id}
        except (OSError, ValueError):
            snapshots[game] = {"count": 0, "latestId": None, "invalid": True}

    # 골든 코퍼스 검증 케이스 집계 (pob_ai/tests/fixtures/golden/*.json)
    golden_dir = repo_root / "pob_ai" / "tests" / "fixtures" / "golden"
    golden_files: list[str] = []
    golden_cases = 0
    if golden_dir.is_dir():
        for path in sorted(golden_dir.glob("*.json")):
            golden_files.append(path.name)
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    golden_cases += len(raw)
                elif isinstance(raw, dict):
                    cases = raw.get("cases")
                    golden_cases += len(cases) if isinstance(cases, list) else 1
            except (OSError, ValueError):
                continue

    icon_packs = inspect_client_icon_packs(repo_root)

    return {
        "clientOverlays": {
            "statusCounts": overlay_status_counts,
            "activeChangedGems": active_changed_gems,
            "activeNewGems": active_new_gems,
            "modsWeighted": mods_weighted,
            "modsChangedFromPob": mods_changed,
            "activeCounts": active_counts,
            "activeAltQualityChangedGems": active_alt_quality_gems,
            "matchedGems": matched_gems,
            "comparedGems": compared_gems,
        },
        "iconPacks": icon_packs,
        "engineOverlays": {
            "groupCount": len(engine_overlay_groups),
            "groups": engine_overlay_groups,
            "fileCount": len(engine_overlay_files),
            "files": engine_overlay_files,
        },
        "i18n": i18n_summary,
        "snapshots": snapshots,
        "goldenCorpus": {
            "dir": "pob_ai/tests/fixtures/golden",
            "fileCount": len(golden_files),
            "caseCount": golden_cases,
            "files": golden_files,
        },
    }


def _remote_tree_versions(poe2_dir: Path, ref: str) -> list[str]:
    proc = _run(
        ["git", "-C", str(poe2_dir), "ls-tree", "--name-only", ref, "src/TreeData/"],
        cwd=poe2_dir,
        check=False,
    )
    if proc.returncode != 0:
        return []
    versions = [
        Path(line.strip()).name
        for line in proc.stdout.splitlines()
        if re.fullmatch(r"\d+_\d+", Path(line.strip()).name)
    ]
    return sorted(versions, key=_version_sort_key)


def check_status(
    *,
    repo_root: Path = REPO_ROOT,
    poe2_dir: Path = POE2_DEFAULT_DIR,
    poe1_ref: str = "upstream/dev",
    poe2_ref: str = "origin/dev",
    fetch: bool = True,
) -> dict[str, Any]:
    """PoB 1 · PoB 2 업스트림 상태와 POE2_REVISION 정합성을 읽기 전용으로 진단한다."""
    if not poe2_dir.is_dir():
        raise SyncError(f"PoB 2 체크아웃 경로를 찾을 수 없습니다: {poe2_dir}")

    if fetch:
        _git(repo_root, "fetch", "upstream", "--tags")
        _git(poe2_dir, "fetch", "origin", "--tags")

    poe1_branch = _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
    poe1_dirty = [
        ln for ln in _git(repo_root, "status", "--porcelain").splitlines() if ln.strip()
    ]
    poe1_head = _git(repo_root, "rev-parse", "HEAD")
    poe1_remote = _git(repo_root, "rev-parse", poe1_ref)
    poe1_behind, poe1_commits = _commits_between(repo_root, "HEAD", poe1_ref)
    poe1_remote_tag = _latest_tag(repo_root, poe1_ref)

    poe2_branch = _git(poe2_dir, "rev-parse", "--abbrev-ref", "HEAD")
    poe2_dirty = [
        ln for ln in _git(poe2_dir, "status", "--porcelain").splitlines() if ln.strip()
    ]
    poe2_head = _git(poe2_dir, "rev-parse", "HEAD")
    poe2_remote = _git(poe2_dir, "rev-parse", poe2_ref)
    poe2_behind, poe2_commits = _commits_between(poe2_dir, "HEAD", poe2_ref)
    poe2_remote_tag = _latest_tag(poe2_dir, poe2_ref)
    poe2_tree = inspect_poe2_tree(poe2_dir)
    poe2_remote_tree_versions = _remote_tree_versions(poe2_dir, poe2_ref)
    poe2_version = _read_pob_manifest_version(poe2_dir)
    client_overlays = inspect_client_overlays(
        repo_root, poe2_version=poe2_version, poe2_revision=poe2_head
    )
    gap_dashboard = inspect_gap_dashboard(repo_root, client_overlays=client_overlays)

    pinned = read_pinned_poe2_revisions(repo_root)
    all_pinned_vals = {v for vals in pinned.values() for v in vals}
    pins_match_local_poe2 = all_pinned_vals == {poe2_head}
    pins_match_remote_poe2 = all_pinned_vals == {poe2_remote}

    return {
        "poe1": {
            "branch": poe1_branch,
            "dirtyCount": len(poe1_dirty),
            "head": poe1_head,
            "remoteRef": poe1_ref,
            "remoteHead": poe1_remote,
            "remoteTag": poe1_remote_tag,
            "behind": poe1_behind,
            "pendingCommits": poe1_commits,
        },
        "poe2": {
            "dir": str(poe2_dir),
            "branch": poe2_branch,
            "dirtyCount": len(poe2_dirty),
            "version": poe2_version,
            "head": poe2_head,
            "remoteRef": poe2_ref,
            "remoteHead": poe2_remote,
            "remoteTag": poe2_remote_tag,
            "behind": poe2_behind,
            "pendingCommits": poe2_commits,
            "tree": {
                **asdict(poe2_tree),
                "remote_versions": poe2_remote_tree_versions,
            },
        },
        "pins": {
            "files": pinned,
            "matchesLocalPoe2": pins_match_local_poe2,
            "matchesRemotePoe2": pins_match_remote_poe2,
        },
        "clientOverlays": client_overlays,
        "gapDashboard": gap_dashboard,
    }


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_get_json(url: str, timeout: float = 30.0) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise SyncError(f"HTTP {resp.status} 응답: {url}")
        return json.loads(resp.read().decode("utf-8"))


def validate_manifest_sources(
    manifest: dict[str, Any], *, allow_partial: bool = False
) -> dict[str, Any]:
    """i18n manifest의 비가용 소스를 검증하고 허용되지 않은 누락 시 Fail-Loud 실패한다."""
    unavailable: dict[str, list[str]] = {}
    for game, gdata in manifest.get("games", {}).items():
        for dname, dinfo in gdata.get("dictionaries", {}).items():
            sources = set(dinfo.get("sources") or ())
            missing = list(dinfo.get("unavailableSources") or ())
            # 로컬 1.0.0 공식 키워드 추출이 포함된 경우 poe2db-ko-keywords 비가용은 정상 대체로 허용
            if "local-extract-keywords" in sources:
                missing = [item for item in missing if item != "poe2db-ko-keywords"]
            if missing:
                unavailable[f"{game}.{dname}"] = missing
    if unavailable and not allow_partial:
        raise SyncError(
            f"일부 한국어 사전 소스가 비가용 상태입니다(--allow-partial-i18n으로 우회 가능): {unavailable}"
        )
    return manifest


def refresh_i18n_bundles(
    *,
    repo_root: Path = REPO_ROOT,
    allow_partial: bool = False,
) -> dict[str, Any]:
    """임시 로컬 웹 서버로 PoE1/PoE2 한국어 캐시를 갱신하고 정적 압축 번들을 추출한다."""
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root)
    env["POB_AI_MAX_WORKERS"] = env.get("POB_AI_MAX_WORKERS", "4")
    # 번들 모드 해제 강제 (로컬 최신 PoB + 외부/클라이언트 소스에서 캐시 재생성)
    env.pop("POB_I18N_BUNDLE_DIR", None)

    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "pob_ai.web",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(repo_root),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        ready = False
        deadline = time.monotonic() + 35.0
        while time.monotonic() < deadline:
            if server.poll() is not None:
                err = server.stderr.read() if server.stderr else ""
                raise SyncError(
                    f"임시 i18n 서버가 조기 종료됨 (exit={server.returncode}):\n{err}"
                )
            try:
                health = _http_get_json(f"{base_url}/api/health", timeout=2.0)
                if (
                    health.get("ok")
                    and health.get("games", {}).get("poe1")
                    and health.get("games", {}).get("poe2")
                ):
                    ready = True
                    break
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
                time.sleep(0.5)
        if not ready:
            raise SyncError(
                f"35초 내에 임시 i18n 서버 헬스체크 실패 ({base_url}/api/health)"
            )

        for path in (
            "/api/i18n/poe1/ko?refresh=1",
            "/api/i18n/poe2/ko?refresh=1",
            "/api/games/poe2/keywords?refresh=1",
        ):
            _http_get_json(f"{base_url}{path}", timeout=60.0)
    finally:
        server.terminate()
        try:
            server.wait(timeout=8)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)

    _run(
        [sys.executable, "-m", "pob_ai.web.i18n_bundle", "export"],
        cwd=repo_root,
        env=env,
    )
    manifest = json.loads(
        (repo_root / "pob_ai" / "web" / "data" / "i18n" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    return validate_manifest_sources(manifest, allow_partial=allow_partial)


def resolve_compat_gate_files(
    repo_root: Path = REPO_ROOT,
    required_files: tuple[str, ...] = DEFAULT_COMPAT_TESTS,
) -> list[str]:
    """필수 호환성 게이트 테스트 파일이 하나라도 누락되면 즉시 Fail-Loud 실패한다."""
    missing = [rel for rel in required_files if not (repo_root / rel).is_file()]
    if missing:
        raise SyncError(
            "필수 업스트림 호환성 게이트 테스트 파일이 누락되었습니다: "
            + ", ".join(missing)
        )
    return list(required_files)


def run_compat_gate(repo_root: Path = REPO_ROOT) -> list[str]:
    """업스트림 호환성 핵심 회귀 테스트 게이트를 실행한다."""
    required = resolve_compat_gate_files(repo_root)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root)
    print(f"[게이트] 호환성 pytest {len(required)}개 파일 실행 중...")
    _run(
        [sys.executable, "-m", "pytest", "-q", *required],
        cwd=repo_root,
        env=env,
        capture=False,
    )
    return required


def _print_check_human(report: dict[str, Any]) -> None:
    p1 = report["poe1"]
    p2 = report["poe2"]
    tree = p2["tree"]
    pins = report["pins"]

    print("=== PoB 1 (메인 저장소) ===")
    print(f"  브랜치       : {p1['branch']} (dirty: {p1['dirtyCount']})")
    print(f"  현재 HEAD    : {p1['head'][:10]}")
    print(
        f"  원격 최신    : {p1['remoteHead'][:10]} ({p1['remoteRef']}, 태그: {p1['remoteTag'] or '-'})"
    )
    print(f"  미반영 커밋  : {p1['behind']}건")
    for line in p1["pendingCommits"][:8]:
        print(f"    - {line}")

    print("\n=== PoB 2 (PathOfBuilding-PoE2) ===")
    print(f"  브랜치       : {p2['branch']} (dirty: {p2['dirtyCount']})")
    print(f"  현재 HEAD    : {p2['head']}")
    print(
        f"  원격 최신    : {p2['remoteHead']} ({p2['remoteRef']}, 태그: {p2['remoteTag'] or '-'})"
    )
    print(f"  미반영 커밋  : {p2['behind']}건")
    for line in p2["pendingCommits"][:8]:
        print(f"    - {line}")
    print(
        f"  TreeData     : {', '.join(tree['versions']) or '-'} (최신: {tree['latest_version'] or '-'})"
    )
    remote_vers = tree.get("remote_versions") or []
    new_remote_vers = [v for v in remote_vers if v not in tree["versions"]]
    if new_remote_vers:
        print(f"  ★ 원격 신규 TreeData 감지: {', '.join(new_remote_vers)}")
    print(
        f"  포함 직업({len(tree['classes'])}): {', '.join(tree['classes'].keys()) or '-'}"
    )
    if tree["watched_present"]:
        print(f"  ★ 신규 1.0 직업 감지됨: {', '.join(tree['watched_present'])}")
    else:
        print(f"  신규 1.0 주목 직업({', '.join(WATCHED_POE2_CLASSES)}): 아직 미반영")

    print("\n=== POE2_REVISION 고정 파일 정합성 ===")
    for rel, vals in pins["files"].items():
        short = ", ".join(v[:10] for v in vals) if vals else "(없음)"
        print(f"  {rel:36s}: {short}")
    print(
        f"  로컬 PoB2 일치: {'OK' if pins['matchesLocalPoe2'] else 'MISMATCH'} | "
        f"원격 최신 일치: {'OK' if pins['matchesRemotePoe2'] else 'UPDATE AVAILABLE'}"
    )
    overlays = report.get("clientOverlays") or []
    if overlays:
        print("\n=== GGPK 클라이언트 오버레이 상태 ===")
        for ov in overlays:
            detail = f" ({ov['reason']})" if ov.get("reason") else ""
            print(f"  {ov['file']:36s}: {ov['status']}{detail}")

    gap = report.get("gapDashboard")
    if isinstance(gap, dict):
        co = gap.get("clientOverlays") or {}
        eo = gap.get("engineOverlays") or {}
        snaps = gap.get("snapshots") or {}
        golden = gap.get("goldenCorpus") or {}
        i18n_p2 = (gap.get("i18n") or {}).get("poe2") or {}
        print("\n=== 독립 파이프라인 · 간극 계기판 (Gap Dashboard) ===")
        st_counts = co.get("statusCounts") or {}
        print(
            f"  GGPK 오버레이   : active={st_counts.get('active', 0)} · "
            f"retired={st_counts.get('retired', 0)} · stale={st_counts.get('stale_revision', 0)} "
            f"(1.0 젬 변경 {co.get('activeChangedGems', 0)}건 / 1.0 신규 젬 {co.get('activeNewGems', 0)}건 / "
            f"젬링 추가 퀄리티 {co.get('activeAltQualityChangedGems', 0)}건 / "
            f"적격 베이스를 확인한 어픽스 {co.get('modsWeighted', 0)}건 / 수치·레벨 변경 {co.get('modsChangedFromPob', 0)}건)"
        )
        groups = ", ".join(eo.get("groups") or ()) or "-"
        print(
            f"  엔진 격리 패치  : {eo.get('groupCount', 0)}개 기능 ({eo.get('fileCount', 0)}개 Lua 파일: {groups})"
        )
        if i18n_p2:
            print(
                f"  PoE2 한글 커버  : 트리 {i18n_p2.get('nativeTreeMatched')}/{i18n_p2.get('nativeTreeNodes')} · "
                f"설정 {i18n_p2.get('configLabelsKo')}/{i18n_p2.get('configLabels')} · "
                f"키워드 {i18n_p2.get('keywordsDefinitionsKo')}/{i18n_p2.get('keywordsTotal')} · "
                f"아이템 {i18n_p2.get('items')} · 젬 {i18n_p2.get('gems')}"
            )
        p2_snap = snaps.get("poe2") or {}
        p1_snap = snaps.get("poe1") or {}
        print(
            f"  버전 스냅샷     : PoE2 {p2_snap.get('count', 0)}개 (최신 {p2_snap.get('latestId') or '-'}) · "
            f"PoE1 {p1_snap.get('count', 0)}개 (최신 {p1_snap.get('latestId') or '-'})"
        )
        print(
            f"  골든 코퍼스     : {golden.get('caseCount', 0)}건 ({golden.get('fileCount', 0)}개 파일, {golden.get('dir')})"
        )
        icon_packs = gap.get("iconPacks") or {}
        if icon_packs:
            parts = []
            for g in ("poe2", "poe1"):
                info = icon_packs.get(g) or {}
                st = info.get("status", "missing")
                if st == "active":
                    kb = int(info.get("bytes") or 0) / 1024
                    parts.append(
                        f"{g.upper()} {info.get('webpFiles', 0)} WebP ({kb:.0f}KB)"
                    )
                else:
                    parts.append(f"{g.upper()} {st}")
            print(f"  클라이언트 아이콘: {' · '.join(parts)}")


def run_sync(args: argparse.Namespace) -> None:
    repo_root = REPO_ROOT
    poe2_dir = Path(args.poe2_dir).resolve()

    # 1) Pre-flight: 깨끗한 워킹 트리 및 dev 브랜치 검증 (Fail-Loud)
    branch = _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch != args.branch:
        raise SyncError(
            f"현재 브랜치({branch})가 대상 브랜치({args.branch})와 다릅니다."
        )
    if not args.allow_dirty:
        dirty = _git(repo_root, "status", "--porcelain")
        if dirty:
            raise SyncError(
                "메인 저장소에 커밋되지 않은 변경이 있어 업스트림 병합을 중단합니다.\n"
                "먼저 현재 작업을 커밋한 뒤 다시 실행하세요:\n" + dirty
            )
        poe2_dirty = _git(poe2_dir, "status", "--porcelain")
        if poe2_dirty:
            raise SyncError(f"PoB 2 체크아웃이 dirty 상태입니다:\n{poe2_dirty}")

    before = check_status(
        repo_root=repo_root,
        poe2_dir=poe2_dir,
        poe1_ref=args.poe1_ref,
        poe2_ref=args.poe2_ref,
        fetch=True,
    )
    before_poe2_tree = before["poe2"]["tree"]
    before_poe2_head = before["poe2"]["head"]

    # 2) PoB 1 업스트림 병합
    if not args.skip_poe1:
        if before["poe1"]["behind"] > 0:
            print(
                f"[1/6] PoB 1 머지 중 ({args.poe1_ref}, +{before['poe1']['behind']}커밋)..."
            )
            _run(
                ["git", "-C", str(repo_root), "merge", "--no-edit", args.poe1_ref],
                capture=False,
            )
        else:
            print("[1/6] PoB 1 이미 최신 상태입니다.")
    else:
        print("[1/6] --skip-poe1 지정으로 PoB 1 머지를 건너뜁니다.")

    # 3) PoB 2 업스트림 fast-forward
    if not args.skip_poe2:
        if args.poe2_ref == "origin/dev":
            if before["poe2"]["behind"] > 0:
                print(
                    f"[2/6] PoB 2 fast-forward 중 (+{before['poe2']['behind']}커밋)..."
                )
                _run(
                    ["git", "-C", str(poe2_dir), "pull", "--ff-only", "origin", "dev"],
                    cwd=poe2_dir,
                    capture=False,
                )
            else:
                print("[2/6] PoB 2 이미 최신 상태입니다.")
        else:
            print(f"[2/6] PoB 2 지정 ref 체크아웃 중 ({args.poe2_ref})...")
            _run(
                ["git", "-C", str(poe2_dir), "checkout", args.poe2_ref],
                cwd=poe2_dir,
                capture=False,
            )
    else:
        print("[2/6] --skip-poe2 지정으로 PoB 2 업데이트를 건너뜁니다.")

    after_poe2_head = validate_sha40(_git(poe2_dir, "rev-parse", "HEAD"))
    after_poe2_tree = inspect_poe2_tree(poe2_dir)
    after_poe2_version = _read_pob_manifest_version(poe2_dir)

    # 4) POE2_REVISION 단일 기준 동기화
    print(f"[3/6] POE2_REVISION 고정 파일 갱신 중 ({after_poe2_head[:10]})...")
    update_pinned_poe2_revisions(after_poe2_head, repo_root)

    # 하이브리드 오버레이 자동 승격·정리 필요 여부 사전 안내
    for ov in inspect_client_overlays(
        repo_root, poe2_version=after_poe2_version, poe2_revision=after_poe2_head
    ):
        if ov["status"] == "retired":
            print(
                f"  ★ 클라이언트 오버레이 자동 승격 대상 감지: {ov['file']} "
                f"({ov['reason']}) — DB 빌드 시 자동 비활성화됩니다(파일 정리 권장)."
            )
        elif ov["status"] == "stale_revision":
            print(
                f"  [주의] 클라이언트 오버레이 기준 리비전 불일치: {ov['file']} ({ov['reason']})"
            )

    # 신규 직업/트리 버전 및 Cloudflare 캐시 퍼지 필요 여부 점검
    new_classes = sorted(
        set(after_poe2_tree.classes) - set(before_poe2_tree["classes"])
    )
    if new_classes:
        print(f"  ★ 신규 PoE 2 직업 감지: {', '.join(new_classes)}")
    if after_poe2_tree.latest_version != before_poe2_tree["latest_version"]:
        print(
            f"  ★ PoE 2 트리 버전 상승: {before_poe2_tree['latest_version']} -> {after_poe2_tree.latest_version}"
        )

    need_cf_purge = False
    if (
        after_poe2_head != before_poe2_head
        and after_poe2_tree.latest_version == before_poe2_tree["latest_version"]
    ):
        changed_tree = _git(
            poe2_dir,
            "diff",
            "--name-only",
            f"{before_poe2_head}..{after_poe2_head}",
            "--",
            "src/TreeData",
        )
        if changed_tree:
            need_cf_purge = True

    # 5) 한국어 정적 i18n 번들 갱신
    if not args.skip_i18n:
        print("[4/6] 한국어 정적 i18n 번들 갱신 및 검증 중...")
        manifest = refresh_i18n_bundles(
            repo_root=repo_root, allow_partial=args.allow_partial_i18n
        )
        for game in ("poe1", "poe2"):
            g = manifest["games"][game]
            cov = g["dictionaries"]["config-i18n"]["coverage"]
            print(
                f"  - {game}: tree={g['treeVersion']} | "
                f"config labels={cov['labelsKo']}/{cov['labels']}"
            )
    else:
        print("[4/6] --skip-i18n 지정으로 한국어 번들 갱신을 건너뜁니다.")

    # 5b) 선택적 DB 번들 재빌드 및 새 버전 스냅샷 보관 (콜드 RePoE 아이콘 게이트 포함)
    if args.capture_history:
        print(
            "[4b/6] 정적 DB 번들 재빌드(콜드 RePoE 아이콘 게이트) 및 버전 스냅샷 보관 중..."
        )
        db_env = os.environ.copy()
        db_env["PYTHONPATH"] = str(repo_root)
        bundle_cmd = [
            sys.executable,
            "-m",
            "pob_ai.web.build_db_bundle",
            "--out",
            str(repo_root / "pob_ai" / "out" / "db"),
            "--capture-history",
            "--fresh-icon-cache",
        ]
        if not args.allow_missing_icons:
            bundle_cmd.append("--fail-on-missing-icons")
        _run(
            bundle_cmd,
            cwd=repo_root,
            env=db_env,
            capture=False,
        )

    # 6) 호환성 게이트 테스트 + 선택적 프론트 빌드
    if not args.skip_tests:
        print("[5/6] 업스트림 호환성 게이트 테스트 실행 중...")
        run_compat_gate(repo_root)
    else:
        print("[5/6] --skip-tests 지정으로 게이트 테스트를 건너뜁니다.")

    if args.build_ui:
        print("[5b/6] 프론트엔드 타입체크 & 프로덕션 빌드 확인 중...")
        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        _run(
            [npm_cmd, "run", "build"],
            cwd=repo_root / "pob_ai" / "web" / "ui",
            capture=False,
        )

    # 7) 선택적 커밋 및 원클릭 운영 배포
    if args.commit or args.deploy:
        _run(["git", "-C", str(repo_root), "diff", "--check"])
        pending_after = _git(repo_root, "status", "--porcelain")
        if pending_after:
            poe1_tag = _latest_tag(repo_root, "HEAD") or _git(
                repo_root, "rev-parse", "--short", "HEAD"
            )
            msg = (
                f"chore(upstream): sync PoB1 {poe1_tag}, PoB2 {after_poe2_head[:7]}, "
                "and KO i18n bundles"
            )
            print(f"[6/6] 커밋 생성 중: {msg}")
            add_paths = [
                "docker-compose.yml",
                "pob_ai/web/Dockerfile",
                "pob_ai/docs/BETA_LAUNCH_RUNBOOK.md",
                "pob_ai/web/data/i18n",
            ]
            if args.capture_history:
                add_paths.append("pob_ai/web/data/db_history")
                if (repo_root / "pob_ai" / "web" / "data" / "item_assets").is_dir():
                    add_paths.append("pob_ai/web/data/item_assets")
            _run(["git", "-C", str(repo_root), "add", *add_paths])
            _run(["git", "-C", str(repo_root), "commit", "-m", msg], capture=False)
        else:
            print("[6/6] 추가 커밋할 고정/번들 변경 사항이 없습니다.")

        if args.deploy:
            print("[배포] 원클릭 운영 배포 스크립트 실행 중...")
            if os.name == "nt":
                _run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(DEPLOY_PS1_PATH),
                    ],
                    cwd=repo_root,
                    capture=False,
                )
            else:
                _run(
                    ["git", "-C", str(repo_root), "push", "ai-pob", args.branch],
                    capture=False,
                )
                _run(
                    [
                        "ssh",
                        "-o",
                        "StrictHostKeyChecking=accept-new",
                        "ubuntu@129.225.189.132",
                        "bash /srv/pob-agent/pob_ai/scripts/deploy_osaka.sh",
                    ],
                    capture=False,
                )
    else:
        print(
            "[6/6] 완료 (--commit / --deploy 미지정: 변경 사항 확인 후 직접 커밋·배포하세요)."
        )

    if need_cf_purge:
        print(
            "\n[주의] 동일 treeVersion 안에서 TreeData가 변경되었습니다! "
            "운영 배포 직후 Cloudflare에서 /api/tree-assets/* 캐시를 퍼지하세요."
        )


def run_check_icons(args: argparse.Namespace) -> int:
    """신선한 콜드 RePoE 카탈로그 + 번들 ZIP 기준으로 아이콘 누락·BlankGem을 전수 점검한다."""
    repo_root = REPO_ROOT
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root)
    games: list[str] = list(args.games) if args.games else ["poe2", "poe1"]
    if args.rebuild:
        cmd = [
            sys.executable,
            "-m",
            "pob_ai.web.build_db_bundle",
            "--out",
            str(Path(args.bundle_dir).resolve()),
            "--games",
            *games,
            "--fresh-icon-cache",
            "--fail-on-missing-icons",
        ]
        proc = _run(cmd, cwd=repo_root, env=env, check=False, capture=False)
        return proc.returncode

    failed = False
    for game in games:
        cmd = [
            sys.executable,
            "-m",
            "pob_ai.scripts.sync_client_icons",
            "--game",
            game,
            "--check",
        ]
        if args.db_url:
            cmd.extend(["--db-url", args.db_url])
        else:
            cmd.extend(["--bundle-dir", str(Path(args.bundle_dir).resolve())])
        proc = _run(cmd, cwd=repo_root, env=env, check=False, capture=False)
        if proc.returncode != 0:
            failed = True
            print(
                f"[아이콘 게이트 실패] {game}: 아래 명령으로 누락 아이콘 번들 ZIP을 갱신하세요:\n"
                f"  python -m pob_ai.scripts.sync_client_icons --game {game}",
                file=sys.stderr,
            )
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="PoB 1 & PoB 2 업스트림 일괄 조회 · 동기화 · i18n 갱신 · 호환 검증 · 배포 툴"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser(
        "check", help="PoB 1/2 업스트림 최신 커밋·직업·POE2_REVISION 정합성 조회"
    )
    p_check.add_argument("--poe2-dir", default=str(POE2_DEFAULT_DIR))
    p_check.add_argument("--poe1-ref", default="upstream/dev")
    p_check.add_argument("--poe2-ref", default="origin/dev")
    p_check.add_argument(
        "--no-fetch", action="store_true", help="원격 git fetch 생략 (로컬 상태만 점검)"
    )
    p_check.add_argument(
        "--json", action="store_true", help="에이전트 파싱용 JSON 출력"
    )

    p_sync = sub.add_parser(
        "sync", help="PoB 1/2 업스트림 반영 + POE2_REVISION 고정 + i18n + 호환성 게이트"
    )
    p_sync.add_argument("--branch", default="dev")
    p_sync.add_argument("--poe2-dir", default=str(POE2_DEFAULT_DIR))
    p_sync.add_argument("--poe1-ref", default="upstream/dev")
    p_sync.add_argument("--poe2-ref", default="origin/dev")
    p_sync.add_argument("--skip-poe1", action="store_true")
    p_sync.add_argument("--skip-poe2", action="store_true")
    p_sync.add_argument("--skip-i18n", action="store_true")
    p_sync.add_argument("--allow-partial-i18n", action="store_true")
    p_sync.add_argument("--skip-tests", action="store_true")
    p_sync.add_argument(
        "--capture-history",
        action="store_true",
        help="동기화 후 DB 번들을 재빌드하고 새 PoB 스냅샷을 db_history에 보관",
    )
    p_sync.add_argument(
        "--allow-missing-icons",
        action="store_true",
        help="--capture-history 실행 시 아이콘 누락 게이트 실패를 허용",
    )
    p_sync.add_argument("--build-ui", action="store_true")
    p_sync.add_argument("--allow-dirty", action="store_true")
    p_sync.add_argument(
        "--commit", action="store_true", help="게이트 통과 후 자동 커밋"
    )
    p_sync.add_argument(
        "--deploy",
        action="store_true",
        help="자동 커밋 + GitHub 푸시 + 오사카 원클릭 배포",
    )

    p_icons = sub.add_parser(
        "check-icons",
        help="콜드 RePoE + 번들 ZIP 기준 아이템·젬·룬 아이콘 누락 0 전수 점검",
    )
    p_icons.add_argument(
        "--games",
        nargs="+",
        choices=("poe1", "poe2"),
        default=None,
        help="점검할 게임 목록 (기본: poe2 poe1)",
    )
    p_icons.add_argument(
        "--bundle-dir",
        default=str(REPO_ROOT / "pob_ai" / "out" / "db"),
        help="로컬 DB 번들 루트 (기본: pob_ai/out/db)",
    )
    p_icons.add_argument(
        "--db-url",
        default=None,
        help="운영/원격 사이트 URL (예: https://pobagent.com) 기준 실시간 점검",
    )
    p_icons.add_argument(
        "--rebuild",
        action="store_true",
        help="기존 번들 대신 콜드 캐시로 DB 번들을 새로 빌드하며 아이콘 누락 0을 검증",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            report = check_status(
                repo_root=REPO_ROOT,
                poe2_dir=Path(args.poe2_dir).resolve(),
                poe1_ref=args.poe1_ref,
                poe2_ref=args.poe2_ref,
                fetch=not args.no_fetch,
            )
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                _print_check_human(report)
            return 0
        if args.command == "sync":
            run_sync(args)
            return 0
        if args.command == "check-icons":
            return run_check_icons(args)
        parser.error(f"알 수 없는 명령: {args.command}")
    except SyncError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
