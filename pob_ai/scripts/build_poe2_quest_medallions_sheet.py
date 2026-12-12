"""PoE 2 1.0 클라이언트 GGPK에서 중앙 어센던시 링 퀘스트 보상 메달 스프라이트 시트를 추출·생성한다."""

from __future__ import annotations

import argparse
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageEnhance

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.scripts.ggpk_runtime import (
    DEFAULT_RUNTIME_DIR,
    discover_client_archive,
    ensure_extractor_runtime,
    ensure_schema_file,
)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "pob_ai/web/ui/src/assets/sprites/poe2-quest-medallions.webp"
DEFAULT_RING_OUT = ROOT / "pob_ai/web/ui/src/assets/sprites/poe2-main-circle-bonuses.webp"
BASE_UI = "Art/Textures/Interface/2D/2DArt/UIImages/InGame/PassiveTree"
RING_DDS = f"{BASE_UI}/PassiveTreeMainCircleBonuses.dds"
RING_SIZE = 1400
BASE_ICONS = f"{BASE_UI}/BonusIcons"
BASE_EXP = "Art/2DItems/Currency/Expedition2"

# poe2QuestMedallions.ts의 SPRITE_ORDER와 1:1 동일한 순서(8열 x 128px 셀)를 유지한다.
SPRITES: tuple[tuple[str, str, bool], ...] = (
    ("bonusbg", f"{BASE_UI}/BonusBG.dds", False),
    ("bonusbghover", f"{BASE_UI}/BonusBGHover.dds", False),
    ("bonusbgcanallocate", f"{BASE_UI}/BonusBGCanAllocate.dds", False),
    ("bonusbglocked", f"{BASE_UI}/BonusBGLocked.dds", False),
    ("a1wolfhead", f"{BASE_ICONS}/A1WolfHead.dds", False),
    ("a1wolfheadunallocated", f"{BASE_ICONS}/A1WolfHeadUnallocated.dds", False),
    ("a1skull", f"{BASE_ICONS}/A1Skull.dds", False),
    ("a1skullunallocated", f"{BASE_ICONS}/A1SkullUnallocated.dds", False),
    ("a1candlemass", f"{BASE_ICONS}/A1Candlemass.dds", False),
    ("a1candlemassunallocated", f"{BASE_ICONS}/A1CandlemassUnallocated.dds", False),
    ("a2altar", f"{BASE_ICONS}/A2Altar.dds", False),
    ("a2altarleft", f"{BASE_ICONS}/A2AltarLeft.dds", False),
    ("a2altarright", f"{BASE_ICONS}/A2AltarRight.dds", False),
    ("a2altarunallocated", f"{BASE_ICONS}/A2AltarUnallocated.dds", False),
    ("a2shrine", f"{BASE_ICONS}/A2Shrine.dds", False),
    ("a2shrineunallocated", f"{BASE_ICONS}/A2ShrineUnallocated.dds", False),
    ("a3potion", f"{BASE_ICONS}/A3Potion.dds", False),
    ("a3potionred", f"{BASE_ICONS}/A3PotionRed.dds", False),
    ("a3potiongreen", f"{BASE_ICONS}/A3PotionGreen.dds", False),
    ("a3potionblue", f"{BASE_ICONS}/A3PotionBlue.dds", False),
    ("a3potionunallocated", f"{BASE_ICONS}/A3PotionUnallocated.dds", False),
    ("a3flamecore", f"{BASE_ICONS}/A3FlameCore.dds", False),
    ("a3flamecoreunallocated", f"{BASE_ICONS}/A3FlameCoreUnallocated.dds", False),
    ("a3skull", f"{BASE_ICONS}/A3Skull.dds", False),
    ("a3skullunallocated", f"{BASE_ICONS}/A3SkullUnallocated.dds", False),
    ("a4sharkfin", f"{BASE_ICONS}/A4SharkFin.dds", False),
    ("a4sharkfinunallocated", f"{BASE_ICONS}/A4SharkFinUnallocated.dds", False),
    ("a4hinekora", f"{BASE_ICONS}/A4Hinekora.dds", False),
    ("a4hinekoraunallocated", f"{BASE_ICONS}/A4HinekoraUnallocated.dds", False),
    ("a4tattoodex", f"{BASE_ICONS}/A4TattooDex.dds", False),
    ("a4tattoodexunallocated", f"{BASE_ICONS}/A4TattooDexUnallocated.dds", False),
    ("a4tattooint", f"{BASE_ICONS}/A4TattooInt.dds", False),
    ("a4tattoointunallocated", f"{BASE_ICONS}/A4TattooIntUnallocated.dds", False),
    ("a4tattoostr", f"{BASE_ICONS}/A4TattooStr.dds", False),
    ("a4tattoostrunallocated", f"{BASE_ICONS}/A4TattooStrUnallocated.dds", False),
    ("a4goddess", f"{BASE_ICONS}/A4Goddess.dds", False),
    ("a4goddessleft", f"{BASE_ICONS}/A4GoddessLeft.dds", False),
    ("a4goddessright", f"{BASE_ICONS}/A4GoddessRight.dds", False),
    ("a4goddessunallocated", f"{BASE_ICONS}/A4GoddessUnallocated.dds", False),
    ("a5vial", f"{BASE_ICONS}/A5Vial.dds", False),
    ("a5vialunallocated", f"{BASE_ICONS}/A5VialUnallocated.dds", False),
    ("a5skull", f"{BASE_ICONS}/A5Skull.dds", False),
    ("a5skullunallocated", f"{BASE_ICONS}/A5SkullUnallocated.dds", False),
    ("endgamevorana", f"{BASE_EXP}/EndgameQuestRune2.dds", False),
    ("endgamevoranaunallocated", f"{BASE_EXP}/EndgameQuestRune2.dds", True),
    ("endgameuhtred", f"{BASE_EXP}/EndgameQuestRune3.dds", False),
    ("endgameuhtredunallocated", f"{BASE_EXP}/EndgameQuestRune3.dds", True),
    ("endgamemedved", f"{BASE_EXP}/EndgameQuestRune4.dds", False),
    ("endgamemedvedunallocated", f"{BASE_EXP}/EndgameQuestRune4.dds", True),
)

