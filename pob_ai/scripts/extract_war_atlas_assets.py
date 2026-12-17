"""PoE 2 클라이언트(Content.ggpk)에서 정복전 아틀라스(/war) 공식 인게임 에셋을 추출해 WebP 팩을 생성한다.

사용 예:
    py -3 pob_ai/scripts/extract_war_atlas_assets.py --archive "F:/GAME/Path of Exile2/Content.ggpk"

주의:
- 원본 DDS는 임시 디렉터리에서만 디코딩하고 저장소에는 경량 WebP만 반영한다.
- 모든 배경·성채 프레임·왕관·공성 아이콘·세력 성채 초상화는 PoE 2 공식 클라이언트 텍스처에서 직접 추출한다.
"""

from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageChops, ImageEnhance, ImageFilter

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNTIME_DIR = REPO_ROOT / "pob_ai" / "out" / "ggpk-extractor"
DEFAULT_SCHEMA_PATH = DEFAULT_RUNTIME_DIR / "schema.min.json"
DEFAULT_OUT_DIR = REPO_ROOT / "pob_ai" / "web" / "ui" / "src" / "assets" / "war"

# 추출 대상 공식 PoE 2 클라이언트 DDS 경로 매핑
GAME_DDS_SOURCES: dict[str, str] = {
    # 월드맵 카르토그래피 배경·구름·나침반·비네트
    "worldmap_act4": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/act4/exileconworldmapact4.dds",
    "worldmap_act1": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/act1/exileconworldmapact1.dds",
    "worldmap_act2": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/act2/exileconworldmapact2.dds",
    "worldmap_act3": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/act3/exileconworldmapact3.dds",
    "atlas_blank": "art/2dart/atlas/atlasblank.dds",
    "clouds_compass": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/act4/worldmapborder_clouds_compass.dds",
    "worldmap_vignette": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/worldmapvignette.dds",
    "compass_rose": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/act4/compassrose.dds",
    "corner_decor": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/battlescreencornerdecor.dds",
    # 정복전 크레스트(공식 리그 HUD 아이콘)·로고·규칙 아이콘·성채 노드 프레임·세력 왕관·공성 배지
    "crest_conquerors": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/widgetbuttoniconmain.dds",
    "logo_conquerors": "art/2dart/logos/poeleaguelogoconquerorsofwraeclast.dds",
    "icon_bloodmoon": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/factionpanel/iconbloodmoon.dds",
    "icon_shield": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/factionpanel/iconshield.dds",
    "icon_faction_castles": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/iconyourcastles.dds",
    # 상단 히어로 배너용 공식 3세력 성채 와이드 일러스트(에조미어·마라케스·카루이)
    "hero_ezomyte": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/selecttownezomytenormal.dds",
    "hero_maraketh": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/selecttownmarakethnormal.dds",
    "hero_karui": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/selecttownkaruinormal.dds",
    "castle_emblem": "art/textures/interface/2d/2dart/uiimages/ingame/worldmap/mapbuttoncastle.dds",
    "node_frame_normal": "art/textures/interface/2d/2dart/uiimages/ingame/atlasscreen/atlasiconcontent/atlasiconframe.dds",
    "node_frame_citadel": "art/textures/interface/2d/2dart/uiimages/ingame/atlasscreen/atlasiconcontent/atlasiconframespecial.dds",
    "node_shield_bg": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/areanodecowbg.dds",
    "crown_ezomyte": "art/textures/interface/2d/2dart/uiimages/ingame/atlasscreen/atlasiconcontent/atlasiconcontentcrowngreen.dds",
    "crown_maraketh": "art/textures/interface/2d/2dart/uiimages/ingame/atlasscreen/atlasiconcontent/atlasiconcontentcrownyellow.dds",
    "crown_karui": "art/textures/interface/2d/2dart/uiimages/ingame/atlasscreen/atlasiconcontent/atlasiconcontentcrownred.dds",
    "siege_attack": "art/textures/interface/2d/2dart/uiimages/ingame/atlasscreen/atlasiconcontent/atlasiconcontentattackyellow.dds",
    # 세력별 공식 성채 초상화(River Keep / Desert Rampart / Island Stronghold)
    "portrait_ezomyte": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/portraits/townportraitezomyte.dds",
    "portrait_maraketh": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/portraits/townportraitmaraketh.dds",
    "portrait_karui": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/portraits/townportraitkarui.dds",
    "portrait_neutral": "art/textures/interface/2d/2dart/uiimages/ingame/conquerors/portraits/townportraitdefault.dds",
}


