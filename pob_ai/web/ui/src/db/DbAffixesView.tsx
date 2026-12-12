import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Pin,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Tag,
  Wrench,
  X,
} from "lucide-react";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import { affixesPath, readAffixes, useDbResource } from "./data";
import { ResourceError } from "./DbNotice";
import { dbPath } from "./route";
import type { DbAffixFamily, DbAffixItemType, DbAffixPool, DbAffixTier } from "./types";

interface Props {
  game: GameId;
  params: URLSearchParams;
  navigate: (url: string, replace?: boolean) => void;
}

const ARMOUR_SLOTS = ["body", "helmet", "gloves", "boots"] as const;
const JEWELLERY_SLOTS = ["amulet", "ring", "belt"] as const;
const OFFHAND_SLOTS = ["offhand"] as const;
const CONSUMABLE_SLOTS = ["jewel", "flask", "charm", "other"] as const;

// PoE 1(13종)·PoE 2(18종) 무기를 역할·손잡이 기준으로 명확히 4분류
const WEAPON_SUBGROUPS: ReadonlyArray<{
  key: string;
  ko: string;
  en: string;
  types: readonly string[];
}> = [
  {
    key: "ranged",
    ko: "원거리",
    en: "Ranged",
    types: ["Bow", "Crossbow"],
  },
  {
    key: "caster",
    ko: "주문·특수",
    en: "Caster / Special",
    types: ["Wand", "Staff", "Sceptre", "Talisman", "Trap Tool"],
  },
  {
    key: "one_hand",
    ko: "한손 근접",
    en: "1H Melee",
    types: [
      "Dagger",
      "Claw",
      "One Hand Sword",
      "One Handed Sword",
      "Thrusting One Handed Sword",
      "One Hand Axe",
      "One Handed Axe",
      "One Hand Mace",
      "One Handed Mace",
      "Spear",
      "Flail",
    ],
  },
  {
    key: "two_hand",
    ko: "양손 근접",
    en: "2H Melee",
    types: [
      "Quarterstaff",
      "Warstaff",
      "Two Hand Sword",
      "Two Handed Sword",
      "Two Hand Axe",
      "Two Handed Axe",
      "Two Hand Mace",
      "Two Handed Mace",
    ],
  },
];

const ITEM_TYPE_KO: Record<string, string> = {
  "Body Armour": "갑옷",
  Helmet: "투구",
  Gloves: "장갑",
  Boots: "장화",
  Shield: "방패",
  Focus: "집중구",
  Buckler: "버클러",
  Quiver: "화살통",
  Ring: "반지",
  Amulet: "목걸이",
  Belt: "허리띠",
  Bow: "활",
  Crossbow: "석궁",
  Wand: "마법봉",
  Staff: "지팡이",
  Quarterstaff: "육척봉",
  Warstaff: "전투 지팡이",
  Sceptre: "셉터",
  Spear: "창",
  Flail: "도리깨",
  Talisman: "탈리스만",
  "Trap Tool": "함정 도구",
  Dagger: "단검",
  Claw: "클로",
  "One Hand Axe": "한손 도끼",
  "One Handed Axe": "한손 도끼",
  "Two Hand Axe": "양손 도끼",
  "Two Handed Axe": "양손 도끼",
  "One Hand Mace": "한손 철퇴",
  "One Handed Mace": "한손 철퇴",
  "Two Hand Mace": "양손 철퇴",
  "Two Handed Mace": "양손 철퇴",
  "One Hand Sword": "한손 검",
  "One Handed Sword": "한손 검",
  "Thrusting One Handed Sword": "찌르기 검",
  "Two Hand Sword": "양손 검",
  "Two Handed Sword": "양손 검",
  Jewel: "주얼",
  Flask: "플라스크",
  Charm: "부적",
};

const DEFENCE_LABELS: Record<string, [string, string]> = {
  ar: ["방어도 (STR)", "Armour (STR)"],
  ev: ["회피 (DEX)", "Evasion (DEX)"],
  es: ["에너지 보호막 (INT)", "Energy Shield (INT)"],
  ar_ev: ["방어도/회피", "AR / EV"],
  ar_es: ["방어도/보호막", "AR / ES"],
  ev_es: ["회피/보호막", "EV / ES"],
  ar_ev_es: ["방어도/회피/보호막", "AR / EV / ES"],
  ward: ["수호 (Ward)", "Ward"],
  ruby: ["루비 (힘)", "Ruby (STR)"],
  emerald: ["에메랄드 (민첩)", "Emerald (DEX)"],
  sapphire: ["사파이어 (지능)", "Sapphire (INT)"],
};

const POOL_LABELS: Record<DbAffixPool, [string, string]> = {
  item: ["기본", "Explicit"],
  desecrated: ["심연 모독", "Desecrated"],
  jewel: ["주얼", "Jewel"],
  flask: ["플라스크", "Flask"],
  charm: ["부적", "Charm"],
};

const FEATURED_TAGS: ReadonlyArray<{ key: string; ko: string; en: string }> = [
  { key: "life", ko: "생명력", en: "Life" },
  { key: "mana", ko: "마나", en: "Mana" },
  { key: "defences", ko: "방어", en: "Defences" },
  { key: "resistance", ko: "저항", en: "Resistance" },
  { key: "attribute", ko: "속성", en: "Attribute" },
  { key: "damage", ko: "피해", en: "Damage" },
  { key: "attack", ko: "공격", en: "Attack" },
  { key: "caster", ko: "시전", en: "Caster" },
  { key: "speed", ko: "속도", en: "Speed" },
  { key: "critical", ko: "치명타", en: "Critical" },
  { key: "physical", ko: "물리", en: "Physical" },
  { key: "elemental", ko: "원소", en: "Elemental" },
  { key: "fire", ko: "화염", en: "Fire" },
  { key: "cold", ko: "냉기", en: "Cold" },
  { key: "lightning", ko: "번개", en: "Lightning" },
  { key: "chaos", ko: "카오스", en: "Chaos" },
  { key: "minion", ko: "소환수", en: "Minion" },
  { key: "ailment", ko: "상태이상", en: "Ailment" },
  { key: "gem", ko: "젬 레벨", en: "Gem" },
  { key: "block", ko: "막기", en: "Block" },
];

// 펼침 상세 메타 바에서 원문 태그가 그대로 노출되지 않도록 보조 한국어 매핑 보강
const EXTRA_TAG_KO: Record<string, string> = {
  resource: "자원",
  weapon: "무기",
  armour: "방어구",
  jewellery: "장신구",
  caster_damage: "시전 피해",
  attack_damage: "공격 피해",
  elemental_damage: "원소 피해",
  physical_damage: "물리 피해",
  chaos_damage: "카오스 피해",
  fire_damage: "화염 피해",
  cold_damage: "냉기 피해",
  lightning_damage: "번개 피해",
  damage_over_time: "지속 피해",
  dot: "지속 피해",
  critical_strike: "치명타",
  bleed: "출혈",
  poison: "중독",
  ignite: "점화",
  freeze: "동결",
  chill: "냉각",
  shock: "감전",
  stun: "기절",
  curse: "저주",
  aura: "오라",
  spirit: "정신력",
  accuracy: "명중",
  evasion: "회피",
  energy_shield: "에너지 보호막",
  thorns: "가시",
  projectile: "투사체",
  area: "범위",
  duration: "지속시간",
  leech: "흡수",
  regen: "재생",
  life_regen: "생명력 재생",
  mana_regen: "마나 재생",
  movement: "이동",
  rarity: "희귀도",
  socket: "소켓",
  charge: "충전",
  frenzy: "격분",
  power: "권능",
  endurance: "인내",
  totem: "토템",
  trap: "함정",
  mine: "지뢰",
  brand: "낙인",
  warcry: "함성",
  guard: "방어 스킬",
  herald: "전령",
  mark: "징표",
  companion: "동료",
  presence: "존재감",
  flask: "플라스크",
  charm: "부적",
  skill: "스킬",
  drop: "드랍",
  desecrated: "심연 모독",
  abyss: "심연",
  eldritch: "섬뜩한",
  influence: "영향력",
  veiled: "장막",
};

const TAG_KO_MAP: Record<string, string> = {
  ...EXTRA_TAG_KO,
  ...Object.fromEntries(FEATURED_TAGS.map((item) => [item.key, item.ko])),
};

const ILVL_PRESETS = [0, 50, 65, 75, 81, 82, 84, 86] as const;
const MAX_PIN_PER_SIDE = 3;

// 옵션 문구 내 롤 범위·수치 강조용 정규식 (예: +(225-250), (100-110)%, +45%)
const STAT_NUM_RE =
  /([+-]?(?:\(\d+(?:\.\d+)?[-–~]\d+(?:\.\d+)?\)|\d+(?:\.\d+)?[-–~]\d+(?:\.\d+)?|\d+(?:\.\d+)?)%?)/g;

