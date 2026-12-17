"""Windows 데스크톱 자동 업데이트 매니페스트(/desktop/latest.json) 및 설치 파일 서빙 검증."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.desktop_releases import (
    DESKTOP_BINARY_CACHE_CONTROL,
    DESKTOP_LATEST_CACHE_CONTROL,
    validate_latest_manifest,
)


@pytest.fixture(autouse=True)
def _isolate_desktop_releases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POB_DESKTOP_RELEASES_DIR", raising=False)


def test_validate_latest_manifest_accepts_valid_and_rejects_malformed() -> None:
    valid = validate_latest_manifest(
        {
            "version": "0.1.1",
            "notes": "버그 수정 및 자동 업데이트 지원",
            "pub_date": "2026-12-16T00:00:00Z",
            "platforms": {
                "windows-x86_64": {
                    "url": "https://pobagent.com/desktop/releases/POB-AGENT_0.1.1_x64-setup.exe",
                    "signature": "dW50cnVzdGVkIGNvbW1lbnQ6IHNpZ25hdHVyZQ==",
                }
            },
        }
    )
    assert valid is not None
    assert valid["version"] == "0.1.1"
    assert "windows-x86_64" in valid["platforms"]

    # 잘못된 버전, HTTP(비로컬) URL, 짧은 서명, 빈 플랫폼은 거부한다.
    assert validate_latest_manifest({"version": "bad", "platforms": {}}) is None
    assert (
        validate_latest_manifest(
            {
                "version": "0.1.1",
                "platforms": {
                    "windows-x86_64": {
                        "url": "http://evil.example/a.exe",
                        "signature": "dW50cnVzdGVkIGNvbW1lbnQ6IHNpZ25hdHVyZQ==",
                    }
                },
            }
        )
        is None
    )
    assert (
        validate_latest_manifest(
            {
                "version": "0.1.1",
                "platforms": {
                    "windows-x86_64": {
                        "url": "https://pobagent.com/desktop/releases/a.exe",
                        "signature": "short",
                    }
                },
            }
        )
        is None
    )


def test_desktop_release_routes_serve_manifest_binary_and_block_traversal(
    tmp_path: Path,
) -> None:
    app = create_app(session_store_dir=tmp_path)
    release_dir = tmp_path / "desktop_releases"
    release_dir.mkdir(parents=True, exist_ok=True)
    # 비밀 파일은 릴리즈 디렉터리 밖에 두어 경로 이탈 방어 검증에 사용한다.
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")

    with TestClient(app) as client:
        # 릴리즈가 아직 없으면 404 + no-store
        missing = client.get("/desktop/latest.json")
        assert missing.status_code == 404
        assert missing.headers["cache-control"] == "no-store"

        # 실제 매니페스트 및 서명된 NSIS 설치기 배치
        installer_bytes = b"MZ-FAKE-NSIS-INSTALLER-PAYLOAD"
        sig_text = "dW50cnVzdGVkIGNvbW1lbnQ6IGZha2Utc2lnbmF0dXJlCg=="
        (release_dir / "POB-AGENT_0.1.1_x64-setup.exe").write_bytes(installer_bytes)
        (release_dir / "POB-AGENT_0.1.1_x64-setup.exe.sig").write_text(
            sig_text, encoding="utf-8"
        )
        (release_dir / "latest.json").write_text(
            json.dumps(
                {
                    "version": "0.1.1",
                    "notes": "자동 업데이트 릴리즈 테스트",
                    "pub_date": "2026-12-16T00:00:00Z",
                    "platforms": {
                        "windows-x86_64": {
                            "url": "https://pobagent.com/desktop/releases/POB-AGENT_0.1.1_x64-setup.exe",
                            "signature": sig_text,
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        res_latest = client.get(
            "/desktop/latest.json",
            headers={"User-Agent": "POB-AGENT-Desktop/0.1.0 (Overlay)"},
        )
        assert res_latest.status_code == 200
        assert res_latest.headers["cache-control"] == DESKTOP_LATEST_CACHE_CONTROL
        body = res_latest.json()
        assert body["version"] == "0.1.1"
        assert body["platforms"]["windows-x86_64"]["signature"] == sig_text

        res_bin = client.get("/desktop/releases/POB-AGENT_0.1.1_x64-setup.exe")
        assert res_bin.status_code == 200
        assert res_bin.content == installer_bytes
        assert res_bin.headers["cache-control"] == DESKTOP_BINARY_CACHE_CONTROL
        assert 'filename="POB-AGENT_0.1.1_x64-setup.exe"' in res_bin.headers.get(
            "content-disposition", ""
        )

        # 경로 이탈·허용되지 않은 확장자는 모두 404 차단
        assert client.get("/desktop/releases/..%2Fsecret.txt").status_code == 404
        assert client.get("/desktop/releases/latest.json").status_code == 404
        assert client.get("/desktop/releases/not-found.exe").status_code == 404


_INSTALLER = "POB-AGENT_0.1.1_x64-setup.exe"
_ARTIFACT_PATH = f"/desktop/releases/{_INSTALLER}"
_UNAVAILABLE = {
    "available": False,
    "version": None,
    "pubDate": None,
    "notes": None,
    "notesByLang": None,
    "filename": None,
    "sizeBytes": None,
    "sha256": None,
    "downloadUrl": None,
}


def _write_release(folder: Path, url: str, *, platform: str = "windows-x86_64") -> None:
    (folder / "latest.json").write_text(
        json.dumps(
            {
                "version": "0.1.1",
                "pub_date": "2026-12-16T00:00:00Z",
                "notes": "시세 검색 개선",
                "platforms": {platform: {"url": url, "signature": "a" * 32}},
            }
        ),
        encoding="utf-8",
    )


def test_only_successful_desktop_manifest_get_counts_as_heartbeat(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "desktop_releases"
    folder.mkdir()
    latest = "/desktop/latest.json"
    native = {"User-Agent": "POB-AGENT-Desktop/0.1.0 (Overlay)"}
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        assert client.get(latest, headers=native).status_code == 404
        _write_release(folder, f"https://pobagent.com{_ARTIFACT_PATH}")
        assert client.head(latest, headers=native).status_code == 200
        for ua in ("Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Googlebot/2.1"):
            assert client.get(latest, headers={"User-Agent": ua}).status_code == 200
        assert client.get(latest, headers=native).status_code == 200

    overview = AnalyticsStore(tmp_path).overview()
    counts = {row["name"]: row["count24h"] for row in overview["features"]}
    assert counts["desktop_heartbeat"] == 1
    desktop = overview["desktopApp"]
    assert desktop["uv24h"] == desktop["events24h"] == 1
    event = desktop["recent"][0]
    assert event["action"] == "desktop_heartbeat" and event["game"] is None
    assert (event["surface"], event["version"]) == ("overlay", "0.1.0")


def test_installer_redirect_counts_one_web_download_and_no_app_users(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "desktop_releases"
    folder.mkdir()
    _write_release(folder, f"https://pobagent.com{_ARTIFACT_PATH}")
    (folder / _INSTALLER).write_bytes(b"MZ-installer")
    (folder / f"{_INSTALLER}.sig").write_bytes(b"signature")
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        client.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        link = "/desktop/download"
        assert client.get(link, follow_redirects=False).status_code == 302
        assert client.head(_ARTIFACT_PATH).status_code == 200
        assert client.get(f"{_ARTIFACT_PATH}.sig").status_code == 200
        assert client.get("/desktop/releases/missing.exe").status_code == 404
        for ua in ("Googlebot/2.1", "POB-AGENT-Desktop/0.1.0 (Overlay)"):
            assert (
                client.get(_ARTIFACT_PATH, headers={"User-Agent": ua}).status_code
                == 200
            )
        # 재개 요청은 If-Range 불일치로 서버가 파일 전체를 보내도 다시 세지 않는다.
        partial = {"Range": "bytes=0-1"}
        assert client.get(_ARTIFACT_PATH, headers=partial).status_code == 206
        resumed = client.get(_ARTIFACT_PATH, headers={**partial, "If-Range": '"stale"'})
        assert resumed.status_code == 200
        store = AnalyticsStore(tmp_path)
        assert store.overview()["desktopApp"]["downloads24h"] == 0

        binary = client.get(link, follow_redirects=True)
        assert [response.status_code for response in binary.history] == [302]
        assert binary.status_code == 200 and binary.content == b"MZ-installer"

    overview = store.overview()
    counts = {row["name"]: row["count24h"] for row in overview["features"]}
    assert counts["desktop_download"] == 1
    desktop = overview["desktopApp"]
    assert desktop["downloads24h"] == desktop["downloadUv24h"] == 1
    assert desktop["events24h"] == desktop["uv24h"] == 0


def test_release_info_matches_the_download_and_refreshes_when_replaced(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "desktop_releases"
    folder.mkdir()
    _write_release(folder, f"https://pobagent.com{_ARTIFACT_PATH}")
    installer = folder / _INSTALLER
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        for payload in (b"MZ-first", b"MZ-other"):
            staged = folder / "staged.tmp"
            staged.write_bytes(payload)
            staged.replace(installer)
            response = client.get("/api/desktop/release")
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert response.json() == {
                "available": True,
                "version": "0.1.1",
                "pubDate": "2026-12-16T00:00:00Z",
                "notes": "시세 검색 개선",
                "notesByLang": None,
                "filename": _INSTALLER,
                "sizeBytes": len(payload),
                "sha256": sha256(payload).hexdigest(),
                "downloadUrl": "/desktop/download",
            }
        for method in ("GET", "HEAD"):
            redirect = client.request(
                method, "/desktop/download", follow_redirects=False
            )
            assert redirect.status_code == 302
            assert redirect.headers["cache-control"] == "no-store"
            assert redirect.headers["location"] == _ARTIFACT_PATH
        binary = client.get("/desktop/download", follow_redirects=True)
        assert binary.content == installer.read_bytes()
        assert binary.headers["cache-control"] == DESKTOP_BINARY_CACHE_CONTROL
        assert (
            binary.headers["content-disposition"]
            == f'attachment; filename="{_INSTALLER}"'
        )
        partial = client.get(
            "/desktop/download", headers={"Range": "bytes=0-1"}, follow_redirects=True
        )
        assert partial.status_code == 206 and partial.content == b"MZ"


def test_localized_notes_are_only_served_to_the_web_page(tmp_path: Path) -> None:
    folder = tmp_path / "desktop_releases"
    folder.mkdir()
    (folder / _INSTALLER).write_bytes(b"MZ-local")
    _write_release(folder, f"https://pobagent.com{_ARTIFACT_PATH}")
    source = folder / "latest.json"
    original = json.loads(source.read_text(encoding="utf-8"))
    notes = {
        "ko": "게임 중 시세를 확인하세요.",
        "en": "Check prices in game.",
        "ja": "ゲーム中に相場を確認できます。",
    }
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        for translations, expected in (
            ({**notes, "extra": "ignored"}, notes),
            ({"ko": "  ", "en": "  Prices  ", "ja": 5}, {"en": "Prices"}),
            ({"ja": "文" * 4100}, {"ja": "文" * 4000}),
            ({"ko": []}, None),
            ("wrong shape", None),
        ):
            source.write_text(
                json.dumps({**original, "notes_i18n": translations}), encoding="utf-8"
            )
            response = client.get("/api/desktop/release")
            assert response.status_code == 200
            assert response.json()["notes"] == original["notes"]
            assert response.json()["notesByLang"] == expected
            assert client.get("/desktop/latest.json").json() == original


def test_unpublished_and_incomplete_releases_are_distinct(tmp_path: Path) -> None:
    folder = tmp_path / "desktop_releases"
    folder.mkdir()
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        response = client.get("/api/desktop/release")
        assert response.status_code == 200 and response.json() == _UNAVAILABLE
        assert client.get("/desktop/download").status_code == 404
        (folder / "latest.json").write_text("invalid JSON", encoding="utf-8")
        invalid = client.get("/api/desktop/release")
        assert invalid.status_code == 503 and invalid.json() == _UNAVAILABLE
        assert client.get("/desktop/download").status_code == 503
        assert client.get("/desktop/latest.json").status_code == 404
        (folder / "latest.json").write_text("{}", encoding="utf-8")
        broken = client.get("/api/desktop/release")
        assert broken.status_code == 503 and broken.json() == _UNAVAILABLE
        _write_release(folder, f"https://pobagent.com{_ARTIFACT_PATH}")
        missing = client.get("/api/desktop/release")
        assert missing.status_code == 503 and missing.json() == _UNAVAILABLE
        assert client.get("/desktop/download").status_code == 503
        (folder / _INSTALLER).touch()
        assert client.get("/api/desktop/release").status_code == 503
        assert client.get("/desktop/download").status_code == 503


def test_download_never_redirects_to_manifest_host_or_unrelated_files(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "desktop_releases"
    folder.mkdir()
    (folder / _INSTALLER).write_bytes(b"MZ-local")
    (folder / "other.zip").write_bytes(b"not an installer")
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        for url in (
            f"https://pobagent.com/desktop/releases/../{_INSTALLER}",
            f"https://pobagent.com/desktop/releases/%2e%2e%2f{_INSTALLER}",
            f"https://pobagent.com/other/{_INSTALLER}",
            f"https://pobagent.com@other.example{_ARTIFACT_PATH}",
            f"https://pobagent.com{_ARTIFACT_PATH}?next=/other",
            "https://pobagent.com/desktop/releases/other.zip",
        ):
            _write_release(folder, url)
            response = client.get("/desktop/download", follow_redirects=False)
            assert response.status_code == 503
            assert "location" not in response.headers
            assert response.headers["cache-control"] == "no-store"
            assert client.get("/api/desktop/release").json() == _UNAVAILABLE
        _write_release(
            folder, f"https://pobagent.com{_ARTIFACT_PATH}", platform="linux-x86_64"
        )
        assert (
            client.get("/desktop/download", follow_redirects=False).status_code == 503
        )
        _write_release(folder, f"http://127.0.0.1:8765{_ARTIFACT_PATH}")
        assert (
            client.get("/desktop/download", follow_redirects=False).headers["location"]
            == _ARTIFACT_PATH
        )
