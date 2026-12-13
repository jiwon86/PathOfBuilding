"""내 빌드 패치 영향 리포트(Patch Impact Report) 계산 모듈.

PoB Lua 워커를 점유하지 않고, 이미 계산된 빌드 스냅숏(`BuildState`)과
정적 DB 패치 이력(`DbStore`의 `history.json.gz` / `diff`)을 대조해
장착 장비·소켓 젬·할당 패시브의 버전별 상향/하향/조정 및 미반영 줄을 즉시 집계한다.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import re
from typing import Any

from pob_ai.games import GameId
from pob_ai.measurability import summarize_build_measurability

from .db_diff import entry_direction
from .db_store import DbStore, DbUnavailableError, InvalidDbIdError

_KST = timezone(timedelta(hours=9))
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _norm(text: Any) -> str:
    return (
        str(text).strip().casefold() if isinstance(text, str) and text.strip() else ""
    )


def _filter_gem_changes(
    changes: list[dict[str, Any]], *, is_gemling: bool
) -> list[dict[str, Any]]:
    """젬링 리저네어가 아닌 빌드에서는 altQuality 전용 변경을 제외한다."""
    if is_gemling:
        return list(changes)
    return [
        c
        for c in changes
        if str(c.get("field") or "").partition(".")[0]
        not in ("altQuality", "altQualityStats")
    ]


def _update_stamps(group: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """같은 트리 버전의 DB 기록일을 구분한다. 소급 자료의 시각은 PoB 커밋 시각이다."""
    if len(group) == 1:
        return [("", "")]
    days: list[date | None] = [
        datetime.fromtimestamp(s["capturedAt"], _KST).date()
        if s["capturedAt"] is not None
        else None
        for s in group
    ]
    include_year = len({day.year for day in days if day}) > 1
    counts = Counter(days)
    stamps = []
    for number, day in enumerate(days, 1):
        if day is None:
            stamps.append((f"{number}차", f"Update {number}"))
            continue
        ko = day.strftime("%Y.%m.%d" if include_year else "%m.%d")
        en = f"{_MONTHS[day.month - 1]} {day.day}"
        if include_year:
            en += f", {day.year}"
        if counts[day] > 1:
            ko += f" · {number}차"
            en += f" · Update {number}"
        stamps.append((ko, en))
    return stamps


def _snapshot_labels(
    game_name: str, history: dict[str, Any], diff: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """옵션과 선택 구간이 같은 날짜와 회차를 쓰도록 전체 이력에서 한 번만 정한다."""
    snapshots: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for meta in history.get("snapshots") or ():
        if not isinstance(meta, dict):
            continue
        row = {
            k: meta.get(k)
            for k in ("snapshotId", "label", "pobVersion", "treeVersion", "capturedAt")
        }
        version = str(row["treeVersion"] or "").replace("_", ".")
        row["gameVersion"] = version or None
        snapshots.append(row)
        groups[version].append(row)

    stamps: dict[str, tuple[str, str]] = {}
    for version, group in groups.items():
        name = f"{game_name} {version}".rstrip()
        for row, (ko, en) in zip(group, _update_stamps(group), strict=True):
            stamps[row["snapshotId"]] = (ko, en)
            if ko and row is snapshots[-1]:
                ko += " · 최신"
                en += " · Latest"
            row["displayLabelKo"] = f"{name} ({ko})" if ko else name
            row["displayLabelEn"] = f"{name} ({en})" if en else name

    if diff is None:
        return snapshots, None
    transition = {
        k: diff.get(k)
        for k in ("fromSnapshotId", "toSnapshotId", "fromLabel", "toLabel")
    }
    by_id = {s["snapshotId"]: s for s in snapshots}
    start = by_id.get(transition["fromSnapshotId"])
    end = by_id.get(transition["toSnapshotId"])
    if not start or not end:
        # Older comparisons without matching snapshot IDs retain their original labels.
        return snapshots, transition
    transition["technicalRange"] = (
        f"PoB {start['pobVersion']} → PoB {end['pobVersion']}"
    )
    version = start["gameVersion"]
    if version and version == end["gameVersion"]:
        a_ko, a_en = stamps[start["snapshotId"]]
        b_ko, b_en = stamps[end["snapshotId"]]
        latest = end is snapshots[-1] and start is snapshots[-2]
        ko = "최근 업데이트" if latest else "업데이트"
        en = "Latest Update" if latest else "Update"
        transition["displayRangeKo"] = f"{game_name} {version} {ko} ({a_ko} → {b_ko})"
        transition["displayRangeEn"] = f"{game_name} {version} {en} ({a_en} → {b_en})"
    else:
        for lang in ("Ko", "En"):
            label = "displayLabel" + lang
            transition["displayRange" + lang] = f"{start[label]} → {end[label]}"
    return snapshots, transition


def _client_transition(
    game_name: str, diff: dict[str, Any] | None
) -> dict[str, Any] | None:
    if diff is None:
        return None
    policy = diff.get("overlayPolicy") or {}
    version = policy.get("targetGameVersion")
    if not version:
        # Older bundles expose the target only in toLabel, e.g. PoE2 1.0.0 (클라이언트 실측).
        match = re.match(
            r"^(?:PoE\s*[12]\s+)?(\d+\.\d+(?:\.\d+)?[a-z]?)\b",
            str(diff.get("toLabel") or ""),
        )
        version = match[1] if match else ""
    if version.count(".") == 2:
        version = version.removesuffix(".0")
    name = f"{game_name} {version}".rstrip()
    return {
        "fromLabel": diff.get("fromLabel"),
        "toLabel": diff.get("toLabel"),
        "displayRangeKo": f"{name} 클라이언트 실측 반영",
        "displayRangeEn": f"{name} Client Gem Verification",
    }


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


def _resolve_default_snapshot_diff(
    game: GameId,
    history: dict[str, Any],
    db_store: DbStore,
) -> dict[str, Any] | None:
    """기본 패치 비교 시 동일 게임 버전 내 비교라면 직전 게임 버전과의 diff를 우선 사용한다."""
    raw_latest = history.get("latestDiff")
    snapshot_diff = raw_latest if isinstance(raw_latest, dict) else None
    raw_snaps = [s for s in (history.get("snapshots") or ()) if isinstance(s, dict)]
    if len(raw_snaps) < 2:
        return snapshot_diff

    by_id = {str(s.get("snapshotId") or ""): s for s in raw_snaps}
    to_id = str(
        (snapshot_diff.get("toSnapshotId") if snapshot_diff else None)
        or raw_snaps[-1].get("snapshotId")
        or ""
    )
    from_id = str(snapshot_diff.get("fromSnapshotId") or "") if snapshot_diff else ""
    to_meta = by_id.get(to_id)
    from_meta = by_id.get(from_id)
    to_ver = str(to_meta.get("treeVersion") or "") if to_meta else ""
    from_ver = str(from_meta.get("treeVersion") or "") if from_meta else ""

    # 최신 비교가 같은 게임 버전(예: 1.0 → 1.0)이면 직전 다른 게임 버전(예: 0.5 → 1.0)과 비교한다.
    if to_meta and to_ver and (not from_meta or from_ver == to_ver):
        to_idx = next(
            (i for i, s in enumerate(raw_snaps) if s.get("snapshotId") == to_id),
            len(raw_snaps) - 1,
        )
        for prev in reversed(raw_snaps[:to_idx]):
            prev_ver = str(prev.get("treeVersion") or "")
            prev_id = str(prev.get("snapshotId") or "")
            if prev_id and prev_ver and prev_ver != to_ver:
                try:
                    blob = db_store.get_diff_blob(game, prev_id, to_id)
                except DbUnavailableError:
                    break
                if blob is not None:
                    try:
                        return json.loads(blob.raw)
                    except ValueError:
                        break
                break
    return snapshot_diff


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
        snapshot_diff = _resolve_default_snapshot_diff(game, history, db_store)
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
                    entry_direction(filtered) or entry.get("direction") or "adjusted"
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

    game_name = "PoE 2" if game == "poe2" else "PoE 1"
    snapshots, transition = _snapshot_labels(game_name, history, snapshot_diff)
    client_gem_transition = _client_transition(game_name, client_gem_diff)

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