def _extract_dds_from_ggpk(
    archive: Path,
    runtime_dir: Path,
    schema_path: Path,
    sources: dict[str, str],
) -> dict[str, bytes]:
    """기존 GGPK 번들 로더(lib.mjs)를 호출해 필요한 DDS 바이트만 임시 디렉터리로 추출한다."""
    lib_url = (REPO_ROOT / "pob_ai" / "scripts" / "ggpk" / "lib.mjs").resolve().as_uri()
    with tempfile.TemporaryDirectory(prefix="war_atlas_dds_") as tmp_str:
        tmp_dir = Path(tmp_str)
        manifest_path = tmp_dir / "req.json"
        manifest_path.write_text(json.dumps(sources), encoding="utf-8")
        script = f"""
import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import {{ DiskBundleLoader, GgpkBundleLoader, loadDatRuntime }} from {json.dumps(lib_url)};

const runtime = await loadDatRuntime({json.dumps(str(runtime_dir))}, {json.dumps(str(schema_path))});
const archivePath = {json.dumps(str(archive))};
const stat = await fs.stat(archivePath);
const source = stat.isDirectory() || path.basename(archivePath).toLowerCase() === '_.index.bin'
  ? await DiskBundleLoader.open(archivePath)
  : await GgpkBundleLoader.open(archivePath);
try {{
  const loader = await runtime.bundles.FileLoader.create(source);
  const req = JSON.parse(await fs.readFile({json.dumps(str(manifest_path))}, 'utf8'));
  const outDir = {json.dumps(str(tmp_dir))};
  for (const [key, gamePath] of Object.entries(req)) {{
    const bytes = await loader.tryGetFileContents(gamePath);
    if (!bytes) throw new Error('클라이언트에서 텍스처를 찾을 수 없습니다: ' + gamePath);
    await fs.writeFile(path.join(outDir, key + '.dds'), bytes);
  }}
}} finally {{
  await source.close();
}}
"""
        script_path = tmp_dir / "extract.mjs"
        script_path.write_text(script, encoding="utf-8")
        res = subprocess.run(
            ["node", str(script_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"GGPK 텍스처 추출 실패:\n{res.stderr or res.stdout}")
        return {key: (tmp_dir / f"{key}.dds").read_bytes() for key in sources}


def _radial_mask(size: tuple[int, int], center: tuple[float, float], rx: float, ry: float, strength: float) -> Image.Image:
    """부드러운 타원형 알파 마스크를 생성해 여러 Act 지도 지형을 자연스럽게 페더링한다."""
    w, h = size
    # 저해상도에서 계산 후 부드럽게 확대해 빠른 처리와 매끄러운 그라데이션을 동시에 확보한다.
    sw, sh = 240, 135
    cx, cy = center[0] * sw, center[1] * sh
    srx, sry = max(1.0, rx * sw), max(1.0, ry * sh)
    buf = bytearray(sw * sh)
    for y in range(sh):
        dy = (y - cy) / sry
        dy2 = dy * dy
        row = y * sw
        for x in range(sw):
            dx = (x - cx) / srx
            d2 = dx * dx + dy2
            if d2 < 1.0:
                val = (1.0 - d2) ** 1.7
                buf[row + x] = max(0, min(255, int(round(val * 255 * strength))))
    mask = Image.frombytes("L", (sw, sh), bytes(buf))
    return mask.resize((w, h), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(radius=18))


def _compose_war_terrain(imgs: dict[str, Image.Image]) -> Image.Image:
    """PoE 2 공식 Act 1~4 세계 지도 + 양피지 지도 + 구름/나침반 테두리를 합성해 다크 판타지 워맵 배경을 만든다."""
    size = (1920, 1080)

    # 1) 기본 해역·대륙 뼈대: Act 4 다크 해역·섬·해류 지도(가독성이 가장 뛰어나고 나침반 구도가 안정적)
    base = imgs["worldmap_act4"].convert("RGBA").resize(size, Image.Resampling.LANCZOS)

    # 2) 서부·북부·동부 대륙 영역에 Act 1(에조미어 삼림) / Act 2(마라케스 사막) / Act 3(바알 정글) 지형을 은은하게 페더링
    act1 = imgs["worldmap_act1"].convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    act2 = imgs["worldmap_act2"].convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    act3 = imgs["worldmap_act3"].convert("RGBA").resize(size, Image.Resampling.LANCZOS)

    m_west = _radial_mask(size, (0.16, 0.44), 0.34, 0.44, 0.56)
    m_north = _radial_mask(size, (0.50, 0.16), 0.34, 0.28, 0.48)
    m_east = _radial_mask(size, (0.84, 0.48), 0.30, 0.42, 0.52)

    canvas = Image.composite(act1, base, m_west)
    canvas = Image.composite(act2, canvas, m_north)
    canvas = Image.composite(act3, canvas, m_east)

    # 3) 공식 양피지 아틀라스 테이블(atlasblank)의 접힘선·고지도 질감을 18% 곱셈 블렌드로 입혀 통일감 강화
    parchment = imgs["atlas_blank"].convert("RGB").resize(size, Image.Resampling.LANCZOS)
    parchment = ImageEnhance.Brightness(parchment).enhance(1.08)
    blended_rgb = ImageChops.multiply(canvas.convert("RGB"), parchment)
    canvas = Image.blend(canvas.convert("RGB"), blended_rgb, 0.26).convert("RGBA")

    # 4) 성채 노드와 전선 교전선이 선명하게 떠오르도록 명도·채도를 다크 아틀라스 톤으로 정밀 조율
    rgb = canvas.convert("RGB")
    rgb = ImageEnhance.Color(rgb).enhance(0.84)
    rgb = ImageEnhance.Contrast(rgb).enhance(1.18)
    rgb = ImageEnhance.Brightness(rgb).enhance(0.82)
    canvas = rgb.convert("RGBA")

    # 5) 공식 구름·항해선·나침반 오버레이(worldmapborder_clouds_compass) 중 내부 지도 영역만 크롭해 깔끔하게 합성
    #    (바깥 검은 목재 프레임은 제외하고 구름·항해선·하단 황동 나침반만 추출해 대륙 외곽에 배치)
    cc = imgs["clouds_compass"].convert("RGBA")
    cw, ch = cc.size
    cc_inner = cc.crop((int(cw * 0.145), int(ch * 0.14), int(cw * 0.855), int(ch * 0.86)))
    cc_inner = cc_inner.resize(size, Image.Resampling.LANCZOS)
    r, g, b, a = cc_inner.split()
    a = a.point(lambda v: int(v * 0.68))
    cc_soft = Image.merge("RGBA", (r, g, b, a))
    canvas.alpha_composite(cc_soft)

    # 6) 공식 월드맵 비네트 적용해 가장자리를 깊고 안정감 있게 마감
    vignette = imgs["worldmap_vignette"].convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    vr, vg, vb, va = vignette.split()
    va = va.point(lambda v: int(v * 0.72))
    canvas.alpha_composite(Image.merge("RGBA", (vr, vg, vb, va)))

    return canvas.convert("RGB")


def _make_crimson_siege_badge(src: Image.Image) -> Image.Image:
    """공식 교차 검 방패 아이콘을 붉은 공성 경보 톤으로 보정해 UnderAttack 시인성을 극대화한다."""
    im = src.convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS)
    px = im.load()
    w, h = im.size
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            # 금빛/황색 방패 광채를 선명한 진홍·주황 공성 톤으로 시프트하되 칼날의 밝은 은빛은 유지한다.
            warm = max(0, r - b)
            nr = min(255, int(r * 1.12 + warm * 0.25))
            ng = max(0, int(g * 0.56))
            nb = max(0, int(b * 0.52))
            px[x, y] = (nr, ng, nb, a)
    return im


def _fit_square(src: Image.Image, size: int = 96, pad: int = 4, alpha_cutoff: int = 0) -> Image.Image:
    """비정방형 공식 아이콘(예: 64x96 검·방패 크레스트)의 종횡비를 유지한 채 투명 정사각형 캔버스 중앙에 배치한다."""
    im = src.convert("RGBA")
    if alpha_cutoff > 0:
        # 하단 미세 드롭섀도 여백 때문에 실물 방패 중심이 위로 쏠리는 현상을 막기 위해 가시 픽셀 기준으로 크롭한다.
        alpha_mask = im.getchannel("A").point(lambda v: 255 if v >= alpha_cutoff else 0)
        bbox = alpha_mask.getbbox()
    else:
        bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    w, h = im.size
    inner = max(1, size - pad * 2)
    scale = min(inner / max(1, w), inner / max(1, h))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(resized, ((size - nw) // 2, (size - nh) // 2), resized)
    return canvas


def _trim_logo(src: Image.Image, max_width: int = 368) -> Image.Image:
    """공식 리그 로고의 외곽 투명 여백만 가볍게 정리해 배너에 선명하게 배치한다."""
    im = src.convert("RGBA")
    bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    w, h = im.size
    if w > max_width:
        nh = max(1, int(round(h * (max_width / w))))
        im = im.resize((max_width, nh), Image.Resampling.LANCZOS)
    return im


def _compose_topbar_hero(imgs: dict[str, Image.Image]) -> Image.Image:
    """공식 3세력 성채 일러스트(에조미어·마라케스·카루이)를 가로 파노라마로 자연스럽게 이어 붙여 상단 히어로 배경을 만든다."""
    width, height = 1920, 220
    canvas = Image.new("RGBA", (width, height), (10, 13, 20, 255))

    def _crop_band(src: Image.Image, y0_frac: float, y1_frac: float, target_w: int) -> Image.Image:
        im = src.convert("RGBA")
        w, h = im.size
        # 테두리 프레임을 제외하고 성채 첨탑·성벽이 가장 드라마틱한 중단-상단 구간을 크롭한다.
        x_pad = int(w * 0.04)
        crop = im.crop((x_pad, int(h * y0_frac), w - x_pad, int(h * y1_frac)))
        return crop.resize((target_w, height), Image.Resampling.LANCZOS)

    def _feather_lr(im: Image.Image, fade_left: int, fade_right: int) -> Image.Image:
        w, h = im.size
        row = bytearray(w)
        for x in range(w):
            a = 255
            if fade_left > 0 and x < fade_left:
                t = x / fade_left
                a = min(a, int(round((t * t * (3.0 - 2.0 * t)) * 255)))
            if fade_right > 0 and x >= w - fade_right:
                t = (w - 1 - x) / fade_right
                a = min(a, int(round((t * t * (3.0 - 2.0 * t)) * 255)))
            row[x] = max(0, min(255, a))
        mask = Image.frombytes("L", (w, 1), bytes(row)).resize((w, h), Image.Resampling.NEAREST)
        out = im.copy()
        out.putalpha(mask)
        return out

    def _tint(im: Image.Image, tint_rgb: tuple[int, int, int], strength: float) -> Image.Image:
        base_rgb = im.convert("RGB")
        overlay = Image.new("RGB", base_rgb.size, tint_rgb)
        tinted = Image.blend(base_rgb, ImageChops.multiply(base_rgb, overlay), strength)
        out = tinted.convert("RGBA")
        out.putalpha(im.getchannel("A"))
        return out

    # 좌측 에조미어(강 성채 · 청록 톤) → 중앙 마라케스(사막 성벽 · 황금 톤) → 우측 카루이(섬 요새 · 진홍 톤)
    left_ez = _tint(_crop_band(imgs["hero_ezomyte"], 0.14, 0.56, 820), (145, 225, 215), 0.32)
    mid_mk = _tint(_crop_band(imgs["hero_maraketh"], 0.16, 0.58, 920), (240, 200, 130), 0.34)
    right_ka = _tint(_crop_band(imgs["hero_karui"], 0.12, 0.54, 820), (235, 145, 145), 0.34)

    canvas.alpha_composite(_feather_lr(left_ez, 0, 240), (0, 0))
    canvas.alpha_composite(_feather_lr(mid_mk, 240, 240), (500, 0))
    canvas.alpha_composite(_feather_lr(right_ka, 240, 0), (width - 820, 0))

    # 텍스트와 KPI 칩 가독성을 해치지 않도록 다크 워룸 명도·대비로 정제한다.
    rgb = canvas.convert("RGB")
    rgb = ImageEnhance.Color(rgb).enhance(0.86)
    rgb = ImageEnhance.Contrast(rgb).enhance(1.16)
    rgb = ImageEnhance.Brightness(rgb).enhance(0.66)
    return rgb


def _crop_portrait_banner(src: Image.Image) -> Image.Image:
    """세력 성채 초상화(288x328)를 인텔 패널 상단 와이드 배너 비율(288x176)로 깔끔하게 크롭한다."""
    im = src.convert("RGBA")
    w, h = im.size
    # 상단 성채 첨탑과 본체가 가장 잘 보이는 상단-중앙 구도로 크롭
    top = int(h * 0.06)
    bottom = min(h, top + int(h * 0.62))
    return im.crop((0, top, w, bottom)).resize((320, 196), Image.Resampling.LANCZOS)


def main() -> None:
    parser = argparse.ArgumentParser(description="PoE 2 정복전 아틀라스 인게임 에셋 WebP 추출기")
    parser.add_argument("--archive", required=True, help="PoE 2 Content.ggpk 또는 Bundles2 디렉터리 경로")
    parser.add_argument("--runtime-dir", default=str(DEFAULT_RUNTIME_DIR), help="ggpk-extractor 런타임 디렉터리")
    parser.add_argument("--schema", default=str(DEFAULT_SCHEMA_PATH), help="pathofexile-dat schema.min.json 경로")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="생성할 WebP 출력 디렉터리")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_blobs = _extract_dds_from_ggpk(
        Path(args.archive),
        Path(args.runtime_dir),
        Path(args.schema),
        GAME_DDS_SOURCES,
    )
    imgs = {k: Image.open(BytesIO(v)) for k, v in raw_blobs.items()}

    # 1) 메인 카르토그래피 지형 배경 + 상단 3세력 성채 파노라마 히어로 배경
    terrain = _compose_war_terrain(imgs)
    terrain.save(out_dir / "war-atlas-terrain.webp", format="WEBP", quality=80, method=6)
    topbar_hero = _compose_topbar_hero(imgs)
    topbar_hero.save(out_dir / "war-topbar-hero.webp", format="WEBP", quality=84, method=6)

    # 2) 캔버스·UI용 개별 스프라이트 (투명 알파 보존)
    sprites: dict[str, tuple[Image.Image, int]] = {
        "compass-rose.webp": (imgs["compass_rose"].convert("RGBA").resize((240, 240), Image.Resampling.LANCZOS), 84),
        "corner-decor.webp": (imgs["corner_decor"].convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS), 88),
        "crest-conquerors.webp": (_fit_square(imgs["crest_conquerors"], 96, pad=2, alpha_cutoff=36), 90),
        "logo-conquerors.webp": (_trim_logo(imgs["logo_conquerors"], 480), 88),
        "icon-bloodmoon.webp": (_fit_square(imgs["icon_bloodmoon"], 64, pad=4), 90),
        "icon-shield.webp": (_fit_square(imgs["icon_shield"], 64, pad=4), 90),
        "icon-faction-castles.webp": (_fit_square(imgs["icon_faction_castles"], 64, pad=6), 90),
        "castle-emblem.webp": (imgs["castle_emblem"].convert("RGBA").resize((88, 88), Image.Resampling.LANCZOS), 88),
        "node-frame-normal.webp": (imgs["node_frame_normal"].convert("RGBA").resize((128, 128), Image.Resampling.LANCZOS), 86),
        "node-frame-citadel.webp": (imgs["node_frame_citadel"].convert("RGBA").resize((128, 128), Image.Resampling.LANCZOS), 86),
        "node-shield-bg.webp": (imgs["node_shield_bg"].convert("RGBA").resize((128, 128), Image.Resampling.LANCZOS), 84),
        "crown-ezomyte.webp": (imgs["crown_ezomyte"].convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS), 88),
        "crown-maraketh.webp": (imgs["crown_maraketh"].convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS), 88),
        "crown-karui.webp": (imgs["crown_karui"].convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS), 88),
        "siege-badge.webp": (_make_crimson_siege_badge(imgs["siege_attack"]), 88),
        "portrait-ezomyte.webp": (_crop_portrait_banner(imgs["portrait_ezomyte"]), 84),
        "portrait-maraketh.webp": (_crop_portrait_banner(imgs["portrait_maraketh"]), 84),
        "portrait-karui.webp": (_crop_portrait_banner(imgs["portrait_karui"]), 84),
        "portrait-neutral.webp": (_crop_portrait_banner(imgs["portrait_neutral"]), 84),
    }

    for fname, (img, quality) in sprites.items():
        img.save(out_dir / fname, format="WEBP", quality=quality, method=6)

    total_bytes = 0
    print(f"추출 완료: {out_dir}")
    for p in sorted(out_dir.glob("*.webp")):
        sz = p.stat().st_size
        total_bytes += sz
        print(f"  - {p.name:28s} {sz / 1024:6.1f} KB")
    print(f"총 WebP 크기: {total_bytes / 1024:.1f} KB")


if __name__ == "__main__":
    main()
