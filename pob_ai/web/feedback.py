"""Validate submitted feedback and store it in the local operator's inbox."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import time
from typing import Any
from uuid import uuid4

from .sqlite_wal import enable_wal


MAX_SHARE_BYTES = 512 * 1024
_KINDS = ("bug", "suggestion")
_STATUSES = ("open", "resolved")
_FIELDS = {"kind", "title", "description", "contact", "context"}
_CONTEXT_TEXT = {
    "sessionId": 128,
    "buildName": 256,
    "className": 128,
    "ascendancy": 128,
    "treeVersion": 64,
    "activeTab": 64,
    "urlPath": 2048,
    "viewport": 64,
    "userAgent": 1024,
}
_CONTEXT_FIELDS = _CONTEXT_TEXT.keys() | {
    "game",
    "lang",
    "level",
    "shareCode",
    "recentErrors",
}


class FeedbackTooLarge(ValueError):
    """The submitted request or attached build exceeds its byte limit."""


def _text(
    value: Any, field: str, minimum: int, maximum: int, *, multiline: bool = False
) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} 값은 문자열이어야 합니다")
    value = value.strip()
    if not minimum <= len(value) <= maximum:
        raise ValueError(f"{field} 길이는 {minimum}~{maximum}자여야 합니다")
    # JSON escapes can introduce lone surrogates even in valid UTF-8 transport.
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field} 값에 잘못된 유니코드 문자가 있습니다") from exc
    allowed = "\r\n\t" if multiline else ""
    if any(
        (ord(ch) < 32 and ch not in allowed) or 127 <= ord(ch) <= 159 for ch in value
    ):
        raise ValueError(f"{field} 값에 허용되지 않는 제어 문자가 있습니다")
    return value


def _context(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or raw.keys() - _CONTEXT_FIELDS:
        raise ValueError("context에는 지원하는 진단 항목만 보낼 수 있습니다")
    context: dict[str, Any] = {}
    for key, limit in _CONTEXT_TEXT.items():
        if raw.get(key) is not None:
            context[key] = _text(raw[key], key, 0, limit)
    if "urlPath" in context:
        path = context["urlPath"]
        if (
            not path.startswith("/")
            or path.startswith("//")
            or "?" in path
            or "#" in path
        ):
            raise ValueError(
                "urlPath에는 쿼리와 해시를 제외한 앱 경로만 보낼 수 있습니다"
            )
    for key, allowed in (("game", ("poe1", "poe2")), ("lang", ("ko", "en"))):
        if raw.get(key) is not None:
            if raw[key] not in allowed:
                raise ValueError(f"{key} 값이 올바르지 않습니다")
            context[key] = raw[key]
    if (level := raw.get("level")) is not None:
        if type(level) is not int or not 1 <= level <= 100:
            raise ValueError("level은 1~100 사이의 정수여야 합니다")
        context["level"] = level
    if (errors := raw.get("recentErrors")) is not None:
        if not isinstance(errors, list) or len(errors) > 10:
            raise ValueError("recentErrors에는 최대 10건의 오류를 보낼 수 있습니다")
        context["recentErrors"] = [
            _text(line, "recentErrors", 1, 1000, multiline=True) for line in errors
        ]
    if (code := raw.get("shareCode")) is not None:
        if not isinstance(code, str):
            raise ValueError("shareCode 값은 문자열이어야 합니다")
        if len(code.encode("utf-8", errors="surrogatepass")) > MAX_SHARE_BYTES:
            raise FeedbackTooLarge(
                "빌드 공유 코드는 최대 512 KiB까지 첨부할 수 있습니다"
            )
        context["shareCode"] = _text(code, "shareCode", 1, MAX_SHARE_BYTES)
    return context


@dataclass(frozen=True)
class Feedback:
    kind: str
    title: str
    description: str
    contact: str | None
    context: dict[str, Any]

    @classmethod
    def from_json(cls, body: Any) -> Feedback:
        if not isinstance(body, dict) or body.keys() - _FIELDS:
            raise ValueError("제보는 지원하는 항목을 담은 JSON 객체여야 합니다")
        if body.get("kind") not in _KINDS:
            raise ValueError("kind는 bug 또는 suggestion이어야 합니다")
        contact = body.get("contact")
        if contact is not None:
            contact = _text(contact, "contact", 0, 120) or None
        return cls(
            body["kind"],
            _text(body.get("title"), "title", 2, 120),
            _text(body.get("description"), "description", 5, 4000, multiline=True),
            contact,
            _context(body.get("context")),
        )


_STATUS_COLUMN = "TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved'))"
_CREATE_TABLE = f"""
    CREATE TABLE feedback (
        id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('bug', 'suggestion')),
        title TEXT NOT NULL, description TEXT NOT NULL, contact TEXT, context TEXT,
        created_at REAL NOT NULL, status {_STATUS_COLUMN}
    )
