// PoE2 인게임 G 스킬창 스타일 풀폭 가로 스킬 보드 + 우측 슬라이드 컨텍스트 젬 드로어 (A+B 결합 · PoE1/PoE2 공용)

import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronRight,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Star,
  Trash2,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import {
  canAddActiveGem,
  findGemPatchProblem,
  findSkillReplacementProblem,
  newSkillGroupPatch,
  resolveGemLevelControls,
  skillGroupReplacement,
  type SkillRequestProblem,
} from "../skillGroups";
import { useGemCompatibility } from "./useGemCompatibility";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { PresetControls } from "./PresetControls";
import type {
  BuildState,
  CompatibleSupportEntry,
  GameCatalogue,
  GemEntry,
  GemSocketColor,
  GemTooltipData,
  PresetScope,
  SelectPresetRequest,
  SkillGroup,
  SkillGemPatch,
  WeaponSetNumber,
} from "../types";
import { usePoeKeywords } from "./PoeKeywords";
import { PoeGemTooltip, type PlayerRequirementContext } from "./PoeTooltip";
import { TabDetailSurface, useCompactWorkspace } from "./TabDetailSurface";

interface Props {
  visible?: boolean;
  readOnly?: boolean;
  initialGroupIndex?: number | null;
  onConsumeInitialGroup?: () => void;
  state: BuildState;
  catalogue: GameCatalogue | null;
  busy: boolean;
  onUpdateSkills: (body: Parameters<typeof api.updateSkills>[1]) => void;
  onPatchGem: (body: SkillGemPatch) => void;
  onSetGroupWeaponSets?: (group: number, weaponSets: WeaponSetNumber[]) => void;
  onSelectPreset?: (body: SelectPresetRequest) => void;
  onOpenPresetManager?: (scope: PresetScope) => void;
  /** 엔진이 거절할 것이 확실해 보내지 않은 스킬 변경의 사유를 알린다. */
  onError?: (message: string) => void;
}

type DrawerMode =
  | { kind: "inspect"; groupIndex: number; gemIdx: number }
  | { kind: "pick-support"; groupIndex: number; replaceIndex?: number }
  | { kind: "add-skill"; replaceGroupIndex?: number };

type LinkKind = "support" | "active";
type LinkCandidate = Omit<CompatibleSupportEntry, "compatible"> & { compatible: boolean | null };

interface HoverGemState {
  key: string;
  tooltip: GemTooltipData;
  iconUrl?: string | null;
  rect: DOMRect;
  loading?: boolean;
  previewError?: string;
}

const SLOT_KO: Record<string, string> = {
  "Body Armour": "갑옷",
  Helmet: "투구",
  Gloves: "장갑",
  Boots: "장화",
  "Weapon 1": "주무기",
  "Weapon 2": "보조무기",
  "Weapon 1 Swap": "주무기 II",
  "Weapon 2 Swap": "보조무기 II",
  "Weapon 1 Set 3": "주무기 III",
  "Weapon 2 Set 3": "보조무기 III",
  Amulet: "목걸이",
  "Ring 1": "반지 1",
  "Ring 2": "반지 2",
  Belt: "허리띠",
};

// PoE1·PoE2 소문자/타이틀케이스 스킬·보조 젬 태그 공식 한국어 매핑 (전수 커버)
const COMPACT_TAG_KO: Record<string, string> = {
  spell: "주문",
  attack: "공격",
  projectile: "투사체",
  fire: "화염",
  cold: "냉기",
  lightning: "번개",
  chaos: "카오스",
  physical: "물리",
  elemental: "원소",
  area: "효과 범위",
  aoe: "효과 범위",
  melee: "근접",
  bow: "활",
  crossbow: "석궁",
  spear: "창",
  quarterstaff: "육척봉",
  minion: "소환수",
  totem: "토템",
  trap: "덫",
  mine: "지뢰",
  brand: "낙인",
  curse: "저주",
  hex: "주술",
  mark: "징표",
  aura: "오라",
  herald: "전령",
  banner: "깃발",
  warcry: "함성",
  guard: "방어",
  duration: "지속시간",
  trigger: "발동",
  persistent: "지속",
  buff: "버프",
  travel: "이동",
  movement: "이동",
  blink: "점멸",
  channelling: "집중 유지",
  chaining: "연쇄",
  slam: "강타",
  strike: "타격",
  meta: "메타",
  vaal: "바알",
  critical: "치명타",
  lineage: "혈통",
  exceptional: "특출",
  awakened: "각성",
  arcane: "비전",
  blessing: "축복",
  link: "연결",
  retaliation: "보복",
  ammunition: "탄약",
  grenade: "수류탄",
  hazard: "위험 지대",
  payoff: "대가",
  remnant: "잔여물",
  shapeshift: "변신",
  command: "지휘",
  conditional: "조건부",
  sustained: "지속 유지",
  stages: "단계",
  storm: "폭풍",
  plant: "식물",
  companion: "동료",
  golem: "골렘",
  nova: "폭발",
  orb: "보주",
  fissure: "균열",
  random_element: "무작위 원소",
  support: "보조",
};

// 내부 플래그·속성 중복 태그는 드로어 태그 칩에서 제외
const HIDDEN_DISPLAY_TAGS = new Set([
  "grants_active_skill",
  "low_max_level",
  "strength",
  "dexterity",
  "intelligence",
]);

function formatTagLabel(tag: string, isKo: boolean): string {
  const key = tag.trim().toLowerCase();
  if (isKo) return COMPACT_TAG_KO[key] ?? tag;
  return key
    .split("_")
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ""))
    .join(" ");
}

function visibleGemTags(
  tags: string[] | undefined,
  isSupport: boolean,
): string[] {
  const filtered = (tags ?? []).filter((raw) => {
    const k = raw.trim().toLowerCase();
    if (!k || HIDDEN_DISPLAY_TAGS.has(k)) return false;
    if (isSupport && (k === "support" || k === "lineage")) return false;
    return true;
  });
  if (filtered.length === 0 && isSupport) {
    return ["support"];
  }
  return filtered.slice(0, 5);
}

const CONFLICT_REASON_KO: Record<string, string> = {
  incompatible: "미호환",
  already_socketed: "장착 중",
  same_family: "동일 계통",
  lineage_limit: "혈통 상한",
};

const CONFLICT_REASON_EN: Record<string, string> = {
  incompatible: "Incompatible",
  already_socketed: "Socketed",
  same_family: "Same Family",
  lineage_limit: "Lineage Cap",
};

function inferGemColor(
  explicitColor: GemSocketColor | undefined,
  gemName: string,
  colorMap: Map<string, GemSocketColor>,
): GemSocketColor {
  if (explicitColor) return explicitColor;
  return colorMap.get(gemName.toLowerCase()) ?? "white";
}

function compactResourceKo(raw: string): string {
  return raw
    .replace(/\bMana\b/g, "마나")
    .replace(/\bLife\b/g, "생명력")
    .replace(/\bSpirit\b/g, "정신력")
    .replace(/\bRage\b/g, "격노");
}

function fallbackGemTooltip(
  gem: {
    name: string;
    support?: boolean;
    color?: GemSocketColor;
    level?: number;
    quality?: number;
    isLineage?: boolean;
    exceptional?: boolean;
    gemFamily?: string[];
    tags?: string[];
    description?: string | null;
    tier?: number | null;
  },
  col: GemSocketColor,
): GemTooltipData {
  return {
    name: gem.name,
    support: Boolean(gem.support),
    color: col,
    isLineage: gem.isLineage,
    exceptional: gem.exceptional,
    gemFamily: gem.gemFamily,
    tier: gem.tier,
    level: gem.level,
    quality: gem.quality,
    tagString: gem.tags && gem.tags.length > 0 ? gem.tags.join(", ") : undefined,
    description: gem.description,
    statSets: [],
  };
}

// 젬 공식 WebP 썸네일 + 로드 실패/부여 스킬 시 속성색 오브 폴백
const GemIconBadge: React.FC<{
  iconUrl?: string | null;
  color: GemSocketColor;
  support?: boolean;
  isLineage?: boolean;
  size?: "sm" | "md" | "lg" | "xl";
  brokenSet: Set<string>;
  onBroken: (url: string) => void;
}> = ({ iconUrl, color, support, isLineage, size = "md", brokenSet, onBroken }) => {
  const validUrl = iconUrl && !brokenSet.has(iconUrl) ? iconUrl : null;
  const tone = isLineage ? "lineage" : color;
  return (
    <span
      className={`gem-icon-badge size-${size} color-${tone} ${support ? "is-support" : "is-active"} ${validUrl ? "has-img" : ""}`}
      aria-hidden="true"
    >
      {validUrl ? (
        <img
          src={validUrl}
          alt=""
          loading="lazy"
          decoding="async"
          draggable={false}
          onError={() => onBroken(validUrl)}
        />
      ) : (
        <span className={`socket-orb ${size === "lg" || size === "xl" ? "lg" : ""} color-${color}`} />
      )}
    </span>
  );
};

