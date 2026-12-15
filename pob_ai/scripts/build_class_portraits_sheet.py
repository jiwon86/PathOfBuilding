"""PoE 1 / PoE 2 게임 클라이언트 GGPK에서 공식 4K 직업·어센던시 초상화 스프라이트 시트와 매니페스트를 추출·생성한다."""

from __future__ import annotations

import argparse
import base64
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import sys

from PIL import Image

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.scripts.ggpk_runtime import (
    DEFAULT_RUNTIME_DIR,
    discover_client_archive,
    ensure_extractor_runtime,
    ensure_schema_file,
)

ROOT = Path(__file__).resolve().parents[2]
SPRITES_DIR = ROOT / "pob_ai/web/ui/src/assets/sprites"
OUT_POE1_SHEET = SPRITES_DIR / "poe1-class-portraits.webp"
OUT_POE2_SHEET = SPRITES_DIR / "poe2-class-portraits.webp"
OUT_MANIFEST = SPRITES_DIR / "class-portraits-manifest.json"

CELL_W = 182
CELL_H = 142
COLS = 6

# PoE 1 공식 초상화 28종 (클래스/어센던시 정규명 -> Art/UIImages1.txt 키명)
POE1_PORTRAITS: tuple[tuple[str, str], ...] = (
    ("Witch", "IconInt"),
    ("Ranger", "IconDex"),
    ("Shadow", "IconDexInt"),
    ("Marauder", "IconStr"),
    ("Duelist", "IconStrDex"),
    ("Templar", "IconStrInt"),
    ("Scion", "IconStrDexInt"),
    ("Elementalist", "IconInt_Elementalist"),
    ("Necromancer", "IconInt_Necromancer"),
    ("Occultist", "IconInt_Occultist"),
    ("Deadeye", "IconDex_Deadeye"),
    ("Pathfinder", "IconDex_Pathfinder"),
    ("Warden", "IconDex_Raider"),
    ("Assassin", "IconDexInt_Assassin"),
    ("Saboteur", "IconDexInt_Saboteur"),
    ("Trickster", "IconDexInt_Trickster"),
    ("Berserker", "IconStr_Berserker"),
    ("Chieftain", "IconStr_Chieftain"),
    ("Juggernaut", "IconStr_Juggernaut"),
    ("Champion", "IconStrDex_Champion"),
    ("Gladiator", "IconStrDex_Gladiator"),
    ("Slayer", "IconStrDex_Slayer"),
    ("Guardian", "IconStrInt_Guardian"),
    ("Hierophant", "IconStrInt_Hierophant"),
    ("Inquisitor", "IconStrInt_Inquisitor"),
    ("Ascendant", "IconStrDexInt_Ascendant"),
    ("Reliquarian", "IconStrDexInt_Reliquarian"),
    ("Luminary", "IconStrDexInt_Luminary"),
)

# PoE 2 1.0 공식 초상화 38종 (tree.lua internalId 기준 -> Common/4k/<파일>.dds)
POE2_PORTRAITS: tuple[tuple[str, str], ...] = (
    ("Witch", "IconIntFour"),
    ("Sorceress", "IconIntFourB"),
    ("Ranger", "IconDexFour"),
    ("Huntress", "IconDexFourB"),
    ("Shadow", "IconDexIntFour"),
    ("Monk", "IconDexIntFourB"),
    ("Duelist", "IconStrDexFour"),
    ("Mercenary", "IconStrDexFourB"),
    ("Warrior", "IconStrFourB"),
    ("Templar", "IconStrIntFour"),
    ("Druid", "IconStrIntFourB"),
    ("Infernalist", "IconIntFour_Witch1"),
    ("Blood Mage", "IconIntFour_Witch2"),
    ("Lich", "IconIntFour_Witch3"),
    ("Abyssal Lich", "IconIntFour_Witch3B"),
    ("Stormweaver", "IconIntFourB_Sorceress1"),
    ("Chronomancer", "IconIntFourB_Sorceress2"),
    ("Disciple of Varashta", "IconIntFourB_Sorceress3"),
    ("Deadeye", "IconDexFour_Ranger1"),
    ("Pathfinder", "IconDexFour_Ranger3"),
    ("Amazon", "IconDexFourB_Huntress1"),
    ("Spirit Walker", "IconDexFourB_Huntress2"),
    ("Ritualist", "IconDexFourB_Huntress3"),
    ("Assassin", "IconDexIntFour_Shadow1"),
    ("Infiltrator", "IconDexIntFour_Shadow2"),
    ("Martial Artist", "IconDexIntFourB_Monk1"),
    ("Invoker", "IconDexIntFourB_Monk2"),
    ("Acolyte of Chayula", "IconDexIntFourB_Monk3"),
    ("Master at Arms", "IconStrDexFour_Duelist1"),
    ("Knight", "IconStrDexFour_Duelist2"),
    ("Tactician", "IconStrDexFourB_Mercenary1"),
    ("Witchhunter", "IconStrDexFourB_Mercenary2"),
    ("Gemling Legionnaire", "IconStrDexFourB_Mercenary3"),
    ("Titan", "IconStrFourB_Warrior1"),
    ("Warbringer", "IconStrFourB_Warrior2"),
    ("Smith of Kitava", "IconStrFourB_Warrior3"),
    ("Oracle", "IconStrIntFourB_Druid1"),
    ("Shaman", "IconStrIntFourB_Druid2"),
)