CELL = 128
COLS = 8


def _extract_dds_blobs(archive: Path, runtime_dir: Path, schema_path: Path, paths: list[str]) -> dict[str, bytes]:
    script = """
import { GgpkBundleLoader, loadDatRuntime } from './pob_ai/scripts/ggpk/lib.mjs';
const cfg = JSON.parse(process.argv[1]);
const { bundles } = await loadDatRuntime(cfg.runtimeDir, cfg.schemaPath);
const bundleLoader = await GgpkBundleLoader.open(cfg.archive);
const fileLoader = await bundles.FileLoader.create(bundleLoader);
const out = {};
for (const p of cfg.paths) {
  const raw = await fileLoader.tryGetFileContents(p);
  if (!raw) throw new Error('GGPK missing DDS: ' + p);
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
    import base64

    raw_map = json.loads(proc.stdout)
    return {k: base64.b64decode(v) for k, v in raw_map.items()}


def build_sheet(archive: Path, out_path: Path, ring_out_path: Path | None = DEFAULT_RING_OUT) -> None:
    ensure_extractor_runtime(DEFAULT_RUNTIME_DIR)
    schema_path, _ = ensure_schema_file(DEFAULT_RUNTIME_DIR)
    unique_paths = sorted({p for _, p, _ in SPRITES} | ({RING_DDS} if ring_out_path else set()))
    blobs = _extract_dds_blobs(archive, DEFAULT_RUNTIME_DIR, schema_path, unique_paths)

    rows = math.ceil(len(SPRITES) / COLS)
    sheet = Image.new("RGBA", (COLS * CELL, rows * CELL), (0, 0, 0, 0))
    for i, (_key, rel_path, desat) in enumerate(SPRITES):
        with Image.open(BytesIO(blobs[rel_path]), formats=["DDS"]) as src:
            img = src.convert("RGBA")
        if desat:
            r, g, b, a = img.split()
            gray = Image.merge("RGB", (r, g, b)).convert("L")
            gray = ImageEnhance.Brightness(gray).enhance(0.62)
            gray = ImageEnhance.Contrast(gray).enhance(1.1)
            img = Image.merge("RGBA", (gray, gray, gray, a))
        pad = 10 if "EndgameQuestRune" in rel_path else 0
        resized = img.resize((CELL - pad * 2, CELL - pad * 2), Image.LANCZOS)
        row, col = divmod(i, COLS)
        sheet.alpha_composite(resized, (col * CELL + pad, row * CELL + pad))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="WEBP", quality=86, method=6)
    print(f"Wrote {out_path} ({sheet.size[0]}x{sheet.size[1]}, {out_path.stat().st_size / 1024:.1f} KB)")

    if ring_out_path is not None:
        with Image.open(BytesIO(blobs[RING_DDS]), formats=["DDS"]) as src_ring:
            ring_img = src_ring.convert("RGBA").resize((RING_SIZE, RING_SIZE), Image.LANCZOS)
        ring_out_path.parent.mkdir(parents=True, exist_ok=True)
        ring_img.save(ring_out_path, format="WEBP", quality=84, method=6)
        print(
            f"Wrote {ring_out_path} ({ring_img.size[0]}x{ring_img.size[1]}, "
            f"{ring_out_path.stat().st_size / 1024:.1f} KB)"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build PoE 2 quest reward medallion sprite sheet from GGPK.")
    parser.add_argument("--archive", type=Path, default=None, help="Path to PoE 2 Content.ggpk")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output WebP sprite sheet path")
    args = parser.parse_args()
    archive = args.archive or discover_client_archive("poe2")
    if not archive:
        raise SystemExit("PoE 2 Content.ggpk not found. Pass --archive explicitly.")
    build_sheet(archive, args.out)


if __name__ == "__main__":
    main()
