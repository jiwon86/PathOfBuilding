"""Google OAuth 사용자 계정, 인증 세션, 1회용 PKCE/state 저장소(SQLite WAL)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import RLock
import time
from typing import Any

from .overlay_store import OverlayLogin, OverlayStore
from .sqlite_wal import enable_wal

_BUSY_SECONDS = 30
# 로그인 세션 유지 기간(30일) 및 OAuth state 만료(10분)
AUTH_SESSION_LIFETIME_SECONDS = 30 * 24 * 3600
OAUTH_STATE_LIFETIME_SECONDS = 600
_MAX_SESSIONS_PER_USER = 10
_LAST_SEEN_REFRESH_SECONDS = 300
MAX_NICKNAME_LENGTH = 30
MAX_SUSPEND_REASON_LENGTH = 300
MAX_ADMIN_NOTE_LENGTH = 500
# 개인 API 토큰(PAT) 정책 상수 — 쿠키 로그인으로만 발급·폐기하고, 가이드 작성 경로로 스코프를 한정한다.
PAT_PREFIX = "pob_pat_"
PAT_DISPLAY_PREFIX_LEN = len(PAT_PREFIX) + 6
PAT_SCOPES_DEFAULT: tuple[str, ...] = ("guides:write",)
MAX_ACTIVE_PATS_PER_USER = 5
_MAX_STORED_UNREVOKED_PATS_PER_USER = 20
MAX_PAT_NAME_LENGTH = 40
MAX_PAT_EXPIRES_DAYS = 365
_VALID_USER_STATUSES = ("active", "suspended")
# 기본 최고 관리자 계정 목록 (이메일 대소문자 구분 없이 자동 부여 · 해제/정지/삭제 불가)
DEFAULT_ADMIN_EMAILS: frozenset[str] = frozenset({"parkjack185@gmail.com"})
AVATAR_URL_PREFIX = "/api/auth/avatars/"
_AVATAR_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_UNSET: Any = object()


def _extract_local_avatar_id(avatar_url: str | None) -> str | None:
    """저장소 내 로컬 아바타 URL(`/api/auth/avatars/<32hex>.webp`)에서 식별자만 추출한다."""
    if not isinstance(avatar_url, str) or not avatar_url.startswith(AVATAR_URL_PREFIX):
        return None
    tail = avatar_url[len(AVATAR_URL_PREFIX) :]
    if not tail.endswith(".webp"):
        return None
    avatar_id = tail[:-5]
    return avatar_id if _AVATAR_ID_RE.fullmatch(avatar_id) else None


def is_default_admin_email(email: str | None) -> bool:
    """기본 최고 관리자 이메일 여부를 대소문자·앞뒤 공백을 무시하고 판별한다."""
    if not isinstance(email, str):
        return False
    return email.strip().lower() in DEFAULT_ADMIN_EMAILS


def hash_secret(raw: str) -> str:
    """민감 토큰·state를 저장 전 SHA-256 16진 해시로 변환한다."""
    return sha256(raw.encode("ascii")).hexdigest()


def _normalize_nickname(raw_name: Any) -> str:
    """닉네임 문자열을 정규화하고 길이·제어문자 규칙을 검증한다."""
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
    return cleaned


def _normalize_admin_text(
    raw: Any,
    *,
    field_label: str,
    max_len: int,
    allow_newlines: bool = False,
) -> str | None:
    """정지 사유·관리자 메모 등 선택적 관리 문자열을 검증·정규화한다."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"{field_label}은(는) 문자열 또는 null이어야 합니다")
    cleaned = raw.strip() if allow_newlines else " ".join(raw.split()).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        raise ValueError(f"{field_label}은(는) 최대 {max_len}자까지 입력할 수 있습니다")
    for ch in cleaned:
        code = ord(ch)
        if allow_newlines and ch in ("\n", "\r", "\t"):
            continue
        if code < 32 or code == 127:
            raise ValueError(f"{field_label}에 제어 문자를 사용할 수 없습니다")
    return cleaned


@dataclass(frozen=True)
class UserRecord:
    user_id: str
    google_sub: str
    email: str
    display_name: str
    avatar_url: str | None
    created_at: float
    last_login_at: float
    custom_name: bool = False
    custom_avatar: bool = False
    google_avatar_url: str | None = None
    status: str = "active"
    suspended_reason: str | None = None
    suspended_at: float | None = None
    admin_note: str | None = None
    is_admin: bool = False

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.user_id,
            "email": self.email,
            "name": self.display_name,
            "avatarUrl": self.avatar_url,
            "customAvatar": self.custom_avatar,
            "hasGoogleAvatar": bool(self.google_avatar_url),
            "isAdmin": self.is_admin,
        }