function renderStatText(text: string) {
  const parts = text.split(STAT_NUM_RE);
  if (parts.length <= 1) return text;
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <span key={idx} className="db-affix-num">
        {part}
      </span>
    ) : (
      <Fragment key={idx}>{part}</Fragment>
    ),
  );
}

interface ResolvedTier {
  tier: DbAffixTier;
  // 베이스 적격 기준 원본 티어 순위 (ilvl 필터로 재넘버링되지 않음)
  rank: number;
  weight: number;
  statsDisplay: string[];
  statsEn: string[];
  pobStatsDisplay?: string[];
}

interface ResolvedFamily {
  family: DbAffixFamily;
  tiers: ResolvedTier[];
  baseTotalTiers: number;
  bestRank: number;
  worstRank: number;
  totalWeight: number;
  maxLevel: number;
  t1RequiredLevel: number;
  t1Weight: number;
  headline: string;
  headlineEn: string;
  hasChanged: boolean;
  hasNew: boolean;
  isUnverifiedInClient: boolean;
  searchText: string;
}

interface BaseFamilyInfo {
  family: DbAffixFamily;
  headline: string;
  t1RequiredLevel: number;
  t1Weight: number;
  isUnverifiedInClient: boolean;
  matchesCurrentIlvl: boolean;
}

function tierWeights(family: DbAffixFamily, tier: DbAffixTier): Record<string, number> {
  return tier.weights ?? family.weights;
}

function tierDefences(family: DbAffixFamily, tier: DbAffixTier): string[] | undefined {
  if (tier.defences !== undefined) {
    return tier.defences.length > 0 ? tier.defences : undefined;
  }
  return family.defences && family.defences.length > 0 ? family.defences : undefined;
}

function formatPct(pct: number): string {
  if (pct >= 10) return `${pct.toFixed(1)}%`;
  if (pct >= 0.1) return `${pct.toFixed(2)}%`;
  return `${pct.toFixed(3)}%`;
}

