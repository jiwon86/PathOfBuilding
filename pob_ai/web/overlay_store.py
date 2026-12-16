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
_CONSENT_SECONDS = 180
_WEB_TICKET_SECONDS = 30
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
    desktop_web: bool = False
    passive_access: bool = False


@dataclass(frozen=True)
class OverlayDevice:
    token_id: str
    device_name: str
    session_id: str | None
    created_at: float
    last_used_at: float
    expires_at: float
    user: UserRecord
    passive_access: bool = False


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
           d.last_used_at, d.expires_at, d.passive_access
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
        if not any(
            col["name"] == "desktop_web"
            for col in db.execute("PRAGMA table_info(overlay_auth_codes)")
        ):
            # 배포 직전에 발급된 코드에 웹 로그인 권한을 부여하지 않는다.
            db.execute(
                "ALTER TABLE overlay_auth_codes ADD COLUMN desktop_web INTEGER NOT NULL DEFAULT 0"
            )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS desktop_consents (
                confirmation_hash TEXT PRIMARY KEY NOT NULL,
                cookie_hash TEXT NOT NULL,
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                port INTEGER NOT NULL,
                client_state TEXT NOT NULL,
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
        # 배포 전 승인한 기기와 아직 교환되지 않은 코드는 비교 권한만 유지한다.
        for table in (
            "overlay_pairings",
            "desktop_consents",
            "overlay_auth_codes",
            "overlay_devices",
        ):
            columns = {col["name"] for col in db.execute(f"PRAGMA table_info({table})")}
            if "passive_access" not in columns:
                db.execute(
                    f"ALTER TABLE {table} ADD COLUMN passive_access INTEGER NOT NULL DEFAULT 0"
                )
            if table == "desktop_consents" and "desktop_web" not in columns:
                # 기존 확인 요청은 전부 데스크톱 웹 로그인이었다.
                db.execute(
                    "ALTER TABLE desktop_consents ADD COLUMN desktop_web INTEGER NOT NULL DEFAULT 1"
                )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS desktop_web_tickets (
                ticket_hash TEXT PRIMARY KEY NOT NULL,
                token_id TEXT NOT NULL UNIQUE REFERENCES overlay_devices(token_id) ON DELETE CASCADE,
                expires_at REAL NOT NULL
            )
            """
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

    def decide(
        self,
        user_code: str,
        user_id: str,
        session_id: str | None,
        *,
        passive_access: bool = False,
    ) -> None:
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
                UPDATE overlay_pairings SET status = ?, user_id = ?, session_id = ?, passive_access = ?
                WHERE device_code_hash = ?
                """,
                (
                    "approved" if session_id is not None else "denied",
                    user_id,
                    session_id,
                    passive_access,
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
            return self._issue_device(
                db,
                user_id,
                row["device_name"],
                session_id,
                now,
                passive_access=bool(row["passive_access"]),
            )

    def begin_consent(
        self, user_id: str, login: OverlayLogin, cookie: str
    ) -> str | None:
        if not (login.desktop_web or login.passive_access):
            raise _invalid_grant()
        confirmation = secrets.token_urlsafe(32)
        with self._write() as db:
            now = time.time()
            db.execute("DELETE FROM desktop_consents WHERE expires_at <= ?", (now,))
            issued = db.execute(
                """
                INSERT INTO desktop_consents
                    (confirmation_hash, cookie_hash, user_id, port, client_state, code_challenge,
                     device_name, app_version, expires_at, desktop_web, passive_access)
                SELECT ?, ?, user_id, ?, ?, ?, ?, ?, ?, ?, ? FROM users WHERE user_id = ? AND status = 'active'
                """,
                (
                    self._hash(confirmation),
                    self._hash(cookie),
                    login.port,
                    login.client_state,
                    login.code_challenge,
                    login.device_name,
                    login.app_version,
                    now + _CONSENT_SECONDS,
                    login.desktop_web,
                    login.passive_access,
                    user_id,
                ),
            )
            return confirmation if issued.rowcount else None

    def decide_consent(
        self, confirmation: str, cookie: str, *, approve: bool
    ) -> tuple[OverlayLogin, str | None] | None:
        with self._write() as db:
            row = db.execute(
                """
                DELETE FROM desktop_consents
                WHERE confirmation_hash = ? AND cookie_hash = ? AND expires_at > ?
                RETURNING *
                """,
                (self._hash(confirmation), self._hash(cookie), time.time()),
            ).fetchone()
            if row is None:
                return None
            login = OverlayLogin(
                port=row["port"],
                client_state=row["client_state"],
                code_challenge=row["code_challenge"],
                device_name=row["device_name"],
                app_version=row["app_version"],
                desktop_web=bool(row["desktop_web"]),
                passive_access=bool(row["passive_access"]),
            )
            code = self._insert_code(db, row["user_id"], login) if approve else None
            return login, code

    def issue_auth_code(self, user_id: str, login: OverlayLogin) -> str | None:
        if login.desktop_web or login.passive_access:
            raise _invalid_grant()
        with self._write() as db:
            return self._insert_code(db, user_id, login)

    def _insert_code(
        self, db: sqlite3.Connection, user_id: str, login: OverlayLogin
    ) -> str | None:
        code = secrets.token_urlsafe(32)
        now = time.time()
        db.execute("DELETE FROM overlay_auth_codes WHERE expires_at <= ?", (now,))
        issued = db.execute(
            """
            INSERT INTO overlay_auth_codes
                (code_hash, user_id, code_challenge, device_name, app_version, expires_at, desktop_web, passive_access)
            SELECT ?, user_id, ?, ?, ?, ?, ?, ? FROM users WHERE user_id = ? AND status = 'active'
            """,
            (
                self._hash(code),
                login.code_challenge,
                login.device_name,
                login.app_version,
                now + _AUTH_CODE_SECONDS,
                login.desktop_web,
                login.passive_access,
                user_id,
            ),
        )
        return code if issued.rowcount else None

    def exchange_auth_code(
        self, code: str, challenge: str, select_build: Callable[[str], str | None]
    ) -> tuple[str, OverlayDevice]:
        token, device, _ = self._exchange_code(
            code, challenge, select_build, desktop_web=False
        )
        return token, device

    def exchange_desktop_code(
        self, code: str, challenge: str, select_build: Callable[[str], str | None]
    ) -> tuple[str, OverlayDevice, str]:
        token, device, ticket = self._exchange_code(
            code, challenge, select_build, desktop_web=True
        )
        assert ticket is not None
        return token, device, ticket

    def _exchange_code(
        self,
        code: str,
        challenge: str,
        select_build: Callable[[str], str | None],
        *,
        desktop_web: bool,
    ) -> tuple[str, OverlayDevice, str | None]:
        digest = self._hash(code)
        with self._read() as db:
            row = db.execute(
                "SELECT * FROM overlay_auth_codes WHERE code_hash = ? AND desktop_web = ? AND expires_at > ?",
                (digest, desktop_web, time.time()),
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
                WHERE code_hash = ? AND user_id = ? AND code_challenge = ? AND desktop_web = ? AND expires_at > ?
                """,
                (digest, user_id, challenge, desktop_web, now),
            )
            if not consumed.rowcount:
                raise _invalid_grant()
            token, device = self._issue_device(
                db,
                user_id,
                row["device_name"],
                session_id,
                now,
                passive_access=bool(row["passive_access"]),
            )
            ticket = None
            if desktop_web:
                ticket = secrets.token_urlsafe(32)
                db.execute(
                    "DELETE FROM desktop_web_tickets WHERE expires_at <= ?", (now,)
                )
                db.execute(
                    "INSERT INTO desktop_web_tickets (ticket_hash, token_id, expires_at) VALUES (?, ?, ?)",
                    (self._hash(ticket), device.token_id, now + _WEB_TICKET_SECONDS),
                )
            return token, device, ticket

    def consume_web_ticket(
        self, db: sqlite3.Connection, ticket: str, now: float
    ) -> str | None:
        """웹 세션 발급과 같은 트랜잭션에서 유효한 기기의 티켓을 소진한다."""
        row = db.execute(
            """
            DELETE FROM desktop_web_tickets WHERE ticket_hash = ? AND expires_at > ?
            RETURNING token_id
            """,
            (self._hash(ticket), now),
        ).fetchone()
        if row is None:
            return None
        device = db.execute(
            _DEVICE_QUERY + " AND d.token_id = ?", (now, row["token_id"])
        ).fetchone()
        return device["user_id"] if device else None

    @staticmethod
    def revoke_pending_web(db: sqlite3.Connection, user_id: str) -> None:
        db.execute("DELETE FROM desktop_consents WHERE user_id = ?", (user_id,))
        db.execute(
            "DELETE FROM overlay_auth_codes WHERE user_id = ? AND desktop_web = 1",
            (user_id,),
        )
        db.execute(
            "DELETE FROM desktop_web_tickets WHERE token_id IN (SELECT token_id FROM overlay_devices WHERE user_id = ?)",
            (user_id,),
        )

    def _issue_device(
        self,
        db: sqlite3.Connection,
        user_id: str,
        device_name: str,
        session_id: str | None,
        now: float,
        *,
        passive_access: bool,
    ) -> tuple[str, OverlayDevice]:
        token = secrets.token_urlsafe(32)
        token_hash = self._hash(token)
        db.execute("DELETE FROM overlay_devices WHERE expires_at <= ?", (now,))
        db.execute(
            """
            INSERT INTO overlay_devices
                (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at, passive_access)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                passive_access,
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
            passive_access=bool(row["passive_access"]),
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

    def device_activity_stats(self, now: float | None = None) -> dict[str, int]:
        """만료되지 않은 활성 계정의 데스크톱 연결 기기 총수 및 24시간·7일 활성 기기 수를 반환한다."""
        stamp = time.time() if now is None else now
        with self._read() as db:
            row = db.execute(
                """
                SELECT COUNT(*) AS total,
                       COUNT(*) FILTER (WHERE d.last_used_at >= ?) AS active24h,
                       COUNT(*) FILTER (WHERE d.last_used_at >= ?) AS active7d
                FROM overlay_devices AS d
                JOIN users AS u ON u.user_id = d.user_id
                WHERE u.status = 'active' AND d.expires_at > ?
                """,
                (stamp - 24 * 3600, stamp - 7 * 24 * 3600, stamp),
            ).fetchone()
        if row is None:
            return {
                "pairedDevicesTotal": 0,
                "pairedDevicesActive24h": 0,
                "pairedDevicesActive7d": 0,
            }
        return {
            "pairedDevicesTotal": int(row["total"] or 0),
            "pairedDevicesActive24h": int(row["active24h"] or 0),
            "pairedDevicesActive7d": int(row["active7d"] or 0),
        }

    @staticmethod
    def revoke_all(db: sqlite3.Connection, user_id: str) -> bool:
        consents = db.execute(
            "DELETE FROM desktop_consents WHERE user_id = ?", (user_id,)
        )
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
        return bool(
            consents.rowcount or codes.rowcount or pairings.rowcount or devices.rowcount
        )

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
