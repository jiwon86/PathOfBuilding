"""사용자 프로필 이미지 업로드, WebP 정규화, 서빙·캐시 정책 및 기본 이미지 복원 테스트."""

from __future__ import annotations

import base64
from contextlib import closing
from hashlib import sha256
import io
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urlparse

from PIL import Image
import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.web import create_app
from pob_ai.web.auth_api import GoogleIdentity, GoogleOAuthConfig
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.avatar_image import MAX_AVATAR_UPLOAD_BYTES


def _make_image_bytes(
    fmt: str,
    *,
    size: tuple[int, int] = (400, 200),
    color: tuple[int, int, int, int] = (210, 120, 40, 255),
) -> bytes:
    mode = "RGBA" if fmt in ("PNG", "WEBP") else "RGB"
    fill = color if mode == "RGBA" else color[:3]
    img = Image.new(mode, size, fill)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _login_as(client: TestClient, code: str) -> None:
    start = client.get(
        "/api/auth/google/start", params={"next": "/"}, follow_redirects=False
    )
    assert start.status_code == 302
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    cb = client.get(
        "/api/auth/google/callback",
        params={"state": state, "code": code},
        follow_redirects=False,
    )
    assert cb.status_code == 302


def _make_app(tmp_path: Path, *, public_mode: bool = False):
    avatar_seq = {"n": 1}

    async def fake_exchange(
        code: str, code_verifier: str, redirect_uri: str, expected_nonce: str
    ) -> GoogleIdentity:
        if code == "alice":
            idx = avatar_seq["n"]
            return GoogleIdentity(
                sub="sub-alice",
                email="alice@example.com",
                name="Alice",
                avatar_url=f"https://example.com/alice-{idx}.png",
            )
        return GoogleIdentity(
            sub="sub-bob",
            email="bob@example.com",
            name="Bob",
            avatar_url=None,
        )

    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
        public_mode=public_mode,
        google_oauth=GoogleOAuthConfig(
            client_id="cid",
            client_secret="csec",
            public_origin="https://pobagent.com",
        ),
        google_exchange_fn=fake_exchange,
    )
    return app, avatar_seq


def test_avatar_upload_serve_cache_replace_and_reset_lifecycle(
    tmp_path: Path,
) -> None:
    app, avatar_seq = _make_app(tmp_path, public_mode=True)
    avatars_dir = tmp_path / "sessions" / "avatars"

    with TestClient(app, base_url="https://pobagent.com") as client:
        # 미인증 상태에서는 업로드·초기화 모두 차단되어야 한다
        assert client.post("/api/auth/avatar").status_code == 401
        assert client.delete("/api/auth/avatar").status_code == 401

        _login_as(client, "alice")
        me0 = client.get("/api/auth/me").json()["user"]
        assert me0["avatarUrl"] == "https://example.com/alice-1.png"
        assert me0["customAvatar"] is False
        assert me0["hasGoogleAvatar"] is True

        # 직사각형 PNG 업로드 -> 256x256 WebP 정규화 및 로컬 서빙
        png_bytes = _make_image_bytes("PNG", size=(420, 180))
        up1 = client.post(
            "/api/auth/avatar",
            files={"file": ("portrait.png", png_bytes, "image/png")},
        )
        assert up1.status_code == 200, up1.text
        user1 = up1.json()["user"]
        url1 = user1["avatarUrl"]
        assert re.fullmatch(r"/api/auth/avatars/[a-f0-9]{32}\.webp", url1)
        assert user1["customAvatar"] is True
        assert user1["hasGoogleAvatar"] is True
        file1 = avatars_dir / Path(url1).name
        assert file1.is_file()

        # PublicCacheHeaders 경유 서빙: image/webp, 256x256, immutable, nosniff, ETag/304
        served = client.get(url1)
        assert served.status_code == 200
        assert served.headers["content-type"].startswith("image/webp")
        assert served.headers["x-content-type-options"] == "nosniff"
        assert served.headers["cache-control"] == "public, max-age=31536000, immutable"
        etag = served.headers["etag"]
        assert etag
        with Image.open(io.BytesIO(served.content)) as out_img:
            assert out_img.format == "WEBP"
            assert out_img.size == (256, 256)

        assert client.head(url1).status_code == 200
        not_modified = client.get(url1, headers={"If-None-Match": etag})
        assert not_modified.status_code == 304
        assert (
            not_modified.headers["cache-control"]
            == "public, max-age=31536000, immutable"
        )

        # Google 재로그인 시 커스텀 아바타는 유지되고 google_avatar_url만 최신화되어야 한다
        avatar_seq["n"] = 2
        _login_as(client, "alice")
        me_relogin = client.get("/api/auth/me").json()["user"]
        assert me_relogin["avatarUrl"] == url1
        assert me_relogin["customAvatar"] is True

        # 두 번째 이미지(JPEG) 업로드 시 이전 로컬 파일은 정리되어야 한다
        jpg_bytes = _make_image_bytes("JPEG", size=(300, 500), color=(40, 80, 180, 255))
        up2 = client.post(
            "/api/auth/avatar",
            files={"file": ("photo.jpg", jpg_bytes, "image/jpeg")},
        )
        assert up2.status_code == 200, up2.text
        url2 = up2.json()["user"]["avatarUrl"]
        assert url2 != url1
        assert not file1.exists()
        file2 = avatars_dir / Path(url2).name
        assert file2.is_file()

        # Google 기본 이미지로 복원 시 최신 Google URL로 돌아가고 로컬 파일도 삭제되어야 한다
        reset_res = client.delete("/api/auth/avatar")
        assert reset_res.status_code == 200, reset_res.text
        reset_user = reset_res.json()["user"]
        assert reset_user["avatarUrl"] == "https://example.com/alice-2.png"
        assert reset_user["customAvatar"] is False
        assert not file2.exists()
        assert client.get(url2).status_code == 404


