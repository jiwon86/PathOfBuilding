"""Google OAuth 사용자 계정, 인증 세션, 1회용 PKCE/state 저장소(SQLite WAL)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import secrets
import sqlite3
from threading import RLock
import time
from typing import Any

from .sqlite_wal import enable_wal

_BUSY_SECONDS = 30
# 로그인 세션 유지 기간(30일) 및 OAuth state 만료(10분)
AUTH_SESSION_LIFETIME_SECONDS = 30 * 24 * 3600
OAUTH_STATE_LIFETIME_SECONDS = 600
_MAX_SESSIONS_PER_USER = 10
_LAST_SEEN_REFRESH_SECONDS = 300
MAX_NICKNAME_LENGTH = 30


def hash_secret(raw: str) -> str:
    """민감 토큰·state를 저장 전 SHA-256 16진 해시로 변환한다."""
    return sha256(raw.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class UserRecord:
    user_id: str
    google_sub: str
    email: str
    display_name: str
    avatar_url: str | None
    created_at: float
    last_login_at: float

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.user_id,
            "email": self.email,
            "name": self.display_name,
            "avatarUrl": self.avatar_url,
        }


@dataclass(frozen=True)
class OAuthStateRecord:
    code_verifier: str
    nonce: str
    next_path: str


class AuthStore:
    """사용자 계정과 인증 세션을 `users.sqlite3`에 영속 저장한다."""

    def __init__(self, directory: Path) -> None:
        self._path = directory / "users.sqlite3"
        self._writer_lock = RLock()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self._path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        with self._connection() as db:
            enable_wal(db)
        with self._write() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY NOT NULL,
                    google_sub TEXT UNIQUE NOT NULL,
                    email TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    custom_name INTEGER NOT NULL DEFAULT 0,
                    avatar_url TEXT,
                    created_at REAL NOT NULL,
                    last_login_at REAL NOT NULL
                )
                """
            )
            user_cols = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
            if "custom_name" not in user_cols:
                db.execute(
                    "ALTER TABLE users ADD COLUMN custom_name INTEGER NOT NULL DEFAULT 0"
                )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    token_hash TEXT PRIMARY KEY NOT NULL,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    last_seen_at REAL NOT NULL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_auth_sessions_user "
                "ON auth_sessions(user_id, last_seen_at DESC)"
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state_hash TEXT PRIMARY KEY NOT NULL,
                    cookie_hash TEXT NOT NULL,
                    code_verifier TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    next_path TEXT NOT NULL,
                    expires_at REAL NOT NULL
                )
                """
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(
            sqlite3.connect(self._path, timeout=_BUSY_SECONDS, isolation_level=None)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute(f"PRAGMA busy_timeout = {_BUSY_SECONDS * 1000}")
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA synchronous = NORMAL")
            yield db

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as db:
            db.execute("PRAGMA query_only = ON")
            yield db

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as db, self._writer_lock, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def create_oauth_state(
        self,
        *,
        code_verifier: str,
        nonce: str,
        next_path: str,
        now: float | None = None,
    ) -> tuple[str, str]:
        """1회용 OAuth state와 브라우저 바인딩 쿠키 토큰을 생성해 저장한다."""
        ts = time.time() if now is None else now
        state = secrets.token_urlsafe(32)
        cookie_token = secrets.token_urlsafe(32)
        with self._write() as db:
            db.execute("DELETE FROM oauth_states WHERE expires_at <= ?", (ts,))
            db.execute(
                """
                INSERT INTO oauth_states
                    (state_hash, cookie_hash, code_verifier, nonce, next_path, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    hash_secret(state),
                    hash_secret(cookie_token),
                    code_verifier,
                    nonce,
                    next_path,
                    ts + OAUTH_STATE_LIFETIME_SECONDS,
                ),
            )
        return state, cookie_token

    def consume_oauth_state(
        self, state: str, cookie_token: str, *, now: float | None = None
    ) -> OAuthStateRecord | None:
        """state와 바인딩 쿠키가 모두 일치하고 유효하면 1회성으로 소비해 반환한다."""
        if not state or not cookie_token:
            return None
        ts = time.time() if now is None else now
        state_hash = hash_secret(state)
        cookie_hash = hash_secret(cookie_token)
        with self._write() as db:
            row = db.execute(
                """
                DELETE FROM oauth_states
                WHERE state_hash = ? AND cookie_hash = ? AND expires_at > ?
                RETURNING code_verifier, nonce, next_path
                """,
                (state_hash, cookie_hash, ts),
            ).fetchone()
            db.execute("DELETE FROM oauth_states WHERE expires_at <= ?", (ts,))
        if row is None:
            return None
        return OAuthStateRecord(
            code_verifier=row["code_verifier"],
            nonce=row["nonce"],
            next_path=row["next_path"],
        )

    def upsert_google_user(
        self,
        *,
        google_sub: str,
        email: str,
        display_name: str,
        avatar_url: str | None = None,
        now: float | None = None,
    ) -> UserRecord:
        """Google sub 식별자 기준으로 사용자를 생성하거나 최신 프로필로 갱신한다."""
        ts = time.time() if now is None else now
        clean_name = display_name.strip()[:80] or email.split("@", 1)[0][:80] or "Exile"
        clean_email = email.strip()[:254]
        clean_avatar = avatar_url.strip()[:512] if avatar_url else None
        with self._write() as db:
            existing = db.execute(
                "SELECT * FROM users WHERE google_sub = ?", (google_sub,)
            ).fetchone()
            if existing is None:
                user_id = secrets.token_urlsafe(16)
                db.execute(
                    """
                    INSERT INTO users
                        (user_id, google_sub, email, display_name, avatar_url, created_at, last_login_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        google_sub,
                        clean_email,
                        clean_name,
                        clean_avatar,
                        ts,
                        ts,
                    ),
                )
                return UserRecord(
                    user_id=user_id,
                    google_sub=google_sub,
                    email=clean_email,
                    display_name=clean_name,
                    avatar_url=clean_avatar,
                    created_at=ts,
                    last_login_at=ts,
                )
            kept_name = (
                existing["display_name"] if existing["custom_name"] else clean_name
            )
            db.execute(
                """
                UPDATE users
                SET email = ?, display_name = ?, avatar_url = ?, last_login_at = ?
                WHERE user_id = ?
                """,
                (clean_email, kept_name, clean_avatar, ts, existing["user_id"]),
            )
            return UserRecord(
                user_id=existing["user_id"],
                google_sub=google_sub,
                email=clean_email,
                display_name=kept_name,
                avatar_url=clean_avatar,
                created_at=existing["created_at"],
                last_login_at=ts,
            )

    def update_display_name(self, user_id: str, raw_name: str) -> UserRecord | None:
        """사용자 닉네임을 검증·저장하고 이후 Google 재로그인 시 덮어쓰지 않도록 고정한다."""
        if not isinstance(raw_name, str):
            raise ValueError("닉네임은 문자열이어야 합니다")
        cleaned = " ".join(raw_name.split()).strip()
        if not cleaned:
            raise ValueError("닉네임을 입력해 주세요")
        if len(cleaned) > MAX_NICKNAME_LENGTH:
            raise ValueError(
                f"닉네임은 최대 {MAX_NICKNAME_LENGTH}자까지 입력할 수 있습니다"
            )
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            raise ValueError("닉네임에 제어 문자를 사용할 수 없습니다")
        with self._write() as db:
            updated = db.execute(
                """
                UPDATE users
                SET display_name = ?, custom_name = 1
                WHERE user_id = ?
                RETURNING user_id, google_sub, email, display_name, avatar_url, created_at, last_login_at
                """,
                (cleaned, user_id),
            ).fetchone()
        if updated is None:
            return None
        return UserRecord(
            user_id=updated["user_id"],
            google_sub=updated["google_sub"],
            email=updated["email"],
            display_name=updated["display_name"],
            avatar_url=updated["avatar_url"],
            created_at=updated["created_at"],
            last_login_at=updated["last_login_at"],
        )

    def create_session(self, user_id: str, *, now: float | None = None) -> str:
        """새 로그인 세션 토큰을 발급하고 해시만 저장한다."""
        ts = time.time() if now is None else now
        token = secrets.token_urlsafe(32)
        token_hash = hash_secret(token)
        with self._write() as db:
            db.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (ts,))
            db.execute(
                """
                INSERT INTO auth_sessions (token_hash, user_id, created_at, expires_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (token_hash, user_id, ts, ts + AUTH_SESSION_LIFETIME_SECONDS, ts),
            )
            # 계정당 오래된 기기 세션을 정리해 테이블 비대화를 막는다.
            db.execute(
                """
                DELETE FROM auth_sessions
                WHERE user_id = ? AND token_hash IN (
                    SELECT token_hash FROM auth_sessions
                    WHERE user_id = ?
                    ORDER BY last_seen_at DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (user_id, user_id, _MAX_SESSIONS_PER_USER),
            )
        return token

    def get_user_by_token(
        self, token: str | None, *, now: float | None = None
    ) -> UserRecord | None:
        """유효한 로그인 쿠키 토큰에 연결된 사용자 정보를 반환한다."""
        if not token:
            return None
        ts = time.time() if now is None else now
        token_hash = hash_secret(token)
        with self._read() as db:
            row = db.execute(
                """
                SELECT u.user_id, u.google_sub, u.email, u.display_name, u.avatar_url,
                       u.created_at, u.last_login_at, s.expires_at, s.last_seen_at
                FROM auth_sessions AS s
                JOIN users AS u ON u.user_id = s.user_id
                WHERE s.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= ts:
            self.delete_session(token)
            return None
        if ts - float(row["last_seen_at"]) >= _LAST_SEEN_REFRESH_SECONDS:
            with self._write() as db:
                db.execute(
                    "UPDATE auth_sessions SET last_seen_at = ? WHERE token_hash = ?",
                    (ts, token_hash),
                )
        return UserRecord(
            user_id=row["user_id"],
            google_sub=row["google_sub"],
            email=row["email"],
            display_name=row["display_name"],
            avatar_url=row["avatar_url"],
            created_at=row["created_at"],
            last_login_at=row["last_login_at"],
        )

    def delete_session(self, token: str | None) -> bool:
        if not token:
            return False
        token_hash = hash_secret(token)
        with self._write() as db:
            return (
                db.execute(
                    "DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,)
                ).rowcount
                == 1
            )
