// 프레임리스 플로팅 씬(Sin) 스프라이트 컴패니언 & 뷰포트 자동 배치·말풍선 대화형 PoB 실측 어드바이저 위젯

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Check,
  Compass,
  Crown,
  ExternalLink,
  Gem,
  GitBranch,
  History,
  Loader2,
  Move,
  RotateCcw,
  Send,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { api } from "../api";
import sinIdleUrl from "../assets/sprites/sin/idle.webp";
import sinRecommendUrl from "../assets/sprites/sin/recommend.webp";
import sinThinkingUrl from "../assets/sprites/sin/thinking.webp";
import sinWarningUrl from "../assets/sprites/sin/warning.webp";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { PoeKeywordText, usePoeKeywords } from "./PoeKeywords";
import type { WorkspaceTabId } from "../sessionStorage";
import type {
  BuildState,
  SinApplyPayload,
  SinAskResponse,
  SinMood,
  SinRecommendation,
  SinTreeOverlay,
  TreeLayout,
  TreeLayoutNode,
} from "../types";

type SinFocus = "auto" | "dps" | "ehp" | "sustain";

interface ChatMessage {
  id: string;
  role: "user" | "sin";
  text: string;
  mood?: SinMood;
  intent?: string;
  // 측정 당시 빌드 리비전 — 이후 어떤 경로로든 빌드가 바뀌면 이전 응답 카드를 재질문 필요 상태로 전환
  measuredRev?: number;
  recommendations?: SinRecommendation[];
  followups?: string[];
  error?: boolean;
}

interface Props {
  state: BuildState;
  treeLayout: TreeLayout | null;
  activeTab?: WorkspaceTabId;
  advisorOpen: boolean;
  busy: boolean;
  onApplyRecommendation: (payload: SinApplyPayload) => Promise<void>;
  onBeforeAsk?: () => Promise<boolean>;
  onFocusTreeNodes: (nodeIds: number[]) => void;
  onUpdateSinOverlay?: (overlay: SinTreeOverlay | null) => void;
}

const SIN_SPRITE_BY_MOOD: Record<SinMood, string> = {
  idle: sinIdleUrl,
  thinking: sinThinkingUrl,
  recommend: sinRecommendUrl,
  warning: sinWarningUrl,
};

const SIN_POS_STORAGE_KEY = "pob_sin_anchor_v1";

interface SinAnchorPos {
  cx: number;
  bottomY: number;
}

function clampSinAnchor(pos: SinAnchorPos, figW: number, figH: number): SinAnchorPos {
  if (typeof window === "undefined") return pos;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const halfCore = Math.max(58, figW * 0.34);
  const minCx = halfCore + 8;
  const maxCx = Math.max(minCx, vw - halfCore - 8);
  const minBottomY = Math.min(vh - 8, figH + 48);
  const maxBottomY = Math.max(minBottomY, vh - 6);
  return {
    cx: Math.round(Math.max(minCx, Math.min(maxCx, pos.cx))),
    bottomY: Math.round(Math.max(minBottomY, Math.min(maxBottomY, pos.bottomY))),
  };
}

