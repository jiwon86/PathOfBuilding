"""웹 로그인과 독립적인 1회용 기기 연결 코드와 오버레이 위임을 저장한다."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
import hmac
import secrets
import sqlite3
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .auth_store import UserRecord

_PAIR_SECONDS = 600
_AUTH_CODE_SECONDS = 60
_TOKEN_SECONDS = 30 * 24 * 3600
_POLL_SECONDS = 5
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_Connection = Callable[[], AbstractContextManager[sqlite3.Connection]]


class OverlayError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int,
        *,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class OverlayLogin:
    port: int
    client_state: str
    code_challenge: str
    device_name: str
    app_version: str | None


@dataclass(frozen=True)
class OverlayDevice:
    token_id: str
    device_name: str
    session_id: str | None
    created_at: float
    last_used_at: float
    expires_at: float
    user: UserRecord


def _expired_code() -> OverlayError:
    return OverlayError(
        "expired_token", "기기 연결 코드가 만료되었거나 유효하지 않습니다", 400
    )


def _invalid_grant() -> OverlayError:
    return OverlayError(
        "invalid_grant", "로그인 코드가 만료되었거나 유효하지 않습니다", 400
    )


def _invalid_token() -> OverlayError:
    return OverlayError("invalid_token", "기기 연결이 유효하지 않습니다", 401)


_DEVICE_QUERY = """
    SELECT u.*, d.token_id, d.device_name, d.session_id, d.created_at AS paired_at,
           d.last_used_at, d.expires_at
    FROM overlay_devices AS d JOIN users AS u ON u.user_id = d.user_id
    WHERE u.status = 'active' AND d.expires_at > ?
