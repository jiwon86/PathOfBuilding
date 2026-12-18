// PoE 인게임 캐릭터 페이퍼돌 장비창 · 공식 아이템 아트워크 · 마우스 호버 정통 PoE 툴팁 · 룬 소켓 편집 탭

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ClipboardPaste, Copy, Crosshair, Download, Hammer, Loader2, Monitor, Search, Shield, Swords, Trash2, X } from "lucide-react";
import { DOWNLOAD_ROUTE_PATH, isWindowsDesktopBrowser } from "../desktopApp";
import { equipmentSlotLabel } from "../equipmentSlots";
import { api, formatApiError } from "../api";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { PresetControls } from "./PresetControls";
import type {
  BuildState,
  CharacterRuneChoice,
  ItemModRollPatch,
  ItemRollLine,
  ItemRollSection,
  ItemSocketEntry,
  ItemSummary,
  PresetScope,
  SelectPresetRequest,
  SlotBaseEntry,
  SlotCompareEntry,
  SlotEntry,
  SlotMeta,
  SlotRuneEntry,
  WeaponSetNumber,
} from "../types";
import { usePoeKeywords } from "./PoeKeywords";
import {
  Poe2RuneSocketOverlay,
  PoeItemTooltip,
  PoeRuneTooltip,
  type PlayerRequirementContext,
  type Poe2RuneHoverTarget,
  type Poe2RuneSocketSlot,
  type UniqueRollEditorProps,
} from "./PoeTooltip";
import { clampRollFraction, rollLineKey } from "./uniqueRollMath";
import { ItemCompareModal, useItemTextPaste } from "./ItemCompareModal";
import { ItemCraftWorkbench } from "./ItemCraftWorkbench";
import { resolveInitialRarity } from "./craftWorkbenchHelpers";
import { SlotSilhouette } from "./SlotSilhouette";
import { TabDetailSurface, useCompactTooltipSheet, useCompactWorkspace } from "./TabDetailSurface";
import {
  UniqueVariantPicker,
  hasConfigurableVariants,
  type UniqueVariantSelection,
} from "./UniqueVariantPicker";

// 일반 슬롯의 아이템 후보만 게임별로 공유한다. 빌드의 보조무기·주얼 장착 조건은 캐시에 넣지 않는다.
type SlotCatalogue = Pick<Awaited<ReturnType<typeof api.slotBases>>, "bases" | "uniques">;
const slotCatalogues = new Map<string, SlotCatalogue>();
const SLOT_PREVIEW_DELAY_MS = 150;

const MAIN_HAND_SLOTS: Record<WeaponSetNumber, string> = {
  1: "Weapon 1",
  2: "Weapon 1 Swap",
  3: "Weapon 1 Set 3",
};
const OFF_HAND_SLOTS: Record<WeaponSetNumber, string> = {
  1: "Weapon 2",
  2: "Weapon 2 Swap",
  3: "Weapon 2 Set 3",
};
const isMainHandWeaponSlot = (slotName: string) =>
  slotName === "Weapon 1" || slotName === "Weapon 1 Swap" || slotName === "Weapon 1 Set 3";
const isOffHandWeaponSlot = (slotName: string) =>
  slotName === "Weapon 2" || slotName === "Weapon 2 Swap" || slotName === "Weapon 2 Set 3";
// 배포 전 저장된 세션·스냅샷(kind="equipment")에서도 프로스페로의 동전 슬롯을 안전하게 식별한다.
const isCoinSlot = (slot?: SlotEntry | null): boolean =>
  Boolean(slot && (slot.kind === "coin" || slot.name.startsWith("Prospero's Coin")));

interface Props {
  visible?: boolean;
  readOnly?: boolean;
  state: BuildState;
  busy: boolean;
  initialSlot?: string | null;
  onConsumeInitialSlot?: () => void;
  onFocusTreeNode?: (nodeId: number) => void;
  onRefreshState: (next: BuildState) => void;
  onChangeWeaponSet?: (ws: WeaponSetNumber) => void;
  onSelectPreset?: (body: SelectPresetRequest) => void;
  onOpenPresetManager?: (scope: PresetScope) => void;
  onOpenCraftSimulator?: (slot?: string, baseName?: string) => void;
  onError: (msg: string) => void;
}

const CHAR_RUNE_SLOT_LABELS_KO: Record<string, string> = {
  "Helmet Rune #1": "투구 문신 #1",
  "Body Armour Rune #1": "갑옷 문신 #1",
  "Body Armour Rune #2": "갑옷 문신 #2",
  "Gloves Rune #1": "장갑 문신 #1",
  "Boots Rune #1": "장화 문신 #1",
};

function characterRuneSlotLabel(slotName: string, isKo: boolean): string {
  if (isKo) return CHAR_RUNE_SLOT_LABELS_KO[slotName] ?? slotName;
  return slotName.replace(" Rune ", " ");
}

function rarityClass(rarity?: string): string {
  const r = (rarity || "").toUpperCase();
  if (r === "UNIQUE" || r === "RELIC") return "is-unique";
  if (r === "RARE") return "is-rare";
  if (r === "MAGIC") return "is-magic";
  if (r === "NORMAL") return "is-normal";
  return "is-empty";
}

function miniSocketColor(color: string): string {
  const c = color.toUpperCase();
  if (c === "R") return "color-str";
  if (c === "G") return "color-dex";
  if (c === "B") return "color-int";
  if (c === "A") return "color-abyss";
  return "color-white";
}

const OFFHAND_GEAR_TYPES = new Set([
  "Shield",
  "Buckler",
  "Focus",
  "Quiver",
  "Sceptre",
]);

function isOffhandGearType(itemType?: string | null): boolean {
  if (!itemType) return false;
  if (OFFHAND_GEAR_TYPES.has(itemType)) return true;
  const lower = itemType.toLowerCase();
  return (
    lower.includes("shield") ||
    lower.includes("buckler") ||
    lower.includes("focus") ||
    lower.includes("quiver") ||
    lower.includes("sceptre")
  );
}

const ITEM_TYPE_SHORT_KO: Record<string, string> = {
  "One Handed Axe": "한손 도끼",
  "Two Handed Axe": "양손 도끼",
  "One Handed Mace": "한손 철퇴",
  "Two Handed Mace": "양손 철퇴",
  "One Handed Sword": "한손 검",
  "Two Handed Sword": "양손 검",
  "Thrusting One Handed Sword": "자검",
  Claw: "클로",
  Dagger: "단검",
  Wand: "마법봉",
  Sceptre: "셉터",
  Spear: "창",
  Flail: "도리깨",
  Bow: "활",
  Crossbow: "석궁",
  Staff: "지팡이",
  Quarterstaff: "육척봉",
  Shield: "방패",
  Buckler: "버클러",
  Focus: "집중구",
  Quiver: "화살통",
};

function translateDualWieldReasonKo(meta?: SlotMeta | null): string {
  if (!meta) return "";
  switch (meta.reasonCode) {
    case "giants_blood_required":
      return "양손 근접 무기를 쌍수 장착하려면 거인의 피(Giant's Blood) 핵심 노드가 필요합니다.";
    case "two_handed_main_hand":
      return "주무기에 양손 무기가 장착되어 보조무기 쌍수 장착이 불가합니다.";
    case "off_hand_gear_only":
      return "현재 주무기는 방패·집중구·셉터·화살통 등 보조장비만 함께 장착할 수 있습니다.";
    default:
      break;
  }
  const reason = meta.reason;
  if (!reason) return "";
  const lower = reason.toLowerCase();
  if (lower.includes("giant")) {
    return "양손 근접 무기를 쌍수 장착하려면 거인의 피(Giant's Blood) 핵심 노드가 필요합니다.";
  }
  if (lower.includes("two") || lower.includes("2h") || lower.includes("bow") || lower.includes("staff")) {
    return "주무기에 양손 무기가 장착되어 보조무기 쌍수 장착이 불가합니다.";
  }
  if (lower.includes("unarmed") || lower.includes("empty")) {
    return "주무기가 비어 있어 보조무기 단독 쌍수 상태는 활성화되지 않습니다.";
  }
  return reason;
}

function itemRuneCacheKey(
  sessionId: string,
  slotName: string,
  item?: ItemSummary | null,
): string {
  return `${sessionId}:${slotName}:${item?.id ?? ""}:${item?.name ?? ""}:${item?.baseName ?? ""}`;
}

// 비선택 슬롯의 룬 메타데이터가 캐시되기 전에도 즉시 효과를 보여주기 위해 item.runeModifiers에서 안전하게 추론
function inferFallbackRuneLines(
  item: ItemSummary | null | undefined,
  runeName: string | null,
  socketIndex?: number,
): string[] {
  if (!runeName || !item?.runeModifiers?.length) return [];
  const mods = item.runeModifiers;
  const filled: Array<{ idx: number; name: string }> = [];
  (item.runes ?? []).forEach((r, idx) => {
    if (r && r !== "None") filled.push({ idx, name: r });
  });
  if (filled.length <= 1) return mods;
  if (filled.every((f) => f.name === runeName)) {
    if (mods.length % filled.length === 0) {
      return mods.slice(0, mods.length / filled.length);
    }
    return Array.from(new Set(mods));
  }
  if (mods.length === filled.length) {
    const ord =
      typeof socketIndex === "number"
        ? filled.findIndex((f) => f.idx === socketIndex)
        : filled.findIndex((f) => f.name === runeName);
    if (ord >= 0) return [mods[ord]];
  }
  return [];
}

// PoE2 인게임 룬 소켓 상한(예외·타락 포함 6칸). 비정상/손상 데이터로 UI가 무한 증식하지 않도록 방어한다.
const MAX_POE2_UI_RUNE_SOCKETS = 6;

function buildRuneSocketSlots(item?: ItemSummary | null): Poe2RuneSocketSlot[] {
  if (!item) return [];
  const rawRunes = item.runes ?? [];
  const rawIcons = item.runeIcons ?? [];
  const count = Math.min(
    MAX_POE2_UI_RUNE_SOCKETS,
    Math.max(item.runeSockets ?? 0, rawRunes.length),
  );
  if (count <= 0) return [];
  return Array.from({ length: count }, (_, idx) => {
    const rName = rawRunes[idx];
    const filled = Boolean(rName && rName !== "None");
    return {
      name: filled ? rName : null,
      iconUrl: filled ? rawIcons[idx] ?? null : null,
    };
  });
}

function buildInitialRollDrafts(rollLines?: ItemRollLine[]): Record<string, number> {
  const drafts: Record<string, number> = {};
  for (const rl of rollLines ?? []) {
    drafts[rollLineKey(rl.section, rl.index)] = clampRollFraction(rl.range);
  }
  return drafts;
}

function useUniqueRollDraftState(item: ItemSummary | null | undefined, scopeKey: string) {
  const rollLines = item?.rollLines;
  const syncSig = useMemo(
    () =>
      `${scopeKey}::${item?.id ?? ""}::${item?.raw ?? ""}::${
        rollLines?.map((r) => `${r.section}:${r.index}:${r.range}`).join("|") ?? ""
      }`,
    [scopeKey, item?.id, item?.raw, rollLines],
  );
  const [drafts, setDrafts] = useState<Record<string, number>>(() =>
    buildInitialRollDrafts(rollLines),
  );

  useEffect(() => {
    setDrafts(buildInitialRollDrafts(rollLines));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncSig]);

  const dirty = useMemo(
    () =>
      Boolean(
        rollLines?.some((rl) => {
          const rk = rollLineKey(rl.section, rl.index);
          const val = drafts[rk] ?? rl.range;
          return Math.abs(clampRollFraction(val) - clampRollFraction(rl.range)) > 1e-4;
        }),
      ),
    [rollLines, drafts],
  );

  const handleChange = useCallback((section: ItemRollSection, index: number, range: number) => {
    setDrafts((prev) => ({
      ...prev,
      [rollLineKey(section, index)]: clampRollFraction(range),
    }));
  }, []);

  const handlePresetAll = useCallback(
    (range: number) => {
      const nextFrac = clampRollFraction(range);
      const next: Record<string, number> = {};
      for (const rl of rollLines ?? []) {
        next[rollLineKey(rl.section, rl.index)] = nextFrac;
      }
      setDrafts(next);
    },
    [rollLines],
  );

  const handleReset = useCallback(() => {
    setDrafts(buildInitialRollDrafts(rollLines));
  }, [rollLines]);

  const buildPatch = useCallback(
    (): ItemModRollPatch[] =>
      (rollLines ?? []).map((rl) => ({
        section: rl.section,
        index: rl.index,
        range: clampRollFraction(drafts[rollLineKey(rl.section, rl.index)] ?? rl.range),
      })),
    [rollLines, drafts],
  );

  return { drafts, dirty, handleChange, handlePresetAll, handleReset, buildPatch };
}

// PoE1 장비 슬롯 위 미니어처 소켓·링크 오버레이
const MiniSocketOverlay: React.FC<{ sockets: ItemSocketEntry[] }> = ({ sockets }) => {
  if (!sockets.length) return null;
  return (
    <div className="doll-socket-overlay" aria-hidden="true">
      {sockets.slice(0, 6).map((s, idx) => {
        const linked = idx > 0 && sockets[idx - 1].group === s.group;
        return (
          <React.Fragment key={idx}>
            {idx > 0 && linked && <span className="doll-socket-link" />}
            <span className={`doll-socket-dot ${miniSocketColor(s.color)}`} />
          </React.Fragment>
        );
      })}
    </div>
  );
};

