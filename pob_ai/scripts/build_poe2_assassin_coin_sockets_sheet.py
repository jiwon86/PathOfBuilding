"""PoE 2 1.0 어쌔신 전직 프로스페로의 동전 소켓 스프라이트 시트를 GGPK에서 추출·생성한다."""

from __future__ import annotations

import argparse
import base64
from io import BytesIO
import json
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
DEFAULT_OUT = ROOT / "pob_ai/web/ui/src/assets/sprites/poe2-assassin-coin-sockets.webp"
BASE_INGAME_4K = "Art/Textures/Interface/2D/2DArt/UIImages/InGame/4K"

# poe2AssassinCoinSockets.ts의 COIN_SOCKET_SPRITES 순서와 1:1 동일(5열 × 1행, 셀 216px)을 유지한다.
SPRITES: tuple[tuple[str, str], ...] = (
    ("normal", f"{BASE_INGAME_4K}/AssassinCoinPassiveSkillScreenJewelSocketNormal.dds"),
    ("canallocate", f"{BASE_INGAME_4K}/AssassinCoinPassiveSkillScreenJewelSocketCanAllocate.dds"),
    ("active", f"{BASE_INGAME_4K}/AssassinCoinPassiveSkillScreenJewelSocketActive.dds"),
    ("coin1", f"{BASE_INGAME_4K}/SocketedShadowProsperosCoin1.dds"),
    ("coin2", f"{BASE_INGAME_4K}/SocketedShadowProsperosCoin2.dds"),
)

CELL = 216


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
    raw_map = json.loads(proc.stdout)
    return {k: base64.b64decode(v) for k, v in raw_map.items()}


def build_sheet(archive: Path, out_path: Path) -> None:
    ensure_extractor_runtime(DEFAULT_RUNTIME_DIR)
    schema_path, _ = ensure_schema_file(DEFAULT_RUNTIME_DIR)
    unique_paths = [rel_path for _, rel_path in SPRITES]
    blobs = _extract_dds_blobs(archive, DEFAULT_RUNTIME_DIR, schema_path, unique_paths)

    sheet = Image.new("RGBA", (len(SPRITES) * CELL, CELL), (0, 0, 0, 0))
    for col, (_key, rel_path) in enumerate(SPRITES):
        with Image.open(BytesIO(blobs[rel_path]), formats=["DDS"]) as src:
            img = src.convert("RGBA")
        if img.size != (CELL, CELL):
            img = img.resize((CELL, CELL), Image.LANCZOS)
        # PoE2 4K 216×216 텍스처는 실제 아트가 좌상단 (0,0)-(204,204) 영역에 배치되어 있으므로
        # (6,6) 오프셋으로 중앙 정렬해 캔버스 중심점·강조 링과 정확히 일치시킨다.
        content = img.crop((0, 0, 204, 204))
        sheet.alpha_composite(content, (col * CELL + 6, 6))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="WEBP", quality=92, method=6)
    print(f"Wrote {out_path} ({sheet.size[0]}x{sheet.size[1]}, {out_path.stat().st_size / 1024:.1f} KB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build PoE 2 Assassin Coin socket sprite sheet from GGPK.")
    parser.add_argument("--archive", type=Path, default=None, help="Path to PoE 2 Content.ggpk")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output WebP sprite sheet path")
    args = parser.parse_args()
    archive = args.archive or discover_client_archive("poe2")
    if not archive:
        raise SystemExit("PoE 2 Content.ggpk not found. Pass --archive explicitly.")
    build_sheet(archive, args.out)


if __name__ == "__main__":
    main()
