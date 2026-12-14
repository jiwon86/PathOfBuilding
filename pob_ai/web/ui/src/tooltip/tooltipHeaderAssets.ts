// Vite 정적 에셋 그래프를 통해 PoE 1 / PoE 2 실클라이언트 4K 툴팁 헤더 WebP URL을 해석한다.
// 웹(vite build)과 데스크톱 Tauri 오버레이(로컬 dist) 양쪽에서 외부 네트워크 없이 동작한다.

import {
  isRunicEquipmentBase,
  resolveTooltipHeaderKind,
  resolveTooltipHeaderMeta,
  type TooltipHeaderGame,
  type TooltipHeaderKind,
  type TooltipHeaderKindInput,
  type TooltipHeaderLines,
  type TooltipHeaderMetaSpec,
  type TooltipHeaderResolveOptions,
} from "./tooltipHeaderMeta.ts";

export {
  isRunicEquipmentBase,
  resolveTooltipHeaderKind,
  resolveTooltipHeaderMeta,
  type TooltipHeaderGame,
  type TooltipHeaderKind,
  type TooltipHeaderKindInput,
  type TooltipHeaderLines,
  type TooltipHeaderMetaSpec,
  type TooltipHeaderResolveOptions,
};

export interface TooltipHeaderAssetSpec {
  game: TooltipHeaderGame;
  kind: TooltipHeaderKind;
  lines: TooltipHeaderLines;
  runic: boolean;
  left: string;
  middle: string;
  right: string;
  separator: string;
  height: number;
  sideWidth: number;
  middleWidth: number;
  textColor: string;
  subtitleColor: string;
  borderColor: string;
}

// ?no-inline으로 소형 WebP가 JS 청크에 base64 인라인되지 않게 분리해 실제 표시되는 변형만 로드한다.
const ASSET_URLS = import.meta.glob<string>(
  "../assets/tooltip-headers/**/*.webp",
  { eager: true, query: "?no-inline", import: "default" },
);

function lookupUrl(relPath: string): string {
  const url = ASSET_URLS[`../assets/tooltip-headers/${relPath}`];
  if (!url) {
    throw new Error(`Missing bundled tooltip header asset: ${relPath}`);
  }
  return url;
}

/** 게임·아이템 유형·줄 수·룬 여부에 대응하는 실클라이언트 헤더/구분선 URL과 치수를 반환한다. */
export function resolveTooltipHeaderAssets(
  game: TooltipHeaderGame,
  kind: TooltipHeaderKind,
  opts?: TooltipHeaderResolveOptions,
): TooltipHeaderAssetSpec {
  const meta = resolveTooltipHeaderMeta(game, kind, opts);
  return {
    game: meta.game,
    kind: meta.kind,
    lines: meta.lines,
    runic: meta.runic,
    left: lookupUrl(meta.leftPath),
    middle: lookupUrl(meta.middlePath),
    right: lookupUrl(meta.rightPath),
    separator: lookupUrl(meta.separatorPath),
    height: meta.height,
    sideWidth: meta.sideWidth,
    middleWidth: meta.middleWidth,
    textColor: meta.textColor,
    subtitleColor: meta.subtitleColor,
    borderColor: meta.borderColor,
  };
}