export const ItemsTab: React.FC<Props> = ({
  visible = true,
  readOnly = false,
  state,
  busy,
  initialSlot,
  onConsumeInitialSlot,
  onFocusTreeNode,
  onRefreshState,
  onChangeWeaponSet,
  onSelectPreset,
  onOpenPresetManager,
  onOpenCraftSimulator,
  onError,
}) => {
  const { lang, isKo, t } = useI18n();
  const useLocalizedPack = isKo || (lang === "ja" && state.game === "poe2");
  const { translateItemName, translateStatLine } = useGameI18n();
  const compact = useCompactWorkspace();
  const compactTooltip = useCompactTooltipSheet();
  const [inspectorOpen, setInspectorOpen] = useState(Boolean(initialSlot));
  const inspectSlot = visible && (!compact || inspectorOpen);
  const candidateRequest = useRef(0);

  const rawActiveWs = state.summary.activeWeaponSet ?? state.tree.activeWeaponSet ?? 1;
  const activeWs: WeaponSetNumber = rawActiveWs === 3 ? 3 : rawActiveWs === 2 ? 2 : 1;
  // 다재다능한 대가(#50042)가 실제로 활성화된 경우에만 무기 세트 III 슬롯·전환을 노출한다.
  const weaponSetCount: 2 | 3 =
    state.summary.weaponSetCount === 3 ||
    state.tree.weaponSetCount === 3 ||
    state.tree.points.weaponSetCount === 3
      ? 3
      : 2;
  const showSet3 = state.game === "poe2" && weaponSetCount === 3;
  const [viewingWs, setViewingWs] = useState<WeaponSetNumber>(activeWs);
  const [selectedSlot, setSelectedSlot] = useState<string>(() => initialSlot || "Body Armour");
  const [equipTab, setEquipTab] = useState<"unique" | "base" | "paste">("unique");
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [slotMetaState, setSlotMetaState] = useState<SlotMeta | null>(null);
  const [availableRunes, setAvailableRunes] = useState<{
    sockets: number;
    runes: SlotRuneEntry[];
  }>({ sockets: 0, runes: [] });
  const [slotUniques, setSlotUniques] = useState<
    Array<{
      title: string;
      baseName: string;
      type?: string;
      weaponForm?: string | null;
      iconUrl?: string | null;
    }>
  >([]);
  const [slotBases, setSlotBases] = useState<SlotBaseEntry[]>([]);
  const [uniqueQuery, setUniqueQuery] = useState("");
  const [baseQuery, setBaseQuery] = useState("");
  const [baseRarity, setBaseRarity] = useState<"NORMAL" | "MAGIC" | "RARE">("RARE");
  // 작업대 대상 베이스를 (sessionId, slot)에 동기 바인딩해 슬롯 전환 직후 구 베이스로 잘못 요청되는 레이스를 차단한다.
  const [craftingTarget, setCraftingTarget] = useState<{
    sessionId: string;
    slot: string;
    base: SlotBaseEntry;
  } | null>(null);
  const [offhandFilter, setOffhandFilter] = useState<"all" | "weapon" | "offhand">("all");
  const [pendingUnique, setPendingUnique] = useState<ItemSummary | null>(null);
  const [loadingUniqueKey, setLoadingUniqueKey] = useState<string | null>(null);
  const [copiedRaw, setCopiedRaw] = useState(false);
  const copiedRawTimerRef = useRef<number | null>(null);
  const [rawPaste, setRawPaste] = useState("");
  // 슬롯 붙여넣기 탭에서 덮어쓰기 전 1줄 비교 미리보기 상태
  const [pasteCompare, setPasteCompare] = useState<{
    raw: string;
    loading: boolean;
    error: string | null;
    entry: SlotCompareEntry | null;
  } | null>(null);
  const pasteCompareSeqRef = useRef(0);
  const [targetRuneSockets, setTargetRuneSockets] = useState(0);
  const [runeSelection, setRuneSelection] = useState<string[]>([]);
  const [activeRuneSlotIdx, setActiveRuneSlotIdx] = useState(0);
  const [runeQuery, setRuneQuery] = useState("");
  // 로드 실패한 이미지 URL 기록 (깨진 엑스박스 대신 브론즈 실루엣 폴백)
  const [brokenIcons, setBrokenIcons] = useState<Set<string>>(() => new Set());
  // PoE2 마셜 아티스트(Martial Artist) '룬 기혈(Runic Meridians)' 캐릭터 문신 룬 5칸 편집 상태
  const activeCharRunes =
    state.game === "poe2" && state.characterRunes?.active ? state.characterRunes : null;
  const [selectedCharRuneSlot, setSelectedCharRuneSlot] = useState<string | null>(null);
  const [charRuneQuery, setCharRuneQuery] = useState("");
  const [charRuneChoicesBySlot, setCharRuneChoicesBySlot] = useState<{
    sessionId: string;
    choices: Record<string, CharacterRuneChoice[]>;
  } | null>(null);
  const [charRuneLoading, setCharRuneLoading] = useState(false);

  // 룬 기혈이 해제되거나 세션이 바뀌면 열린 문신 룬 선택기를 정리한다.
  useEffect(() => {
    if (!activeCharRunes) {
      setSelectedCharRuneSlot(null);
      setCharRuneQuery("");
    }
  }, [activeCharRunes]);

  useEffect(() => {
    if (readOnly || !activeCharRunes || !selectedCharRuneSlot) return;
    if (charRuneChoicesBySlot?.sessionId === state.sessionId) return;
    const controller = new AbortController();
    setCharRuneLoading(true);
    void api
      .characterRunes(state.sessionId, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        const map: Record<string, CharacterRuneChoice[]> = {};
        for (const s of res.slots) {
          map[s.name] = s.choices ?? [];
        }
        setCharRuneChoicesBySlot({ sessionId: state.sessionId, choices: map });
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        onError(formatApiError(err, isKo));
      })
      .finally(() => {
        if (!controller.signal.aborted) setCharRuneLoading(false);
      });
    return () => controller.abort();
  }, [activeCharRunes, selectedCharRuneSlot, charRuneChoicesBySlot?.sessionId, state.sessionId, onError]);

  // 아이템 복붙 비교 모달: 버튼으로 열면 빈 입력, 장비 탭에서 Ctrl+V면 붙여넣은 텍스트로 바로 비교
  const [comparePaste, setComparePaste] = useState<{ text: string; seq: number } | null>(null);
  const comparePasteSeq = useRef(0);
  const openItemCompare = (text: string) => {
    comparePasteSeq.current += 1;
    setComparePaste({ text, seq: comparePasteSeq.current });
  };
  useItemTextPaste(openItemCompare, visible && !readOnly);

  // 다재다능한 대가 해제로 무기 세트 III가 비활성화되면 세트 III 보기·선택 슬롯을 활성 세트로 즉시 되돌린다.
  useEffect(() => {
    if (showSet3) return;
    const fallbackWs: 1 | 2 = activeWs === 2 ? 2 : 1;
    if (viewingWs === 3) {
      setViewingWs(fallbackWs);
    }
    if (selectedSlot === "Weapon 1 Set 3") {
      setSelectedSlot(MAIN_HAND_SLOTS[fallbackWs]);
    } else if (selectedSlot === "Weapon 2 Set 3") {
      setSelectedSlot(OFF_HAND_SLOTS[fallbackWs]);
    }
  }, [showSet3, viewingWs, activeWs, selectedSlot]);

  // 패시브 트리 주얼 소켓에서 "장비 탭에서 편집"으로 진입 시 해당 슬롯 자동 선택
  useEffect(() => {
    if (!initialSlot) return;
    setSelectedSlot(initialSlot);
    setInspectorOpen(true);
    setPendingUnique(null);
    onConsumeInitialSlot?.();
  }, [initialSlot, onConsumeInitialSlot]);

  // 장비 슬롯에서 마우스가 멈췄을 때만 여는 읽기 전용 미리보기
  const [hoverInfo, setHoverInfo] = useState<{
    slotName: string;
    item: ItemSummary;
    rect: DOMRect;
  } | null>(null);
  const [hoverPos, setHoverPos] = useState<{ left: number; top: number; visible: boolean }>({
    left: 0,
    top: 0,
    visible: false,
  });
  const hoverTooltipRef = useRef<HTMLDivElement | null>(null);
  const slotPreviewTimer = useRef<number | null>(null);
  const dollRuneTarget = useRef<Poe2RuneHoverTarget | null>(null);
  const { hasOpenPopups, hasOpenPopupsRef } = usePoeKeywords();

  // PoE 2 룬 마우스 호버 플로팅 상세 툴팁 상태 및 슬롯별 룬 메타데이터 캐시
  const slotRuneMetaCacheRef = useRef<Map<string, Map<string, SlotRuneEntry>>>(new Map());
  const runeRequest = useRef<{ key: string; controller: AbortController } | null>(null);
  const [runeHover, setRuneHover] = useState<{
    source: "doll" | "tooltip" | "workbench";
    slotName: string;
    cacheKey: string;
    socketIndex?: number;
    name: string | null;
    iconUrl?: string | null;
    meta?: SlotRuneEntry | null;
    fallbackLines: string[];
    loading: boolean;
    rect: DOMRect;
  } | null>(null);
  const [runeHoverPos, setRuneHoverPos] = useState<{
    left: number;
    top: number;
    visible: boolean;
  }>({ left: 0, top: 0, visible: false });
  const runeTooltipRef = useRef<HTMLDivElement | null>(null);
  const runeTooltipHoveredRef = useRef(false);
  const runeHideTimerRef = useRef<number | null>(null);

  const clearSlotTimer = useCallback(() => {
    if (slotPreviewTimer.current !== null) {
      window.clearTimeout(slotPreviewTimer.current);
      slotPreviewTimer.current = null;
    }
  }, []);

  const cancelSlotPreview = useCallback(() => {
    clearSlotTimer();
    setHoverInfo(null);
    setRuneHover((prev) => (prev?.source === "doll" ? null : prev));
    runeRequest.current?.controller.abort();
  }, [clearSlotTimer]);

  const clearRuneHoverTimer = () => {
    if (runeHideTimerRef.current !== null) {
      window.clearTimeout(runeHideTimerRef.current);
      runeHideTimerRef.current = null;
    }
  };

  useEffect(() => {
    // 중첩 스크롤 영역이나 더 이상 스크롤할 수 없는 곳에서의 휠도 예약을 취소한다.
    const options = { capture: true, passive: true };
    window.addEventListener("wheel", cancelSlotPreview, options);
    window.addEventListener("scroll", cancelSlotPreview, options);
    return () => {
      window.removeEventListener("wheel", cancelSlotPreview, true);
      window.removeEventListener("scroll", cancelSlotPreview, true);
      clearSlotTimer();
      clearRuneHoverTimer();
      runeRequest.current?.controller.abort();
    };
  }, [cancelSlotPreview, clearSlotTimer]);

  useEffect(() => {
    cancelSlotPreview();
  }, [compact, state.slots, cancelSlotPreview]);

  useEffect(() => {
    if (compactTooltip) {
      setRuneHover(null);
    }
  }, [compactTooltip]);

  const scheduleHideRuneHover = () => {
    clearRuneHoverTimer();
    runeHideTimerRef.current = window.setTimeout(() => {
      if (!runeTooltipHoveredRef.current && !hasOpenPopupsRef.current) {
        setRuneHover(null);
      }
    }, 110);
  };

  useEffect(() => {
    if (hasOpenPopups) {
      cancelSlotPreview();
    } else if (!runeTooltipHoveredRef.current) {
      scheduleHideRuneHover();
    }
  }, [hasOpenPopups, cancelSlotPreview]);

  const showFloatingItemTooltip = !compact && Boolean(hoverInfo) && runeHover?.source !== "doll";

  // 플로팅 툴팁 실제 크기를 페인트 전에 측정해 뷰포트 밖으로 잘리지 않게 우측 우선 -> 좌측 반전 배치
  useLayoutEffect(() => {
    if (!showFloatingItemTooltip || !hoverInfo) {
      setHoverPos((p) => (p.visible ? { ...p, visible: false } : p));
      return;
    }
    const el = hoverTooltipRef.current;
    if (!el) return;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const ttW = el.offsetWidth;
    const ttH = el.offsetHeight;
    const gap = 12;
    const margin = 10;
    const r = hoverInfo.rect;

    let left: number;
    if (r.right + gap + ttW + margin <= vw) {
      left = r.right + gap;
    } else if (r.left - gap - ttW >= margin) {
      left = r.left - gap - ttW;
    } else {
      left = Math.max(margin, vw - ttW - margin);
    }

    const centeredTop = r.top + r.height / 2 - ttH / 2;
    const top = Math.round(
      Math.max(margin, Math.min(centeredTop, Math.max(margin, vh - ttH - margin))),
    );

    setHoverPos((prev) =>
      prev.visible && prev.left === Math.round(left) && prev.top === top
        ? prev
        : { left: Math.round(left), top, visible: true },
    );
  }, [hoverInfo, showFloatingItemTooltip]);

  // 룬 호버 플로팅 툴팁 크기를 페인트 전에 측정해 뷰포트 안에서 겹침 없이 배치
  useLayoutEffect(() => {
    if (!runeHover) {
      setRuneHoverPos((p) => (p.visible ? { ...p, visible: false } : p));
      return;
    }
    const el = runeTooltipRef.current;
    if (!el) return;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const ttW = el.offsetWidth;
    const ttH = el.offsetHeight;
    const gap = 10;
    const margin = 10;
    const r = runeHover.rect;

    let left: number;
    if (r.right + gap + ttW + margin <= vw) {
      left = r.right + gap;
    } else if (r.left - gap - ttW >= margin) {
      left = r.left - gap - ttW;
    } else {
      left = Math.max(margin, Math.min(r.left, vw - ttW - margin));
    }

    const centeredTop = r.top + r.height / 2 - ttH / 2;
    const top = Math.round(
      Math.max(margin, Math.min(centeredTop, Math.max(margin, vh - ttH - margin))),
    );

    setRuneHoverPos((prev) =>
      prev.visible && prev.left === Math.round(left) && prev.top === top
        ? prev
        : { left: Math.round(left), top, visible: true },
    );
  }, [runeHover]);

  useEffect(() => {
    setViewingWs(activeWs);
  }, [activeWs]);

  const slotMap = useMemo(() => {
    const m = new Map<string, SlotEntry>();
    for (const s of state.slots) m.set(s.name, s);
    return m;
  }, [state.slots]);

  const playerContext: PlayerRequirementContext = useMemo(
    () => ({
      level: state.summary.level,
      str: typeof state.stats.Str === "number" ? state.stats.Str : undefined,
      dex: typeof state.stats.Dex === "number" ? state.stats.Dex : undefined,
      int: typeof state.stats.Int === "number" ? state.stats.Int : undefined,
    }),
    [state.summary.level, state.stats.Str, state.stats.Dex, state.stats.Int],
  );

  const flaskSlots = useMemo(
    () => state.slots.filter((s) => s.kind === "flask" && (s.active || Boolean(s.item))),
    [state.slots],
  );
  const charmSlots = useMemo(
    () => state.slots.filter((s) => s.kind === "charm" && (s.active || Boolean(s.item))),
    [state.slots],
  );
  // PoE 2 어쌔신 전직 프로스페로의 동전(Prospero's Coin) 2칸
  const coinSlots = useMemo(
    () => state.slots.filter((s) => isCoinSlot(s)),
    [state.slots],
  );
  const showCoinTray = useMemo(
    () =>
      coinSlots.length > 0 &&
      (coinSlots.some((s) => s.active || Boolean(s.item)) ||
        (state.game === "poe2" && state.summary.ascendClassName === "Assassin")),
    [coinSlots, state.game, state.summary.ascendClassName],
  );
  const jewelSlots = useMemo(
    () =>
      state.slots.filter((s) => {
        if (s.kind !== "jewel" && s.kind !== "abyssal") return false;
        if (
          !showSet3 &&
          (s.weaponSet === 3 ||
            s.parent === "Weapon 1 Set 3" ||
            s.parent === "Weapon 2 Set 3" ||
            s.name.includes("Set 3"))
        ) {
          return false;
        }
        return s.active || Boolean(s.item);
      }),
    [state.slots, showSet3],
  );

  const currentSlotEntry = slotMap.get(selectedSlot);
  const craftingBase =
    craftingTarget &&
    craftingTarget.sessionId === state.sessionId &&
    craftingTarget.slot === selectedSlot
      ? craftingTarget.base
      : null;
  const dynamicSlot = /^Weapon 2(?: Swap| Set 3)?$/.test(selectedSlot) || /Jewel Socket/.test(selectedSlot) ||
    currentSlotEntry?.kind === "jewel" || currentSlotEntry?.kind === "abyssal";
  const eligibilityRevision = dynamicSlot ? state.history?.revision ?? JSON.stringify(state.slots) : null;
  const detailSignature = useMemo(() => JSON.stringify([currentSlotEntry, eligibilityRevision]), [currentSlotEntry, eligibilityRevision]);

  // 슬롯 또는 세션이 바뀔 때만 검색/필터 상태 초기화 (장비·룬 장착 후 필터 유지)
  useEffect(() => {
    setOffhandFilter("all");
    setBaseQuery("");
    setUniqueQuery("");
    setRuneQuery("");
    setActiveRuneSlotIdx(0);
    setPendingUnique(null);
    setCraftingTarget(null);
    setLoadingUniqueKey(null);
    setPasteCompare(null);
    pasteCompareSeqRef.current += 1;
    setCopiedRaw(false);
    if (copiedRawTimerRef.current !== null) {
      window.clearTimeout(copiedRawTimerRef.current);
      copiedRawTimerRef.current = null;
    }
  }, [state.sessionId, selectedSlot]);

  useEffect(() => {
    return () => {
      if (copiedRawTimerRef.current !== null) {
        window.clearTimeout(copiedRawTimerRef.current);
        copiedRawTimerRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setDetail(null);
    setAvailableRunes({ sockets: 0, runes: [] });
    setTargetRuneSockets(0);
    setRuneSelection([]);
    setSlotMetaState(null);
    if (readOnly || !inspectSlot) return;
    void api
      .slotDetail(state.sessionId, selectedSlot, signal)
      .then((res) => {
        if (signal.aborted) return;
        setDetail(res.slot);
        setAvailableRunes(res.availableRunes);
        const curItemObj = (res.slot.item ?? null) as ItemSummary | null;
        if (res.availableRunes.runes.length > 0 && curItemObj) {
          const rMap = new Map<string, SlotRuneEntry>();
          for (const entry of res.availableRunes.runes) {
            rMap.set(entry.name, entry);
          }
          slotRuneMetaCacheRef.current.set(
            itemRuneCacheKey(state.sessionId, selectedSlot, curItemObj),
            rMap,
          );
        }
        const detailMeta =
          res.slotMeta ?? ((res.slot as { slotMeta?: SlotMeta | null }).slotMeta ?? null);
        if (detailMeta) setSlotMetaState(detailMeta);
        const curItem = (res.slot.item ?? null) as {
          runes?: string[];
          runeSockets?: number;
          maxRuneSockets?: number;
        } | null;
        const curRunes = curItem?.runes ?? [];
        const maxSock = Math.min(
          MAX_POE2_UI_RUNE_SOCKETS,
          Math.max(
            res.availableRunes.sockets ?? 0,
            curItem?.maxRuneSockets ?? 0,
            curItem?.runeSockets ?? 0,
          ),
        );
        const sockCount = Math.min(Math.max(curItem?.runeSockets ?? 0, curRunes.length), maxSock);
        setTargetRuneSockets(sockCount);
        setRuneSelection(
          sockCount > 0
            ? Array.from({ length: sockCount }, (_, i) => curRunes[i] ?? "None")
            : [],
        );
      })
      .catch((err) => { if (!signal.aborted) onError(formatApiError(err, isKo)); });
    return () => { controller.abort(); ++candidateRequest.current; };
  }, [state.sessionId, selectedSlot, detailSignature, inspectSlot, onError]);

  useEffect(() => {
    setSlotUniques([]);
    setSlotBases([]);
    if (readOnly || !inspectSlot) return;
    const key = `${state.game}:${selectedSlot}`;
    const cached = !dynamicSlot && slotCatalogues.get(key);
    if (cached) {
      setSlotUniques(cached.uniques);
      setSlotBases(cached.bases);
      return;
    }
    const controller = new AbortController();
    void api.slotBases(state.sessionId, selectedSlot, controller.signal).then(({ bases, uniques }) => {
      if (controller.signal.aborted) return;
      if (!dynamicSlot) slotCatalogues.set(key, { bases, uniques });
      setSlotUniques(uniques);
      setSlotBases(bases);
    }).catch((err) => { if (!controller.signal.aborted) onError(formatApiError(err, isKo)); });
    return () => controller.abort();
  }, [state.game, state.sessionId, selectedSlot, dynamicSlot, eligibilityRevision, inspectSlot, onError]);

  const detailItem = (detail?.item ?? null) as ItemSummary | null;
  const mergedSelectedItem: ItemSummary | null = currentSlotEntry?.item
    ? { ...currentSlotEntry.item, ...(detailItem ?? {}) }
    : detailItem;
  const equippedRolls = useUniqueRollDraftState(
    mergedSelectedItem,
    `eq:${state.sessionId}:${selectedSlot}`,
  );
  const pendingRolls = useUniqueRollDraftState(
    pendingUnique,
    `cand:${state.sessionId}:${selectedSlot}:${pendingUnique?.title ?? ""}`,
  );
  // 최신 slotDetail이 현재 슬롯과 일치하고 영문 PoB 원문이 있을 때만 명시적 복사 버튼을 활성화한다.
  const copyableItemRaw =
    currentSlotEntry?.item &&
    detail?.name === selectedSlot &&
    typeof detailItem?.raw === "string" &&
    detailItem.raw.trim().length > 0
      ? detailItem.raw
      : null;
  const activeSlotMeta: SlotMeta | null = slotMetaState ?? currentSlotEntry?.slotMeta ?? null;
  const isOffhandWeaponSlot = isOffHandWeaponSlot(selectedSlot);

  const maxRuneSockets = Math.min(
    MAX_POE2_UI_RUNE_SOCKETS,
    Math.max(
      availableRunes.sockets ?? 0,
      mergedSelectedItem?.maxRuneSockets ?? 0,
      mergedSelectedItem?.runeSockets ?? 0,
    ),
  );

  const runeByName = useMemo(() => {
    const map = new Map<string, SlotRuneEntry>();
    for (const r of availableRunes.runes) {
      map.set(r.name, r);
    }
    return map;
  }, [availableRunes.runes]);

  // 페이퍼돌·아이템 툴팁·룬 작업대 어디서든 룬에 마우스를 올리면 상세 PoE 2 룬 툴팁 표시
  const triggerRuneHover = (opts: {
    source: "doll" | "tooltip" | "workbench";
    slotName: string;
    item?: ItemSummary | null;
    target: Poe2RuneHoverTarget;
    directMeta?: SlotRuneEntry | null;
  }) => {
    if (compactTooltip || hasOpenPopupsRef.current) return;
    clearRuneHoverTimer();
    const { source, slotName, item, target, directMeta } = opts;
    const cacheKey = itemRuneCacheKey(state.sessionId, slotName, item);
    const runeName = target.name && target.name !== "None" ? target.name : null;

    let meta: SlotRuneEntry | null = directMeta ?? null;
    if (!meta && runeName) {
      if (slotName === selectedSlot) {
        meta = runeByName.get(runeName) ?? null;
      }
      if (!meta) {
        meta = slotRuneMetaCacheRef.current.get(cacheKey)?.get(runeName) ?? null;
      }
    }

    const fallbackLines = !meta && runeName
      ? inferFallbackRuneLines(item, runeName, target.socketIndex)
      : [];
    const needsFetch = Boolean(
      state.profile.hasRunes &&
        runeName &&
        !meta &&
        item &&
        slotName !== selectedSlot &&
        !slotRuneMetaCacheRef.current.has(cacheKey),
    );

    setRuneHover({
      source,
      slotName,
      cacheKey,
      socketIndex: target.socketIndex,
      name: runeName,
      iconUrl: target.iconUrl ?? meta?.iconUrl ?? null,
      meta,
      fallbackLines,
      loading: needsFetch,
      rect: target.anchorEl.getBoundingClientRect(),
    });

    if (runeRequest.current?.key !== cacheKey) runeRequest.current?.controller.abort();
    if (needsFetch && (runeRequest.current?.key !== cacheKey || runeRequest.current.controller.signal.aborted)) {
      const controller = new AbortController();
      runeRequest.current = { key: cacheKey, controller };
      void api
        .slotDetail(state.sessionId, slotName, controller.signal)
        .then((res) => {
          if (controller.signal.aborted) return;
          const map = new Map<string, SlotRuneEntry>();
          for (const entry of res.availableRunes.runes) {
            map.set(entry.name, entry);
          }
          slotRuneMetaCacheRef.current.set(cacheKey, map);
          setRuneHover((prev) => {
            if (!prev || prev.cacheKey !== cacheKey || !prev.name) return prev;
            const resolved = map.get(prev.name) ?? null;
            return {
              ...prev,
              meta: resolved,
              iconUrl: prev.iconUrl ?? resolved?.iconUrl ?? null,
              loading: false,
            };
          });
        })
        .catch(() => {
          if (controller.signal.aborted) return;
          setRuneHover((prev) =>
            prev && prev.cacheKey === cacheKey ? { ...prev, loading: false } : prev,
          );
        })
        .finally(() => {
          if (runeRequest.current?.controller === controller) runeRequest.current = null;
        });
    }
  };

  const slotPreviewEvents = (slotName: string, item?: ItemSummary) => ({
    onPointerMove: (event: React.PointerEvent<HTMLElement>) => {
      cancelSlotPreview();
      if (!item || event.pointerType !== "mouse" || event.buttons || hasOpenPopupsRef.current) return;
      if (compact && compactTooltip) return;
      const anchor = event.currentTarget;
      const hit = event.target;
      slotPreviewTimer.current = window.setTimeout(() => {
        slotPreviewTimer.current = null;
        if (!anchor.isConnected || hasOpenPopupsRef.current) return;
        // 슬롯과 그 안의 룬은 같은 대기 시간을 사용한다. 실제 룬에 머문 경우에만 룬을 표시한다.
        const rune = dollRuneTarget.current;
        if (rune && hit instanceof Node && rune.anchorEl.contains(hit)) {
          triggerRuneHover({ source: "doll", slotName, item, target: rune });
        } else if (!compact) {
          setHoverInfo({ slotName, item, rect: anchor.getBoundingClientRect() });
        }
      }, SLOT_PREVIEW_DELAY_MS);
    },
    onPointerLeave: cancelSlotPreview,
    onPointerDown: cancelSlotPreview,
    onPointerCancel: cancelSlotPreview,
  });

  const filteredRunes = useMemo(() => {
    const q = runeQuery.trim().toLowerCase();
    if (!q) return availableRunes.runes;
    return availableRunes.runes.filter((r) => {
      if (r.name.toLowerCase().includes(q) || r.type.toLowerCase().includes(q)) return true;
      if (r.lines.some((l) => l.toLowerCase().includes(q))) return true;
      if (useLocalizedPack) {
        if (translateItemName(state.game, r.name).text.toLowerCase().includes(q)) return true;
        if (r.lines.some((l) => translateStatLine(state.game, l).text.toLowerCase().includes(q))) {
          return true;
        }
      }
      return false;
    });
  }, [availableRunes.runes, runeQuery, useLocalizedPack, state.game, translateItemName, translateStatLine]);

  const handleSetTargetRuneSockets = (count: number) => {
    const clamped = Math.max(0, Math.min(maxRuneSockets, count));
    setTargetRuneSockets(clamped);
    setRuneSelection((prev) => Array.from({ length: clamped }, (_, i) => prev[i] ?? "None"));
    setActiveRuneSlotIdx((prev) => (clamped === 0 ? 0 : Math.min(prev, clamped - 1)));
  };

  const handlePickRuneForActiveSocket = (runeName: string) => {
    if (targetRuneSockets <= 0) {
      if (maxRuneSockets <= 0) return;
      setTargetRuneSockets(1);
      setRuneSelection([runeName]);
      setActiveRuneSlotIdx(0);
      return;
    }
    const idx = Math.max(0, Math.min(activeRuneSlotIdx, targetRuneSockets - 1));
    const next = Array.from({ length: targetRuneSockets }, (_, i) =>
      i === idx ? runeName : runeSelection[i] ?? "None",
    );
    setRuneSelection(next);
    // 다음 빈 소켓이 있으면 자동으로 선택 이동해 연속 장착 편의성 향상
    if (runeName !== "None") {
      const nextEmpty = next.findIndex((r, i) => i > idx && (!r || r === "None"));
      if (nextEmpty >= 0) {
        setActiveRuneSlotIdx(nextEmpty);
      } else {
        const anyEmpty = next.findIndex((r) => !r || r === "None");
        if (anyEmpty >= 0) setActiveRuneSlotIdx(anyEmpty);
      }
    }
  };

  const matchesOffhandFilter = (itemType?: string | null) => {
    if (!isOffhandWeaponSlot || offhandFilter === "all") return true;
    const offGear = isOffhandGearType(itemType);
    return offhandFilter === "offhand" ? offGear : !offGear;
  };

  const filteredUniques = useMemo(() => {
    const q = uniqueQuery.trim().toLowerCase();
    const pool = slotUniques.filter((u) => matchesOffhandFilter(u.type));
    if (!q) return pool.slice(0, 30);
    return pool
      .filter((u) => {
        if (
          u.title.toLowerCase().includes(q) ||
          u.baseName.toLowerCase().includes(q) ||
          (u.type && u.type.toLowerCase().includes(q))
        ) {
          return true;
        }
        if (useLocalizedPack) {
          return (
            translateItemName(state.game, u.title).text.toLowerCase().includes(q) ||
            translateItemName(state.game, u.baseName).text.toLowerCase().includes(q)
          );
        }
        return false;
      })
      .slice(0, 40);
  }, [slotUniques, uniqueQuery, isOffhandWeaponSlot, offhandFilter, useLocalizedPack, state.game, translateItemName]);

  const filteredBases = useMemo(() => {
    const q = baseQuery.trim().toLowerCase();
    const pool = slotBases.filter((b) => matchesOffhandFilter(b.type));
    if (!q) return pool.slice(0, 40);
    return pool
      .filter((b) => {
        const displayBase = b.baseName || b.name;
        if (
          b.name.toLowerCase().includes(q) ||
          displayBase.toLowerCase().includes(q) ||
          b.type.toLowerCase().includes(q)
        ) {
          return true;
        }
        if (useLocalizedPack) {
          const localizedName = translateItemName(state.game, displayBase).text.toLowerCase();
          if (localizedName.includes(q)) return true;
        }
        if (isKo) {
          const koType = (ITEM_TYPE_SHORT_KO[b.type] ?? "").toLowerCase();
          if (koType.includes(q)) return true;
        }
        return false;
      })
      .slice(0, 50);
  }, [slotBases, baseQuery, isOffhandWeaponSlot, offhandFilter, isKo, useLocalizedPack, state.game, translateItemName]);

  const runAction = async (fn: () => Promise<BuildState>) => {
    try {
      const next = await fn();
      onRefreshState(next);
    } catch (err) {
      onError(formatApiError(err, isKo));
    }
  };

  const handleCopyItemRaw = async () => {
    if (!copyableItemRaw) return;
    if (typeof navigator === "undefined" || !navigator.clipboard?.writeText) {
      onError(
        t(
          "브라우저 클립보드 복사를 사용할 수 없습니다.",
          "Clipboard copy is unavailable in this browser.",
        ),
      );
      return;
    }
    try {
      await navigator.clipboard.writeText(copyableItemRaw);
      setCopiedRaw(true);
      if (copiedRawTimerRef.current !== null) {
        window.clearTimeout(copiedRawTimerRef.current);
      }
      copiedRawTimerRef.current = window.setTimeout(() => {
        setCopiedRaw(false);
        copiedRawTimerRef.current = null;
      }, 1800);
    } catch {
      onError(
        t(
          "클립보드에 복사하지 못했습니다. 브라우저 권한을 확인해 주세요.",
          "Could not copy to clipboard. Check browser clipboard permissions.",
        ),
      );
    }
  };

  const slotLabel = (slotName: string) => {
    if (lang !== "ko" && lang !== "ja") return slotName;
    if (slotName.startsWith("Jewel ")) {
      const idx = jewelSlots.findIndex((s) => s.name === slotName);
      const jewelPrefix = lang === "ja" ? "ジュエルソケット" : "주얼 소켓";
      return idx >= 0 ? `${jewelPrefix} #${idx + 1}` : slotName.replace(/^Jewel /, `${jewelPrefix} `);
    }
    return equipmentSlotLabel(slotName, lang);
  };

  // 유니크 검색 목록에서 항목 클릭 시 (title+baseName 쌍으로 Grand Spectrum 3종 구분) 상세·가변 롤·변형 미리보기를 연다.
  // 조회 실패 시 임의 변형 장착을 막기 위해 오류를 명시 보고하고 기존 장비·트리를 보존한다.
  const handleSelectUniqueCandidate = async (title: string, baseName: string) => {
    const key = `${title}:${baseName}`;
    if (busy || loadingUniqueKey) return;
    const request = ++candidateRequest.current;
    setLoadingUniqueKey(key);
    let uniqueItem: ItemSummary;
    try {
      const res = await api.uniqueDetail(state.sessionId, title, baseName);
      if (request !== candidateRequest.current) return;
      uniqueItem = res.item;
    } catch (err) {
      if (request === candidateRequest.current) onError(formatApiError(err, isKo));
      return;
    } finally {
      if (request === candidateRequest.current) setLoadingUniqueKey(null);
    }
    setPendingUnique(uniqueItem);
  };

  // 슬롯 붙여넣기 탭에서 덮어쓰기 전 현재 슬롯과의 DPS/EHP 변화를 비파괴 미리보기로 확인한다.
  const handlePreviewPasteSlot = async () => {
    const raw = rawPaste.trim();
    if (!raw || busy) return;
    const seq = ++pasteCompareSeqRef.current;
    setPasteCompare({ raw: rawPaste, loading: true, error: null, entry: null });
    try {
      const res = await api.compareItemSlots(state.sessionId, {
        raw: rawPaste,
        slots: [selectedSlot],
        expectedRevision: state.history?.revision,
      });
      if (seq !== pasteCompareSeqRef.current) return;
      const entry = res.results.find((r) => r.slot === selectedSlot) ?? res.results[0] ?? null;
      if (!entry) {
        setPasteCompare({
          raw: rawPaste,
          loading: false,
          error: t("이 슬롯에 비교 결과를 생성하지 못했습니다.", "Could not compare against this slot."),
          entry: null,
        });
        return;
      }
      if (!entry.ok) {
        setPasteCompare({
          raw: rawPaste,
          loading: false,
          error:
            entry.errorMessage ||
            t("현재 슬롯에 장착할 수 없는 아이템입니다.", "This item cannot be equipped in the selected slot."),
          entry: null,
        });
        return;
      }
      setPasteCompare({ raw: rawPaste, loading: false, error: null, entry });
    } catch (err) {
      if (seq !== pasteCompareSeqRef.current) return;
      setPasteCompare({
        raw: rawPaste,
        loading: false,
        error: formatApiError(err, isKo),
        entry: null,
      });
    }
  };

  const handleEquipPendingUnique = (selection: UniqueVariantSelection) => {
    if (!pendingUnique) return;
    const title = pendingUnique.title || pendingUnique.name;
    const baseName = pendingUnique.baseName;
    const modRolls = pendingRolls.dirty ? pendingRolls.buildPatch() : undefined;
    void runAction(async () => {
      const next = await api.equipItem(state.sessionId, {
        slot: selectedSlot,
        unique: title,
        ...(baseName ? { baseName } : {}),
        ...selection,
        ...(modRolls?.length ? { modRolls } : {}),
      });
      setPendingUnique(null);
      return next;
    });
  };

  const handleEditEquippedVariant = (selection: UniqueVariantSelection) => {
    if (!mergedSelectedItem?.raw) return;
    void runAction(() =>
      api.equipItem(state.sessionId, {
        slot: selectedSlot,
        raw: mergedSelectedItem.raw,
        ...selection,
      }),
    );
  };

  const handleApplyEquippedRolls = () => {
    if (!mergedSelectedItem?.raw || !mergedSelectedItem.rollLines?.length) return;
    const modRolls = equippedRolls.buildPatch();
    if (!modRolls.length) return;
    void runAction(() =>
      api.equipItem(state.sessionId, {
        slot: selectedSlot,
        raw: mergedSelectedItem.raw,
        modRolls,
      }),
    );
  };

  const equippedRollEditor: UniqueRollEditorProps | undefined =
    !readOnly &&
    Boolean(mergedSelectedItem?.raw) &&
    (mergedSelectedItem?.rollLines?.length ?? 0) > 0
      ? {
          draftRolls: equippedRolls.drafts,
          busy,
          dirty: equippedRolls.dirty,
          applyLabel: t("롤 적용", "Apply Rolls"),
          onChangeRoll: equippedRolls.handleChange,
          onPresetAll: equippedRolls.handlePresetAll,
          onReset: equippedRolls.handleReset,
          onApply: handleApplyEquippedRolls,
        }
      : undefined;

  const pendingRollEditor: UniqueRollEditorProps | undefined =
    !readOnly && (pendingUnique?.rollLines?.length ?? 0) > 0
      ? {
          draftRolls: pendingRolls.drafts,
          busy,
          dirty: pendingRolls.dirty,
          applyLabel: t("이 롤로 장착", "Equip with Rolls"),
          onChangeRoll: pendingRolls.handleChange,
          onPresetAll: pendingRolls.handlePresetAll,
          onReset: pendingRolls.handleReset,
          onApply: hasConfigurableVariants(pendingUnique)
            ? undefined
            : () => handleEquipPendingUnique({}),
        }
      : undefined;

  const markBrokenIcon = (url: string) => {
    setBrokenIcons((prev) => {
      if (prev.has(url)) return prev;
      const next = new Set(prev);
      next.add(url);
      return next;
    });
  };

  const effectiveViewingWs: WeaponSetNumber =
    viewingWs === 3 && !showSet3 ? (activeWs === 2 ? 2 : 1) : viewingWs;

  const handleSelectWeaponSet = (ws: WeaponSetNumber) => {
    setViewingWs(ws);
    if (isMainHandWeaponSlot(selectedSlot)) setSelectedSlot(MAIN_HAND_SLOTS[ws]);
    if (isOffHandWeaponSlot(selectedSlot)) setSelectedSlot(OFF_HAND_SLOTS[ws]);
    if (state.game === "poe2" && onChangeWeaponSet && ws <= weaponSetCount && activeWs !== ws) {
      onChangeWeaponSet(ws);
    }
  };

  const weapon1Name = MAIN_HAND_SLOTS[effectiveViewingWs];
  const weapon2Name = OFF_HAND_SLOTS[effectiveViewingWs];
  const ring3Slot = slotMap.get("Ring 3");
  const showRing3 = Boolean(ring3Slot && (ring3Slot.active || ring3Slot.item));
  const showEmptyMainHandHint = useMemo(() => {
    if (readOnly || state.game !== "poe2") return false;
    if (slotMap.get(weapon1Name)?.item) return false;
    let equippedNonMain = 0;
    for (const s of state.slots) {
      if (
        s.item &&
        s.name !== weapon1Name &&
        s.kind !== "flask" &&
        s.kind !== "charm" &&
        !isCoinSlot(s)
      ) {
        equippedNonMain += 1;
      }
    }
    return equippedNonMain >= 3;
  }, [readOnly, state.game, state.slots, slotMap, weapon1Name]);

  const selectSlot = (slot: string) => {
    cancelSlotPreview();
    ++candidateRequest.current;
    setLoadingUniqueKey(null);
    setPendingUnique(null);
    setRuneHover(null);
    setSelectedSlot(slot);
    // 프로스페로의 동전은 현재 고유 아이템이 없으므로 마법 제작 탭으로 바로 열어준다.
    if (isCoinSlot(slotMap.get(slot)) && equipTab === "unique") {
      setEquipTab("base");
    }
    setInspectorOpen(true);
  };
  const closeInspector = () => {
    ++candidateRequest.current;
    setLoadingUniqueKey(null);
    setPendingUnique(null);
    setInspectorOpen(false);
  };
  const trayKeyDown = (event: React.KeyboardEvent, slot: string) => {
    if (event.target === event.currentTarget && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      selectSlot(slot);
    }
  };

  const renderDollSlot = (slotName: string, areaClass: string, badge?: "ws1" | "ws2" | "ws3") => {
    const entry = slotMap.get(slotName);
    const item = entry?.item;
    const slotMeta = entry?.slotMeta ?? null;
    const isSel = selectedSlot === slotName;
    const runeSlots = state.profile.hasRunes ? buildRuneSocketSlots(item) : [];
    const iconUrl = item?.iconUrl && !brokenIcons.has(item.iconUrl) ? item.iconUrl : null;
    const isOffhandBlockedBy2H =
      !item &&
      isOffHandWeaponSlot(slotName) &&
      slotMeta &&
      !slotMeta.canDualWield &&
      (slotMeta.allowedItemTypes?.length ?? 0) === 0;

    return (
      <button
        type="button"
        key={slotName}
        className={`doll-slot ${areaClass} ${rarityClass(item?.rarity)} ${isSel ? "is-selected" : ""} ${item?.corrupted ? "is-corrupted" : ""} ${iconUrl ? "has-art" : ""} ${slotMeta?.dualWieldActive ? "is-dual-wield" : ""}`}
        onClick={() => selectSlot(slotName)}
        aria-haspopup={compact ? "dialog" : undefined}
        {...slotPreviewEvents(slotName, item)}
      >
        <div className="doll-slot-top">
          <span className="doll-slot-label">{slotLabel(slotName)}</span>
          <span className="doll-slot-badges">
            {slotMeta?.dualWieldActive && (
              <span
                className="slot-dw-badge"
                title={t("쌍수 전투 활성화 중", "Dual Wield Active")}
              >
                {t("쌍수", "DW")}
              </span>
            )}
            {badge && (
              <span
                className={`slot-ws-badge ${badge === "ws1" ? "ws-1" : badge === "ws2" ? "ws-2" : "ws-3"}`}
              >
                {badge === "ws1" ? "I" : badge === "ws2" ? "II" : "III"}
              </span>
            )}
          </span>
        </div>

        {/* 공식 PoE 장비 아트워크 또는 빈 슬롯 브론즈 실루엣 (+ PoE1 젬 소켓 / PoE2 실제 룬 소켓 오버레이) */}
        <div className="doll-art-stage">
          {iconUrl ? (
            <img
              src={iconUrl}
              alt={item?.name ?? slotName}
              className="doll-art-img"
              loading="lazy"
              decoding="async"
              onError={() => markBrokenIcon(iconUrl)}
            />
          ) : (
            <SlotSilhouette
              game={state.game}
              slotName={slotName}
              className={`doll-silhouette ${item ? "is-equipped-fallback" : ""}`}
            />
          )}
          {item?.sockets && item.sockets.length > 0 && (
            <MiniSocketOverlay sockets={item.sockets} />
          )}
          {runeSlots.length > 0 && (
            <Poe2RuneSocketOverlay
              slots={runeSlots}
              size="doll"
              game={state.game}
              onSocketHover={(target) => {
                dollRuneTarget.current = target;
              }}
              onSocketLeave={() => {
                dollRuneTarget.current = null;
              }}
            />
          )}
        </div>

        {/* 하단 아이템명 캡션 */}
        <div className="doll-slot-footer">
          <div className={`doll-slot-item ${item ? `rarity-${item.rarity}` : "is-empty"}`}>
            {item
              ? translateItemName(state.game, item.name).text
              : isOffhandBlockedBy2H
                ? t("양손 무기 사용 중", "2H Equipped")
                : t("비어 있음", "Empty")}
          </div>
        </div>
      </button>
    );
  };

  if (!visible) return null;
  return (
    <div className="items-workbench">
      {/* 좌측: PoE 인게임 캐릭터 페이퍼돌 인벤토리 */}
      <div className="paperdoll-panel">
        <div className="paperdoll-header">
          <div>
            <h4 className="panel-heading">{t("캐릭터 장비창", "Character Equipment")}</h4>
            <span className="paperdoll-sub">
              {readOnly
                ? t(
                    "슬롯 위에 마우스를 올리거나 클릭하면 장착 장비의 상세 툴팁을 확인할 수 있습니다.",
                    "Hover or click any slot to inspect the equipped item's full tooltip.",
                  )
                : compact
                  ? t("슬롯을 탭해 장비를 확인하거나 비교하세요.", "Tap a slot to inspect or compare equipment.")
                  : t(
                      "슬롯 위에 잠시 멈추면 장비 정보를 확인할 수 있습니다. 클릭하면 룬이나 장비를 교체합니다.",
                      "Pause over a slot to preview its item. Click to edit runes or swap gear.",
                    )}
            </span>
          </div>
          <div className="paperdoll-header-controls">
            {!readOnly && (
            <button
              type="button"
              className="btn btn-sm item-cmp-open-btn"
              onClick={() => openItemCompare("")}
              title={t(
                "인게임 Ctrl+Alt+C / Ctrl+C 아이템을 붙여넣어 시세·롤을 판단하고 필요 시 내 빌드와 비교합니다 (장비 탭에서 바로 Ctrl+V 가능)",
                "Paste an in-game item to check price & rolls and optionally compare with your build (or press Ctrl+V on this tab)",
              )}
            >
              <ClipboardPaste size={14} />
              <span>{t("시세 판단 · 비교", "Price Check · Compare")}</span>
            </button>
            )}
            <PresetControls scope="item" presets={state.presets} busy={Boolean(busy)}
              onSelect={onSelectPreset} onManage={onOpenPresetManager} />
            <div className="tree-ws-seg" role="group" aria-label={t("무기 세트 전환", "Weapon Set Switch")}>
              <button
                type="button"
                disabled={busy}
                className={`ws-btn ws-1 ${effectiveViewingWs === 1 ? "active" : ""}`}
                onClick={() => handleSelectWeaponSet(1)}
              >
                <span className="ws-dot ws-1" />
                {t("무기 세트 I", "Set I")}
              </button>
              <button
                type="button"
                disabled={busy}
                className={`ws-btn ws-2 ${effectiveViewingWs === 2 ? "active" : ""}`}
                onClick={() => handleSelectWeaponSet(2)}
              >
                <span className="ws-dot ws-2" />
                {t("무기 세트 II", "Set II")}
              </button>
              {showSet3 && (
                <button
                  type="button"
                  disabled={busy}
                  className={`ws-btn ws-3 ${effectiveViewingWs === 3 ? "active" : ""}`}
                  onClick={() => handleSelectWeaponSet(3)}
                  title={t("무기 세트 III로 전환", "Switch to Weapon Set III")}
                >
                  <span className="ws-dot ws-3" />
                  {t("무기 세트 III", "Set III")}
                </button>
              )}
            </div>
          </div>
        </div>

        {showEmptyMainHandHint && (
          <div className="paperdoll-weapon-hint" role="note">
            <span>
              {t(
                "주무기 슬롯이 비어 있습니다. 외부 가져오기에서 일부 1.0 신규 무기가 누락됐거나 미장착 상태라면, 인게임에서 무기를 복사(Ctrl+C)해 직접 붙여넣을 수 있습니다.",
                "Main hand slot is empty. If an external import omitted a 1.0 weapon or it is unequipped, you can copy it in-game (Ctrl+C) and paste it directly.",
              )}
            </span>
            <button
              type="button"
              className="btn btn-sm paperdoll-weapon-hint-btn"
              disabled={busy}
              onClick={() => {
                selectSlot(weapon1Name);
                setEquipTab("paste");
              }}
            >
              <ClipboardPaste size={12} />
              <span>{t("주무기 붙여넣기", "Paste Weapon")}</span>
            </button>
          </div>
        )}

        {/* 정통 PoE 페이퍼돌 그리드 */}
        <div className="paperdoll-grid">
          {renderDollSlot(
            weapon1Name,
            "area-w1",
            state.game === "poe2"
              ? effectiveViewingWs === 1
                ? "ws1"
                : effectiveViewingWs === 2
                  ? "ws2"
                  : "ws3"
              : undefined,
          )}
          {renderDollSlot("Helmet", "area-helm")}
          {renderDollSlot(
            weapon2Name,
            "area-w2",
            state.game === "poe2"
              ? effectiveViewingWs === 1
                ? "ws1"
                : effectiveViewingWs === 2
                  ? "ws2"
                  : "ws3"
              : undefined,
          )}

          {renderDollSlot("Ring 1", "area-r1")}
          {renderDollSlot("Body Armour", "area-body")}
          {renderDollSlot("Amulet", "area-amulet")}
          {renderDollSlot("Ring 2", "area-r2")}

          {renderDollSlot("Gloves", "area-gloves")}
          {renderDollSlot("Belt", "area-belt")}
          {renderDollSlot("Boots", "area-boots")}
        </div>

        {showRing3 && <div style={{ marginTop: 8 }}>{renderDollSlot("Ring 3", "area-extra")}</div>}

        {/* PoE2 어쌔신 프로스페로의 동전(Prospero's Coin) 트레이 — 장비창 상단(플라스크 위)에 바로 노출 */}
        {showCoinTray && (
          <div
            className="paperdoll-tray"
            aria-label={t("프로스페로의 동전", "Prospero's Coins")}
          >
            <div className="paperdoll-tray-title">
              {t(`프로스페로의 동전 (${coinSlots.length})`, `Prospero's Coins (${coinSlots.length})`)}
            </div>
            <div
              className="tray-grid"
              style={compact ? undefined : { gridTemplateColumns: `repeat(${coinSlots.length}, minmax(0, 1fr))` }}
            >
              {coinSlots.map((slot, idx) => {
                const iconUrl =
                  slot.item?.iconUrl && !brokenIcons.has(slot.item.iconUrl)
                    ? slot.item.iconUrl
                    : null;
                return (
                  <div
                    key={slot.name}
                    className={`tray-slot ${rarityClass(slot.item?.rarity)} ${selectedSlot === slot.name ? "is-selected" : ""} ${!slot.active ? "is-inactive-socket" : ""}`}
                    role="button"
                    tabIndex={0}
                    aria-haspopup={compact ? "dialog" : undefined}
                    onKeyDown={(e) => trayKeyDown(e, slot.name)}
                    onClick={() => selectSlot(slot.name)}
                    {...slotPreviewEvents(slot.name, slot.item)}
                  >
                    <div className="tray-slot-head">
                      <span>{t(`동전 ${idx + 1}`, `Coin ${idx + 1}`)}</span>
                      <span
                        className={`jewel-state-dot ${slot.active ? "is-active" : "is-inactive"}`}
                        title={
                          slot.active
                            ? t("프로스페로의 칼날 할당됨 — 동전 효과 적용 중", "Prospero's Blade allocated — Coin active")
                            : t("프로스페로의 칼날 미할당 — 장착 효과 미반영", "Prospero's Blade unallocated — Coin inactive")
                        }
                      />
                    </div>
                    <div className="tray-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.item?.name ?? slot.name}
                          className="tray-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <SlotSilhouette
                          game={state.game}
                          slotName={slot.name}
                          className="tray-silhouette"
                        />
                      )}
                    </div>
                    <div
                      className={`tray-slot-name ${slot.item ? `rarity-${slot.item.rarity}` : "is-empty"}`}
                    >
                      {slot.item
                        ? translateItemName(state.game, slot.item.name).text
                        : t("비어 있음", "Empty")}
                    </div>
                    {!slot.active && (
                      <div className="jewel-card-meta">
                        {t("프로스페로의 칼날 필요", "Needs Prospero's Blade")}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 플라스크 트레이 */}
        {flaskSlots.length > 0 && (
          <div className="paperdoll-tray">
            <div className="paperdoll-tray-title">
              {t(`플라스크 (${flaskSlots.length})`, `Flasks (${flaskSlots.length})`)}
            </div>
            <div
              className="tray-grid"
              style={compact ? undefined : { gridTemplateColumns: `repeat(${flaskSlots.length}, minmax(0, 1fr))` }}
            >
              {flaskSlots.map((slot, idx) => {
                const iconUrl =
                  slot.item?.iconUrl && !brokenIcons.has(slot.item.iconUrl)
                    ? slot.item.iconUrl
                    : null;
                return (
                  <div
                    key={slot.name}
                    className={`tray-slot ${rarityClass(slot.item?.rarity)} ${selectedSlot === slot.name ? "is-selected" : ""}`}
                    role="button"
                    tabIndex={0}
                    aria-haspopup={compact ? "dialog" : undefined}
                    onKeyDown={(e) => trayKeyDown(e, slot.name)}
                    onClick={() => selectSlot(slot.name)}
                    {...slotPreviewEvents(slot.name, slot.item)}
                  >
                    <div className="tray-slot-head">
                      <span>#{idx + 1}</span>
                      {slot.item && (
                        <input
                          type="checkbox"
                          checked={Boolean(slot.flaskActive)}
                          disabled={busy || readOnly}
                          title={t("전투 계산에 플라스크 활성 반영", "Include flask in calculations")}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => {
                            if (readOnly) return;
                            void runAction(() =>
                              api.setFlaskActive(state.sessionId, slot.name, e.target.checked),
                            );
                          }}
                        />
                      )}
                    </div>
                    <div className="tray-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.item?.name ?? slot.name}
                          className="tray-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <SlotSilhouette
                          game={state.game}
                          slotName={slot.name}
                          className="tray-silhouette"
                        />
                      )}
                    </div>
                    <div
                      className={`tray-slot-name ${slot.item ? `rarity-${slot.item.rarity}` : "is-empty"}`}
                    >
                      {slot.item
                        ? translateItemName(state.game, slot.item.name).text
                        : t("비어 있음", "Empty")}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* PoE2 참(Charm) 트레이 */}
        {charmSlots.length > 0 && (
          <div className="paperdoll-tray">
            <div className="paperdoll-tray-title">
              {t(`참 / 부적 (${charmSlots.length})`, `Charms (${charmSlots.length})`)}
            </div>
            <div
              className="tray-grid"
              style={compact ? undefined : { gridTemplateColumns: `repeat(${charmSlots.length}, minmax(0, 1fr))` }}
            >
              {charmSlots.map((slot, idx) => {
                const iconUrl =
                  slot.item?.iconUrl && !brokenIcons.has(slot.item.iconUrl)
                    ? slot.item.iconUrl
                    : null;
                return (
                  <div
                    key={slot.name}
                    className={`tray-slot ${rarityClass(slot.item?.rarity)} ${selectedSlot === slot.name ? "is-selected" : ""}`}
                    role="button"
                    tabIndex={0}
                    aria-haspopup={compact ? "dialog" : undefined}
                    onKeyDown={(e) => trayKeyDown(e, slot.name)}
                    onClick={() => selectSlot(slot.name)}
                    {...slotPreviewEvents(slot.name, slot.item)}
                  >
                    <div className="tray-slot-head">
                      <span>{t(`참 ${idx + 1}`, `Charm ${idx + 1}`)}</span>
                      {slot.item && (
                        <input
                          type="checkbox"
                          checked={Boolean(slot.flaskActive)}
                          disabled={busy || readOnly}
                          title={t("참 활성 반영", "Activate charm")}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => {
                            if (readOnly) return;
                            void runAction(() =>
                              api.setFlaskActive(state.sessionId, slot.name, e.target.checked),
                            );
                          }}
                        />
                      )}
                    </div>
                    <div className="tray-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.item?.name ?? slot.name}
                          className="tray-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <SlotSilhouette
                          game={state.game}
                          slotName={slot.name}
                          className="tray-silhouette"
                        />
                      )}
                    </div>
                    <div
                      className={`tray-slot-name ${slot.item ? `rarity-${slot.item.rarity}` : "is-empty"}`}
                    >
                      {slot.item
                        ? translateItemName(state.game, slot.item.name).text
                        : t("비어 있음", "Empty")}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 주얼 소켓 아트워크 카드 트레이 (장착 주얼 공식 WebP + 미착용 실루엣 + 부여 노드·반경 상태) */}
        {jewelSlots.length > 0 && (
          <div className="paperdoll-tray">
            <div className="paperdoll-tray-title">
              {t(`주얼 소켓 (${jewelSlots.length})`, `Jewel Sockets (${jewelSlots.length})`)}
            </div>
            <div className="jewel-tray-grid">
              {jewelSlots.map((slot, idx) => {
                const iconUrl =
                  slot.item?.iconUrl && !brokenIcons.has(slot.item.iconUrl)
                    ? slot.item.iconUrl
                    : null;
                const grantedCount =
                  slot.active && slot.item?.grantedNodeIds?.length
                    ? slot.item.grantedNodeIds.length
                    : 0;
                const radiusLabel = slot.active ? slot.item?.jewelRadius?.label : undefined;
                return (
                  <div
                    key={slot.name}
                    role="button"
                    tabIndex={0}
                    className={`tray-slot jewel-card ${rarityClass(slot.item?.rarity)} ${selectedSlot === slot.name ? "is-selected" : ""} ${!slot.active ? "is-inactive-socket" : ""}`}
                    aria-haspopup={compact ? "dialog" : undefined}
                    onClick={() => selectSlot(slot.name)}
                    onKeyDown={(e) => trayKeyDown(e, slot.name)}
                    {...slotPreviewEvents(slot.name, slot.item)}
                  >
                    <div className="tray-slot-head">
                      <span>
                        {slot.kind === "abyssal"
                          ? t(`심연 #${idx + 1}`, `Abyss #${idx + 1}`)
                          : t(`주얼 #${idx + 1}`, `Jewel #${idx + 1}`)}
                      </span>
                      <span
                        className={`jewel-state-dot ${slot.active ? "is-active" : "is-inactive"}`}
                        title={
                          slot.active
                            ? t("패시브 트리에 할당된 활성 소켓", "Allocated & active socket")
                            : t("패시브 트리에 미할당된 비활성 소켓", "Unallocated / inactive socket")
                        }
                      />
                    </div>
                    <div className="tray-art-wrap jewel-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.item?.name ?? slot.name}
                          className="tray-art-img jewel-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <SlotSilhouette
                          game={state.game}
                          slotName={slot.name}
                          className="tray-silhouette"
                        />
                      )}
                    </div>
                    <div
                      className={`tray-slot-name ${slot.item ? `rarity-${slot.item.rarity}` : "is-empty"}`}
                    >
                      {slot.item
                        ? translateItemName(state.game, slot.item.title || slot.item.name).text
                        : t("비어 있음", "Empty")}
                    </div>
                    {(grantedCount > 0 || radiusLabel || !slot.active) && (
                      <div className="jewel-card-meta">
                        {!slot.active
                          ? t("미할당", "Inactive")
                          : grantedCount > 0
                            ? t(`부여 ${grantedCount}`, `Grants ${grantedCount}`)
                            : radiusLabel}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* PoE2 1.0 마셜 아티스트 '룬 기혈(Runic Meridians)' 캐릭터 문신 룬 5칸 (할당 시에만 노출) */}
        {activeCharRunes && (
          <div className="paperdoll-tray char-rune-tray" aria-label={t("룬 기혈 문신 소켓", "Runic Meridians Tattoos")}>
            <div className="paperdoll-tray-title">
              {t(
                `룬 기혈 문신 소켓 (${activeCharRunes.slots.length})`,
                `Runic Meridians Tattoos (${activeCharRunes.slots.length})`,
              )}
            </div>
            <div className="char-rune-grid">
              {activeCharRunes.slots.map((slot) => {
                const iconUrl =
                  slot.iconUrl && !brokenIcons.has(slot.iconUrl) ? slot.iconUrl : null;
                const isSelected = selectedCharRuneSlot === slot.name;
                const runeLabel = slot.rune
                  ? translateItemName(state.game, slot.rune).text
                  : t("비어 있음", "Empty");
                const firstLine = slot.lines.find((ln) => !ln.startsWith("Bonded:")) ?? slot.lines[0];
                return (
                  <button
                    key={slot.name}
                    type="button"
                    className={`tray-slot char-rune-card ${slot.rune ? "is-magic" : "is-empty"} ${isSelected ? "is-selected" : ""}`}
                    onClick={() => {
                      setSelectedCharRuneSlot((prev) => (prev === slot.name ? null : slot.name));
                      setCharRuneQuery("");
                    }}
                  >
                    <div className="tray-slot-head">
                      <span>{characterRuneSlotLabel(slot.name, isKo)}</span>
                    </div>
                    <div className="tray-art-wrap char-rune-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.rune ?? slot.name}
                          className="tray-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <span className="char-rune-empty-glyph" aria-hidden="true">◇</span>
                      )}
                    </div>
                    <div className={`tray-slot-name ${slot.rune ? "rarity-MAGIC" : "is-empty"}`}>
                      {runeLabel}
                    </div>
                    {firstLine && (
                      <div className="char-rune-preview">
                        {useLocalizedPack ? translateStatLine(state.game, firstLine).text : firstLine}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>

            {!readOnly && selectedCharRuneSlot && (() => {
              const currentSlot = activeCharRunes.slots.find((s) => s.name === selectedCharRuneSlot);
              const allChoices =
                charRuneChoicesBySlot?.sessionId === state.sessionId
                  ? charRuneChoicesBySlot.choices[selectedCharRuneSlot] ?? []
                  : [];
              const q = charRuneQuery.trim().toLowerCase();
              const filteredChoices = allChoices.filter((choice) => {
                if (!q) return true;
                const koName = translateItemName(state.game, choice.name).text.toLowerCase();
                if (choice.name.toLowerCase().includes(q) || koName.includes(q)) return true;
                return choice.lines.some((ln) => {
                  const localizedLn = useLocalizedPack ? translateStatLine(state.game, ln).text.toLowerCase() : "";
                  return ln.toLowerCase().includes(q) || localizedLn.includes(q);
                });
              });
              return (
                <div className="char-rune-picker">
                  <div className="char-rune-picker-head">
                    <strong>{characterRuneSlotLabel(selectedCharRuneSlot, isKo)}</strong>
                    <div className="char-rune-picker-actions">
                      {currentSlot?.rune && (
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          disabled={busy}
                          onClick={() =>
                            void runAction(() =>
                              api.setCharacterRune(state.sessionId, {
                                slot: selectedCharRuneSlot,
                                rune: null,
                              }),
                            )
                          }
                        >
                          <Trash2 size={12} /> {t("문신 제거", "Clear")}
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setSelectedCharRuneSlot(null)}
                        aria-label={t("닫기", "Close")}
                      >
                        <X size={12} />
                      </button>
                    </div>
                  </div>
                  <label className="char-rune-search">
                    <Search size={13} />
                    <input
                      type="search"
                      value={charRuneQuery}
                      onChange={(e) => setCharRuneQuery(e.target.value)}
                      placeholder={t("룬 이름·효과 검색…", "Search runes or stats…")}
                    />
                  </label>
                  {charRuneLoading ? (
                    <div className="char-rune-picker-status">
                      <Loader2 size={14} className="spin" />{" "}
                      {t("문신 가능 룬 목록 불러오는 중…", "Loading eligible runes…")}
                    </div>
                  ) : filteredChoices.length === 0 ? (
                    <div className="char-rune-picker-status">
                      {t("조건에 맞는 룬이 없습니다.", "No matching runes.")}
                    </div>
                  ) : (
                    <div className="char-rune-choice-list">
                      {filteredChoices.map((choice) => {
                        const isEquipped = currentSlot?.rune === choice.name;
                        const choiceIcon =
                          choice.iconUrl && !brokenIcons.has(choice.iconUrl)
                            ? choice.iconUrl
                            : null;
                        return (
                          <button
                            key={choice.name}
                            type="button"
                            disabled={busy}
                            className={`char-rune-choice ${isEquipped ? "is-active" : ""}`}
                            onClick={() =>
                              void runAction(() =>
                                api.setCharacterRune(state.sessionId, {
                                  slot: selectedCharRuneSlot,
                                  rune: choice.name,
                                }),
                              )
                            }
                          >
                            {choiceIcon ? (
                              <img
                                src={choiceIcon}
                                alt=""
                                className="char-rune-choice-icon"
                                loading="lazy"
                                onError={() => markBrokenIcon(choiceIcon)}
                              />
                            ) : (
                              <span className="char-rune-empty-glyph" aria-hidden="true">◇</span>
                            )}
                            <span className="char-rune-choice-body">
                              <span className="char-rune-choice-name">
                                {translateItemName(state.game, choice.name).text}
                                {useLocalizedPack &&
                                  translateItemName(state.game, choice.name).text !== choice.name && (
                                    <small> · {choice.name}</small>
                                  )}
                              </span>
                              <span className="char-rune-choice-stats">
                                {choice.lines
                                  .filter((ln) => !ln.startsWith("Bonded:"))
                                  .slice(0, 2)
                                  .map((ln) =>
                                    useLocalizedPack ? translateStatLine(state.game, ln).text : ln,
                                  )
                                  .join(" · ")}
                              </span>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })()}
          </div>
        )}
      </div>

      {/* 우측: 선택 슬롯 통합 아트워크·PoE 툴팁 · 변형 편집 · 룬 소켓 · 장비 교체 작업대 */}
      <TabDetailSurface compact={compact} open={inspectorOpen} label={slotLabel(selectedSlot)} onClose={closeInspector}>
      <div className="item-inspector-panel">
        <div className="item-inspector-head">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            {!mergedSelectedItem && (
              <div className="inspector-art-thumb">
                <SlotSilhouette
                  game={state.game}
                  slotName={selectedSlot}
                  className="inspector-thumb-sil"
                />
              </div>
            )}
            <div>
              <h4 className="panel-heading" style={{ margin: 0 }}>
                {slotLabel(selectedSlot)}
              </h4>
              <span style={{ fontSize: 11, color: "var(--text-muted)" }}>{selectedSlot}</span>
            </div>
          </div>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            {compact && (
              <button type="button" className="drawer-close-btn item-sheet-close" aria-label={t("닫기", "Close")} onClick={closeInspector}>
                <X size={18} />
              </button>
            )}
            {currentSlotEntry?.nodeId !== undefined && onFocusTreeNode && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => onFocusTreeNode(currentSlotEntry.nodeId!)}
                title={t("패시브 트리에서 이 주얼 소켓 위치 보기", "View this jewel socket on the passive tree")}
              >
                <Crosshair size={12} /> {t("트리에서 보기", "Show on Tree")}
              </button>
            )}
            {!readOnly &&
              onOpenCraftSimulator &&
              currentSlotEntry?.item &&
              ["NORMAL", "MAGIC", "RARE"].includes((currentSlotEntry.item.rarity || "").toUpperCase()) && (
                <button
                  type="button"
                  className="btn btn-sm btn-gold"
                  disabled={busy}
                  onClick={() => onOpenCraftSimulator(selectedSlot)}
                  title={t(
                    "현재 장착 중인 이 장비를 복제해 인게임 화폐·징조 크래프팅 시뮬레이터에서 바로 제작하고 재장착합니다",
                    "Clone this equipped item into the In-Game Currency & Omen Crafting Simulator",
                  )}
                >
                  <Hammer size={12} /> {t("인게임 크래프팅", "In-Game Craft")}
                </button>
              )}
            {copyableItemRaw && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => void handleCopyItemRaw()}
                title={t(
                  "이 슬롯의 PoB 영문 원문 텍스트를 클립보드에 복사합니다",
                  "Copy this slot's raw English PoB item text to the clipboard",
                )}
              >
                {copiedRaw ? <Check size={12} /> : <Copy size={12} />}{" "}
                {copiedRaw
                  ? t("복사됨", "Copied")
                  : t("PoB 영문 원문 복사", "Copy PoB Raw")}
              </button>
            )}
            {!readOnly && currentSlotEntry?.item && (
              <button
                type="button"
                className="btn btn-sm btn-danger"
                disabled={busy}
                onClick={() =>
                  void runAction(() => api.unequipItem(state.sessionId, selectedSlot))
                }
              >
                <Trash2 size={12} /> {t("장비 해제", "Unequip")}
              </button>
            )}
          </div>
        </div>

        {/* 보조무기 쌍수(Dual Wield) 상태 배너 */}
        {isOffhandWeaponSlot && activeSlotMeta && (
          <div
            className={`dw-status-banner ${
              activeSlotMeta.dualWieldActive
                ? "is-active"
                : activeSlotMeta.canDualWield
                  ? "is-ready"
                  : "is-locked"
            }`}
          >
            <div className="dw-status-main">
              {activeSlotMeta.dualWieldActive || activeSlotMeta.canDualWield ? (
                <Swords size={13} />
              ) : (
                <Shield size={13} />
              )}
              <strong>
                {activeSlotMeta.dualWieldActive
                  ? t("쌍수 전투 활성화", "Dual Wield Active")
                  : activeSlotMeta.canDualWield
                    ? t("쌍수 장착 가능", "Dual Wield Ready")
                    : t("쌍수 불가 (보조장비 전용)", "Off-Hand Gear Only")}
              </strong>
              {activeSlotMeta.giantsBlood && (
                <span className="dw-giants-pill">
                  {t("거인의 피 적용", "Giant's Blood")}
                </span>
              )}
            </div>
            {(activeSlotMeta.reasonCode ||
              activeSlotMeta.reason ||
              (activeSlotMeta.canDualWield && !activeSlotMeta.dualWieldActive)) && (
              <div className="dw-status-desc">
                {activeSlotMeta.reasonCode || activeSlotMeta.reason
                  ? isKo
                    ? translateDualWieldReasonKo(activeSlotMeta)
                    : activeSlotMeta.reason || activeSlotMeta.reasonCode
                  : t(
                      "아래에서 호환 무기를 검색하거나 베이스 무기를 바로 장착해 쌍수 전투를 활성화하세요.",
                      "Equip a compatible weapon below (unique or base weapon) to activate dual wielding.",
                    )}
              </div>
            )}
          </div>
        )}

        {/* 프로스페로의 동전 미활성(프로스페로의 칼날 미할당) 안내 배너 */}
        {isCoinSlot(currentSlotEntry) && !currentSlotEntry?.active && (
          <div className="dw-status-banner is-locked">
            <div className="dw-status-main" style={{ justifyContent: "space-between", width: "100%" }}>
              <strong>{t("동전 슬롯 비활성", "Coin Slot Inactive")}</strong>
              {onFocusTreeNode && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => onFocusTreeNode(1053)}
                  title={t("패시브 트리에서 프로스페로의 칼날 노드 보기", "View Prospero's Blade on the passive tree")}
                >
                  <Crosshair size={12} /> {t("프로스페로의 칼날 보기", "Show Prospero's Blade")}
                </button>
              )}
            </div>
            <div className="dw-status-desc">
              {t(
                "동전을 미리 제작·장착해 둘 수 있지만, 어쌔신 전직 노드 '프로스페로의 칼날'을 할당해야 스탯 계산에 반영됩니다.",
                "You can pre-craft or equip a Coin here, but you must allocate Assassin's 'Prospero's Blade' for its stats to apply.",
              )}
            </div>
          </div>
        )}

        {/* 장착 아이템 정통 PoE 통합 아트워크 + 툴팁 */}
        {mergedSelectedItem ? (
          <PoeItemTooltip
            game={state.game}
            item={mergedSelectedItem}
            slotName={selectedSlot}
            playerContext={playerContext}
            slotInactive={(currentSlotEntry?.kind === "jewel" || isCoinSlot(currentSlotEntry)) && !currentSlotEntry?.active}
            runeLabel={t("장착된 룬 / 소울코어", "Socketed Runes / Soul Cores")}
            rollEditor={equippedRollEditor}
            onRuneHover={
              state.profile.hasRunes
                ? (target) =>
                    triggerRuneHover({
                      source: "tooltip",
                      slotName: selectedSlot,
                      item: mergedSelectedItem,
                      target,
                    })
                : undefined
            }
            onRuneLeave={state.profile.hasRunes ? scheduleHideRuneHover : undefined}
          />
        ) : (
          <div className="empty-slot-placeholder">
            <SlotSilhouette
              game={state.game}
              slotName={selectedSlot}
              className="empty-slot-art"
            />
            <div>
              {readOnly
                ? t(
                    "이 슬롯에는 장착된 아이템이 없습니다.",
                    "No item equipped in this slot.",
                  )
                : t(
                    "장착된 아이템이 없습니다. 아래에서 유니크를 검색하거나 게임 내 아이템(Ctrl+C)을 붙여넣어 장착하세요.",
                    "No item equipped. Search a unique below or paste in-game Ctrl+C item text to equip.",
                  )}
            </div>
          </div>
        )}

        {/* 장착 중인 고유 주얼·유니크의 변형(과대망상 주요 노드·무로부터 키스톤 등) 인라인 편집 */}
        {!readOnly &&
          mergedSelectedItem &&
          mergedSelectedItem.raw &&
          hasConfigurableVariants(mergedSelectedItem) && (
            <UniqueVariantPicker
              key={`edit:${selectedSlot}:${mergedSelectedItem.id ?? mergedSelectedItem.name}:${mergedSelectedItem.variant ?? ""}:${(mergedSelectedItem.altVariants ?? []).join(",")}`}
              game={state.game}
              item={mergedSelectedItem}
              mode="edit"
              busy={busy}
              onApply={handleEditEquippedVariant}
            />
          )}

        {/* PoE2 인게임 원형 룬 소켓 뚫기 & 비주얼 룬/소울코어 장착 작업대 */}
        {!readOnly && state.profile.hasRunes && mergedSelectedItem?.raw && maxRuneSockets > 0 && (
          <div className="rune-workbench-box">
            <div className="rune-workbench-head">
              <div className="rune-workbench-title">
                {t(
                  `PoE2 룬 / 소울코어 소켓 (${targetRuneSockets}/${maxRuneSockets}칸)`,
                  `PoE2 Rune / Soul Core Sockets (${targetRuneSockets}/${maxRuneSockets})`,
                )}
              </div>
              <div
                className="rune-count-pills"
                role="group"
                aria-label={t("룬 소켓 개수 선택", "Select rune socket count")}
              >
                <span className="rune-count-label">{t("소켓 수", "Sockets")}</span>
                {Array.from({ length: maxRuneSockets + 1 }, (_, n) => (
                  <button
                    key={n}
                    type="button"
                    disabled={busy}
                    className={`rune-count-btn ${targetRuneSockets === n ? "is-active" : ""}`}
                    onClick={() => handleSetTargetRuneSockets(n)}
                  >
                    {n}
                  </button>
                ))}
              </div>
            </div>

            {targetRuneSockets > 0 ? (
              <>
                {/* 장비에 뚫린 각 룬 소켓 슬롯 (클릭하여 편집 대상 소켓 선택 + 실제 룬 이미지 표기) */}
                <div className="rune-wb-socket-strip">
                  {Array.from({ length: targetRuneSockets }, (_, idx) => {
                    const rName = runeSelection[idx] ?? "None";
                    const filled = rName !== "None" && Boolean(rName);
                    const rMeta = filled ? runeByName.get(rName) : undefined;
                    const rIcon =
                      rMeta?.iconUrl ??
                      (filled ? mergedSelectedItem.runeIcons?.[idx] ?? null : null);
                    const safeIcon = rIcon && !brokenIcons.has(rIcon) ? rIcon : null;
                    const isSelectedSocket = activeRuneSlotIdx === idx;
                    return (
                      <div
                        key={idx}
                        className={`rune-wb-slot-card ${isSelectedSocket ? "is-selected" : ""} ${filled ? "is-filled" : "is-empty"}`}
                        role="button"
                        tabIndex={0}
                        onClick={() => setActiveRuneSlotIdx(idx)}
                        onMouseEnter={(e) =>
                          triggerRuneHover({
                            source: "workbench",
                            slotName: selectedSlot,
                            item: mergedSelectedItem,
                            target: {
                              socketIndex: idx,
                              name: filled ? rName : null,
                              iconUrl: safeIcon,
                              anchorEl: e.currentTarget,
                            },
                            directMeta: rMeta ?? null,
                          })
                        }
                        onMouseLeave={scheduleHideRuneHover}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            setActiveRuneSlotIdx(idx);
                          }
                        }}
                      >
                        <div className={`rune-wb-orb ${filled ? "is-filled" : "is-empty"}`}>
                          {safeIcon ? (
                            <img
                              src={safeIcon}
                              alt={rName}
                              className="rune-wb-orb-img"
                              loading="lazy"
                              onError={() => markBrokenIcon(safeIcon)}
                            />
                          ) : filled ? (
                            <span className="poe2-rune-socket-glyph" aria-hidden="true" />
                          ) : (
                            <span className="poe2-rune-socket-pit" aria-hidden="true" />
                          )}
                        </div>
                        <div className="rune-wb-slot-meta">
                          <span className="rune-wb-slot-idx">#{idx + 1}</span>
                          <span className="rune-wb-slot-name">
                            {filled
                              ? translateItemName(state.game, rName).text
                              : t("빈 소켓", "Empty")}
                          </span>
                        </div>
                        {filled && (
                          <button
                            type="button"
                            className="rune-wb-clear-btn"
                            title={t("이 소켓 비우기", "Clear socket")}
                            aria-label={t(`소켓 ${idx + 1} 비우기`, `Clear socket ${idx + 1}`)}
                            onClick={(e) => {
                              e.stopPropagation();
                              const next = [...runeSelection];
                              next[idx] = "None";
                              setRuneSelection(next);
                              setActiveRuneSlotIdx(idx);
                            }}
                          >
                            <X size={11} />
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>

                {/* 실제 룬/소울코어 아이콘과 번역 효과가 보이는 비주얼 피커 */}
                <div className="rune-picker-box">
                  <div className="rune-picker-bar">
                    <span className="rune-picker-target">
                      {t(
                        `소켓 #${Math.min(activeRuneSlotIdx + 1, targetRuneSockets)} 장착 룬 선택`,
                        `Pick Rune for Socket #${Math.min(activeRuneSlotIdx + 1, targetRuneSockets)}`,
                      )}
                    </span>
                    <input
                      className="input-field rune-picker-search"
                      placeholder={t("룬 / 소울코어·효과 검색...", "Search rune or stat...")}
                      value={runeQuery}
                      onChange={(e) => setRuneQuery(e.target.value)}
                    />
                  </div>
                  <div className="rune-picker-list">
                    <button
                      type="button"
                      className={`rune-picker-row is-clear-opt ${(runeSelection[activeRuneSlotIdx] ?? "None") === "None" ? "is-active" : ""}`}
                      onClick={() => handlePickRuneForActiveSocket("None")}
                    >
                      <span className="rune-picker-thumb is-empty">
                        <span className="poe2-rune-socket-pit" aria-hidden="true" />
                      </span>
                      <span className="rune-picker-info">
                        <span className="rune-picker-name">{t("(소켓 비우기)", "(Empty Socket)")}</span>
                        <span className="rune-picker-stat">
                          {t("뚫린 빈 소켓 상태 유지", "Keep socket open without a rune")}
                        </span>
                      </span>
                    </button>
                    {filteredRunes.map((r) => {
                      const rIcon = r.iconUrl && !brokenIcons.has(r.iconUrl) ? r.iconUrl : null;
                      const isCur = runeSelection[activeRuneSlotIdx] === r.name;
                      const koName = translateItemName(state.game, r.name).text;
                      const statLine = r.lines[0]
                        ? translateStatLine(state.game, r.lines[0]).text
                        : "";
                      return (
                        <button
                          key={r.name}
                          type="button"
                          className={`rune-picker-row ${isCur ? "is-active" : ""}`}
                          onClick={() => handlePickRuneForActiveSocket(r.name)}
                          onMouseEnter={(e) =>
                            triggerRuneHover({
                              source: "workbench",
                              slotName: selectedSlot,
                              item: mergedSelectedItem,
                              target: {
                                socketIndex: activeRuneSlotIdx,
                                name: r.name,
                                iconUrl: rIcon,
                                anchorEl: e.currentTarget,
                              },
                              directMeta: r,
                            })
                          }
                          onMouseLeave={scheduleHideRuneHover}
                        >
                          <span className="rune-picker-thumb">
                            {rIcon ? (
                              <img
                                src={rIcon}
                                alt=""
                                loading="lazy"
                                onError={() => markBrokenIcon(rIcon)}
                              />
                            ) : (
                              <span className="poe2-rune-socket-glyph" aria-hidden="true" />
                            )}
                          </span>
                          <span className="rune-picker-info">
                            <span className="rune-picker-name">
                              {koName}
                              {isKo && koName !== r.name && (
                                <span className="rune-picker-en"> ({r.name})</span>
                              )}
                            </span>
                            {statLine && <span className="rune-picker-stat">{statLine}</span>}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </>
            ) : (
              <div className="rune-wb-zero-hint">
                {t(
                  "위 소켓 수 버튼(1~)을 눌러 장비에 룬 소켓을 뚫고 원하는 룬·소울코어를 장착하세요.",
                  "Choose a socket count (1+) above to punch rune sockets into this item.",
                )}
              </div>
            )}

            <button
              type="button"
              className="btn btn-sm btn-gold"
              disabled={busy}
              onClick={() =>
                void runAction(() =>
                  api.equipItem(state.sessionId, {
                    slot: selectedSlot,
                    raw: mergedSelectedItem.raw,
                    runeSockets: targetRuneSockets,
                    runes: Array.from(
                      { length: targetRuneSockets },
                      (_, idx) => runeSelection[idx] || "None",
                    ),
                  }),
                )
              }
            >
              {t("룬 소켓 적용", "Apply Rune Sockets")}
            </button>
          </div>
        )}

        {/* 장비 교체 서브탭 (유니크 검색 | 베이스 무기/장비 | Ctrl+C 텍스트 붙여넣기) */}
        {!readOnly && (
        <div className="equip-switcher">
          <div className="equip-switcher-tabs is-three-col">
            <button
              type="button"
              className={`equip-sub-tab ${equipTab === "unique" ? "active" : ""}`}
              onClick={() => {
                setCraftingTarget(null);
                setEquipTab("unique");
              }}
            >
              <Search size={12} /> {t("유니크 검색", "Uniques")}
            </button>
            <button
              type="button"
              className={`equip-sub-tab ${equipTab === "base" ? "active" : ""}`}
              onClick={() => setEquipTab("base")}
            >
              <Hammer size={12} /> {t("베이스 제작", "Craft Base")}
            </button>
            <button
              type="button"
              className={`equip-sub-tab ${equipTab === "paste" ? "active" : ""}`}
              onClick={() => {
                setCraftingTarget(null);
                setEquipTab("paste");
              }}
            >
              <ClipboardPaste size={12} /> {t("Ctrl+C 붙여넣기", "Paste Ctrl+C")}
            </button>
          </div>

          {/* 보조무기 슬롯 전용 카테고리 필터 (전체 / 쌍수 무기 / 방패·집중구·셉터·화살통) */}
          {isOffhandWeaponSlot && equipTab !== "paste" && !(equipTab === "base" && craftingBase) && (
            <div
              className="offhand-cat-filter"
              role="group"
              aria-label={t("보조무기 유형 필터", "Off-hand category filter")}
            >
              <button
                type="button"
                className={`offhand-cat-btn ${offhandFilter === "all" ? "is-active" : ""}`}
                onClick={() => setOffhandFilter("all")}
              >
                {t("전체", "All")}
              </button>
              <button
                type="button"
                className={`offhand-cat-btn ${offhandFilter === "weapon" ? "is-active" : ""}`}
                disabled={activeSlotMeta ? !activeSlotMeta.canDualWield : false}
                onClick={() => setOffhandFilter("weapon")}
              >
                <Swords size={11} /> {t("쌍수 무기", "Dual Wield Weapons")}
              </button>
              <button
                type="button"
                className={`offhand-cat-btn ${offhandFilter === "offhand" ? "is-active" : ""}`}
                onClick={() => setOffhandFilter("offhand")}
              >
                <Shield size={11} /> {t("방패 · 집중구 · 셉터 · 화살통", "Shields / Focus / Quivers")}
              </button>
            </div>
          )}

          {equipTab === "unique" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <input
                className="input-field"
                placeholder={t("유니크 이름 또는 베이스 검색...", "Search unique name or base...")}
                value={uniqueQuery}
                onChange={(e) => setUniqueQuery(e.target.value)}
              />
              <div className="unique-result-list">
                {filteredUniques.length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "8px 4px" }}>
                    {t("이 슬롯에 일치하는 유니크가 없습니다.", "No matching uniques for this slot.")}
                  </div>
                ) : (
                  filteredUniques.map((u) => {
                    const uIcon = u.iconUrl && !brokenIcons.has(u.iconUrl) ? u.iconUrl : null;
                    const uKey = `${u.title}:${u.baseName}`;
                    const isLoadingThis = loadingUniqueKey === uKey;
                    const isPendingMatch =
                      pendingUnique?.title === u.title &&
                      (!pendingUnique?.baseName || pendingUnique.baseName === u.baseName);
                    return (
                      <button
                        type="button"
                        key={uKey}
                        className={`unique-result-row ${isPendingMatch ? "is-selected" : ""}`}
                        disabled={busy || Boolean(loadingUniqueKey)}
                        onClick={() => void handleSelectUniqueCandidate(u.title, u.baseName)}
                      >
                        <span className="unique-row-left">
                          <span className="unique-thumb-box">
                            {uIcon ? (
                              <img
                                src={uIcon}
                                alt=""
                                loading="lazy"
                                onError={() => markBrokenIcon(uIcon)}
                              />
                            ) : (
                              <SlotSilhouette
                                game={state.game}
                                slotName={selectedSlot}
                                className="unique-thumb-sil"
                              />
                            )}
                          </span>
                          <span className="rarity-UNIQUE" style={{ fontWeight: 700 }}>
                            {translateItemName(state.game, u.title).text}
                          </span>
                          {isLoadingThis && <Loader2 size={12} className="spin" />}
                        </span>
                        <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {translateItemName(state.game, u.baseName).text}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>

              {/* 고유 주얼·유니크 선택 시 데스크톱·모바일 공통 미리보기·가변 롤·변형 피커 노출 */}
              {pendingUnique && (
                <TabDetailSurface compact={compact} label={t("장비 비교", "Compare equipment")} onClose={() => setPendingUnique(null)}>
                  <div
                    className="equipment-comparison"
                    style={
                      !compact
                        ? {
                            marginTop: 8,
                            padding: 10,
                            border: "1px solid var(--border)",
                            borderRadius: 6,
                            background: "rgba(12, 11, 16, 0.72)",
                            display: "flex",
                            flexDirection: "column",
                            gap: 8,
                          }
                        : undefined
                    }
                  >
                    <div className="drawer-head">
                      <strong className="drawer-title">
                        {compact
                          ? `${t("장비 비교", "Compare equipment")} · ${slotLabel(selectedSlot)}`
                          : `${t("장착 전 미리보기", "Preview Before Equipping")} · ${slotLabel(selectedSlot)}`}
                      </strong>
                      <button type="button" className="drawer-close-btn" aria-label={t("비교 닫기", "Close comparison")} onClick={() => setPendingUnique(null)}>
                        <X size={18} />
                      </button>
                    </div>
                    {compact && (mergedSelectedItem ? (
                      <details>
                        <summary>{t("현재 장비", "Equipped")} · {translateItemName(state.game, mergedSelectedItem.name).text}</summary>
                        <PoeItemTooltip game={state.game} item={mergedSelectedItem} slotName={selectedSlot} playerContext={playerContext} />
                      </details>
                    ) : <p>{t("현재 비어 있는 슬롯", "Currently empty slot")}</p>)}
                    {compact && <h4>{t("교체 후보", "Candidate")}</h4>}
                    <PoeItemTooltip
                      game={state.game}
                      item={pendingUnique}
                      slotName={selectedSlot}
                      playerContext={playerContext}
                      rollEditor={pendingRollEditor}
                    />
                  </div>
                  {hasConfigurableVariants(pendingUnique) ? (
                    <UniqueVariantPicker
                      key={`new:${selectedSlot}:${pendingUnique.title}:${pendingUnique.baseName ?? ""}`}
                      game={state.game}
                      item={pendingUnique}
                      mode="new"
                      busy={busy}
                      onApply={handleEquipPendingUnique}
                      onCancel={() => setPendingUnique(null)}
                    />
                  ) : (
                    <div style={{ display: "flex", justifyContent: "flex-end", gap: 6, marginTop: 8 }}>
                      {!compact && (
                        <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setPendingUnique(null)}>
                          {t("취소", "Cancel")}
                        </button>
                      )}
                      <button type="button" className="btn btn-gold compare-equip" disabled={busy} onClick={() => handleEquipPendingUnique({})}>
                        {t("이 슬롯에 장착", "Equip to Slot")}
                      </button>
                    </div>
                  )}
                </TabDetailSurface>
              )}
            </div>
          ) : equipTab === "base" ? (
            craftingBase ? (
              <ItemCraftWorkbench
                key={`${state.sessionId}:${selectedSlot}:${craftingBase.name}`}
                state={state}
                slotName={selectedSlot}
                slotLabel={slotLabel(selectedSlot)}
                base={craftingBase}
                initialRarity={resolveInitialRarity(craftingBase, baseRarity)}
                playerContext={playerContext}
                busy={busy}
                onBack={() => setCraftingTarget(null)}
                onEquip={async (craft, expectedRevision) => {
                  await runAction(async () => {
                    const next = await api.equipItem(state.sessionId, {
                      slot: selectedSlot,
                      craft,
                      ...(expectedRevision !== undefined ? { expectedRevision } : {}),
                    });
                    setCraftingTarget(null);
                    return next;
                  });
                }}
              />
            ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div className="base-craft-hint" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                <span>
                  {t(
                    "베이스를 클릭해 한국어 옵션·티어·롤을 조합해 미리보기 후 장착하거나, 우측 버튼으로 빈 베이스를 바로 장착하세요.",
                    "Click a base to open the crafting workbench with affixes, rolls, and DPS/EHP preview, or use Quick Equip for a blank item.",
                  )}
                </span>
                {onOpenCraftSimulator && (
                  <button
                    type="button"
                    className="btn btn-sm btn-gold"
                    onClick={() => onOpenCraftSimulator(undefined, slotBases[0]?.name)}
                  >
                    <Hammer size={12} /> {t("인게임 화폐·징조 시뮬레이터", "In-Game Orb Simulator")}
                  </button>
                )}
              </div>
              <div className="base-equip-controls">
                <input
                  className="input-field"
                  style={{ flex: 1 }}
                  placeholder={t("베이스 무기·장비 이름 또는 종류 검색...", "Search base weapon or gear...")}
                  value={baseQuery}
                  onChange={(e) => setBaseQuery(e.target.value)}
                />
                <div className="base-rarity-seg" role="group" aria-label={t("제작 시작 희귀도", "Starting craft rarity")}>
                  {(["NORMAL", "MAGIC", "RARE"] as const).map((rar) => (
                    <button
                      key={rar}
                      type="button"
                      className={`base-rarity-btn rarity-${rar} ${baseRarity === rar ? "is-active" : ""}`}
                      onClick={() => setBaseRarity(rar)}
                    >
                      {rar === "NORMAL"
                        ? t("일반", "Norm")
                        : rar === "MAGIC"
                          ? t("마법", "Magic")
                          : t("희귀", "Rare")}
                    </button>
                  ))}
                </div>
              </div>
              <div className="unique-result-list">
                {filteredBases.length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "8px 4px" }}>
                    {t("이 슬롯에 장착 가능한 베이스 아이템이 없습니다.", "No compatible base items for this slot.")}
                  </div>
                ) : (
                  filteredBases.map((b) => {
                    const bIcon = b.iconUrl && !brokenIcons.has(b.iconUrl) ? b.iconUrl : null;
                    const koType = isKo ? ITEM_TYPE_SHORT_KO[b.type] ?? b.type : b.type;
                    const displayBase = b.baseName || b.name;
                    const suffix =
                      b.baseName && b.name.length > b.baseName.length && b.name.startsWith(b.baseName)
                        ? b.name.slice(b.baseName.length).trim()
                        : "";
                    const renderedName = isKo
                      ? `${translateItemName(state.game, displayBase).text}${suffix ? ` ${suffix}` : ""}`
                      : b.name;
                    const effectiveRarity = resolveInitialRarity(b, baseRarity);
                    return (
                      <div
                        key={`${b.type}:${b.name}`}
                        className="unique-result-row base-craft-row"
                      >
                        <button
                          type="button"
                          className="base-craft-main"
                          disabled={busy}
                          onClick={() =>
                            setCraftingTarget({
                              sessionId: state.sessionId,
                              slot: selectedSlot,
                              base: b,
                            })
                          }
                        >
                          <span className="unique-row-left">
                            <span className="unique-thumb-box">
                              {bIcon ? (
                                <img
                                  src={bIcon}
                                  alt=""
                                  loading="lazy"
                                  onError={() => markBrokenIcon(bIcon)}
                                />
                              ) : (
                                <SlotSilhouette
                                  game={state.game}
                                  slotName={selectedSlot}
                                  className="unique-thumb-sil"
                                />
                              )}
                            </span>
                            <span className={`rarity-${effectiveRarity}`} style={{ fontWeight: 700 }}>
                              {renderedName}
                            </span>
                          </span>
                          <span className="base-row-type">
                            {koType}
                            {b.levelReq ? ` · Lv.${b.levelReq}` : ""}
                          </span>
                        </button>
                        <span className="base-craft-actions">
                          <button
                            type="button"
                            className="base-quick-equip-btn"
                            disabled={busy}
                            title={t("옵션 없이 빈 베이스 바로 장착", "Quick-equip blank base")}
                            onClick={() =>
                              void runAction(() =>
                                api.equipItem(state.sessionId, {
                                  slot: selectedSlot,
                                  craft: { base: b.name, rarity: effectiveRarity },
                                  ...(state.history?.revision !== undefined
                                    ? { expectedRevision: state.history.revision }
                                    : {}),
                                }),
                              )
                            }
                          >
                            {t("빈 장착", "Quick")}
                          </button>
                        </span>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
            )
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <textarea
                className="textarea-field"
                style={{ minHeight: 140 }}
                placeholder={t(
                  "인게임에서 아이템 위에 마우스를 올리고 Ctrl+C 또는 Ctrl+Alt+C(한글·영문 지원)로 복사한 텍스트를 붙여넣으세요...",
                  "Paste in-game Ctrl+C or Ctrl+Alt+C item text (Korean & English supported)...",
                )}
                value={rawPaste}
                onChange={(e) => {
                  setRawPaste(e.target.value);
                  if (pasteCompare) {
                    pasteCompareSeqRef.current += 1;
                    setPasteCompare(null);
                  }
                }}
              />
              {pasteCompare && pasteCompare.raw === rawPaste && (
                pasteCompare.loading ? (
                  <div style={{ fontSize: 12, color: "var(--text-muted)", display: "flex", alignItems: "center", gap: 6 }}>
                    <Loader2 size={13} className="spin" />
                    <span>{t("현재 슬롯과 변화량 비교 중…", "Comparing against current slot…")}</span>
                  </div>
                ) : pasteCompare.error ? (
                  <div className="error-banner" role="alert" style={{ fontSize: 12 }}>
                    {pasteCompare.error}
                  </div>
                ) : pasteCompare.entry?.delta ? (() => {
                  const d = pasteCompare.entry.delta;
                  const fmtPct = (pct: number | null, flat: number) => {
                    if (typeof pct === "number" && Number.isFinite(pct) && Math.abs(pct) >= 0.05) {
                      return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
                    }
                    if (Math.abs(flat) >= 0.5) {
                      return `${flat >= 0 ? "+" : ""}${Math.round(flat).toLocaleString()}`;
                    }
                    return "0%";
                  };
                  const dpsLabel = fmtPct(d.dpsPct, d.dps);
                  const ehpLabel = fmtPct(d.ehpPct, d.ehp);
                  return (
                    <div
                      role="status"
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        padding: "7px 10px",
                        borderRadius: 4,
                        border: "1px solid rgba(200, 165, 103, 0.35)",
                        background: "rgba(18, 16, 22, 0.85)",
                        fontSize: 12,
                      }}
                    >
                      <span>
                        <strong>{slotLabel(selectedSlot)}</strong>:{" "}
                        <span className={d.dps > 0 ? "delta-pos" : d.dps < 0 ? "delta-neg" : ""}>
                          DPS {dpsLabel}
                        </span>
                        {" · "}
                        <span className={d.ehp > 0 ? "delta-pos" : d.ehp < 0 ? "delta-neg" : ""}>
                          EHP {ehpLabel}
                        </span>
                        {pasteCompare.entry.displaced.length > 0 && (
                          <span style={{ color: "#f6c478", marginLeft: 8 }}>
                            ({t(
                              `${pasteCompare.entry.displaced.map(slotLabel).join(", ")} 해제됨`,
                              `empties ${pasteCompare.entry.displaced.map(slotLabel).join(", ")}`,
                            )})
                          </span>
                        )}
                      </span>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => openItemCompare(rawPaste)}
                      >
                        {t("전체 비교 모달", "Full Compare")}
                      </button>
                    </div>
                  );
                })() : null
              )}
              <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "flex-end", gap: 6 }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={busy || !rawPaste.trim() || Boolean(pasteCompare?.loading)}
                  onClick={() => void handlePreviewPasteSlot()}
                >
                  {pasteCompare?.loading && <Loader2 size={12} className="spin" />}
                  {t("현재 슬롯 비교", "Preview Delta")}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={busy || !rawPaste.trim()}
                  onClick={() => openItemCompare(rawPaste)}
                >
                  <ClipboardPaste size={12} /> {t("시세 · 비교 모달", "Price & Compare")}
                </button>
                <button
                  type="button"
                  className="btn btn-gold btn-sm"
                  disabled={busy || !rawPaste.trim()}
                  onClick={() =>
                    void runAction(async () => {
                      const next = await api.equipItem(state.sessionId, {
                        slot: selectedSlot,
                        raw: rawPaste,
                      });
                      setRawPaste("");
                      setPasteCompare(null);
                      return next;
                    })
                  }
                >
                  {currentSlotEntry?.item
                    ? t("이 슬롯 덮어쓰기 장착", "Overwrite Slot")
                    : t("이 슬롯에 장착", "Equip to Slot")}
                </button>
              </div>
              {isWindowsDesktopBrowser() && (
                <a href={DOWNLOAD_ROUTE_PATH} className="items-desktop-tip">
                  <Monitor size={13} className="items-desktop-tip-icon" aria-hidden="true" />
                  <span className="items-desktop-tip-text">
                    {lang === "ko"
                      ? "인게임에서 Ctrl+D 한 번으로 시세 검색 · 장착 DPS 바로 비교"
                      : lang === "ja"
                        ? "ゲーム内で Ctrl+D を押すだけで相場検索・装備DPS比較"
                        : "Skip pasting — press Ctrl+D in-game for instant price check & DPS compare"}
                  </span>
                  <span className="items-desktop-tip-badge">
                    <Download size={11} aria-hidden="true" />
                    {lang === "ko" ? "Windows 앱" : lang === "ja" ? "Windowsアプリ" : "Windows App"}
                  </span>
                </a>
              )}
            </div>
          )}
        </div>
        )}
      </div>

      </TabDetailSurface>

      {/* 미리보기 안의 키워드 버튼까지 입력을 통과시킨다. 상호작용은 클릭한 슬롯의 상세 패널에서 제공한다. */}
      {showFloatingItemTooltip && hoverInfo && (
        <div inert style={{ display: "contents" }}>
          <PoeItemTooltip
            ref={hoverTooltipRef}
            game={state.game}
            item={hoverInfo.item}
            slotName={hoverInfo.slotName}
            playerContext={playerContext}
            slotInactive={
              slotMap.get(hoverInfo.slotName)?.kind === "jewel" &&
              !slotMap.get(hoverInfo.slotName)?.active
            }
            runeLabel={t("장착된 룬 / 소울코어", "Socketed Runes / Soul Cores")}
            floating
            style={{
              position: "fixed",
              zIndex: 80,
              left: hoverPos.left,
              top: hoverPos.top,
              visibility: hoverPos.visible ? "visible" : "hidden",
              pointerEvents: "none",
            }}
          />
        </div>
      )}

      {/* PoE 2 마우스 호버 플로팅 룬 / 영혼 핵 상세 툴팁 (Portal로 overflow 클리핑 차단) */}
      {!compactTooltip &&
        runeHover &&
        createPortal(
          <div inert={runeHover.source === "doll"} style={{ display: "contents" }}>
            <PoeRuneTooltip
              ref={runeTooltipRef}
              game={state.game}
              name={runeHover.name}
              iconUrl={runeHover.iconUrl}
              meta={runeHover.meta}
              fallbackLines={runeHover.fallbackLines}
              slotLabel={slotLabel(runeHover.slotName)}
              socketIndex={runeHover.socketIndex}
              playerLevel={playerContext.level}
              loading={runeHover.loading}
              onMouseEnter={() => {
                runeTooltipHoveredRef.current = true;
                clearRuneHoverTimer();
              }}
              onMouseLeave={() => {
                runeTooltipHoveredRef.current = false;
                scheduleHideRuneHover();
              }}
              style={{
                left: runeHoverPos.left,
                top: runeHoverPos.top,
                visibility: runeHoverPos.visible ? "visible" : "hidden",
                pointerEvents: runeHover.source === "doll" ? "none" : undefined,
              }}
            />
          </div>,
          document.body,
        )}

      {comparePaste && (
        <ItemCompareModal
          state={state}
          busy={busy}
          pasted={comparePaste}
          slotLabel={slotLabel}
          playerContext={playerContext}
          onEquipped={onRefreshState}
          onClose={() => setComparePaste(null)}
        />
      )}
    </div>
  );
};
