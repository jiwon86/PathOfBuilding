"""작성자 초안의 편집·캡처·발행과 스냅샷 기반 가이드 점검 도구."""

from __future__ import annotations

from typing import Any

from ..guide_client import GuideClient, GuideError, normalize_pob_input
from ..guide_entities import ENTITIES_SCHEMA, resolve_guide_entities
from ..leveling import LEVELING_SCHEMA, derive_leveling_stage
from ..toolbox import Tool, ToolError
from .common import Context, schema

_GUIDES = "/api/guides"
_GUIDE_ID = {"type": "string", "pattern": "^[A-Za-z0-9_-]{8,40}$"}
_REVISION = {
    "type": "integer",
    "minimum": 1,
    "description": "Refuse to edit or publish if the current draftRev differs.",
}
_TEXT = {"type": "string"}
_NONEMPTY = {"type": "string", "minLength": 1}
_STRINGS = {"type": "array", "items": _TEXT}
_FIELDS = {
    "title": {**_TEXT, "maxLength": 120},
    "subtitle": _TEXT,
    "audience": _TEXT,
    "requirements": _TEXT,
    "overview": _TEXT,
    "tags": _STRINGS,
    "pros": _STRINGS,
    "cons": _STRINGS,
    "ratings": {
        **schema(
            {
                key: {"type": "integer", "minimum": 0, "maximum": 5}
                for key in ("mapping", "bossing", "defense", "budget", "leveling")
            }
        ),
        "minProperties": 1,
    },
    "videoUrl": {**_TEXT, "description": "YouTube video URL, or empty to clear."},
    "sourceAuthor": _TEXT,
    "sourceUrl": _TEXT,
    "faq": {"type": "array", "items": schema({"q": _TEXT, "a": _TEXT}, ["q", "a"])},
}
_STAGE_FIELDS = {
    "title": _TEXT,
    "levelRange": _TEXT,
    "goal": _TEXT,
    "changes": _TEXT,
    "checklist": _STRINGS,
    "notes": _TEXT,
    "linkedPresetName": {"type": ["string", "null"]},
}
_SET_ID = {"type": "integer", "minimum": 1}
_STAGE = schema(
    {
        "stageId": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,40}$"},
        **_STAGE_FIELDS,
        "pob_input": {
            "description": "PoB code, XML, or URL as a string or a single-key object.",
            "oneOf": [
                _NONEMPTY,
                {
                    **schema({key: _NONEMPTY for key in ("code", "xml", "url")}),
                    "minProperties": 1,
                    "maxProperties": 1,
                },
            ],
        },
        "preset": {
            **schema(
                {
                    "loadout": _NONEMPTY,
                    "treeSpecId": _SET_ID,
                    "skillSetId": _SET_ID,
                    "itemSetId": _SET_ID,
                    "configSetId": _SET_ID,
                }
            ),
            "minProperties": 1,
        },
        "presetLabel": {**_TEXT, "maxLength": 120},
    },
    ["stageId"],
)
_STAGE_PATCH = {
    **schema({"index": {"type": "integer", "minimum": 0}, **_STAGE_FIELDS}, ["index"]),
    "minProperties": 2,
}


def _read_guide(response: dict[str, Any], guide_id: str) -> dict[str, Any]:
    """발행본과 초안은 다를 수 있다. 작성자용 응답이 아니면 쓰기를 이어가지 않는다."""
    guide = response.get("guide")
    if (
        not isinstance(guide, dict)
        or guide.get("guideId") != guide_id
        or guide.get("game") not in ("poe1", "poe2")
        or guide.get("visibility") not in ("draft", "public", "unlisted")
        or type(guide.get("draftRev")) is not int
        or guide["draftRev"] < 1
    ):
        raise GuideError("Invalid guide details.", code="invalid_response")
    draft = guide.get("draftDocument")
    if (
        not isinstance(draft, dict)
        or _FIELDS.keys() - draft.keys() - {"sourceUrl", "sourceAuthor"}
        or not isinstance(draft["ratings"], dict)
        or not isinstance(draft.get("stages"), list)
        or not isinstance(draft.get("snapshots"), dict)
        or not all(
            isinstance(stage, dict)
            and isinstance(stage.get("stageId"), str)
            and (
                stage.get("snapshotId") is None
                or (
                    isinstance(stage["snapshotId"], str)
                    and stage["snapshotId"] in draft["snapshots"]
                )
            )
            for stage in draft["stages"]
        )
    ):
        raise GuideError("Invalid guide draft response.", code="invalid_response")
    return guide


