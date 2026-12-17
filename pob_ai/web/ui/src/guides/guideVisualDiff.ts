// 가이드 열람 뷰어(/g/<id>) 스냅샷 기반 자동 비주얼 모듈용 순수 데이터 추출 유틸
// - 서버 추가 요청 0회(발행 스냅샷과 보존 트리 레이아웃만 사용)
// - 장비 교체 비교, 스킬 링크 트리, 전직·키스톤 패시브 배지, FAQ 스마트 앵커 추출

import type {
  GemEntry,
  SkillGroup,
  SlotEntry,
  TreeLayout,
  TreeLayoutNode,
} from "../types";
import type { GuideStageSnapshot } from "./types";

export interface StageGearChange {
  slotName: string;
  kind: "changed" | "added";
  beforeSlot: SlotEntry | null;
  afterSlot: SlotEntry;
  priority: number;
}

export interface SkillLinkSupportItem {
  gem: GemEntry;
  isNew: boolean;
}

export interface SkillLinkTreeGroup {
  groupIndex: number;
  label: string;
  isMain: boolean;
  isPersistent: boolean;
  activeGem: GemEntry;
  supports: SkillLinkSupportItem[];
}

export interface HighlightPassiveItem {
  node: TreeLayoutNode;
  category: "ascendancy" | "keystone" | "notable";
  isNew: boolean;
}

export interface ParsedRefToken {
  raw: string;
  kind: "item" | "gem" | "socketable" | "passive" | "slot" | "skill";
  target: string;
  index: number;
  end: number;
}

export type FaqVisualAnchor =
  | { kind: "pair"; before: ParsedRefToken; after: ParsedRefToken }
  | { kind: "single"; token: ParsedRefToken }
  | { kind: "emblem" };

const CORE_SLOT_ORDER: Record<string, number> = {
  "Weapon 1": 1,
  "Weapon 2": 2,
  "Body Armour": 3,
  Helmet: 4,
  Boots: 5,
  Gloves: 6,
  Amulet: 7,
  "Ring 1": 8,
  "Ring 2": 9,
  "Ring 3": 10,
  Belt: 11,
  "Prospero's Coin 1": 12,
  "Prospero's Coin 2": 13,
  "Weapon 1 Swap": 14,
  "Weapon 2 Swap": 15,
};

function slotIdentityKey(slot: SlotEntry | undefined | null): string {
  const item = slot?.item;
  if (!item) return "";
  const title = (item.title || "").trim().toLowerCase();
  const name = (item.name || "").trim().toLowerCase();
  const base = (item.baseName || "").trim().toLowerCase();
  const rarity = (item.rarity || "").trim().toLowerCase();
  return `${rarity}|${title || name}|${base}`;
}

function isCoreEquipmentSlot(slotName: string): boolean {
  if (/flask|charm|jewel|graft|tincture|abyssal/i.test(slotName)) return false;
  return true;
}

/**
 * 이전 단계 스냅샷과 현재 단계 스냅샷의 활성 장비 슬롯을 비교해 변경/신규 장착 슬롯만 추출한다.
 * - 교체를 자동으로 '업그레이드'로 단정하지 않고 실제 슬롯 변경 사실만 반환한다.
 * - 이전 스냅샷이 없으면 빈 배열을 반환한다.
 */
export function diffStageGear(
  current: GuideStageSnapshot | null | undefined,
  previous: GuideStageSnapshot | null | undefined,
): StageGearChange[] {
  if (!current || !previous) return [];

  const prevBySlot = new Map<string, SlotEntry>();
  for (const slot of previous.slots ?? []) {
    if (slot.name) prevBySlot.set(slot.name, slot);
  }

  const changes: StageGearChange[] = [];
  for (const curSlot of current.slots ?? []) {
    if (!curSlot.item || !curSlot.active) continue;
    if (!isCoreEquipmentSlot(curSlot.name)) continue;

    const prevSlot = prevBySlot.get(curSlot.name);
    const prevActiveItem = prevSlot && prevSlot.active && prevSlot.item ? prevSlot : null;

    const curKey = slotIdentityKey(curSlot);
    const prevKey = slotIdentityKey(prevActiveItem);
    if (!curKey || curKey === prevKey) continue;

    const basePriority = CORE_SLOT_ORDER[curSlot.name] ?? 20;
    const uniqueBoost = (curSlot.item.rarity || "").toLowerCase() === "unique" ? -5 : 0;
    changes.push({
      slotName: curSlot.name,
      kind: prevActiveItem ? "changed" : "added",
      beforeSlot: prevActiveItem,
      afterSlot: curSlot,
      priority: basePriority + uniqueBoost,
    });
  }

  changes.sort((a, b) => a.priority - b.priority || a.slotName.localeCompare(b.slotName));
  return changes;
}

