"""실제 PoE 1 / PoE 2 게임 클라이언트(Content.ggpk)에서 4K 툴팁 헤더 3-slice와 구분선을 추출해 WebP로 저장한다."""

from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.scripts.ggpk_runtime import (
    DEFAULT_RUNTIME_DIR,
    discover_client_archive,
    ensure_extractor_runtime,
)

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "pob_ai/web/ui/src/assets/tooltip-headers"

# PoE 2 4K 단독 DDS 헤더 매핑 (1줄/2줄 전체 실재)
POE2_HEADERS: dict[str, dict[str, str]] = {
    "normal": {"single": "itemsheaderwhite", "double": "itemsheaderdoublenormal"},
    "magic": {"single": "itemsheadermagic", "double": "itemsheaderdoublemagic"},
    "rare": {"single": "itemsheaderraresingleline", "double": "itemsheaderrare"},
    "unique": {"single": "itemsheaderuniquesingleline", "double": "itemsheaderunique"},
    "foil": {"single": "itemsheaderfoilsingleline", "double": "itemsheaderfoil"},
    "gem": {"single": "itemsheadergem", "double": "itemsheaderdoublegem"},
    "currency": {"single": "itemsheadercurrency", "double": "itemsheaderdoublecurrency"},
    "quest": {"single": "itemsheaderquest", "double": "itemsheaderdoublequest"},
    "runic-normal": {
        "single": "runicitemsheaderwhite",
        "double": "runicitemsheaderdoublewhite",
    },
    "runic-magic": {
        "single": "runicitemsheadermagic",
        "double": "runicitemsheaderdoublemagic",
    },
    "runic-rare": {
        "single": "runicitemsheaderraresingleline",
        "double": "runicitemsheaderrare",
    },
    "runic-unique": {
        "single": "runicitemsheaderuniquesingleline",
        "double": "runicitemsheaderunique",
    },
    "runic-foil": {
        "single": "runicitemsheaderfoilsingleline",
        "double": "runicitemsheaderfoil",
    },
}

POE2_SEPARATORS: dict[str, str] = {
    "normal": "itemsseparatorwhite",
    "magic": "itemsseparatormagic",
    "rare": "itemsseparatorrare",
    "unique": "itemsseparatorunique",
    "foil": "itemsseparatorfoil",
    "gem": "itemsseparatorgem",
    "currency": "itemsseparatorcurrency",
    "quest": "itemsseparatorquest",
}

# PoE 1 4K UIImages1.txt 아틀라스 키 매핑
POE1_HEADERS: dict[str, dict[str, str]] = {
    "normal": {"single": "ItemsHeaderWhite"},
    "magic": {"single": "ItemsHeaderMagic"},
    "rare": {"single": "ItemsHeaderRareSingleLine", "double": "ItemsHeaderRare"},
    "unique": {"single": "ItemsHeaderUniqueSingleLine", "double": "ItemsHeaderUnique"},
    "foil": {"single": "ItemsHeaderFoilSingleLine", "double": "ItemsHeaderFoil"},
    "gem": {"single": "ItemsHeaderGem"},
    "currency": {"single": "ItemsHeaderCurrency"},
    "quest": {"single": "ItemsHeaderQuest"},
}

POE1_SEPARATORS: dict[str, str] = {
    "normal": "ItemsSeparatorWhite",
    "magic": "ItemsSeparatorMagic",
    "rare": "ItemsSeparatorRare",
    "unique": "ItemsSeparatorUnique",
    "foil": "ItemsSeparatorFoil",
    "gem": "ItemsSeparatorGem",
    "currency": "ItemsSeparatorCurrency",
    "quest": "ItemsSeparatorQuest",
}