def _owned(client: GuideClient, args: dict[str, Any]) -> dict[str, Any]:
    guide_id = args["guide_id"]
    response = client.request("GET", f"{_GUIDES}/{guide_id}")
    if response.get("canEdit") is not True:
        raise GuideError("Author access is required.", code="guide_forbidden")
    guide = _read_guide(response, guide_id)
    if "game" in args and args["game"] != guide.get("game"):
        raise ToolError("The guide's game cannot be changed.")
    if "expected_draft_rev" in args and args["expected_draft_rev"] != guide["draftRev"]:
        raise GuideError(
            f"Draft changed. Current draftRev is {guide['draftRev']}.",
            code="draft_conflict",
            status=409,
        )
    return guide


def _visibility(
    client: GuideClient, guide: dict[str, Any], visibility: str
) -> dict[str, Any]:
    guide_id = guide["guideId"]
    action = "unpublish" if visibility == "draft" else "publish"
    body = {"expectedDraftRev": guide["draftRev"]}
    if action == "publish":
        body["visibility"] = visibility
    response = client.request("POST", f"{_GUIDES}/{guide_id}/{action}", body)
    updated = _read_guide(response, guide_id)
    if updated["visibility"] != visibility:
        raise GuideError("Unexpected guide visibility.", code="invalid_response")
    return updated


def _summary(guide: dict[str, Any]) -> dict[str, Any]:
    return {key: guide[key] for key in ("guideId", "draftRev", "visibility")}


def _publish(args: dict[str, Any]) -> dict[str, Any]:
    client = GuideClient()
    guide = _owned(client, args)
    return {"ok": True, **_summary(_visibility(client, guide, args["visibility"]))}


def _list_guides(args: dict[str, Any]) -> dict[str, Any]:
    items = GuideClient().request("GET", "/api/me/guides").get("items")
    if not isinstance(items, list) or not all(
        isinstance(row, dict) and "guideId" in row and "draftRev" in row
        for row in items
    ):
        raise GuideError("Invalid guide list.", code="invalid_response")
    keys = (
        "guideId",
        "game",
        "title",
        "visibility",
        "stageCount",
        "updatedAt",
        "draftRev",
        "hasPublished",
        "hasUnpublishedChanges",
    )
    return {"items": [{key: row[key] for key in keys if key in row} for row in items]}