export const SkillsTab: React.FC<Props> = ({
  visible = true,
  readOnly = false,
  initialGroupIndex = null,
  onConsumeInitialGroup,
  state,
  catalogue,
  busy,
  onUpdateSkills,
  onPatchGem,
  onSetGroupWeaponSets,
  onSelectPreset,
  onOpenPresetManager,
  onError,
}) => {
  const { lang, isKo, t } = useI18n();
  const useLocalizedPack = isKo || (lang === "ja" && state.game === "poe2");
  const { translateGem } = useGameI18n();
  const compact = useCompactWorkspace();
  const [candidateName, setCandidateName] = useState<string | null>(null);
  const CandidateIcon = compact ? ChevronRight : Plus;

  const [drawer, setDrawer] = useState<DrawerMode | null>(null);
  const [brokenIcons, setBrokenIcons] = useState<Set<string>>(() => new Set());

  // 가이드 본문에서 [[skill:...]] 칩 클릭 시 해당 스킬 그룹의 대표 젬 상세를 즉시 연다.
  useEffect(() => {
    if (initialGroupIndex == null) return;
    const found = state.skills.groups.find((g) => g.index === initialGroupIndex);
    if (found && found.gems.length > 0) {
      setDrawer({ kind: "inspect", groupIndex: found.index, gemIdx: 0 });
    }
    onConsumeInitialGroup?.();
  }, [initialGroupIndex, state.skills.groups, onConsumeInitialGroup]);

  // 드로어 검색·필터 상태
  const [searchQuery, setSearchQuery] = useState("");
  const [attrFilter, setAttrFilter] = useState<"all" | GemSocketColor | "lineage">("all");
  const [skillCategory, setSkillCategory] = useState<
    "all" | "spell" | "attack" | "minion" | "buff"
  >("all");
  const [compatibleOnly, setCompatibleOnly] = useState(true);

  const [linkKind, setLinkKind] = useState<LinkKind | "auto">("auto");
  const [rowLimit, setRowLimit] = useState(80);

  // 후보 젬 온디맨드 툴팁 클라이언트 캐시
  const previewCacheRef = useRef<
    Map<string, { tooltip: GemTooltipData; iconUrl?: string | null }>
  >(new Map());
  const previewRequest = useRef<{ key: string; timer: number | null; controller: AbortController } | null>(null);
  const cancelPreview = () => {
    const request = previewRequest.current;
    if (!request) return;
    if (request.timer !== null) window.clearTimeout(request.timer);
    request.controller.abort();
    previewRequest.current = null;
  };

  // 마우스 호버 정통 PoE 플로팅 젬 툴팁 + 180ms 호버 브리지
  const [hoverGem, setHoverGem] = useState<HoverGemState | null>(null);
  const [hoverPos, setHoverPos] = useState<{ left: number; top: number; visible: boolean }>({
    left: 0,
    top: 0,
    visible: false,
  });
  const hoverTooltipRef = useRef<HTMLDivElement | null>(null);
  const tooltipHoveredRef = useRef(false);
  const hideTimerRef = useRef<number | null>(null);
  const { hasOpenPopups, hasOpenPopupsRef } = usePoeKeywords();

  const clearHoverTimer = () => {
    if (hideTimerRef.current !== null) {
      window.clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
  };

  const scheduleHideHover = () => {
    clearHoverTimer();
    if (compact) return;
    if (previewRequest.current && previewRequest.current.timer !== null) cancelPreview();
    hideTimerRef.current = window.setTimeout(() => {
      if (!tooltipHoveredRef.current && !hasOpenPopupsRef.current) { cancelPreview(); setHoverGem(null); }
    }, 180);
  };

  useEffect(() => {
    if (!hasOpenPopups && !tooltipHoveredRef.current) {
      scheduleHideHover();
    }
  }, [hasOpenPopups]);

  useEffect(() => () => { clearHoverTimer(); cancelPreview(); }, []);

  useEffect(() => {
    clearHoverTimer();
    cancelPreview();
    setHoverGem(null);
    setCandidateName(null);
  }, [compact]);

  useEffect(() => {
    previewCacheRef.current.clear();
    cancelPreview();
    setDrawer(null);
  }, [state.sessionId, state.game]);

  useEffect(() => {
    if (compact) return;
    const dismiss = () => {
      clearHoverTimer();
      cancelPreview();
      tooltipHoveredRef.current = false;
      setHoverGem(null);
    };
    window.addEventListener("wheel", dismiss, { capture: true, passive: true });
    window.addEventListener("scroll", dismiss, { capture: true, passive: true });
    return () => {
      window.removeEventListener("wheel", dismiss, true);
      window.removeEventListener("scroll", dismiss, true);
    };
  }, [compact]);

  // ESC 키로 우측 컨텍스트 드로어 닫기
  useEffect(() => {
    if (!visible || !drawer) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") setDrawer(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer, visible]);

  // 플로팅 젬 툴팁 뷰포트 경계 자동 정렬 (우측 우선 -> 좌측 반전)
  useLayoutEffect(() => {
    if (!hoverGem) {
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
    const r = hoverGem.rect;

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
  }, [hoverGem]);

  const groups = state.skills.groups;

  const pickGroupIdx = drawer?.kind === "pick-support" ? drawer.groupIndex : null;
  const pickReplaceIdx = drawer?.kind === "pick-support" ? drawer.replaceIndex : undefined;
  const buildVersion = useMemo(() => String(state.history?.revision ?? JSON.stringify(
    groups.map((g) => [g.index, g.enabled, g.gems.map((gem) => [gem.name, gem.enabled])]),
  )), [state.history?.revision, groups]);
  const compat = useGemCompatibility(state.sessionId, visible ? pickGroupIdx : null, pickReplaceIdx, buildVersion);
  const compatData = compat.result?.status === "ready" ? compat.result.data : undefined;
  const compatReason = compatData?.reason;
  const compatLoading = pickGroupIdx !== null && !compat.result;
  const activeGems = useMemo(() => (catalogue?.gems ?? []).filter(
    (gem) => canAddActiveGem(gem, state.game, state.summary.level),
  ), [catalogue, state.game, state.summary.level]);
  const activeLinks = useMemo(() => {
    const links = compatData?.compatibleActives ?? [];
    if (!links.length || state.game === "poe1") return links;
    const names = new Set(activeGems.map((gem) => gem.name));
    return links.filter((gem) => names.has(gem.name));
  }, [compatData, activeGems, state.game]);
  const defaultToActives = compatReason === "no_active_skill" && !compatData?.supports.length &&
    activeLinks.some((gem) => gem.compatible);
  const supportLane = compatData?.acceptsActiveGems !== true ||
    (linkKind === "auto" ? !defaultToActives : linkKind === "support");
  const manualCatalogue = !compatibleOnly && supportLane &&
    (compat.result?.status === "failed" || compatReason === "no_active_skill");

  useEffect(() => {
    clearHoverTimer();
    cancelPreview();
    setCandidateName(null);
    setHoverGem(null);
  }, [compat.key, linkKind, drawer]);

  const playerContext: PlayerRequirementContext = useMemo(
    () => ({
      level: state.summary.level,
      str: typeof state.stats.Str === "number" ? state.stats.Str : undefined,
      dex: typeof state.stats.Dex === "number" ? state.stats.Dex : undefined,
      int: typeof state.stats.Int === "number" ? state.stats.Int : undefined,
    }),
    [state.summary.level, state.stats.Str, state.stats.Dex, state.stats.Int],
  );

  const gemCatalogueMap = useMemo(() => {
    const colorMap = new Map<string, GemSocketColor>();
    const entryMap = new Map<string, GameCatalogue["gems"][number]>();
    for (const g of catalogue?.gems ?? []) {
      const k = g.name.toLowerCase();
      entryMap.set(`${g.support ? "support" : "active"}:${k}`, g);
      if (g.color) colorMap.set(k, g.color);
    }
    return { colorMap, entryMap };
  }, [catalogue]);

  const markBrokenIcon = (url: string) => {
    setBrokenIcons((prev) => {
      if (prev.has(url)) return prev;
      const next = new Set(prev);
      next.add(url);
      return next;
    });
  };

  const equippedCatalogueEntry = (gem: GemEntry) => gemCatalogueMap.entryMap.get(
    `${gem.support ? "support" : "active"}:${gem.name.toLowerCase()}`,
  );

  // 부여 스킬(isGem === false)도 서버가 공식 SkillIcons에서 확인한 gem.iconUrl은 그대로 표시하되,
  // 일반 소켓 젬 카탈로그의 동명 젬 아이콘으로 잘못 폴백하지 않도록 차단한다.
  const resolveGemIcon = (gem: GemEntry): string | null =>
    gem.isGem === false
      ? gem.iconUrl || null
      : gem.iconUrl || equippedCatalogueEntry(gem)?.iconUrl || null;

  const resolveEquippedTooltip = (gem: GemEntry): GemTooltipData => {
    if (gem.tooltip) return gem.tooltip;
    const cat = equippedCatalogueEntry(gem);
    const col = inferGemColor(gem.color, gem.name, gemCatalogueMap.colorMap);
    return fallbackGemTooltip(
      {
        name: gem.name,
        support: gem.support,
        color: col,
        level: gem.level,
        quality: gem.quality,
        isLineage: gem.isLineage ?? cat?.isLineage,
        exceptional: gem.exceptional,
        gemFamily: gem.gemFamily ?? cat?.gemFamily,
        tags: cat?.tags,
        description: cat?.description,
        tier: cat?.tier,
      },
      col,
    );
  };

  const triggerEquippedHover = (gem: GemEntry, el: HTMLElement) => {
    if (compact || hasOpenPopupsRef.current) return;
    clearHoverTimer();
    cancelPreview();
    setHoverGem(null);
    const key = `eq:${gem.name}:${gem.level}:${gem.quality}`;
    previewRequest.current = { key, controller: new AbortController(), timer: window.setTimeout(() => {
      previewRequest.current = null;
      setHoverGem({ key, tooltip: resolveEquippedTooltip(gem), iconUrl: resolveGemIcon(gem),
        rect: el.getBoundingClientRect() });
    }, 160) };
  };

  const triggerCandidateHover = (
    cand: {
      name: string;
      support: boolean;
      color?: GemSocketColor;
      iconUrl?: string | null;
      isLineage?: boolean;
      gemFamily?: string[];
      tags?: string[];
      description?: string | null;
      tier?: number | null;
    },
    el: HTMLElement,
  ) => {
    if (hasOpenPopupsRef.current) return;
    clearHoverTimer();
    const cacheKey = `cand:${state.sessionId}:${state.game}:${state.summary.level}:${cand.name}:0:${cand.support ? 1 : 0}`;
    if (previewRequest.current?.key === cacheKey) return;
    cancelPreview();
    const rect = el.getBoundingClientRect();
    const controller = new AbortController();
    const request = { key: cacheKey, controller, timer: null as number | null };
    previewRequest.current = request;
    const load = () => {
      request.timer = null;
      const cached = previewCacheRef.current.get(cacheKey);
      if (cached) {
        previewRequest.current = null;
        setHoverGem({ key: cacheKey, ...cached, rect, loading: false });
        return;
      }
      const col = inferGemColor(cand.color, cand.name, gemCatalogueMap.colorMap);
      setHoverGem({ key: cacheKey, tooltip: fallbackGemTooltip({ ...cand, quality: 0 }, col),
        iconUrl: cand.iconUrl ?? null, rect, loading: true });
      void api.gemTooltip(state.sessionId, {
        name: cand.name, quality: 0, support: cand.support,
      }, controller.signal).then((res) => {
        if (controller.signal.aborted) return;
        const entry = { tooltip: res.tooltip, iconUrl: res.iconUrl ?? cand.iconUrl ?? null };
        previewCacheRef.current.set(cacheKey, entry);
        setHoverGem((prev) => prev?.key === cacheKey ? { ...prev, ...entry, loading: false } : prev);
      }).catch((err) => {
        if (!controller.signal.aborted) setHoverGem((prev) => prev?.key === cacheKey
          ? { ...prev, loading: false, previewError: formatApiError(err, isKo) } : prev);
      }).finally(() => { if (previewRequest.current === request) previewRequest.current = null; });
    };
    // 터치 상세는 즉시 연다. 마우스로 목록을 훑을 때는 160ms 머문 후보만 서버에 요청한다.
    if (compact) load();
    else { setHoverGem(null); request.timer = window.setTimeout(load, 160); }
  };

  // 엔진이 거절할 것이 확실한 요청(가져온 빌드의 미지원 젬, 젬 없는 그룹)은 보내지 않고 원인과 해결 방법을 알린다.
  const describeSkillProblem = (problem: SkillRequestProblem): string => {
    if (problem.kind === "unresolved_gem") {
      const trimmedName = problem.gemName.trim();
      if (!trimmedName) {
        return t(
          `그룹 ${problem.group}에 이름이 비어 있거나 인식할 수 없는 젬이 있어 스킬 변경을 저장할 수 없습니다. 이 젬을 교체하거나 제거하고, 필요하면 그룹을 삭제하세요.`,
          `Group ${problem.group} contains a blank or unrecognised gem, so skill changes cannot be saved. Replace or remove that gem, or delete the group.`,
        );
      }
      return t(
        `그룹 ${problem.group}의 "${trimmedName}" 젬을 PoB가 인식하지 못해 스킬 변경을 저장할 수 없습니다. 이 젬을 교체하거나 제거하고, 필요하면 그룹을 삭제하세요.`,
        `PoB does not recognise "${trimmedName}" in group ${problem.group}, so skill changes cannot be saved. Replace or remove that gem, or delete the group.`,
      );
    }
    const name = problem.label || `#${problem.group}`;
    return t(
      `젬이 없는 스킬 그룹(${name})이 있어 스킬 변경을 저장할 수 없습니다. 휴지통 버튼으로 이 그룹을 먼저 삭제하세요.`,
      `Skill group ${name} has no gems, so skill changes cannot be saved. Delete that group first.`,
    );
  };

  const sendGroupReplacement = (next: SkillGroup[], mainSocketGroup: number) => {
    const problem = findSkillReplacementProblem(next);
    if (problem) {
      onError?.(describeSkillProblem(problem));
      return;
    }
    onUpdateSkills(skillGroupReplacement(next, mainSocketGroup));
  };

  const sendGemPatch = (patch: SkillGemPatch) => {
    const problem = findGemPatchProblem(groups, patch);
    if (problem) {
      onError?.(describeSkillProblem(problem));
      return;
    }
    onPatchGem(patch);
  };

  const mutateGroup = (groupIndex: number, updater: (grp: SkillGroup) => SkillGroup) => {
    if (readOnly) return;
    const target = groups.find((g) => g.index === groupIndex);
    if (!target || target.source) return;
    const next = groups.map((g) => (g.index === groupIndex ? updater(g) : g));
    sendGroupReplacement(next, state.skills.mainSocketGroup);
  };

  const handleAddNewGroup = (gemName: string) => {
    if (readOnly) return;
    setHoverGem(null);
    setDrawer(null);
    sendGemPatch(newSkillGroupPatch(groups, gemName));
  };

  const handleDeleteGroup = (target: SkillGroup) => {
    if (readOnly || target.source) return;
    const remaining = groups.filter((g) => g.index !== target.index);
    if (drawer && "groupIndex" in drawer && drawer.groupIndex === target.index) {
      setDrawer(null);
    }
    const prevMain = state.skills.mainSocketGroup;
    // 삭제 대상이 주력 그룹 앞이면 인덱스를 1 당기고, 주력 그룹 자체를 삭제한 경우에만 남은 범위로 보정한다.
    const nextMain =
      target.index < prevMain
        ? Math.max(1, prevMain - 1)
        : target.index === prevMain
          ? Math.max(1, Math.min(prevMain, remaining.length))
          : prevMain;
    sendGroupReplacement(remaining, nextMain);
  };

  const openPickSupport = (groupIndex: number, replaceIndex?: number) => {
    if (readOnly) return;
    setSearchQuery("");
    setAttrFilter("all");
    setCompatibleOnly(true);
    setRowLimit(80);
    const target = replaceIndex !== undefined && replaceIndex > 1
      ? groups.find((g) => g.index === groupIndex)?.gems[replaceIndex - 1] : undefined;
    setLinkKind(target?.support === false ? "active" : replaceIndex !== undefined ? "support" : "auto");
    setDrawer({ kind: "pick-support", groupIndex, replaceIndex });
  };

  const openAddSkill = (replaceGroupIndex?: number) => {
    if (readOnly) return;
    setSearchQuery("");
    setAttrFilter("all");
    setSkillCategory("all");
    setDrawer({ kind: "add-skill", replaceGroupIndex });
  };

  const openInspect = (groupIndex: number, gemIdx: number) => {
    setDrawer({ kind: "inspect", groupIndex, gemIdx });
  };

  // PoE2 정신력 점유 계산
  const spiritTotal = Number(state.stats.Spirit ?? 0);
  const spiritUnreserved = Number(state.stats.SpiritUnreserved ?? spiritTotal);
  const spiritReserved = Math.max(0, spiritTotal - spiritUnreserved);
  const spiritPct = spiritTotal > 0 ? Math.min(100, (spiritReserved / spiritTotal) * 100) : 0;

  // 혈통(Lineage) 사용량 (백엔드 집계 우선, 없으면 클라이언트 합산)
  const usedLineage =
    state.skills.usedLineageCount ??
    groups.reduce(
      (acc, g) =>
        acc + (g.enabled ? g.gems.filter((m) => m.enabled && m.isLineage).length : 0),
      0,
    );
  const maxLineage = state.skills.maxLineageCount ?? 1;

  // 수동 선택에서만 전체 보조 젬을 사용한다. 미검증 후보는 호환 판정과 구별한다.
  const filteredLinks = useMemo(() => {
    const source: LinkCandidate[] = manualCatalogue
      ? (catalogue?.gems ?? []).filter((g) => g.support && !g.fromItem && !g.fromTree)
          .map((g) => ({ ...g, compatible: null }))
      : (supportLane ? compatData?.supports ?? [] : activeLinks);
    const q = searchQuery.trim().toLowerCase();
    return source.filter((gem) => {
      if (compatibleOnly && gem.compatible !== true) return false;
      if (attrFilter === "lineage" && !gem.isLineage) return false;
      if (attrFilter !== "all" && attrFilter !== "lineage" &&
          inferGemColor(gem.color, gem.name, gemCatalogueMap.colorMap) !== attrFilter) return false;
      return !q || gem.name.toLowerCase().includes(q) ||
        (useLocalizedPack && translateGem(state.game, gem.name).text.toLowerCase().includes(q)) ||
        Boolean(gem.tags?.some((tag) => tag.toLowerCase().includes(q)));
    });
  }, [manualCatalogue, catalogue, supportLane, compatData, activeLinks, searchQuery, compatibleOnly,
      attrFilter, gemCatalogueMap.colorMap, useLocalizedPack, translateGem, state.game]);

  // 드로어: 액티브 스킬 후보 목록 필터링
  const filteredActiveSkills = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return activeGems
      .filter((g) => {
        if (attrFilter !== "all" && attrFilter !== "lineage") {
          const col = inferGemColor(g.color, g.name, gemCatalogueMap.colorMap);
          if (col !== attrFilter) return false;
        }
        if (skillCategory !== "all") {
          const tags = new Set((g.tags ?? []).map((x) => x.toLowerCase()));
          if (skillCategory === "spell" && !tags.has("spell")) return false;
          if (skillCategory === "attack" && !tags.has("attack")) return false;
          if (skillCategory === "minion" && !tags.has("minion") && !tags.has("totem")) return false;
          if (
            skillCategory === "buff" &&
            !tags.has("aura") &&
            !tags.has("herald") &&
            !tags.has("buff") &&
            !tags.has("persistent") &&
            !tags.has("warcry")
          ) {
            return false;
          }
        }
        if (!q) return true;
        if (g.name.toLowerCase().includes(q)) return true;
        if (useLocalizedPack && translateGem(state.game, g.name).text.toLowerCase().includes(q)) return true;
        return false;
      })
      .slice(0, 80);
  }, [activeGems, searchQuery, attrFilter, skillCategory, gemCatalogueMap.colorMap, useLocalizedPack, state.game, translateGem]);

  // 스킬 바 1줄 요약 메타데이터 (태그 + 비용/점유 + 시전시간)
  const activeBadge = (gem: GemEntry) => {
    const tags = [gem.tooltip?.gemType ?? "", ...(gem.tooltip?.tagString ?? "").split(","),
      ...(equippedCatalogueEntry(gem)?.tags ?? [])].map((tag) => tag.trim().toLowerCase());
    if (tags.includes("mark")) return t("징표", "Mark");
    if (tags.includes("curse") || tags.includes("hex")) return t("저주", "Curse");
    return t("액티브", "Active");
  };

  const formatLeadMeta = (lead: GemEntry | undefined): string => {
    if (!lead) return "";
    const parts: string[] = [];
    const tt = lead.tooltip;
    if (tt?.tagString) {
      const tags = tt.tagString
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean)
        .slice(0, 3)
        .map((tag) => formatTagLabel(tag, isKo));
      if (tags.length > 0) parts.push(tags.join(" · "));
    }
    const props = tt?.properties;
    if (props?.reservation) {
      parts.push(
        isKo
          ? `점유 ${compactResourceKo(props.reservation)}`
          : `Res ${props.reservation}`,
      );
    } else if (props?.cost) {
      parts.push(isKo ? compactResourceKo(props.cost) : props.cost);
    }
    if (props?.instant) {
      parts.push(isKo ? "즉시" : "Instant");
    } else if (props?.castTime && props.castTime > 0) {
      parts.push(`${props.castTime.toFixed(2)}${isKo ? "초" : "s"}`);
    }
    return parts.join("  ·  ");
  };

  // 현재 inspect 중인 그룹 & 젬 해석
  const inspectedGroup =
    drawer?.kind === "inspect" ? groups.find((g) => g.index === drawer.groupIndex) : undefined;
  const inspectedGem =
    drawer?.kind === "inspect" && inspectedGroup
      ? inspectedGroup.gems[drawer.gemIdx]
      : undefined;

  const canEditInspected = Boolean(!readOnly && inspectedGroup && (!inspectedGroup.source ||
    (state.game === "poe2" && !inspectedGroup.noSupports && drawer?.kind === "inspect" &&
      drawer.gemIdx > 0 && inspectedGem?.support)));

  // 장착 젬 툴팁·카탈로그의 maxLevel을 반영해 레벨 상한과 빠른 프리셋 버튼을 계산한다.
  const inspectedCatalogueEntry = inspectedGem ? equippedCatalogueEntry(inspectedGem) : undefined;
  const inspectedCatalogueMaxLevel =
    inspectedCatalogueEntry && "maxLevel" in inspectedCatalogueEntry
      ? (inspectedCatalogueEntry as { maxLevel?: number | null }).maxLevel
      : undefined;
  const inspectedLevelControls = inspectedGem
    ? resolveGemLevelControls(inspectedGem, inspectedCatalogueMaxLevel)
    : { maxLevel: 30, presets: [1, 18, 20, 21] };

  const pickTargetGroup =
    drawer?.kind === "pick-support"
      ? groups.find((g) => g.index === drawer.groupIndex)
      : undefined;

  const closeCandidate = () => {
    cancelPreview();
    setCandidateName(null);
    setHoverGem(null);
  };

  const equipCandidate = (name: string) => {
    closeCandidate();
    if (drawer?.kind === "pick-support" && pickTargetGroup) {
      if (busy || !filteredLinks.some((gem) => gem.name === name)) return;
      const index = drawer.replaceIndex ?? pickTargetGroup.gems.length + 1;
      const socketLimit = state.game === "poe2" ? (state.profile.maxSupports || 5) + 1 : 6;
      if (drawer.replaceIndex === undefined && index > socketLimit) return;
      sendGemPatch({ group: pickTargetGroup.index, index, name, support: supportLane, quality: 0, enabled: true });
      if (drawer.replaceIndex !== undefined) {
        setDrawer({ kind: "inspect", groupIndex: pickTargetGroup.index, gemIdx: index - 1 });
      } else if (index >= socketLimit) {
        setDrawer(null);
      }
    } else if (drawer?.kind === "add-skill") {
      if (busy || !filteredActiveSkills.some((gem) => gem.name === name)) return;
      if (drawer.replaceGroupIndex) {
        sendGemPatch({ group: drawer.replaceGroupIndex, index: 1, name, support: false, quality: 0, enabled: true });
        setDrawer({ kind: "inspect", groupIndex: drawer.replaceGroupIndex, gemIdx: 0 });
      } else {
        handleAddNewGroup(name);
      }
    }
  };

  if (!visible) return null;
  return (
    <div className="skills-board-shell">
      {/* 상단 PoE2 스킬 슬롯 · 정신력 점유 · 혈통 상한 · 스킬 추가 바 */}
      <div className="skills-board-topbar">
        <div className="skills-board-metrics">
          <PresetControls scope="skill" presets={state.presets} busy={Boolean(busy)}
            onSelect={onSelectPreset} onManage={onOpenPresetManager} />
          {state.game === "poe2" ? (
            <>
              <span className="pill">
                {t("스킬 슬롯", "Skill Slots")}:{" "}
                <strong>
                  {state.skills.usedSkillSlots ?? groups.length} / {state.skills.skillSlots ?? 9}
                </strong>
              </span>
              {spiritTotal > 0 && (
                <div
                  className="spirit-meter-pill"
                  title={t(
                    `정신력 점유 ${Math.round(spiritReserved)} / 최대 ${Math.round(spiritTotal)} (비점유 ${Math.round(spiritUnreserved)})`,
                    `Spirit Reserved ${Math.round(spiritReserved)} / ${Math.round(spiritTotal)} (${Math.round(spiritUnreserved)} unreserved)`,
                  )}
                >
                  <span className="spirit-meter-label">
                    <Sparkles size={11} />
                    {t("정신력", "Spirit")}
                  </span>
                  <div className="spirit-meter-track">
                    <div
                      className="spirit-meter-fill"
                      style={{ width: `${spiritPct}%` }}
                    />
                  </div>
                  <strong className="spirit-meter-val">
                    {Math.round(spiritUnreserved)}/{Math.round(spiritTotal)}
                  </strong>
                </div>
              )}
              <span className="pill">
                {t("혈통(Lineage)", "Lineage")}:{" "}
                <strong>{usedLineage}</strong>{" "}
                <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>
                  ({t(`동일 젬당 최대 ${maxLineage}개`, `max ${maxLineage}/gem`)})
                </span>
              </span>
            </>
          ) : (
            <span className="pill">
              {t("스킬 링크 그룹", "Skill Groups")}: <strong>{groups.length}</strong>
            </span>
          )}
          <span className="skills-board-tip">
            {readOnly
              ? t("소켓에 마우스를 올리거나 클릭하면 스킬·보조 젬 상세 툴팁을 볼 수 있습니다.", "Hover or click any socket to inspect gem tooltips.")
              : compact
                ? t("젬을 탭해 상세 확인 · 하단 버튼으로 활성/비활성 전환", "Tap a gem for details · use On/Off below to toggle")
                : t(
                    "소켓 클릭: 상세·교체 · 우클릭: 보조 활성 토글",
                    "Click socket: inspect/swap · Right-click: toggle support",
                  )}
          </span>
        </div>

        {!readOnly && (
        <button
          type="button"
          className="btn btn-sm btn-gold"
          disabled={busy}
          onClick={() => openAddSkill()}
        >
          <Plus size={13} /> {t("스킬 추가", "Add Skill")}
        </button>
        )}
      </div>

      {/* 메인 영역: 좌측 풀폭 PoE2 스킬 보드 + 우측 컨텍스트 슬라이드 드로어 */}
      <div className={`skills-board-stage ${drawer ? "has-drawer" : ""}`}>
        <div className="skills-board-list">
          {groups.length === 0 ? (
            <div className="empty-slot-placeholder" style={{ padding: "36px 20px" }}>
              {t(
                "등록된 스킬이 없습니다. 우측 상단 [스킬 추가] 버튼으로 주력 스킬 젬을 장착하세요.",
                "No skills socketed yet. Click Add Skill above to engrave your main skill.",
              )}
            </div>
          ) : (
            groups.map((grp) => {
              const isMain = grp.index === state.skills.mainSocketGroup;
              const leadGem = grp.gems[0];
              const leadColor = leadGem
                ? inferGemColor(leadGem.color, leadGem.name, gemCatalogueMap.colorMap)
                : "white";
              const linkedEntries = grp.gems.slice(1);
              const isPoe2 = state.game === "poe2";
              const canEditSupports = !readOnly && (isPoe2 ? !grp.noSupports : !grp.source);
              const poe2SlotCap = grp.noSupports
                ? 0
                : Math.max(state.profile.maxSupports || 5, linkedEntries.length);
              const emptySlotsCount = isPoe2
                ? Math.max(0, poe2SlotCap - linkedEntries.length)
                : canEditSupports && grp.gems.length < 6
                  ? 1
                  : 0;
              const isGroupTargeted =
                (drawer?.kind === "inspect" && drawer.groupIndex === grp.index) ||
                (drawer?.kind === "pick-support" && drawer.groupIndex === grp.index);

              return (
                <div
                  key={grp.index}
                  className={`skill-bar-card ${isMain ? "is-main" : ""} ${!grp.enabled ? "is-disabled" : ""} ${isGroupTargeted ? "is-focused" : ""}`}
                >
                  {/* 좌측: 주력/활성 토글 + 액티브 스킬 젬 페데스탈 + 핵심 메타 */}
                  <div className="skill-bar-lead">
                    <div className="skill-bar-switches">
                      <button
                        type="button"
                        className={`skill-star-btn ${isMain ? "is-active" : ""}`}
                        disabled={readOnly || busy || isMain || grp.weaponSets?.inactiveReason === "weapon_set_locked"}
                        title={
                          grp.weaponSets?.inactiveReason === "weapon_set_locked"
                            ? t("무기 세트 III가 잠겨 주력 스킬로 지정할 수 없습니다.", "Cannot set as main skill while Weapon Set III is locked.")
                            : isMain
                              ? t("현재 주력 스킬", "Current Main Skill")
                              : t("주력 스킬로 지정", "Set as Main Skill")
                        }
                        onClick={() => !readOnly && onUpdateSkills({ mainSocketGroup: grp.index })}
                      >
                        <Star size={13} fill={isMain ? "currentColor" : "none"} />
                      </button>
                      <input
                        type="checkbox"
                        checked={grp.enabled}
                        disabled={readOnly || busy || Boolean(grp.source)}
                        title={t("스킬 그룹 활성/비활성", "Enable / disable skill group")}
                        onChange={(e) =>
                          mutateGroup(grp.index, (g) => ({ ...g, enabled: e.target.checked }))
                        }
                      />
                    </div>

                    {leadGem && (
                      <button
                        type="button"
                        className={`skill-lead-socket color-${leadColor} ${drawer?.kind === "inspect" && drawer.groupIndex === grp.index && drawer.gemIdx === 0 ? "is-selected" : ""}`}
                        aria-label={translateGem(state.game, leadGem.name).text}
                        aria-haspopup={compact ? "dialog" : undefined}
                        onClick={() => openInspect(grp.index, 0)}
                        onMouseEnter={(e) => triggerEquippedHover(leadGem, e.currentTarget)}
                        onMouseLeave={scheduleHideHover}
                      >
                        <GemIconBadge
                          iconUrl={resolveGemIcon(leadGem)}
                          color={leadColor}
                          support={leadGem.support}
                          isLineage={leadGem.isLineage}
                          size="xl"
                          brokenSet={brokenIcons}
                          onBroken={markBrokenIcon}
                        />
                        <span className="skill-lead-lvl">
                          {leadGem.tooltip?.effectiveLevel ?? leadGem.level}
                        </span>
                        {leadGem.quality > 0 && (
                          <span className="skill-lead-qual">+{leadGem.quality}%</span>
                        )}
                      </button>
                    )}

                    <div
                      className="skill-lead-meta"
                      onClick={() => leadGem && openInspect(grp.index, 0)}
                    >
                      <div className="skill-lead-title-row">
                        <span className={`skill-lead-name color-${leadColor}`}>
                          {(leadGem?.name
                            ? translateGem(state.game, leadGem.name).text
                            : null) ||
                            grp.label ||
                            `Group #${grp.index}`}
                        </span>
                        {isMain && (
                          <span className="skill-tag-pill is-main">{t("주력", "Main")}</span>
                        )}
                        {grp.source && (
                          <span className="skill-tag-pill is-granted">
                            {t("부여", "Granted")}
                          </span>
                        )}
                        {grp.gems.some((gem) => gem.error) && (
                          <span
                            className="skill-tag-pill is-warn"
                            title={grp.gems.flatMap((gem) => (gem.error ? [`${gem.name}: ${gem.error}`] : [])).join("\n")}
                          >
                            {t("인식 못한 젬", "Unknown gem")}
                          </span>
                        )}
                        {isPoe2 && grp.weaponSets && (() => {
                          const wsInfo = grp.weaponSets;
                          const wsCount: 2 | 3 =
                            state.summary.weaponSetCount === 3 ||
                            state.tree.weaponSetCount === 3 ||
                            state.tree.points.weaponSetCount === 3
                              ? 3
                              : 2;
                          // 다재다능한 대가가 활성화된 경우에만 스킬 무기 세트 III 버튼을 표시한다.
                          const visibleSets: WeaponSetNumber[] = wsCount === 3 ? [1, 2, 3] : [1, 2];
                          // 잠긴 세트 III가 남아 있을 때 엔진 검증(열린 세트만 허용)에 맞게 기준 목록을 정리
                          const unlockedConfigured = wsInfo.configured.filter((s) => s <= wsCount);
                          const toggleSet = (target: WeaponSetNumber, ev: React.MouseEvent) => {
                            ev.stopPropagation();
                            if (!onSetGroupWeaponSets || busy || wsInfo.locked) return;
                            if (target > wsCount) {
                              // 잠긴 세트 III를 해제해 열린 세트만 남기는 동작만 허용
                              if (wsInfo.configured.includes(target) && unlockedConfigured.length > 0) {
                                onSetGroupWeaponSets(grp.index, unlockedConfigured as WeaponSetNumber[]);
                              }
                              return;
                            }
                            const has = unlockedConfigured.includes(target);
                            const next = has
                              ? unlockedConfigured.filter((s) => s !== target)
                              : [...unlockedConfigured, target].sort((a, b) => a - b);
                            // 최소 1개 이상의 열린 무기 세트가 선택되어 있어야 한다.
                            if (next.length === 0) return;
                            onSetGroupWeaponSets(grp.index, next as WeaponSetNumber[]);
                          };
                          return (
                            <>
                              <span
                                className="skill-ws-seg"
                                role="group"
                                aria-label={t("스킬 무기 세트 지정", "Skill Weapon Sets")}
                                onClick={(ev) => ev.stopPropagation()}
                              >
                                {visibleSets.map((wsNum) => {
                                  const isOn = wsInfo.configured.includes(wsNum);
                                  const isLockedThird = wsNum === 3 && wsCount < 3;
                                  const roman = wsNum === 1 ? "I" : wsNum === 2 ? "II" : "III";
                                  const soleSelected = isLockedThird
                                    ? isOn && unlockedConfigured.length === 0
                                    : isOn && unlockedConfigured.length === 1;
                                  return (
                                    <button
                                      key={wsNum}
                                      type="button"
                                      className={`skill-ws-pill ws-${wsNum} ${isOn ? "is-on" : ""} ${isLockedThird ? "is-locked-off" : ""}`}
                                      disabled={
                                        busy ||
                                        wsInfo.locked ||
                                        !onSetGroupWeaponSets ||
                                        soleSelected ||
                                        (isLockedThird && !isOn)
                                      }
                                      aria-pressed={isOn}
                                      title={
                                        wsInfo.locked
                                          ? t(
                                              `장비 슬롯에 고정된 스킬 (무기 세트 ${roman})`,
                                              `Locked to item slot (Weapon Set ${roman})`,
                                            )
                                          : isLockedThird
                                            ? t(
                                                "다재다능한 대가 노드가 해제되어 무기 세트 III가 잠겨 있습니다.",
                                                "Weapon Set III is locked until Manifold Master is allocated.",
                                              )
                                            : soleSelected
                                              ? t(
                                                  `무기 세트 ${roman} 전용 (최소 1개 세트 필요)`,
                                                  `Weapon Set ${roman} only (at least 1 set required)`,
                                                )
                                              : t(
                                                  `무기 세트 ${roman} 사용 ${isOn ? "해제" : "지정"}`,
                                                  `${isOn ? "Disable" : "Enable"} for Weapon Set ${roman}`,
                                                )
                                      }
                                      onClick={(ev) => toggleSet(wsNum, ev)}
                                    >
                                      {roman}
                                    </button>
                                  );
                                })}
                              </span>
                              {wsInfo.inactiveReason === "weapon_set_locked" && (
                                <span
                                  className="skill-tag-pill is-ws-locked"
                                  title={t(
                                    "다재다능한 대가 노드가 해제되어 무기 세트 III 전용 스킬이 비활성 상태입니다.",
                                    "Skill is assigned only to locked Weapon Set III.",
                                  )}
                                >
                                  {t("세트 III 잠김", "Set III Locked")}
                                </span>
                              )}
                            </>
                          );
                        })()}
                        {!isPoe2 && grp.slot && (
                          <span className="skill-tag-pill">
                            {isKo ? SLOT_KO[grp.slot] ?? grp.slot : grp.slot}
                          </span>
                        )}
                      </div>
                      <div className="skill-lead-sub">{formatLeadMeta(leadGem)}</div>
                    </div>
                  </div>

                  {/* 중앙: PoE2 5연결 보조 소켓 바 / PoE1 가변 링크 소켓 체인 */}
                  <div className="skill-bar-sockets">
                    {grp.noSupports ? (
                      <span className="skill-no-supports">
                        {t("보조 소켓 없음", "No Support Sockets")}
                      </span>
                    ) : (
                      <div className="support-socket-row">
                        {linkedEntries.map((gem, offset) => {
                          const gemIdx = offset + 1;
                          const col = inferGemColor(gem.color, gem.name, gemCatalogueMap.colorMap);
                          const isSelected =
                            (drawer?.kind === "inspect" &&
                              drawer.groupIndex === grp.index &&
                              drawer.gemIdx === gemIdx) ||
                            (drawer?.kind === "pick-support" &&
                              drawer.groupIndex === grp.index &&
                              drawer.replaceIndex === gemIdx + 1);
                          const isUnsupported = gem.support && gem.supported === false;
                          const canToggleGem =
                            !readOnly && !(grp.source && (!isPoe2 || grp.noSupports || !gem.support));
                          const socketButton = (
                            <button
                              type="button"
                              className={`support-socket-cell color-${gem.isLineage ? "lineage" : col} ${!gem.enabled ? "is-off" : ""} ${isUnsupported ? "is-unsupported" : ""} ${isSelected ? "is-selected" : ""}`}
                              onClick={() => openInspect(grp.index, gemIdx)}
                              aria-haspopup={compact ? "dialog" : undefined}
                              onContextMenu={(e) => {
                                e.preventDefault();
                                if (compact || !canToggleGem || busy) return;
                                sendGemPatch({
                                  group: grp.index,
                                  index: gemIdx + 1,
                                  enabled: !gem.enabled,
                                });
                              }}
                              onMouseEnter={(e) => triggerEquippedHover(gem, e.currentTarget)}
                              onMouseLeave={scheduleHideHover}
                            >
                              <div className="support-socket-ring">
                                <GemIconBadge
                                  iconUrl={resolveGemIcon(gem)}
                                  color={col}
                                  support={gem.support}
                                  isLineage={gem.isLineage}
                                  size="lg"
                                  brokenSet={brokenIcons}
                                  onBroken={markBrokenIcon}
                                />
                                {isUnsupported && (
                                  <span
                                    className="support-warn-dot"
                                    title={t(
                                      "이 스킬에 적용되지 않는 보조 젬",
                                      "Does not support this active skill",
                                    )}
                                  >
                                    !
                                  </span>
                                )}
                                {gem.isLineage && (
                                  <span className="support-lineage-dot" title="Lineage" />
                                )}
                              </div>
                              <span className="support-socket-caption">
                                {translateGem(state.game, gem.name).text}
                              </span>
                              {!gem.support && <span className="skill-tag-pill is-linked-active">{activeBadge(gem)}</span>}
                            </button>
                          );

                          return (
                            <React.Fragment key={`${gem.name}-${gemIdx}`}>
                              <span
                                className={`support-link-conduit ${!gem.enabled || isUnsupported ? "is-dim" : ""}`}
                                aria-hidden="true"
                              />
                              {compact && canToggleGem ? (
                                /* 모바일에서는 우클릭 대신 각 젬 셀 하단 1탭 버튼으로 즉시 활성/비활성을 전환한다. */
                                <div
                                  style={{
                                    display: "inline-flex",
                                    flexDirection: "column",
                                    alignItems: "center",
                                    gap: 3,
                                    flexShrink: 0,
                                  }}
                                >
                                  {socketButton}
                                  <button
                                    type="button"
                                    disabled={busy}
                                    aria-pressed={gem.enabled}
                                    aria-label={t(
                                      `${translateGem(state.game, gem.name).text} ${gem.enabled ? "비활성화" : "활성화"}`,
                                      `${gem.enabled ? "Disable" : "Enable"} ${gem.name}`,
                                    )}
                                    onClick={() =>
                                      sendGemPatch({
                                        group: grp.index,
                                        index: gemIdx + 1,
                                        enabled: !gem.enabled,
                                      })
                                    }
                                    style={{
                                      padding: "2px 8px",
                                      fontSize: 10,
                                      fontWeight: 700,
                                      lineHeight: 1.3,
                                      borderRadius: 999,
                                      cursor: busy ? "not-allowed" : "pointer",
                                      border: gem.enabled
                                        ? "1px solid rgba(54, 181, 172, 0.65)"
                                        : "1px dashed rgba(145, 134, 118, 0.45)",
                                      background: gem.enabled
                                        ? "rgba(28, 72, 70, 0.48)"
                                        : "rgba(18, 16, 22, 0.72)",
                                      color: gem.enabled ? "#8ee6e0" : "var(--text-muted)",
                                    }}
                                  >
                                    {gem.enabled ? t("활성", "On") : t("꺼짐", "Off")}
                                  </button>
                                </div>
                              ) : (
                                socketButton
                              )}
                            </React.Fragment>
                          );
                        })}

                        {canEditSupports &&
                          Array.from({ length: emptySlotsCount }).map((_, emptyIdx) => {
                            const isTargetAdd =
                              drawer?.kind === "pick-support" &&
                              drawer.groupIndex === grp.index &&
                              drawer.replaceIndex === undefined &&
                              emptyIdx === 0;
                            return (
                              <React.Fragment key={`empty-${emptyIdx}`}>
                                <span className="support-link-conduit is-empty" aria-hidden="true" />
                                <button
                                  type="button"
                                  className={`support-socket-cell is-empty ${isTargetAdd ? "is-selected" : ""}`}
                                  disabled={busy}
                                  title={t("연결할 젬 추가", "Add a linked gem")}
                                  onClick={() => openPickSupport(grp.index)}
                                >
                                  <div className="support-socket-ring is-empty-ring">
                                    <Plus size={15} />
                                  </div>
                                  <span className="support-socket-caption is-empty-cap">
                                    {t("추가", "Add")}
                                  </span>
                                </button>
                              </React.Fragment>
                            );
                          })}
                      </div>
                    )}
                  </div>

                  {/* 우측: Full DPS 토글 & 삭제 */}
                  <div className="skill-bar-ops">
                    <button
                      type="button"
                      className={`skill-fulldps-btn ${grp.includeInFullDPS ? "is-on" : ""}`}
                      disabled={readOnly || busy || Boolean(grp.source)}
                      title={t("Full DPS 합산 포함 토글", "Include in Full DPS")}
                      onClick={() =>
                        !readOnly &&
                        mutateGroup(grp.index, (g) => ({
                          ...g,
                          includeInFullDPS: !g.includeInFullDPS,
                        }))
                      }
                    >
                      FullDPS
                    </button>
                    {!readOnly && !grp.source && (
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        style={{ padding: "4px 6px" }}
                        disabled={busy}
                        title={t("스킬 그룹 삭제", "Delete skill group")}
                        onClick={() => handleDeleteGroup(grp)}
                      >
                        <Trash2 size={12} />
                      </button>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* 우측 컨텍스트 슬라이드 드로어 (보조 젬 선택 · 장착 젬 상세/편집 · 새 스킬 추가) */}
        {drawer && (
          <TabDetailSurface compact={compact} label={t("스킬 젬", "Skill gems")} onClose={() => setDrawer(null)}>
          <aside className="skills-context-drawer">
            {/* 모드 1: 호환 보조 젬 선택 / 교체 */}
            {drawer.kind === "pick-support" && pickTargetGroup && (
              <>
                <div className="drawer-head">
                  <div>
                    <div className="drawer-title">
                      {pickTargetGroup.gems[0]
                        ? translateGem(state.game, pickTargetGroup.gems[0].name).text
                        : `Group #${pickTargetGroup.index}`}{" "}
                      · {drawer.replaceIndex ? t("연결 젬 교체", "Replace linked gem") : t("연결 젬 추가", "Add linked gem")}
                    </div>
                    <div className="drawer-sub">
                      {compact ? t("후보를 탭해 상세 정보를 확인하세요.", "Tap a candidate to inspect its details.") : t(
                        "젬을 선택하면 이 소켓에 장착합니다.",
                        "Select a gem to equip it in this socket.",
                      )}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="drawer-close-btn"
                    onClick={() => setDrawer(null)}
                    title={t("닫기 (ESC)", "Close (ESC)")}
                  >
                    <X size={15} />
                  </button>
                </div>

                <div className="drawer-filter-block">
                  {compatData?.acceptsActiveGems === true && (
                    <>
                      <div className="drawer-chip-row link-kind" role="group" aria-label={t("연결 젬 종류", "Linked gem type")}>
                        {(["support", "active"] as const).map((kind) => (
                          <button key={kind} type="button" aria-pressed={supportLane === (kind === "support")}
                            className={`drawer-filter-chip ${supportLane === (kind === "support") ? "is-active" : ""}`}
                            onClick={() => { setLinkKind(kind); setCompatibleOnly(true); setAttrFilter("all"); setRowLimit(80); }}>
                            {kind === "support" ? t("보조 젬", "Support gems") : t("연결 스킬 (징표·저주·액티브)", "Linked skills (marks, curses, actives)")}
                            {kind === "active" && <span className="link-count">{activeLinks.filter((gem) => gem.compatible).length}</span>}
                          </button>
                        ))}
                      </div>
                      {!supportLane && Boolean(compatData.metaSupports?.length) && (
                        <span className="skill-tag-pill is-linked-active">{t("메타 연결 가능", "Linked by")} · {compatData.metaSupports?.map((name) => translateGem(state.game, name).text).join(", ")}</span>
                      )}
                    </>
                  )}
                  <div className="gem-search-input-wrap">
                    <Search size={13} color="var(--text-muted)" />
                    <input
                      className="input-field"
                      autoFocus={!compact}
                      style={{ paddingLeft: 28 }}
                      placeholder={supportLane ? t("보조 젬 검색", "Search support gems") : t("연결 스킬 검색", "Search linked skills")}
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                    />
                  </div>

                  <div className="drawer-chip-row">
                    {(
                      [
                        { id: "all", label: t("전체", "All") },
                        { id: "str", label: t("힘", "Str") },
                        { id: "dex", label: t("민첩", "Dex") },
                        { id: "int", label: t("지능", "Int") },
                        ...(state.game === "poe2" && supportLane
                          ? [{ id: "lineage" as const, label: t("혈통", "Lineage") }]
                          : []),
                      ] as const
                    ).map((chip) => (
                      <button
                        key={chip.id}
                        type="button"
                        className={`drawer-filter-chip tone-${chip.id} ${attrFilter === chip.id ? "is-active" : ""}`}
                        onClick={() => setAttrFilter(chip.id)}
                      >
                        {chip.label}
                      </button>
                    ))}
                  </div>

                  <label className="drawer-compat-toggle">
                    <input
                      type="checkbox"
                      checked={compatibleOnly}
                      onChange={(e) => setCompatibleOnly(e.target.checked)}
                    />
                    <span>{supportLane ? t("호환 가능한 보조 젬만 보기", "Compatible supports only")
                      : t("호환 가능한 스킬만 보기", "Compatible skills only")}</span>
                    {compatLoading && <Loader2 size={12} className="spin" />}
                  </label>
                </div>

                <div className="drawer-list-scroll">
                  {compat.result?.status === "failed" && (
                    <div className="link-status" role="alert">
                      <span>{t("젬 호환성을 확인하지 못했습니다.", "Could not check gem compatibility.")} {formatApiError(compat.result.error, isKo)}</span>
                      <button type="button" className="btn btn-sm" onClick={compat.retry}><RefreshCw size={12} /> {t("다시 시도", "Retry")}</button>
                    </div>
                  )}
                  {manualCatalogue && (
                    <div className="link-status" role="status">{t("호환성 미확인 · 전체 보조 젬에서 수동으로 선택합니다.", "Compatibility unverified. Select manually from the support gem catalogue.")}</div>
                  )}
                  {filteredLinks.length === 0 ? (compat.result?.status === "failed" && !manualCatalogue ? null : (
                    <div className="drawer-empty">
                      {compatLoading
                        ? t("젬 호환성 확인 중…", "Checking gem compatibility…")
                        : compatReason === "no_support_sockets"
                          ? t(
                              "이 스킬 그룹은 보조 젬 소켓을 지원하지 않습니다.",
                              "This skill group cannot hold support gems.",
                            )
                          : supportLane && compatReason === "no_active_skill" && compatibleOnly
                          ? t(
                              "그룹이 비활성 상태이거나 판정할 액티브 스킬이 없습니다. 그룹을 활성화하거나 '호환만 보기'를 해제하세요.",
                              "Group is disabled or has no active skill for compatibility checks. Enable the group or uncheck Compatible only.",
                            )
                          : manualCatalogue && !catalogue
                           ? t("전체 젬 목록을 아직 불러오지 못했습니다.", "The full gem catalogue is not available yet.")
                           : t("조건에 일치하는 젬이 없습니다.", "No matching gems.")}
                    </div>
                  )) : (
                    filteredLinks.slice(0, rowLimit).map((sup) => {
                      const col = inferGemColor(sup.color, sup.name, gemCatalogueMap.colorMap);
                      const reasonLabel = sup.reason
                        ? isKo
                          ? CONFLICT_REASON_KO[sup.reason] ?? sup.reason
                          : CONFLICT_REASON_EN[sup.reason] ?? sup.reason
                        : null;
                      return (
                        <button
                          key={sup.name}
                          type="button"
                          className={`drawer-gem-row ${sup.compatible === false ? "is-incompat" : ""}`}
                          disabled={busy}
                          onMouseEnter={(e) => {
                            if (!compact) triggerCandidateHover({ ...sup, support: supportLane, color: col }, e.currentTarget);
                          }}
                          onMouseLeave={scheduleHideHover}
                          onClick={(e) => {
                            if (compact) {
                              setCandidateName(sup.name);
                              triggerCandidateHover({ ...sup, support: supportLane, color: col }, e.currentTarget);
                            } else {
                              equipCandidate(sup.name);
                            }
                          }}
                        >
                          <GemIconBadge
                            iconUrl={sup.iconUrl}
                            color={col}
                            support={supportLane}
                            isLineage={sup.isLineage}
                            size="md"
                            brokenSet={brokenIcons}
                            onBroken={markBrokenIcon}
                          />
                          <div className="drawer-gem-info">
                            <div className="drawer-gem-title-row">
                              <span className={`drawer-gem-name color-${col}`}>
                                {translateGem(state.game, sup.name).text}
                              </span>
                              {useLocalizedPack && translateGem(state.game, sup.name).text !== sup.name && (
                                <span className="drawer-gem-en">{sup.name}</span>
                              )}
                            </div>
                            <div className="drawer-gem-tags">
                              {sup.isLineage && (
                                <span className="skill-tag-pill is-lineage">
                                  {t("혈통", "Lineage")}
                                </span>
                              )}
                              {visibleGemTags(sup.tags, supportLane).map((tag) => (
                                <span key={tag} className="skill-tag-pill">
                                  {tag === "support"
                                    ? t("범용 보조", "General Support")
                                    : formatTagLabel(tag, isKo)}
                                </span>
                              ))}
                              {reasonLabel && (
                                <span className="skill-tag-pill is-warn">{reasonLabel}</span>
                              )}
                            </div>
                          </div>
                          <CandidateIcon size={13} className="drawer-gem-plus" />
                        </button>
                      );
                    })
                  )}
                  {filteredLinks.length > rowLimit && (
                    <button type="button" className="btn btn-sm link-more" onClick={() => setRowLimit((limit) => limit + 80)}>
                      {t("더 보기", "Show more")} ({Math.min(rowLimit, filteredLinks.length)} / {filteredLinks.length})
                    </button>
                  )}
                </div>
              </>
            )}

            {/* 모드 2: 장착 젬 상세 툴팁 & 빠른 편집 */}
            {drawer.kind === "inspect" && inspectedGroup && inspectedGem && (
              <>
                <div className="drawer-head">
                  <div>
                    <div className="drawer-title">
                      {translateGem(state.game, inspectedGem.name).text}
                    </div>
                    <div className="drawer-sub">
                      {inspectedGem.support
                        ? inspectedGem.isLineage
                          ? t("혈통 보조 젬", "Lineage Support Gem")
                          : t("보조 젬", "Support Gem")
                        : drawer.gemIdx > 0 ? <>{t("연결 스킬", "Linked skill")} · {activeBadge(inspectedGem)}</> : t("액티브 스킬 젬", "Active Skill Gem")}
                      {inspectedGem.support && inspectedGem.supported === false && (
                        <span className="drawer-warn-inline">
                          {" "}
                          · <AlertCircle size={11} /> {t("스킬에 미적용", "Not supporting")}
                        </span>
                      )}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="drawer-close-btn"
                    onClick={() => setDrawer(null)}
                    title={t("닫기 (ESC)", "Close (ESC)")}
                  >
                    <X size={15} />
                  </button>
                </div>

                <div className="drawer-inspect-scroll">
                  <PoeGemTooltip
                    game={state.game}
                    tooltip={resolveEquippedTooltip(inspectedGem)}
                    iconUrl={resolveGemIcon(inspectedGem)}
                    playerContext={playerContext}
                  />

                  {/* 빠른 편집 카드 (활성 · 레벨/퀄리티 프리셋 · 파트 · 교체/제거) */}
                  {!readOnly && (
                  <div className="drawer-edit-card">
                    <div className="drawer-edit-row">
                      <span className="k">{t("젬 활성화", "Gem Enabled")}</span>
                      <label className="drawer-switch-inline">
                        <input
                          type="checkbox"
                          checked={inspectedGem.enabled}
                          disabled={busy || !canEditInspected}
                          onChange={(e) =>
                            sendGemPatch({
                              group: inspectedGroup.index,
                              index: drawer.gemIdx + 1,
                              enabled: e.target.checked,
                            })
                          }
                        />
                        <span>{inspectedGem.enabled ? t("활성", "On") : t("비활성", "Off")}</span>
                      </label>
                    </div>

                    {!(state.game === "poe2" && inspectedGem.support) && (
                      <>
                        <div className="drawer-edit-row">
                          <span className="k">{t("레벨", "Level")}</span>
                          <div className="drawer-stepper-group">
                            <input
                              type="number"
                              className="input-field gem-num-input"
                              value={inspectedGem.level}
                              min={1}
                              max={inspectedLevelControls.maxLevel}
                              disabled={busy || !canEditInspected}
                              onChange={(e) =>
                                sendGemPatch({
                                  group: inspectedGroup.index,
                                  index: drawer.gemIdx + 1,
                                  level: Math.max(
                                    1,
                                    Math.min(
                                      inspectedLevelControls.maxLevel,
                                      Math.floor(Number(e.target.value) || 1),
                                    ),
                                  ),
                                })
                              }
                            />
                            {canEditInspected &&
                              inspectedLevelControls.presets.map((lv) => (
                                <button
                                  key={lv}
                                  type="button"
                                  className={`preset-mini-btn ${inspectedGem.level === lv ? "is-active" : ""}`}
                                  disabled={busy}
                                  onClick={() => {
                                    if (inspectedGem.level === lv) return;
                                    sendGemPatch({
                                      group: inspectedGroup.index,
                                      index: drawer.gemIdx + 1,
                                      level: lv,
                                    });
                                  }}
                                >
                                  {lv}
                                </button>
                              ))}
                          </div>
                        </div>

                        <div className="drawer-edit-row">
                          <span className="k">{t("퀄리티", "Quality")}</span>
                          <div className="drawer-stepper-group">
                            <input
                              type="number"
                              className="input-field gem-num-input"
                              value={inspectedGem.quality}
                              min={0}
                              max={30}
                              disabled={busy || !canEditInspected}
                              onChange={(e) =>
                                sendGemPatch({
                                  group: inspectedGroup.index,
                                  index: drawer.gemIdx + 1,
                                  quality: Math.max(0, Math.min(30, Number(e.target.value) || 0)),
                                })
                              }
                            />
                            {canEditInspected &&
                              [0, 20, 23].map((q) => (
                                <button
                                  key={q}
                                  type="button"
                                  className={`preset-mini-btn ${inspectedGem.quality === q ? "is-active" : ""}`}
                                  disabled={busy}
                                  onClick={() =>
                                    sendGemPatch({
                                      group: inspectedGroup.index,
                                      index: drawer.gemIdx + 1,
                                      quality: q,
                                    })
                                  }
                                >
                                  {q}%
                                </button>
                              ))}
                          </div>
                        </div>
                      </>
                    )}

                    {/* 스킬 파트 선택 (단계·폭발·명중 등 다중 파트 스킬) */}
                    {inspectedGem.parts && inspectedGem.parts.length > 1 && (
                      <div className="drawer-edit-row">
                        <span className="k">{t("스킬 단계", "Skill Part")}</span>
                        <select
                          className="select-field"
                          style={{ flex: 1, padding: "4px 8px", fontSize: 12 }}
                          value={inspectedGem.skillPart ?? 1}
                          disabled={busy || !canEditInspected}
                          onChange={(e) =>
                            sendGemPatch({
                              group: inspectedGroup.index,
                              index: drawer.gemIdx + 1,
                              skillPart: Number(e.target.value),
                            })
                          }
                        >
                          {inspectedGem.parts.map((partName, idx) => (
                            <option key={idx} value={idx + 1}>
                              {partName}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}

                    {/* PoE1 장비 소켓 부위 선택 (액티브 젬 편집 시) */}
                    {state.game === "poe1" && drawer.gemIdx === 0 && !inspectedGem.support && !inspectedGroup.source && (
                      <div className="drawer-edit-row">
                        <span className="k">{t("장착 부위", "Socketed In")}</span>
                        <select
                          className="select-field"
                          style={{ flex: 1, padding: "4px 8px", fontSize: 12 }}
                          value={inspectedGroup.slot ?? ""}
                          disabled={busy}
                          onChange={(e) =>
                            mutateGroup(inspectedGroup.index, (g) => ({
                              ...g,
                              slot: e.target.value || undefined,
                            }))
                          }
                        >
                          <option value="">{t("(미지정)", "(None)")}</option>
                          {state.profile.equipmentSlots.map((slotName) => (
                            <option key={slotName} value={slotName}>
                              {isKo ? SLOT_KO[slotName] ?? slotName : slotName}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}

                    {/* 액션 버튼 */}
                    <div className="drawer-edit-actions">
                      {inspectedGem.support || drawer.gemIdx > 0 ? (
                        <>
                          {canEditInspected && (
                            <button
                              type="button"
                              className="btn btn-sm btn-gold"
                              disabled={busy}
                              onClick={() =>
                                openPickSupport(inspectedGroup.index, drawer.gemIdx + 1)
                              }
                            >
                              <RefreshCw size={12} /> {inspectedGem.support ? t("다른 보조로 교체", "Swap Support") : t("연결 스킬 교체", "Replace linked skill")}
                            </button>
                          )}
                          {canEditInspected && (
                            // 그룹의 마지막 젬을 빼면 빈 그룹이 남아 이후 일괄 저장이 모두 거절되므로 그룹째 삭제한다.
                            inspectedGroup.gems.length === 1 && !inspectedGroup.source ? (
                              <button
                                type="button"
                                className="btn btn-sm btn-danger"
                                disabled={busy}
                                onClick={() => handleDeleteGroup(inspectedGroup)}
                              >
                                <Trash2 size={12} /> {t("그룹 삭제", "Delete")}
                              </button>
                            ) : (
                              <button
                                type="button"
                                className="btn btn-sm btn-danger"
                                disabled={busy}
                                onClick={() => {
                                  sendGemPatch({
                                    group: inspectedGroup.index,
                                    index: drawer.gemIdx + 1,
                                    name: null,
                                  });
                                  setDrawer(null);
                                }}
                              >
                                <Trash2 size={12} /> {t("소켓에서 제거", "Remove")}
                              </button>
                            )
                          )}
                        </>
                      ) : (
                        <>
                          {inspectedGroup.index !== state.skills.mainSocketGroup && (
                            <button
                              type="button"
                              className="btn btn-sm btn-gold"
                              disabled={busy || inspectedGroup.weaponSets?.inactiveReason === "weapon_set_locked"}
                              title={
                                inspectedGroup.weaponSets?.inactiveReason === "weapon_set_locked"
                                  ? t("무기 세트 III가 잠겨 주력 스킬로 지정할 수 없습니다.", "Cannot set as main skill while Weapon Set III is locked.")
                                  : undefined
                              }
                              onClick={() =>
                                onUpdateSkills({ mainSocketGroup: inspectedGroup.index })
                              }
                            >
                              <Star size={12} /> {t("주력 스킬 지정", "Set Main")}
                            </button>
                          )}
                          {!inspectedGroup.source && (
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={busy}
                              onClick={() => openAddSkill(inspectedGroup.index)}
                            >
                              <RefreshCw size={12} /> {t("스킬 교체", "Swap Skill")}
                            </button>
                          )}
                          {!inspectedGroup.source && (
                            <button
                              type="button"
                              className="btn btn-sm btn-danger"
                              disabled={busy}
                              onClick={() => handleDeleteGroup(inspectedGroup)}
                            >
                              <Trash2 size={12} /> {t("그룹 삭제", "Delete")}
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                  )}
                </div>
              </>
            )}

            {/* 모드 3: 새 액티브 스킬 추가 또는 교체 */}
            {drawer.kind === "add-skill" && (
              <>
                <div className="drawer-head">
                  <div>
                    <div className="drawer-title">
                      {drawer.replaceGroupIndex
                        ? t("액티브 스킬 교체", "Swap Active Skill")
                        : t("새 스킬 젬 추가", "Add Active Skill Gem")}
                    </div>
                    <div className="drawer-sub">
                      {compact ? t("젬을 탭해 효과를 살펴보고 장착하세요.", "Tap a gem to inspect its effects and socket it.") : t(
                        "마우스를 올리면 상세 PoE 툴팁을 미리 확인할 수 있습니다",
                        "Hover any skill gem to preview its full PoE tooltip",
                      )}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="drawer-close-btn"
                    onClick={() => setDrawer(null)}
                    title={t("닫기 (ESC)", "Close (ESC)")}
                  >
                    <X size={15} />
                  </button>
                </div>

                <div className="drawer-filter-block">
                  <div className="gem-search-input-wrap">
                    <Search size={13} color="var(--text-muted)" />
                    <input
                      className="input-field"
                      autoFocus={!compact}
                      style={{ paddingLeft: 28 }}
                      placeholder={t("액티브 스킬 젬 검색 (한/영)...", "Search active skill gem...")}
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                    />
                  </div>

                  <div className="drawer-chip-row">
                    {(
                      [
                        { id: "all", label: t("전체", "All") },
                        { id: "str", label: t("힘", "Str") },
                        { id: "dex", label: t("민첩", "Dex") },
                        { id: "int", label: t("지능", "Int") },
                      ] as const
                    ).map((chip) => (
                      <button
                        key={chip.id}
                        type="button"
                        className={`drawer-filter-chip tone-${chip.id} ${attrFilter === chip.id ? "is-active" : ""}`}
                        onClick={() => setAttrFilter(chip.id)}
                      >
                        {chip.label}
                      </button>
                    ))}
                  </div>

                  <div className="drawer-chip-row">
                    {(
                      [
                        { id: "all", label: t("모든 유형", "Any Type") },
                        { id: "spell", label: t("주문", "Spell") },
                        { id: "attack", label: t("공격", "Attack") },
                        { id: "minion", label: t("소환수·토템", "Minion") },
                        { id: "buff", label: t("오라·버프", "Aura/Buff") },
                      ] as const
                    ).map((cat) => (
                      <button
                        key={cat.id}
                        type="button"
                        className={`drawer-filter-chip ${skillCategory === cat.id ? "is-active" : ""}`}
                        onClick={() => setSkillCategory(cat.id)}
                      >
                        {cat.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="drawer-list-scroll">
                  {filteredActiveSkills.length === 0 ? (
                    <div className="drawer-empty">
                      {t("일치하는 스킬 젬이 없습니다.", "No matching active skill gems.")}
                    </div>
                  ) : (
                    filteredActiveSkills.map((g) => {
                      const col = inferGemColor(g.color, g.name, gemCatalogueMap.colorMap);
                      return (
                        <button
                          key={g.name}
                          type="button"
                          className="drawer-gem-row"
                          disabled={busy}
                          onMouseEnter={(e) => {
                            if (!compact) triggerCandidateHover({ ...g, support: false, color: col }, e.currentTarget);
                          }}
                          onMouseLeave={scheduleHideHover}
                          onClick={(e) => {
                            if (compact) {
                              setCandidateName(g.name);
                              triggerCandidateHover({ ...g, support: false, color: col }, e.currentTarget);
                            } else {
                              equipCandidate(g.name);
                            }
                          }}
                        >
                          <GemIconBadge
                            iconUrl={g.iconUrl}
                            color={col}
                            support={false}
                            size="md"
                            brokenSet={brokenIcons}
                            onBroken={markBrokenIcon}
                          />
                          <div className="drawer-gem-info">
                            <div className="drawer-gem-title-row">
                              <span className={`drawer-gem-name color-${col}`}>
                                {translateGem(state.game, g.name).text}
                              </span>
                              {useLocalizedPack && translateGem(state.game, g.name).text !== g.name && (
                                <span className="drawer-gem-en">{g.name}</span>
                              )}
                            </div>
                            <div className="drawer-gem-tags">
                              {visibleGemTags(g.tags, false).map((tag) => (
                                <span key={tag} className="skill-tag-pill">
                                  {formatTagLabel(tag, isKo)}
                                </span>
                              ))}
                            </div>
                          </div>
                          <CandidateIcon size={13} className="drawer-gem-plus" />
                        </button>
                      );
                    })
                  )}
                </div>
              </>
            )}
          </aside>
          </TabDetailSurface>
        )}
      </div>

      {/* 마우스 호버 정통 PoE 통합 젬 아트워크 + 플로팅 툴팁 */}
      {compact && drawer && candidateName && hoverGem && (
        <TabDetailSurface compact label={translateGem(state.game, candidateName).text} onClose={closeCandidate}>
          <div className="gem-preview-sheet">
            <div className="drawer-head">
              <strong className="drawer-title">{translateGem(state.game, candidateName).text}</strong>
              <button type="button" className="drawer-close-btn" aria-label={t("상세 닫기", "Close details")} onClick={closeCandidate}>
                <X size={18} />
              </button>
            </div>
            <PoeGemTooltip game={state.game} tooltip={hoverGem.tooltip} iconUrl={hoverGem.iconUrl} playerContext={playerContext} loading={hoverGem.loading} />
            {hoverGem.previewError && <div className="error-banner" role="alert">{hoverGem.previewError}</div>}
            <button type="button" className="btn btn-gold" disabled={busy} onClick={() => equipCandidate(candidateName)}>
              {t("이 젬 장착", "Socket this gem")}
            </button>
          </div>
        </TabDetailSurface>
      )}
      {!compact && hoverGem && (
        <PoeGemTooltip
          ref={hoverTooltipRef}
          game={state.game}
          tooltip={hoverGem.tooltip}
          iconUrl={hoverGem.iconUrl}
          playerContext={playerContext}
          loading={hoverGem.loading}
          floating
          onMouseEnter={() => {
            tooltipHoveredRef.current = true;
            clearHoverTimer();
          }}
          onMouseLeave={() => {
            tooltipHoveredRef.current = false;
            scheduleHideHover();
          }}
          style={{
            position: "fixed",
            zIndex: 82,
            left: hoverPos.left,
            top: hoverPos.top,
            visibility: hoverPos.visible ? "visible" : "hidden",
            pointerEvents: "auto",
          }}
        />
      )}
    </div>
  );
};
