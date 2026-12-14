// 실클라이언트(PoE 1 / PoE 2) 4K 툴팁 헤더·구분선 메타데이터 및 경로 해석기.
// 에셋 import가 없는 순수 TS 모듈이므로 Node 단위 테스트와 경량 오버레이 번들 모두에서 안전하다.

import {
  isRunicEquipmentBase,
  resolveTooltipHeaderKind,
  type TooltipHeaderGame,
  type TooltipHeaderKind,
  type TooltipHeaderKindInput,
  type TooltipHeaderLines,
} from "./runicEquipment.ts";

export {
  isRunicEquipmentBase,
  resolveTooltipHeaderKind,
  type TooltipHeaderGame,
  type TooltipHeaderKind,
  type TooltipHeaderKindInput,
  type TooltipHeaderLines,
};

export interface TooltipHeaderResolveOptions {
  lines?: TooltipHeaderLines;
  runic?: boolean;
}

export interface TooltipHeaderMetaSpec {
  game: TooltipHeaderGame;
  kind: TooltipHeaderKind;
  lines: TooltipHeaderLines;
  runic: boolean;
  /** src/assets/tooltip-headers/ 기준 상대 경로 */
  leftPath: string;
  middlePath: string;
  rightPath: string;
  separatorPath: string;
  /** CSS 기준 렌더 높이(px) 및 3-slice 가로 치수(px, 원본 4K 비율과 정확히 일치) */
  height: number;
  sideWidth: number;
  middleWidth: number;
  /** 아이템 유형별 인게임 텍스트·부제·테두리 색상 */
  textColor: string;
  subtitleColor: string;
  borderColor: string;
}

interface PaletteEntry {
  textColor: string;
  subtitleColor: string;
  borderColor: string;
}

const PALETTE: Record<TooltipHeaderKind, PaletteEntry> = {
  normal: {
    textColor: "#dfd4be",
    subtitleColor: "#a8a49c",
    borderColor: "#555459",
  },
  magic: {
    textColor: "#8888ff",
    subtitleColor: "#8888e0",
    borderColor: "#4b6fb8",
  },
  rare: {
    textColor: "#ffff77",
    subtitleColor: "#e6e27c",
    borderColor: "#9c863b",
  },
  unique: {
    textColor: "#df823b",
    subtitleColor: "#cc7a3d",
    borderColor: "#af6025",
  },
  foil: {
    textColor: "#82d99b",
    subtitleColor: "#6ec488",
    borderColor: "#5a946b",
  },
  gem: {
    textColor: "#22c1b8",
    subtitleColor: "#7ec8c2",
    borderColor: "#2c7a74",
  },
  currency: {
    textColor: "#e6cb94",
    subtitleColor: "#bda67d",
    borderColor: "#8a7144",
  },
  quest: {
    textColor: "#4ae63a",
    subtitleColor: "#75e36a",
    borderColor: "#3c8c34",
  },
};

const RUNIC_SUPPORTED_KINDS = new Set<TooltipHeaderKind>([
  "normal",
  "magic",
  "rare",
  "unique",
  "foil",
]);

// PoE 1 실클라이언트(UIImages1.txt)에서 2줄 전용 헤더가 존재하는 희귀도
const POE1_DOUBLE_KINDS = new Set<TooltipHeaderKind>(["rare", "unique", "foil"]);

/** 게임·아이템 유형·줄 수·룬 여부에 맞는 실클라이언트 헤더 상대 경로와 3-slice 치수를 계산한다. */
export function resolveTooltipHeaderMeta(
  game: TooltipHeaderGame,
  kind: TooltipHeaderKind,
  opts?: TooltipHeaderResolveOptions,
): TooltipHeaderMetaSpec {
  const lines: TooltipHeaderLines = opts?.lines === "double" ? "double" : "single";
  const runic = Boolean(opts?.runic && game === "poe2" && RUNIC_SUPPORTED_KINDS.has(kind));
  const palette = PALETTE[kind] ?? PALETTE.normal;
  const borderColor = runic ? "#4ea1f2" : palette.borderColor;

  if (game === "poe2") {
    const stem = runic ? `runic-${kind}` : kind;
    // PoE 2 4K 실측: 1줄(71x74 / 79x74), 2줄(104x119 / 112x119) -> PoB2 Tooltip.lua 기준 38px / 58px 비율
    const height = lines === "double" ? 58 : 38;
    const sideWidth = lines === "double" ? 51 : 36;
    const middleWidth = lines === "double" ? 55 : 41;
    return {
      game,
      kind,
      lines,
      runic,
      leftPath: `poe2/${stem}-${lines}-left.webp`,
      middlePath: `poe2/${stem}-${lines}-middle.webp`,
      rightPath: `poe2/${stem}-${lines}-right.webp`,
      separatorPath: `poe2/sep-${kind}.webp`,
      height,
      sideWidth,
      middleWidth,
      textColor: palette.textColor,
      subtitleColor: palette.subtitleColor,
      borderColor,
    };
  }

  // PoE 1 4K 실측: 1줄(63x74), 2줄(96x119 — rare/unique/foil 전용)
  const hasNativeDouble = POE1_DOUBLE_KINDS.has(kind);
  const fileLine: TooltipHeaderLines =
    lines === "double" && hasNativeDouble ? "double" : "single";
  const height =
    fileLine === "double" ? 54 : lines === "double" ? 48 : 38;
  const sideWidth =
    fileLine === "double" ? 44 : lines === "double" ? 41 : 32;
  const middleWidth = sideWidth;

  return {
    game,
    kind,
    lines,
    runic: false,
    leftPath: `poe1/${kind}-${fileLine}-left.webp`,
    middlePath: `poe1/${kind}-${fileLine}-middle.webp`,
    rightPath: `poe1/${kind}-${fileLine}-right.webp`,
    separatorPath: `poe1/sep-${kind}.webp`,
    height,
    sideWidth,
    middleWidth,
    textColor: palette.textColor,
    subtitleColor: palette.subtitleColor,
    borderColor,
  };
}
