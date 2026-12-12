"""내 빌드 패치 영향 리포트(Patch Impact Report) 계산 모듈.

PoB Lua 워커를 점유하지 않고, 이미 계산된 빌드 스냅숏(`BuildState`)과
정적 DB 패치 이력(`DbStore`의 `history.json.gz` / `diff`)을 대조해
장착 장비·소켓 젬·할당 패시브의 버전별 상향/하향/조정 및 미반영 줄을 즉시 집계한다.
"""

from __future__ import annotations

import json
from typing import Any

from pob_ai.games import GameId
from pob_ai.measurability import summarize_build_measurability

from .db_store import DbStore, DbUnavailableError, InvalidDbIdError


def _norm(text: Any) -> str:
    return (
        str(text).strip().casefold() if isinstance(text, str) and text.strip() else ""
    )


def _polarity_from_changes(changes: list[dict[str, Any]], fallback: str) -> str:
    dirs = {
        str(c.get("direction") or "")
        for c in changes
        if isinstance(c, dict) and c.get("direction")
    }
    if not dirs:
        return fallback
    if dirs == {"buff"}:
        return "buff"
    if dirs == {"nerf"}:
        return "nerf"
    return "adjusted"


def _filter_gem_changes(
    changes: list[dict[str, Any]], *, is_gemling: bool
) -> list[dict[str, Any]]:
    """젬링 리저네어가 아닌 빌드에서는 altQuality 전용 변경을 제외한다."""
    if is_gemling:
        return list(changes)
    return [
        c
        for c in changes
        if not (
            isinstance(c, dict) and str(c.get("field") or "").startswith("altQuality.")
        )
    ]


def _index_diff_entries(
    payload: dict[str, Any] | None,
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
    dict[str, dict[str, Any]],
    dict[str, list[dict[str, Any]]],
]:
    """diff 페이로드의 entries를 (items_by_name, gems_by_name, passives_by_id, socketables_by_name)로 인덱싱한다."""
    items_by_name: dict[str, list[dict[str, Any]]] = {}
    gems_by_name: dict[str, list[dict[str, Any]]] = {}
    passives_by_id: dict[str, dict[str, Any]] = {}
    socketables_by_name: dict[str, list[dict[str, Any]]] = {}
    if not isinstance(payload, dict):
        return items_by_name, gems_by_name, passives_by_id, socketables_by_name
    for entry in payload.get("entries") or ():
        if not isinstance(entry, dict):
            continue
        cat = entry.get("category")
        if cat == "passives":
            eid = str(entry.get("id") or "").strip()
            if eid:
                passives_by_id[eid] = entry
        elif cat == "items":
            for key in (_norm(entry.get("name")), _norm(entry.get("nameKo"))):
                if key:
                    items_by_name.setdefault(key, []).append(entry)
        elif cat == "gems":
            for key in (_norm(entry.get("name")), _norm(entry.get("nameKo"))):
                if key:
                    gems_by_name.setdefault(key, []).append(entry)
        elif cat == "socketables":
            for key in (_norm(entry.get("name")), _norm(entry.get("nameKo"))):
                if key:
                    socketables_by_name.setdefault(key, []).append(entry)
    return items_by_name, gems_by_name, passives_by_id, socketables_by_name


def _build_measurability(state: dict[str, Any]) -> dict[str, Any]:
    summary = state.get("summary")
    if isinstance(summary, dict) and isinstance(summary.get("measurability"), dict):
        return dict(summary["measurability"])
    validation = state.get("validation")
    unmodelled = validation.get("unmodelled") if isinstance(validation, dict) else None
    return summarize_build_measurability(unmodelled).to_dict()