def _extract_files_from_ggpk(
    archive: Path, runtime_dir: Path, schema_path: Path, paths: list[str]
) -> dict[str, bytes]:
    """GGPK/Bundles2 아카이브에서 지정된 경로의 바이너리 바이트를 일괄 추출한다."""
    script = """
import { DiskBundleLoader, GgpkBundleLoader, loadDatRuntime } from './pob_ai/scripts/ggpk/lib.mjs';
const cfg = JSON.parse(process.argv[1]);
const { bundles } = await loadDatRuntime(cfg.runtimeDir, cfg.schemaPath);
const isBin = cfg.archive.toLowerCase().endsWith('.bin');
const bundleLoader = isBin
  ? await DiskBundleLoader.open(cfg.archive)
  : await GgpkBundleLoader.open(cfg.archive);
const fileLoader = await bundles.FileLoader.create(bundleLoader);
const out = {};
for (const p of cfg.paths) {
  const raw = await fileLoader.tryGetFileContents(p);
  if (!raw) throw new Error('GGPK 파일 누락: ' + p);
  out[p] = Buffer.from(raw.buffer, raw.byteOffset, raw.byteLength).toString('base64');
}
await bundleLoader.close();
process.stdout.write(JSON.stringify(out));
"""
    payload = json.dumps(
        {
            "archive": str(archive),
            "runtimeDir": str(runtime_dir),
            "schemaPath": str(schema_path),
            "paths": paths,
        }
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, payload],
        cwd=str(ROOT),
        check=True,
        capture_output=True,
        text=True,
    )
    decoded = json.loads(proc.stdout)
    return {k: base64.b64decode(v) for k, v in decoded.items()}


def _parse_poe1_uiimages(raw_txt: bytes) -> dict[str, tuple[str, int, int, int, int]]:
    """Art/UIImages1.txt에서 Common/4K 공식 초상화 아틀라스 좌표를 파싱한다."""
    text = raw_txt.decode("utf-16le", errors="replace").lstrip("\ufeff")
    coords: dict[str, tuple[str, int, int, int, int]] = {}
    prefix = "Art/2DArt/UIImages/Common/4K/"
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith('"'):
            continue
        parts = line.split('"')
        if len(parts) < 5:
            continue
        key = parts[1]
        if not key.startswith(prefix):
            continue
        icon_name = key[len(prefix) :]
        dds_path = parts[3]
        nums = parts[4].strip().split()
        if len(nums) < 4:
            continue
        x1, y1, x2, y2 = (int(nums[0]), int(nums[1]), int(nums[2]), int(nums[3]))
        coords[icon_name] = (dds_path, x1, y1, x2, y2)
    return coords


def _fit_cell(img: Image.Image) -> Image.Image:
    """초상화 이미지를 투명 여백 없이 정확히 CELL_W x CELL_H 규격으로 맞춘다."""
    rgba = img.convert("RGBA")
    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    if rgba.size == (CELL_W, CELL_H):
        return rgba
    return rgba.resize((CELL_W, CELL_H), Image.Resampling.LANCZOS)