function pickMainGem(group: SkillGroup): GemEntry | undefined {
  const active = group.gems.filter((g) => !g.support && g.enabled);
  const allActive = active.length > 0 ? active : group.gems.filter((g) => !g.support);
  return allActive[group.mainActiveSkill - 1] ?? allActive[0] ?? group.gems[0];
}

function isPersistentSkillGem(gem: GemEntry): boolean {
  const tags = (gem.tooltip?.tagString || "").toLowerCase();
  const name = gem.name.toLowerCase();
  return (
    tags.includes("persistent") ||
    tags.includes("herald") ||
    tags.includes("aura") ||
    tags.includes("buff") ||
    name.startsWith("herald of ") ||
    name.includes("wind dancer") ||
    name.includes("ghost dance") ||
    name.includes("cast on ")
  );
}

/**
 * 현재 단계의 활성 스킬 그룹들을 Maxroll식 세로 링크 트리 구조로 정리한다.
 * - 주력 스킬을 맨 앞에 두고, 이전 단계 같은 액티브 스킬에 없던 보조 젬에는 `isNew: true`를 표시한다.
 */
export function extractSkillLinkGroups(
  current: GuideStageSnapshot | null | undefined,
  previous: GuideStageSnapshot | null | undefined,
  maxGroups = 4,
): SkillLinkTreeGroup[] {
  if (!current?.skills?.groups?.length) return [];

  // 이전 단계 액티브 스킬별 보조 젬 이름 집합
  const prevSupportsByActive = new Map<string, Set<string>>();
  for (const grp of previous?.skills?.groups ?? []) {
    if (!grp.enabled) continue;
    const act = pickMainGem(grp);
    if (!act) continue;
    const key = act.name.trim().toLowerCase();
    const set = prevSupportsByActive.get(key) ?? new Set<string>();
    for (const gm of grp.gems) {
      if (gm.support && gm.enabled) set.add(gm.name.trim().toLowerCase());
    }
    prevSupportsByActive.set(key, set);
  }

  const mainIdx = current.skills.mainSocketGroup;
  const result: SkillLinkTreeGroup[] = [];

  for (const grp of current.skills.groups) {
    if (!grp.enabled || !grp.gems.length) continue;
    const activeGem = pickMainGem(grp);
    if (!activeGem) continue;

    const prevSet = prevSupportsByActive.get(activeGem.name.trim().toLowerCase());
    const supports: SkillLinkSupportItem[] = [];
    for (const gm of grp.gems) {
      if (gm === activeGem || !gm.enabled) continue;
      if (!gm.support && grp.gems.filter((x) => !x.support && x.enabled).length === 1) continue;
      const isNew = Boolean(
        previous && prevSet && !prevSet.has(gm.name.trim().toLowerCase()),
      );
      supports.push({ gem: gm, isNew });
    }

    result.push({
      groupIndex: grp.index,
      label: grp.label || "",
      isMain: grp.index === mainIdx,
      isPersistent: isPersistentSkillGem(activeGem),
      activeGem,
      supports,
    });
  }

  result.sort((a, b) => {
    if (a.isMain !== b.isMain) return a.isMain ? -1 : 1;
    if (a.isPersistent !== b.isPersistent) return a.isPersistent ? 1 : -1;
    if (b.supports.length !== a.supports.length) return b.supports.length - a.supports.length;
    return a.groupIndex - b.groupIndex;
  });

  return result.slice(0, maxGroups);
}

/**
 * 현재 단계에 할당된 전직 주요 노드 · 핵심(Keystone) · 새로 할당된 주요(Notable) 노드를 추출한다.
 */