def test_avatar_security_and_validation_checks(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path, public_mode=False)
    store = AuthStore(tmp_path / "sessions")

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        _login_as(client, "alice")
        me = client.get("/api/auth/me").json()["user"]

        # 개인 API 토큰(Bearer)으로는 아바타 변경/초기화가 차단되어야 한다
        raw_pat, _ = store.create_personal_token(me["id"], name="mcp-only")
        pat_up = client.post(
            "/api/auth/avatar",
            headers={"Authorization": f"Bearer {raw_pat}"},
            files={"file": ("a.png", _make_image_bytes("PNG"), "image/png")},
        )
        assert pat_up.status_code == 403
        assert pat_up.json()["code"] == "cookie_auth_required"
        pat_del = client.delete(
            "/api/auth/avatar",
            headers={"Authorization": f"Bearer {raw_pat}"},
        )
        assert pat_del.status_code == 403
        assert pat_del.json()["code"] == "cookie_auth_required"

        # 다른 출처(Origin) 요청 차단
        cross = client.post(
            "/api/auth/avatar",
            headers={"Origin": "https://evil.example"},
            files={"file": ("a.png", _make_image_bytes("PNG"), "image/png")},
        )
        assert cross.status_code == 403
        assert cross.json()["code"] == "cross_origin"

        # SVG 등 허용되지 않은 포맷·손상 데이터 거부 (400)
        svg_res = client.post(
            "/api/auth/avatar",
            files={
                "file": (
                    "xss.svg",
                    b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                    "image/svg+xml",
                )
            },
        )
        assert svg_res.status_code == 400

        garbage_res = client.post(
            "/api/auth/avatar",
            files={"file": ("bad.png", b"not-a-real-image", "image/png")},
        )
        assert garbage_res.status_code == 400

        # 2MB 초과 업로드 차단 (413)
        oversized = b"x" * (MAX_AVATAR_UPLOAD_BYTES + 1024)
        big_res = client.post(
            "/api/auth/avatar",
            files={"file": ("huge.png", oversized, "image/png")},
        )
        assert big_res.status_code == 413
        assert big_res.json()["code"] == "avatar_too_large"

        # 경로 이탈 및 잘못된 파일명 조회 차단 (404)
        assert client.get("/api/auth/avatars/..%2Fusers.sqlite3").status_code == 404
        assert client.get("/api/auth/avatars/nothex.webp").status_code == 404
        assert client.get("/api/auth/avatars/" + ("a" * 32) + ".png").status_code == 404


def test_avatar_delete_user_cleanup_and_legacy_migration(tmp_path: Path) -> None:
    legacy_dir = tmp_path / "legacy_auth"
    legacy_dir.mkdir(parents=True)
    db_path = legacy_dir / "users.sqlite3"
    # custom_avatar / google_avatar_url 컬럼이 없는 구버전 스키마 생성
    with closing(sqlite3.connect(db_path)) as db:
        db.execute(
            """
            CREATE TABLE users (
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
        db.execute(
            """
            INSERT INTO users
                (user_id, google_sub, email, display_name, custom_name, avatar_url, created_at, last_login_at)
            VALUES ('u1', 'sub1', 'u1@example.com', 'OldUser', 0, 'https://example.com/old.png', 100.0, 100.0)
            """
        )
        db.commit()

    store = AuthStore(legacy_dir)
    # 마이그레이션으로 google_avatar_url 백필 후 재로그인 없이도 복원 가능해야 한다
    token = store.create_session("u1", now=200.0)
    loaded = store.get_user_by_token(token, now=201.0)
    assert loaded is not None
    assert loaded.custom_avatar is False
    assert loaded.google_avatar_url == "https://example.com/old.png"

    webp = _make_image_bytes("WEBP", size=(128, 128))
    updated = store.update_avatar("u1", webp)
    assert updated is not None and updated.avatar_url is not None
    avatar_file = legacy_dir / "avatars" / Path(updated.avatar_url).name
    assert avatar_file.is_file()

    # 계정 영구 삭제 시 로컬 아바타 파일도 함께 삭제되어야 한다
    assert store.delete_user("u1") is True
    assert not avatar_file.exists()