def _pack_sheet(
    items: list[tuple[str, Image.Image]], out_path: Path
) -> dict[str, list[int]]:
    """추출한 초상화 셀들을 COLS 열 WebP 스프라이트 시트로 패킹하고 좌표를 반환한다."""
    rows = math.ceil(len(items) / COLS)
    sheet = Image.new("RGBA", (COLS * CELL_W, rows * CELL_H), (0, 0, 0, 0))
    coords: dict[str, list[int]] = {}
    for idx, (name, cell) in enumerate(items):
        col = idx % COLS
        row = idx // COLS
        x = col * CELL_W
        y = row * CELL_H
        sheet.paste(cell, (x, y))
        coords[name] = [x, y]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="WEBP", quality=84, method=6)
    return coords


def build_poe1(
    archive: Path, runtime_dir: Path, schema_path: Path
) -> dict[str, list[int]]:
    ui_txt_path = "Art/UIImages1.txt"
    txt_blobs = _extract_files_from_ggpk(
        archive, runtime_dir, schema_path, [ui_txt_path]
    )
    atlas = _parse_poe1_uiimages(txt_blobs[ui_txt_path])

    needed_dds: list[str] = []
    seen_dds: set[str] = set()
    for _, icon_key in POE1_PORTRAITS:
        if icon_key not in atlas:
            raise RuntimeError(f"PoE 1 UIImages1.txt에서 초상화 누락: {icon_key}")
        dds_path = atlas[icon_key][0]
        if dds_path not in seen_dds:
            seen_dds.add(dds_path)
            needed_dds.append(dds_path)

    dds_blobs = _extract_files_from_ggpk(
        archive, runtime_dir, schema_path, sorted(needed_dds)
    )
    opened_sheets = {
        p: Image.open(BytesIO(raw)).convert("RGBA") for p, raw in dds_blobs.items()
    }

    cells: list[tuple[str, Image.Image]] = []
    for name, icon_key in POE1_PORTRAITS:
        dds_path, x1, y1, x2, y2 = atlas[icon_key]
        crop = opened_sheets[dds_path].crop((x1, y1, x2 + 1, y2 + 1))
        cells.append((name, _fit_cell(crop)))

    return _pack_sheet(cells, OUT_POE1_SHEET)


def build_poe2(
    archive: Path, runtime_dir: Path, schema_path: Path
) -> dict[str, list[int]]:
    prefix = "Art/Textures/Interface/2D/2DArt/UIImages/Common/4k/"
    paths = [f"{prefix}{icon_file}.dds" for _, icon_file in POE2_PORTRAITS]
    dds_blobs = _extract_files_from_ggpk(archive, runtime_dir, schema_path, paths)

    cells: list[tuple[str, Image.Image]] = []
    for name, icon_file in POE2_PORTRAITS:
        img = Image.open(BytesIO(dds_blobs[f"{prefix}{icon_file}.dds"]))
        cells.append((name, _fit_cell(img)))

    return _pack_sheet(cells, OUT_POE2_SHEET)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="PoE 1 / PoE 2 공식 4K 직업·어센던시 초상화 스프라이트 시트 생성"
    )
    parser.add_argument("--poe1-archive", type=Path, default=None)
    parser.add_argument("--poe2-archive", type=Path, default=None)
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    args = parser.parse_args()

    poe1_archive = args.poe1_archive or discover_client_archive("poe1")
    poe2_archive = args.poe2_archive or discover_client_archive("poe2")
    if poe1_archive is None or poe2_archive is None:
        raise SystemExit(
            f"클라이언트 아카이브를 찾을 수 없습니다 (poe1={poe1_archive}, poe2={poe2_archive})"
        )

    ensure_extractor_runtime(args.runtime_dir)
    schema_path, _ = ensure_schema_file(args.runtime_dir)

    poe1_coords = build_poe1(poe1_archive, args.runtime_dir, schema_path)
    poe2_coords = build_poe2(poe2_archive, args.runtime_dir, schema_path)

    manifest = {
        "cellWidth": CELL_W,
        "cellHeight": CELL_H,
        "poe1": poe1_coords,
        "poe2": poe2_coords,
    }
    OUT_MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"생성 완료: {OUT_POE1_SHEET.name} ({len(poe1_coords)}종, {OUT_POE1_SHEET.stat().st_size}B), "
        f"{OUT_POE2_SHEET.name} ({len(poe2_coords)}종, {OUT_POE2_SHEET.stat().st_size}B), "
        f"{OUT_MANIFEST.name}"
    )


if __name__ == "__main__":
    main()
