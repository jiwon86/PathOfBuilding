"""Submission-only HTTP interface for the local feedback inbox."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .feedback import Feedback, FeedbackStore, FeedbackTooLarge
from .feedback_webhook import FeedbackWebhook
from .http_policy import ClientLimits


_MAX_BODY = 640 * 1024
_LOG = logging.getLogger(__name__)


async def _read_report(request: Request) -> Feedback:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise ValueError("제보는 application/json으로 보내야 합니다")
    if (length := request.headers.get("content-length")) is not None:
        if not length.isascii() or not length.isdecimal():
            raise ValueError("요청 본문 길이가 올바르지 않습니다")
        if int(length) > _MAX_BODY:
            raise FeedbackTooLarge("제보 본문은 최대 640 KiB까지 보낼 수 있습니다")
    received = bytearray()
    async for chunk in request.stream():
        if len(received) + len(chunk) > _MAX_BODY:
            raise FeedbackTooLarge("제보 본문은 최대 640 KiB까지 보낼 수 있습니다")
        received.extend(chunk)
    try:
        body = json.loads(received.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("올바른 UTF-8 JSON 본문이 필요합니다") from None
    return await asyncio.to_thread(Feedback.from_json, body)


def feedback_route(store: FeedbackStore, limits: ClientLimits) -> Route:
    webhook = FeedbackWebhook.from_environment()

    async def submit(request: Request) -> JSONResponse:
        # Provide an API response for GET instead of falling through to the SPA.
        if request.method != "POST":
            return JSONResponse(
                {
                    "code": "method_not_allowed",
                    "error": "POST로 제보를 접수할 수 있습니다",
                },
                status_code=405,
                headers={"Allow": "POST"},
            )
        try:
            report = await _read_report(request)
        except FeedbackTooLarge as exc:
            return JSONResponse(
                {"code": "feedback_too_large", "error": str(exc)}, status_code=413
            )
        except ValueError as exc:
            return JSONResponse(
                {"code": "invalid_feedback", "error": str(exc)}, status_code=400
            )
        except ClientDisconnect:
            return JSONResponse(
                {"code": "invalid_feedback", "error": "제보 전송이 끊겼습니다"},
                status_code=400,
            )
        if limited := limits.check(request, "feedback"):
            return limited
        try:
            receipt = await asyncio.to_thread(store.submit, report)
        except (OSError, sqlite3.Error):
            _LOG.exception("Could not save the submitted feedback")
            return JSONResponse(
                {
                    "code": "feedback_store_unavailable",
                    "error": "제보 저장소를 사용할 수 없습니다",
                },
                status_code=503,
            )
        request.state.usage_event = ("feedback", report.context.get("game"))
        if webhook is not None:
            webhook.notify(
                receipt_id=receipt["id"],
                kind=report.kind,
                title=report.title,
                game=report.context.get("game"),
            )
        return JSONResponse(
            receipt, status_code=201, headers={"Cache-Control": "no-store"}
        )

    return Route("/api/feedback", submit, methods=["POST", "GET"])