export function extractHighlightPassives(
  current: GuideStageSnapshot | null | undefined,
  previous: GuideStageSnapshot | null | undefined,
  treeLayout: TreeLayout | null | undefined,
  maxNewNotables = 6,
): {
  ascendancyNodes: HighlightPassiveItem[];
  keystones: HighlightPassiveItem[];
  newNotables: HighlightPassiveItem[];
} {
  if (!current || !treeLayout?.nodes?.length) {
    return { ascendancyNodes: [], keystones: [], newNotables: [] };
  }

  const curAlloc = new Set<number>(current.tree?.allocatedIds ?? []);
  const prevAlloc = previous ? new Set<number>(previous.tree?.allocatedIds ?? []) : null;

  const ascendancyNodes: HighlightPassiveItem[] = [];
  const keystones: HighlightPassiveItem[] = [];
  const newNotables: HighlightPassiveItem[] = [];
  const seenIds = new Set<number>();

  for (const node of treeLayout.nodes) {
    if (!curAlloc.has(node.id) || seenIds.has(node.id)) continue;
    seenIds.add(node.id);
    const nodeType = (node.type || "").toLowerCase();
    if (
      node.isAscendancyStart ||
      nodeType === "classstart" ||
      nodeType === "ascendclassstart" ||
      nodeType === "normal" ||
      nodeType === "onlyimage" ||
      nodeType === "socket"
    ) {
      continue;
    }
    const isNew = prevAlloc ? !prevAlloc.has(node.id) : false;

    if (node.ascendancy && (nodeType === "notable" || nodeType === "keystone")) {
      ascendancyNodes.push({ node, category: "ascendancy", isNew });
    } else if (!node.ascendancy && nodeType === "keystone") {
      keystones.push({ node, category: "keystone", isNew });
    } else if (!node.ascendancy && nodeType === "notable" && isNew) {
      newNotables.push({ node, category: "notable", isNew: true });
    }
  }

  // 새로 추가된 노드가 눈에 잘 띄게 정렬하되 기존 전직 노드의 안정적 순서 유지
  ascendancyNodes.sort((a, b) => Number(a.isNew) - Number(b.isNew) || a.node.id - b.node.id);
  keystones.sort((a, b) => Number(b.isNew) - Number(a.isNew) || a.node.id - b.node.id);

  return {
    ascendancyNodes,
    keystones,
    newNotables: newNotables.slice(0, maxNewNotables),
  };
}

const REF_TOKEN_RE = /\[\[\s*(item|gem|socketable|passive|slot|skill)\s*:([^\[\]\n]+)\]\]/gi;

/** 텍스트에서 `[[kind:target]]` 참조 토큰을 위치와 함께 파싱한다 */
export function parseGuideRefTokens(text: string): ParsedRefToken[] {
  if (!text) return [];
  const out: ParsedRefToken[] = [];
  for (const match of text.matchAll(REF_TOKEN_RE)) {
    const raw = match[0];
    const kind = match[1].toLowerCase() as ParsedRefToken["kind"];
    const target = match[2].split("|")[0].trim();
    const index = match.index ?? 0;
    if (!target) continue;
    out.push({ raw, kind, target, index, end: index + raw.length });
  }
  return out;
}

/**
 * FAQ 답변 내용에 맞춰 질문 행 우측에 표시할 시각 앵커를 지능적으로 결정한다.
 * - "A 에서 B", "A → B", "A -> B", "A 대신 B" 패턴이면 전/후 한 쌍(`pair`)으로 표시해 교체 전 장비만 오표기하는 문제를 막는다.
 * - 명확한 단일 대상이면 `single`, 3개 이상 혼재 또는 참조 없음이면 `emblem`으로 정리한다.
 */
export function detectFaqVisualAnchor(answerText: string): FaqVisualAnchor {
  const tokens = parseGuideRefTokens(answerText);
  if (tokens.length === 0) return { kind: "emblem" };

  // 인접한 두 토큰 사이에 교체/비교 연결어가 있는지 확인
  for (let i = 0; i < tokens.length - 1; i += 1) {
    const a = tokens[i];
    const b = tokens[i + 1];
    const between = answerText.slice(a.end, b.index);
    if (
      between.length <= 24 &&
      /(?:→|->|=>|에서|대신|대체|vs\.?|to\b|into\b)/i.test(between) &&
      a.target !== b.target
    ) {
      return { kind: "pair", before: a, after: b };
    }
  }

  // 중복 제거 후 고유 대상이 1개면 단일 아이콘으로 표시
  const unique = new Map<string, ParsedRefToken>();
  for (const tok of tokens) {
    unique.set(`${tok.kind}:${tok.target}`, tok);
  }
  if (unique.size === 1) {
    return { kind: "single", token: tokens[0] };
  }

  return { kind: "emblem" };
}