def _capture_requests(stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """생성 요청 전에 모든 단계 ID와 캡처 입력을 검사한다."""
    captures = []
    seen = set()
    for stage in stages:
        stage_id = stage["stageId"]
        if stage_id in seen:
            raise ToolError("Each stageId must be unique.")
        seen.add(stage_id)
        preset = {k: stage[k] for k in ("preset", "presetLabel") if k in stage}
        if "pob_input" in stage:
            captures.append(
                {
                    "stageId": stage_id,
                    "pobInput": normalize_pob_input(stage["pob_input"]),
                    **preset,
                }
            )
        elif preset:
            raise ToolError("A stage preset or presetLabel requires pob_input.")
    return captures


def _edit_document(
    draft: dict[str, Any],
    fields: dict[str, Any],
    stages: list[dict[str, Any]],
    *,
    patch: bool,
) -> dict[str, Any]:
    # 서버는 단계별 snapshotId로 스냅샷을 보존한다. 큰 원본과 캡처 입력은 전송하지 않는다.
    document = {key: value for key, value in draft.items() if key != "snapshots"}
    document.update(fields)
    if "ratings" in fields:
        document["ratings"] = {**draft["ratings"], **fields["ratings"]}
    current = [dict(stage) for stage in draft["stages"]]
    by_id = {stage["stageId"]: stage for stage in current}
    for change in stages:
        if patch:
            index = int(change["index"])
            if index >= len(current):
                raise ToolError(f"Stage index {index} is out of range.")
            target = current[index]
        else:
            stage_id = change["stageId"]
            if stage_id not in by_id:
                by_id[stage_id] = {"stageId": stage_id}
                current.append(by_id[stage_id])
            target = by_id[stage_id]
        target.update({k: change[k] for k in _STAGE_FIELDS if k in change})
    document["stages"] = current
    return document


def _after_write(
    response: dict[str, Any], guide: dict[str, Any], *, capture: bool
) -> dict[str, Any]:
    updated = _read_guide(response, guide["guideId"])
    if not capture and response.get("draftRev") != updated["draftRev"]:
        raise GuideError("Inconsistent saved draftRev.", code="invalid_response")
    # 내용이 같은 저장은 버전을 유지한다. 새 캡처는 항상 한 번만 증가한다.
    delta = updated["draftRev"] - guide["draftRev"]
    if delta not in ((1,) if capture else (0, 1)):
        raise GuideError(
            "Unexpected draft revision. Review the current draft before resuming.",
            code="draft_conflict",
            currentDraftRev=updated["draftRev"],
        )
    return updated


def _capture(
    client: GuideClient, guide: dict[str, Any], capture: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    response = client.request(
        "POST",
        f"{_GUIDES}/{guide['guideId']}/capture-stage",
        {**capture, "expectedDraftRev": guide["draftRev"]},
    )
    updated = _after_write(response, guide, capture=True)
    snapshot = response.get("snapshot")
    if (
        not isinstance(snapshot, dict)
        or not snapshot.get("snapshotId")
        or not isinstance(response.get("displaced"), list)
        or not any(
            stage["stageId"] == capture["stageId"]
            and stage.get("snapshotId") == snapshot["snapshotId"]
            for stage in updated["draftDocument"]["stages"]
        )
    ):
        raise GuideError("Invalid stage capture response.", code="invalid_response")
    return updated, {
        "stageId": capture["stageId"],
        "snapshotId": snapshot["snapshotId"],
        "displaced": response["displaced"],
    }


def _edit(args: dict[str, Any], *, patch: bool) -> dict[str, Any]:
    fields = args.get("fields" if patch else "metadata", {})
    stages = args.get("stages", [])
    if not fields and not stages:
        raise ToolError("Supply at least one guide field or stage.")
    captures = [] if patch else _capture_requests(stages)
    client = GuideClient()
    completed: list[str] = []
    captured: list[dict[str, Any]] = []
    if "guide_id" in args:
        guide = _owned(client, args)
    else:
        if "game" not in args or "title" not in fields or "expected_draft_rev" in args:
            raise ToolError(
                "A new guide requires game and metadata.title and has no revision."
            )
        created = client.request(
            "POST", _GUIDES, {"game": args["game"], "title": fields["title"]}
        )
        guide_id = created.get("guideId")
        if not isinstance(guide_id, str) or not guide_id:
            raise GuideError("Missing created guideId.", code="invalid_response")
        completed.append("create")
        try:
            guide = _read_guide(created, guide_id)
        except GuideError as exc:
            return {
                "ok": False,
                "guideId": guide_id,
                "completed": completed,
                "failed": "read_draft",
                "error": exc.details,
            }

    guide_id = guide["guideId"]
    visibility = guide["visibility"]
    if args.get("republish") and visibility == "draft":
        raise ToolError(
            "This guide is a draft. Use publish_guide with an explicit visibility."
        )
    document = _edit_document(guide["draftDocument"], fields, stages, patch=patch)
    step = "save"
    try:
        response = client.request(
            "PUT",
            f"{_GUIDES}/{guide_id}/draft",
            {"document": document, "expectedDraftRev": guide["draftRev"]},
        )
        guide = _after_write(response, guide, capture=False)
        completed.append(step)
        for capture in captures:
            step = f"capture:{capture['stageId']}"
            guide, result = _capture(client, guide, capture)
            captured.append(result)
            completed.append(step)
        if args.get("republish"):
            step = "republish"
            if guide["visibility"] != visibility:
                raise GuideError(
                    "Visibility changed during editing. Review before republishing.",
                    code="visibility_changed",
                )
            guide = _visibility(client, guide, visibility)
            completed.append(step)
    except GuideError as exc:
        # 이미 저장된 변경은 되돌리지 않는다. 재시도 대상을 명시하고 중복 생성을 막는다.
        if not completed:
            raise
        return {
            "ok": False,
            **_summary(guide),
            "completed": completed,
            "captures": captured,
            "failed": step,
            "error": exc.details,
        }
    return {"ok": True, **_summary(guide), "completed": completed, "captures": captured}


def _shortfalls(stats: dict[str, Any]) -> dict[str, float]:
    """스냅샷에 실제로 저장된 수치끼리만 비교한다."""
    unmet = {}
    for attr in ("Str", "Dex", "Int"):
        have, need = stats.get(attr), stats.get(f"Req{attr}")
        if (
            isinstance(have, (float, int))
            and isinstance(need, (float, int))
            and have < need
        ):
            unmet[attr] = need - have
    spirit = stats.get("SpiritUnreserved")
    if isinstance(spirit, (float, int)) and spirit < 0:
        unmet["Spirit"] = -spirit
    return unmet


def _stage_checks(document: dict[str, Any], threshold: int) -> list[dict[str, Any]]:
    results = []
    previous: set[int] | None = None
    for stage in document["stages"]:
        snapshot = document["snapshots"].get(stage.get("snapshotId"))
        entry: dict[str, Any] = {"stageId": stage["stageId"], "passiveDiff": None}
        results.append(entry)
        if not snapshot:
            entry["missingSnapshot"] = True
            previous = None
            continue
        allocated = set(snapshot["tree"]["allocatedIds"])
        if previous is not None:
            removed = len(previous - allocated)
            entry["passiveDiff"] = {
                "added": len(allocated - previous),
                "removed": removed,
                "excessiveRefunds": removed > threshold,
            }
        previous = allocated
        warnings = snapshot["warnings"]
        entry.update(
            warningCount=len(warnings),
            warnings=[line[:240] for line in warnings[:5]],
            unsupportedLineCount=len(snapshot["unsupportedLines"]),
            unmet=_shortfalls(snapshot["stats"]),
        )
    return results


def _audit(args: dict[str, Any]) -> dict[str, Any]:
    client = GuideClient()
    guide = _owned(client, args)
    validation = client.request("POST", f"{_GUIDES}/{guide['guideId']}/validate", {})
    if (
        not all(
            type(validation.get(k)) is bool
            for k in ("valid", "missingTitle", "missingSnapshot")
        )
        or not isinstance(validation.get("brokenLinks"), list)
        or type(validation.get("draftRev")) is not int
    ):
        raise GuideError("Invalid validation response.", code="invalid_response")
    if validation["draftRev"] != guide["draftRev"]:
        raise GuideError(
            "Draft changed during validation. Run the audit again.",
            code="draft_conflict",
        )
    draft = guide["draftDocument"]
    threshold = args.get("refund_threshold", 10)
    broken = validation["brokenLinks"]
    return {
        **_summary(guide),
        "validation": {
            **{
                k: validation[k]
                for k in ("valid", "missingTitle", "missingSnapshot", "draftRev")
            },
            "brokenLinks": broken[:20],
            "brokenLinkCount": len(broken),
        },
        "refundThreshold": threshold,
        "stages": _stage_checks(draft, threshold),
        "missingCredits": not (draft.get("sourceAuthor") and draft.get("sourceUrl")),
        "missingVideo": not draft["videoUrl"],
    }


def tools(context: Context) -> list[Tool]:
    existing = {"guide_id": _GUIDE_ID, "expected_draft_rev": _REVISION}
    return [
        Tool(
            name="list_my_guides",
            description="List your guides including drafts, visibility, draftRev and pending changes.",
            input_schema=schema({}),
            handler=_list_guides,
            read_only=True,
        ),
        Tool(
            name="upsert_guide_draft",
            description=(
                "Create a draft with game and metadata.title, or update your guide_id. "
                "Merge supplied fields and stages by stageId, keeping omitted stages. "
                "A stage's pob_input captures its build after saving. Never publishes. "
                "On partial failure inspect guideId, completed and failed before resuming."
            ),
            input_schema=schema(
                {
                    **existing,
                    "game": {"enum": ["poe1", "poe2"]},
                    "metadata": schema(_FIELDS),
                    "stages": {"type": "array", "items": _STAGE, "maxItems": 20},
                }
            ),
            handler=lambda args: _edit(args, patch=False),
        ),
        Tool(
            name="patch_guide_sections",
            description=(
                "Edit only specified draft fields and zero-based stage indices. "
                "Arrays replace their field. Existing snapshots stay linked. "
                "republish=true publishes the entire saved draft at the current visibility."
            ),
            input_schema=schema(
                {
                    **existing,
                    "fields": schema(_FIELDS),
                    "stages": {"type": "array", "items": _STAGE_PATCH, "maxItems": 20},
                    "republish": {"type": "boolean"},
                },
                ["guide_id"],
            ),
            handler=lambda args: _edit(args, patch=True),
        ),
        Tool(
            name="publish_guide",
            description=(
                "Publish the current draft publicly or via an unlisted link. "
                "Visibility draft withdraws the published guide."
            ),
            input_schema=schema(
                {
                    **existing,
                    "visibility": {"enum": ["public", "unlisted", "draft"]},
                },
                ["guide_id", "visibility"],
            ),
            handler=_publish,
        ),
        Tool(
            name="audit_guide_quality",
            description=(
                "Validate your current draft without publishing. Check links, missing sources and video, "
                "snapshot warnings, attribute and spirit shortfalls, and adjacent passive changes. "
                "Flag more than refund_threshold removed nodes (default 10). Shows the first 20 broken "
                "links and up to 5 warnings per stage."
            ),
            input_schema=schema(
                {
                    "guide_id": _GUIDE_ID,
                    "refund_threshold": {"type": "integer", "minimum": 0},
                },
                ["guide_id"],
            ),
            handler=_audit,
            read_only=True,
        ),
        Tool(
            name="derive_leveling_stage",
            description=(
                "Derive a leveling stage on a separate engine from a named build, code, XML or URL. "
                "Use previous_passives from the preceding stage to check for refunds. "
                "verified concerns the tree and level. Review equipment and skill warnings separately."
            ),
            input_schema=LEVELING_SCHEMA,
            handler=lambda args: derive_leveling_stage(context, args),
            read_only=True,
        ),
        Tool(
            name="resolve_guide_entities",
            description=(
                "Find guide link tokens for items, gems, socketables and passives in the selected game. "
                "Search English, Korean or Japanese names. Review ambiguous matches before using a token."
            ),
            input_schema=ENTITIES_SCHEMA,
            handler=resolve_guide_entities,
            read_only=True,
        ),
    ]
