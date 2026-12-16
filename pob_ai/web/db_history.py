"""도감 버전별 스냅샷 보관소.

정적 도감 번들(아이템·젬·장착물 상세와 패시브 트리)을 비교용 스냅샷으로 투영해 git에 보관하고,
보관된 스냅샷 사이의 항목별 변경 이력과 PoB 레거시 변형(Pre x.y.z → Current) 이력을 조립한다.

    python -m pob_ai.web.db_history capture --bundle-dir pob_ai/out/db \
        --history-dir pob_ai/web/data/db_history [--games poe1 poe2]

보관소 구조: ``{history_dir}/{game}/manifest.json``과 ``<snapshotId>.json.gz``.
스냅샷의 sha256·bytes는 압축을 푼 정규 JSON 기준이고 버전 메타데이터는 내용에 넣지 않는다.
그래서 PoB 버전만 바뀌고 데이터가 같으면 다시 캡처해도 아무것도 바뀌지 않는다.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from pob_ai.games import GameId

from .db_diff import CATEGORIES, diff_entity, diff_snapshots, entry_direction
from .db_store import (
    LOCAL_DB_BUNDLE_DIR,
    SCHEMA_VERSION as BUNDLE_SCHEMA_VERSION,
    VALID_DB_ID,
    DbUnavailableError,
    read_verified_gzip,
)

SNAPSHOT_SCHEMA_VERSION = 1
ARCHIVE_SCHEMA_VERSION = 1
DEFAULT_HISTORY_DIR = Path(__file__).resolve().parent / "data" / "db_history"
# 스냅샷 형식이 넓어지며 투영에 나중에 더해진 경로: (카테고리, "fields"|"lines", 경로).
# 이 경로가 없던 때 보관된 스냅샷만 같은 커밋을 다시 추출해 제자리에서 형식을 옮길 수 있다.
_FORMAT_ADDITIONS: frozenset[tuple[str, str, str]] = frozenset(
    {("gems", "lines", "altQuality")}
)

_GAMES: tuple[GameId, ...] = ("poe1", "poe2")
_GAME_LABELS: dict[str, str] = {"poe1": "PoE1", "poe2": "PoE2"}
_NON_ID = re.compile(r"[^a-z0-9._-]+")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_PRE_LABEL = re.compile(r"^Pre\s+(\d+(?:\.\d+)+)$")
_CURRENT_LABEL = "Current"
_META_TEXT_KEYS = (
    "snapshotId",
    "pobVersion",
    "treeVersion",
    "sourceRevision",
    "label",
    "file",
)


class HistoryArchiveError(RuntimeError):
    """보관소가 손상되었거나 캡처에 필요한 정보가 없을 때 발생한다."""


# ---------------------------------------------------------------------------
# 번들 상세 → 비교용 항목 투영
# ---------------------------------------------------------------------------


def _is_scalar(value: Any) -> bool:
    return isinstance(value, str) or (
        isinstance(value, (int, float)) and not isinstance(value, bool)
    )


def _text_lines(values: Any) -> list[str]:
    """문구 목록을 줄 단위 문자열로 정규화한다. 한 항목 안의 줄바꿈은 별도 줄로 나눈다."""
    lines: list[str] = []
    if not isinstance(values, list):
        return lines
    for value in values:
        text = value.get("text") if isinstance(value, dict) else value
        if isinstance(text, str):
            lines.extend(part.strip() for part in text.split("\n") if part.strip())
    return lines


def _entity(
    name: str, fields: dict[str, Any], lines: dict[str, list[str]]
) -> dict[str, Any]:
    return {
        "name": name,
        "fields": fields,
        "lines": {path: values for path, values in lines.items() if values},
    }


def project_item(summary: Mapping[str, Any], name: str) -> dict[str, Any]:
    """아이템 요약에서 속성·요구치·소켓 수와 고유/부가 옵션 문구만 남긴다."""
    fields: dict[str, Any] = {}
    for group in ("properties", "requirements"):
        values = summary.get(group)
        if isinstance(values, dict):
            for key, value in values.items():
                if _is_scalar(value):
                    fields[f"{group}.{key}"] = value
    for key in ("gemSockets", "runeSockets"):
        if _is_scalar(summary.get(key)):
            fields[key] = summary[key]
    return _entity(
        name,
        fields,
        {
            "implicits": _text_lines(summary.get("implicits")),
            "explicits": _text_lines(summary.get("explicits")),
        },
    )


def _item_name(detail: Mapping[str, Any]) -> str:
    summary = detail.get("item")
    if not isinstance(summary, dict):
        raise HistoryArchiveError(f"아이템 {detail.get('id')!r}에 요약이 없습니다")
    return str(summary.get("title") or summary.get("name") or detail.get("id") or "")


def project_gem(detail: Mapping[str, Any]) -> dict[str, Any]:
    """젬의 1레벨·기본 레벨·최고 레벨 행과 그 레벨의 능력치 문구, 품질 문구를 남긴다."""
    table = {
        int(row["level"]): row
        for row in detail.get("levelTable") or []
        if isinstance(row, dict) and isinstance(row.get("level"), int)
    }
    if not table:
        raise HistoryArchiveError(f"젬 {detail.get('id')!r}에 레벨 표가 없습니다")
    default_level = int(detail["defaultLevel"])
    raw_tooltip = detail.get("tooltip")
    tooltip: Mapping[str, Any] = raw_tooltip if isinstance(raw_tooltip, dict) else {}
    level_tooltips = detail.get("levelTooltips")
    if not isinstance(level_tooltips, dict):
        level_tooltips = {}
    fields: dict[str, Any] = {"defaultLevel": default_level}
    if isinstance(tooltip.get("description"), str) and tooltip["description"].strip():
        fields["description"] = tooltip["description"].strip()
    lines: dict[str, list[str]] = {
        "quality": _text_lines(tooltip.get("qualityStats")),
        "altQuality": _text_lines(tooltip.get("altQualityStats")),
    }
    for level in sorted({1, default_level, max(table)} & set(table)):
        row = table[level]
        for key, value in row.items():
            if key not in ("level", "primaryStats") and _is_scalar(value):
                fields[f"levels.{level}.{key}"] = value
        level_tip = level_tooltips.get(str(level))
        stat_sets = level_tip.get("statSets") if isinstance(level_tip, dict) else None
        if isinstance(stat_sets, list):
            # 툴팁이 있는 레벨은 모든 능력치 묶음을, 없는 최고 레벨은 레벨 표의 대표 능력치를 본다.
            seen: Counter[str] = Counter()
            for stat_set in stat_sets:
                if not isinstance(stat_set, dict):
                    continue
                label = str(stat_set.get("label") or "stats")
                seen[label] += 1
                key = label if seen[label] == 1 else f"{label}#{seen[label]}"
                lines[f"levels.{level}.stats.{key}"] = _text_lines(
                    stat_set.get("stats")
                )
        else:
            lines[f"levels.{level}.primary"] = _text_lines(row.get("primaryStats"))
    return _entity(str(detail.get("name") or detail.get("id") or ""), fields, lines)


def project_socketable(detail: Mapping[str, Any]) -> dict[str, Any]:
    """PoE2 룬은 장착 부위별 문구와 요구 레벨을, PoE1 주얼은 아이템과 같은 항목을 남긴다."""
    name = str(detail.get("name") or detail.get("id") or "")
    rune_by_slot = detail.get("runeBySlot")
    if isinstance(rune_by_slot, dict):
        fields: dict[str, Any] = {}
        lines: dict[str, list[str]] = {}
        for slot, entry in rune_by_slot.items():
            if not isinstance(entry, dict):
                continue
            if _is_scalar(entry.get("levelReq")):
                fields[f"slots.{slot}.levelReq"] = entry["levelReq"]
            lines[f"slots.{slot}"] = _text_lines(entry.get("lines"))
        return _entity(name, fields, lines)
    item = detail.get("item")
    if isinstance(item, dict):
        return project_item(item, name)
    raise HistoryArchiveError(f"장착물 {detail.get('id')!r}에 비교할 데이터가 없습니다")


def project_passive(node: Mapping[str, Any]) -> dict[str, Any]:
    """패시브 노드의 종류·전직 소속과 능력치·조합식 문구를 남긴다."""
    fields: dict[str, Any] = {"type": str(node.get("type") or "")}
    if node.get("ascendancy"):
        fields["ascendancy"] = str(node["ascendancy"])
    return _entity(
        str(node.get("name") or node.get("id") or ""),
        fields,
        {
            "stats": _text_lines(node.get("stats")),
            "recipe": _text_lines(node.get("recipe")),
        },
    )


def project_snapshot(
    game: GameId,
    *,
    items: Mapping[str, Mapping[str, Any]],
    gems: Mapping[str, Mapping[str, Any]],
    socketables: Mapping[str, Mapping[str, Any]],
    tree_layout: Mapping[str, Any],
) -> dict[str, Any]:
    """번들 상세와 트리 레이아웃을 버전 메타데이터 없는 비교용 스냅샷 내용으로 만든다."""
    nodes = tree_layout.get("nodes")
    if not isinstance(nodes, list):
        raise HistoryArchiveError(f"{game} 트리 레이아웃에 노드 목록이 없습니다")
    passives = {
        str(node["id"]): project_passive(node)
        for node in nodes
        if isinstance(node, dict) and node.get("id") is not None and node.get("stats")
    }
    return {
        "schemaVersion": SNAPSHOT_SCHEMA_VERSION,
        "game": game,
        "categories": {
            "items": {
                item_id: project_item(detail["item"], _item_name(detail))
                for item_id, detail in items.items()
            },
            # data.gems 밖에서 DB 조회용으로만 보강한 스킬은 젬 출시 이력에 넣지 않는다.
            "gems": {
                gem_id: project_gem(detail)
                for gem_id, detail in gems.items()
                if not detail.get("skillOnly")
            },
            "passives": passives,
            "socketables": {
                sock_id: project_socketable(detail)
                for sock_id, detail in socketables.items()
            },
        },
    }


def encode_snapshot(content: Mapping[str, Any]) -> bytes:
    """키 정렬·공백 없는 정규 JSON. sha256과 멱등 판정은 이 바이트를 기준으로 한다."""
    return json.dumps(
        content,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def snapshot_digest(content: Mapping[str, Any]) -> str:
    return sha256(encode_snapshot(content)).hexdigest()


def snapshot_counts(content: Mapping[str, Any]) -> dict[str, int]:
    categories = content.get("categories") or {}
    return {category: len(categories.get(category) or {}) for category in CATEGORIES}


# ---------------------------------------------------------------------------
# 보관소 읽기·쓰기
# ---------------------------------------------------------------------------


def _validate_meta(meta: Any, game: GameId, path: Path) -> dict[str, Any]:
    if not isinstance(meta, dict):
        raise HistoryArchiveError(f"{path}: 스냅샷 항목이 객체가 아닙니다")
    for key in _META_TEXT_KEYS:
        if not isinstance(meta.get(key), str) or not meta[key]:
            raise HistoryArchiveError(f"{path}: 스냅샷 {key}가 비어 있습니다")
    snapshot_id = meta["snapshotId"]
    if VALID_DB_ID.fullmatch(snapshot_id) is None or not snapshot_id.startswith(
        f"{game}-"
    ):
        raise HistoryArchiveError(
            f"{path}: 스냅샷 ID 형식이 올바르지 않습니다: {snapshot_id!r}"
        )
    if meta["file"] != f"{snapshot_id}.json.gz":
        raise HistoryArchiveError(
            f"{path}: 스냅샷 파일 이름이 ID와 다릅니다: {meta['file']!r}"
        )
    if (
        not isinstance(meta.get("sha256"), str)
        or _SHA256.fullmatch(meta["sha256"]) is None
    ):
        raise HistoryArchiveError(
            f"{path}: {snapshot_id} sha256 형식이 올바르지 않습니다"
        )
    for key in ("capturedAt", "bytes"):
        if (
            not isinstance(meta.get(key), int)
            or isinstance(meta[key], bool)
            or meta[key] < 0
        ):
            raise HistoryArchiveError(
                f"{path}: {snapshot_id} {key}가 올바르지 않습니다"
            )
    counts = meta.get("counts")
    if not isinstance(counts, dict) or any(
        not isinstance(counts.get(category), int) for category in CATEGORIES
    ):
        raise HistoryArchiveError(f"{path}: {snapshot_id} counts가 올바르지 않습니다")
    return meta


def load_archive(history_dir: Path, game: GameId) -> list[dict[str, Any]]:
    """보관된 스냅샷 메타데이터를 캡처 순서대로 돌려준다. 보관소가 아직 없으면 빈 목록."""
    path = history_dir / game / "manifest.json"
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise HistoryArchiveError(f"{path}를 읽지 못했습니다: {exc}") from exc
    if (
        not isinstance(data, dict)
        or data.get("schemaVersion") != ARCHIVE_SCHEMA_VERSION
        or data.get("game") != game
        or not isinstance(data.get("snapshots"), list)
    ):
        raise HistoryArchiveError(f"{path} 형식이 올바르지 않습니다")
    metas = [_validate_meta(meta, game, path) for meta in data["snapshots"]]
    ids = [meta["snapshotId"] for meta in metas]
    if len(set(ids)) != len(ids):
        raise HistoryArchiveError(f"{path}: 스냅샷 ID가 중복됩니다")
    if any(
        a["capturedAt"] > b["capturedAt"]
        for a, b in zip(metas, metas[1:], strict=False)
    ):
        raise HistoryArchiveError(f"{path}: 스냅샷이 캡처 시각 순서가 아닙니다")
    return metas


def read_snapshot(
    directory: Path, meta: Mapping[str, Any], game: GameId
) -> dict[str, Any]:
    """스냅샷 파일을 원문 sha256·크기로 검증한 뒤 내용을 돌려준다."""
    try:
        raw, _ = read_verified_gzip(
            directory / str(meta["file"]), meta, what=f"{game} 스냅샷"
        )
    except DbUnavailableError as exc:
        raise HistoryArchiveError(str(exc)) from exc
    content = json.loads(raw)
    if (
        not isinstance(content, dict)
        or content.get("schemaVersion") != SNAPSHOT_SCHEMA_VERSION
        or content.get("game") != game
        or not isinstance(content.get("categories"), dict)
    ):
        raise HistoryArchiveError(
            f"{game} 스냅샷 {meta['snapshotId']} 형식이 올바르지 않습니다"
        )
    return content


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _archive_manifest_bytes(game: GameId, metas: Sequence[Mapping[str, Any]]) -> bytes:
    payload = {
        "schemaVersion": ARCHIVE_SCHEMA_VERSION,
        "game": game,
        "snapshots": list(metas),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"


def _snapshot_id(game: GameId, pob_version: str, tree_version: str) -> str:
    candidate = _NON_ID.sub("-", f"{game}-{pob_version}-{tree_version}".lower()).strip(
        "-._"
    )
    if VALID_DB_ID.fullmatch(candidate) is None or len(candidate) > 110:
        raise HistoryArchiveError(f"스냅샷 ID를 만들 수 없습니다: {candidate!r}")
    return candidate


def _require_text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise HistoryArchiveError(f"스냅샷에 {name}가 필요합니다")
    return value.strip()


@dataclass(frozen=True)
class CaptureResult:
    """캡처 결과. created가 False면 마지막 스냅샷과 내용이 같아 아무것도 쓰지 않았다."""

    meta: dict[str, Any]
    created: bool


def _prepared_snapshot(
    game: GameId,
    content: Mapping[str, Any],
    *,
    pob_version: Any,
    tree_version: Any,
    source_revision: Any,
) -> tuple[str, str, str, bytes, str]:
    """캡처 입력을 검증해 (pobVersion, treeVersion, sourceRevision, 원문, sha256)을 돌려준다."""
    pob_version = _require_text("pobVersion", pob_version)
    tree_version = _require_text("treeVersion", tree_version)
    source_revision = _require_text(
        "sourceRevision(번들을 만든 PoB 소스 리비전)", source_revision
    )
    if (
        content.get("schemaVersion") != SNAPSHOT_SCHEMA_VERSION
        or content.get("game") != game
    ):
        raise HistoryArchiveError(
            f"{game} 스냅샷 내용의 schemaVersion/game이 맞지 않습니다"
        )
    raw = encode_snapshot(content)
    return pob_version, tree_version, source_revision, raw, sha256(raw).hexdigest()


def _new_snapshot_meta(
    game: GameId,
    metas: Sequence[Mapping[str, Any]],
    content: Mapping[str, Any],
    raw: bytes,
    digest: str,
    *,
    pob_version: str,
    tree_version: str,
    source_revision: str,
    captured_at: int,
    label: str | None,
) -> dict[str, Any]:
    """새 스냅샷 메타데이터. 같은 버전 ID가 이미 있으면 -r2, -r3 …을 붙인다."""
    base_id = _snapshot_id(game, pob_version, tree_version)
    used = {meta["snapshotId"] for meta in metas}
    snapshot_id, revision = base_id, 1
    while snapshot_id in used:
        revision += 1
        snapshot_id = f"{base_id}-r{revision}"
    default_label = (
        f"{_GAME_LABELS[game]} {tree_version.replace('_', '.')} · PoB {pob_version}"
        + (f" (r{revision})" if revision > 1 else "")
    )
    return {
        "snapshotId": snapshot_id,
        "pobVersion": pob_version,
        "treeVersion": tree_version,
        "sourceRevision": source_revision,
        "capturedAt": captured_at,
        "label": (label or "").strip() or default_label,
        "counts": snapshot_counts(content),
        "file": f"{snapshot_id}.json.gz",
        "sha256": digest,
        "bytes": len(raw),
    }


def _store_snapshot(
    history_dir: Path,
    game: GameId,
    meta: Mapping[str, Any],
    raw: bytes,
    ordered_metas: Sequence[Mapping[str, Any]],
) -> None:
    """스냅샷 파일을 먼저 쓰고 매니페스트를 바꾼다(중간에 멈춰도 매니페스트는 온전하다)."""
    game_dir = history_dir / game
    _atomic_write(game_dir / meta["file"], gzip.compress(raw, compresslevel=9, mtime=0))
    _atomic_write(
        game_dir / "manifest.json", _archive_manifest_bytes(game, ordered_metas)
    )


def capture_snapshot(
    history_dir: Path,
    game: GameId,
    content: Mapping[str, Any],
    *,
    pob_version: Any,
    tree_version: Any,
    source_revision: Any,
    captured_at: int | None = None,
    label: str | None = None,
) -> CaptureResult:
    """스냅샷을 보관소 끝에 추가한다. 마지막 스냅샷과 내용이 같으면 그 스냅샷을 그대로 돌려준다."""
    pob_version, tree_version, source_revision, raw, digest = _prepared_snapshot(
        game,
        content,
        pob_version=pob_version,
        tree_version=tree_version,
        source_revision=source_revision,
    )
    metas = load_archive(history_dir, game)
    if metas and metas[-1]["sha256"] == digest:
        return CaptureResult(meta=metas[-1], created=False)
    when = int(time.time()) if captured_at is None else int(captured_at)
    if metas and when < metas[-1]["capturedAt"]:
        raise HistoryArchiveError(
            f"캡처 시각 {when}이 마지막 스냅샷 {metas[-1]['snapshotId']}보다 이릅니다"
        )
    meta = _new_snapshot_meta(
        game,
        metas,
        content,
        raw,
        digest,
        pob_version=pob_version,
        tree_version=tree_version,
        source_revision=source_revision,
        captured_at=when,
        label=label,
    )
    _store_snapshot(history_dir, game, meta, raw, [*metas, meta])
    return CaptureResult(meta=meta, created=True)


def backfill_snapshot(
    history_dir: Path,
    game: GameId,
    content: Mapping[str, Any],
    *,
    pob_version: Any,
    tree_version: Any,
    source_revision: Any,
    captured_at: int,
    label: str | None = None,
) -> CaptureResult:
    """지난 버전 스냅샷을 capturedAt 순서 자리에 끼워 넣는다(PoB 릴리즈 태그 소급 캡처).

    보관소 어디에든 같은 내용이 있으면 쓰지 않는다. 같은 커밋이 다른 내용으로 이미 있으면
    스냅샷 형식이 바뀐 것이므로 하나를 조용히 고르지 않고 실패한다.
    """
    pob_version, tree_version, source_revision, raw, digest = _prepared_snapshot(
        game,
        content,
        pob_version=pob_version,
        tree_version=tree_version,
        source_revision=source_revision,
    )
    if isinstance(captured_at, bool) or not isinstance(captured_at, int):
        raise HistoryArchiveError(
            "소급 스냅샷에는 정수 capturedAt(커밋 시각)이 필요합니다"
        )
    metas = load_archive(history_dir, game)
    same = next((meta for meta in metas if meta["sha256"] == digest), None)
    if same is not None:
        return CaptureResult(meta=same, created=False)
    clash = next(
        (meta for meta in metas if meta["sourceRevision"] == source_revision), None
    )
    if clash is not None:
        raise HistoryArchiveError(
            f"커밋 {source_revision}의 스냅샷 {clash['snapshotId']}이 이미 다른 내용으로 있습니다"
        )
    meta = _new_snapshot_meta(
        game,
        metas,
        content,
        raw,
        digest,
        pob_version=pob_version,
        tree_version=tree_version,
        source_revision=source_revision,
        captured_at=captured_at,
        label=label,
    )
    # 보관소는 capturedAt 오름차순이므로 같은 시각까지 지난 자리에 넣는다.
    position = sum(1 for existing in metas if existing["capturedAt"] <= captured_at)
    _store_snapshot(
        history_dir, game, meta, raw, [*metas[:position], meta, *metas[position:]]
    )
    return CaptureResult(meta=meta, created=True)


# ---------------------------------------------------------------------------
# 스냅샷 형식 이전
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FormatMigrationResult:
    """형식 이전 결과. migrated가 False면 이미 같은 내용이라 아무것도 쓰지 않았다.

    added는 형식 추가 경로("카테고리.fields|lines.경로")별로 그 값을 새로 얻은 항목 수다.
    """

    meta: dict[str, Any]
    migrated: bool
    added: dict[str, int]


def _format_addition_counts(content: Mapping[str, Any]) -> dict[str, int]:
    """형식 추가 경로를 가진 항목 수(경로별). 하나도 없으면 빈 사전."""
    categories = content.get("categories") or {}
    counts: Counter[str] = Counter()
    for category, part, path in _FORMAT_ADDITIONS:
        for entity in (categories.get(category) or {}).values():
            values = entity.get(part)
            if isinstance(values, dict) and path in values:
                counts[f"{category}.{part}.{path}"] += 1
    return dict(sorted(counts.items()))


def _without_format_additions(content: Mapping[str, Any]) -> dict[str, Any]:
    """형식 추가 경로를 뺀 얕은 사본. 원본은 바꾸지 않는다."""
    categories = dict(content.get("categories") or {})
    for category, part, path in _FORMAT_ADDITIONS:
        entities = categories.get(category)
        if not isinstance(entities, dict):
            continue
        stripped: dict[str, Any] = {}
        for entity_id, entity in entities.items():
            values = entity.get(part)
            if isinstance(values, dict) and path in values:
                entity = {
                    **entity,
                    part: {key: value for key, value in values.items() if key != path},
                }
            stripped[entity_id] = entity
        categories[category] = stripped
    return {**content, "categories": categories}


def _entity_differences(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    paths: list[str] = []
    for key in sorted(set(old) | set(new)):
        before, after = old.get(key), new.get(key)
        if isinstance(before, dict) and isinstance(after, dict):
            paths.extend(
                f"{key}.{path}"
                for path in sorted(set(before) | set(after))
                if before.get(path) != after.get(path)
            )
        elif before != after:
            paths.append(key)
    return paths


def _content_differences(
    before: Mapping[str, Any], after: Mapping[str, Any], limit: int = 5
) -> str:
    """두 스냅샷 내용이 다른 곳의 건수와 앞의 limit곳을 사람이 읽을 수 있게 적는다."""
    found = [
        f"{key} {before.get(key)!r} → {after.get(key)!r}"
        for key in ("schemaVersion", "game")
        if before.get(key) != after.get(key)
    ]
    old_categories = before.get("categories") or {}
    new_categories = after.get("categories") or {}
    for category in sorted(set(old_categories) | set(new_categories)):
        old = old_categories.get(category) or {}
        new = new_categories.get(category) or {}
        for entity_id in sorted(set(old) | set(new)):
            if entity_id not in old:
                found.append(f"{category}/{entity_id} 추가")
            elif entity_id not in new:
                found.append(f"{category}/{entity_id} 제거")
            elif old[entity_id] != new[entity_id]:
                paths = ", ".join(_entity_differences(old[entity_id], new[entity_id]))
                found.append(f"{category}/{entity_id} {paths}")
    if not found:
        # 값은 같아도 정수/실수 표기처럼 정규 JSON 바이트만 다를 수 있다.
        return "정규 JSON 바이트가 다릅니다"
    return f"{len(found)}곳: " + "; ".join(found[:limit])


def _require_format_additions_only(
    archived: Mapping[str, Any], content: Mapping[str, Any], snapshot_id: str
) -> dict[str, int]:
    """새 내용이 보관된 내용에 형식 추가 경로만 더한 것인지 확인하고 경로별 항목 수를 돌려준다."""
    already = _format_addition_counts(archived)
    if already:
        raise HistoryArchiveError(
            f"스냅샷 {snapshot_id}은 이미 새 형식({', '.join(already)})인데 다시 추출한 내용과 다릅니다: "
            + _content_differences(archived, content)
        )
    stripped = _without_format_additions(content)
    if encode_snapshot(stripped) != encode_snapshot(archived):
        raise HistoryArchiveError(
            f"스냅샷 {snapshot_id}을 다시 추출한 내용이 형식 추가 경로 밖에서도 다릅니다: "
            + _content_differences(archived, stripped)
        )
    return _format_addition_counts(content)


def migrate_snapshot_format(
    history_dir: Path,
    game: GameId,
    snapshot_id: str,
    content: Mapping[str, Any],
    *,
    pob_version: Any,
    tree_version: Any,
    source_revision: Any,
) -> FormatMigrationResult:
    """보관된 스냅샷을 같은 커밋을 지금 형식으로 다시 추출한 내용으로 제자리에서 바꾼다.

    snapshotId·label·capturedAt·sourceRevision·counts와 보관소 순서는 그대로 두고 파일과
    sha256·bytes만 바꾼다. 다시 추출한 버전·트리·커밋이 보관된 것과 같아야 하고, 새 내용에서
    형식 추가 경로를 빼면 보관된 내용과 바이트까지 같아야 한다. 그 밖의 값이 하나라도 다르면
    아무것도 쓰지 않고 실패한다. 파일을 먼저 쓰고 매니페스트를 바꾸므로 그 사이에 멈추면
    읽을 때 무결성 검사에서 실패한다(이전 파일은 git에 남아 있다).
    """
    pob_version, tree_version, source_revision, raw, digest = _prepared_snapshot(
        game,
        content,
        pob_version=pob_version,
        tree_version=tree_version,
        source_revision=source_revision,
    )
    metas = load_archive(history_dir, game)
    position = next(
        (
            index
            for index, meta in enumerate(metas)
            if meta["snapshotId"] == snapshot_id
        ),
        None,
    )
    if position is None:
        raise HistoryArchiveError(f"{game} 보관소에 스냅샷 {snapshot_id}가 없습니다")
    meta = metas[position]
    for key, value in (
        ("pobVersion", pob_version),
        ("treeVersion", tree_version),
        ("sourceRevision", source_revision),
    ):
        if meta[key] != value:
            raise HistoryArchiveError(
                f"스냅샷 {snapshot_id}의 {key} {meta[key]!r}와 다시 추출한 {value!r}가 다릅니다"
            )
    if meta["sha256"] == digest:
        return FormatMigrationResult(meta=meta, migrated=False, added={})
    archived = read_snapshot(history_dir / game, meta, game)
    added = _require_format_additions_only(archived, content, snapshot_id)
    migrated = {**meta, "sha256": digest, "bytes": len(raw)}
    _store_snapshot(
        history_dir,
        game,
        migrated,
        raw,
        [*metas[:position], migrated, *metas[position + 1 :]],
    )
    return FormatMigrationResult(meta=migrated, migrated=True, added=added)


# ---------------------------------------------------------------------------
# 항목별 이력 조립
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SnapshotHistory:
    """인접 스냅샷 비교 결과. entries는 (카테고리, ID)별 이력(최신 먼저)이다."""

    entries: dict[tuple[str, str], list[dict[str, Any]]]
    latest: tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None


def build_snapshot_history(
    directory: Path, game: GameId, metas: Sequence[Mapping[str, Any]]
) -> SnapshotHistory:
    """보관 순서대로 인접한 두 스냅샷씩 비교한다. 메모리에는 한 번에 두 스냅샷만 둔다."""
    entries: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    latest: tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None = None
    previous_meta: Mapping[str, Any] | None = None
    previous: dict[str, Any] | None = None
    for meta in metas:
        content = read_snapshot(directory, meta, game)
        if previous is not None and previous_meta is not None:
            diff = diff_snapshots(previous, content)
            for entry in diff["entries"]:
                entries[(entry["category"], entry["id"])].append(
                    {
                        "fromVersion": previous_meta["pobVersion"],
                        "toVersion": meta["pobVersion"],
                        "fromLabel": previous_meta["label"],
                        "toLabel": meta["label"],
                        "fromSnapshotId": previous_meta["snapshotId"],
                        "toSnapshotId": meta["snapshotId"],
                        "source": "snapshot",
                        "capturedAt": meta["capturedAt"],
                        "direction": entry["direction"],
                        "changes": entry["changes"],
                    }
                )
            latest = (dict(previous_meta), dict(meta), diff)
        previous_meta, previous = meta, content
    for history in entries.values():
        history.reverse()
    return SnapshotHistory(entries=dict(entries), latest=latest)


@dataclass(frozen=True)
class LegacyHistory:
    """PoB 변형 이력. entries가 None이면 skipped에 건너뛴 이유가 있다."""

    entries: list[dict[str, Any]] | None
    skipped: str | None
    unchanged_transitions: int = 0


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def pob_variant_history(detail: Mapping[str, Any]) -> LegacyHistory:
    """ "Pre x.y.z"와 "Current"만으로 된 변형 목록을 패치 순서로 놓고 인접 변형을 비교한다.

    toVersion은 바뀐 패치(앞 변형 라벨의 버전), fromVersion은 앞 변형이 시작된 패치다.
    가장 오래된 변형이 시작된 패치는 PoB에 없으므로 빈 문자열이다.
    """
    raw_summary = detail.get("item")
    summary: Mapping[str, Any] = raw_summary if isinstance(raw_summary, dict) else {}
    labels = summary.get("variants")
    if not isinstance(labels, list) or len(labels) <= 1:
        return LegacyHistory(entries=None, skipped=None)
    variants = detail.get("variants")
    if not isinstance(variants, list):
        return LegacyHistory(entries=None, skipped="not_materialized")
    if len(variants) != len(labels):
        return LegacyHistory(entries=None, skipped="incomplete")
    current = [v for v in variants if str(v.get("label")).strip() == _CURRENT_LABEL]
    if len(current) != 1:
        return LegacyHistory(entries=None, skipped="no_current")
    dated: list[tuple[tuple[int, ...], str, Mapping[str, Any]]] = []
    for variant in variants:
        label = str(variant.get("label")).strip()
        if label == _CURRENT_LABEL:
            continue
        match = _PRE_LABEL.fullmatch(label)
        if match is None:
            return LegacyHistory(entries=None, skipped="compound_label")
        dated.append((_version_key(match.group(1)), match.group(1), variant))
    if len({key for key, _, _ in dated}) != len(dated):
        return LegacyHistory(entries=None, skipped="duplicate_version")
    dated.sort(key=lambda row: row[0])
    ordered: list[tuple[str, str, Mapping[str, Any]]] = [
        (str(variant["label"]).strip(), version, variant)
        for _, version, variant in dated
    ]
    ordered.append((_CURRENT_LABEL, "", current[0]))
    name = str(summary.get("title") or summary.get("name") or detail.get("id") or "")
    entries: list[dict[str, Any]] = []
    unchanged = 0
    for position in range(len(ordered) - 1):
        from_label, boundary, from_variant = ordered[position]
        to_label, _, to_variant = ordered[position + 1]
        changes = diff_entity(
            project_item(from_variant["item"], name),
            project_item(to_variant["item"], name),
        )
        direction = entry_direction(changes)
        if direction is None:
            unchanged += 1
            continue
        entries.append(
            {
                "fromVersion": ordered[position - 1][1] if position > 0 else "",
                "toVersion": boundary,
                "fromLabel": from_label,
                "toLabel": to_label,
                "source": "pob_variant",
                "capturedAt": None,
                "direction": direction,
                "changes": changes,
            }
        )
    entries.reverse()
    return LegacyHistory(entries=entries, skipped=None, unchanged_transitions=unchanged)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _read_bundle_json(game_dir: Path, files: Any, key: str, filename: str) -> Any:
    meta = files.get(key) if isinstance(files, dict) else None
    if not isinstance(meta, dict):
        raise HistoryArchiveError(
            f"{game_dir / 'manifest.json'}에 {key} 파일 정보가 없습니다"
        )
    try:
        raw, _ = read_verified_gzip(
            game_dir / filename, meta, what=f"{game_dir.name} 도감"
        )
    except DbUnavailableError as exc:
        raise HistoryArchiveError(str(exc)) from exc
    return json.loads(raw)


def capture_from_bundle(
    bundle_dir: Path, history_dir: Path, game: GameId, *, label: str | None = None
) -> CaptureResult:
    """이미 빌드된 도감 번들에서 스냅샷을 만들어 보관소에 추가한다."""
    game_dir = bundle_dir / game
    manifest_path = game_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_bytes())
    except (OSError, ValueError) as exc:
        raise HistoryArchiveError(f"{manifest_path}를 읽지 못했습니다: {exc}") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("schemaVersion") != BUNDLE_SCHEMA_VERSION
        or manifest.get("game") != game
    ):
        raise HistoryArchiveError(f"{manifest_path} 형식이 올바르지 않습니다")
    if not manifest.get("sourceRevision"):
        raise HistoryArchiveError(
            f"{manifest_path}에 sourceRevision이 없습니다. git 체크아웃에서 번들을 다시 빌드하세요"
        )
    files = manifest.get("files")
    content = project_snapshot(
        game,
        items=_read_bundle_json(game_dir, files, "items", "items.json.gz"),
        gems=_read_bundle_json(game_dir, files, "gems", "gems.json.gz"),
        socketables=_read_bundle_json(
            game_dir, files, "socketables", "socketables.json.gz"
        ),
        tree_layout=_read_bundle_json(
            game_dir, files, "treeLayout", "tree-layout.json.gz"
        ),
    )
    return capture_snapshot(
        history_dir,
        game,
        content,
        pob_version=manifest.get("pobVersion"),
        tree_version=manifest.get("treeVersion"),
        source_revision=manifest.get("sourceRevision"),
        label=label,
    )


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PoB 도감 버전 스냅샷 보관소")
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture", help="빌드된 번들을 스냅샷으로 보관한다")
    capture.add_argument("--bundle-dir", type=Path, default=LOCAL_DB_BUNDLE_DIR)
    capture.add_argument("--history-dir", type=Path, default=DEFAULT_HISTORY_DIR)
    capture.add_argument("--games", nargs="+", choices=_GAMES, default=None)
    capture.add_argument("--label", default=None, help="스냅샷 표시 이름(생략 시 자동)")
    args = parser.parse_args(list(argv) if argv is not None else None)

    games: list[GameId] = (
        list(args.games)
        if args.games
        else [
            game
            for game in _GAMES
            if (args.bundle_dir / game / "manifest.json").is_file()
        ]
    )
    if not games:
        parser.error(f"{args.bundle_dir}에 도감 번들이 없습니다")
    for game in games:
        result = capture_from_bundle(
            args.bundle_dir, args.history_dir, game, label=args.label
        )
        state = "captured" if result.created else "unchanged"
        print(
            f"[{game}] {state} {result.meta['snapshotId']} counts={result.meta['counts']}"
        )
    print(
        "번들에 이력을 반영하려면: python -m pob_ai.web.build_db_bundle "
        f"--from-bundle {args.bundle_dir} --out {args.bundle_dir} --history-dir {args.history_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