def _user_record_from_row(row: sqlite3.Row) -> UserRecord:
    keys = set(row.keys())
    return UserRecord(
        user_id=row["user_id"],
        google_sub=row["google_sub"],
        email=row["email"],
        display_name=row["display_name"],
        avatar_url=row["avatar_url"],
        created_at=float(row["created_at"]),
        last_login_at=float(row["last_login_at"]),
        custom_name=bool(row["custom_name"]),
        custom_avatar=bool(row["custom_avatar"]) if "custom_avatar" in keys else False,
        google_avatar_url=(
            row["google_avatar_url"] if "google_avatar_url" in keys else None
        ),
        status=row["status"] or "active",
        suspended_reason=row["suspended_reason"],
        suspended_at=(
            float(row["suspended_at"]) if row["suspended_at"] is not None else None
        ),
        admin_note=row["admin_note"],
        is_admin=bool(row["is_admin"]),
    )


class PersonalTokenLimitExceeded(RuntimeError):
    """계정당 활성 개인 API 토큰 수 상한을 초과했다(HTTP 409)."""


def _normalize_pat_name(raw_name: Any) -> str:
    """개인 API 토큰 이름을 검증·정규화한다(trim 후 1..40자, 제어문자 금지)."""
    if not isinstance(raw_name, str):
        raise ValueError("토큰 이름은 문자열이어야 합니다")
    cleaned = " ".join(raw_name.split()).strip()
    if not cleaned:
        raise ValueError("토큰 이름을 입력해 주세요")
    if len(cleaned) > MAX_PAT_NAME_LENGTH:
        raise ValueError(
            f"토큰 이름은 최대 {MAX_PAT_NAME_LENGTH}자까지 입력할 수 있습니다"
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValueError("토큰 이름에 제어 문자를 사용할 수 없습니다")
    return cleaned


def _parse_pat_expires_days(raw_days: Any) -> int | None:
    """만료 일수(null 또는 1..365 정수)를 검증한다."""
    if raw_days is None:
        return None
    if type(raw_days) is not int or not 1 <= raw_days <= MAX_PAT_EXPIRES_DAYS:
        raise ValueError(
            f"만료 기간(expiresInDays)은 1~{MAX_PAT_EXPIRES_DAYS}일 정수 또는 null이어야 합니다"
        )
    return raw_days


@dataclass(frozen=True)
class PersonalAccessTokenRecord:
    """계정 소유 개인 API 토큰 메타데이터(평문·해시는 포함하지 않는다)."""

    token_id: str
    user_id: str
    name: str
    prefix: str
    scopes: tuple[str, ...]
    created_at: float
    last_used_at: float | None = None
    expires_at: float | None = None

    def public_dict(self) -> dict[str, Any]:
        return {
            "tokenId": self.token_id,
            "name": self.name,
            "prefix": self.prefix,
            "scopes": list(self.scopes),
            "createdAt": int(round(self.created_at * 1000)),
            "lastUsedAt": (
                int(round(self.last_used_at * 1000))
                if self.last_used_at is not None
                else None
            ),
            "expiresAt": (
                int(round(self.expires_at * 1000))
                if self.expires_at is not None
                else None
            ),
        }


@dataclass(frozen=True)
class VerifiedPersonalToken:
    """검증 통과한 개인 API 토큰과 소유 계정."""

    user: UserRecord
    token: PersonalAccessTokenRecord


def _pat_record_from_row(row: sqlite3.Row) -> PersonalAccessTokenRecord:
    raw_scopes = str(row["scopes"] or "")
    scopes = tuple(s.strip() for s in raw_scopes.split(",") if s.strip())
    return PersonalAccessTokenRecord(
        token_id=str(row["token_id"]),
        user_id=str(row["user_id"]),
        name=str(row["name"]),
        prefix=str(row["token_prefix"]),
        scopes=scopes or PAT_SCOPES_DEFAULT,
        created_at=float(row["created_at"]),
        last_used_at=(
            float(row["last_used_at"]) if row["last_used_at"] is not None else None
        ),
        expires_at=float(row["expires_at"]) if row["expires_at"] is not None else None,
    )


@dataclass(frozen=True)
class OAuthStateRecord:
    code_verifier: str
    nonce: str
    next_path: str
    overlay: OverlayLogin | None = None


class AuthStore:
    """사용자 계정과 인증 세션을 `users.sqlite3`에 영속 저장한다."""

    def __init__(self, directory: Path) -> None:
        self._path = directory / "users.sqlite3"
        self._avatars_dir = directory / "avatars"
        self._writer_lock = RLock()
        self.overlay = OverlayStore(
            self._read, self._write, hash_secret, _user_record_from_row
        )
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
                    custom_avatar INTEGER NOT NULL DEFAULT 0,
                    google_avatar_url TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    suspended_reason TEXT,
                    suspended_at REAL,
                    admin_note TEXT,
                    is_admin INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    last_login_at REAL NOT NULL
                )
                """
            )
            user_cols = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
            for col_name, col_def in (
                ("custom_name", "INTEGER NOT NULL DEFAULT 0"),
                ("custom_avatar", "INTEGER NOT NULL DEFAULT 0"),
                ("google_avatar_url", "TEXT"),
                ("status", "TEXT NOT NULL DEFAULT 'active'"),
                ("suspended_reason", "TEXT"),
                ("suspended_at", "REAL"),
                ("admin_note", "TEXT"),
                ("is_admin", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_name not in user_cols:
                    db.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")
            # 기존 사용자의 Google 기본 아바타 URL을 안전하게 백필한다.
            db.execute(
                """
                UPDATE users
                SET google_avatar_url = avatar_url
                WHERE google_avatar_url IS NULL
                  AND custom_avatar = 0
                  AND avatar_url IS NOT NULL
                  AND avatar_url NOT LIKE '/api/auth/avatars/%'
                """
            )
            # 기존에 가입해 둔 기본 최고 관리자 계정도 마이그레이션 시 즉시 권한을 부여한다.
            for admin_email in DEFAULT_ADMIN_EMAILS:
                db.execute(
                    "UPDATE users SET is_admin = 1 WHERE lower(trim(email)) = ? AND is_admin = 0",
                    (admin_email,),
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
            state_cols = {
                row["name"] for row in db.execute("PRAGMA table_info(oauth_states)")
            }
            for col_name, col_def in (
                ("overlay_port", "INTEGER"),
                ("overlay_client_state", "TEXT"),
                ("overlay_code_challenge", "TEXT"),
                ("overlay_device_name", "TEXT"),
                ("overlay_app_version", "TEXT"),
                ("desktop_web", "INTEGER NOT NULL DEFAULT 0"),
                ("passive_access", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_name not in state_cols:
                    db.execute(
                        f"ALTER TABLE oauth_states ADD COLUMN {col_name} {col_def}"
                    )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS personal_access_tokens (
                    token_id TEXT PRIMARY KEY NOT NULL,
                    token_hash TEXT UNIQUE NOT NULL,
                    token_prefix TEXT NOT NULL,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    scopes TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    last_used_at REAL,
                    expires_at REAL,
                    revoked_at REAL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_pat_user_active "
                "ON personal_access_tokens(user_id, revoked_at, created_at DESC)"
            )
            self.overlay.initialize(db)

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
        overlay: OverlayLogin | None = None,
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
                    (state_hash, cookie_hash, code_verifier, nonce, next_path, expires_at,
                     overlay_port, overlay_client_state, overlay_code_challenge,
                     overlay_device_name, overlay_app_version, desktop_web, passive_access)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    hash_secret(state),
                    hash_secret(cookie_token),
                    code_verifier,
                    nonce,
                    next_path,
                    ts + OAUTH_STATE_LIFETIME_SECONDS,
                    overlay.port if overlay else None,
                    overlay.client_state if overlay else None,
                    overlay.code_challenge if overlay else None,
                    overlay.device_name if overlay else None,
                    overlay.app_version if overlay else None,
                    overlay.desktop_web if overlay else False,
                    overlay.passive_access if overlay else False,
                ),
            )
        return state, cookie_token

    def consume_oauth_state(
        self, state: str, cookie_token: str, *, now: float | None = None
    ) -> OAuthStateRecord | None:
        """state와 바인딩 쿠키가 모두 일치하고 유효하면 1회성으로 소비해 반환한다."""
        if (
            not state
            or not cookie_token
            or not state.isascii()
            or not cookie_token.isascii()
        ):
            return None
        ts = time.time() if now is None else now
        state_hash = hash_secret(state)
        cookie_hash = hash_secret(cookie_token)
        with self._write() as db:
            row = db.execute(
                """
                DELETE FROM oauth_states
                WHERE state_hash = ? AND cookie_hash = ? AND expires_at > ?
                RETURNING code_verifier, nonce, next_path, overlay_port, overlay_client_state,
                          overlay_code_challenge, overlay_device_name, overlay_app_version, desktop_web, passive_access
                """,
                (state_hash, cookie_hash, ts),
            ).fetchone()
            db.execute("DELETE FROM oauth_states WHERE expires_at <= ?", (ts,))
        if row is None:
            return None
        overlay = None
        if row["overlay_port"] is not None:
            overlay = OverlayLogin(
                port=row["overlay_port"],
                client_state=row["overlay_client_state"],
                code_challenge=row["overlay_code_challenge"],
                device_name=row["overlay_device_name"],
                app_version=row["overlay_app_version"],
                desktop_web=bool(row["desktop_web"]),
                passive_access=bool(row["passive_access"]),
            )
        return OAuthStateRecord(
            code_verifier=row["code_verifier"],
            nonce=row["nonce"],
            next_path=row["next_path"],
            overlay=overlay,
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
        owner_flag = 1 if is_default_admin_email(clean_email) else 0
        with self._write() as db:
            existing = db.execute(
                "SELECT * FROM users WHERE google_sub = ?", (google_sub,)
            ).fetchone()
            if existing is None:
                user_id = secrets.token_urlsafe(16)
                row = db.execute(
                    """
                    INSERT INTO users
                        (user_id, google_sub, email, display_name, avatar_url, custom_avatar,
                         google_avatar_url, is_admin, created_at, last_login_at)
                    VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                    RETURNING user_id, google_sub, email, display_name, custom_name, avatar_url,
                              custom_avatar, google_avatar_url, status, suspended_reason,
                              suspended_at, admin_note, is_admin, created_at, last_login_at
                    """,
                    (
                        user_id,
                        google_sub,
                        clean_email,
                        clean_name,
                        clean_avatar,
                        clean_avatar,
                        owner_flag,
                        ts,
                        ts,
                    ),
                ).fetchone()
                return _user_record_from_row(row)
            kept_name = (
                existing["display_name"] if existing["custom_name"] else clean_name
            )
            kept_avatar = (
                existing["avatar_url"] if existing["custom_avatar"] else clean_avatar
            )
            updated = db.execute(
                """
                UPDATE users
                SET email = ?, display_name = ?, avatar_url = ?, google_avatar_url = ?,
                    last_login_at = ?,
                    is_admin = CASE WHEN is_admin = 1 OR ? = 1 THEN 1 ELSE 0 END
                WHERE user_id = ?
                RETURNING user_id, google_sub, email, display_name, custom_name, avatar_url,
                          custom_avatar, google_avatar_url, status, suspended_reason,
                          suspended_at, admin_note, is_admin, created_at, last_login_at
                """,
                (
                    clean_email,
                    kept_name,
                    kept_avatar,
                    clean_avatar,
                    ts,
                    owner_flag,
                    existing["user_id"],
                ),
            ).fetchone()
            return _user_record_from_row(updated)

    def update_display_name(self, user_id: str, raw_name: str) -> UserRecord | None:
        """사용자 닉네임을 검증·저장하고 이후 Google 재로그인 시 덮어쓰지 않도록 고정한다."""
        cleaned = _normalize_nickname(raw_name)
        with self._write() as db:
            updated = db.execute(
                """
                UPDATE users
                SET display_name = ?, custom_name = 1
                WHERE user_id = ?
                RETURNING user_id, google_sub, email, display_name, custom_name, avatar_url,
                          custom_avatar, google_avatar_url, status, suspended_reason,
                          suspended_at, admin_note, is_admin, created_at, last_login_at
                """,
                (cleaned, user_id),
            ).fetchone()
        if updated is None:
            return None
        return _user_record_from_row(updated)

    def _remove_local_avatar_file(self, avatar_url: str | None) -> None:
        """더 이상 참조되지 않는 로컬 아바타 WebP 파일을 안전하게 정리한다."""
        avatar_id = _extract_local_avatar_id(avatar_url)
        if avatar_id is None:
            return
        try:
            (self._avatars_dir / f"{avatar_id}.webp").unlink()
        except FileNotFoundError:
            pass

    def update_avatar(self, user_id: str, webp_bytes: bytes) -> UserRecord | None:
        """정규화된 WebP 아바타를 디스크에 원자적으로 저장하고 사용자 프로필에 연결한다."""
        avatar_id = secrets.token_hex(16)
        new_url = f"{AVATAR_URL_PREFIX}{avatar_id}.webp"
        self._avatars_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = self._avatars_dir / f"{avatar_id}.webp"
        tmp_target = self._avatars_dir / f".{avatar_id}.{secrets.token_hex(4)}.tmp"
        tmp_target.write_bytes(webp_bytes)
        os.replace(tmp_target, target)

        old_url: str | None = None
        try:
            with self._write() as db:
                prev = db.execute(
                    "SELECT avatar_url FROM users WHERE user_id = ?", (user_id,)
                ).fetchone()
                if prev is None:
                    try:
                        target.unlink()
                    except FileNotFoundError:
                        pass
                    return None
                old_url = prev["avatar_url"]
                updated = db.execute(
                    """
                    UPDATE users
                    SET avatar_url = ?, custom_avatar = 1
                    WHERE user_id = ?
                    RETURNING user_id, google_sub, email, display_name, custom_name, avatar_url,
                              custom_avatar, google_avatar_url, status, suspended_reason,
                              suspended_at, admin_note, is_admin, created_at, last_login_at
                    """,
                    (new_url, user_id),
                ).fetchone()
        except BaseException:
            try:
                target.unlink()
            except FileNotFoundError:
                pass
            raise

        if updated is None:
            try:
                target.unlink()
            except FileNotFoundError:
                pass
            return None
        if old_url and old_url != new_url:
            self._remove_local_avatar_file(old_url)
        return _user_record_from_row(updated)

    def reset_avatar(self, user_id: str) -> UserRecord | None:
        """커스텀 프로필 이미지를 해제하고 백업된 Google 기본 아바타 URL로 복원한다."""
        with self._write() as db:
            prev = db.execute(
                "SELECT avatar_url FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if prev is None:
                return None
            old_url = prev["avatar_url"]
            updated = db.execute(
                """
                UPDATE users
                SET avatar_url = google_avatar_url, custom_avatar = 0
                WHERE user_id = ?
                RETURNING user_id, google_sub, email, display_name, custom_name, avatar_url,
                          custom_avatar, google_avatar_url, status, suspended_reason,
                          suspended_at, admin_note, is_admin, created_at, last_login_at
                """,
                (user_id,),
            ).fetchone()
        if updated is None:
            return None
        self._remove_local_avatar_file(old_url)
        return _user_record_from_row(updated)

    def read_avatar_bytes(self, avatar_id: str) -> bytes | None:
        """32자리 16진 아바타 ID에 해당하는 로컬 WebP 바이트를 반환한다."""
        if not _AVATAR_ID_RE.fullmatch(avatar_id):
            return None
        path = self._avatars_dir / f"{avatar_id}.webp"
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def create_session(self, user_id: str, *, now: float | None = None) -> str:
        """새 로그인 세션 토큰을 발급하고 해시만 저장한다."""
        ts = time.time() if now is None else now
        with self._write() as db:
            return self._create_session(db, user_id, ts)

    def redeem_desktop_ticket(self, ticket: str) -> str | None:
        with self._write() as db:
            now = time.time()
            user_id = self.overlay.consume_web_ticket(db, ticket, now)
            if user_id is None:
                return None
            return self._create_session(db, user_id, now)

    @staticmethod
    def _create_session(db: sqlite3.Connection, user_id: str, ts: float) -> str:
        token = secrets.token_urlsafe(32)
        token_hash = hash_secret(token)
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
                SELECT u.user_id, u.google_sub, u.email, u.display_name, u.custom_name,
                       u.avatar_url, u.custom_avatar, u.google_avatar_url, u.status,
                       u.suspended_reason, u.suspended_at, u.admin_note,
                       u.is_admin, u.created_at, u.last_login_at, s.expires_at, s.last_seen_at
                FROM auth_sessions AS s
                JOIN users AS u ON u.user_id = s.user_id
                WHERE s.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= ts or row["status"] != "active":
            if row["expires_at"] <= ts:
                self.delete_session(token)
            return None
        if ts - float(row["last_seen_at"]) >= _LAST_SEEN_REFRESH_SECONDS:
            with self._write() as db:
                db.execute(
                    "UPDATE auth_sessions SET last_seen_at = ? WHERE token_hash = ?",
                    (ts, token_hash),
                )
        return _user_record_from_row(row)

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

    @staticmethod
    def _admin_user_dict(row: sqlite3.Row) -> dict[str, Any]:
        """운영자 UI용 사용자 요약 딕셔너리를 조립한다 (민감 식별자 google_sub/토큰 해시 제외)."""
        return {
            "userId": row["user_id"],
            "email": row["email"],
            "displayName": row["display_name"],
            "customName": bool(row["custom_name"]),
            "avatarUrl": row["avatar_url"],
            "status": row["status"] or "active",
            "suspendedReason": row["suspended_reason"],
            "suspendedAt": (
                float(row["suspended_at"]) if row["suspended_at"] is not None else None
            ),
            "adminNote": row["admin_note"],
            "isAdmin": bool(row["is_admin"]),
            "isDefaultAdmin": is_default_admin_email(row["email"]),
            "createdAt": float(row["created_at"]),
            "lastLoginAt": float(row["last_login_at"]),
            "activeSessions": int(row["active_sessions"] or 0),
            "lastSeenAt": (
                float(row["last_seen_at"]) if row["last_seen_at"] is not None else None
            ),
        }

    def summary(self, *, now: float | None = None) -> dict[str, int]:
        """전체 가입자, 상태별 수, 활성 로그인 세션 및 최근 가입/로그인 통계를 집계한다."""
        ts = time.time() if now is None else now
        cutoff_24h = ts - 24 * 3600
        cutoff_7d = ts - 7 * 24 * 3600
        with self._read() as db:
            row = db.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END), 0) AS active,
                    COALESCE(SUM(CASE WHEN status = 'suspended' THEN 1 ELSE 0 END), 0) AS suspended,
                    COALESCE(SUM(CASE WHEN is_admin = 1 THEN 1 ELSE 0 END), 0) AS admins,
                    COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS new24h,
                    COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS new7d,
                    COALESCE(SUM(CASE WHEN last_login_at >= ? THEN 1 ELSE 0 END), 0) AS active_login24h
                FROM users
                """,
                (cutoff_24h, cutoff_7d, cutoff_24h),
            ).fetchone()
            sessions_row = db.execute(
                "SELECT COUNT(*) AS cnt FROM auth_sessions WHERE expires_at > ?",
                (ts,),
            ).fetchone()
        return {
            "total": int(row["total"]),
            "active": int(row["active"]),
            "suspended": int(row["suspended"]),
            "admins": int(row["admins"]),
            "activeSessions": int(sessions_row["cnt"]),
            "new24h": int(row["new24h"]),
            "new7d": int(row["new7d"]),
            "activeLogin24h": int(row["active_login24h"]),
        }

    def list_users(
        self,
        *,
        query: str = "",
        status: str = "all",
        sort: str = "last_login",
        limit: int = 50,
        offset: int = 0,
        now: float | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """검색어·상태 필터·정렬·페이지네이션 조건으로 사용자 목록과 전체 건수를 반환한다."""
        if status not in ("all", *_VALID_USER_STATUSES):
            raise ValueError("status는 all, active, suspended 중 하나여야 합니다")
        order_clauses = {
            "last_login": "u.last_login_at DESC, u.created_at DESC",
            "created": "u.created_at DESC, u.user_id DESC",
            "name": "lower(u.display_name) ASC, u.last_login_at DESC",
        }
        order_sql = order_clauses.get(sort)
        if order_sql is None:
            raise ValueError("sort는 last_login, created, name 중 하나여야 합니다")
        clamped_limit = max(1, min(200, int(limit)))
        clamped_offset = max(0, int(offset))
        ts = time.time() if now is None else now

        where_parts: list[str] = []
        where_params: list[Any] = []
        if status != "all":
            where_parts.append("u.status = ?")
            where_params.append(status)
        q_clean = query.strip().lower()
        if q_clean:
            escaped = (
                q_clean.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            like = f"%{escaped}%"
            where_parts.append(
                "(lower(u.email) LIKE ? ESCAPE '\\' "
                "OR lower(u.display_name) LIKE ? ESCAPE '\\' "
                "OR lower(u.user_id) LIKE ? ESCAPE '\\')"
            )
            where_params.extend([like, like, like])
        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

        with self._read() as db:
            total = int(
                db.execute(
                    f"SELECT COUNT(*) FROM users AS u {where_sql}",
                    where_params,
                ).fetchone()[0]
            )
            rows = db.execute(
                f"""
                SELECT u.user_id, u.email, u.display_name, u.custom_name, u.avatar_url,
                       u.status, u.suspended_reason, u.suspended_at, u.admin_note,
                       u.is_admin, u.created_at, u.last_login_at,
                       COALESCE(s.active_sessions, 0) AS active_sessions,
                       s.last_seen_at AS last_seen_at
                FROM users AS u
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS active_sessions, MAX(last_seen_at) AS last_seen_at
                    FROM auth_sessions
                    WHERE expires_at > ?
                    GROUP BY user_id
                ) AS s ON s.user_id = u.user_id
                {where_sql}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                (ts, *where_params, clamped_limit, clamped_offset),
            ).fetchall()
        return [self._admin_user_dict(row) for row in rows], total

    def get_user(
        self, user_id: str, *, now: float | None = None
    ) -> dict[str, Any] | None:
        """단일 사용자의 상세 프로필과 활성 로그인 세션 메타목록을 반환한다."""
        ts = time.time() if now is None else now
        with self._read() as db:
            row = db.execute(
                """
                SELECT u.user_id, u.email, u.display_name, u.custom_name, u.avatar_url,
                       u.status, u.suspended_reason, u.suspended_at, u.admin_note,
                       u.is_admin, u.created_at, u.last_login_at,
                       COALESCE(s.active_sessions, 0) AS active_sessions,
                       s.last_seen_at AS last_seen_at
                FROM users AS u
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS active_sessions, MAX(last_seen_at) AS last_seen_at
                    FROM auth_sessions
                    WHERE expires_at > ?
                    GROUP BY user_id
                ) AS s ON s.user_id = u.user_id
                WHERE u.user_id = ?
                """,
                (ts, user_id),
            ).fetchone()
            if row is None:
                return None
            session_rows = db.execute(
                """
                SELECT created_at, last_seen_at, expires_at
                FROM auth_sessions
                WHERE user_id = ? AND expires_at > ?
                ORDER BY last_seen_at DESC
                LIMIT 20
                """,
                (user_id, ts),
            ).fetchall()
        detail = self._admin_user_dict(row)
        detail["sessions"] = [
            {
                "createdAt": float(s["created_at"]),
                "lastSeenAt": float(s["last_seen_at"]),
                "expiresAt": float(s["expires_at"]),
            }
            for s in session_rows
        ]
        return detail

    def admin_update_user(
        self,
        user_id: str,
        *,
        display_name: Any = _UNSET,
        status: Any = _UNSET,
        suspended_reason: Any = _UNSET,
        admin_note: Any = _UNSET,
        is_admin: Any = _UNSET,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """관리자가 사용자 닉네임·계정 상태·정지 사유·운영 메모·관리자 권한을 갱신한다."""
        ts = time.time() if now is None else now
        with self._write() as db:
            existing = db.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if existing is None:
                return None

            is_owner = is_default_admin_email(existing["email"])

            new_name = existing["display_name"]
            new_custom_name = int(existing["custom_name"])
            if display_name is not _UNSET:
                new_name = _normalize_nickname(display_name)
                new_custom_name = 1

            new_status = existing["status"] or "active"
            if status is not _UNSET:
                if status not in _VALID_USER_STATUSES:
                    raise ValueError("status는 active 또는 suspended여야 합니다")
                if is_owner and status == "suspended":
                    raise ValueError("기본 최고 관리자 계정은 정지할 수 없습니다")
                new_status = status

            new_reason = existing["suspended_reason"]
            new_suspended_at = existing["suspended_at"]
            if suspended_reason is not _UNSET:
                new_reason = _normalize_admin_text(
                    suspended_reason,
                    field_label="정지 사유",
                    max_len=MAX_SUSPEND_REASON_LENGTH,
                    allow_newlines=False,
                )

            if new_status == "suspended":
                if new_suspended_at is None or existing["status"] != "suspended":
                    new_suspended_at = ts
            else:
                new_suspended_at = None
                new_reason = None

            new_note = existing["admin_note"]
            if admin_note is not _UNSET:
                new_note = _normalize_admin_text(
                    admin_note,
                    field_label="관리자 메모",
                    max_len=MAX_ADMIN_NOTE_LENGTH,
                    allow_newlines=True,
                )

            new_is_admin = 1 if existing["is_admin"] else 0
            if is_admin is not _UNSET:
                if not isinstance(is_admin, bool):
                    raise ValueError("isAdmin은 불리언(true/false)이어야 합니다")
                if is_owner and not is_admin:
                    raise ValueError(
                        "기본 최고 관리자 계정의 관리자 권한은 해제할 수 없습니다"
                    )
                new_is_admin = 1 if is_admin else 0

            db.execute(
                """
                UPDATE users
                SET display_name = ?, custom_name = ?, status = ?,
                    suspended_reason = ?, suspended_at = ?, admin_note = ?,
                    is_admin = ?
                WHERE user_id = ?
                """,
                (
                    new_name,
                    new_custom_name,
                    new_status,
                    new_reason,
                    new_suspended_at,
                    new_note,
                    new_is_admin,
                    user_id,
                ),
            )
            if new_status == "suspended":
                # 정지된 계정은 기존 모든 기기의 로그인 쿠키를 즉시 무효화한다.
                db.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
                self.overlay.revoke_all(db, user_id)

        return self.get_user(user_id, now=ts)

    def revoke_user_sessions(self, user_id: str) -> tuple[bool, int]:
        """특정 사용자의 모든 로그인 세션을 즉시 무효화해 강제 로그아웃시킨다."""
        with self._write() as db:
            exists = db.execute(
                "SELECT 1 FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if exists is None:
                return False, 0
            self.overlay.revoke_pending_web(db, user_id)
            deleted = db.execute(
                "DELETE FROM auth_sessions WHERE user_id = ?", (user_id,)
            ).rowcount
            return True, int(deleted)

    def delete_user(self, user_id: str) -> bool:
        """사용자 계정과 연결된 모든 인증 세션 및 로컬 아바타 파일을 영구 삭제한다."""
        with self._write() as db:
            row = db.execute(
                "SELECT email, avatar_url FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if row is None:
                return False
            if is_default_admin_email(row["email"]):
                raise ValueError("기본 최고 관리자 계정은 삭제할 수 없습니다")
            old_avatar_url = row["avatar_url"]
            deleted = (
                db.execute("DELETE FROM users WHERE user_id = ?", (user_id,)).rowcount
                == 1
            )
        if deleted:
            self._remove_local_avatar_file(old_avatar_url)
        return deleted

    # -- 개인 API 토큰(Personal Access Token) ---------------------------------

    def create_personal_token(
        self,
        user_id: str,
        *,
        name: Any,
        expires_in_days: Any = None,
        scopes: tuple[str, ...] = PAT_SCOPES_DEFAULT,
        now: float | None = None,
    ) -> tuple[str, PersonalAccessTokenRecord]:
        """계정용 개인 API 토큰을 발급하고 평문(1회)과 메타데이터를 반환한다."""
        cleaned_name = _normalize_pat_name(name)
        days = _parse_pat_expires_days(expires_in_days)
        ts = time.time() if now is None else now
        expires_at = (ts + days * 86400) if days is not None else None
        cleaned_scopes = tuple(s for s in scopes if s) or PAT_SCOPES_DEFAULT
        scope_str = ",".join(cleaned_scopes)
        raw_token = PAT_PREFIX + secrets.token_urlsafe(32)
        prefix = raw_token[:PAT_DISPLAY_PREFIX_LEN]
        token_id = secrets.token_urlsafe(12)
        token_hash = hash_secret(raw_token)

        with self._write() as db:
            user_row = db.execute(
                "SELECT status FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if user_row is None:
                raise KeyError(f"사용자를 찾을 수 없습니다: {user_id}")
            if (user_row["status"] or "active") != "active":
                raise PermissionError("account_suspended")
            active_count = int(
                db.execute(
                    """
                    SELECT COUNT(*) FROM personal_access_tokens
                    WHERE user_id = ?
                      AND revoked_at IS NULL
                      AND (expires_at IS NULL OR expires_at > ?)
                    """,
                    (user_id, ts),
                ).fetchone()[0]
            )
            if active_count >= MAX_ACTIVE_PATS_PER_USER:
                raise PersonalTokenLimitExceeded(
                    f"활성 API 토큰은 계정당 최대 {MAX_ACTIVE_PATS_PER_USER}개까지 발급할 수 있습니다"
                )
            # 만료된 구 토큰이 누적되어 DB가 비대해지지 않도록 상한 초과 시 가장 오래된 만료 행만 정리한다.
            unrevoked = int(
                db.execute(
                    "SELECT COUNT(*) FROM personal_access_tokens"
                    " WHERE user_id = ? AND revoked_at IS NULL",
                    (user_id,),
                ).fetchone()[0]
            )
            if unrevoked >= _MAX_STORED_UNREVOKED_PATS_PER_USER:
                excess = unrevoked - _MAX_STORED_UNREVOKED_PATS_PER_USER + 1
                db.execute(
                    """
                    UPDATE personal_access_tokens
                    SET revoked_at = ?
                    WHERE token_id IN (
                        SELECT token_id FROM personal_access_tokens
                        WHERE user_id = ? AND revoked_at IS NULL
                          AND expires_at IS NOT NULL AND expires_at <= ?
                        ORDER BY expires_at ASC
                        LIMIT ?
                    )
                    """,
                    (ts, user_id, ts, excess),
                )
            db.execute(
                """
                INSERT INTO personal_access_tokens
                    (token_id, token_hash, token_prefix, user_id, name, scopes,
                     created_at, last_used_at, expires_at, revoked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL)
                """,
                (
                    token_id,
                    token_hash,
                    prefix,
                    user_id,
                    cleaned_name,
                    scope_str,
                    ts,
                    expires_at,
                ),
            )
        return raw_token, PersonalAccessTokenRecord(
            token_id=token_id,
            user_id=user_id,
            name=cleaned_name,
            prefix=prefix,
            scopes=cleaned_scopes,
            created_at=ts,
            last_used_at=None,
            expires_at=expires_at,
        )

    def list_personal_tokens(self, user_id: str) -> list[PersonalAccessTokenRecord]:
        """계정의 미폐기 개인 API 토큰 목록을 최신 발급순으로 반환한다(만료 토큰 포함)."""
        with self._read() as db:
            rows = db.execute(
                """
                SELECT token_id, user_id, name, token_prefix, scopes,
                       created_at, last_used_at, expires_at
                FROM personal_access_tokens
                WHERE user_id = ? AND revoked_at IS NULL
                ORDER BY created_at DESC, token_id
                """,
                (user_id,),
            ).fetchall()
        return [_pat_record_from_row(row) for row in rows]

    def revoke_personal_token(
        self, user_id: str, token_id: str, *, now: float | None = None
    ) -> bool:
        """계정 소유의 미폐기 개인 API 토큰을 즉시 무효화한다."""
        ts = time.time() if now is None else now
        with self._write() as db:
            updated = db.execute(
                """
                UPDATE personal_access_tokens
                SET revoked_at = ?
                WHERE token_id = ? AND user_id = ? AND revoked_at IS NULL
                """,
                (ts, token_id, user_id),
            ).rowcount
        return updated == 1

    def verify_personal_token(
        self, raw_token: str, *, now: float | None = None
    ) -> VerifiedPersonalToken | None:
        """Bearer 평문 토큰의 해시·만료·폐기 여부를 검증하고 소유 계정을 반환한다."""
        if (
            not isinstance(raw_token, str)
            or not raw_token.startswith(PAT_PREFIX)
            or not (len(PAT_PREFIX) + 16 <= len(raw_token) <= 128)
            or not raw_token.isascii()
        ):
            return None
        ts = time.time() if now is None else now
        token_hash = hash_secret(raw_token)
        with self._read() as db:
            row = db.execute(
                """
                SELECT
                    t.token_id, t.user_id, t.name, t.token_prefix, t.scopes,
                    t.created_at AS pat_created_at, t.last_used_at, t.expires_at,
                    u.google_sub, u.email, u.display_name, u.avatar_url,
                    u.custom_avatar, u.google_avatar_url,
                    u.created_at, u.last_login_at, u.custom_name,
                    u.status, u.suspended_reason, u.suspended_at,
                    u.admin_note, u.is_admin
                FROM personal_access_tokens t
                JOIN users u ON u.user_id = t.user_id
                WHERE t.token_hash = ?
                  AND t.revoked_at IS NULL
                  AND (t.expires_at IS NULL OR t.expires_at > ?)
                """,
                (token_hash, ts),
            ).fetchone()
        if row is None:
            return None
        user = _user_record_from_row(row)
        last_used = (
            float(row["last_used_at"]) if row["last_used_at"] is not None else None
        )
        token_rec = PersonalAccessTokenRecord(
            token_id=str(row["token_id"]),
            user_id=user.user_id,
            name=str(row["name"]),
            prefix=str(row["token_prefix"]),
            scopes=tuple(
                s.strip() for s in str(row["scopes"] or "").split(",") if s.strip()
            )
            or PAT_SCOPES_DEFAULT,
            created_at=float(row["pat_created_at"]),
            last_used_at=last_used,
            expires_at=(
                float(row["expires_at"]) if row["expires_at"] is not None else None
            ),
        )
        # 활성 계정 요청에서만 최근 사용 시각을 주기적으로 갱신해 쓰기 락 경합을 줄인다.
        if user.status == "active" and (
            last_used is None or ts - last_used >= _LAST_SEEN_REFRESH_SECONDS
        ):
            with self._write() as db:
                db.execute(
                    """
                    UPDATE personal_access_tokens
                    SET last_used_at = ?
                    WHERE token_id = ? AND revoked_at IS NULL
                    """,
                    (ts, token_rec.token_id),
                )
        return VerifiedPersonalToken(user=user, token=token_rec)