"""
_BASE_COLUMNS = {
    "id",
    "kind",
    "title",
    "description",
    "contact",
    "context",
    "created_at",
}
_LEGACY_STATUS = "CASE status WHEN 'received' THEN 'open' ELSE status END"


def _current_schema(db: sqlite3.Connection) -> bool:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, 1):
        raise sqlite3.DatabaseError("지원하지 않는 제보함 스키마 버전입니다")
    return version == 1


def _legacy_columns(db: sqlite3.Connection) -> set[str]:
    columns = {row["name"] for row in db.execute("PRAGMA table_info(feedback)")}
    if not columns:
        # An empty snapshot is visible while the first writer creates the inbox.
        if db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise sqlite3.DatabaseError("제보함 테이블이 없습니다")
    elif not _BASE_COLUMNS.issubset(columns):
        raise sqlite3.DatabaseError("제보함에 필수 열이 없습니다")
    return columns


def _migrate(db: sqlite3.Connection) -> None:
    if _current_schema(db):
        return
    columns = _legacy_columns(db)
    if not columns:
        db.execute(_CREATE_TABLE)
    else:
        # SQLite cannot change a column default in place. Preserve all other columns,
        # their original values and rowids while replacing the legacy status column.
        if "status" in columns:
            db.execute("ALTER TABLE feedback RENAME COLUMN status TO legacy_status")
        db.execute(f"ALTER TABLE feedback ADD COLUMN status {_STATUS_COLUMN}")
        if "status" in columns:
            db.execute(
                """UPDATE feedback SET status = legacy_status
                   WHERE legacy_status IS NOT 'received' AND legacy_status IS NOT 'open'"""
            )
            db.execute("ALTER TABLE feedback DROP COLUMN legacy_status")
    db.execute(
        "CREATE INDEX IF NOT EXISTS feedback_created ON feedback(created_at DESC)"
    )
    db.execute("PRAGMA user_version = 1")


def _check_stored_labels(row: sqlite3.Row) -> None:
    if row["kind"] not in _KINDS or row["status"] not in _STATUSES:
        raise sqlite3.DataError("저장된 제보 유형 또는 처리 상태가 올바르지 않습니다")


def _detail(
    db: sqlite3.Connection, report_id: str, status_sql: str
) -> dict[str, Any] | None:
    row = db.execute(
        f"""SELECT id, kind, title, description, contact, context, created_at AS createdAt,
                   {status_sql} AS status FROM feedback WHERE id = ?""",
        (report_id,),
    ).fetchone()
    if row is None:
        return None
    _check_stored_labels(row)
    raw_context = row["context"]
    try:
        context = json.loads(raw_context) if raw_context is not None else None
    except (ValueError, RecursionError) as exc:
        raise sqlite3.DataError("저장된 제보 진단 정보를 읽을 수 없습니다") from exc
    if raw_context is not None and not isinstance(context, dict):
        raise sqlite3.DataError("저장된 제보 진단 정보가 올바르지 않습니다")
    return {**row, "context": context}


class FeedbackStore:
    def __init__(self, directory: Path) -> None:
        self.path = directory.absolute() / "feedback.sqlite3"

    @contextmanager
    def _writer(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self.path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        with (
            closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            enable_wal(db)
            db.execute("BEGIN IMMEDIATE")
            _migrate(db)
            yield db

    def submit(self, report: Feedback) -> dict[str, Any]:
        report_id = uuid4().hex
        created = time.time()
        context = (
            json.dumps(report.context, ensure_ascii=False, separators=(",", ":"))
            if report.context
            else None
        )
        with self._writer() as db:
            db.execute(
                """INSERT INTO feedback (id, kind, title, description, contact, context, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    report_id,
                    report.kind,
                    report.title,
                    report.description,
                    report.contact,
                    context,
                    created,
                ),
            )
        return {
            "id": report_id,
            "kind": report.kind,
            "title": report.title,
            "createdAt": created,
            "hasShareCode": "shareCode" in report.context,
        }

    @contextmanager
    def _reader(self) -> Iterator[tuple[sqlite3.Connection, str] | None]:
        """Keep the same snapshot for schema inspection and the caller's read."""
        if not self.path.exists():
            yield None
            return
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            if _current_schema(db):
                yield db, "status"
            else:
                columns = _legacy_columns(db)
                if not columns:
                    yield None
                else:
                    yield db, _LEGACY_STATUS if "status" in columns else "'open'"

    def recent(
        self, limit: int = 50, *, status: str = "all", kind: str = "all"
    ) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit은 1~100 사이여야 합니다")
        if status != "all" and status not in _STATUSES:
            raise ValueError("status는 all, open 또는 resolved여야 합니다")
        if kind != "all" and kind not in _KINDS:
            raise ValueError("kind는 all, bug 또는 suggestion이어야 합니다")
        with self._reader() as inbox:
            if inbox is None:
                return []
            db, status_sql = inbox
            rows = db.execute(
                f"""SELECT id, kind, title, created_at AS createdAt, {status_sql} AS status,
                           json_extract(context, '$.game') AS game,
                           json_type(context, '$.shareCode') IS NOT NULL AS hasShareCode
                    FROM feedback
                    WHERE (? = 'all' OR {status_sql} = ?) AND (? = 'all' OR kind = ?)
                    ORDER BY created_at DESC, rowid DESC LIMIT ?""",
                (status, status, kind, kind, limit),
            )
            reports = []
            for row in rows:
                _check_stored_labels(row)
                reports.append({**row, "hasShareCode": bool(row["hasShareCode"])})
            return reports

    def get(self, report_id: str) -> dict[str, Any] | None:
        with self._reader() as inbox:
            if inbox is None:
                return None
            db, status_sql = inbox
            return _detail(db, report_id, status_sql)

    def set_status(self, report_id: str, status: str) -> dict[str, Any] | None:
        if status not in _STATUSES:
            raise ValueError("status는 open 또는 resolved여야 합니다")
        if not self.path.exists():
            return None
        with self._writer() as db:
            db.execute(
                "UPDATE feedback SET status = ? WHERE id = ?", (status, report_id)
            )
            return _detail(db, report_id, "status")

    def counts(self) -> dict[str, int]:
        counts = {
            "total": 0,
            "open": 0,
            "resolved": 0,
            "bugsOpen": 0,
            "suggestionsOpen": 0,
        }
        with self._reader() as inbox:
            if inbox is None:
                return counts
            db, status_sql = inbox
            groups = db.execute(
                f"""SELECT kind, {status_sql} AS status, COUNT(*) AS n
                    FROM feedback GROUP BY kind, {status_sql}"""
            )
            for row in groups:
                _check_stored_labels(row)
                counts["total"] += row["n"]
                counts[row["status"]] += row["n"]
                if row["status"] == "open":
                    counts[
                        "bugsOpen" if row["kind"] == "bug" else "suggestionsOpen"
                    ] += row["n"]
        return counts