_NODE_EXTRACT_SCRIPT = r"""
import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { DiskBundleLoader, GgpkBundleLoader } from './pob_ai/scripts/ggpk/lib.mjs';

const [, game, archivePath, runtimeDir, specPath, stageDir] = process.argv;
const spec = JSON.parse(await fs.readFile(specPath, 'utf8'));
const runtime = createRequire(path.resolve(runtimeDir, 'package.json'));
const bundles = await import(pathToFileURL(runtime.resolve('pathofexile-dat/bundles.js')).href);

const realArchive = await fs.realpath(archivePath);
const stat = await fs.stat(realArchive);
const source = stat.isDirectory() || path.basename(realArchive).toLowerCase() === '_.index.bin'
  ? await DiskBundleLoader.open(realArchive)
  : await GgpkBundleLoader.open(realArchive);

try {
  const loader = await bundles.FileLoader.create(source);
  await fs.mkdir(stageDir, { recursive: true });
  if (game === 'poe2') {
    for (const rel of spec.files) {
      const buf = await loader.tryGetFileContents(rel);
      if (!buf?.length) throw new Error('Missing PoE2 DDS: ' + rel);
      const name = path.posix.basename(rel);
      await fs.writeFile(path.join(stageDir, name), buf);
    }
  } else {
    const rawTxt = await loader.tryGetFileContents('Art/UIImages1.txt');
    if (!rawTxt?.length) throw new Error('Missing PoE1 Art/UIImages1.txt');
    const txt = new TextDecoder('utf-16le').decode(rawTxt);
    const atlas = {};
    const wantedAtlases = new Set();
    const re = /^"([^"]+)"\s+"([^"]+)"\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)/;
    for (const line of txt.split(/\r?\n/)) {
      const m = line.match(re);
      if (!m) continue;
      const key = m[1];
      if (!spec.keys.includes(key)) continue;
      atlas[key] = {
        dds: m[2],
        box: [Number(m[3]), Number(m[4]), Number(m[5]), Number(m[6])],
      };
      wantedAtlases.add(m[2]);
    }
    const missing = spec.keys.filter(k => !atlas[k]);
    if (missing.length) throw new Error('Missing PoE1 UIImages1.txt keys: ' + missing.join(', '));
    for (const dds of wantedAtlases) {
      const buf = await loader.tryGetFileContents(dds);
      if (!buf?.length) throw new Error('Missing PoE1 atlas DDS: ' + dds);
      await fs.writeFile(path.join(stageDir, path.posix.basename(dds)), buf);
    }
    await fs.writeFile(path.join(stageDir, 'atlas.json'), JSON.stringify(atlas, null, 2));
  }
} finally {
  await source.close();
}
"""


def _save_webp(img, target: Path, *, quality: int = 92) -> tuple[int, int, int]:
    buf = BytesIO()
    img.save(buf, format="WEBP", quality=quality, method=6)
    data = buf.getvalue()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return img.width, img.height, len(data)


def _crop_poe2_triplet(left, mid, right):
    """PoE 2 4K DDS의 BC7 패딩 투명 여백을 제거하되 Left/Middle/Right의 수직 높이를 정확히 일치시킨다."""
    boxes = [im.getchannel("A").getbbox() for im in (left, mid, right)]
    if not all(boxes):
        raise ValueError("Empty alpha channel in PoE 2 tooltip header slice")
    y0 = min(b[1] for b in boxes)
    y1 = max(b[3] for b in boxes)
    return (
        left.crop((boxes[0][0], y0, boxes[0][2], y1)),
        mid.crop((boxes[1][0], y0, boxes[1][2], y1)),
        right.crop((boxes[2][0], y0, boxes[2][2], y1)),
    )


def _extract_poe2(archive: Path, runtime_dir: Path, out_dir: Path) -> dict:
    from PIL import Image

    prefix = "art/textures/interface/2d/2dart/uiimages/ingame/4k/"
    files: list[str] = []
    for lines_map in POE2_HEADERS.values():
        for stem in lines_map.values():
            for side in ("left", "middle", "right"):
                files.append(f"{prefix}{stem}{side}.dds")
    for stem in POE2_SEPARATORS.values():
        files.append(f"{prefix}{stem}.dds")

    manifest: dict = {"headers": {}, "separators": {}}
    with TemporaryDirectory(prefix="poe2-tt-headers-") as tmp:
        stage = Path(tmp)
        spec_path = stage / "spec.json"
        spec_path.write_text(json.dumps({"files": files}), encoding="utf-8")
        subprocess.run(
            [
                "node",
                "--input-type=module",
                "-e",
                _NODE_EXTRACT_SCRIPT,
                "poe2",
                str(archive),
                str(runtime_dir),
                str(spec_path),
                str(stage),
            ],
            cwd=ROOT,
            check=True,
        )
        game_out = out_dir / "poe2"
        for variant, lines_map in POE2_HEADERS.items():
            manifest["headers"][variant] = {}
            for line_mode, stem in lines_map.items():
                l_img = Image.open(stage / f"{stem}left.dds", formats=["DDS"]).convert("RGBA")
                m_img = Image.open(stage / f"{stem}middle.dds", formats=["DDS"]).convert("RGBA")
                r_img = Image.open(stage / f"{stem}right.dds", formats=["DDS"]).convert("RGBA")
                l_c, m_c, r_c = _crop_poe2_triplet(l_img, m_img, r_img)
                lw, lh, lb = _save_webp(l_c, game_out / f"{variant}-{line_mode}-left.webp")
                mw, mh, mb = _save_webp(m_c, game_out / f"{variant}-{line_mode}-middle.webp")
                rw, rh, rb = _save_webp(r_c, game_out / f"{variant}-{line_mode}-right.webp")
                assert lh == mh == rh, f"Height mismatch for {variant}/{line_mode}"
                manifest["headers"][variant][line_mode] = {
                    "height": lh,
                    "sideWidth": lw,
                    "middleWidth": mw,
                    "rightWidth": rw,
                    "bytes": lb + mb + rb,
                }
        for variant, stem in POE2_SEPARATORS.items():
            img = Image.open(stage / f"{stem}.dds", formats=["DDS"]).convert("RGBA")
            bbox = img.getchannel("A").getbbox()
            cropped = img.crop(bbox) if bbox else img
            w, h, b = _save_webp(cropped, game_out / f"sep-{variant}.webp")
            manifest["separators"][variant] = {"width": w, "height": h, "bytes": b}
    return manifest