function loadSavedSinAnchor(): SinAnchorPos | null {
  try {
    const raw = window.localStorage.getItem(SIN_POS_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SinAnchorPos>;
    if (
      typeof parsed.cx === "number" &&
      Number.isFinite(parsed.cx) &&
      typeof parsed.bottomY === "number" &&
      Number.isFinite(parsed.bottomY)
    ) {
      return { cx: parsed.cx, bottomY: parsed.bottomY };
    }
  } catch {
    // 저장소 접근 불가 시 기본 위치 사용
  }
  return null;
}

function fmtNum(val: unknown): string {
  const n = Number(val ?? 0);
  if (!Number.isFinite(n) || n === 0) return "0";
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (Math.abs(n) >= 1_000) return Math.round(n).toLocaleString();
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

function fmtDelta(val?: number | null): string | null {
  if (val === null || val === undefined || !Number.isFinite(val)) return null;
  if (Math.abs(val) < 0.05) return null;
  return `${val > 0 ? "+" : ""}${val.toFixed(1)}%`;
}

function recKey(msgId: string, idx: number, rec: SinRecommendation): string {
  return `${msgId}:${idx}:${rec.kind}:${rec.nodeId ?? rec.title}`;
}

export const SinAdvisorWidget: React.FC<Props> = ({
  state,
  treeLayout,
  activeTab = "tree",
  advisorOpen,
  busy,
  onApplyRecommendation,
  onBeforeAsk,
  onFocusTreeNodes,
  onUpdateSinOverlay,
}) => {
  const { isKo, lang, t } = useI18n();
  const { translateClass, translateGem, translateNode } = useGameI18n();
  const { openKeyword } = usePoeKeywords();

  const [open, setOpen] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [bubbleDismissed, setBubbleDismissed] = useState(false);
  // 자유 드래그 위치 (null이면 기본 우측 하단 앵커 사용)
  const [customPos, setCustomPos] = useState<SinAnchorPos | null>(() => loadSavedSinAnchor());
  const [isDragging, setIsDragging] = useState(false);
  const [viewport, setViewport] = useState(() => ({
    w: typeof window !== "undefined" ? window.innerWidth : 1440,
    h: typeof window !== "undefined" ? window.innerHeight : 900,
  }));
  const [focus, setFocus] = useState<SinFocus>("auto");
  const [input, setInput] = useState("");
  const [asking, setAsking] = useState(false);
  const [mood, setMood] = useState<SinMood>("idle");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [applyingKey, setApplyingKey] = useState<string | null>(null);
  const [appliedKeys, setAppliedKeys] = useState<Record<string, boolean>>({});
  const [buildRev, setBuildRev] = useState(0);

  const threadRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    origCx: number;
    origBottomY: number;
    moved: boolean;
  } | null>(null);
  const suppressClickRef = useRef(false);

  // 언마운트·세션 전환·수동 빌드 수정·진행 중 수동 PATCH 시 이전 비동기 응답 및 자동 적용을 막는 추적 ref
  const mountedRef = useRef(true);
  const sessionIdRef = useRef(state.sessionId);
  const busyRef = useRef(busy);
  const buildRevRef = useRef(0);
  const lastStateRef = useRef(state);
  if (lastStateRef.current !== state) {
    lastStateRef.current = state;
    buildRevRef.current += 1;
  }
  sessionIdRef.current = state.sessionId;
  busyRef.current = busy;

  useEffect(() => {
    setBuildRev(buildRevRef.current);
  }, [state]);

  useEffect(() => {
    mountedRef.current = true;
    const onResize = () => {
      setViewport({ w: window.innerWidth, h: window.innerHeight });
    };
    window.addEventListener("resize", onResize);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("resize", onResize);
    };
  }, []);

  const errorCount = useMemo(
    () => state.validation.findings.filter((f) => f.weight === "error").length,
    [state.validation.findings],
  );
  const cautionCount = useMemo(
    () => state.validation.findings.filter((f) => f.weight === "caution").length,
    [state.validation.findings],
  );

  // 초기 표정 외 나머지 3종 64프레임 스프라이트는 브라우저 유휴 시점에 지연 프리로드해 첫 로드 부담 최소화
  useEffect(() => {
    const initialMood: SinMood = errorCount > 0 ? "warning" : "idle";
    const others = (Object.entries(SIN_SPRITE_BY_MOOD) as Array<[SinMood, string]>)
      .filter(([m]) => m !== initialMood)
      .map(([, src]) => src);
    const preloadRest = () => {
      for (const src of others) {
        const img = new Image();
        img.decoding = "async";
        img.src = src;
      }
    };
    const w = window as Window & {
      requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
      cancelIdleCallback?: (id: number) => void;
    };
    if (typeof w.requestIdleCallback === "function") {
      const idleId = w.requestIdleCallback(preloadRest, { timeout: 2500 });
      return () => w.cancelIdleCallback?.(idleId);
    }
    const timer = window.setTimeout(preloadRest, 1800);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 트리 레이아웃 ID/이름 빠른 조회 인덱스 (노드·성유 한글명 및 위치 점프용)
  const nodeLookups = useMemo(() => {
    const byId = new Map<number, TreeLayoutNode>();
    const byLowerName = new Map<string, TreeLayoutNode>();
    if (treeLayout) {
      for (const n of treeLayout.nodes) {
        byId.set(n.id, n);
        if (n.name && !byLowerName.has(n.name.toLowerCase())) {
          byLowerName.set(n.name.toLowerCase(), n);
        }
      }
    }
    return { byId, byLowerName };
  }, [treeLayout]);

  const starterPrompts = useMemo(
    () =>
      isKo
        ? [
            "화력 올릴 패시브 노드 추천해줘",
            "주력 스킬 보조 젬 추천해줘",
            "생존(EHP)·저항 약점 진단해줘",
            state.game === "poe2" ? "포위 매커니즘 설명해줘" : "감전 매커니즘 설명해줘",
          ]
        : [
            "Recommend passive nodes for more DPS",
            "Recommend support gems for my main skill",
            "Diagnose survivability (EHP) and resistance gaps",
            state.game === "poe2" ? "Explain Surrounded mechanic" : "Explain Shock mechanic",
          ],
    [isKo, state.game],
  );

  const buildWelcomeMessage = (): ChatMessage => {
    const stats = state.stats ?? {};
    const dpsVal = Number(stats.FullDPS ?? 0) > 0 ? stats.FullDPS : stats.CombinedDPS;
    const dpsLabel = Number(stats.FullDPS ?? 0) > 0 ? "Full DPS" : "Combined DPS";
    const ehpVal = stats.TotalEHP;

    const welcomeMood: SinMood = errorCount > 0 ? "warning" : "idle";
    const text = isKo
      ? errorCount > 0
        ? `추방자여, 현재 빌드(${dpsLabel} ${fmtNum(dpsVal)}, EHP(유효체력) ${fmtNum(ehpVal)})에 치명적 오류 ${errorCount}건이 보이오. 전직 변경이나 패시브·보조 젬·약점 진단 중 무엇을 살펴볼지 명하시오.`
        : `추방자여, 내가 자네 곁에서 빌드를 살피고 있소. 전직·레벨 변경부터 패시브 노드·보조 젬·성유·약점 진단까지 무엇이든 말하시오.`
      : errorCount > 0
        ? `Exile, I sense ${errorCount} critical issue(s) (${dpsLabel} ${fmtNum(dpsVal)}, EHP ${fmtNum(ehpVal)}). Command me to switch ascendancy, check nodes, supports, or diagnose weaknesses.`
        : `Exile, I watch beside your build. Ask me to switch ascendancy or level, or measure passive nodes, supports, anoints, and weaknesses live in PoB.`;

    return {
      id: `welcome-${state.sessionId}`,
      role: "sin",
      text,
      mood: welcomeMood,
      measuredRev: buildRevRef.current,
      followups: starterPrompts,
    };
  };

  // 세션(빌드)이 바뀌면 대화와 상태를 해당 빌드에 맞게 초기화
  useEffect(() => {
    const initial = buildWelcomeMessage();
    setMessages([initial]);
    setMood(errorCount > 0 ? "warning" : "idle");
    setAppliedKeys({});
    setShowHistory(false);
    setBubbleDismissed(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.sessionId]);

  // 새 메시지 도착 또는 확장 시 최신 대화로 하단 스크롤 (이전 대화 펼침 시에는 맨 위로 올려 숨겼던 대화를 바로 보여줌)
  useEffect(() => {
    if (!open) return;
    const el = threadRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [messages, asking, open]);

  useEffect(() => {
    if (!open || !showHistory) return;
    const el = threadRef.current;
    if (el) {
      el.scrollTop = 0;
    }
  }, [showHistory, open]);

  // 확장 시 프롬프트 입력창 포커스
  useEffect(() => {
    if (open) {
      const id = window.setTimeout(() => inputRef.current?.focus(), 60);
      return () => window.clearTimeout(id);
    }
  }, [open]);

  const displayedMood: SinMood = asking
    ? "thinking"
    : !open && errorCount > 0
      ? "warning"
      : mood;

  const dockHint = useMemo(() => {
    if (errorCount > 0) {
      return isKo
        ? `빌드 오류 ${errorCount}건 감지 · 눌러서 확인`
        : `${errorCount} build error(s) · click to inspect`;
    }
    if (cautionCount > 0) {
      return isKo
        ? `주의 ${cautionCount}건 · 말을 걸어 조언 구하기`
        : `${cautionCount} caution(s) · click to ask Sin`;
    }
    return isKo
      ? "전직·노드·보조 젬 조언이 필요하면 말을 거시오."
      : "Speak if you seek build or ascendancy counsel.";
  }, [errorCount, cautionCount, isKo]);

  const handleAsk = async (promptText: string) => {
    const clean = promptText.trim();
    if (!clean || asking) return;
    if (!open) setOpen(true);

    const reqSessionId = state.sessionId;
    const reqBuildRev = buildRevRef.current;

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      role: "user",
      text: clean,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setAsking(true);
    setMood("thinking");

    try {
      if (onBeforeAsk) {
        const synced = await onBeforeAsk();
        if (!synced || !mountedRef.current || sessionIdRef.current !== reqSessionId) {
          setAsking(false);
          setMood("idle");
          return;
        }
      }
      const res: SinAskResponse = await api.askSin(reqSessionId, {
        prompt: clean,
        lang,
        focus,
      });
      if (!mountedRef.current || sessionIdRef.current !== reqSessionId) return;

      const nextMood: SinMood =
        res.mood === "recommend" || res.mood === "warning" || res.mood === "thinking"
          ? res.mood
          : "idle";
      const sinMsgId = `s-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      const recs = res.recommendations ?? [];

      // 씬이 패시브 노드 추천을 반환하면 현재 노드는 유지한 채 추천 노드·경로를 트리에 자동으로 시안 겹쳐보기 표시
      if (onUpdateSinOverlay) {
        const addIds: number[] = [];
        const refundIds: number[] = [];
        const rankedTargetIds: number[] = [];
        for (const r of recs) {
          if (r.kind !== "node") continue;
          const pType = r.applyPayload?.type;
          const allIds: number[] = [];
          if (r.nodeId) allIds.push(r.nodeId);
          for (const pid of r.pathIds ?? []) {
            if (!allIds.includes(pid)) allIds.push(pid);
          }
          if (r.nodeId && !rankedTargetIds.includes(r.nodeId)) {
            rankedTargetIds.push(r.nodeId);
          }
          if (pType === "deallocate_node") {
            for (const id of allIds) {
              if (!refundIds.includes(id)) refundIds.push(id);
            }
          } else {
            for (const id of allIds) {
              if (!addIds.includes(id)) addIds.push(id);
            }
          }
        }
        if (addIds.length > 0 || refundIds.length > 0) {
          onUpdateSinOverlay({ addIds, refundIds, rankedTargetIds, visible: true });
        }
      }

      setMood(nextMood);
      setMessages((prev) => [
        ...prev,
        {
          id: sinMsgId,
          role: "sin",
          text: res.reply,
          mood: nextMood,
          intent: res.intent,
          measuredRev: reqBuildRev,
          recommendations: recs,
          followups: res.followups ?? [],
        },
      ]);

      // 사용자가 "젬링으로 어센던시 바꿔줘"처럼 명확한 변경 명령을 내렸고 대기 중 빌드가 수동 수정되지 않았을 때만 자동 적용
      const autoIdx = recs.findIndex(
        (r) => r.autoApply && r.canApply && r.applyPayload && r.applyPayload.type !== "open_tab",
      );
      if (
        autoIdx >= 0 &&
        mountedRef.current &&
        !busyRef.current &&
        sessionIdRef.current === reqSessionId &&
        buildRevRef.current === reqBuildRev
      ) {
        const target = recs[autoIdx];
        const autoKey = recKey(sinMsgId, autoIdx, target);
        setApplyingKey(autoKey);
        try {
          await onApplyRecommendation(target.applyPayload!);
          if (!mountedRef.current || sessionIdRef.current !== reqSessionId) return;
          setAppliedKeys((prev) => ({ ...prev, [autoKey]: true }));
          setMood("recommend");
        } catch (applyErr) {
          if (!mountedRef.current || sessionIdRef.current !== reqSessionId) return;
          const errText = applyErr instanceof Error ? applyErr.message : String(applyErr);
          setMood("warning");
          setMessages((prev) => [
            ...prev,
            {
              id: `auto-err-${Date.now()}`,
              role: "sin",
              mood: "warning",
              error: true,
              text: isKo
                ? `변경 적용 중 오류가 발생했소: ${errText}`
                : `Failed to apply character change: ${errText}`,
            },
          ]);
        } finally {
          if (mountedRef.current && sessionIdRef.current === reqSessionId) {
            setApplyingKey(null);
          }
        }
      }
    } catch (err) {
      if (!mountedRef.current || sessionIdRef.current !== reqSessionId) return;
      const errText = err instanceof Error ? err.message : String(err);
      setMood("warning");
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "sin",
          mood: "warning",
          error: true,
          text: isKo
            ? `엔진 측정 중 문제가 발생했소: ${errText}`
            : `PoB measurement failed: ${errText}`,
          followups: starterPrompts.slice(0, 2),
        },
      ]);
    } finally {
      if (mountedRef.current && sessionIdRef.current === reqSessionId) {
        setAsking(false);
      }
    }
  };

  const handleApply = async (key: string, payload: SinApplyPayload) => {
    if (payload.type === "open_tab") {
      await onApplyRecommendation(payload);
      // 탭 이동 후 말풍선이 대상 탭의 체크박스·입력창을 가리지 않도록 자동으로 접음
      setOpen(false);
      setShowHistory(false);
      return;
    }
    if (applyingKey || busy) return;
    setApplyingKey(key);
    try {
      await onApplyRecommendation(payload);
      setAppliedKeys((prev) => ({ ...prev, [key]: true }));
      setMood("recommend");
    } catch (err) {
      const errText = err instanceof Error ? err.message : String(err);
      setMood("warning");
      setMessages((prev) => [
        ...prev,
        {
          id: `apply-err-${Date.now()}`,
          role: "sin",
          mood: "warning",
          error: true,
          text: isKo ? `적용에 실패했소: ${errText}` : `Failed to apply change: ${errText}`,
        },
      ]);
    } finally {
      setApplyingKey(null);
    }
  };

  const renderRecTitle = (rec: SinRecommendation): { primary: string; secondary?: string } => {
    if (rec.kind === "support") {
      const tr = translateGem(state.game, rec.title);
      return {
        primary: tr.text,
        secondary: isKo && tr.text !== rec.title ? rec.title : undefined,
      };
    }
    if (rec.kind === "node" || rec.kind === "anoint") {
      const layoutNode =
        (rec.nodeId ? nodeLookups.byId.get(rec.nodeId) : undefined) ??
        nodeLookups.byLowerName.get(rec.title.toLowerCase());
      const fakeNode: TreeLayoutNode = layoutNode ?? {
        id: rec.nodeId ?? 0,
        name: rec.title,
        type: "Notable",
        x: 0,
        y: 0,
        stats: [],
        ascendancy: null,
        linked: [],
        group: null,
        orbit: null,
      };
      const tr = translateNode(state.game, fakeNode);
      return {
        primary: tr.name.text || rec.title,
        secondary: isKo && tr.name.text && tr.name.text !== rec.title ? rec.title : undefined,
      };
    }
    if (rec.kind === "character") {
      const payload = rec.applyPayload?.type === "patch_character" ? rec.applyPayload : null;
      if (payload?.ascendancy && payload.ascendancy !== "None") {
        const ascTr = translateClass(state.game, payload.ascendancy);
        const clsTr = payload.className ? translateClass(state.game, payload.className) : null;
        const primary =
          clsTr && clsTr.text !== ascTr.text ? `${clsTr.text} · ${ascTr.text}` : ascTr.text;
        return {
          primary,
          secondary: isKo && ascTr.text !== payload.ascendancy ? payload.ascendancy : undefined,
        };
      }
      if (payload?.className && !payload.ascendancy) {
        const clsTr = translateClass(state.game, payload.className);
        return {
          primary: clsTr.text,
          secondary: isKo && clsTr.text !== payload.className ? payload.className : undefined,
        };
      }
      return { primary: rec.title };
    }
    if (rec.kind === "mechanic") {
      return {
        primary: rec.title,
        secondary:
          isKo && rec.titleEn && rec.titleEn !== rec.title ? rec.titleEn : undefined,
      };
    }
    return { primary: rec.title };
  };

  const resolveHighlightIds = (rec: SinRecommendation): number[] => {
    const ids: number[] = [];
    if (rec.nodeId) ids.push(rec.nodeId);
    if (rec.pathIds && rec.pathIds.length > 0) {
      for (const pid of rec.pathIds) {
        if (!ids.includes(pid)) ids.push(pid);
      }
    }
    if (ids.length === 0 && rec.kind === "anoint") {
      const match = nodeLookups.byLowerName.get(rec.title.toLowerCase());
      if (match) ids.push(match.id);
    }
    return ids;
  };

  const getApplyLabel = (payload: SinApplyPayload): string => {
    switch (payload.type) {
      case "allocate_node":
        return t("바로 찍기", "Allocate");
      case "deallocate_node":
        return t("노드 회수", "Refund");
      case "patch_gem":
        return t("바로 장착", "Socket Gem");
      case "equip_anoint":
        return t("목걸이에 적용", "Anoint");
      case "patch_character":
        return t("바로 변경", "Switch");
      case "open_tab":
        return t("탭 이동", "Open Tab");
    }
  };

  const kindLabel = (kind: SinRecommendation["kind"]): string => {
    switch (kind) {
      case "node":
        return t("패시브", "Node");
      case "support":
        return t("보조 젬", "Support");
      case "anoint":
        return t("성유", "Anoint");
      case "character":
        return t("전직·캐릭터", "Character");
      case "insight":
        return t("진단", "Diagnosis");
      case "mechanic":
        return t("매커니즘", "Mechanic");
    }
  };

  // 기본 말풍선 모드에서는 가장 최근 1교환만 가볍게 띄우고, '이전 대화' 토글로 전체 기록을 펼침
  const visibleMessages = useMemo(() => {
    if (showHistory || messages.length <= 2) return messages;
    const tail = messages.slice(-2);
    if (tail[tail.length - 1]?.role === "user") return [tail[tail.length - 1]];
    return tail;
  }, [messages, showHistory]);

  const hiddenCount = Math.max(0, messages.length - visibleMessages.length);

  // 현재 씬 본체 크기 및 화면 앵커(발 중심 기준) 계산
  const figW = open ? 286 : 210;
  const figH = open ? 202 : 148;
  // 우측 빌드 어드바이저 드로어가 열려 있을 때 실제 드로어 DOM 좌측 경계를 측정해 겹침 방지
  const [drawerLeft, setDrawerLeft] = useState<number | null>(null);
  useEffect(() => {
    if (!advisorOpen) {
      setDrawerLeft(null);
      return;
    }
    const measure = () => {
      const el = document.querySelector(".studio-advisor-drawer, .advisor-drawer");
      if (el) {
        const rect = el.getBoundingClientRect();
        if (rect.width > 0) {
          setDrawerLeft(Math.round(rect.left));
          return;
        }
      }
      setDrawerLeft(Math.round(viewport.w - Math.min(460, viewport.w * 0.44)));
    };
    measure();
    const timer = window.setTimeout(measure, 120);
    window.addEventListener("resize", measure);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("resize", measure);
    };
  }, [advisorOpen, viewport.w]);

  const rightSafeEdge =
    advisorOpen && drawerLeft !== null
      ? Math.max(240, drawerLeft - 10)
      : viewport.w - 10;

  const defaultAnchor: SinAnchorPos = useMemo(
    () =>
      clampSinAnchor(
        {
          cx: rightSafeEdge - figW / 2,
          bottomY: viewport.h - 10,
        },
        figW,
        figH,
      ),
    [rightSafeEdge, viewport.h, figW, figH],
  );

  const activeAnchor = useMemo(
    () => (customPos ? clampSinAnchor(customPos, figW, figH) : defaultAnchor),
    [customPos, defaultAnchor, figW, figH],
  );

  // 말풍선 뷰포트 안전 배치 계산:
  // 씬 본체가 중앙/상단/좁은 화면·드로어 개방 상태 어디에 있더라도 컨트롤·본문·입력 캡슐이 화면/사이드바/드로어에 겹치지 않도록 클램프
  const speechBox = useMemo(() => {
    const sidebarEl =
      typeof document !== "undefined" ? document.querySelector(".sidebar") : null;
    const sidebarRight =
      sidebarEl && !customPos && advisorOpen
        ? Math.round(sidebarEl.getBoundingClientRect().right)
        : 0;
    const padX = Math.max(12, sidebarRight > 0 && rightSafeEdge - sidebarRight >= 260 ? sidebarRight + 10 : 12);
    const topSafe = viewport.h >= 640 ? 88 : 54; // 상단 헤더(44px) + 트리 상단 컨트롤(y44~84) 회피
    const bottomSafe = 14;
    const maxAvailWidth = Math.max(220, rightSafeEdge - padX);
    const figGap = figW * 0.34;
    const spaceLeft = activeAnchor.cx - figGap - padX;
    const spaceRight = rightSafeEdge - (activeAnchor.cx + figGap);

    const side: "left" | "right" =
      spaceLeft >= 320 || spaceLeft >= spaceRight ? "left" : "right";
    const chosenSpace = side === "left" ? spaceLeft : spaceRight;

    const width = open
      ? Math.round(Math.max(220, Math.min(404, maxAvailWidth, Math.max(220, chosenSpace))))
      : Math.round(Math.max(210, Math.min(272, maxAvailWidth)));

    let left =
      side === "left"
        ? Math.round(activeAnchor.cx - figGap - width)
        : Math.round(activeAnchor.cx + figGap);
    left = Math.max(padX, Math.min(Math.max(padX, rightSafeEdge - width), left));

    // 수직 배치: 씬 위쪽 공간과 아래쪽 공간을 실측 비교해 더 넉넉한 쪽으로 펼치고, maxHeight를 뷰포트 안에 엄격 제한
    // 기본 우하단일 때는 하단 중앙 트리 검색 독(약 62px)과 겹치지 않도록 축소 티저·확장 말풍선 모두 독 위로 살짝 띄움
    const nearBottom = activeAnchor.bottomY >= viewport.h - 48;
    const clearTreeDock = !customPos && nearBottom && viewport.w < 1560;
    const desiredBottom = clearTreeDock
      ? Math.min(viewport.h - 72, activeAnchor.bottomY - 12)
      : Math.min(viewport.h - bottomSafe, activeAnchor.bottomY - 8);
    const spaceUp = desiredBottom - topSafe;
    const anchorTop = Math.max(topSafe, activeAnchor.bottomY - figH + 8);
    const spaceDown = viewport.h - bottomSafe - anchorTop;

    const vert: "up" | "down" = spaceUp >= 360 || spaceUp >= spaceDown ? "up" : "down";
    const maxHeight =
      vert === "up"
        ? Math.max(220, Math.min(viewport.h - topSafe - bottomSafe, spaceUp))
        : Math.max(220, Math.min(viewport.h - topSafe - bottomSafe, spaceDown));

    const style: React.CSSProperties =
      vert === "up"
        ? {
            left: `${left}px`,
            bottom: `${Math.max(bottomSafe, viewport.h - desiredBottom)}px`,
            width: `${width}px`,
            maxHeight: `${Math.round(maxHeight)}px`,
          }
        : {
            left: `${left}px`,
            top: `${Math.round(anchorTop)}px`,
            width: `${width}px`,
            maxHeight: `${Math.round(maxHeight)}px`,
          };

    return { side, vert, style };
  }, [activeAnchor, customPos, figH, figW, open, rightSafeEdge, viewport.h, viewport.w]);

  const handleFigurePointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return;
    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      origCx: activeAnchor.cx,
      origBottomY: activeAnchor.bottomY,
      moved: false,
    };
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // 합성 이벤트 무시
    }
  };

  const handleFigurePointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    if (!d.moved && Math.hypot(dx, dy) >= 6) {
      d.moved = true;
      setIsDragging(true);
    }
    if (d.moved) {
      const next = clampSinAnchor(
        { cx: d.origCx + dx, bottomY: d.origBottomY + dy },
        figW,
        figH,
      );
      setCustomPos(next);
    }
  };

  const handleFigurePointerEnd = (e: React.PointerEvent<HTMLButtonElement>) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    dragRef.current = null;
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // 무시
    }
    if (d.moved) {
      suppressClickRef.current = true;
      setIsDragging(false);
      const finalPos = clampSinAnchor(
        {
          cx: d.origCx + (e.clientX - d.startX),
          bottomY: d.origBottomY + (e.clientY - d.startY),
        },
        figW,
        figH,
      );
      setCustomPos(finalPos);
      try {
        window.localStorage.setItem(SIN_POS_STORAGE_KEY, JSON.stringify(finalPos));
      } catch {
        // 저장 실패 무시
      }
    }
  };

  const handleResetPosition = () => {
    setCustomPos(null);
    try {
      window.localStorage.removeItem(SIN_POS_STORAGE_KEY);
    } catch {
      // 무시
    }
  };

  // [트리에서 보기] 클릭 시 강조 노드가 말풍선이나 티저에 가리지 않도록 둘 다 깔끔히 닫고 트리에 집중
  const handleLocateOnTree = (ids: number[]) => {
    onFocusTreeNodes(ids);
    setOpen(false);
    setBubbleDismissed(true);
  };

  const isMobile = viewport.w <= 860;

  // 모바일 열린 시트에서 Esc 키로 닫기
  useEffect(() => {
    if (!isMobile || !open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isMobile, open]);

  const anchorStyle = {
    left: `${activeAnchor.cx}px`,
    top: `${activeAnchor.bottomY}px`,
  } as React.CSSProperties;

  return (
    <>
      {/* 모바일(<=860px): 화면 가장자리를 가리지 않는 콤팩트 원형 씬 FAB */}
      {isMobile ? (
        !open && !advisorOpen ? (
          <button
            type="button"
            className={`sin-mobile-fab mood-${displayedMood} ${activeTab === "tree" ? "above-tree-dock" : ""}`}
            onClick={() => setOpen(true)}
            aria-label={t("씬 (Sin) 조언 열기", "Open Sin Advisor")}
            title={t("씬 (Sin)과 대화하기", "Speak with Sin")}
          >
            <img
              src={SIN_SPRITE_BY_MOOD.idle}
              alt="Sin"
              className="sin-mobile-fab-img"
              draggable={false}
            />
            {errorCount > 0 && (
              <span
                className="sin-error-badge"
                title={t(`오류 ${errorCount}건`, `${errorCount} errors`)}
              >
                {errorCount}
              </span>
            )}
          </button>
        ) : null
      ) : (
        /* 데스크톱(>860px): 기존 사각형 프레임 없는 드래그 가능한 씬 본체 */
        <div
          className={`sin-companion-anchor ${open ? "is-open" : ""} ${isDragging ? "is-dragging" : ""}`}
          style={anchorStyle}
        >
          <button
            type="button"
            className={`sin-figure-btn ${open ? "is-expanded" : ""} ${isDragging ? "is-dragging" : ""} mood-${displayedMood}`}
            onPointerDown={handleFigurePointerDown}
            onPointerMove={handleFigurePointerMove}
            onPointerUp={handleFigurePointerEnd}
            onPointerCancel={handleFigurePointerEnd}
            onClick={() => {
              if (suppressClickRef.current) {
                suppressClickRef.current = false;
                return;
              }
              setOpen((v) => !v);
            }}
            title={
              open
                ? t("클릭: 말풍선 접기 · 드래그: 씬 이동", "Click: close dialogue · Drag: move Sin")
                : t("클릭: 씬과 대화 · 드래그: 씬 이동", "Click: speak with Sin · Drag: move Sin")
            }
          >
            <span className="sin-figure-aura" aria-hidden="true" />
            <img
              src={SIN_SPRITE_BY_MOOD[displayedMood]}
              alt="Sin"
              className={`sin-figure-sprite mood-${displayedMood}`}
              draggable={false}
            />
            {!open && (
              <span className="sin-figure-caption">
                <Sparkles size={10} />
                <span>{t("씬 (Sin)", "Sin")}</span>
              </span>
            )}
            {errorCount > 0 && !open && (
              <span
                className="sin-error-badge"
                title={t(`오류 ${errorCount}건`, `${errorCount} errors`)}
              >
                {errorCount}
              </span>
            )}
          </button>
        </div>
      )}

      {/* 모바일 대화창 열림 시 바깥 탭 닫기용 백드롭 */}
      {isMobile && open && (
        <div
          className="sin-mobile-backdrop"
          onClick={() => setOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* 유기적 말풍선 대화 컬럼 — 데스크톱은 뷰포트 클램프, 모바일은 풀폭 바텀 시트 */}
      {(open || (!isMobile && !bubbleDismissed)) && (
        <div
          className={`sin-speech-viewport ${isMobile ? "is-mobile-sheet" : `side-${speechBox.side} vert-${speechBox.vert}`} ${isDragging ? "is-dragging" : ""}`}
          style={isMobile ? undefined : speechBox.style}
        >
          {/* 데스크톱 축소 상태: 인사 말풍선 */}
          {!isMobile && !open && !bubbleDismissed && (
            <div
              className={`sin-bubble sin-bubble-teaser side-${speechBox.side} mood-${displayedMood}`}
            >
              <button
                type="button"
                className="sin-teaser-open-btn"
                onClick={() => setOpen(true)}
              >
                <span className="sin-bubble-speaker">{t("씬 (Sin)", "Sin")}</span>
                <span className="sin-bubble-teaser-text">{dockHint}</span>
              </button>
              <button
                type="button"
                className="sin-mini-icon-btn sin-teaser-close-btn"
                aria-label={t("말풍선 닫기", "Dismiss bubble")}
                onClick={() => setBubbleDismissed(true)}
              >
                <X size={11} />
              </button>
            </div>
          )}

          {/* 확장 상태: 상단 컨트롤 + 스크롤 말풍선 스트림 + 하단 플로팅 프롬프트 캡슐 */}
          {open && (
            <div
              className="sin-dialogue-stage"
              role="region"
              aria-label={t("씬 말풍선 대화", "Sin Dialogue")}
            >
              {/* 상단 미니 컨트롤 — 모바일은 씬 초상화 헤더 통합 */}
              <div className="sin-floating-controls">
                {isMobile && (
                  <div className="sin-mobile-sheet-brand">
                    <img
                      src={SIN_SPRITE_BY_MOOD[displayedMood]}
                      alt="Sin"
                      className="sin-mobile-sheet-avatar"
                    />
                    <div className="sin-mobile-sheet-title">
                      <strong>{t("씬 (Sin)", "Sin")}</strong>
                      <span>{t("PoB 실측 조언", "PoB Advisor")}</span>
                    </div>
                  </div>
                )}
                <div className="sin-floating-controls-btns">
                  {messages.length > 2 && (
                    <button
                      type="button"
                      className={`sin-float-pill ${showHistory ? "active" : ""}`}
                      onClick={() => setShowHistory((v) => !v)}
                    >
                      <History size={11} />
                      <span>
                        {showHistory
                          ? t("최근만", "Latest")
                          : t(`이전 +${hiddenCount}`, `History +${hiddenCount}`)}
                      </span>
                    </button>
                  )}
                  {!isMobile && customPos && (
                    <button
                      type="button"
                      className="sin-float-pill"
                      title={t("씬을 우측 하단 기본 위치로 되돌리기", "Reset Sin to default corner")}
                      onClick={handleResetPosition}
                    >
                      <Move size={11} />
                      <span>{t("위치 초기화", "Reset Pos")}</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className="sin-float-pill"
                    title={t("대화 초기화", "Reset conversation")}
                    onClick={() => {
                      setMessages([buildWelcomeMessage()]);
                      setMood(errorCount > 0 ? "warning" : "idle");
                      setShowHistory(false);
                      onUpdateSinOverlay?.(null);
                    }}
                  >
                    <RotateCcw size={11} />
                    <span>{t("초기화", "Reset")}</span>
                  </button>
                  <button
                    type="button"
                    className="sin-float-pill"
                    title={t("말풍선 접기", "Close dialogue")}
                    onClick={() => setOpen(false)}
                  >
                    <X size={11} />
                    <span>{t("접기", "Close")}</span>
                  </button>
                </div>
              </div>

              {/* 말풍선 스레드 — 남은 높이에 맞춰 자동 스크롤 */}
              <div className="sin-bubble-stream" ref={threadRef}>
                {visibleMessages.map((msg, idx) => {
                  const isLastVisible = idx === visibleMessages.length - 1;
                  const isLatestSin = msg.role === "sin" && isLastVisible && !asking;
                  // 해당 응답이 생성된 이후 빌드가 어떤 경로로든 수정되었으면 과거 적용 카드는 재질문 필요 처리
                  const isMsgStale =
                    msg.measuredRev !== undefined && msg.measuredRev !== buildRev;

                  if (msg.role === "user") {
                    return (
                      <div key={msg.id} className="sin-bubble-row is-user">
                        <div className="sin-user-bubble">{msg.text}</div>
                      </div>
                    );
                  }

                  return (
                    <div
                      key={msg.id}
                      className={`sin-bubble-row is-sin ${isLastVisible && !asking ? "has-tail" : ""}`}
                    >
                      <div
                        className={`sin-bubble sin-reply-bubble mood-${msg.mood ?? "idle"} ${msg.error ? "is-error" : ""}`}
                      >
                        <div className="sin-bubble-head">
                          <span className="sin-bubble-speaker">{t("씬 (Sin)", "Sin")}</span>
                          <span className="sin-bubble-meta">
                            {isMsgStale
                              ? t("이전 빌드 기준", "Previous state")
                              : `${state.game === "poe2" ? "PoE 2" : "PoE 1"} · ${t("PoB 실측", "PoB")}`}
                          </span>
                        </div>

                        <div className="sin-bubble-body">
                          {msg.text
                            .replace(/\r\n/g, "\n")
                            .split("\n")
                            .map((line, lIdx) => (
                              <React.Fragment key={lIdx}>
                                {lIdx > 0 && <br />}
                                <PoeKeywordText
                                  game={state.game}
                                  text={line}
                                  useKo={isKo}
                                  parseBrackets={msg.intent === "mechanic"}
                                />
                              </React.Fragment>
                            ))}
                        </div>

                        {/* 말풍선 내부 실측 추천 카드 */}
                        {msg.recommendations && msg.recommendations.length > 0 && (
                          <div className="sin-rec-list">
                            {msg.recommendations.map((rec, rIdx) => {
                              const key = recKey(msg.id, rIdx, rec);
                              const isApplied = Boolean(appliedKeys[key]);
                              const isApplying = applyingKey === key;
                              const { primary, secondary } = renderRecTitle(rec);
                              const dpsStr = fmtDelta(rec.dpsDeltaPct);
                              const ehpStr = fmtDelta(rec.ehpDeltaPct);
                              const highlightIds = resolveHighlightIds(rec);
                              const removeTr = rec.removeGem
                                ? translateGem(state.game, rec.removeGem).text
                                : null;

                              // 포인트당 효율(1pt/2pt/3pt) 비교를 돕기 위해 다중 포인트 노드에 1pt당 DPS 힌트 표시
                              const perPtHint =
                                rec.kind === "node" &&
                                typeof rec.points === "number" &&
                                rec.points > 1 &&
                                typeof rec.dpsDeltaPct === "number" &&
                                rec.dpsDeltaPct > 0.1
                                  ? t(
                                      `1pt당 +${(rec.dpsDeltaPct / rec.points).toFixed(1)}%`,
                                      `+${(rec.dpsDeltaPct / rec.points).toFixed(1)}%/pt`,
                                    )
                                  : null;

                              return (
                                <article
                                  key={key}
                                  className={`sin-rec-card kind-${rec.kind} ${rec.severity ? `sev-${rec.severity}` : ""} ${isApplied ? "is-applied" : ""} ${!isApplied && isMsgStale ? "is-stale" : ""}`}
                                >
                                  <div className="sin-rec-top">
                                    <div className="sin-rec-icon-box">
                                      {rec.iconUrl ? (
                                        <img
                                          src={rec.iconUrl}
                                          alt=""
                                          className="sin-rec-gem-icon"
                                          loading="lazy"
                                        />
                                      ) : rec.kind === "node" ? (
                                        <GitBranch size={14} />
                                      ) : rec.kind === "support" ? (
                                        <Gem size={14} />
                                      ) : rec.kind === "anoint" ? (
                                        <Sparkles size={14} />
                                      ) : rec.kind === "character" ? (
                                        <Crown size={14} />
                                      ) : rec.kind === "mechanic" ? (
                                        <BookOpen size={14} />
                                      ) : rec.severity === "error" ? (
                                        <ShieldAlert size={14} />
                                      ) : (
                                        <AlertTriangle size={14} />
                                      )}
                                    </div>

                                    <div className="sin-rec-info">
                                      <div className="sin-rec-title-line">
                                        <span className={`sin-rec-kind-pill kind-${rec.kind}`}>
                                          {kindLabel(rec.kind)}
                                        </span>
                                        <strong className="sin-rec-title">{primary}</strong>
                                        {secondary && (
                                          <span className="sin-rec-title-en">{secondary}</span>
                                        )}
                                        {isKo &&
                                          rec.kind === "mechanic" &&
                                          rec.definitionLang === "en" && (
                                            <span className="poe-kw-en-badge">EN 원문</span>
                                          )}
                                        {typeof rec.points === "number" && rec.points > 0 && (
                                          <span className="sin-rec-pts">{rec.points} pt</span>
                                        )}
                                      </div>

                                      {removeTr && (
                                        <div className="sin-rec-swap">
                                          <span>{t("교체", "Swap")}:</span>
                                          <span className="sin-rec-swap-old">{removeTr}</span>
                                          <ArrowRight size={11} />
                                          <span className="sin-rec-swap-new">{primary}</span>
                                        </div>
                                      )}

                                      {rec.kind === "mechanic" && rec.subtitle ? (
                                        <div className="sin-mech-def">
                                          {rec.subtitle
                                            .replace(/\r\n/g, "\n")
                                            .split(/\n{2,}/)
                                            .map((para) => para.trim())
                                            .filter(Boolean)
                                            .map((para, pIdx) => (
                                              <p key={pIdx} className="sin-mech-para">
                                                {para.split("\n").map((line, lIdx) => (
                                                  <React.Fragment key={lIdx}>
                                                    {lIdx > 0 && <br />}
                                                    <PoeKeywordText
                                                      game={state.game}
                                                      text={line}
                                                      useKo={isKo && rec.definitionLang !== "en"}
                                                      parseBrackets
                                                      excludeKeywordId={rec.keywordId}
                                                    />
                                                  </React.Fragment>
                                                ))}
                                              </p>
                                            ))}
                                        </div>
                                      ) : (rec.subtitle || perPtHint) ? (
                                        <div className="sin-rec-sub">
                                          {rec.subtitle}
                                          {rec.subtitle && perPtHint ? " · " : ""}
                                          {perPtHint}
                                        </div>
                                      ) : null}

                                      {rec.buildContext && (
                                        <div className="sin-mech-build-ctx">
                                          {rec.buildContext}
                                        </div>
                                      )}

                                      {rec.relatedKeywords && rec.relatedKeywords.length > 0 && (
                                        <div className="sin-mech-related-row">
                                          <span className="sin-mech-related-label">
                                            {t("연관:", "Related:")}
                                          </span>
                                          {rec.relatedKeywords.slice(0, 5).map((rel) => (
                                            <button
                                              key={rel.id}
                                              type="button"
                                              className="sin-mech-related-pill"
                                              disabled={asking}
                                              onClick={() =>
                                                void handleAsk(
                                                  isKo
                                                    ? `${rel.id} 메커니즘 설명해줘`
                                                    : `Explain ${rel.id}`,
                                                )
                                              }
                                            >
                                              {rel.label}
                                            </button>
                                          ))}
                                        </div>
                                      )}
                                    </div>
                                  </div>

                                  <div className="sin-rec-foot">
                                    <div className="sin-rec-deltas">
                                      {dpsStr && (
                                        <span
                                          className={`sin-delta-pill ${(rec.dpsDeltaPct ?? 0) >= 0 ? "is-pos" : "is-neg"}`}
                                        >
                                          DPS {dpsStr}
                                        </span>
                                      )}
                                      {ehpStr && (
                                        <span
                                          className={`sin-delta-pill is-ehp ${(rec.ehpDeltaPct ?? 0) >= 0 ? "is-pos" : "is-neg"}`}
                                        >
                                          {t("EHP(유효체력)", "EHP")} {ehpStr}
                                        </span>
                                      )}
                                    </div>

                                    <div className="sin-rec-actions">
                                      {rec.kind === "mechanic" &&
                                        state.game === "poe2" &&
                                        rec.keywordId && (
                                          <button
                                            type="button"
                                            className="sin-act-btn is-secondary"
                                            data-kw-trigger="1"
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              openKeyword(rec.keywordId!, e.currentTarget, {
                                                forceEn: !isKo,
                                                depth: -1,
                                              });
                                            }}
                                          >
                                            <BookOpen size={11} />
                                            <span>{t("공식 팝업", "Glossary")}</span>
                                          </button>
                                        )}
                                      {highlightIds.length > 0 && (
                                        <button
                                          type="button"
                                          className="sin-act-btn is-secondary"
                                          onClick={() => handleLocateOnTree(highlightIds)}
                                        >
                                          <Compass size={11} />
                                          <span>{t("트리에서 보기", "Locate")}</span>
                                        </button>
                                      )}
                                      {rec.applyPayload?.type === "open_tab" && (
                                        <button
                                          type="button"
                                          className="sin-act-btn is-secondary"
                                          onClick={() => void handleApply(key, rec.applyPayload!)}
                                        >
                                          <ExternalLink size={11} />
                                          <span>{getApplyLabel(rec.applyPayload)}</span>
                                        </button>
                                      )}
                                      {rec.canApply &&
                                        rec.applyPayload &&
                                        rec.applyPayload.type !== "open_tab" && (
                                          <button
                                            type="button"
                                            className={`sin-act-btn ${isApplied ? "is-done" : "is-primary"}`}
                                            disabled={
                                              isApplying || busy || isApplied || isMsgStale
                                            }
                                            title={
                                              !isApplied && isMsgStale
                                                ? t(
                                                    "이 추천 이후 빌드가 변경되었습니다. 새로 질문해 최신 실측 결과를 확인하세요.",
                                                    "Build changed since this reply. Ask again for refreshed measurements.",
                                                  )
                                                : undefined
                                            }
                                            onClick={() =>
                                              void handleApply(key, rec.applyPayload!)
                                            }
                                          >
                                            {isApplying ? (
                                              <Loader2 size={11} className="spin" />
                                            ) : isApplied ? (
                                              <Check size={11} />
                                            ) : (
                                              <Sparkles size={11} />
                                            )}
                                            <span>
                                              {isApplied
                                                ? rec.autoApply
                                                  ? t("자동 적용됨", "Auto-applied")
                                                  : t("적용됨", "Applied")
                                                : isMsgStale
                                                  ? t("재질문 필요", "Re-ask")
                                                  : getApplyLabel(rec.applyPayload)}
                                            </span>
                                          </button>
                                        )}
                                    </div>
                                  </div>
                                </article>
                              );
                            })}
                          </div>
                        )}
                      </div>

                      {/* 최신 말풍선 아래 가볍게 뜨는 후속 질문 칩 */}
                      {isLatestSin && msg.followups && msg.followups.length > 0 && (
                        <div className="sin-followups">
                          {msg.followups.map((q) => (
                            <button
                              key={q}
                              type="button"
                              className="sin-chip"
                              onClick={() => void handleAsk(q)}
                            >
                              {q}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}

                {asking && (
                  <div className="sin-bubble-row is-sin has-tail">
                    <div className="sin-bubble sin-reply-bubble sin-thinking-bubble mood-thinking">
                      <Loader2 size={13} className="spin" />
                      <span>
                        {t("씬이 영혼의 저울로 실측하는 중...", "Sin is measuring in PoB...")}
                      </span>
                    </div>
                  </div>
                )}
              </div>

              {/* 하단 성향 마이크로 칩 + 둥근 프롬프트 입력 캡슐 (flex-shrink: 0으로 항상 가시) */}
              <div className="sin-composer-float">
                <div
                  className="sin-focus-pills"
                  role="group"
                  aria-label={t("조언 성향", "Advice Focus")}
                >
                  {(
                    [
                      ["auto", t("자동", "Auto")],
                      ["dps", t("화력", "DPS")],
                      ["ehp", t("생존", "EHP")],
                      ["sustain", t("유지력", "Sustain")],
                    ] as Array<[SinFocus, string]>
                  ).map(([val, label]) => (
                    <button
                      key={val}
                      type="button"
                      className={`sin-focus-pill ${focus === val ? "active" : ""}`}
                      onClick={() => setFocus(val)}
                      disabled={asking}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <form
                  className="sin-prompt-capsule"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void handleAsk(input);
                  }}
                >
                  <input
                    ref={inputRef}
                    type="text"
                    className="sin-capsule-input"
                    value={input}
                    disabled={asking}
                    placeholder={t(
                      "씬에게 말 걸기... (예: 포위가 뭐야? / 보조 젬 추천 / 빌드 진단)",
                      "Speak to Sin... (e.g. What is Surrounded? / recommend supports)",
                    )}
                    onChange={(e) => setInput(e.target.value)}
                  />
                  <button
                    type="submit"
                    className="sin-capsule-send"
                    disabled={asking || !input.trim()}
                    title={t("씬에게 말 걸기", "Send to Sin")}
                  >
                    {asking ? <Loader2 size={14} className="spin" /> : <Send size={14} />}
                  </button>
                </form>
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
};
