// 워크스페이스(/b/<sid>) 우측 도킹형 가이드 작성 드로어
// - Google OAuth 로그인 필수 (비로그인 시 로그인 게이트)
// - PoB 프리셋(Loadout/Tree/Skill/Item) 직접 연결 & 스냅샷 캡처
// - 서버 요청 0회 자연어("번개화살")·[[·Ctrl+Space 커서 인라인 자동완성 + 좌측 패시브 트리 [노드 찍어 넣기]
// - 입력칸 하단 실시간 [아이콘] 이름 + PoE 호버 툴팁 참조 스트립 및 전체 미리보기
// - 레이스 방어 자동 초안 저장, 발행 모달(공개/링크 공유 + 깨진 링크 422 원클릭 이동), 비공개 전환/삭제

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Copy,
  Crosshair,
  ExternalLink,
  Eye,
  Globe,
  Heading2,
  Layers,
  Link2,
  Loader2,
  Lock,
  Maximize2,
  Minimize2,
  PenLine,
  Plus,
  Quote,
  RefreshCw,
  Save,
  Search,
  Target,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import editorDrawerBgUrl from "../assets/guides/editor-drawer-bg.webp";
import editorHeroArtUrl from "../assets/guides/editor-hero.webp";
import {
  getClassAccentRgb,
  getClassEmblem,
  getClassFallbackKo,
  resolveSkillElementTheme,
} from "../classEmblems";
import { GoogleGIcon } from "../components/AccountMenu";
import {
  PoeGearShieldIcon,
  PoeGuideScrollIcon,
  PoePassiveTreeIcon,
  PoeSkillGemIcon,
} from "../components/PoeIcons";
import { equipmentSlotLabel } from "../equipmentSlots";
import { useI18n } from "../i18n";
import { copyTextToClipboard, formatRelativeTime } from "../sessionStorage";
import type {
  AuthStatus,
  BuildState,
  GemEntry,
  SelectPresetRequest,
  SkillGroup,
  SlotEntry,
  TreeLayout,
} from "../types";
import { GuideBrokenLinksError, guideApi } from "./api";
import { useGuideDrawerWidth } from "./drawerResize";
import {
  GuideAutocompleteField,
  GuideFieldReferenceStrip,
} from "./GuideAutocompleteField";
import {
  GuideGemTooltip,
  GuideSlotTooltip,
  mainGroupGem,
  useGuideAssets,
  useGuideIndex,
  useGuideLanguage,
} from "./GuideEntity";
import { GuideEntityPicker } from "./GuideEntityPicker";
import { GuideRichText, GuideVideo } from "./GuideRichText";
import {
  AscendancyKeystoneStrip,
  FaqSummaryAnchor,
  GuideSectionHeader,
  SkillLinkTreeModule,
  StageGearDiffStrip,
} from "./GuideVisualModules";
import {
  BuildVisualAnchor,
  LoadoutIconTile,
  ShowcaseArtStage,
  fmtCompactStat,
} from "./GuideVisuals";
import {
  buildStageAutocompleteOverlay,
  buildStaticAutocompleteIndex,
} from "./guideAutocomplete";
import { diffStageGear } from "./guideVisualDiff";
import { guideDetailPath } from "./route";
import { GUIDE_RATING_FIELDS, GUIDE_TAGS } from "./tags";
import type {
  GuideBrokenLink,
  GuideDetail,
  GuideDocument,
  GuideRatings,
  GuideStage,
  GuideStageSnapshot,
  GuideVisibility,
  MyGuideSummary,
} from "./types";
import "./guides.css";

export interface GuideDrawerEditorProps {
  open: boolean;
  state: BuildState;
  treeLayout: TreeLayout | null;
  auth: AuthStatus | null;
  myGuides: MyGuideSummary[];
  initialGuideId?: string | null;
  pickNodeMode: boolean;
  pickedNode: { nodeId: number; treeVersion?: string; seq: number } | null;
  onTogglePickNodeMode: (active: boolean) => void;
  onFlushPendingTreeOps: () => Promise<boolean>;
  onRefreshMyGuides: () => Promise<void>;
  onOpenGuidePage: (path: string) => void;
  onClose: () => void;
}

type EditorSubTab = "stages" | "meta" | "overview";
type SaveStatus = "idle" | "dirty" | "saving" | "saved" | "error";

interface ActiveFieldTarget {
  kind: "goal" | "changes" | "notes" | "overview" | "checklist" | "faq";
  index?: number;
}