def _extract_poe1(archive: Path, runtime_dir: Path, out_dir: Path) -> dict:
    from PIL import Image

    prefix = "Art/2DArt/UIImages/InGame/4K/"
    keys: list[str] = []
    for lines_map in POE1_HEADERS.values():
        for stem in lines_map.values():
            for side in ("Left", "Middle", "Right"):
                keys.append(f"{prefix}{stem}{side}")
    for stem in POE1_SEPARATORS.values():
        keys.append(f"{prefix}{stem}")

    manifest: dict = {"headers": {}, "separators": {}}
    with TemporaryDirectory(prefix="poe1-tt-headers-") as tmp:
        stage = Path(tmp)
        spec_path = stage / "spec.json"
        spec_path.write_text(json.dumps({"keys": keys}), encoding="utf-8")
        subprocess.run(
            [
                "node",
                "--input-type=module",
                "-e",
                _NODE_EXTRACT_SCRIPT,
                "poe1",
                str(archive),
                str(runtime_dir),
                str(spec_path),
                str(stage),
            ],
            cwd=ROOT,
            check=True,
        )
        atlas = json.loads((stage / "atlas.json").read_text(encoding="utf-8"))
        loaded: dict[str, Image.Image] = {}

        def slice_key(key: str) -> Image.Image:
            info = atlas[key]
            dds_name = Path(info["dds"]).name
            if dds_name not in loaded:
                loaded[dds_name] = Image.open(stage / dds_name, formats=["DDS"]).convert("RGBA")
            x1, y1, x2, y2 = info["box"]
            # UIImages1.txt 좌표는 양끝 포함(inclusive)
            return loaded[dds_name].crop((x1, y1, x2 + 1, y2 + 1))

        game_out = out_dir / "poe1"
        for variant, lines_map in POE1_HEADERS.items():
            manifest["headers"][variant] = {}
            for line_mode, stem in lines_map.items():
                l_c = slice_key(f"{prefix}{stem}Left")
                m_c = slice_key(f"{prefix}{stem}Middle")
                r_c = slice_key(f"{prefix}{stem}Right")
                lw, lh, lb = _save_webp(l_c, game_out / f"{variant}-{line_mode}-left.webp")
                mw, mh, mb = _save_webp(m_c, game_out / f"{variant}-{line_mode}-middle.webp")
                rw, rh, rb = _save_webp(r_c, game_out / f"{variant}-{line_mode}-right.webp")
                assert lh == mh == rh, f"Height mismatch for poe1 {variant}/{line_mode}"
                manifest["headers"][variant][line_mode] = {
                    "height": lh,
                    "sideWidth": lw,
                    "middleWidth": mw,
                    "rightWidth": rw,
                    "bytes": lb + mb + rb,
                }
        for variant, stem in POE1_SEPARATORS.items():
            img = slice_key(f"{prefix}{stem}")
            bbox = img.getchannel("A").getbbox()
            cropped = img.crop(bbox) if bbox else img
            w, h, b = _save_webp(cropped, game_out / f"sep-{variant}.webp")
            manifest["separators"][variant] = {"width": w, "height": h, "bytes": b}
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract real PoE 1 & PoE 2 tooltip headers")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    args = parser.parse_args()

    runtime_dir = ensure_extractor_runtime(args.runtime_dir)
    poe2_archive = discover_client_archive("poe2")
    poe1_archive = discover_client_archive("poe1")

    poe2_manifest = _extract_poe2(poe2_archive, runtime_dir, args.out)
    poe1_manifest = _extract_poe1(poe1_archive, runtime_dir, args.out)

    full = {"schemaVersion": 1, "poe2": poe2_manifest, "poe1": poe1_manifest}
    (args.out / "manifest.json").write_text(
        json.dumps(full, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    total_files = sum(1 for _ in args.out.rglob("*.webp"))
    total_bytes = sum(p.stat().st_size for p in args.out.rglob("*.webp"))
    print(f"Extracted {total_files} WebP assets ({total_bytes / 1024:.1f} KB) to {args.out}")


if __name__ == "__main__":
    main()