export function DbAffixesView({ game, params, navigate }: Props) {
  const { t, isKo } = useI18n();
  const { packs, translateStatLine } = useGameI18n();
  const resource = useDbResource(affixesPath(game), (signal) => readAffixes(game, signal));
  const data = resource.data;

  const rawItemType = params.get("itemType") ?? "";
  const selectedType = useMemo(() => {
    if (!data || data.itemTypes.length === 0) return "";
    if (rawItemType === "__all__") return "__all__";
    if (rawItemType && data.itemTypes.some((it) => it.type === rawItemType)) {
      return rawItemType;
    }
    if (data.itemTypes.some((it) => it.type === "Body Armour")) return "Body Armour";
    return data.itemTypes[0].type;
  }, [data, rawItemType]);

  const activeTypeMeta: DbAffixItemType | undefined = useMemo(
    () => data?.itemTypes.find((it) => it.type === selectedType),
    [data, selectedType],
  );

  const selectedDef = useMemo(() => {
    const def = params.get("def") ?? "";
    if (!def || !activeTypeMeta?.defences.includes(def)) return "";
    return def;
  }, [params, activeTypeMeta]);

  const selectedPool = params.get("pool") ?? "";
  const selectedSide = params.get("side") ?? "";
  const selectedTag = params.get("tag") ?? "";
  const onlyChanged = params.get("changed") === "1";
  const ilvlRaw = Number.parseInt(params.get("ilvl") ?? "0", 10);
  const maxIlvl = Number.isFinite(ilvlRaw) && ilvlRaw > 0 ? Math.min(100, ilvlRaw) : 0;
  const q = params.get("q") ?? "";

  const [draft, setDraft] = useState(q);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  // 크래프팅 목표 핀: 장비 유형별 접두 최대 3 / 접미 최대 3 (검색·태그·풀 필터와 독립 유지)
  const [pinnedIds, setPinnedIds] = useState<string[]>([]);
  const [plannerOpen, setPlannerOpen] = useState(false);
  // 열별 심연 모독 하위 섹션 접힘 상태
  const [collapsedDesecrated, setCollapsedDesecrated] = useState<Record<string, boolean>>({});

  // 팝오버(무기 / 보조·기타 / 모바일 전체 / 태그) 및 모바일 보조필터·탭 상태
  const [openMenu, setOpenMenu] = useState<null | "weapons" | "others" | "all" | "tags">(null);
  const [menuQuery, setMenuQuery] = useState("");
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);
  const [mobileSide, setMobileSide] = useState<"Prefix" | "Suffix">("Prefix");

  const weaponMenuRef = useRef<HTMLDivElement>(null);
  const otherMenuRef = useRef<HTMLDivElement>(null);
  const allMenuRef = useRef<HTMLDivElement>(null);
  const tagMenuRef = useRef<HTMLDivElement>(null);
  const menuSearchRef = useRef<HTMLInputElement>(null);
  const composing = useRef(false);

  useEffect(() => {
    if (!composing.current) setDraft(q);
  }, [q]);

  useEffect(() => {
    setPinnedIds([]);
    setPlannerOpen(false);
  }, [game, selectedType, selectedDef]);

  // URL의 side 파라미터가 바뀌면 모바일 탭도 동기화
  useEffect(() => {
    if (selectedSide === "Prefix" || selectedSide === "Suffix") {
      setMobileSide(selectedSide);
    }
  }, [selectedSide]);

  // 팝오버 바깥 클릭 · Escape 키 닫기
  useEffect(() => {
    if (!openMenu) return;
    const onMouseDown = (ev: MouseEvent) => {
      const target = ev.target as Node;
      const activeRef =
        openMenu === "weapons"
          ? weaponMenuRef
          : openMenu === "others"
            ? otherMenuRef
            : openMenu === "all"
              ? allMenuRef
              : tagMenuRef;
      if (activeRef.current && !activeRef.current.contains(target)) {
        setOpenMenu(null);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") setOpenMenu(null);
    };
    document.addEventListener("mousedown", onMouseDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onMouseDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [openMenu]);

  useEffect(() => {
    if (openMenu === "weapons" || openMenu === "all") {
      setMenuQuery("");
      requestAnimationFrame(() => menuSearchRef.current?.focus());
    }
  }, [openMenu]);

  const updateParam = useCallback(
    (updates: Record<string, string>) => {
      const next = new URLSearchParams(params);
      for (const [k, v] of Object.entries(updates)) {
        if (v) next.set(k, v);
        else next.delete(k);
      }
      navigate(dbPath(game, "affixes", undefined, next), true);
    },
    [game, navigate, params],
  );

  const resetFilters = () => {
    const next = new URLSearchParams();
    if (selectedType && selectedType !== "Body Armour") {
      next.set("itemType", selectedType);
    }
    navigate(dbPath(game, "affixes", undefined, next), true);
  };

  const formatTypeLabel = useCallback(
    (itemType: string) => {
      if (itemType === "__all__") return isKo ? "전체 장비" : "All Types";
      return isKo ? ITEM_TYPE_KO[itemType] ?? itemType : itemType;
    },
    [isKo],
  );

  const formatTagLabel = useCallback(
    (tag: string) => (isKo ? TAG_KO_MAP[tag] ?? tag : tag),
    [isKo],
  );

  // 한국어 번역 헬퍼: 1.0 클라이언트 CSD 한국어 원문이 있으면 최우선 사용하고, 없으면 공식 사전 매칭
  const translateStats = useCallback(
    (stats: string[], statsKo?: string[]): string[] => {
      if (!isKo) return stats;
      if (statsKo && statsKo.length > 0) return statsKo;
      if (stats.length > 1) {
        const joined = stats.join(" ");
        const merged = translateStatLine(game, joined);
        if (merged.origin === "official") {
          return [merged.text];
        }
      }
      return stats.map((line) => translateStatLine(game, line).text);
    },
    [game, isKo, translateStatLine],
  );

  // 장비 변경 시 호환되는 방어 베이스·모드 풀 선택은 유지하고 무효한 값만 해제
  const selectItemType = useCallback(
    (nextType: string) => {
      const nextMeta = data?.itemTypes.find((it) => it.type === nextType);
      const nextDef =
        selectedDef && nextMeta?.defences.includes(selectedDef) ? selectedDef : "";
      const nextPool =
        selectedPool &&
        data?.families.some(
          (fam) =>
            fam.pool === selectedPool &&
            (nextType === "__all__" ||
              fam.tiers.some((tr) => (tierWeights(fam, tr)[nextType] ?? 0) > 0)),
        )
          ? selectedPool
          : "";
      updateParam({ itemType: nextType, def: nextDef, pool: nextPool });
      setOpenMenu(null);
    },
    [data, selectedDef, selectedPool, updateParam],
  );

  // 장비 유형을 방어구·장신구·무기 4분류·보조장비·주얼/플라스크/부적으로 정돈
  const categorizedItems = useMemo(() => {
    if (!data) {
      return {
        armour: [] as DbAffixItemType[],
        jewellery: [] as DbAffixItemType[],
        weaponGroups: [] as Array<{ key: string; ko: string; en: string; items: DbAffixItemType[] }>,
        otherGroups: [] as Array<{ key: string; ko: string; en: string; items: DbAffixItemType[] }>,
        allGroups: [] as Array<{ key: string; ko: string; en: string; items: DbAffixItemType[] }>,
        weaponTypes: new Set<string>(),
        otherTypes: new Set<string>(),
      };
    }

    const bySlotOrder = (slots: readonly string[]) =>
      data.itemTypes
        .filter((it) => slots.includes(it.slotGroup))
        .sort((a, b) => {
          const sa = slots.indexOf(a.slotGroup);
          const sb = slots.indexOf(b.slotGroup);
          if (sa !== sb) return sa - sb;
          return formatTypeLabel(a.type).localeCompare(formatTypeLabel(b.type), isKo ? "ko" : "en");
        });

    const armour = bySlotOrder(ARMOUR_SLOTS);
    const jewellery = bySlotOrder(JEWELLERY_SLOTS);
    const offhand = bySlotOrder(OFFHAND_SLOTS);
    const consumable = bySlotOrder(CONSUMABLE_SLOTS);

    // 무기 4분류 + 미분류 무기 자동 수집(누락·중복 방지)
    const weaponItems = data.itemTypes.filter((it) => it.slotGroup === "weapon");
    const weaponByType = new Map(weaponItems.map((it) => [it.type, it]));
    const assignedWeapons = new Set<string>();
    const weaponGroups: Array<{ key: string; ko: string; en: string; items: DbAffixItemType[] }> =
      [];

    for (const grp of WEAPON_SUBGROUPS) {
      const items: DbAffixItemType[] = [];
      for (const tName of grp.types) {
        const found = weaponByType.get(tName);
        if (found && !assignedWeapons.has(found.type)) {
          assignedWeapons.add(found.type);
          items.push(found);
        }
      }
      if (items.length > 0) {
        weaponGroups.push({ key: grp.key, ko: grp.ko, en: grp.en, items });
      }
    }

    const extraWeapons = weaponItems
      .filter((it) => !assignedWeapons.has(it.type))
      .sort((a, b) =>
        formatTypeLabel(a.type).localeCompare(formatTypeLabel(b.type), isKo ? "ko" : "en"),
      );
    if (extraWeapons.length > 0) {
      weaponGroups.push({
        key: "other_weapon",
        ko: "기타 무기",
        en: "Other Weapons",
        items: extraWeapons,
      });
    }

    const otherGroups: Array<{ key: string; ko: string; en: string; items: DbAffixItemType[] }> =
      [];
    if (offhand.length > 0) {
      otherGroups.push({ key: "offhand", ko: "보조장비", en: "Off-hand", items: offhand });
    }
    if (consumable.length > 0) {
      otherGroups.push({
        key: "consumable",
        ko: "주얼·플라스크·부적",
        en: "Jewel / Flask / Charm",
        items: consumable,
      });
    }

    const allGroups: Array<{ key: string; ko: string; en: string; items: DbAffixItemType[] }> = [];
    if (armour.length > 0) allGroups.push({ key: "armour", ko: "방어구", en: "Armour", items: armour });
    if (jewellery.length > 0) {
      allGroups.push({ key: "jewellery", ko: "장신구", en: "Jewellery", items: jewellery });
    }
    allGroups.push(...otherGroups, ...weaponGroups);

    return {
      armour,
      jewellery,
      weaponGroups,
      otherGroups,
      allGroups,
      weaponTypes: new Set(weaponItems.map((it) => it.type)),
      otherTypes: new Set([...offhand, ...consumable].map((it) => it.type)),
    };
  }, [data, formatTypeLabel, isKo]);

  // 팝오버 내 빠른 검색 필터링(무기 / 모바일 전체)
  const filterGroupsByQuery = useCallback(
    (
      groups: Array<{ key: string; ko: string; en: string; items: DbAffixItemType[] }>,
      queryStr: string,
    ) => {
      const tok = queryStr.trim().toLowerCase();
      if (!tok) return groups;
      return groups
        .map((grp) => ({
          ...grp,
          items: grp.items.filter(
            (it) =>
              it.type.toLowerCase().includes(tok) ||
              (ITEM_TYPE_KO[it.type] ?? "").toLowerCase().includes(tok),
          ),
        }))
        .filter((grp) => grp.items.length > 0);
    },
    [],
  );

  const filteredWeaponGroups = useMemo(
    () => filterGroupsByQuery(categorizedItems.weaponGroups, menuQuery),
    [categorizedItems.weaponGroups, filterGroupsByQuery, menuQuery],
  );
  const filteredAllGroups = useMemo(
    () => filterGroupsByQuery(categorizedItems.allGroups, menuQuery),
    [categorizedItems.allGroups, filterGroupsByQuery, menuQuery],
  );

  const availablePools = useMemo(() => {
    if (!data) return [];
    const set = new Set<DbAffixPool>();
    for (const fam of data.families) {
      if (selectedType === "__all__") {
        set.add(fam.pool);
        continue;
      }
      const matchesType = fam.tiers.some((tier) => (tierWeights(fam, tier)[selectedType] ?? 0) > 0);
      if (matchesType) set.add(fam.pool);
    }
    return data.pools.filter((p) => set.has(p));
  }, [data, selectedType]);

  // 적격 풀(베이스·방어·풀·ilvl)과 표시 필터(검색어·태그·변경만)를 분리 계산
  const computed = useMemo(() => {
    const _packLoaded = Boolean(packs[game]);
    void _packLoaded;
    if (!data) {
      return {
        prefixes: [] as ResolvedFamily[],
        suffixes: [] as ResolvedFamily[],
        poolPrefixWeightSum: 0,
        poolSuffixWeightSum: 0,
        hasRealWeights: false,
        canShowProb: false,
        availableTags: new Set<string>(),
        changedFamilyCount: 0,
        baseFamilyMap: new Map<string, BaseFamilyInfo>(),
      };
    }

    const tokens = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const prefixes: ResolvedFamily[] = [];
    const suffixes: ResolvedFamily[] = [];
    const availableTags = new Set<string>();
    const baseFamilyMap = new Map<string, BaseFamilyInfo>();
    const activePoolsSeen = new Set<DbAffixPool>();

    let maxWeightSeen = 0;
    let poolPrefixWeightSum = 0;
    let poolSuffixWeightSum = 0;
    let changedFamilyCount = 0;

    for (const family of data.families) {
      // 1단계: 현재 장비 + 방어 베이스 적격 티어 전체 수집 (모드 풀·ilvl 필터 전 원본 rank 확정)
      const baseEligible: Array<{ tier: DbAffixTier; weight: number; rank: number }> = [];
      for (const tier of family.tiers) {
        const weights = tierWeights(family, tier);
        let weight = 0;
        if (selectedType === "__all__") {
          for (const w of Object.values(weights)) {
            if (w > weight) weight = w;
          }
        } else {
          weight = weights[selectedType] ?? 0;
        }
        if (weight <= 0) continue;

        if (selectedDef && selectedType !== "__all__") {
          const defs = tierDefences(family, tier);
          if (defs && !defs.includes(selectedDef)) continue;
        }
        baseEligible.push({ tier, weight, rank: baseEligible.length + 1 });
      }
      if (baseEligible.length === 0) continue;

      const baseTop = baseEligible[0];
      const fallbackLabel = isKo ? "문구 미렌더" : "Unrendered stat";
      const baseTopDisplay = translateStats(baseTop.tier.stats, baseTop.tier.statsKo);
      const baseHeadline = (baseTopDisplay.length > 0 ? baseTopDisplay : [fallbackLabel]).join(
        " / ",
      );

      // 2단계: ilvl 필터 적용 (원본 rank는 유지하여 T3가 T1로 재넘버링되지 않게 방지)
      const matchingTiers =
        maxIlvl > 0 ? baseEligible.filter((item) => item.tier.level <= maxIlvl) : baseEligible;

      // 풀 필터 앞에서 baseFamilyMap 기록 -> 풀 전환 시 핀 상한(3/3) 우회 및 그룹 중복 방지
      const hasOverlay = Boolean(data.clientOverlay);
      baseFamilyMap.set(family.id, {
        family,
        headline: baseHeadline,
        t1RequiredLevel: baseTop.tier.level,
        t1Weight: baseTop.weight,
        isUnverifiedInClient: hasOverlay && !baseTop.tier.clientVerified,
        matchesCurrentIlvl: matchingTiers.length > 0,
      });

      if (selectedPool && family.pool !== selectedPool) continue;
      if (matchingTiers.length === 0) continue;

      // 적격 풀 전체 분모 누적 (검색어·태그·변경만 필터와 독립 유지)
      let famWeight = 0;
      for (const mt of matchingTiers) {
        if (mt.weight > maxWeightSeen) maxWeightSeen = mt.weight;
        famWeight += mt.weight;
      }
      activePoolsSeen.add(family.pool);
      if (family.type === "Prefix") poolPrefixWeightSum += famWeight;
      else poolSuffixWeightSum += famWeight;

      const hasChanged = matchingTiers.some(
        ({ tier }) => Boolean(tier.changedFromPob || tier.isNewInClient),
      );
      const hasNew = matchingTiers.some(({ tier }) => Boolean(tier.isNewInClient));
      if (hasChanged) changedFamilyCount += 1;

      for (const tag of family.tags) availableTags.add(tag);

      // 3단계: 표시 필터 적용 (변경만 / 태그 / 검색어)
      if (onlyChanged && !hasChanged) continue;
      if (selectedTag && !family.tags.includes(selectedTag)) continue;

      const resolvedTiers: ResolvedTier[] = matchingTiers.map(({ tier, weight, rank }) => {
        const rawDisplay = translateStats(tier.stats, tier.statsKo);
        const statsDisplay = rawDisplay.length > 0 ? rawDisplay : [fallbackLabel];
        const statsEn = tier.stats.length > 0 ? tier.stats : [family.group];
        const pobStatsDisplay =
          tier.pobStats && tier.pobStats.length > 0 ? translateStats(tier.pobStats) : undefined;
        return {
          tier,
          rank,
          weight,
          statsDisplay,
          statsEn,
          pobStatsDisplay,
        };
      });

      const top = resolvedTiers[0];
      const worst = resolvedTiers[resolvedTiers.length - 1];
      const headline = top.statsDisplay.join(" / ");
      const headlineEn = top.statsEn.join(" / ");

      const searchParts = [
        family.group,
        ...family.tags,
        ...family.tags.map((tg) => TAG_KO_MAP[tg] ?? ""),
        ...resolvedTiers.flatMap((rt) => [
          rt.tier.affix,
          rt.tier.affixKo ?? "",
          ...rt.statsDisplay,
          ...rt.statsEn,
        ]),
      ];
      const searchText = searchParts.join(" ").toLowerCase();
      if (tokens.length > 0 && !tokens.every((tok) => searchText.includes(tok))) {
        continue;
      }

      const entry: ResolvedFamily = {
        family,
        tiers: resolvedTiers,
        baseTotalTiers: baseEligible.length,
        bestRank: top.rank,
        worstRank: worst.rank,
        totalWeight: famWeight,
        maxLevel: top.tier.level,
        t1RequiredLevel: baseTop.tier.level,
        t1Weight: baseTop.weight,
        headline,
        headlineEn,
        hasChanged,
        hasNew,
        isUnverifiedInClient: hasOverlay && !top.tier.clientVerified,
        searchText,
      };
      if (family.type === "Prefix") prefixes.push(entry);
      else suffixes.push(entry);
    }

    const hasRealWeights = maxWeightSeen > 1;
    // 단일 장비 + 단일 풀일 때만 정직한 단일 롤 확률(%) 표기
    const canShowProb =
      hasRealWeights && selectedType !== "__all__" && activePoolsSeen.size === 1;

    return {
      prefixes,
      suffixes,
      poolPrefixWeightSum,
      poolSuffixWeightSum,
      hasRealWeights,
      canShowProb,
      availableTags,
      changedFamilyCount,
      baseFamilyMap,
    };
  }, [
    data,
    game,
    isKo,
    maxIlvl,
    onlyChanged,
    packs,
    q,
    selectedDef,
    selectedPool,
    selectedTag,
    selectedType,
    translateStats,
  ]);

  // 검색 결과에 현재 모바일 탭 항목이 0개이고 반대쪽에만 있으면 자동 전환
  useEffect(() => {
    if (selectedSide) return;
    if (mobileSide === "Prefix" && computed.prefixes.length === 0 && computed.suffixes.length > 0) {
      setMobileSide("Suffix");
    } else if (
      mobileSide === "Suffix" &&
      computed.suffixes.length === 0 &&
      computed.prefixes.length > 0
    ) {
      setMobileSide("Prefix");
    }
  }, [computed.prefixes.length, computed.suffixes.length, mobileSide, selectedSide]);

  const visibleFamilies = useMemo(() => {
    if (selectedSide === "Prefix") return computed.prefixes;
    if (selectedSide === "Suffix") return computed.suffixes;
    return [...computed.prefixes, ...computed.suffixes];
  }, [computed.prefixes, computed.suffixes, selectedSide]);

  const visibleTierCount = useMemo(
    () => visibleFamilies.reduce((acc, f) => acc + f.tiers.length, 0),
    [visibleFamilies],
  );

  // 크래프팅 목표 플래너 집계: 검색/태그/탭과 독립된 baseFamilyMap에서 유지
  const planner = useMemo(() => {
    const pinnedPrefixes: BaseFamilyInfo[] = [];
    const pinnedSuffixes: BaseFamilyInfo[] = [];
    for (const fid of pinnedIds) {
      const found = computed.baseFamilyMap.get(fid);
      if (!found) continue;
      if (found.family.type === "Prefix") pinnedPrefixes.push(found);
      else pinnedSuffixes.push(found);
    }
    const allPinned = [...pinnedPrefixes, ...pinnedSuffixes];
    const minRequiredIlvl = allPinned.reduce((acc, f) => Math.max(acc, f.t1RequiredLevel), 0);
    const hasUnverifiedPinned =
      Boolean(data?.clientOverlay) && allPinned.some((f) => f.isUnverifiedInClient);
    const hasIlvlExceeded =
      maxIlvl > 0 && allPinned.some((f) => !f.matchesCurrentIlvl);
    const pinnedGroups = new Set(allPinned.map((f) => f.family.group));

    return {
      prefixes: pinnedPrefixes,
      suffixes: pinnedSuffixes,
      pinnedGroups,
      total: allPinned.length,
      minRequiredIlvl,
      hasUnverifiedPinned,
      hasIlvlExceeded,
    };
  }, [computed.baseFamilyMap, data?.clientOverlay, maxIlvl, pinnedIds]);

  const togglePin = (familyId: string, side: "Prefix" | "Suffix", group: string) => {
    setPinnedIds((prev) => {
      if (prev.includes(familyId)) {
        return prev.filter((id) => id !== familyId);
      }
      const sameSideCount = prev.filter(
        (id) => computed.baseFamilyMap.get(id)?.family.type === side,
      ).length;
      if (sameSideCount >= MAX_PIN_PER_SIDE) return prev;
      // 같은 모드 그룹은 한 아이템에 중복 장착 불가
      const sameGroupExists = prev.some(
        (id) => computed.baseFamilyMap.get(id)?.family.group === group,
      );
      if (sameGroupExists) return prev;
      return [...prev, familyId];
    });
  };

  const allExpanded =
    visibleFamilies.length > 0 && visibleFamilies.every((f) => expanded[f.family.id]);

  const toggleExpandAll = () => {
    if (allExpanded) {
      setExpanded({});
      return;
    }
    const next: Record<string, boolean> = {};
    for (const f of visibleFamilies) next[f.family.id] = true;
    setExpanded(next);
  };

  const toggleFamily = (fid: string) => {
    setExpanded((prev) => ({ ...prev, [fid]: !prev[fid] }));
  };

  const secondaryFilterCount =
    (selectedPool ? 1 : 0) +
    (maxIlvl > 0 ? 1 : 0) +
    (selectedTag ? 1 : 0) +
    (onlyChanged ? 1 : 0);

  const hasActiveFilters = Boolean(
    selectedDef || selectedPool || selectedSide || selectedTag || onlyChanged || maxIlvl > 0 || q,
  );

  if (resource.error != null) {
    return (
      <section className="db-affixes-view" aria-label={t("어픽스 DB", "Affixes DB")}>
        <div className="db-affixes-container">
          <ResourceError cause={resource.error} retry={resource.retry} />
        </div>
      </section>
    );
  }

  if (resource.loading || !data) {
    return (
      <section className="db-affixes-view" aria-label={t("어픽스 DB", "Affixes DB")}>
        <div className="db-affixes-container">
          <div className="db-notice">
            {t("어픽스 크래프팅 데이터를 불러오는 중...", "Loading affix crafting data...")}
          </div>
        </div>
      </section>
    );
  }

  const clientOverlay = data.clientOverlay;
  const availableFeaturedTags = FEATURED_TAGS.filter((ft) => computed.availableTags.has(ft.key));

  const renderColumn = (
    side: "Prefix" | "Suffix",
    list: ResolvedFamily[],
    poolWeightSum: number,
  ) => {
    const title = side === "Prefix" ? t("접두어 (Prefix)", "Prefixes") : t("접미어 (Suffix)", "Suffixes");
    const sidePinnedCount = side === "Prefix" ? planner.prefixes.length : planner.suffixes.length;
    const isHiddenOnMobile = !selectedSide && mobileSide !== side;
    const regularList = list.filter((item) => item.family.pool !== "desecrated");
    const desecratedList = list.filter((item) => item.family.pool === "desecrated");
    const splitDesecrated =
      !selectedPool && regularList.length > 0 && desecratedList.length > 0;
    const desecratedCollapsed = Boolean(collapsedDesecrated[side]);

    const renderItemRow = (item: ResolvedFamily) => {
      const isOpen = Boolean(expanded[item.family.id]);
      const isPinned = pinnedIds.includes(item.family.id);
      const sameGroupPinned = !isPinned && planner.pinnedGroups.has(item.family.group);
      const pinDisabled =
        !isPinned && (sidePinnedCount >= MAX_PIN_PER_SIDE || sameGroupPinned);
      const familyPct =
        computed.canShowProb && poolWeightSum > 0
          ? (item.totalWeight / poolWeightSum) * 100
          : null;
      const minTierLevel = item.tiers[item.tiers.length - 1]?.tier.level ?? item.maxLevel;
      const isAllMode = selectedType === "__all__";
      const tierLabel = isAllMode
        ? t(`${item.tiers.length}티어`, `${item.tiers.length}T`)
        : item.bestRank === item.worstRank
          ? `T${item.bestRank}`
          : `T${item.bestRank}–T${item.worstRank}`;
      const tierCapped = !isAllMode && item.bestRank > 1;
      const tierTooltip = isAllMode
        ? t(
            `전체 장비 기준 ${item.tiers.length}티어 (ilvl ${minTierLevel}–${item.maxLevel})`,
            `${item.tiers.length} tiers across types (ilvl ${minTierLevel}–${item.maxLevel})`,
          )
        : tierCapped
          ? t(
              `현재 ilvl 조건 최고 T${item.bestRank} (베이스 전체 T1–T${item.baseTotalTiers})`,
              `Best at current ilvl: T${item.bestRank} (base T1–T${item.baseTotalTiers})`,
            )
          : t(`총 ${item.tiers.length}개 티어`, `${item.tiers.length} tiers`);
      const isUnrendered = item.tiers[0]?.tier.stats.length === 0;

      return (
        <article
          key={item.family.id}
          className={`db-affix-item ${isOpen ? "is-open" : ""} ${
            isPinned ? "is-pinned" : ""
          } ${item.family.pool === "desecrated" ? "is-desecrated" : ""}`}
        >
          <div className="db-affix-row-wrap">
            <button
              type="button"
              className="db-affix-row"
              aria-expanded={isOpen}
              onClick={() => toggleFamily(item.family.id)}
            >
              <span className="db-affix-chevron" aria-hidden="true">
                {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              </span>
              <div className="db-affix-main">
                <span
                  className={`db-affix-headline ${isUnrendered ? "is-unrendered" : ""}`}
                  title={isUnrendered ? item.family.group : undefined}
                >
                  {renderStatText(item.headline)}
                </span>
                {(item.hasNew ||
                  (!item.hasNew && item.hasChanged) ||
                  (item.family.pool === "desecrated" && !splitDesecrated)) && (
                  <span className="db-affix-inline-badges">
                    {item.hasNew && (
                      <span className="db-affix-inline-tag is-client-new">
                        {t("1.0 신규", "NEW")}
                      </span>
                    )}
                    {!item.hasNew && item.hasChanged && (
                      <span className="db-affix-inline-tag is-client-changed">
                        {t("1.0 변경", "1.0")}
                      </span>
                    )}
                    {item.family.pool === "desecrated" && !splitDesecrated && (
                      <span className="db-affix-inline-tag is-desecrated">
                        {t("모독", "Desecrated")}
                      </span>
                    )}
                  </span>
                )}
              </div>
              <div className="db-affix-meta-inline">
                <span
                  className={`db-affix-tier-badge ${tierCapped ? "is-capped" : ""}`}
                  title={tierTooltip}
                >
                  {tierLabel}
                </span>
                <span
                  className="db-affix-ilvl"
                  title={t("현재 최고 티어 요구 아이템 레벨", "Required ilvl for top shown tier")}
                >
                  {item.maxLevel}
                </span>
                {computed.canShowProb && (
                  <span
                    className="db-affix-chance"
                    title={t("가족 전체 단일 롤 비율", "Family combined roll chance")}
                  >
                    {familyPct !== null ? formatPct(familyPct) : "—"}
                  </span>
                )}
              </div>
            </button>
            {selectedType !== "__all__" && (
              <button
                type="button"
                className={`db-affix-pin-btn ${isPinned ? "is-active" : ""}`}
                disabled={pinDisabled}
                aria-pressed={isPinned}
                title={
                  isPinned
                    ? t("크래프팅 목표에서 제거", "Remove from craft target")
                    : sameGroupPinned
                      ? t(
                          "같은 모드 그룹이 이미 목표에 포함되어 있습니다",
                          "Same mod group is already pinned",
                        )
                      : pinDisabled
                        ? t(
                            `최대 ${MAX_PIN_PER_SIDE}개까지 선택 가능`,
                            `Max ${MAX_PIN_PER_SIDE} per side`,
                          )
                        : t("크래프팅 목표에 추가", "Pin to crafting target")
                }
                onClick={() => togglePin(item.family.id, item.family.type, item.family.group)}
              >
                {isPinned ? <Check size={13} /> : <Pin size={12} />}
              </button>
            )}
          </div>

          {isOpen && (
            <div className="db-affix-tiers">
              <div className="db-affix-detail-meta">
                {isKo && item.headlineEn !== item.headline && (
                  <span className="db-affix-detail-en">{item.headlineEn}</span>
                )}
                <div className="db-affix-detail-pills">
                  <span
                    className={`db-affix-pill ${
                      item.family.pool === "desecrated" ? "is-desecrated" : ""
                    }`}
                  >
                    {POOL_LABELS[item.family.pool]?.[isKo ? 0 : 1] ?? item.family.pool}
                  </span>
                  {item.isUnverifiedInClient && (
                    <span className="db-affix-pill is-pob-unverified">
                      {t("PoB 0.24 전용", "PoB 0.24 only")}
                    </span>
                  )}
                  {item.family.tags.map((tag) => (
                    <span key={tag} className="db-affix-pill">
                      {formatTagLabel(tag)}
                    </span>
                  ))}
                </div>
              </div>

              <table className="db-affix-table">
                <thead>
                  <tr>
                    <th style={{ width: 54 }}>{t("티어", "Tier")}</th>
                    <th style={{ width: 52 }}>ilvl</th>
                    <th>{t("옵션 수치", "Mod Stat")}</th>
                    <th style={{ width: 112 }}>{t("어픽스명", "Affix")}</th>
                    {computed.canShowProb && (
                      <th style={{ width: 82, textAlign: "right" }}>
                        {t("가중치", "Weight")}
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {item.tiers.map((rt) => {
                    const tierPct =
                      computed.canShowProb && poolWeightSum > 0
                        ? (rt.weight / poolWeightSum) * 100
                        : null;
                    const defs = tierDefences(item.family, rt.tier);
                    const affixKo = isKo ? rt.tier.affixKo : undefined;
                    const affixDisplay = affixKo || rt.tier.affix || "—";
                    const affixTitle =
                      affixKo && rt.tier.affix && rt.tier.affix !== affixKo
                        ? rt.tier.affix
                        : undefined;
                    const tierUnrendered = rt.tier.stats.length === 0;
                    return (
                      <tr
                        key={rt.tier.id}
                        className={[
                          !isAllMode && rt.rank === 1 ? "is-t1" : "",
                          rt.tier.changedFromPob ? "is-tier-changed" : "",
                        ]
                          .filter(Boolean)
                          .join(" ")}
                      >
                        <td className="is-tier">
                          <span>{isAllMode ? `#${rt.rank}` : `T${rt.rank}`}</span>
                          {rt.tier.isNewInClient ? (
                            <small className="is-tier-badge-new">NEW</small>
                          ) : rt.tier.changedFromPob ? (
                            <small className="is-tier-badge-chg">1.0</small>
                          ) : clientOverlay && !rt.tier.clientVerified ? (
                            <small className="is-tier-badge-pob">PoB</small>
                          ) : null}
                        </td>
                        <td className="is-ilvl">
                          {rt.tier.pobLevel != null && rt.tier.pobLevel !== rt.tier.level ? (
                            <>
                              <del className="is-pob-old">{rt.tier.pobLevel}</del>{" "}
                              <strong>{rt.tier.level}</strong>
                            </>
                          ) : (
                            rt.tier.level
                          )}
                        </td>
                        <td className="is-stat">
                          <span
                            className={`is-stat-main ${tierUnrendered ? "is-unrendered" : ""}`}
                            title={tierUnrendered ? item.family.group : undefined}
                          >
                            {renderStatText(rt.statsDisplay.join(" / "))}
                          </span>
                          {rt.pobStatsDisplay && (
                            <span
                              className="is-pob-inline"
                              title={t("PoB 0.24 이전 수치", "Previous PoB 0.24 value")}
                            >
                              ({t("이전", "was")} {rt.pobStatsDisplay.join(" / ")})
                            </span>
                          )}
                          {defs && defs.length > 0 && selectedType !== "__all__" && (
                            <span className="is-stat-def-inline">
                              {defs
                                .map((d) => DEFENCE_LABELS[d]?.[isKo ? 0 : 1] ?? d)
                                .join(" · ")}
                            </span>
                          )}
                        </td>
                        <td className="is-name" title={affixTitle}>
                          {affixDisplay}
                        </td>
                        {computed.canShowProb && (
                          <td className="is-weight">
                            <span>{rt.weight.toLocaleString()}</span>
                            {tierPct !== null && <small>{formatPct(tierPct)}</small>}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </article>
      );
    };

    return (
      <div
        className={`db-affix-col is-${side.toLowerCase()} ${
          isHiddenOnMobile ? "is-mobile-hidden" : ""
        }`}
      >
        <div className="db-affix-col-head">
          <div className="db-affix-col-title">
            <span className={`db-affix-badge is-${side.toLowerCase()}`}>
              {side === "Prefix" ? t("접두", "P") : t("접미", "S")}
            </span>
            <h3>{title}</h3>
            <span className="db-affix-count">
              {t(`${list.length}그룹`, `${list.length}`)}
            </span>
          </div>
          <div className="db-affix-col-cols" aria-hidden="true">
            {computed.canShowProb && poolWeightSum > 0 && (
              <span
                className="db-affix-weight-sum"
                title={t("베이스 적격 전체 가중치", "Eligible pool total weight")}
              >
                {t(`총 ${poolWeightSum.toLocaleString()}`, `Σ ${poolWeightSum.toLocaleString()}`)}
              </span>
            )}
            <span className="db-affix-col-h-tier">{t("티어", "Tier")}</span>
            <span className="db-affix-col-h-ilvl">ilvl</span>
            {computed.canShowProb && <span className="db-affix-col-h-pct">%</span>}
            {selectedType !== "__all__" && <span className="db-affix-col-h-pin" />}
          </div>
        </div>

        {list.length === 0 ? (
          <div className="db-affix-empty">
            {t("조건에 맞는 어픽스가 없습니다.", "No matching affixes for current filters.")}
          </div>
        ) : (
          <div className="db-affix-list">
            {splitDesecrated ? (
              <>
                {regularList.map(renderItemRow)}
                <button
                  type="button"
                  className={`db-affix-subhead is-desecrated ${
                    desecratedCollapsed ? "is-collapsed" : ""
                  }`}
                  aria-expanded={!desecratedCollapsed}
                  onClick={() =>
                    setCollapsedDesecrated((prev) => ({ ...prev, [side]: !prev[side] }))
                  }
                >
                  <span className="db-affix-subhead-left">
                    {desecratedCollapsed ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                    <strong>{t("심연 모독", "Desecrated")}</strong>
                    <span>{t(`${desecratedList.length}그룹`, `${desecratedList.length}`)}</span>
                  </span>
                  <span className="db-affix-subhead-hint">
                    {desecratedCollapsed ? t("펼치기", "Show") : t("접기", "Hide")}
                  </span>
                </button>
                {!desecratedCollapsed && desecratedList.map(renderItemRow)}
              </>
            ) : (
              list.map(renderItemRow)
            )}
          </div>
        )}
      </div>
    );
  };

  const selectedTagObj = selectedTag
    ? FEATURED_TAGS.find((ft) => ft.key === selectedTag)
    : undefined;
  const isWeaponSelected = categorizedItems.weaponTypes.has(selectedType);
  const isOtherSelected = categorizedItems.otherTypes.has(selectedType);

  return (
    <section
      className="db-affixes-view"
      aria-label={t("어픽스 크래프팅 DB", "Affixes Crafting DB")}
    >
      <div className="db-affixes-container">
        {/* 상단 2줄 슬림 컨트롤 바 */}
        <div className="db-affixes-top">
          {/* 데스크톱 1줄차: 방어구·장신구 1클릭 퀵 슬롯 + 무기 4분류/보조·기타 드롭다운 + 요약 */}
          <div className="db-affix-slot-bar" role="region" aria-label={t("장비 유형 선택", "Select equipment type")}>
            <div className="db-affix-slot-strip">
              {categorizedItems.armour.map((it) => (
                <button
                  key={it.type}
                  type="button"
                  className={`db-affix-slot-btn ${selectedType === it.type ? "is-active" : ""}`}
                  aria-pressed={selectedType === it.type}
                  onClick={() => selectItemType(it.type)}
                >
                  {formatTypeLabel(it.type)}
                </button>
              ))}

              {categorizedItems.armour.length > 0 && categorizedItems.jewellery.length > 0 && (
                <span className="db-affix-slot-sep" aria-hidden="true" />
              )}

              {categorizedItems.jewellery.map((it) => (
                <button
                  key={it.type}
                  type="button"
                  className={`db-affix-slot-btn ${selectedType === it.type ? "is-active" : ""}`}
                  aria-pressed={selectedType === it.type}
                  onClick={() => selectItemType(it.type)}
                >
                  {formatTypeLabel(it.type)}
                </button>
              ))}

              <span className="db-affix-slot-sep" aria-hidden="true" />

              {/* 무기 4분류 드롭다운 */}
              {categorizedItems.weaponGroups.length > 0 && (
                <div className="db-affix-popover-anchor" ref={weaponMenuRef}>
                  <button
                    type="button"
                    className={`db-affix-slot-btn is-drop ${
                      isWeaponSelected ? "is-active" : ""
                    } ${openMenu === "weapons" ? "is-open" : ""}`}
                    aria-expanded={openMenu === "weapons"}
                    aria-haspopup="dialog"
                    onClick={() =>
                      setOpenMenu((prev) => (prev === "weapons" ? null : "weapons"))
                    }
                  >
                    <span>
                      {isWeaponSelected ? formatTypeLabel(selectedType) : t("무기", "Weapons")}
                    </span>
                    <ChevronDown size={13} aria-hidden="true" />
                  </button>

                  {openMenu === "weapons" && (
                    <div
                      className="db-affix-popover is-weapons"
                      role="dialog"
                      aria-label={t("무기 유형 선택", "Select weapon type")}
                    >
                      <div className="db-affix-popover-search">
                        <Search size={13} aria-hidden="true" />
                        <input
                          ref={menuSearchRef}
                          type="search"
                          value={menuQuery}
                          placeholder={t("무기 검색 (예: 활, 석궁, 마법봉, 육척봉)", "Filter weapons...")}
                          onChange={(e) => setMenuQuery(e.target.value)}
                        />
                        {menuQuery && (
                          <button
                            type="button"
                            className="db-affix-clear-btn"
                            aria-label={t("지우기", "Clear")}
                            onClick={() => setMenuQuery("")}
                          >
                            <X size={13} />
                          </button>
                        )}
                      </div>
                      <div className="db-affix-popover-body">
                        {filteredWeaponGroups.map((grp) => (
                          <div key={grp.key} className="db-affix-pop-group">
                            <span className="db-affix-pop-label">{isKo ? grp.ko : grp.en}</span>
                            <div className="db-affix-chip-row">
                              {grp.items.map((it) => (
                                <button
                                  key={it.type}
                                  type="button"
                                  className={`db-affix-chip ${
                                    selectedType === it.type ? "is-active" : ""
                                  }`}
                                  onClick={() => selectItemType(it.type)}
                                >
                                  {formatTypeLabel(it.type)}
                                </button>
                              ))}
                            </div>
                          </div>
                        ))}
                        {filteredWeaponGroups.length === 0 && (
                          <div className="db-affix-pop-empty">
                            {t("일치하는 무기가 없습니다.", "No matching weapons.")}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* 보조장비 · 주얼 · 플라스크 · 부적 드롭다운 */}
              {categorizedItems.otherGroups.length > 0 && (
                <div className="db-affix-popover-anchor" ref={otherMenuRef}>
                  <button
                    type="button"
                    className={`db-affix-slot-btn is-drop ${
                      isOtherSelected ? "is-active" : ""
                    } ${openMenu === "others" ? "is-open" : ""}`}
                    aria-expanded={openMenu === "others"}
                    aria-haspopup="dialog"
                    onClick={() =>
                      setOpenMenu((prev) => (prev === "others" ? null : "others"))
                    }
                  >
                    <span>
                      {isOtherSelected
                        ? formatTypeLabel(selectedType)
                        : t("보조·주얼·기타", "Off-hand & More")}
                    </span>
                    <ChevronDown size={13} aria-hidden="true" />
                  </button>

                  {openMenu === "others" && (
                    <div
                      className="db-affix-popover is-others"
                      role="dialog"
                      aria-label={t("보조장비 및 기타 선택", "Select off-hand or other")}
                    >
                      <div className="db-affix-popover-body">
                        {categorizedItems.otherGroups.map((grp) => (
                          <div key={grp.key} className="db-affix-pop-group">
                            <span className="db-affix-pop-label">{isKo ? grp.ko : grp.en}</span>
                            <div className="db-affix-chip-row">
                              {grp.items.map((it) => (
                                <button
                                  key={it.type}
                                  type="button"
                                  className={`db-affix-chip ${
                                    selectedType === it.type ? "is-active" : ""
                                  }`}
                                  onClick={() => selectItemType(it.type)}
                                >
                                  {formatTypeLabel(it.type)}
                                </button>
                              ))}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              <span className="db-affix-slot-sep" aria-hidden="true" />

              <button
                type="button"
                className={`db-affix-slot-btn is-all ${
                  selectedType === "__all__" ? "is-active" : ""
                }`}
                aria-pressed={selectedType === "__all__"}
                onClick={() => selectItemType("__all__")}
              >
                {t("전체", "All")}
              </button>
            </div>

            <div className="db-affix-slot-right">
              <span className="db-affixes-summary">
                {t(
                  `${visibleFamilies.length.toLocaleString()}그룹 · ${visibleTierCount.toLocaleString()}티어`,
                  `${visibleFamilies.length.toLocaleString()} groups · ${visibleTierCount.toLocaleString()} tiers`,
                )}
              </span>
              <button
                type="button"
                className="db-affix-tool-btn is-compact"
                onClick={toggleExpandAll}
                disabled={visibleFamilies.length === 0}
                title={allExpanded ? t("모두 접기", "Collapse all") : t("전체 펼치기", "Expand all")}
              >
                {allExpanded ? <ChevronsDownUp size={12} /> : <ChevronsUpDown size={12} />}
                <span>
                  {allExpanded ? t("모두 접기", "Collapse") : t("전체 펼치기", "Expand")}
                </span>
              </button>
            </div>
          </div>

          {/* 2줄차(모바일에서는 1줄차): 모바일 통합 선택기 · 방어 베이스 · 검색 · 보조 필터 */}
          <div className="db-affixes-row1">
            {/* 좁은 화면/모바일 전용 통합 분류 선택기 */}
            <div className="db-affix-popover-anchor db-affix-mobile-picker" ref={allMenuRef}>
              <button
                type="button"
                className={`db-affix-picker-btn ${openMenu === "all" ? "is-open" : ""}`}
                aria-expanded={openMenu === "all"}
                aria-haspopup="dialog"
                onClick={() => setOpenMenu((prev) => (prev === "all" ? null : "all"))}
              >
                <Wrench size={14} aria-hidden="true" />
                <span className="db-affix-picker-label">{formatTypeLabel(selectedType)}</span>
                <ChevronDown size={14} aria-hidden="true" />
              </button>

              {openMenu === "all" && (
                <div
                  className="db-affix-popover is-types"
                  role="dialog"
                  aria-label={t("장비 유형 선택", "Select equipment type")}
                >
                  <div className="db-affix-popover-search">
                    <Search size={13} aria-hidden="true" />
                    <input
                      ref={menuSearchRef}
                      type="search"
                      value={menuQuery}
                      placeholder={t("장비 검색 (예: 갑옷, 활, 석궁, 반지)", "Filter item type...")}
                      onChange={(e) => setMenuQuery(e.target.value)}
                    />
                    {menuQuery && (
                      <button
                        type="button"
                        className="db-affix-clear-btn"
                        aria-label={t("지우기", "Clear")}
                        onClick={() => setMenuQuery("")}
                      >
                        <X size={13} />
                      </button>
                    )}
                  </div>

                  <div className="db-affix-popover-body">
                    {(!menuQuery.trim() ||
                      t("전체 장비", "all types")
                        .toLowerCase()
                        .includes(menuQuery.trim().toLowerCase())) && (
                      <div className="db-affix-pop-group">
                        <span className="db-affix-pop-label">{t("보기", "Scope")}</span>
                        <div className="db-affix-chip-row">
                          <button
                            type="button"
                            className={`db-affix-chip ${
                              selectedType === "__all__" ? "is-active" : ""
                            }`}
                            onClick={() => selectItemType("__all__")}
                          >
                            {t("전체 장비", "All Types")}
                          </button>
                        </div>
                      </div>
                    )}

                    {filteredAllGroups.map((grp) => (
                      <div key={grp.key} className="db-affix-pop-group">
                        <span className="db-affix-pop-label">{isKo ? grp.ko : grp.en}</span>
                        <div className="db-affix-chip-row">
                          {grp.items.map((it) => (
                            <button
                              key={it.type}
                              type="button"
                              className={`db-affix-chip ${
                                selectedType === it.type ? "is-active" : ""
                              }`}
                              onClick={() => selectItemType(it.type)}
                            >
                              {formatTypeLabel(it.type)}
                            </button>
                          ))}
                        </div>
                      </div>
                    ))}

                    {filteredAllGroups.length === 0 && (
                      <div className="db-affix-pop-empty">
                        {t("일치하는 장비 유형이 없습니다.", "No matching equipment type.")}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            {activeTypeMeta && activeTypeMeta.defences.length > 1 && (
              <select
                className="db-affix-select"
                aria-label={
                  selectedType === "Jewel" ? t("주얼 유형", "Jewel type") : t("방어 베이스", "Defence base")
                }
                value={selectedDef}
                onChange={(e) => updateParam({ def: e.target.value })}
              >
                <option value="">
                  {selectedType === "Jewel" ? t("주얼: 전체", "Jewel: All") : t("방어: 전체", "Base: All")}
                </option>
                {activeTypeMeta.defences.map((code) => (
                  <option key={code} value={code}>
                    {DEFENCE_LABELS[code]?.[isKo ? 0 : 1] ?? code}
                  </option>
                ))}
              </select>
            )}

            <div className="db-affix-search">
              <Search size={14} aria-hidden="true" />
              <input
                type="search"
                value={draft}
                placeholder={t(
                  "옵션 · 어픽스명(한/영) · 태그 검색 (예: 생명력, 공격 속도, Spirit)",
                  "Search stats, affix names, or tags...",
                )}
                onCompositionStart={() => {
                  composing.current = true;
                }}
                onCompositionEnd={(e) => {
                  composing.current = false;
                  const val = e.currentTarget.value;
                  setDraft(val);
                  updateParam({ q: val.trim() });
                }}
                onChange={(e) => {
                  const val = e.target.value;
                  setDraft(val);
                  if (!composing.current) updateParam({ q: val.trim() });
                }}
              />
              {draft && (
                <button
                  type="button"
                  className="db-affix-clear-btn"
                  aria-label={t("검색어 지우기", "Clear search")}
                  onClick={() => {
                    setDraft("");
                    updateParam({ q: "" });
                  }}
                >
                  <X size={14} />
                </button>
              )}
            </div>

            <button
              type="button"
              className={`db-affix-tool-btn db-affix-mobile-filter-btn ${
                mobileFiltersOpen || secondaryFilterCount > 0 ? "is-active" : ""
              }`}
              aria-expanded={mobileFiltersOpen}
              onClick={() => setMobileFiltersOpen((v) => !v)}
            >
              <SlidersHorizontal size={13} />
              <span>{t("필터", "Filter")}</span>
              {secondaryFilterCount > 0 && (
                <span className="db-affix-filter-badge">{secondaryFilterCount}</span>
              )}
            </button>

            {/* 보조 필터 그룹: 데스크톱에서는 검색 옆에 인라인, 모바일에서는 필터 토글 시 노출 */}
            <div className={`db-affixes-filters-inline ${mobileFiltersOpen ? "is-mobile-open" : ""}`}>
              {availablePools.length > 1 && (
                <label className="db-affix-control">
                  <span>{t("풀", "Pool")}</span>
                  <select
                    value={selectedPool}
                    onChange={(e) => updateParam({ pool: e.target.value })}
                  >
                    <option value="">{t("전체", "All")}</option>
                    {availablePools.map((p) => (
                      <option key={p} value={p}>
                        {POOL_LABELS[p]?.[isKo ? 0 : 1] ?? p}
                      </option>
                    ))}
                  </select>
                </label>
              )}

              <label className="db-affix-control">
                <span>ilvl ≤</span>
                <select
                  value={maxIlvl ? String(maxIlvl) : ""}
                  onChange={(e) => updateParam({ ilvl: e.target.value })}
                >
                  {ILVL_PRESETS.map((lv) => (
                    <option key={lv} value={lv ? String(lv) : ""}>
                      {lv === 0 ? t("제한 없음", "Any") : String(lv)}
                    </option>
                  ))}
                </select>
              </label>

              <div
                className="db-affix-side-toggle"
                role="group"
                aria-label={t("접두/접미 필터", "Prefix/Suffix filter")}
              >
                {(
                  [
                    ["", t("전체", "Both")],
                    ["Prefix", t("접두", "Prefix")],
                    ["Suffix", t("접미", "Suffix")],
                  ] as const
                ).map(([val, label]) => (
                  <button
                    key={val || "both"}
                    type="button"
                    aria-pressed={selectedSide === val}
                    onClick={() => updateParam({ side: val })}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {computed.changedFamilyCount > 0 && (
                <button
                  type="button"
                  className={`db-affix-tool-btn is-changed-toggle ${onlyChanged ? "is-active" : ""}`}
                  aria-pressed={onlyChanged}
                  onClick={() => updateParam({ changed: onlyChanged ? "" : "1" })}
                >
                  <Sparkles size={12} />
                  <span>
                    {t(
                      `1.0 변경 (${computed.changedFamilyCount})`,
                      `1.0 Changed (${computed.changedFamilyCount})`,
                    )}
                  </span>
                </button>
              )}

              {availableFeaturedTags.length > 0 && (
                <div className="db-affix-popover-anchor" ref={tagMenuRef}>
                  <button
                    type="button"
                    className={`db-affix-tool-btn ${
                      openMenu === "tags" || selectedTag ? "is-active" : ""
                    }`}
                    aria-expanded={openMenu === "tags"}
                    aria-haspopup="dialog"
                    onClick={() => setOpenMenu((prev) => (prev === "tags" ? null : "tags"))}
                  >
                    <Tag size={12} />
                    <span>{t("태그", "Tags")}</span>
                    <ChevronDown size={12} />
                  </button>

                  {openMenu === "tags" && (
                    <div
                      className="db-affix-popover is-tags is-align-right"
                      role="dialog"
                      aria-label={t("모드 태그 필터", "Mod tag filter")}
                    >
                      <div className="db-affix-tag-grid">
                        <button
                          type="button"
                          className={`db-affix-tag-chip ${!selectedTag ? "is-active" : ""}`}
                          onClick={() => {
                            updateParam({ tag: "" });
                            setOpenMenu(null);
                          }}
                        >
                          {t("전체 태그", "All tags")}
                        </button>
                        {availableFeaturedTags.map((ft) => (
                          <button
                            key={ft.key}
                            type="button"
                            className={`db-affix-tag-chip ${
                              selectedTag === ft.key ? "is-active" : ""
                            }`}
                            onClick={() => {
                              updateParam({ tag: selectedTag === ft.key ? "" : ft.key });
                              setOpenMenu(null);
                            }}
                          >
                            {isKo ? ft.ko : ft.en}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {selectedTagObj && (
                <button
                  type="button"
                  className="db-affix-active-chip"
                  onClick={() => updateParam({ tag: "" })}
                  title={t("태그 필터 해제", "Clear tag filter")}
                >
                  <span>{isKo ? selectedTagObj.ko : selectedTagObj.en}</span>
                  <X size={11} />
                </button>
              )}

              {hasActiveFilters && (
                <button type="button" className="db-affix-tool-btn" onClick={resetFilters}>
                  <RotateCcw size={12} />
                  <span>{t("초기화", "Reset")}</span>
                </button>
              )}
            </div>
          </div>
        </div>

        {/* 크래프팅 목표 플래너: 기본 1줄 요약 + 클릭 시 목표 칩 펼침 */}
        {planner.total > 0 && selectedType !== "__all__" && (
          <section
            className={`db-affix-planner ${plannerOpen ? "is-open" : ""}`}
            aria-label={t("크래프팅 목표 플래너", "Crafting Target Planner")}
          >
            <div className="db-affix-planner-head">
              <button
                type="button"
                className="db-affix-planner-toggle"
                aria-expanded={plannerOpen}
                onClick={() => setPlannerOpen((v) => !v)}
              >
                <Pin size={13} aria-hidden="true" />
                <strong>{formatTypeLabel(selectedType)}</strong>
                <span className="db-affix-planner-count">
                  {t(
                    `접두 ${planner.prefixes.length}/${MAX_PIN_PER_SIDE} · 접미 ${planner.suffixes.length}/${MAX_PIN_PER_SIDE}`,
                    `P ${planner.prefixes.length}/${MAX_PIN_PER_SIDE} · S ${planner.suffixes.length}/${MAX_PIN_PER_SIDE}`,
                  )}
                </span>
                <span className="db-affix-planner-pill is-ilvl">
                  {t(`T1 최소 ilvl ${planner.minRequiredIlvl}`, `Min T1 ilvl ${planner.minRequiredIlvl}`)}
                </span>
                {planner.hasIlvlExceeded && (
                  <span className="db-affix-planner-pill is-warn">
                    {t("현재 ilvl 초과 포함", "Exceeds ilvl")}
                  </span>
                )}
                {planner.hasUnverifiedPinned && (
                  <span className="db-affix-planner-pill is-warn">
                    {t("PoB 0.24 전용 포함", "Includes PoB-only")}
                  </span>
                )}
              </button>
              <div className="db-affix-planner-actions">
                <button
                  type="button"
                  className="db-affix-tool-btn is-compact"
                  onClick={() => setPlannerOpen((v) => !v)}
                >
                  {plannerOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                  <span>{plannerOpen ? t("접기", "Hide") : t("목록", "List")}</span>
                </button>
                <button
                  type="button"
                  className="db-affix-tool-btn is-compact"
                  onClick={() => setPinnedIds([])}
                >
                  <X size={12} />
                  <span>{t("비우기", "Clear")}</span>
                </button>
              </div>
            </div>

            {plannerOpen && (
              <div className="db-affix-planner-chips">
                {[...planner.prefixes, ...planner.suffixes].map((fam) => {
                  const sideWeight =
                    fam.family.type === "Prefix"
                      ? computed.poolPrefixWeightSum
                      : computed.poolSuffixWeightSum;
                  const t1Pct =
                    computed.canShowProb && sideWeight > 0 && fam.t1Weight > 0
                      ? (fam.t1Weight / sideWeight) * 100
                      : null;
                  return (
                    <div
                      key={fam.family.id}
                      className={`db-affix-planner-chip is-${fam.family.type.toLowerCase()} ${
                        !fam.matchesCurrentIlvl ? "is-exceeded" : ""
                      }`}
                    >
                      <span className={`db-affix-badge is-${fam.family.type.toLowerCase()}`}>
                        {fam.family.type === "Prefix" ? t("접두", "P") : t("접미", "S")}
                      </span>
                      <span className="db-affix-planner-text">{fam.headline}</span>
                      <span className="db-affix-planner-sub">
                        ilvl {fam.t1RequiredLevel}
                        {!fam.matchesCurrentIlvl ? ` (${t("초과", "over")})` : ""}
                        {t1Pct !== null ? ` · T1 ${formatPct(t1Pct)}` : ""}
                      </span>
                      <button
                        type="button"
                        aria-label={t("목표에서 제거", "Remove target")}
                        onClick={() => togglePin(fam.family.id, fam.family.type, fam.family.group)}
                      >
                        <X size={12} />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        )}

        {/* 모바일 전용 접두어 / 접미어 즉시 전환 탭 */}
        {!selectedSide && (
          <div
            className="db-affix-mobile-tabs"
            role="tablist"
            aria-label={t("접두어/접미어 전환", "Prefix/Suffix tabs")}
          >
            <button
              type="button"
              role="tab"
              aria-selected={mobileSide === "Prefix"}
              className={`is-prefix ${mobileSide === "Prefix" ? "is-active" : ""}`}
              onClick={() => setMobileSide("Prefix")}
            >
              <span>{t("접두어", "Prefixes")}</span>
              <em>{computed.prefixes.length}</em>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mobileSide === "Suffix"}
              className={`is-suffix ${mobileSide === "Suffix" ? "is-active" : ""}`}
              onClick={() => setMobileSide("Suffix")}
            >
              <span>{t("접미어", "Suffixes")}</span>
              <em>{computed.suffixes.length}</em>
            </button>
          </div>
        )}

        {/* 본문: 접두어 / 접미어 밀집 2열 보드 */}
        <div className={`db-affixes-board ${selectedSide ? "is-single" : ""}`}>
          {(!selectedSide || selectedSide === "Prefix") &&
            renderColumn("Prefix", computed.prefixes, computed.poolPrefixWeightSum)}
          {(!selectedSide || selectedSide === "Suffix") &&
            renderColumn("Suffix", computed.suffixes, computed.poolSuffixWeightSum)}
        </div>
      </div>
    </section>
  );
}