"""


class OverlayStore:
    """AuthStore의 연결·트랜잭션과 사용자 레코드 변환을 공유한다."""

    def __init__(
        self,
        read: _Connection,
        write: _Connection,
        hash_secret: Callable[[str], str],
        user_from_row: Callable[[sqlite3.Row], UserRecord],
    ) -> None:
        self._read = read
        self._write = write
        self._hash = hash_secret
        self._user_from_row = user_from_row

    @staticmethod
    def initialize(db: sqlite3.Connection) -> None:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS overlay_pairings (
                device_code_hash TEXT PRIMARY KEY NOT NULL,
                user_code_hash TEXT UNIQUE NOT NULL,
                device_name TEXT NOT NULL,
                app_version TEXT,
                expires_at REAL NOT NULL,
                next_poll_at REAL NOT NULL DEFAULT 0,
                poll_interval INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'denied')),
                user_id TEXT REFERENCES users(user_id) ON DELETE CASCADE,
                session_id TEXT,
                CHECK ((status = 'approved') = (session_id IS NOT NULL))
            )
            """
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_overlay_pairing_expiry ON overlay_pairings(expires_at)"
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS overlay_auth_codes (
                code_hash TEXT PRIMARY KEY NOT NULL,
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                code_challenge TEXT NOT NULL,
                device_name TEXT NOT NULL,
                app_version TEXT,
                expires_at REAL NOT NULL
            )
            """
        )
        # 기존 기기는 선택한 빌드를 유지한다. 신규 Google 로그인만 미선택을 허용한다.
        migrate = any(
            col["name"] == "session_id" and col["notnull"]
            for col in db.execute("PRAGMA table_info(overlay_devices)")
        )
        if migrate:
            db.execute("ALTER TABLE overlay_devices RENAME TO overlay_devices_old")
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS overlay_devices (
                token_hash TEXT PRIMARY KEY NOT NULL,
                token_id TEXT UNIQUE NOT NULL,
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                device_name TEXT NOT NULL,
                session_id TEXT,
                created_at REAL NOT NULL,
                last_used_at REAL NOT NULL,
                expires_at REAL NOT NULL
            )
            """
        )
        if migrate:
            db.execute(
                """
                INSERT INTO overlay_devices
                    (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at)
                SELECT token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at
                FROM overlay_devices_old
                """
            )
            db.execute("DROP TABLE overlay_devices_old")
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_overlay_device_user ON overlay_devices(user_id, last_used_at DESC)"
        )

    def start(self, device_name: str, app_version: str | None) -> dict[str, Any]:
        device_code = secrets.token_urlsafe(32)
        with self._write() as db:
            now = time.time()
            db.execute("DELETE FROM overlay_pairings WHERE expires_at <= ?", (now,))
            for _ in range(3):
                raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
                user_code = raw[:4] + "-" + raw[4:]
                inserted = db.execute(
                    """
                    INSERT INTO overlay_pairings
                        (device_code_hash, user_code_hash, device_name, app_version, expires_at, poll_interval)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_code_hash) DO NOTHING
                    """,
                    (
                        self._hash(device_code),
                        self._hash(user_code),
                        device_name,
                        app_version,
                        now + _PAIR_SECONDS,
                        _POLL_SECONDS,
                    ),
                )
                if inserted.rowcount:
                    return {
                        "deviceCode": device_code,
                        "userCode": user_code,
                        "expiresIn": _PAIR_SECONDS,
                        "interval": _POLL_SECONDS,
                    }
            raise OverlayError(
                "temporarily_unavailable", "연결 코드 발급에 실패했습니다", 503
            )

    def _pairing(
        self, db: sqlite3.Connection, user_code: str
    ) -> tuple[str, sqlite3.Row]:
        raw = user_code.replace("-", "").replace(" ", "")
        if raw.isascii() and len(raw) == 8:
            code = (raw[:4] + "-" + raw[4:]).upper()
            row = db.execute(
                "SELECT * FROM overlay_pairings WHERE user_code_hash = ? AND expires_at > ?",
                (self._hash(code), time.time()),
            ).fetchone()
            if row is not None:
                return code, row
        raise OverlayError(
            "invalid_user_code", "연결 코드가 만료되었거나 유효하지 않습니다", 404
        )

    def info(self, user_code: str) -> dict[str, Any]:
        with self._read() as db:
            code, row = self._pairing(db, user_code)
            return {
                "userCode": code,
                "deviceName": row["device_name"],
                "appVersion": row["app_version"],
                "status": row["status"],
                "expiresAt": row["expires_at"],
            }

    def decide(self, user_code: str, user_id: str, session_id: str | None) -> None:
        with self._write() as db:
            _, row = self._pairing(db, user_code)
            if row["status"] != "pending":
                raise OverlayError(
                    "already_decided", "이미 처리한 연결 요청입니다", 409
                )
            active = db.execute(
                "SELECT 1 FROM users WHERE user_id = ? AND status = 'active'",
                (user_id,),
            ).fetchone()
            if active is None:
                raise OverlayError(
                    "account_inactive", "활성 계정만 연결할 수 있습니다", 403
                )
            db.execute(
                """
                UPDATE overlay_pairings SET status = ?, user_id = ?, session_id = ?
                WHERE device_code_hash = ?
                """,
                (
                    "approved" if session_id is not None else "denied",
                    user_id,
                    session_id,
                    row["device_code_hash"],
                ),
            )

    def exchange(
        self, device_code: str, validate: Callable[[str, str], None]
    ) -> tuple[str, OverlayDevice] | None:
        if not device_code.isascii():
            raise _expired_code()
        digest = self._hash(device_code)
        with self._write() as db:
            now = time.time()
            row = db.execute(
                "SELECT * FROM overlay_pairings WHERE device_code_hash = ? AND expires_at > ?",
                (digest, now),
            ).fetchone()
            if row is None:
                raise _expired_code()
            if row["status"] == "denied":
                raise OverlayError("access_denied", "기기 연결이 거절되었습니다", 400)
            if row["status"] == "pending":
                early = now < row["next_poll_at"]
                interval = row["poll_interval"] + (_POLL_SECONDS if early else 0)
                db.execute(
                    "UPDATE overlay_pairings SET next_poll_at = ?, poll_interval = ? WHERE device_code_hash = ?",
                    (now + interval, interval, digest),
                )
                if not early:
                    return None

        # 재시도 간격 변경을 커밋한 뒤 오류를 전달한다.
        if row["status"] == "pending":
            raise OverlayError(
                "slow_down", "잠시 후 다시 시도해 주세요", 429, retry_after=interval
            )

        # 빌드 소유권 확인 중 인증 DB의 쓰기 잠금을 잡지 않는다.
        user_id, session_id = row["user_id"], row["session_id"]
        validate(user_id, session_id)
        with self._write() as db:
            now = time.time()
            consumed = db.execute(
                """
                DELETE FROM overlay_pairings
                WHERE device_code_hash = ? AND status = 'approved' AND user_id = ?
                  AND session_id = ? AND expires_at > ?
                """,
                (digest, user_id, session_id, now),
            )
            if not consumed.rowcount:
                raise _expired_code()
            return self._issue_device(db, user_id, row["device_name"], session_id, now)

    def issue_auth_code(self, user_id: str, login: OverlayLogin) -> str | None:
        code = secrets.token_urlsafe(32)
        with self._write() as db:
            now = time.time()
            db.execute("DELETE FROM overlay_auth_codes WHERE expires_at <= ?", (now,))
            issued = db.execute(
                """
                INSERT INTO overlay_auth_codes
                    (code_hash, user_id, code_challenge, device_name, app_version, expires_at)
                SELECT ?, user_id, ?, ?, ?, ? FROM users WHERE user_id = ? AND status = 'active'
                """,
                (
                    self._hash(code),
                    login.code_challenge,
                    login.device_name,
                    login.app_version,
                    now + _AUTH_CODE_SECONDS,
                    user_id,
                ),
            )
            return code if issued.rowcount else None

    def exchange_auth_code(
        self, code: str, challenge: str, select_build: Callable[[str], str | None]
    ) -> tuple[str, OverlayDevice]:
        digest = self._hash(code)
        with self._read() as db:
            row = db.execute(
                "SELECT * FROM overlay_auth_codes WHERE code_hash = ? AND expires_at > ?",
                (digest, time.time()),
            ).fetchone()
        if row is None or not hmac.compare_digest(row["code_challenge"], challenge):
            raise _invalid_grant()
        # 빌드 DB를 조회하는 동안 인증 DB는 잠그지 않는다. 해지·만료·동시 교환은
        # 토큰 발급과 같은 쓰기 트랜잭션에서 조건부 삭제로 다시 확인한다.
        user_id = row["user_id"]
        session_id = select_build(user_id)
        with self._write() as db:
            now = time.time()
            consumed = db.execute(
                """
                DELETE FROM overlay_auth_codes
                WHERE code_hash = ? AND user_id = ? AND code_challenge = ? AND expires_at > ?
                """,
                (digest, user_id, challenge, now),
            )
            if not consumed.rowcount:
                raise _invalid_grant()
            return self._issue_device(db, user_id, row["device_name"], session_id, now)

    def _issue_device(
        self,
        db: sqlite3.Connection,
        user_id: str,
        device_name: str,
        session_id: str | None,
        now: float,
    ) -> tuple[str, OverlayDevice]:
        token = secrets.token_urlsafe(32)
        token_hash = self._hash(token)
        db.execute("DELETE FROM overlay_devices WHERE expires_at <= ?", (now,))
        db.execute(
            """
            INSERT INTO overlay_devices
                (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                token_hash,
                secrets.token_urlsafe(16),
                user_id,
                device_name,
                session_id,
                now,
                now,
                now + _TOKEN_SECONDS,
            ),
        )
        return token, self._lookup(db, token_hash, now)

    def _device(self, row: sqlite3.Row) -> OverlayDevice:
        return OverlayDevice(
            token_id=row["token_id"],
            device_name=row["device_name"],
            session_id=row["session_id"],
            created_at=row["paired_at"],
            last_used_at=row["last_used_at"],
            expires_at=row["expires_at"],
            user=self._user_from_row(row),
        )

    def _lookup(self, db: sqlite3.Connection, digest: str, now: float) -> OverlayDevice:
        row = db.execute(
            _DEVICE_QUERY + " AND d.token_hash = ?", (now, digest)
        ).fetchone()
        if row is None:
            raise _invalid_token()
        return self._device(row)

    def authenticate(self, token: str, *, touch: bool = True) -> OverlayDevice:
        if not token.isascii():
            raise _invalid_token()
        digest = self._hash(token)
        with self._write() if touch else self._read() as db:
            now = time.time()
            if touch:
                db.execute(
                    "UPDATE overlay_devices SET last_used_at = ? WHERE token_hash = ?",
                    (now, digest),
                )
            return self._lookup(db, digest, now)

    def switch(self, token: str, session_id: str) -> OverlayDevice:
        if not token.isascii():
            raise _invalid_token()
        digest = self._hash(token)
        with self._write() as db:
            now = time.time()
            db.execute(
                "UPDATE overlay_devices SET session_id = ?, last_used_at = ? WHERE token_hash = ?",
                (session_id, now, digest),
            )
            return self._lookup(db, digest, now)

    def list_devices(self, user_id: str) -> list[OverlayDevice]:
        with self._read() as db:
            rows = db.execute(
                _DEVICE_QUERY + " AND d.user_id = ? ORDER BY d.last_used_at DESC",
                (time.time(), user_id),
            )
            return [self._device(row) for row in rows]

    @staticmethod
    def revoke_all(db: sqlite3.Connection, user_id: str) -> bool:
        codes = db.execute(
            "DELETE FROM overlay_auth_codes WHERE user_id = ?", (user_id,)
        )
        pairings = db.execute(
            "DELETE FROM overlay_pairings WHERE user_id = ? AND status = 'approved'",
            (user_id,),
        )
        devices = db.execute(
            "DELETE FROM overlay_devices WHERE user_id = ?", (user_id,)
        )
        return bool(codes.rowcount or pairings.rowcount or devices.rowcount)

    def revoke(self, user_id: str, token_id: str | None = None) -> bool:
        with self._write() as db:
            if token_id is None:
                return self.revoke_all(db, user_id)
            return (
                db.execute(
                    "DELETE FROM overlay_devices WHERE user_id = ? AND token_id = ?",
                    (user_id, token_id),
                ).rowcount
                == 1
            )
