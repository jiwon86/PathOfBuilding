"""통합 클라이언트 마이닝 명령의 입력과 오류 계약을 검증한다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pob_ai.scripts import sync_client_data


def test_targets_run_in_pipeline_order() -> None:
    args = sync_client_data.build_parser().parse_args(
        ["sync", "--targets", "gems,i18n", "--force-extract"]
    )
    assert args.targets == ("i18n", "gems")
    assert args.force_extract


@pytest.mark.parametrize("targets", ["", "i18n,items", "gems,gems", "gems,"])
def test_invalid_targets_are_command_errors(targets: str) -> None:
    with pytest.raises(SystemExit) as failure:
        sync_client_data.build_parser().parse_args(["check", "--targets", targets])
    assert failure.value.code == 2


def test_poe1_gem_only_request_reports_unsupported(
    capsys: pytest.CaptureFixture[str],
) -> None:
    status = sync_client_data.main(
        ["check", "--game", "poe1", "--targets", "gems", "--json"]
    )
    output = capsys.readouterr()
    report = json.loads(output.out)

    assert status == 1
    assert report["status"] == "error"
    assert report["error"]["stage"] == "preflight"
    assert "--targets i18n" in report["error"]["message"]
    assert report["results"] == {}
    assert "clientOnlyGems" not in report


def test_invalid_i18n_input_stops_before_gem_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    flavour = tmp_path / "invalid.json.gz"
    payload = b"invalid compressed flavour data"
    flavour.write_bytes(payload)

    status = sync_client_data.main(
        [
            "check",
            "--game",
            "poe2",
            "--targets",
            "gems,i18n",
            "--json",
            "--runtime-dir",
            str(tmp_path / "runtime"),
            "--flavour-bundle",
            str(flavour),
        ]
    )
    report = json.loads(capsys.readouterr().out)

    assert status == 1
    assert report["status"] == "error"
    assert report["targets"] == ["i18n", "gems"]
    assert report["error"]["stage"] == "i18n"
    assert report["results"] == {}
    assert "clientOnlyGems" not in report
    assert flavour.read_bytes() == payload
    assert not (tmp_path / "runtime").exists()


def test_sync_missing_archive_stops_before_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("POE2_CLIENT_DIR", str(tmp_path / "client"))
    status = sync_client_data.main(
        [
            "sync",
            "--game",
            "poe2",
            "--force-extract",
            "--json",
            "--runtime-dir",
            str(tmp_path / "runtime"),
            "--bundle-dir",
            str(tmp_path / "bundle"),
            "--cache-dir",
            str(tmp_path / "cache"),
        ]
    )
    report = json.loads(capsys.readouterr().out)

    assert status == 1
    assert report["archives"] == {"poe2": None}
    assert report["error"]["stage"] == "preflight"
    assert "POE2_CLIENT_DIR" in report["error"]["message"]
    assert report["results"] == {}
    assert list(tmp_path.iterdir()) == []


def test_sync_missing_gem_baseline_stops_before_translation_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = tmp_path / "client"
    client.mkdir()
    archive = client / "Content.ggpk"
    archive.write_bytes(b"only archive discovery is performed")
    monkeypatch.setenv("POE2_CLIENT_DIR", str(client))
    monkeypatch.setenv("POB_GEM_BASELINE_DIR", str(tmp_path / "missing-baseline"))

    status = sync_client_data.main(
        ["sync", "--game", "poe2", "--json", "--runtime-dir", str(tmp_path / "runtime")]
    )
    report = json.loads(capsys.readouterr().out)

    assert status == 1
    assert report["archives"] == {"poe2": str(archive)}
    assert report["error"]["stage"] == "preflight"
    assert "POB_GEM_BASELINE_DIR" in report["error"]["message"]
    assert report["results"] == {}
    assert not (tmp_path / "runtime").exists()
    assert list(client.iterdir()) == [archive]
