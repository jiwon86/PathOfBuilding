"""게임별 공식 클립보드 라벨을 ID 기준으로 추출한다.

python pob_ai/scripts/extract_locale_labels.py --game poe2 --cdn-version 1.0.0.4 \
    --out pob_ai/out/locale-labels/poe2.json

기존 버전별 CDN 캐시를 사용하며 누락된 번들만 내려받는다.
미등록 언어의 판별용 헤더까지 검증하고 등록 언어의 라벨만 기록한다.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.games import GameId
from pob_ai.scripts import ggpk_runtime
from pob_ai.web.locales.registry import (
    REGISTERED_LOCALES,
    UNREGISTERED_CLIPBOARD_HEADERS,
    get_language_pack,
    resolve_dat_folder,
)

_READER = Path(__file__).with_name("ggpk") / "locale_labels.mjs"
_HEADER_ONLY_FOLDERS = {
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "pt": "Portuguese",
}
# 두 게임에서 확인된 ClientStrings.Id만 사용한다. 번역 행의 순서는 다를 수 있다.
_HEADER_IDS = ("ItemDisplayStringClass", "ItemDisplayStringRarity")
LABEL_IDS = (
    *_HEADER_IDS,
    "ItemDisplayStringNormal",
    "ItemDisplayStringMagic",
    "ItemDisplayStringRare",
    "ItemDisplayStringUnique",
    "ItemDisplayStringGem",
    "ItemDisplayStringCurrency",
    "ItemDisplayStringItemLevel",
    "ItemDisplayStringSockets",
    "Quality",
    "ItemPopupRequirements",
    "Level",
    "Strength",
    "Dexterity",
    "Intelligence",
    "ItemDisplayArmourArmour",
    "ItemDisplayArmourEvasionRating",
    "ItemDisplayArmourEnergyShield",
    "ItemDisplayShieldBlockChance",
    "ItemDisplayWeaponPhysicalDamage",
    "ItemDisplayWeaponElementalDamage",
    "ItemDisplayWeaponChaosDamage",
    "ItemDisplayWeaponCriticalStrikeChance",
    "ItemDisplayWeaponAttacksPerSecond",
    "ItemPopupUnidentified",
    "ItemPopupMirrored",
    "ItemPopupCorrupted",
    "ItemDisplayStringNote",
)

_LINK = re.compile(r"\[([^\[\]|]+)(?:\|([^\[\]|]+))?\]")


def _clipboard_labels(game: GameId, code: str) -> Mapping[str, str]:
    """PoE 2 문법에 쓰이는 라벨은 정리된 표시문 대신 원문과 대조한다."""
    if game != "poe2":
        return {}
    return getattr(get_language_pack(code), "POE2_CLIPBOARD_LABELS", {})


def _check_clipboard_labels(
    code: str, rows: list[list[str]], expected: Mapping[str, str]
) -> None:
    seen: set[str] = set()
    for key, raw in rows:
        if key not in expected:
            continue
        if key in seen or raw != expected[key]:
            raise ValueError(f"{code}: conflicting clipboard ClientStrings ID {key}")
        seen.add(key)
    if missing := expected.keys() - seen:
        raise ValueError(
            f"{code}: missing clipboard ClientStrings IDs {sorted(missing)}"
        )


def _labels(code: str, rows: list[list[str]]) -> dict[str, dict[str, str]]:
    ids: tuple[str, ...]
    if code in UNREGISTERED_CLIPBOARD_HEADERS:
        expected_headers = UNREGISTERED_CLIPBOARD_HEADERS[code]
        ids = _HEADER_IDS
    else:
        expected_headers = get_language_pack(code).CLIPBOARD_HEADERS
        ids = LABEL_IDS
    labels = {}
    for key, raw in rows:
        if key not in ids:
            continue
        if key in labels:
            raise ValueError(f"{code}: duplicate ClientStrings ID {key}")
        if not isinstance(raw, str) or not raw.isprintable() or "\ufffd" in raw:
            raise ValueError(f"{code}: invalid ClientStrings text for {key}")
        text = _LINK.sub(lambda match: match[2] or match[1], raw).strip()
        if not text or "[" in text or "]" in text:
            raise ValueError(f"{code}: malformed ClientStrings label for {key}")
        labels[key] = {"raw": raw, "text": text}

    missing = set(ids) - labels.keys()
    if missing:
        raise ValueError(f"{code}: missing ClientStrings IDs {sorted(missing)}")
    if tuple(labels[key]["text"] for key in _HEADER_IDS) != expected_headers:
        raise ValueError(f"{code}: clipboard headers do not match ClientStrings")
    return {key: labels[key] for key in ids}


def build_label_bundle(
    game: GameId, version: str, source: dict[str, Any]
) -> dict[str, Any]:
    """잘못된 언어, 누락·중복 ID가 있으면 기존 파일을 교체하기 전에 실패한다."""
    tables = source["tables"]
    if set(tables) != set(REGISTERED_LOCALES).union(UNREGISTERED_CLIPBOARD_HEADERS):
        raise ValueError("ClientStrings locales do not match the registry")
    if not re.fullmatch(r"[0-9a-f]{64}", source["indexSha256"]):
        raise ValueError("Invalid CDN index digest")
    for code in UNREGISTERED_CLIPBOARD_HEADERS:
        _labels(code, tables[code]["rows"])
    locales = {}
    for code in REGISTERED_LOCALES:
        table = tables[code]
        _check_clipboard_labels(code, table["rows"], _clipboard_labels(game, code))
        locales[code] = {
            "file": table["file"],
            "labels": _labels(code, table["rows"]),
        }
    return {
        "schemaVersion": 1,
        "game": game,
        "cdnVersion": version,
        "indexSha256": source["indexSha256"],
        "locales": locales,
    }


def extract_locale_labels(
    game: GameId,
    version: str,
    *,
    runtime_dir: Path = ggpk_runtime.DEFAULT_RUNTIME_DIR,
    cdn_cache_dir: Path | None = None,
    schema: Path | None = None,
) -> dict[str, Any]:
    cdn_url = ggpk_runtime.cdn_version_url(game, version)
    ggpk_runtime.ensure_extractor_runtime(runtime_dir)
    schema_path, _ = ggpk_runtime.ensure_schema_file(
        runtime_dir, schema_override=schema
    )
    ids = set(LABEL_IDS)
    for code in REGISTERED_LOCALES:
        ids.update(_clipboard_labels(game, code))
    request = {
        "game": game,
        "runtimeDir": str(runtime_dir),
        "schemaPath": str(schema_path),
        "cdnUrl": cdn_url,
        "cacheDir": str(cdn_cache_dir or runtime_dir / "cdn-i18n" / "cache"),
        "folders": {
            **{code: resolve_dat_folder(code) for code in REGISTERED_LOCALES},
            **_HEADER_ONLY_FOLDERS,
        },
        "ids": sorted(ids),
    }
    result = subprocess.run(
        ["node", str(_READER)],
        input=ggpk_runtime.json_bytes(request),
        stdout=subprocess.PIPE,
        check=True,
    )
    return build_label_bundle(game, version, json.loads(result.stdout))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", required=True, choices=("poe1", "poe2"))
    parser.add_argument("--cdn-version", required=True)
    parser.add_argument(
        "--runtime-dir", type=Path, default=ggpk_runtime.DEFAULT_RUNTIME_DIR
    )
    parser.add_argument("--cdn-cache-dir", type=Path)
    parser.add_argument("--schema", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        bundle = extract_locale_labels(
            args.game,
            args.cdn_version,
            runtime_dir=args.runtime_dir,
            cdn_cache_dir=args.cdn_cache_dir,
            schema=args.schema,
        )
        ggpk_runtime.write_json(args.out, bundle, indent=2, newline=True)
    except (
        ggpk_runtime.GgpkRuntimeError,
        subprocess.CalledProcessError,
        OSError,
        ValueError,
    ) as error:
        parser.exit(1, f"{args.game}: {error}\n")
    print(
        f"{args.game} {args.cdn_version}: {len(bundle['locales'])} locales × {len(LABEL_IDS)} labels → {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