def build_patch_impact(
    state: dict[str, Any],
    db_store: DbStore,
    *,
    from_snapshot: str | None = None,
    to_snapshot: str | None = None,
) -> dict[str, Any]:
    """현재 빌드 스냅숏이 최신 패치(또는 지정 버전 쌍)에서 받은 변경 영향을 집계한다."""
    raw_game = state.get("game")
    if raw_game not in ("poe1", "poe2"):
        raise ValueError(f"지원하지 않는 게임입니다: {raw_game!r}")
    game: GameId = raw_game

    measurability = _build_measurability(state)
    raw_summary = state.get("summary")
    summary_dict: dict[str, Any] = raw_summary if isinstance(raw_summary, dict) else {}
    ascendancy = str(summary_dict.get("ascendClassName") or "")
    is_gemling = game == "poe2" and ascendancy == "Gemling Legionnaire"

    if (from_snapshot is None) != (to_snapshot is None):
        raise InvalidDbIdError("from과 to 스냅샷 ID는 함께 지정해야 합니다")

    try:
        history_raw = db_store.get_history_blob(game).raw
        history = json.loads(history_raw)
    except (DbUnavailableError, ValueError):
        return {
            "game": game,
            "available": False,
            "reason": "db_history_unavailable",
            "snapshots": [],
            "transition": None,
            "clientGemTransition": None,
            "counts": {
                "buff": 0,
                "nerf": 0,
                "adjusted": 0,
                "added": 0,
                "removed": 0,
                "total": 0,
            },
            "affected": {"items": [], "gems": [], "passives": []},
            "measurability": measurability,
        }

    snapshots = [
        {
            "snapshotId": s.get("snapshotId"),
            "label": s.get("label"),
            "pobVersion": s.get("pobVersion"),
            "treeVersion": s.get("treeVersion"),
        }
        for s in (history.get("snapshots") or ())
        if isinstance(s, dict)
    ]

    snapshot_diff: dict[str, Any] | None = None
    client_gem_diff: dict[str, Any] | None = None

    if from_snapshot is not None and to_snapshot is not None:
        blob = db_store.get_diff_blob(game, from_snapshot, to_snapshot)
        if blob is None:
            raise KeyError(
                f"스냅샷을 찾을 수 없습니다: {from_snapshot} -> {to_snapshot}"
            )
        snapshot_diff = json.loads(blob.raw)
    else:
        raw_latest = history.get("latestDiff")
        if isinstance(raw_latest, dict):
            snapshot_diff = raw_latest
        raw_client = history.get("clientGemDiff")
        if isinstance(raw_client, dict):
            client_gem_diff = raw_client

    items_idx, snap_gems_idx, passives_idx, _ = _index_diff_entries(snapshot_diff)
    _, client_gems_idx, _, _ = _index_diff_entries(client_gem_diff)

    # 1) 장착 장비 대조 (유니크 제목 우선, 베이스명 보조)
    affected_items: list[dict[str, Any]] = []
    seen_item_keys: set[tuple[str, str]] = set()
    for slot in state.get("slots") or ():
        if not isinstance(slot, dict) or not slot.get("active", True):
            continue
        item = slot.get("item")
        if not isinstance(item, dict):
            continue
        slot_name = str(slot.get("name") or "")
        candidates: list[str] = []
        for field in ("title", "name", "baseName"):
            normed = _norm(item.get(field))
            if normed and normed not in candidates:
                candidates.append(normed)
        matched: dict[str, Any] | None = None
        for key in candidates:
            hits = items_idx.get(key)
            if hits:
                # 유니크 아이템이면 유니크 엔트리를 우선 선택
                if item.get("rarity") == "UNIQUE":
                    matched = next(
                        (
                            h
                            for h in hits
                            if not str(h.get("id") or "").startswith("base--")
                        ),
                        hits[0],
                    )
                else:
                    matched = next(
                        (
                            h
                            for h in hits
                            if str(h.get("id") or "").startswith("base--")
                        ),
                        hits[0],
                    )
                break
        if matched is None:
            continue
        dedup_key = (slot_name, str(matched.get("id") or ""))
        if dedup_key in seen_item_keys:
            continue
        seen_item_keys.add(dedup_key)
        affected_items.append(
            {
                "category": "items",
                "slot": slot_name,
                "id": matched.get("id"),
                "name": matched.get("name"),
                "nameKo": matched.get("nameKo"),
                "iconUrl": matched.get("iconUrl") or item.get("iconUrl"),
                "rarity": item.get("rarity"),
                "direction": matched.get("direction") or "adjusted",
                "source": "snapshot_diff",
                "changes": list(matched.get("changes") or ()),
            }
        )

    # 2) 소켓 젬 대조 (1.0 클라이언트 실측 우선 + 스냅샷 이력 병합)
    affected_gems: list[dict[str, Any]] = []
    seen_gem_keys: set[tuple[str, str]] = set()
    raw_skills = state.get("skills")
    skills: dict[str, Any] = raw_skills if isinstance(raw_skills, dict) else {}
    for group in skills.get("groups") or ():
        if not isinstance(group, dict):
            continue
        group_index = group.get("index")
        group_enabled = bool(group.get("enabled", True))
        for gem in group.get("gems") or ():
            if not isinstance(gem, dict):
                continue
            gem_name = _norm(gem.get("name"))
            if not gem_name:
                continue
            gem_enabled = group_enabled and bool(gem.get("enabled", True))
            for source_tag, pool in (
                ("client_1_0", client_gems_idx),
                ("snapshot_diff", snap_gems_idx),
            ):
                hits = pool.get(gem_name)
                if not hits:
                    continue
                entry = hits[0]
                eid = str(entry.get("id") or "")
                dedup_key = (source_tag, eid)
                if dedup_key in seen_gem_keys:
                    continue
                raw_changes = list(entry.get("changes") or ())
                filtered = _filter_gem_changes(raw_changes, is_gemling=is_gemling)
                # 젬링 전용 altQuality 변경만 있던 젬은 비젬링 빌드에서 노이즈 제거
                if raw_changes and not filtered:
                    continue
                seen_gem_keys.add(dedup_key)
                direction = (
                    _polarity_from_changes(
                        filtered, str(entry.get("direction") or "adjusted")
                    )
                    if filtered
                    else str(entry.get("direction") or "adjusted")
                )
                affected_gems.append(
                    {
                        "category": "gems",
                        "groupIndex": group_index,
                        "enabled": gem_enabled,
                        "support": bool(gem.get("support") or entry.get("support")),
                        "id": eid,
                        "name": entry.get("name"),
                        "nameKo": entry.get("nameKo"),
                        "iconUrl": entry.get("iconUrl"),
                        "direction": direction,
                        "source": source_tag,
                        "changes": filtered,
                    }
                )

    # 3) 할당 패시브 노드 대조
    affected_passives: list[dict[str, Any]] = []
    raw_tree = state.get("tree")
    tree: dict[str, Any] = raw_tree if isinstance(raw_tree, dict) else {}
    for raw_nid in tree.get("allocatedIds") or ():
        nid_str = str(raw_nid)
        passive_entry = passives_idx.get(nid_str)
        if passive_entry is None:
            continue
        affected_passives.append(
            {
                "category": "passives",
                "nodeId": int(raw_nid) if isinstance(raw_nid, int) else nid_str,
                "id": nid_str,
                "name": passive_entry.get("name"),
                "nameKo": passive_entry.get("nameKo"),
                "kind": passive_entry.get("kind"),
                "ascendancy": passive_entry.get("ascendancy"),
                "direction": passive_entry.get("direction") or "adjusted",
                "source": "snapshot_diff",
                "changes": list(passive_entry.get("changes") or ()),
            }
        )

    counts = {
        "buff": 0,
        "nerf": 0,
        "adjusted": 0,
        "added": 0,
        "removed": 0,
        "total": 0,
    }
    for row in (*affected_items, *affected_gems, *affected_passives):
        direction = str(row.get("direction") or "adjusted")
        if direction in counts:
            counts[direction] += 1
        counts["total"] += 1

    # 정렬: 하향(nerf) → 조정(adjusted) → 상향(buff) → 기타 순으로 위험부터 눈에 띄게
    order = {"nerf": 0, "removed": 1, "adjusted": 2, "buff": 3, "added": 4}
    affected_items.sort(
        key=lambda r: (order.get(str(r["direction"]), 9), str(r.get("slot") or ""))
    )
    affected_gems.sort(
        key=lambda r: (
            order.get(str(r["direction"]), 9),
            0 if r["source"] == "client_1_0" else 1,
            str(r.get("name") or ""),
        )
    )
    affected_passives.sort(
        key=lambda r: (order.get(str(r["direction"]), 9), str(r.get("name") or ""))
    )

    transition = (
        {
            "fromSnapshotId": snapshot_diff.get("fromSnapshotId"),
            "toSnapshotId": snapshot_diff.get("toSnapshotId"),
            "fromLabel": snapshot_diff.get("fromLabel"),
            "toLabel": snapshot_diff.get("toLabel"),
        }
        if isinstance(snapshot_diff, dict)
        else None
    )
    client_gem_transition = (
        {
            "fromLabel": client_gem_diff.get("fromLabel"),
            "toLabel": client_gem_diff.get("toLabel"),
        }
        if isinstance(client_gem_diff, dict)
        else None
    )

    return {
        "game": game,
        "available": transition is not None or client_gem_transition is not None,
        "snapshots": snapshots,
        "transition": transition,
        "clientGemTransition": client_gem_transition,
        "counts": counts,
        "affected": {
            "items": affected_items,
            "gems": affected_gems,
            "passives": affected_passives,
        },
        "measurability": measurability,
    }