function makeStageId(): string {
  return `stage-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

function defaultRatings(ratings?: Partial<GuideRatings> | null): GuideRatings {
  return {
    mapping: ratings?.mapping ?? 3,
    bossing: ratings?.bossing ?? 3,
    defense: ratings?.defense ?? 3,
    budget: ratings?.budget ?? 3,
    leveling: ratings?.leveling ?? 3,
  };
}

function normalizeDocument(doc?: Partial<GuideDocument> | null, fallbackTitle = ""): GuideDocument {
  const stages =
    Array.isArray(doc?.stages) && doc.stages.length > 0
      ? doc.stages.map((st, idx) => ({
          stageId: st.stageId || `stage-${idx + 1}`,
          title: st.title || `단계 ${idx + 1}`,
          levelRange: st.levelRange ?? "",
          goal: st.goal ?? "",
          changes: st.changes ?? "",
          checklist: Array.isArray(st.checklist) ? st.checklist : [],
          notes: st.notes ?? "",
          linkedPresetName: st.linkedPresetName ?? null,
          snapshotId: st.snapshotId ?? null,
        }))
      : [
          {
            stageId: "stage-1",
            title: "핵심 세팅",
            levelRange: "",
            goal: "",
            changes: "",
            checklist: [],
            notes: "",
            linkedPresetName: null,
            snapshotId: null,
          },
        ];
  return {
    title: doc?.title ?? fallbackTitle,
    subtitle: doc?.subtitle ?? "",
    audience: doc?.audience ?? "",
    requirements: doc?.requirements ?? "",
    tags: Array.isArray(doc?.tags) ? doc.tags : [],
    ratings: defaultRatings(doc?.ratings),
    pros: Array.isArray(doc?.pros) ? doc.pros : [],
    cons: Array.isArray(doc?.cons) ? doc.cons : [],
    videoUrl: doc?.videoUrl ?? "",
    sourceAuthor: doc?.sourceAuthor ?? "",
    sourceUrl: doc?.sourceUrl ?? "",
    overview: doc?.overview ?? "",
    faq: Array.isArray(doc?.faq) ? doc.faq : [],
    stages,
    snapshots: doc?.snapshots && typeof doc.snapshots === "object" ? doc.snapshots : {},
  };
}

export default function GuideDrawerEditor({
  open,
  state,
  treeLayout,
  auth,
  myGuides,
  initialGuideId = null,
  pickNodeMode,
  pickedNode,
  onTogglePickNodeMode,
  onFlushPendingTreeOps,
  onRefreshMyGuides,
  onOpenGuidePage,
  onClose,
}: GuideDrawerEditorProps) {
  const { isKo, t } = useI18n();
  const { packs, translateClass, translateGem, translateItemName, translateNode } =
    useGuideLanguage(state.game);

  const {
    width: drawerWidth,
    dragging: drawerDragging,
    isWide: wide,
    toggleWide,
    resetWidth,
    handleResizePointerDown,
  } = useGuideDrawerWidth();
  const [subTab, setSubTab] = useState<EditorSubTab>("stages");
  const [previewMode, setPreviewMode] = useState(false);

  const [activeGuideId, setActiveGuideId] = useState<string | null>(initialGuideId);
  const [guideMeta, setGuideMeta] = useState<GuideDetail | null>(null);
  const [doc, setDoc] = useState<GuideDocument | null>(null);
  const [loadingGuide, setLoadingGuide] = useState(false);
  const [creatingGuide, setCreatingGuide] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [captureNotice, setCaptureNotice] = useState<string | null>(null);
  const [displacedWarnings, setDisplacedWarnings] = useState<string[]>([]);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [saveStatus, setSaveStatus] = useState<SaveStatus>("idle");
  const [activeStageIndex, setActiveStageIndex] = useState(0);
  const [presetMenuOpen, setPresetMenuOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerInitialQuery, setPickerInitialQuery] = useState("");
  const [pickerReplaceDoubleBracket, setPickerReplaceDoubleBracket] = useState(false);
  const [recentTokensList, setRecentTokensList] = useState<string[]>([]);

  const [publishModalOpen, setPublishModalOpen] = useState(false);
  const [publishVisibility, setPublishVisibility] = useState<Exclude<GuideVisibility, "draft">>("public");
  const [desiredVisibility, setDesiredVisibility] = useState<GuideVisibility>("draft");
  const [visibilityNotice, setVisibilityNotice] = useState<string | null>(null);
  const [confirmUnpublishOpen, setConfirmUnpublishOpen] = useState(false);
  const [hasUnpublishedChanges, setHasUnpublishedChanges] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [brokenLinks, setBrokenLinks] = useState<GuideBrokenLink[]>([]);
  const [copiedLink, setCopiedLink] = useState(false);

  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const drawerElRef = useRef<HTMLElement>(null);
  const presetMenuRef = useRef<HTMLDivElement>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);

  // 우측 오버레이 드로어가 열려 있을 때 워크스페이스 우상단 HUD만 겹치지 않게 오프셋 동기화 (PoB 크기는 고정)
  useEffect(() => {
    const parent = drawerElRef.current?.parentElement;
    if (!parent) return;
    if (open) {
      parent.dataset.drawerOffsetOwner = "guide";
      parent.style.setProperty("--guide-drawer-offset", `${drawerWidth}px`);
    } else if (!parent.dataset.drawerOffsetOwner || parent.dataset.drawerOffsetOwner === "guide") {
      parent.style.removeProperty("--guide-drawer-offset");
      delete parent.dataset.drawerOffsetOwner;
    }
    return () => {
      if (!parent.dataset.drawerOffsetOwner || parent.dataset.drawerOffsetOwner === "guide") {
        parent.style.removeProperty("--guide-drawer-offset");
        delete parent.dataset.drawerOffsetOwner;
      }
    };
  }, [open, drawerWidth]);
  const activeFieldRef = useRef<ActiveFieldTarget>({ kind: "changes" });
  const activeTextareaRef = useRef<HTMLTextAreaElement | HTMLInputElement | null>(null);
  const lastPickedSeqRef = useRef<number>(pickedNode?.seq ?? 0);
  const saveSeqRef = useRef(0);
  const docVersionRef = useRef(0);
  const docRef = useRef<GuideDocument | null>(null);
  docRef.current = doc;

  // 서버 요청 0회 자동완성용 정적 DB 인덱스 & 트리 에셋 (드로어 개방 시 1회 캐시 로드)
  const autocompleteIndexResource = useGuideIndex(state.game, open && Boolean(auth?.user));
  const autocompleteAssets = useGuideAssets(
    state.game,
    open ? (treeLayout?.treeVersion ?? state.tree.treeVersion) : undefined,
  );

  const rememberInsertedToken = useCallback((token: string) => {
    setRecentTokensList((prev) => [token, ...prev.filter((item) => item !== token)].slice(0, 12));
  }, []);
  const recentTokensSet = useMemo(() => new Set(recentTokensList), [recentTokensList]);

  // 정적 게임 인덱스는 doc 편집과 완전히 분리해 타이핑 시 재빌드하지 않는다
  const staticAutocompleteEntries = useMemo(
    () =>
      buildStaticAutocompleteIndex({
        game: state.game,
        dbIndex: autocompleteIndexResource.data,
        treeLayout: treeLayout?.game === state.game ? treeLayout : null,
        pack: packs[state.game],
        translateNodeName: (node) => translateNode(state.game, node).name.text,
      }),
    [state.game, autocompleteIndexResource.data, treeLayout, packs, translateNode],
  );

  // 외부에서 특정 공략 편집을 요청하면 전환
  useEffect(() => {
    if (initialGuideId && initialGuideId !== activeGuideId) {
      setActiveGuideId(initialGuideId);
    }
  }, [initialGuideId]);

  // 현재 빌드와 연결된 기존 공략이 있으면 자동 선택
  const sameGameGuides = useMemo(
    () => myGuides.filter((g) => g.game === state.game),
    [myGuides, state.game],
  );

  useEffect(() => {
    if (!open || !auth?.user || activeGuideId) return;
    const matched = myGuides.find(
      (g) => g.sourceSessionId === state.sessionId && g.game === state.game,
    );
    if (matched) {
      setActiveGuideId(matched.guideId);
    }
  }, [open, auth?.user, activeGuideId, myGuides, state.sessionId, state.game]);

  // 드로어를 닫으면 노드 찍기 모드 해제
  useEffect(() => {
    if (!open && pickNodeMode) {
      onTogglePickNodeMode(false);
    }
  }, [open, pickNodeMode, onTogglePickNodeMode]);

  // 프리셋 드롭다운 외부 클릭 닫기
  useEffect(() => {
    if (!presetMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (presetMenuRef.current && !presetMenuRef.current.contains(e.target as Node)) {
        setPresetMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [presetMenuOpen]);

  // 선택된 공략 상세 로드
  useEffect(() => {
    if (!open || !auth?.user || !activeGuideId) return;
    const controller = new AbortController();
    setLoadingGuide(true);
    setErrorBanner(null);
    setBrokenLinks([]);
    guideApi
      .get(activeGuideId, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setGuideMeta(res.guide);
        const sourceDoc = res.guide.draftDocument ?? res.guide.document;
        setDoc(normalizeDocument(sourceDoc, res.guide.title));
        setDesiredVisibility(res.guide.visibility);
        setPublishVisibility(res.guide.visibility === "unlisted" ? "unlisted" : "public");
        setVisibilityNotice(null);
        setConfirmUnpublishOpen(false);
        setHasUnpublishedChanges(Boolean(res.hasUnpublishedChanges));
        setActiveStageIndex(0);
        setSaveStatus("saved");
        setLoadingGuide(false);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setErrorBanner(formatApiError(err, isKo));
        setLoadingGuide(false);
      });
    return () => controller.abort();
  }, [open, auth?.user, activeGuideId, isKo]);

  const flushDraftSave = useCallback(async (): Promise<boolean> => {
    const currentDoc = docRef.current;
    if (!activeGuideId || !currentDoc) return true;
    const seq = ++saveSeqRef.current;
    const savedVersion = docVersionRef.current;
    setSaveStatus("saving");
    try {
      const res = await guideApi.saveDraft(activeGuideId, currentDoc);
      if (saveSeqRef.current === seq) {
        setGuideMeta(res.guide);
        // 저장 요청 도중 새 타이핑이 들어왔다면 "saved"로 덮어쓰지 않고 "dirty"를 유지해 재저장한다
        setSaveStatus(docVersionRef.current === savedVersion ? "saved" : "dirty");
      }
      return true;
    } catch (err) {
      if (saveSeqRef.current === seq) {
        setSaveStatus("error");
        setErrorBanner(formatApiError(err, isKo));
      }
      return false;
    }
  }, [activeGuideId, isKo]);

  // 초안 디바운스 자동 저장 (1.2초)
  useEffect(() => {
    if (!open || !activeGuideId || !doc || saveStatus !== "dirty") return;
    const timer = window.setTimeout(() => {
      void flushDraftSave();
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [open, activeGuideId, doc, saveStatus, flushDraftSave]);

  const updateDoc = useCallback((updater: (prev: GuideDocument) => GuideDocument) => {
    docVersionRef.current += 1;
    setDoc((prev) => {
      if (!prev) return prev;
      return updater(prev);
    });
    setHasUnpublishedChanges(true);
    setSaveStatus("dirty");
  }, []);

  const currentStageIndex = doc
    ? Math.max(0, Math.min(activeStageIndex, doc.stages.length - 1))
    : 0;
  const activeStage: GuideStage | null = doc ? doc.stages[currentStageIndex] ?? null : null;
  const activeSnapshot =
    activeStage?.snapshotId && doc?.snapshots ? doc.snapshots[activeStage.snapshotId] ?? null : null;

  // 이전 단계 스냅샷 (미리보기 장비 비교·신규 패시브 배지 자동 계산용)
  const { previousSnapshot, previousStageTitle } = useMemo(() => {
    if (!doc || currentStageIndex <= 0) {
      return {
        previousSnapshot: null as GuideStageSnapshot | null,
        previousStageTitle: undefined as string | undefined,
      };
    }
    for (let i = currentStageIndex - 1; i >= 0; i -= 1) {
      const snapId = doc.stages[i]?.snapshotId;
      if (snapId && doc.snapshots[snapId]) {
        return {
          previousSnapshot: doc.snapshots[snapId],
          previousStageTitle: doc.stages[i]?.title,
        };
      }
    }
    return {
      previousSnapshot: null as GuideStageSnapshot | null,
      previousStageTitle: undefined as string | undefined,
    };
  }, [doc, currentStageIndex]);

  const stageLeadGearIcon = useMemo(() => {
    const diffs = diffStageGear(activeSnapshot, previousSnapshot);
    return diffs[0]?.afterSlot.item?.iconUrl ?? null;
  }, [activeSnapshot, previousSnapshot]);

  // 현재 열린 PoB 워크스페이스(state) 기준 실시간 비주얼 아이덴티티 (전직·직업·스킬 변경 즉시 반영)
  const editorBuildVisual = useMemo(() => {
    const groups: SkillGroup[] = state.skills?.groups ?? [];
    const mainIdx = state.skills?.mainSocketGroup;
    let mainGroup: SkillGroup | undefined = groups.find((g) => g.index === mainIdx);
    if (!mainGroup) {
      mainGroup = groups.find((g) => g.enabled && g.gems.some((gm) => !gm.support)) ?? groups[0];
    }
    const mainGem: GemEntry | undefined = mainGroup ? mainGroupGem(mainGroup) : undefined;
    const tagList = mainGem?.tooltip?.tagString
      ? mainGem.tooltip.tagString.split(",").map((s) => s.trim()).filter(Boolean)
      : undefined;
    const className = state.summary.className || "";
    const rawAsc = state.summary.ascendClassName || "";
    const ascendancy = rawAsc && rawAsc !== "None" ? rawAsc : "";
    const mainSkillRaw = state.mainSkill?.name || mainGem?.name || "";
    const level = state.summary.level;
    const nodeCount = state.tree.allocatedIds.length;
    const sourceStats = state.stats ?? {};
    const dpsRaw =
      Number(sourceStats.FullDPS ?? 0) > 0
        ? Number(sourceStats.FullDPS)
        : Number(sourceStats.CombinedDPS ?? sourceStats.TotalDPS ?? 0);
    const ehpRaw = Number(sourceStats.TotalEHP ?? 0);
    const resolveClassText = (raw: string) => {
      if (!raw) return "";
      const tr = translateClass(state.game, raw).text;
      return isKo && tr === raw ? getClassFallbackKo(raw) : tr;
    };
    const classLabel = resolveClassText(className);
    const ascLabel = ascendancy ? resolveClassText(ascendancy) : classLabel;
    const mainSkillLabel = mainSkillRaw ? translateGem(state.game, mainSkillRaw).text : "";
    const elementTheme = resolveSkillElementTheme(tagList, mainSkillRaw);
    const accentRgb = getClassAccentRgb(className);
    const classEmblemUrl = getClassEmblem(state.game, className);
    return {
      mainGroup,
      mainGem,
      className,
      ascendancy,
      classLabel,
      ascLabel,
      mainSkillRaw,
      mainSkillLabel,
      level,
      nodeCount,
      dpsText: fmtCompactStat(dpsRaw),
      ehpText: fmtCompactStat(ehpRaw),
      elementTheme,
      accentRgb,
      classEmblemUrl,
    };
  }, [state, isKo, translateClass, translateGem]);

  // 캡처된 현재 단계 스냅샷 전용 로드아웃(스냅샷 카드 미니 아이콘·미리보기 챕터 아이콘) 및 변경 감지
  const snapshotVisual = useMemo(() => {
    const groups: SkillGroup[] = activeSnapshot?.skills?.groups ?? [];
    const mainIdx = activeSnapshot?.skills?.mainSocketGroup;
    let mainGroup: SkillGroup | undefined = groups.find((g) => g.index === mainIdx);
    if (!mainGroup) {
      mainGroup = groups.find((g) => g.enabled && g.gems.some((gm) => !gm.support)) ?? groups[0];
    }
    const mainGem: GemEntry | undefined = mainGroup ? mainGroupGem(mainGroup) : undefined;
    const supports: GemEntry[] = [];
    if (mainGroup) {
      for (const gm of mainGroup.gems) {
        if (gm === mainGem || !gm.enabled || !gm.support || !gm.iconUrl) continue;
        supports.push(gm);
        if (supports.length >= 3) break;
      }
    }
    const uniques: SlotEntry[] = [];
    const seenUniques = new Set<string>();
    for (const slot of activeSnapshot?.slots ?? []) {
      const item = slot.item;
      if (!item || !item.iconUrl) continue;
      if ((item.rarity || "").toLowerCase() !== "unique") continue;
      const key = (item.title || item.name || "").trim().toLowerCase();
      if (!key || seenUniques.has(key)) continue;
      seenUniques.add(key);
      uniques.push(slot);
      if (uniques.length >= 3) break;
    }
    const snapAsc =
      activeSnapshot?.ascendancy && activeSnapshot.ascendancy !== "None"
        ? activeSnapshot.ascendancy
        : "";
    const outdated = Boolean(
      activeSnapshot &&
        (activeSnapshot.className !== editorBuildVisual.className ||
          snapAsc !== editorBuildVisual.ascendancy ||
          activeSnapshot.level !== editorBuildVisual.level ||
          activeSnapshot.tree.allocatedIds.length !== editorBuildVisual.nodeCount ||
          (activeSnapshot.mainSkill || "") !== editorBuildVisual.mainSkillRaw),
    );
    return { mainGem, supports, uniques, outdated };
  }, [activeSnapshot, editorBuildVisual]);

  // 현재 단계 스냅샷(있을 때만 slot/skill 토큰 발급) + 현재 빌드 부스트 랭킹 오버레이
  const stageOverlay = useMemo(
    () =>
      buildStageAutocompleteOverlay({
        game: state.game,
        stageId: activeStage?.stageId,
        snapshot: activeSnapshot,
        liveState: state,
        pack: packs[state.game],
        translateItemName: (name) => translateItemName(state.game, name).text,
        translateGemName: (name) => translateGem(state.game, name).text,
        slotLabel: (slotName) => equipmentSlotLabel(slotName, isKo),
      }),
    [state, activeStage?.stageId, activeSnapshot, packs, translateItemName, translateGem, isKo],
  );

  const autocompleteEntries = useMemo(
    () =>
      stageOverlay.stageEntries.length > 0
        ? [...stageOverlay.stageEntries, ...staticAutocompleteEntries]
        : staticAutocompleteEntries,
    [stageOverlay.stageEntries, staticAutocompleteEntries],
  );

  const updateActiveStage = useCallback(
    (patch: Partial<GuideStage>) => {
      updateDoc((prev) => {
        const idx = Math.max(0, Math.min(activeStageIndex, prev.stages.length - 1));
        const nextStages = prev.stages.map((st, i) => (i === idx ? { ...st, ...patch } : st));
        return { ...prev, stages: nextStages };
      });
    },
    [activeStageIndex, updateDoc],
  );

  // 현재 포커스된 텍스트 필드에 [[...]] 토큰 또는 서식 스니펫 삽입 (노드 찍어 넣기·모달 피커·빠른 서식 툴바 공용)
  const insertTokenAtActiveField = useCallback(
    (token: string, stripDoubleBracket = false, remember = true) => {
      if (!docRef.current) return;
      const target = activeFieldRef.current;
      const el = activeTextareaRef.current;
      if (remember) {
        rememberInsertedToken(token);
      }

      // 활성 입력 요소가 살아 있으면 execCommand("insertText")로 Ctrl+Z 이력을 보존한다
      if (el && document.contains(el)) {
        const source = el.value;
        const start = el.selectionStart ?? source.length;
        const end = el.selectionEnd ?? source.length;
        const replaceStart =
          stripDoubleBracket && start >= 2 && source.slice(start - 2, start) === "[["
            ? start - 2
            : start;
        try {
          el.focus();
          el.setSelectionRange(replaceStart, end);
          if (typeof document.execCommand === "function") {
            const prevVal = el.value;
            const ok = document.execCommand("insertText", false, token);
            if (ok && el.value !== prevVal) {
              const insertedVal = el.value;
              updateDoc((prev) => {
                const idx = Math.max(0, Math.min(activeStageIndex, prev.stages.length - 1));
                if (target.kind === "overview") return { ...prev, overview: insertedVal };
                if (target.kind === "faq" && typeof target.index === "number") {
                  return {
                    ...prev,
                    faq: prev.faq.map((row, i) =>
                      i === target.index ? { ...row, a: insertedVal } : row,
                    ),
                  };
                }
                return {
                  ...prev,
                  stages: prev.stages.map((st, i) => {
                    if (i !== idx) return st;
                    if (target.kind === "goal") return { ...st, goal: insertedVal };
                    if (target.kind === "notes") return { ...st, notes: insertedVal };
                    if (target.kind === "checklist" && typeof target.index === "number") {
                      return {
                        ...st,
                        checklist: st.checklist.map((item, ci) =>
                          ci === target.index ? insertedVal : item,
                        ),
                      };
                    }
                    return { ...st, changes: insertedVal };
                  }),
                };
              });
              return;
            }
          }
        } catch {
          // execCommand 미지원 환경은 아래 React 상태 직접 치환으로 폴백
        }
      }

      const insertIntoText = (source: string): string => {
        if (el && document.contains(el)) {
          const start = el.selectionStart ?? source.length;
          const end = el.selectionEnd ?? source.length;
          const before =
            stripDoubleBracket && start >= 2 && source.slice(start - 2, start) === "[["
              ? source.slice(0, start - 2)
              : source.slice(0, start);
          const after = source.slice(end);
          const next = before + token + after;
          const nextCursor = before.length + token.length;
          window.requestAnimationFrame(() => {
            el.focus();
            el.setSelectionRange(nextCursor, nextCursor);
          });
          return next;
        }
        const trimmed =
          stripDoubleBracket && source.endsWith("[[") ? source.slice(0, -2) : source;
        return trimmed ? `${trimmed} ${token}` : token;
      };

      updateDoc((prev) => {
        const idx = Math.max(0, Math.min(activeStageIndex, prev.stages.length - 1));
        if (target.kind === "overview") {
          return { ...prev, overview: insertIntoText(prev.overview) };
        }
        if (target.kind === "faq" && typeof target.index === "number") {
          const nextFaq = prev.faq.map((row, i) =>
            i === target.index ? { ...row, a: insertIntoText(row.a) } : row,
          );
          return { ...prev, faq: nextFaq };
        }
        const nextStages = prev.stages.map((st, i) => {
          if (i !== idx) return st;
          if (target.kind === "goal") return { ...st, goal: insertIntoText(st.goal) };
          if (target.kind === "notes") return { ...st, notes: insertIntoText(st.notes ?? "") };
          if (target.kind === "checklist" && typeof target.index === "number") {
            const nextList = st.checklist.map((item, ci) =>
              ci === target.index ? insertIntoText(item) : item,
            );
            return { ...st, checklist: nextList };
          }
          return { ...st, changes: insertIntoText(st.changes) };
        });
        return { ...prev, stages: nextStages };
      });
    },
    [activeStageIndex, updateDoc, rememberInsertedToken],
  );

  // 좌측 패시브 트리 [노드 찍어 넣기] 수신
  useEffect(() => {
    if (!open || !pickedNode || pickedNode.seq === lastPickedSeqRef.current) return;
    lastPickedSeqRef.current = pickedNode.seq;
    const tv = pickedNode.treeVersion || state.tree.treeVersion || treeLayout?.treeVersion;
    const token = tv ? `[[passive:${pickedNode.nodeId}@${tv}]]` : `[[passive:${pickedNode.nodeId}]]`;
    insertTokenAtActiveField(token, false);
  }, [open, pickedNode, state.tree.treeVersion, treeLayout?.treeVersion, insertTokenAtActiveField]);

  // 422 깨진 링크 클릭 시 해당 단계·섹션으로 바로 이동
  const jumpToBrokenLink = (bl: GuideBrokenLink) => {
    if (!doc) return;
    setPublishModalOpen(false);
    setPreviewMode(false);
    const field = bl.field || "";
    const stageMatch = /^stages\[(\d+)\]/i.exec(field);
    if (stageMatch) {
      const idx = Number(stageMatch[1]);
      if (idx >= 0 && idx < doc.stages.length) {
        setActiveStageIndex(idx);
      }
      setSubTab("stages");
    } else if (field.startsWith("overview") || field.startsWith("faq")) {
      setSubTab("overview");
    } else {
      const byStageId = doc.stages.findIndex(
        (st) => bl.target.startsWith(`${st.stageId}/`) || field.includes(st.stageId),
      );
      if (byStageId >= 0) {
        setActiveStageIndex(byStageId);
        setSubTab("stages");
      }
    }
    setErrorBanner(
      t(
        `깨진 참조 이동: ${bl.token} (${bl.field}) — 해당 토큰을 수정하거나 스냅샷을 캡처해 주세요.`,
        `Jumped to broken reference: ${bl.token} (${bl.field})`,
      ),
    );
  };

  // 새 공략 초안 생성 (+ 첫 단계 현재 빌드 스냅샷 즉시 캡처)
  const handleCreateGuide = async () => {
    if (creatingGuide) return;
    setCreatingGuide(true);
    setErrorBanner(null);
    setCaptureNotice(null);
    try {
      const synced = await onFlushPendingTreeOps();
      if (!synced) {
        setCreatingGuide(false);
        return;
      }
      const asc = state.summary.ascendClassName || state.summary.className || "";
      const skill = state.mainSkill?.name || "";
      const defaultTitle =
        state.summary.name && state.summary.name !== "New Build"
          ? state.summary.name
          : [asc && translateClass(state.game, asc).text, skill && translateGem(state.game, skill).text]
              .filter(Boolean)
              .join(" ") || t("새 빌드 공략", "New Build Guide");

      const created = await guideApi.create({
        game: state.game,
        sourceSessionId: state.sessionId,
        title: defaultTitle,
        initialPresetName: state.presets?.activeLoadout ?? undefined,
      });
      setActiveGuideId(created.guideId);
      setGuideMeta(created.guide);
      setDoc(normalizeDocument(created.guide.draftDocument ?? created.guide.document, defaultTitle));
      setConfirmUnpublishOpen(false);
      setHasUnpublishedChanges(false);
      setSaveStatus("saved");
      setActiveStageIndex(0);
      await onRefreshMyGuides();
    } catch (err) {
      setErrorBanner(formatApiError(err, isKo));
    } finally {
      setCreatingGuide(false);
    }
  };

  // 현재 단계에 PoB 현재 상태 또는 특정 프리셋 캡처
  const handleCaptureStage = async (opts?: {
    preset?: SelectPresetRequest;
    presetLabel?: string;
    stageIdOverride?: string;
  }) => {
    if (!activeGuideId || !activeStage || capturing) return;
    setPresetMenuOpen(false);
    setCapturing(true);
    setErrorBanner(null);
    setCaptureNotice(null);
    setDisplacedWarnings([]);
    try {
      const synced = await onFlushPendingTreeOps();
      if (!synced) {
        setCapturing(false);
        return;
      }
      // 먼저 최신 초안을 저장해 단계 ID·제목을 서버와 맞춘다
      const savedOk = await flushDraftSave();
      if (!savedOk) {
        setCapturing(false);
        return;
      }
      const targetStageId = opts?.stageIdOverride ?? activeStage.stageId;
      const res = await guideApi.captureStage(activeGuideId, {
        sessionId: state.sessionId,
        stageId: targetStageId,
        preset: opts?.preset,
        presetLabel: opts?.presetLabel,
      });
      setGuideMeta(res.guide);
      const updatedDoc = normalizeDocument(
        res.guide.draftDocument ?? res.guide.document,
        res.guide.title,
      );
      setDoc(updatedDoc);
      // 발행된 가이드의 단계 스냅샷 캡처는 초안 문서에만 반영되므로 재발행 필요 상태를 표시한다.
      if (res.guide.visibility === "public" || res.guide.visibility === "unlisted") {
        setHasUnpublishedChanges(true);
      }
      setSaveStatus("saved");
      if (res.displaced.length > 0) {
        setDisplacedWarnings(res.displaced);
      }
      setCaptureNotice(
        opts?.presetLabel
          ? t(
              `프리셋 '${opts.presetLabel}' 스냅샷을 이 단계에 저장했습니다.`,
              `Captured preset '${opts.presetLabel}' into this stage.`,
            )
          : t("현재 빌드 스냅샷을 이 단계에 저장했습니다.", "Captured current build snapshot."),
      );
    } catch (err) {
      setErrorBanner(formatApiError(err, isKo));
    } finally {
      setCapturing(false);
    }
  };

  const handleAddStage = () => {
    if (!doc) return;
    const nextIndex = doc.stages.length;
    const newStage: GuideStage = {
      stageId: makeStageId(),
      title: t(`단계 ${nextIndex + 1}`, `Stage ${nextIndex + 1}`),
      levelRange: "",
      goal: "",
      changes: "",
      checklist: [],
      notes: "",
      linkedPresetName: null,
      snapshotId: null,
    };
    updateDoc((prev) => ({ ...prev, stages: [...prev.stages, newStage] }));
    setActiveStageIndex(nextIndex);
  };

  const handleMoveStage = (delta: -1 | 1) => {
    if (!doc) return;
    const target = currentStageIndex + delta;
    if (target < 0 || target >= doc.stages.length) return;
    updateDoc((prev) => {
      const next = [...prev.stages];
      const [moved] = next.splice(currentStageIndex, 1);
      next.splice(target, 0, moved);
      return { ...prev, stages: next };
    });
    setActiveStageIndex(target);
  };

  const handleDeleteStage = () => {
    if (!doc || doc.stages.length <= 1) return;
    updateDoc((prev) => {
      const next = prev.stages.filter((_, i) => i !== currentStageIndex);
      return { ...prev, stages: next };
    });
    setActiveStageIndex((i) => Math.max(0, i - 1));
  };

  const handleOpenPublishModal = async () => {
    setErrorBanner(null);
    setBrokenLinks([]);
    const ok = await flushDraftSave();
    if (!ok) return;
    setPublishModalOpen(true);
  };

  const handlePublish = async (visibilityOverride?: Exclude<GuideVisibility, "draft">) => {
    if (!activeGuideId || publishing) return;
    const targetVis = visibilityOverride ?? publishVisibility;
    setPublishing(true);
    setBrokenLinks([]);
    setErrorBanner(null);
    setVisibilityNotice(null);
    try {
      const ok = await flushDraftSave();
      if (!ok) {
        setPublishing(false);
        return;
      }
      const res = await guideApi.publish(activeGuideId, targetVis);
      setGuideMeta(res.guide);
      setDesiredVisibility(res.guide.visibility);
      setPublishVisibility(res.guide.visibility === "unlisted" ? "unlisted" : "public");
      setConfirmUnpublishOpen(false);
      setHasUnpublishedChanges(false);
      setSaveStatus("saved");
      setVisibilityNotice(
        targetVis === "public"
          ? t("전체 공개로 발행되었습니다.", "Published publicly.")
          : t("링크 공유 상태로 발행되었습니다.", "Published as unlisted."),
      );
      await onRefreshMyGuides();
    } catch (err) {
      if (err instanceof GuideBrokenLinksError) {
        setBrokenLinks(err.brokenLinks);
        setPublishModalOpen(true);
      } else {
        setErrorBanner(formatApiError(err, isKo));
      }
    } finally {
      setPublishing(false);
    }
  };

  const handleUnpublish = async () => {
    if (!activeGuideId || publishing) return;
    setPublishing(true);
    setErrorBanner(null);
    setVisibilityNotice(null);
    try {
      const res = await guideApi.unpublish(activeGuideId);
      setGuideMeta(res.guide);
      setDesiredVisibility("draft");
      setConfirmUnpublishOpen(false);
      setHasUnpublishedChanges(false);
      setVisibilityNotice(t("비공개(나만 보기)로 전환했습니다.", "Switched to private draft."));
      await onRefreshMyGuides();
    } catch (err) {
      setErrorBanner(formatApiError(err, isKo));
    } finally {
      setPublishing(false);
    }
  };

  // 작성 중 공개/링크 공유/비공개 선택 (발행본을 비공개로 내릴 때는 확인 단계를 거쳐 실수로 내리는 것을 방지)
  const handleSelectVisibility = async (nextVis: GuideVisibility) => {
    setVisibilityNotice(null);
    const currentlyPublished =
      Boolean(guideMeta) &&
      (guideMeta!.visibility === "public" || guideMeta!.visibility === "unlisted");
    if (nextVis === "draft" && currentlyPublished) {
      setConfirmUnpublishOpen(true);
      return;
    }
    setConfirmUnpublishOpen(false);
    setDesiredVisibility(nextVis);
    if (nextVis !== "draft") {
      setPublishVisibility(nextVis);
    }
    if (!activeGuideId || !guideMeta) return;
    if (nextVis === "draft") return;
    if (currentlyPublished && guideMeta.visibility !== nextVis) {
      await handlePublish(nextVis);
    }
  };

  const handleDeleteGuide = async () => {
    if (!activeGuideId || deleting) return;
    setDeleting(true);
    setErrorBanner(null);
    try {
      await guideApi.remove(activeGuideId);
      setDeleteModalOpen(false);
      setActiveGuideId(null);
      setGuideMeta(null);
      setDoc(null);
      setConfirmUnpublishOpen(false);
      setHasUnpublishedChanges(false);
      await onRefreshMyGuides();
    } catch (err) {
      setErrorBanner(formatApiError(err, isKo));
    } finally {
      setDeleting(false);
    }
  };

  const noopPreviewFocus = useCallback(() => {
    // 작성 드로어 미리보기에서는 호버 툴팁만 확인하고 편집 컨텍스트를 유지한다
  }, []);

  if (!open) return null;

  const isLoggedIn = Boolean(auth?.user);
  const authLoading = auth === null;
  const authEnabled = Boolean(auth?.enabled);
  const loginNextUrl = (() => {
    if (typeof window === "undefined") return "/";
    const nextParams = new URLSearchParams(window.location.search);
    nextParams.delete("auth_error");
    nextParams.set("guide", "edit");
    const qs = nextParams.toString();
    return qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
  })();
  const presets = state.presets;
  const hasAnyPreset = Boolean(
    presets &&
      (presets.loadouts.length > 0 ||
        presets.treeSpecs.length > 1 ||
        presets.skillSets.length > 1 ||
        presets.itemSets.length > 1),
  );
  const isPublished = guideMeta?.visibility === "public" || guideMeta?.visibility === "unlisted";
  const stageMissingSnapCount = doc ? doc.stages.filter((s) => !s.snapshotId).length : 0;
  const capturedStageCount = doc ? doc.stages.length - stageMissingSnapCount : 0;
  const firstMissingSnapIndex = doc ? doc.stages.findIndex((s) => !s.snapshotId) : -1;
  const heroStyle = {
    "--class-accent": editorBuildVisual.accentRgb,
    "--fx-primary": editorBuildVisual.elementTheme.primaryRgb,
    "--fx-secondary": editorBuildVisual.elementTheme.secondaryRgb,
  } as React.CSSProperties;

  const insertQuickSnippet = (snippet: string) => {
    if (previewMode) setPreviewMode(false);
    insertTokenAtActiveField(snippet, false, false);
  };

  const focusLastInput = (containerSelector: string) => {
    window.requestAnimationFrame(() => {
      const container = drawerElRef.current?.querySelector(containerSelector);
      if (!container) return;
      const inputs = container.querySelectorAll<HTMLInputElement>("input[type='text']");
      const last = inputs[inputs.length - 1];
      last?.focus();
    });
  };

  return (
    <aside
      ref={drawerElRef}
      className={`gd-drawer gd-editor-drawer ${drawerDragging ? "is-resizing" : ""}`}
      style={{ width: `${drawerWidth}px` }}
      aria-label={t("가이드 작성 드로어", "Guide authoring drawer")}
    >
      <div
        className="gd-drawer-resizer"
        role="separator"
        aria-orientation="vertical"
        aria-label={t("가이드 작성 패널 너비 조절", "Resize guide editor panel")}
        title={t("좌우로 드래그해 크기 조절 (더블클릭: 기본 폭)", "Drag to resize (double-click to reset)")}
        onPointerDown={handleResizePointerDown}
        onDoubleClick={resetWidth}
      />
      <header className="gd-drawer-head gd-editor-header">
        <div className="gd-drawer-head-left">
          <PoeGuideScrollIcon size={16} color="#e2c282" aria-hidden="true" />
          <span className="gd-drawer-title">{t("가이드 작성", "Guide Editor")}</span>
          {doc &&
            (saveStatus === "error" ? (
              <button
                type="button"
                className="gd-save-pill is-error is-clickable"
                onClick={() => void flushDraftSave()}
                title={t("클릭해 초안 저장을 다시 시도합니다", "Click to retry saving draft")}
              >
                <RefreshCw size={10} />
                <span>{t("저장 오류 · 재시도", "Error · Retry")}</span>
              </button>
            ) : (
              (() => {
                const pendingRepublish =
                  saveStatus === "saved" && isPublished && hasUnpublishedChanges;
                return (
                  <span
                    className={`gd-save-pill ${
                      saveStatus === "dirty"
                        ? "is-dirty"
                        : pendingRepublish
                          ? "is-pending-republish"
                          : saveStatus === "saved"
                            ? "is-saved"
                            : ""
                    }`}
                    title={
                      pendingRepublish
                        ? t(
                            "초안은 저장되었지만 공개본에는 아직 반영되지 않았습니다. 하단 [발행 관리 / 갱신]에서 재발행하세요.",
                            "Draft changes are saved locally but not live yet. Republish below to update the published guide.",
                          )
                        : undefined
                    }
                  >
                    {saveStatus === "saving" && <Loader2 size={10} className="spin" />}
                    {saveStatus === "saving"
                      ? t("저장 중", "Saving")
                      : saveStatus === "dirty"
                        ? t("미저장", "Unsaved")
                        : pendingRepublish
                          ? t("초안 저장됨 (재발행 필요)", "Draft saved (republish needed)")
                          : t("저장됨", "Saved")}
                  </span>
                );
              })()
            ))}
        </div>

        <div className="gd-drawer-head-actions">
          {guideMeta && isPublished && (
            <button
              type="button"
              className="gd-icon-btn"
              title={t("발행된 가이드 보기", "Open published guide")}
              onClick={() => onOpenGuidePage(guideDetailPath(guideMeta.guideId))}
            >
              <ExternalLink size={14} />
            </button>
          )}
          <button
            type="button"
            className="gd-icon-btn"
            title={wide ? t("기본 폭으로", "Dock width") : t("넓게 보기", "Wide editor")}
            onClick={toggleWide}
          >
            {wide ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
          </button>
          <button
            type="button"
            className="gd-icon-btn"
            title={t("가이드 패널 닫기", "Close guide drawer")}
            onClick={onClose}
          >
            <X size={15} />
          </button>
        </div>
      </header>

      <div className="gd-drawer-body gd-editor-body">
        {!isLoggedIn ? (
          <div className="gd-editor-welcome">
            <div className="gd-editor-welcome-hero">
              <div className="gd-editor-hero-art-layer" aria-hidden="true">
                <img src={editorHeroArtUrl} alt="" decoding="async" />
                <div className="gd-editor-hero-art-scrim" />
              </div>
              <div className="gd-editor-welcome-hero-inner">
                <div className="gd-editor-welcome-meta">
                  <span className="gd-editor-eyebrow">
                    {state.game === "poe2" ? "POE 2" : "POE 1"} · Lv.{editorBuildVisual.level}
                    {editorBuildVisual.ascLabel ? ` · ${editorBuildVisual.ascLabel}` : ""}
                  </span>
                  <h3>{t("이 빌드를 인터랙티브 가이드로 작성하세요", "Turn This Build into an Interactive Guide")}</h3>
                  <p>
                    {t(
                      "단계별 트리·장비·스킬 비교와 PoE 툴팁 자동완성으로 읽기 쉬운 공략을 만들고 공유할 수 있습니다.",
                      "Capture stage snapshots for live tree/gear diffs and write with instant PoE tooltip autocomplete.",
                    )}
                  </p>
                </div>
              </div>
            </div>

            <div className="gd-editor-welcome-steps">
              <div className="gd-editor-welcome-step">
                <span className="gd-editor-step-icon" aria-hidden="true">
                  <Layers size={15} />
                </span>
                <div className="gd-editor-step-copy">
                  <strong>{t("단계별 스냅샷 캡처", "Stage Snapshots")}</strong>
                  <span>{t("액트·맵핑·엔드게임 프리셋을 연결하면 장비 교체·스킬 링크·패시브 변화가 자동 시각화됩니다.", "Link presets to auto-generate gear diffs, skill link trees, and passive highlights.")}</span>
                </div>
              </div>
              <div className="gd-editor-welcome-step">
                <span className="gd-editor-step-icon" aria-hidden="true">
                  <PoeSkillGemIcon size={16} />
                </span>
                <div className="gd-editor-step-copy">
                  <strong>{t("이름만 입력해 툴팁 링크", "Zero-Friction Autocomplete")}</strong>
                  <span>{t("본문에 '번개화살'처럼 입력하면 커서 아래 자동완성으로 [아이콘] 툴팁이 즉시 삽입됩니다.", "Type any skill, item, or passive name directly to insert interactive PoE tooltips.")}</span>
                </div>
              </div>
              <div className="gd-editor-welcome-step">
                <span className="gd-editor-step-icon" aria-hidden="true">
                  <PoePassiveTreeIcon size={16} />
                </span>
                <div className="gd-editor-step-copy">
                  <strong>{t("좌측 트리 클릭 삽입 & 원클릭 복사", "Pick Tree Nodes & Share")}</strong>
                  <span>{t("왼쪽 패시브 노드를 찍어 바로 본문에 넣고, 독자가 내 PoB로 즉시 복사할 수 있게 발행합니다.", "Click passive nodes straight into your text and publish a 1-click PoB fork link.")}</span>
                </div>
              </div>
            </div>

            <div className="gd-editor-welcome-cta">
              <p className="gd-editor-auth-note">
                {t(
                  "가이드 초안 저장·발행·수정은 본인 소유권 보호를 위해 Google 로그인이 필요합니다.",
                  "Google sign-in is required to save drafts, publish, and keep ownership of your guides.",
                )}
              </p>
              {authLoading ? (
                <div className="gd-capture-status">
                  <Loader2 size={14} className="spin" />
                  <span>{t("로그인 설정 확인 중...", "Checking sign-in status...")}</span>
                </div>
              ) : authEnabled ? (
                <a href={api.googleLoginUrl(loginNextUrl)} className="gd-btn-primary gd-btn-full gd-google-cta">
                  <span className="gd-google-badge" aria-hidden="true">
                    <GoogleGIcon size={14} />
                  </span>
                  <span>{t("Google 로그인하고 가이드 시작하기", "Sign in with Google to Start")}</span>
                </a>
              ) : (
                <div className="gd-notice is-warn" role="status">
                  <span>
                    {t(
                      "현재 서버에 Google OAuth 환경변수(POB_GOOGLE_CLIENT_ID / POB_GOOGLE_CLIENT_SECRET)가 설정되어 있지 않아 로그인을 진행할 수 없습니다.",
                      "Google OAuth is not configured on this server (POB_GOOGLE_CLIENT_ID / POB_GOOGLE_CLIENT_SECRET).",
                    )}
                  </span>
                </div>
              )}
            </div>

            {/* 하단 빈 공간을 은은하게 채우는 PoE 다크 고딕 아틀라스 일러스트 */}
            <div className="gd-editor-welcome-art-footer" aria-hidden="true">
              <img src={editorDrawerBgUrl} alt="" loading="lazy" decoding="async" />
            </div>
          </div>
        ) : loadingGuide ? (
          <div className="gd-loading-box">
            <Loader2 size={20} className="spin" />
            <span>{t("가이드 초안을 불러오는 중...", "Loading guide draft...")}</span>
          </div>
        ) : !doc || !activeGuideId ? (
          <div className="gd-editor-welcome">
            <div className="gd-editor-welcome-hero">
              <div className="gd-editor-hero-art-layer" aria-hidden="true">
                <img src={editorHeroArtUrl} alt="" decoding="async" />
                <div className="gd-editor-hero-art-scrim" />
              </div>
              <div className="gd-editor-welcome-hero-inner">
                <div className="gd-editor-welcome-meta">
                  <span className="gd-editor-eyebrow">
                    {state.game === "poe2" ? "POE 2" : "POE 1"} · Lv.{editorBuildVisual.level}
                    {editorBuildVisual.ascLabel ? ` · ${editorBuildVisual.ascLabel}` : ""}
                    {editorBuildVisual.mainSkillLabel ? ` · ${editorBuildVisual.mainSkillLabel}` : ""}
                  </span>
                  <h3>{t("현재 빌드로 새 가이드 시작하기", "Start a Guide from Current Build")}</h3>
                  <p>
                    {t(
                      "첫 단계 스냅샷이 자동 캡처되며, 프리셋 연결과 이름 자동완성으로 바로 집필할 수 있습니다.",
                      "Your first stage snapshot is captured automatically so you can start writing right away.",
                    )}
                  </p>
                </div>
              </div>
              {(editorBuildVisual.dpsText || editorBuildVisual.ehpText || editorBuildVisual.nodeCount > 0) && (
                <div className="gd-editor-welcome-metrics">
                  {editorBuildVisual.dpsText && (
                    <span>
                      <em>DPS</em> <strong>{editorBuildVisual.dpsText}</strong>
                    </span>
                  )}
                  {editorBuildVisual.ehpText && (
                    <span>
                      <em>EHP</em> <strong>{editorBuildVisual.ehpText}</strong>
                    </span>
                  )}
                  <span>
                    <em>{t("패시브", "Nodes")}</em> <strong>{editorBuildVisual.nodeCount}</strong>
                  </span>
                </div>
              )}
            </div>

            <div className="gd-editor-welcome-cta">
              <div className="gd-editor-start-vis">
                <span className="gd-editor-vis-label">{t("작성 시 공개 설정", "Visibility")}</span>
                <div className="gd-editor-vis-segment" role="radiogroup" aria-label={t("가이드 공개 설정", "Guide visibility")}>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={desiredVisibility === "draft"}
                    className={desiredVisibility === "draft" ? "is-active is-private" : ""}
                    onClick={() => void handleSelectVisibility("draft")}
                  >
                    <Lock size={11} />
                    <span>{t("비공개", "Private")}</span>
                  </button>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={desiredVisibility === "unlisted"}
                    className={desiredVisibility === "unlisted" ? "is-active is-unlisted" : ""}
                    onClick={() => void handleSelectVisibility("unlisted")}
                  >
                    <Link2 size={11} />
                    <span>{t("링크 공유", "Unlisted")}</span>
                  </button>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={desiredVisibility === "public"}
                    className={desiredVisibility === "public" ? "is-active is-public" : ""}
                    onClick={() => void handleSelectVisibility("public")}
                  >
                    <Globe size={11} />
                    <span>{t("전체 공개", "Public")}</span>
                  </button>
                </div>
                <p className="gd-editor-vis-hint">
                  {desiredVisibility === "draft"
                    ? t("나만 볼 수 있는 비공개 초안으로 작성합니다.", "Saved privately as a draft visible only to you.")
                    : desiredVisibility === "unlisted"
                      ? t("초안으로 시작한 뒤 발행 버튼으로 링크 공유할 수 있습니다.", "Starts as draft; publish with 1 click as unlisted.")
                      : t("초안으로 시작한 뒤 발행 버튼으로 전체 목록에 공개할 수 있습니다.", "Starts as draft; publish with 1 click to /guides.")}
                </p>
              </div>

              <button
                type="button"
                className="gd-btn-primary gd-btn-full"
                onClick={handleCreateGuide}
                disabled={creatingGuide}
              >
                {creatingGuide ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}
                <span>{t("이 빌드로 새 가이드 초안 만들기", "Create New Guide Draft")}</span>
              </button>
            </div>

            {sameGameGuides.length > 0 && (
              <div className="gd-editor-existing-list">
                <div className="gd-editor-existing-head">
                  <span>{t("기존 내 가이드 이어서 편집", "Continue Editing Existing Guide")}</span>
                  <span className="gd-label-hint">{sameGameGuides.length}</span>
                </div>
                <div className="gd-editor-existing-rows">
                  {sameGameGuides.slice(0, 8).map((g) => (
                    <button
                      key={g.guideId}
                      type="button"
                      className="gd-editor-existing-row"
                      onClick={() => setActiveGuideId(g.guideId)}
                    >
                      <div className="gd-editor-existing-main">
                        <strong>{g.title}</strong>
                        <span>
                          {t(`${g.stageCount}단계`, `${g.stageCount} stages`)}
                          {g.updatedAt ? ` · ${formatRelativeTime(g.updatedAt, isKo)}` : ""}
                        </span>
                      </div>
                      <span className={`mybuilds-guide-status is-${g.visibility}`}>
                        {g.visibility === "public"
                          ? t("공개", "Public")
                          : g.visibility === "unlisted"
                            ? t("링크 공유", "Unlisted")
                            : t("비공개", "Private")}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="gd-editor-welcome-art-footer" aria-hidden="true">
              <img src={editorDrawerBgUrl} alt="" loading="lazy" decoding="async" />
            </div>
          </div>
        ) : (
          <>
            {errorBanner && (
              <div className="gd-notice is-error gd-editor-alert" role="alert">
                <span>{errorBanner}</span>
                <button type="button" className="gd-icon-btn" onClick={() => setErrorBanner(null)}>
                  <X size={13} />
                </button>
              </div>
            )}

            {/* 시네마틱 빌드 아이덴티티 헤더 + 보더리스 인라인 제목/요약 + 공개 여부 · 발행 준비 스트립 */}
            <section className="gd-editor-hero" style={heroStyle}>
              <ShowcaseArtStage
                game={state.game}
                className={editorBuildVisual.className}
                ascendancy={editorBuildVisual.ascendancy}
                assets={autocompleteAssets.data}
                elementTheme={editorBuildVisual.elementTheme}
                variant="drawer"
              />
              <div className="gd-editor-hero-content">
                <div className="gd-editor-hero-top">
                  <div className="gd-editor-hero-meta-pills">
                    <span className="gd-editor-game-chip">
                      {state.game === "poe2" ? "PoE 2" : "PoE 1"}
                    </span>
                    <span className="gd-editor-build-summary">
                      Lv.{editorBuildVisual.level}
                      {editorBuildVisual.ascLabel ? ` ${editorBuildVisual.ascLabel}` : ""}
                      {editorBuildVisual.mainSkillLabel ? ` · ${editorBuildVisual.mainSkillLabel}` : ""}
                    </span>
                  </div>
                  <div className="gd-editor-hero-actions">
                    {guideMeta && (
                      <span className={`mybuilds-guide-status is-${guideMeta.visibility}`}>
                        {guideMeta.visibility === "public"
                          ? t("공개 중", "Published")
                          : guideMeta.visibility === "unlisted"
                            ? t("링크 공유", "Unlisted")
                            : t("비공개 초안", "Private Draft")}
                      </span>
                    )}
                    <button
                      type="button"
                      className="gd-editor-switch-btn"
                      onClick={() => {
                        setActiveGuideId(null);
                        setDoc(null);
                        setGuideMeta(null);
                        setConfirmUnpublishOpen(false);
                        setHasUnpublishedChanges(false);
                      }}
                    >
                      {t("가이드 전환", "Switch")}
                    </button>
                  </div>
                </div>

                <div className="gd-editor-identity-row">
                  <BuildVisualAnchor
                    game={state.game}
                    className={editorBuildVisual.className}
                    classLabel={editorBuildVisual.classLabel}
                    skillName={editorBuildVisual.mainSkillRaw}
                    skillLabel={editorBuildVisual.mainSkillLabel}
                    skillIcon={editorBuildVisual.mainGem?.iconUrl}
                    tooltipPreview={
                      editorBuildVisual.mainGem ? (
                        <GuideGemTooltip game={state.game} gem={editorBuildVisual.mainGem} />
                      ) : undefined
                    }
                    compact
                  />
                  <div className="gd-editor-title-stack">
                    <input
                      ref={titleInputRef}
                      type="text"
                      className="gd-editor-title-inline"
                      aria-label={t("가이드 제목", "Guide Title")}
                      value={doc.title}
                      onChange={(e) => updateDoc((prev) => ({ ...prev, title: e.target.value }))}
                      placeholder={t(
                        "가이드 제목을 입력하세요 (예: PoE2 1.0 번개 화살 데드아이)",
                        "Guide title (e.g. PoE2 1.0 Lightning Arrow Deadeye)",
                      )}
                    />
                    <input
                      type="text"
                      className="gd-editor-subtitle-inline"
                      aria-label={t("한 줄 요약", "One-line summary")}
                      value={doc.subtitle}
                      onChange={(e) => updateDoc((prev) => ({ ...prev, subtitle: e.target.value }))}
                      placeholder={t(
                        "한 줄 요약 — 가이드 목록과 공유 미리보기에 표시됩니다",
                        "One-line summary shown in the directory and share preview",
                      )}
                    />
                  </div>
                </div>

                {/* 작성 화면 상시 노출 공개 / 링크 공유 / 비공개 전환 바 */}
                <div className="gd-editor-vis-bar">
                  <div className="gd-editor-vis-row">
                    <span className="gd-editor-vis-label">{t("공개 여부", "Visibility")}</span>
                    <div
                      className="gd-editor-vis-segment"
                      role="radiogroup"
                      aria-label={t("가이드 공개 여부", "Guide visibility")}
                    >
                      <button
                        type="button"
                        role="radio"
                        aria-checked={desiredVisibility === "draft"}
                        className={desiredVisibility === "draft" ? "is-active is-private" : ""}
                        disabled={publishing}
                        onClick={() => void handleSelectVisibility("draft")}
                        title={t("나만 볼 수 있는 비공개 초안으로 전환합니다", "Private draft visible only to you")}
                      >
                        <Lock size={11} />
                        <span>{t("비공개", "Private")}</span>
                      </button>
                      <button
                        type="button"
                        role="radio"
                        aria-checked={desiredVisibility === "unlisted"}
                        className={desiredVisibility === "unlisted" ? "is-active is-unlisted" : ""}
                        disabled={publishing}
                        onClick={() => void handleSelectVisibility("unlisted")}
                        title={t("목록에는 숨기고 링크를 아는 사람만 볼 수 있습니다", "Accessible only via direct URL")}
                      >
                        <Link2 size={11} />
                        <span>{t("링크 공유", "Unlisted")}</span>
                      </button>
                      <button
                        type="button"
                        role="radio"
                        aria-checked={desiredVisibility === "public"}
                        className={desiredVisibility === "public" ? "is-active is-public" : ""}
                        disabled={publishing}
                        onClick={() => void handleSelectVisibility("public")}
                        title={t("가이드 목록(/guides)에 전체 공개합니다", "Listed publicly on /guides")}
                      >
                        <Globe size={11} />
                        <span>{t("전체 공개", "Public")}</span>
                      </button>
                    </div>
                  </div>
                  {confirmUnpublishOpen && isPublished && (
                    <div className="gd-editor-vis-confirm" role="region" aria-label={t("비공개 전환 확인", "Confirm unpublish")}>
                      <span>
                        {t(
                          "공개 중인 가이드를 비공개로 내릴까요?",
                          "Unpublish this live guide to private?",
                        )}
                      </span>
                      <div className="gd-editor-vis-confirm-actions">
                        <button
                          type="button"
                          className="gd-btn-danger gd-btn-xs"
                          disabled={publishing}
                          onClick={() => void handleUnpublish()}
                        >
                          {publishing ? <Loader2 size={11} className="spin" /> : null}
                          <span>{t("비공개 전환", "Unpublish")}</span>
                        </button>
                        <button
                          type="button"
                          className="gd-btn-secondary gd-btn-xs"
                          disabled={publishing}
                          onClick={() => setConfirmUnpublishOpen(false)}
                        >
                          {t("취소", "Cancel")}
                        </button>
                      </div>
                    </div>
                  )}
                  {visibilityNotice ? (
                    <div className="gd-editor-vis-notice">{visibilityNotice}</div>
                  ) : !isPublished && desiredVisibility !== "draft" ? (
                    <div className="gd-editor-vis-pending">
                      <span>
                        {desiredVisibility === "public"
                          ? t("아직 미발행 초안입니다 · 하단 버튼으로 전체 공개하세요", "Still a draft · publish below to make public")
                          : t("아직 미발행 초안입니다 · 하단 버튼으로 링크 공유하세요", "Still a draft · publish below as unlisted")}
                      </span>
                    </div>
                  ) : null}
                </div>

                {/* 클릭 이동 가능한 발행 준비 상태 + 핵심 수치 스트립 */}
                <div className="gd-editor-status-bar">
                  <div className="gd-readiness-strip" aria-label={t("발행 준비 상태", "Publish readiness")}>
                    <button
                      type="button"
                      className={`gd-ready-btn ${doc.title.trim() ? "is-ok" : "is-warn"}`}
                      onClick={() => titleInputRef.current?.focus()}
                    >
                      {doc.title.trim() ? <Check size={11} /> : <span className="gd-ready-dot" />}
                      <span>{t("제목", "Title")}</span>
                    </button>
                    <button
                      type="button"
                      className={`gd-ready-btn ${
                        stageMissingSnapCount === 0
                          ? "is-ok"
                          : capturedStageCount > 0
                            ? "is-partial"
                            : "is-warn"
                      }`}
                      onClick={() => {
                        setSubTab("stages");
                        setPreviewMode(false);
                        if (firstMissingSnapIndex >= 0) {
                          setActiveStageIndex(firstMissingSnapIndex);
                        }
                      }}
                    >
                      {stageMissingSnapCount === 0 ? <Check size={11} /> : <span className="gd-ready-dot" />}
                      <span>
                        {t(
                          `스냅샷 ${capturedStageCount}/${doc.stages.length}`,
                          `Snapshots ${capturedStageCount}/${doc.stages.length}`,
                        )}
                      </span>
                    </button>
                    <button
                      type="button"
                      className={`gd-ready-btn ${doc.tags.length > 0 ? "is-ok" : ""}`}
                      onClick={() => setSubTab("meta")}
                    >
                      {doc.tags.length > 0 ? <Check size={11} /> : <span className="gd-ready-dot" />}
                      <span>{t(`태그 ${doc.tags.length}`, `Tags ${doc.tags.length}`)}</span>
                    </button>
                  </div>

                  {(editorBuildVisual.dpsText || editorBuildVisual.ehpText) && (
                    <div className="gd-editor-hero-stats">
                      {editorBuildVisual.dpsText && (
                        <span>
                          <em>DPS</em> <strong>{editorBuildVisual.dpsText}</strong>
                        </span>
                      )}
                      {editorBuildVisual.ehpText && (
                        <span>
                          <em>EHP</em> <strong>{editorBuildVisual.ehpText}</strong>
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </section>

            {/* 3개 섹션 서브탭 (고정 언더라인 내비게이션) */}
            <nav className="gd-drawer-subtabs gd-editor-subtabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={subTab === "stages"}
                className={subTab === "stages" ? "is-active" : ""}
                onClick={() => setSubTab("stages")}
              >
                <span>{t("단계별 가이드", "Stages")}</span>
                <em className="gd-subtab-count">{doc.stages.length}</em>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={subTab === "meta"}
                className={subTab === "meta" ? "is-active" : ""}
                onClick={() => setSubTab("meta")}
              >
                <span>{t("기본 정보·평가", "Info & Ratings")}</span>
                {doc.tags.length > 0 && <em className="gd-subtab-count">{doc.tags.length}</em>}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={subTab === "overview"}
                className={subTab === "overview" ? "is-active" : ""}
                onClick={() => setSubTab("overview")}
              >
                <span>{t("개요·FAQ", "Overview & FAQ")}</span>
                {doc.faq.length > 0 && <em className="gd-subtab-count">{doc.faq.length}</em>}
              </button>
            </nav>

            <div className="gd-editor-workspace">

            {/* ── 탭 1: 단계별 공략 ─────────────────────────────────────────── */}
            {subTab === "stages" && activeStage && (
              <>
                <div className="gd-editor-stage-bar" role="tablist" aria-label={t("진행 단계 목록", "Stage list")}>
                  {doc.stages.map((st, idx) => {
                    const active = idx === currentStageIndex;
                    return (
                      <button
                        key={st.stageId}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        className={`gd-editor-stage-pill ${active ? "is-active" : ""}`}
                        onClick={() => setActiveStageIndex(idx)}
                      >
                        <span className="gd-editor-stage-num">{idx + 1}</span>
                        <span className="gd-editor-stage-label">
                          {st.title || t(`단계 ${idx + 1}`, `Stage ${idx + 1}`)}
                        </span>
                        <span
                          className={`gd-stage-pill-dot ${st.snapshotId ? "has-snap" : ""}`}
                          title={
                            st.snapshotId
                              ? t("빌드 스냅샷 연결됨", "Build snapshot captured")
                              : t("스냅샷 미연결", "No snapshot yet")
                          }
                        />
                      </button>
                    );
                  })}
                  <button
                    type="button"
                    className="gd-editor-stage-add"
                    onClick={handleAddStage}
                    title={t("새 단계 추가", "Add stage")}
                  >
                    <Plus size={12} />
                    <span>{t("단계 추가", "Add Stage")}</span>
                  </button>
                </div>

                {/* 단계 이름 · 레벨 구간 · 순서 이동/삭제 */}
                <div className="gd-editor-stage-meta">
                  <div className="gd-field">
                    <label className="gd-label">{t("단계 이름", "Stage Title")}</label>
                    <input
                      type="text"
                      className="gd-input"
                      value={activeStage.title}
                      onChange={(e) => updateActiveStage({ title: e.target.value })}
                      placeholder={t("예: 액트 1~3 / 초반 맵핑 / 엔드게임", "e.g. Early Mapping")}
                    />
                  </div>
                  <div className="gd-field">
                    <label className="gd-label">
                      <span>{t("레벨 구간", "Level Range")}</span>
                      <span className="gd-stage-order-actions">
                        <button
                          type="button"
                          className="gd-icon-btn is-xs"
                          disabled={currentStageIndex === 0}
                          onClick={() => handleMoveStage(-1)}
                          title={t("앞으로 이동", "Move left")}
                        >
                          <ChevronLeft size={12} />
                        </button>
                        <button
                          type="button"
                          className="gd-icon-btn is-xs"
                          disabled={currentStageIndex >= doc.stages.length - 1}
                          onClick={() => handleMoveStage(1)}
                          title={t("뒤로 이동", "Move right")}
                        >
                          <ChevronRight size={12} />
                        </button>
                        <button
                          type="button"
                          className="gd-icon-btn is-xs is-danger"
                          disabled={doc.stages.length <= 1}
                          onClick={handleDeleteStage}
                          title={t("이 단계 삭제", "Delete stage")}
                        >
                          <Trash2 size={11} />
                        </button>
                      </span>
                    </label>
                    <input
                      type="text"
                      className="gd-input"
                      value={activeStage.levelRange ?? ""}
                      onChange={(e) => updateActiveStage({ levelRange: e.target.value })}
                      placeholder={t("예: Lv.65~85", "e.g. Lv.65-85")}
                    />
                  </div>
                </div>

                {/* PoB 프리셋 연결 & 스냅샷 캡처 비주얼 스트립 */}
                <div
                  className={`gd-capture-card ${
                    !activeSnapshot
                      ? "is-missing"
                      : snapshotVisual.outdated
                        ? "is-outdated"
                        : "is-captured"
                  }`}
                >
                  <div className="gd-capture-head">
                    <div className="gd-capture-status">
                      <Layers
                        size={14}
                        color={
                          !activeSnapshot || snapshotVisual.outdated ? "#e8bd72" : "#86efac"
                        }
                      />
                      {activeSnapshot ? (
                        <div className="gd-capture-info">
                          <strong>
                            Lv.{activeSnapshot.level}{" "}
                            {activeSnapshot.ascendancy && activeSnapshot.ascendancy !== "None"
                              ? translateClass(state.game, activeSnapshot.ascendancy).text
                              : translateClass(state.game, activeSnapshot.className).text}
                            {snapshotVisual.outdated && (
                              <em className="gd-capture-outdated-tag">
                                {t("PoB 변경됨", "Build changed")}
                              </em>
                            )}
                          </strong>
                          <span>
                            {activeSnapshot.tree.allocatedIds.length}
                            {t("노드", " nodes")}
                            {activeSnapshot.presetLabel ? ` · ${activeSnapshot.presetLabel}` : ""}
                          </span>
                        </div>
                      ) : (
                        <div className="gd-capture-info">
                          <strong className="is-warn-text">
                            {t("이 단계에 빌드 스냅샷이 없습니다", "No build snapshot yet")}
                          </strong>
                          <span>
                            {t(
                              "캡처하면 장비 교체·스킬 링크·패시브 트리 비교가 자동 생성됩니다.",
                              "Capture to enable auto gear diffs, skill trees, and passive diffs.",
                            )}
                          </span>
                        </div>
                      )}
                    </div>

                    {/* 캡처된 스냅샷의 핵심 보조·고유 미니 아이콘 미리보기 */}
                    {activeSnapshot &&
                      (snapshotVisual.supports.length > 0 ||
                        snapshotVisual.uniques.length > 0) && (
                        <div className="gd-capture-mini-loadout">
                          {snapshotVisual.supports.slice(0, 2).map((sup, idx) => {
                            const supLabel = translateGem(state.game, sup.name).text;
                            return (
                              <LoadoutIconTile
                                key={`es-${idx}-${sup.name}`}
                                iconUrl={sup.iconUrl!}
                                label={supLabel}
                                fallbackTitle={supLabel}
                                variant="gem"
                                compact
                                tooltipPreview={<GuideGemTooltip game={state.game} gem={sup} />}
                              />
                            );
                          })}
                          {snapshotVisual.uniques.slice(0, 2).map((slot) => {
                            const item = slot.item!;
                            const uniqLabel = translateItemName(
                              state.game,
                              item.title || item.name,
                            ).text;
                            return (
                              <LoadoutIconTile
                                key={`eu-${slot.name}`}
                                iconUrl={item.iconUrl!}
                                label={uniqLabel}
                                fallbackTitle={uniqLabel}
                                variant="unique"
                                compact
                                tooltipPreview={<GuideSlotTooltip game={state.game} slot={slot} />}
                              />
                            );
                          })}
                        </div>
                      )}
                  </div>

                  <div className="gd-capture-actions">
                    <button
                      type="button"
                      className={`gd-btn-sm ${
                        !activeSnapshot || snapshotVisual.outdated
                          ? "gd-btn-primary"
                          : "gd-btn-secondary"
                      }`}
                      disabled={capturing}
                      onClick={() =>
                        handleCaptureStage({
                          presetLabel: state.presets?.activeLoadout ?? undefined,
                        })
                      }
                    >
                      {capturing ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />}
                      <span>
                        {activeSnapshot
                          ? t("현재 빌드로 갱신", "Update Snapshot")
                          : t("현재 빌드 캡처", "Capture Current Build")}
                      </span>
                    </button>

                    <div className="gd-preset-menu-wrap" ref={presetMenuRef}>
                      <button
                        type="button"
                        className="gd-btn-secondary gd-btn-sm"
                        disabled={capturing}
                        onClick={() => setPresetMenuOpen((v) => !v)}
                      >
                        <Link2 size={12} />
                        <span>{t("PoB 프리셋 연결", "Link PoB Preset")}</span>
                        <ChevronDown size={12} />
                      </button>

                      {presetMenuOpen && (
                        <div className="gd-preset-popover" role="menu">
                          {presets && presets.loadouts.length > 0 && (
                            <>
                              <div className="gd-preset-group-label">
                                {t("통합 로드아웃 (프리셋)", "Loadouts")}
                              </div>
                              {presets.loadouts.map((lo) => (
                                <button
                                  key={lo.rawName || lo.name}
                                  type="button"
                                  className="gd-preset-item"
                                  onClick={() =>
                                    handleCaptureStage({
                                      preset: { loadout: lo.rawName || lo.name },
                                      presetLabel: lo.name,
                                    })
                                  }
                                >
                                  <span>{lo.name}</span>
                                  {presets.activeLoadout === lo.name && (
                                    <span className="gd-label-hint">{t("현재", "Active")}</span>
                                  )}
                                </button>
                              ))}
                            </>
                          )}

                          {presets && presets.treeSpecs.length > 1 && (
                            <>
                              <div className="gd-preset-group-label">
                                {t("패시브 트리 스펙", "Tree Specs")}
                              </div>
                              {presets.treeSpecs.map((spec) => (
                                <button
                                  key={spec.id}
                                  type="button"
                                  className="gd-preset-item"
                                  onClick={() =>
                                    handleCaptureStage({
                                      preset: { treeSpecId: spec.id },
                                      presetLabel: spec.title,
                                    })
                                  }
                                >
                                  <span>{spec.title}</span>
                                  <span className="gd-label-hint">
                                    {spec.nodeCount ?? 0}
                                    {t("노드", "n")}
                                  </span>
                                </button>
                              ))}
                            </>
                          )}

                          {presets && presets.skillSets.length > 1 && (
                            <>
                              <div className="gd-preset-group-label">
                                {t("스킬 세트", "Skill Sets")}
                              </div>
                              {presets.skillSets.map((set) => (
                                <button
                                  key={set.id}
                                  type="button"
                                  className="gd-preset-item"
                                  onClick={() =>
                                    handleCaptureStage({
                                      preset: { skillSetId: set.id },
                                      presetLabel: set.title,
                                    })
                                  }
                                >
                                  <span>{set.title}</span>
                                </button>
                              ))}
                            </>
                          )}

                          {presets && presets.itemSets.length > 1 && (
                            <>
                              <div className="gd-preset-group-label">
                                {t("장비 세트", "Item Sets")}
                              </div>
                              {presets.itemSets.map((set) => (
                                <button
                                  key={set.id}
                                  type="button"
                                  className="gd-preset-item"
                                  onClick={() =>
                                    handleCaptureStage({
                                      preset: { itemSetId: set.id },
                                      presetLabel: set.title,
                                    })
                                  }
                                >
                                  <span>{set.title}</span>
                                </button>
                              ))}
                            </>
                          )}

                          {!hasAnyPreset && (
                            <div className="gd-preset-empty">
                              {t(
                                "이 빌드에 추가된 PoB 프리셋이 없습니다. 상단 프리셋 관리자에서 액트·엔드게임 프리셋을 만들면 여기서 바로 연결할 수 있습니다.",
                                "No extra PoB presets in this build yet. Add presets in the workspace preset bar to link them here.",
                              )}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>

                  {captureNotice && <div className="gd-capture-ok">{captureNotice}</div>}
                  {displacedWarnings.length > 0 && (
                    <div className="gd-notice is-warn gd-capture-warn">
                      <span>
                        {t(
                          `스냅샷에 반영되지 못한 슬롯 주의: ${displacedWarnings.join(", ")}`,
                          `Displaced slots during capture: ${displacedWarnings.join(", ")}`,
                        )}
                      </span>
                    </div>
                  )}
                </div>

                {/* 작성 툴바: 엔티티 탐색 · 노드 찍어 넣기 · 빠른 서식 · 세그먼트 [작성 | 미리보기] */}
                <div className="gd-editor-toolbar">
                  <div className="gd-toolbar-group">
                    <button
                      type="button"
                      className="gd-tool-btn"
                      onClick={() => {
                        setPickerInitialQuery("");
                        setPickerReplaceDoubleBracket(false);
                        setPickerOpen(true);
                      }}
                      title={t(
                        "본문에서 '번개화살'처럼 바로 입력하거나 [[ 로 인라인 자동완성을 띄울 수 있습니다",
                        "Type item/gem names directly or [[ for inline autocomplete, or browse here",
                      )}
                    >
                      <Search size={12} />
                      <span>{t("아이템·젬", "Entities")}</span>
                    </button>
                    <button
                      type="button"
                      className={`gd-tool-btn ${pickNodeMode ? "is-active is-picking" : ""}`}
                      onClick={() => onTogglePickNodeMode(!pickNodeMode)}
                      title={t(
                        "켜고 왼쪽 패시브 트리 노드를 클릭하면 가이드 본문에 자동 삽입됩니다",
                        "Click nodes on the passive tree to insert them directly into your guide",
                      )}
                    >
                      <Crosshair size={12} />
                      <span>
                        {pickNodeMode
                          ? t("트리 노드 클릭 중", "Picking...")
                          : t("노드 찍기", "Pick Node")}
                      </span>
                    </button>
                    {!previewMode && (
                      <div className="gd-toolbar-snippets" aria-label={t("빠른 서식 삽입", "Quick formatting")}>
                        <button
                          type="button"
                          className="gd-snippet-btn"
                          onClick={() => insertQuickSnippet(" → ")}
                          title={t("연계·업그레이드 화살표(→) 삽입 — 앞뒤 아이템·스킬이 시각 흐름도로 렌더링됩니다", "Insert combo/upgrade arrow (→)")}
                        >
                          <ArrowRight size={12} />
                        </button>
                        <button
                          type="button"
                          className="gd-snippet-btn"
                          onClick={() => insertQuickSnippet("\n## ")}
                          title={t("소제목 (##) 삽입", "Insert subheading (##)")}
                        >
                          <Heading2 size={12} />
                        </button>
                        <button
                          type="button"
                          className="gd-snippet-btn"
                          onClick={() => insertQuickSnippet("\n> ")}
                          title={t("강조 인용구 (>) 삽입", "Insert callout quote (>)")}
                        >
                          <Quote size={12} />
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="gd-mode-segment" role="group" aria-label={t("편집/미리보기 전환", "Edit or Preview mode")}>
                    <button
                      type="button"
                      className={!previewMode ? "is-active" : ""}
                      onClick={() => setPreviewMode(false)}
                    >
                      <PenLine size={11} />
                      <span>{t("작성", "Write")}</span>
                    </button>
                    <button
                      type="button"
                      className={previewMode ? "is-active" : ""}
                      onClick={() => setPreviewMode(true)}
                    >
                      <Eye size={11} />
                      <span>{t("미리보기", "Preview")}</span>
                    </button>
                  </div>
                </div>

                {previewMode ? (
                  /* 발행 후 열람 뷰어(/g/<id>)와 동일한 실제 비주얼 모듈 미리보기 */
                  <div className="gd-reader-drawer gd-editor-preview-surface">
                    <div className="gd-editorial-flow gd-editor-preview-flow">
                      <section className="gd-editorial-section is-first">
                        <GuideSectionHeader
                          iconUrl={
                            stageLeadGearIcon ??
                            snapshotVisual.uniques[0]?.item?.iconUrl ??
                            editorBuildVisual.classEmblemUrl
                          }
                          fallbackIcon={<PoeGearShieldIcon size={16} />}
                          eyebrow="STAGE PROGRESSION"
                          stageNum={String(currentStageIndex + 1).padStart(2, "0")}
                          title={activeStage.title || t(`단계 ${currentStageIndex + 1}`, `Stage ${currentStageIndex + 1}`)}
                          rightSlot={
                            activeStage.levelRange ? (
                              <span className="gd-editorial-lv">{activeStage.levelRange}</span>
                            ) : undefined
                          }
                        />

                        {activeStage.goal && (
                          <div className="gd-editorial-callout is-goal">
                            <div className="gd-stage-block-label">
                              <Target size={13} aria-hidden="true" />
                              <span>{t("단계 목표", "Stage Goal")}</span>
                            </div>
                            <GuideRichText
                              text={activeStage.goal}
                              game={state.game}
                              guideId={activeGuideId}
                              stageId={activeStage.stageId}
                              snapshot={activeSnapshot}
                              snapshots={doc.snapshots}
                              stages={doc.stages}
                              treeLayout={treeLayout}
                            />
                          </div>
                        )}

                        <StageGearDiffStrip
                          game={state.game}
                          stageId={activeStage.stageId}
                          activeSnapshot={activeSnapshot}
                          previousSnapshot={previousSnapshot}
                          previousStageTitle={previousStageTitle}
                          onFocusEntity={noopPreviewFocus}
                        />

                        {activeStage.changes && (
                          <div className="gd-stage-block gd-editorial-prose-block">
                            <div className="gd-stage-block-label">
                              <PoeGearShieldIcon size={13} aria-hidden="true" />
                              <span>{t("핵심 장비·스킬·패시브 변경", "Key Changes & Setup")}</span>
                            </div>
                            <GuideRichText
                              text={activeStage.changes}
                              game={state.game}
                              guideId={activeGuideId}
                              stageId={activeStage.stageId}
                              snapshot={activeSnapshot}
                              snapshots={doc.snapshots}
                              stages={doc.stages}
                              treeLayout={treeLayout}
                            />
                          </div>
                        )}

                        <SkillLinkTreeModule
                          game={state.game}
                          stageId={activeStage.stageId}
                          activeSnapshot={activeSnapshot}
                          previousSnapshot={previousSnapshot}
                          onFocusEntity={noopPreviewFocus}
                        />

                        <AscendancyKeystoneStrip
                          game={state.game}
                          activeSnapshot={activeSnapshot}
                          previousSnapshot={previousSnapshot}
                          treeLayout={treeLayout}
                          assets={autocompleteAssets.data}
                          onFocusEntity={noopPreviewFocus}
                        />

                        {activeStage.checklist.filter((c) => c.trim()).length > 0 && (
                          <div className="gd-stage-block gd-editorial-checklist-wrap">
                            <div className="gd-stage-block-label is-emerald">
                              <Check size={13} aria-hidden="true" />
                              <span>{t("다음 단계 전환 체크리스트", "Transition Checklist")}</span>
                            </div>
                            <ul className="gd-editorial-checklist">
                              {activeStage.checklist
                                .map((c) => c.trim())
                                .filter(Boolean)
                                .map((line, i) => (
                                  <li key={i}>
                                    <span className="gd-check-toggle" aria-hidden="true" />
                                    <span className="gd-checklist-text">
                                      <GuideRichText
                                        text={line}
                                        inline
                                        game={state.game}
                                        guideId={activeGuideId}
                                        stageId={activeStage.stageId}
                                        snapshot={activeSnapshot}
                                        snapshots={doc.snapshots}
                                        stages={doc.stages}
                                        treeLayout={treeLayout}
                                      />
                                    </span>
                                  </li>
                                ))}
                            </ul>
                          </div>
                        )}

                        {activeStage.notes && (
                          <div className="gd-editorial-callout is-tip">
                            <div className="gd-stage-block-label is-sky">
                              <span>{t("플레이 팁 & 메모", "Playstyle Tips & Notes")}</span>
                            </div>
                            <GuideRichText
                              text={activeStage.notes}
                              game={state.game}
                              guideId={activeGuideId}
                              stageId={activeStage.stageId}
                              snapshot={activeSnapshot}
                              snapshots={doc.snapshots}
                              stages={doc.stages}
                              treeLayout={treeLayout}
                            />
                          </div>
                        )}

                        {!activeStage.goal &&
                          !activeStage.changes &&
                          !activeStage.notes &&
                          activeStage.checklist.filter((c) => c.trim()).length === 0 &&
                          !activeSnapshot && (
                            <p className="gd-editor-preview-empty">
                              {t(
                                "작성 탭에서 단계 목표나 핵심 세팅을 입력하면 발행 후 모습과 동일하게 미리 볼 수 있습니다.",
                                "Write a stage goal or setup notes in the Write tab to preview the published layout.",
                              )}
                            </p>
                          )}
                      </section>
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="gd-editor-ac-banner">
                      <span>
                        {t(
                          "본문에 \"번개화살\"처럼 이름을 입력하면 자동완성",
                          "Type skill/item names directly to autocomplete",
                        )}
                      </span>
                      <span className="gd-editor-ac-keys">
                        <kbd>Tab</kbd> {t("변환", "Insert")} · <kbd>[[</kbd> {t("전체 검색", "Search")}
                      </span>
                    </div>

                    <div className="gd-field">
                      <label className="gd-label">
                        <span>{t("이 단계의 목표", "Stage Goal")}</span>
                        <span className="gd-label-hint">
                          {t("상단 강조 배너로 표시", "Shown as callout")}
                        </span>
                      </label>
                      <GuideAutocompleteField
                        multiline
                        rows={2}
                        value={activeStage.goal}
                        contextKey={`${activeGuideId}:${activeStage.stageId}:goal`}
                        entries={autocompleteEntries}
                        boostedNames={stageOverlay.boostedNames}
                        boostedNodeIds={stageOverlay.boostedNodeIds}
                        recentTokens={recentTokensSet}
                        assets={autocompleteAssets.data}
                        onFocusElement={(el) => {
                          activeFieldRef.current = { kind: "goal" };
                          activeTextareaRef.current = el;
                        }}
                        onChange={(val) => updateActiveStage({ goal: val })}
                        onInsertedToken={rememberInsertedToken}
                        placeholder={t(
                          "예: 원소 저항 75%를 맞추고 번개화살 세팅 완성",
                          "e.g. Cap resists and set up Lightning Arrow",
                        )}
                      />
                      <GuideFieldReferenceStrip
                        text={activeStage.goal}
                        game={state.game}
                        guideId={activeGuideId}
                        stageId={activeStage.stageId}
                        snapshot={activeSnapshot}
                        snapshots={doc.snapshots}
                        stages={doc.stages}
                        treeLayout={treeLayout}
                      />
                    </div>

                    <div className="gd-field">
                      <label className="gd-label">
                        <span>{t("핵심 장비·스킬·패시브 변경", "Key Changes & Setup")}</span>
                        <span className="gd-label-hint">
                          {t("A → B 입력 시 자동 흐름도 생성", "A → B renders a visual strip")}
                        </span>
                      </label>
                      <GuideAutocompleteField
                        multiline
                        rows={7}
                        value={activeStage.changes}
                        contextKey={`${activeGuideId}:${activeStage.stageId}:changes`}
                        entries={autocompleteEntries}
                        boostedNames={stageOverlay.boostedNames}
                        boostedNodeIds={stageOverlay.boostedNodeIds}
                        recentTokens={recentTokensSet}
                        assets={autocompleteAssets.data}
                        onFocusElement={(el) => {
                          activeFieldRef.current = { kind: "changes" };
                          activeTextareaRef.current = el;
                        }}
                        onChange={(val) => updateActiveStage({ changes: val })}
                        onInsertedToken={rememberInsertedToken}
                        placeholder={t(
                          "번개화살, 죽음의하프 등 이름을 그대로 입력하면 아래에 자동완성이 뜹니다. Tab 또는 클릭으로 [아이콘] 링크로 변환하세요.",
                          "Type skill, item, or passive names directly to autocomplete into [icon] chips with PoE tooltips.",
                        )}
                      />
                      <GuideFieldReferenceStrip
                        text={activeStage.changes}
                        game={state.game}
                        guideId={activeGuideId}
                        stageId={activeStage.stageId}
                        snapshot={activeSnapshot}
                        snapshots={doc.snapshots}
                        stages={doc.stages}
                        treeLayout={treeLayout}
                      />
                    </div>

                    <div className="gd-field gd-editor-checklist-field">
                      <div className="gd-label">
                        <span>{t("다음 단계 전환 체크리스트", "Next-Stage Checklist")}</span>
                        <button
                          type="button"
                          className="gd-inline-add-btn"
                          onClick={() => {
                            updateActiveStage({ checklist: [...activeStage.checklist, ""] });
                            focusLastInput(".gd-editor-checklist-rows");
                          }}
                        >
                          <Plus size={12} />
                          <span>{t("항목 추가", "Add")}</span>
                        </button>
                      </div>
                      {activeStage.checklist.length === 0 ? (
                        <button
                          type="button"
                          className="gd-empty-row-trigger"
                          onClick={() => {
                            updateActiveStage({ checklist: [""] });
                            focusLastInput(".gd-editor-checklist-rows");
                          }}
                        >
                          <Plus size={12} />
                          <span>
                            {t(
                              "다음 단계로 넘어가기 전 체크할 조건 추가 (예: 원소 저항 75%)",
                              "Add a transition milestone (e.g. 75% elemental resists)",
                            )}
                          </span>
                        </button>
                      ) : (
                        <div className="gd-editor-checklist-rows">
                          {activeStage.checklist.map((item, idx) => (
                            <div key={idx} className="gd-list-row">
                              <span className="gd-list-bullet is-check" aria-hidden="true">
                                {idx + 1}
                              </span>
                              <GuideAutocompleteField
                                multiline={false}
                                className="gd-input"
                                value={item}
                                contextKey={`${activeGuideId}:${activeStage.stageId}:checklist:${idx}`}
                                entries={autocompleteEntries}
                                boostedNames={stageOverlay.boostedNames}
                                boostedNodeIds={stageOverlay.boostedNodeIds}
                                recentTokens={recentTokensSet}
                                assets={autocompleteAssets.data}
                                onFocusElement={(el) => {
                                  activeFieldRef.current = { kind: "checklist", index: idx };
                                  activeTextareaRef.current = el;
                                }}
                                onChange={(val) => {
                                  const next = activeStage.checklist.map((c, ci) =>
                                    ci === idx ? val : c,
                                  );
                                  updateActiveStage({ checklist: next });
                                }}
                                onEnterKey={() => {
                                  if (!item.trim()) return;
                                  updateActiveStage({
                                    checklist: [...activeStage.checklist, ""],
                                  });
                                  focusLastInput(".gd-editor-checklist-rows");
                                }}
                                onInsertedToken={rememberInsertedToken}
                                placeholder={t(
                                  "조건 입력 후 Enter로 다음 항목 추가",
                                  "Type item and press Enter to add next",
                                )}
                              />
                              <button
                                type="button"
                                className="gd-icon-btn is-danger"
                                aria-label={t("체크리스트 항목 삭제", "Remove checklist item")}
                                onClick={() =>
                                  updateActiveStage({
                                    checklist: activeStage.checklist.filter((_, ci) => ci !== idx),
                                  })
                                }
                              >
                                <Trash2 size={13} />
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="gd-field">
                      <label className="gd-label">
                        <span>{t("플레이 팁 & 메모", "Playstyle Tips & Notes")}</span>
                        <span className="gd-label-hint">{t("선택 사항", "Optional")}</span>
                      </label>
                      <GuideAutocompleteField
                        multiline
                        rows={3}
                        value={activeStage.notes ?? ""}
                        contextKey={`${activeGuideId}:${activeStage.stageId}:notes`}
                        entries={autocompleteEntries}
                        boostedNames={stageOverlay.boostedNames}
                        boostedNodeIds={stageOverlay.boostedNodeIds}
                        recentTokens={recentTokensSet}
                        assets={autocompleteAssets.data}
                        onFocusElement={(el) => {
                          activeFieldRef.current = { kind: "notes" };
                          activeTextareaRef.current = el;
                        }}
                        onChange={(val) => updateActiveStage({ notes: val })}
                        onInsertedToken={rememberInsertedToken}
                        placeholder={t(
                          "보스전 딜사이클, 플라스크/부적 팁, 주의할 맵 모드 등",
                          "Boss rotation, flask/charm tips, dangerous map mods...",
                        )}
                      />
                      <GuideFieldReferenceStrip
                        text={activeStage.notes ?? ""}
                        game={state.game}
                        guideId={activeGuideId}
                        stageId={activeStage.stageId}
                        snapshot={activeSnapshot}
                        snapshots={doc.snapshots}
                        stages={doc.stages}
                        treeLayout={treeLayout}
                      />
                    </div>
                  </>
                )}
              </>
            )}

            {/* ── 탭 2: 기본 정보·평가 ──────────────────────────────────────── */}
            {subTab === "meta" && (
              <>
                <div className="gd-field-row gd-editor-meta-grid">
                  <div className="gd-field">
                    <label className="gd-label">{t("추천 대상", "Best For")}</label>
                    <input
                      type="text"
                      className="gd-input"
                      value={doc.audience}
                      onChange={(e) => updateDoc((prev) => ({ ...prev, audience: e.target.value }))}
                      placeholder={t("예: 리그 스타터 · 빠른 맵핑 선호 유저", "e.g. League starters")}
                    />
                  </div>
                  <div className="gd-field">
                    <label className="gd-label">{t("필수 조건 · 예산", "Requirements & Budget")}</label>
                    <input
                      type="text"
                      className="gd-input"
                      value={doc.requirements}
                      onChange={(e) =>
                        updateDoc((prev) => ({ ...prev, requirements: e.target.value }))
                      }
                      placeholder={t("예: 초반 고유 필수 없음 (희귀 장비 진입)", "e.g. No mandatory uniques")}
                    />
                  </div>
                </div>

                <div className="gd-field">
                  <div className="gd-label">
                    <span>{t("태그 선택", "Tags")}</span>
                    <span className="gd-label-hint">
                      {doc.tags.length > 0
                        ? t(`${doc.tags.length}개 선택됨`, `${doc.tags.length} selected`)
                        : t("검색·필터 노출에 사용", "Used in directory filters")}
                    </span>
                  </div>
                  <div className="gd-tag-row gd-editor-tag-grid">
                    {GUIDE_TAGS.map((tag) => {
                      const active = doc.tags.includes(tag.key);
                      return (
                        <button
                          key={tag.key}
                          type="button"
                          className={`gd-tag-chip gd-editor-tag-pill ${active ? "is-active" : ""}`}
                          onClick={() =>
                            updateDoc((prev) => ({
                              ...prev,
                              tags: active
                                ? prev.tags.filter((k) => k !== tag.key)
                                : [...prev.tags, tag.key],
                            }))
                          }
                        >
                          <span className="gd-tag-hash">#</span>
                          <span>{isKo ? tag.ko : tag.en}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* 열람 뷰어와 동일한 5-바 골드 평가 미터 */}
                <div className="gd-field">
                  <div className="gd-label">
                    <span>{t("빌드 5항목 평가", "Build Ratings")}</span>
                    <span className="gd-label-hint">{t("막대 클릭으로 1~5점 조절", "Click bars (1–5)")}</span>
                  </div>
                  <div className="gd-editor-ratings-list">
                    {GUIDE_RATING_FIELDS.map((field) => {
                      const val = Math.max(1, Math.min(5, Math.round(doc.ratings[field.key] ?? 3)));
                      const fieldLabel = isKo ? field.ko : field.en;
                      return (
                        <div key={field.key} className="gd-editor-rating-row">
                          <span className="gd-editor-rating-name">{fieldLabel}</span>
                          <div
                            className="gd-editor-rating-bars"
                            role="radiogroup"
                            aria-label={`${fieldLabel} ${t("점수", "rating")}`}
                          >
                            {[1, 2, 3, 4, 5].map((n) => (
                              <button
                                key={n}
                                type="button"
                                role="radio"
                                aria-checked={val === n}
                                aria-label={`${fieldLabel} ${n}/5`}
                                className={`gd-rating-bar-btn ${n <= val ? "is-filled" : ""}`}
                                onClick={() =>
                                  updateDoc((prev) => ({
                                    ...prev,
                                    ratings: { ...prev.ratings, [field.key]: n },
                                  }))
                                }
                              >
                                <span className="gd-rating-bar-fill" />
                              </button>
                            ))}
                          </div>
                          <span className="gd-editor-rating-val">{val}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* 장점 / 단점 — 넓은 폭에서 2열 · Enter로 빠른 다음 줄 추가 */}
                <div className="gd-editor-pc-grid">
                  <div className="gd-editor-pc-col is-pros">
                    <div className="gd-label">
                      <span className="gd-pc-head-label is-pros">+ {t("장점 (Pros)", "Pros")}</span>
                      <button
                        type="button"
                        className="gd-inline-add-btn"
                        onClick={() => {
                          updateDoc((prev) => ({ ...prev, pros: [...prev.pros, ""] }));
                          focusLastInput(".gd-editor-pros-rows");
                        }}
                      >
                        <Plus size={12} />
                        <span>{t("추가", "Add")}</span>
                      </button>
                    </div>
                    {doc.pros.length === 0 ? (
                      <button
                        type="button"
                        className="gd-empty-row-trigger"
                        onClick={() => {
                          updateDoc((prev) => ({ ...prev, pros: [""] }));
                          focusLastInput(".gd-editor-pros-rows");
                        }}
                      >
                        <Plus size={12} />
                        <span>{t("빌드의 핵심 강점 추가", "Add a build strength")}</span>
                      </button>
                    ) : (
                      <div className="gd-editor-pros-rows">
                        {doc.pros.map((line, idx) => (
                          <div key={idx} className="gd-list-row">
                            <span className="gd-list-bullet is-pro" aria-hidden="true">+</span>
                            <input
                              type="text"
                              className="gd-input"
                              value={line}
                              onChange={(e) =>
                                updateDoc((prev) => ({
                                  ...prev,
                                  pros: prev.pros.map((p, i) => (i === idx ? e.target.value : p)),
                                }))
                              }
                              onKeyDown={(e) => {
                                if (
                                  e.key === "Enter" &&
                                  !e.nativeEvent.isComposing &&
                                  line.trim()
                                ) {
                                  e.preventDefault();
                                  updateDoc((prev) => ({ ...prev, pros: [...prev.pros, ""] }));
                                  focusLastInput(".gd-editor-pros-rows");
                                }
                              }}
                              placeholder={t("장점 입력 (Enter로 추가)", "Add a pro (Enter for next)")}
                            />
                            <button
                              type="button"
                              className="gd-icon-btn is-danger"
                              aria-label={t("장점 삭제", "Remove pro")}
                              onClick={() =>
                                updateDoc((prev) => ({
                                  ...prev,
                                  pros: prev.pros.filter((_, i) => i !== idx),
                                }))
                              }
                            >
                              <Trash2 size={13} />
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="gd-editor-pc-col is-cons">
                    <div className="gd-label">
                      <span className="gd-pc-head-label is-cons">− {t("단점 (Cons)", "Cons")}</span>
                      <button
                        type="button"
                        className="gd-inline-add-btn"
                        onClick={() => {
                          updateDoc((prev) => ({ ...prev, cons: [...prev.cons, ""] }));
                          focusLastInput(".gd-editor-cons-rows");
                        }}
                      >
                        <Plus size={12} />
                        <span>{t("추가", "Add")}</span>
                      </button>
                    </div>
                    {doc.cons.length === 0 ? (
                      <button
                        type="button"
                        className="gd-empty-row-trigger"
                        onClick={() => {
                          updateDoc((prev) => ({ ...prev, cons: [""] }));
                          focusLastInput(".gd-editor-cons-rows");
                        }}
                      >
                        <Plus size={12} />
                        <span>{t("주의할 약점이나 한계 추가", "Add a build weakness")}</span>
                      </button>
                    ) : (
                      <div className="gd-editor-cons-rows">
                        {doc.cons.map((line, idx) => (
                          <div key={idx} className="gd-list-row">
                            <span className="gd-list-bullet is-con" aria-hidden="true">−</span>
                            <input
                              type="text"
                              className="gd-input"
                              value={line}
                              onChange={(e) =>
                                updateDoc((prev) => ({
                                  ...prev,
                                  cons: prev.cons.map((c, i) => (i === idx ? e.target.value : c)),
                                }))
                              }
                              onKeyDown={(e) => {
                                if (
                                  e.key === "Enter" &&
                                  !e.nativeEvent.isComposing &&
                                  line.trim()
                                ) {
                                  e.preventDefault();
                                  updateDoc((prev) => ({ ...prev, cons: [...prev.cons, ""] }));
                                  focusLastInput(".gd-editor-cons-rows");
                                }
                              }}
                              placeholder={t("단점 입력 (Enter로 추가)", "Add a con (Enter for next)")}
                            />
                            <button
                              type="button"
                              className="gd-icon-btn is-danger"
                              aria-label={t("단점 삭제", "Remove con")}
                              onClick={() =>
                                updateDoc((prev) => ({
                                  ...prev,
                                  cons: prev.cons.filter((_, i) => i !== idx),
                                }))
                              }
                            >
                              <Trash2 size={13} />
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                <div className="gd-field">
                  <label className="gd-label">
                    <span>{t("유튜브 쇼케이스 링크", "YouTube Showcase URL")}</span>
                    <span className="gd-label-hint">{t("선택 사항", "Optional")}</span>
                  </label>
                  <input
                    type="url"
                    className="gd-input"
                    value={doc.videoUrl}
                    onChange={(e) => updateDoc((prev) => ({ ...prev, videoUrl: e.target.value }))}
                    placeholder="https://www.youtube.com/watch?v=..."
                  />
                  {doc.videoUrl && <GuideVideo url={doc.videoUrl} />}
                </div>

                {/* 외부 빌드 큐레이션·번역 정리 시 원작자와 원본 URL을 명시하는 크레딧 입력 */}
                <div className="gd-editor-credit-grid">
                  <div className="gd-field">
                    <label className="gd-label">
                      <span>{t("원작자 크레딧", "Original Creator")}</span>
                      <span className="gd-label-hint">{t("선택 사항", "Optional")}</span>
                    </label>
                    <input
                      type="text"
                      className="gd-input"
                      maxLength={80}
                      value={doc.sourceAuthor ?? ""}
                      onChange={(e) =>
                        updateDoc((prev) => ({ ...prev, sourceAuthor: e.target.value }))
                      }
                      placeholder={t(
                        "예: Phylaris POE (외부 빌드 번역·정리 시 입력)",
                        "e.g., Phylaris POE",
                      )}
                    />
                  </div>
                  <div className="gd-field">
                    <label className="gd-label">
                      <span>{t("원본 빌드/영상 링크", "Original Source URL")}</span>
                      <span className="gd-label-hint">http(s)</span>
                    </label>
                    <input
                      type="url"
                      className="gd-input"
                      maxLength={500}
                      value={doc.sourceUrl ?? ""}
                      onChange={(e) =>
                        updateDoc((prev) => ({ ...prev, sourceUrl: e.target.value }))
                      }
                      placeholder="https://www.youtube.com/watch?v=... 또는 https://poe.ninja/..."
                    />
                  </div>
                </div>
              </>
            )}

            {/* ── 탭 3: 개요·FAQ ───────────────────────────────────────────── */}
            {subTab === "overview" && (
              <>
                <div className="gd-editor-toolbar">
                  <div className="gd-toolbar-group">
                    <button
                      type="button"
                      className="gd-tool-btn"
                      onClick={() => {
                        activeFieldRef.current = { kind: "overview" };
                        setPickerInitialQuery("");
                        setPickerReplaceDoubleBracket(false);
                        setPickerOpen(true);
                      }}
                    >
                      <Search size={12} />
                      <span>{t("아이템·젬", "Entities")}</span>
                    </button>
                    <button
                      type="button"
                      className={`gd-tool-btn ${pickNodeMode ? "is-active is-picking" : ""}`}
                      onClick={() => onTogglePickNodeMode(!pickNodeMode)}
                    >
                      <Crosshair size={12} />
                      <span>
                        {pickNodeMode
                          ? t("트리 노드 클릭 중", "Picking...")
                          : t("노드 찍기", "Pick Node")}
                      </span>
                    </button>
                    {!previewMode && (
                      <div className="gd-toolbar-snippets" aria-label={t("빠른 서식 삽입", "Quick formatting")}>
                        <button
                          type="button"
                          className="gd-snippet-btn"
                          onClick={() => insertQuickSnippet(" → ")}
                          title={t("연계·업그레이드 화살표(→) 삽입", "Insert arrow (→)")}
                        >
                          <ArrowRight size={12} />
                        </button>
                        <button
                          type="button"
                          className="gd-snippet-btn"
                          onClick={() => insertQuickSnippet("\n## ")}
                          title={t("소제목 (##) 삽입", "Insert subheading (##)")}
                        >
                          <Heading2 size={12} />
                        </button>
                        <button
                          type="button"
                          className="gd-snippet-btn"
                          onClick={() => insertQuickSnippet("\n> ")}
                          title={t("강조 인용구 (>) 삽입", "Insert callout quote (>)")}
                        >
                          <Quote size={12} />
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="gd-mode-segment" role="group" aria-label={t("편집/미리보기 전환", "Edit or Preview mode")}>
                    <button
                      type="button"
                      className={!previewMode ? "is-active" : ""}
                      onClick={() => setPreviewMode(false)}
                    >
                      <PenLine size={11} />
                      <span>{t("작성", "Write")}</span>
                    </button>
                    <button
                      type="button"
                      className={previewMode ? "is-active" : ""}
                      onClick={() => setPreviewMode(true)}
                    >
                      <Eye size={11} />
                      <span>{t("미리보기", "Preview")}</span>
                    </button>
                  </div>
                </div>

                {previewMode ? (
                  <div className="gd-reader-drawer gd-editor-preview-surface">
                    <div className="gd-editorial-flow gd-editor-preview-flow">
                      <section className="gd-editorial-section is-first">
                        <GuideSectionHeader
                          iconUrl={editorBuildVisual.mainGem?.iconUrl ?? editorBuildVisual.classEmblemUrl}
                          fallbackIcon={<PoeSkillGemIcon size={16} />}
                          eyebrow="BUILD MECHANICS"
                          title={t("빌드 메커니즘 & 운영 개요", "Build Mechanics & Overview")}
                        />
                        {doc.overview.trim() ? (
                          <GuideRichText
                            text={doc.overview}
                            game={state.game}
                            guideId={activeGuideId}
                            stageId={activeStage?.stageId}
                            snapshot={activeSnapshot}
                            snapshots={doc.snapshots}
                            stages={doc.stages}
                            treeLayout={treeLayout}
                          />
                        ) : (
                          <p className="gd-editor-preview-empty">
                            {t("아직 작성된 개요가 없습니다.", "No overview written yet.")}
                          </p>
                        )}
                      </section>

                      {doc.faq.filter((row) => row.q.trim() || row.a.trim()).length > 0 && (
                        <section className="gd-editorial-section">
                          <GuideSectionHeader
                            fallbackIcon={<PoeGuideScrollIcon size={16} />}
                            eyebrow="QUESTIONS & ANSWERS"
                            title={t("자주 묻는 질문 (FAQ)", "FAQ")}
                          />
                          <div className="gd-editorial-faq">
                            {doc.faq
                              .filter((row) => row.q.trim() || row.a.trim())
                              .map((entry, idx) => (
                                <details key={idx} className="gd-editorial-faq-item" open>
                                  <summary>
                                    <span className="gd-editorial-faq-q">Q</span>
                                    <span className="gd-editorial-faq-title">
                                      <GuideRichText
                                        inline
                                        text={entry.q || t("(질문 미입력)", "(No question)")}
                                        game={state.game}
                                        guideId={activeGuideId}
                                        stageId={activeStage?.stageId}
                                        snapshot={activeSnapshot}
                                        snapshots={doc.snapshots}
                                        stages={doc.stages}
                                        treeLayout={treeLayout}
                                      />
                                    </span>
                                    <FaqSummaryAnchor
                                      answerText={entry.a}
                                      activeSnapshot={activeSnapshot}
                                      previousSnapshot={previousSnapshot}
                                      snapshots={doc.snapshots}
                                      stages={doc.stages}
                                      dbIndex={autocompleteIndexResource.data}
                                      treeLayout={treeLayout}
                                      assets={autocompleteAssets.data}
                                    />
                                    <ChevronDown size={15} className="gd-editorial-faq-chevron" />
                                  </summary>
                                  <div className="gd-editorial-faq-body">
                                    <GuideRichText
                                      text={entry.a || t("(답변 미입력)", "(No answer)")}
                                      game={state.game}
                                      guideId={activeGuideId}
                                      stageId={activeStage?.stageId}
                                      snapshot={activeSnapshot}
                                      snapshots={doc.snapshots}
                                      stages={doc.stages}
                                      treeLayout={treeLayout}
                                    />
                                  </div>
                                </details>
                              ))}
                          </div>
                        </section>
                      )}
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="gd-field">
                      <label className="gd-label">
                        <span>{t("빌드 메커니즘 & 운영 개요", "Build Mechanics & Overview")}</span>
                        <span className="gd-label-hint">
                          {t("이름 자동완성 · A → B 흐름도", "Autocomplete · A → B flow")}
                        </span>
                      </label>
                      <GuideAutocompleteField
                        multiline
                        rows={8}
                        value={doc.overview}
                        contextKey={`${activeGuideId}:overview`}
                        entries={autocompleteEntries}
                        boostedNames={stageOverlay.boostedNames}
                        boostedNodeIds={stageOverlay.boostedNodeIds}
                        recentTokens={recentTokensSet}
                        assets={autocompleteAssets.data}
                        onFocusElement={(el) => {
                          activeFieldRef.current = { kind: "overview" };
                          activeTextareaRef.current = el;
                        }}
                        onChange={(val) => updateDoc((prev) => ({ ...prev, overview: val }))}
                        onInsertedToken={rememberInsertedToken}
                        placeholder={t(
                          "핵심 시너지, 딜 사이클, 방어 기제, 크래프팅 우선순위 등을 작성하세요. 스킬·아이템 이름을 입력하면 자동완성이 뜹니다.",
                          "Explain core synergies, rotation, defensive layers, and crafting priorities.",
                        )}
                      />
                      <GuideFieldReferenceStrip
                        text={doc.overview}
                        game={state.game}
                        guideId={activeGuideId}
                        stageId={activeStage?.stageId}
                        snapshot={activeSnapshot}
                        snapshots={doc.snapshots}
                        stages={doc.stages}
                        treeLayout={treeLayout}
                      />
                    </div>

                    <div className="gd-field">
                      <div className="gd-label">
                        <span>{t("자주 묻는 질문 (FAQ)", "FAQ")}</span>
                        <button
                          type="button"
                          className="gd-inline-add-btn"
                          onClick={() => {
                            updateDoc((prev) => ({ ...prev, faq: [...prev.faq, { q: "", a: "" }] }));
                            focusLastInput(".gd-editor-faq-rows");
                          }}
                        >
                          <Plus size={12} />
                          <span>{t("질문 추가", "Add Q&A")}</span>
                        </button>
                      </div>
                      {doc.faq.length === 0 ? (
                        <button
                          type="button"
                          className="gd-empty-row-trigger"
                          onClick={() => {
                            updateDoc((prev) => ({ ...prev, faq: [{ q: "", a: "" }] }));
                            focusLastInput(".gd-editor-faq-rows");
                          }}
                        >
                          <Plus size={12} />
                          <span>
                            {t(
                              "독자가 자주 묻는 질문 추가 (예: 업그레이드 우선순위는?)",
                              "Add a frequently asked question (e.g. Upgrade priority?)",
                            )}
                          </span>
                        </button>
                      ) : (
                        <div className="gd-editor-faq-rows">
                          {doc.faq.map((entry, idx) => (
                            <div key={idx} className="gd-faq-edit-card">
                              <div className="gd-list-row">
                                <span className="gd-faq-num-badge">Q{idx + 1}</span>
                                <input
                                  type="text"
                                  className="gd-input"
                                  value={entry.q}
                                  onChange={(e) =>
                                    updateDoc((prev) => ({
                                      ...prev,
                                      faq: prev.faq.map((row, i) =>
                                        i === idx ? { ...row, q: e.target.value } : row,
                                      ),
                                    }))
                                  }
                                  placeholder={t("질문을 입력하세요", "Enter question")}
                                />
                                <button
                                  type="button"
                                  className="gd-icon-btn is-danger"
                                  aria-label={t("질문 삭제", "Remove Q&A")}
                                  onClick={() =>
                                    updateDoc((prev) => ({
                                      ...prev,
                                      faq: prev.faq.filter((_, i) => i !== idx),
                                    }))
                                  }
                                >
                                  <Trash2 size={13} />
                                </button>
                              </div>
                              <GuideAutocompleteField
                                multiline
                                rows={2}
                                value={entry.a}
                                contextKey={`${activeGuideId}:faq:${idx}`}
                                entries={autocompleteEntries}
                                boostedNames={stageOverlay.boostedNames}
                                boostedNodeIds={stageOverlay.boostedNodeIds}
                                recentTokens={recentTokensSet}
                                assets={autocompleteAssets.data}
                                onFocusElement={(el) => {
                                  activeFieldRef.current = { kind: "faq", index: idx };
                                  activeTextareaRef.current = el;
                                }}
                                onChange={(val) =>
                                  updateDoc((prev) => ({
                                    ...prev,
                                    faq: prev.faq.map((row, i) =>
                                      i === idx ? { ...row, a: val } : row,
                                    ),
                                  }))
                                }
                                onInsertedToken={rememberInsertedToken}
                                placeholder={t(
                                  "답변 (예: 죽음의 하프 → 죽음의 깃 순으로 업그레이드)",
                                  "Answer (type item/gem names to autocomplete)",
                                )}
                              />
                              <GuideFieldReferenceStrip
                                text={entry.a}
                                game={state.game}
                                guideId={activeGuideId}
                                stageId={activeStage?.stageId}
                                snapshot={activeSnapshot}
                                snapshots={doc.snapshots}
                                stages={doc.stages}
                                treeLayout={treeLayout}
                              />
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </>
                )}
              </>
            )}
            </div>
          </>
        )}
      </div>

      {isLoggedIn && doc && activeGuideId && (
        <footer className="gd-drawer-foot gd-editor-foot">
          <div className="gd-editor-foot-left">
            <button
              type="button"
              className="gd-btn-secondary gd-btn-sm"
              disabled={saveStatus === "saving"}
              onClick={() => void flushDraftSave()}
            >
              <Save size={13} />
              <span>{t("초안 저장", "Save Draft")}</span>
            </button>
            <button
              type="button"
              className="gd-icon-btn is-danger"
              title={t("가이드 삭제", "Delete guide")}
              onClick={() => setDeleteModalOpen(true)}
            >
              <Trash2 size={14} />
            </button>
          </div>

          <button
            type="button"
            className="gd-btn-primary gd-btn-sm"
            disabled={publishing}
            onClick={() => void handleOpenPublishModal()}
          >
            {publishing ? <Loader2 size={14} className="spin" /> : <UploadCloud size={14} />}
            <span>
              {isPublished
                ? t("발행 관리 / 갱신", "Publish / Update")
                : desiredVisibility === "unlisted"
                  ? t("링크 공유로 발행", "Publish Unlisted")
                  : desiredVisibility === "public"
                    ? t("전체 공개로 발행", "Publish Publicly")
                    : t("발행 설정", "Publish Settings")}
            </span>
          </button>
        </footer>
      )}

      {/* [[ 엔티티 검색 포털 다이얼로그 */}
      <GuideEntityPicker
        open={pickerOpen}
        game={state.game}
        stageId={activeStage?.stageId}
        snapshot={activeSnapshot}
        state={state}
        treeLayout={treeLayout}
        initialQuery={pickerInitialQuery}
        onSelect={(token) => {
          setPickerOpen(false);
          insertTokenAtActiveField(token, pickerReplaceDoubleBracket);
          setPickerReplaceDoubleBracket(false);
        }}
        onClose={() => {
          setPickerOpen(false);
          setPickerReplaceDoubleBracket(false);
        }}
      />

      {/* 발행 미리보기 · 공개 범위 · 깨진 링크 검사 모달 */}
      {publishModalOpen && doc && activeGuideId && (
        <div className="gd-modal-backdrop" onClick={() => setPublishModalOpen(false)}>
          <div className="gd-modal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
            <div className="gd-modal-head">
              <h3>{t("가이드 발행 설정", "Publish Guide")}</h3>
              <button type="button" className="gd-icon-btn" onClick={() => setPublishModalOpen(false)}>
                <X size={15} />
              </button>
            </div>
            <div className="gd-modal-body">
              <div>
                <strong>{doc.title || t("(제목 없음)", "(Untitled)")}</strong>
                <div style={{ color: "#9e9586", fontSize: 12, marginTop: 3 }}>
                  {t(
                    `총 ${doc.stages.length}단계 · 스냅샷 연결 ${doc.stages.length - stageMissingSnapCount}/${doc.stages.length}`,
                    `${doc.stages.length} stages · ${doc.stages.length - stageMissingSnapCount}/${doc.stages.length} captured`,
                  )}
                  {guideMeta?.publishedAt
                    ? ` · ${t("최근 발행", "Last published")} ${formatRelativeTime(guideMeta.publishedAt, isKo)}`
                    : ""}
                </div>
              </div>

              {stageMissingSnapCount > 0 && (
                <div className="gd-notice is-warn">
                  <span>
                    <AlertTriangle size={14} style={{ verticalAlign: "-2px", marginRight: 6 }} />
                    {t(
                      `스냅샷이 연결되지 않은 단계가 ${stageMissingSnapCount}개 있습니다. 각 단계에서 [현재 빌드 캡처] 또는 [PoB 프리셋 연결]을 권장합니다.`,
                      `${stageMissingSnapCount} stage(s) have no build snapshot captured yet.`,
                    )}
                  </span>
                </div>
              )}

              <div className="gd-visibility-options">
                <button
                  type="button"
                  className={`gd-vis-card ${publishVisibility === "public" ? "is-selected" : ""}`}
                  onClick={() => setPublishVisibility("public")}
                >
                  <strong>
                    <Globe size={13} style={{ verticalAlign: "-2px", marginRight: 5 }} />
                    {t("전체 공개 (Public)", "Public")}
                  </strong>
                  <span>{t("가이드 목록(/guides)과 검색 결과에 노출됩니다.", "Listed in /guides directory.")}</span>
                </button>
                <button
                  type="button"
                  className={`gd-vis-card ${publishVisibility === "unlisted" ? "is-selected" : ""}`}
                  onClick={() => setPublishVisibility("unlisted")}
                >
                  <strong>
                    <Link2 size={13} style={{ verticalAlign: "-2px", marginRight: 5 }} />
                    {t("링크 공유 (Unlisted)", "Unlisted")}
                  </strong>
                  <span>{t("목록엔 숨기고 URL을 아는 사람만 볼 수 있습니다.", "Hidden from list; accessible via URL.")}</span>
                </button>
              </div>

              {brokenLinks.length > 0 && (
                <div className="gd-notice is-error" style={{ flexDirection: "column", alignItems: "stretch" }}>
                  <strong>
                    {t(
                      `발행 중단: 깨진 참조 ${brokenLinks.length}건이 발견되었습니다.`,
                      `Publish blocked: ${brokenLinks.length} broken reference(s) found.`,
                    )}
                  </strong>
                  <ul className="gd-broken-list">
                    {brokenLinks.map((bl, idx) => (
                      <li key={idx}>
                        <button
                          type="button"
                          className="gd-broken-jump-btn"
                          onClick={() => jumpToBrokenLink(bl)}
                        >
                          <span>
                            <code>{bl.token}</code> — {bl.field} ({bl.reason})
                          </span>
                          <span className="gd-broken-jump-hint">{t("위치로 이동 →", "Go →")}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {isPublished && (
                <div className="gd-notice" style={{ justifyContent: "space-between" }}>
                  <span style={{ fontSize: 12 }}>
                    {window.location.origin}
                    {guideDetailPath(activeGuideId)}
                  </span>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button
                      type="button"
                      className="gd-btn-secondary"
                      onClick={async () => {
                        const url = `${window.location.origin}${guideDetailPath(activeGuideId)}`;
                        const ok = await copyTextToClipboard(url);
                        if (ok) {
                          setCopiedLink(true);
                          window.setTimeout(() => setCopiedLink(false), 1800);
                        }
                      }}
                    >
                      {copiedLink ? <Check size={12} /> : <Copy size={12} />}
                      <span>{copiedLink ? t("복사됨", "Copied") : t("링크 복사", "Copy")}</span>
                    </button>
                    <button
                      type="button"
                      className="gd-btn-secondary"
                      onClick={() => {
                        setPublishModalOpen(false);
                        onOpenGuidePage(guideDetailPath(activeGuideId));
                      }}
                    >
                      <ExternalLink size={12} />
                      <span>{t("가이드 보기", "View")}</span>
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="gd-modal-foot">
              {isPublished && (
                <button
                  type="button"
                  className="gd-btn-secondary"
                  disabled={publishing}
                  onClick={() => void handleUnpublish()}
                >
                  {t("비공개(초안)로 전환", "Unpublish")}
                </button>
              )}
              <button
                type="button"
                className="gd-btn-secondary"
                onClick={() => setPublishModalOpen(false)}
              >
                {t("닫기", "Close")}
              </button>
              <button
                type="button"
                className="gd-btn-primary"
                disabled={publishing || !doc.title.trim()}
                onClick={() => void handlePublish()}
              >
                {publishing ? <Loader2 size={13} className="spin" /> : <UploadCloud size={13} />}
                <span>{isPublished ? t("최신 초안으로 재발행", "Republish") : t("지금 발행", "Publish Now")}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 삭제 확인 모달 */}
      {deleteModalOpen && (
        <div className="gd-modal-backdrop" onClick={() => setDeleteModalOpen(false)}>
          <div className="gd-modal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
            <div className="gd-modal-head">
              <h3>{t("가이드 삭제", "Delete Guide")}</h3>
              <button type="button" className="gd-icon-btn" onClick={() => setDeleteModalOpen(false)}>
                <X size={15} />
              </button>
            </div>
            <div className="gd-modal-body">
              <p style={{ margin: 0 }}>
                {t(
                  "이 가이드와 저장된 모든 단계 스냅샷을 영구 삭제합니다. 계속할까요?",
                  "This will permanently delete this guide and all captured stage snapshots. Continue?",
                )}
              </p>
            </div>
            <div className="gd-modal-foot">
              <button type="button" className="gd-btn-secondary" onClick={() => setDeleteModalOpen(false)}>
                {t("취소", "Cancel")}
              </button>
              <button
                type="button"
                className="gd-btn-danger"
                disabled={deleting}
                onClick={() => void handleDeleteGuide()}
              >
                {deleting ? <Loader2 size={13} className="spin" /> : <Trash2 size={13} />}
                <span>{t("영구 삭제", "Delete")}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
