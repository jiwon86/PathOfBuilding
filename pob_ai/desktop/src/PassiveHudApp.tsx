// Tauri 2 패시브 가이드 투명 클릭-스루 HUD 창 (PoE 1 · PoE 2 공용)
// 화면 캡처·메모리 읽기·입력 주입 없이 선택된 빌드의 패시브 경로와 핵심 노드를 반투명 창에 표시한다.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import {
  Check,
  CheckCircle2,
  Circle,
  Compass,
  Copy,
  GitBranch,
  ListChecks,
  Loader2,
  Lock,
  Maximize2,
  RefreshCw,
  RotateCcw,
  Search,
  Unlock,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { DEFAULT_PASSIVE_HUD_HOTKEY, DEFAULT_PRICE_HOTKEY, type OverlayLang } from "./overlayHotkeys";
import type {
  PassiveGuideNode,
  PassiveGuidePayload,
  PassiveHudRuntimeState,
} from "./passiveHudTypes";

type HudTab = "map" | "list";
type ListFilter = "milestones" | "remaining" | "all";
type WeaponFilter = "all" | 0 | 1 | 2 | 3;
type TreeGroupFilter = "main" | "ascendancy" | "all";

interface HudConnectionSnapshot {
  paired?: boolean;
  hotkey?: string;
  passiveHudHotkey?: string;
  passiveHudVisible?: boolean;
  passiveHudClickThrough?: boolean;
  settings?: {
    lang?: OverlayLang;
    passiveHudOpacity?: number;
  };
  activeBuild?: {
    sessionId: string;
    name: string;
    game: "poe1" | "poe2";
  } | null;
}

const DONE_STORAGE_PREFIX = "pob_passive_hud_done_v1:";

function loadDoneSet(storageKey: string): Set<number> {
  try {
    const raw = window.localStorage.getItem(storageKey);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.filter((v): v is number => typeof v === "number"));
  } catch {
    return new Set();
  }
}

function saveDoneSet(storageKey: string, ids: Set<number>): void {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(Array.from(ids)));
  } catch {
    // 저장 공간 제한 시 무시
  }
}

function weaponSetColor(ws: number): string {
  switch (ws) {
    case 1:
      return "#f87171";
    case 2:
      return "#4ade80";
    case 3:
      return "#38bdf8";
    default:
      return "#d8b268";
  }
}

function attributeChoiceColor(choice: string | null | undefined): string | null {
  if (!choice) return null;
  const lower = choice.toLowerCase();
  if (lower.includes("str") || choice.includes("힘") || choice.includes("筋力")) return "#f87171";
  if (lower.includes("dex") || choice.includes("민첩") || choice.includes("器用")) return "#4ade80";
  if (lower.includes("int") || choice.includes("지능") || choice.includes("知性")) return "#60a5fa";
  return null;
}

function isScopeUpgradeMessage(raw: string): boolean {
  const lower = raw.toLowerCase();
  return (
    lower.includes("passive_consent_required") ||
    lower.includes("scope") ||
    lower.includes("403") ||
    lower.includes("권한") ||
    lower.includes("permission") ||
    lower.includes("re-pair") ||
    lower.includes("consent")
  );
}

export const PassiveHudApp: React.FC = () => {
  const [lang, setLang] = useState<OverlayLang>("ko");
  const [overlayHotkey, setOverlayHotkey] = useState<string>(DEFAULT_PRICE_HOTKEY);
  const [hotkey, setHotkey] = useState<string>(DEFAULT_PASSIVE_HUD_HOTKEY);
  const [clickThrough, setClickThrough] = useState<boolean>(false);
  const [lockToastVisible, setLockToastVisible] = useState<boolean>(false);
  const [opacity, setOpacity] = useState<number>(86);
  const [paired, setPaired] = useState<boolean>(false);
  const [guide, setGuide] = useState<PassiveGuidePayload | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<HudTab>("map");
  const [listFilter, setListFilter] = useState<ListFilter>("milestones");
  const [weaponFilter, setWeaponFilter] = useState<WeaponFilter>("all");
  const [treeGroup, setTreeGroup] = useState<TreeGroupFilter>("main");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [doneIds, setDoneIds] = useState<Set<number>>(new Set());
  const [hoveredNode, setHoveredNode] = useState<PassiveGuideNode | null>(null);
  const [copiedId, setCopiedId] = useState<number | null>(null);

  // 미니 트리 SVG 팬·줌 상태 (정규화 0..1000 뷰박스 기준)
  const [zoom, setZoom] = useState<number>(1);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const dragRef = useRef<{
    active: boolean;
    startX: number;
    startY: number;
    baseX: number;
    baseY: number;
    moved: boolean;
  }>({ active: false, startX: 0, startY: 0, baseX: 0, baseY: 0, moved: false });
  const svgRef = useRef<SVGSVGElement | null>(null);
  const langRef = useRef<OverlayLang>(lang);
  langRef.current = lang;
  const wasVisibleRef = useRef<boolean>(false);
  const prevClickThroughRef = useRef<boolean>(false);
  const lockToastTimerRef = useRef<number | null>(null);
  const requestGenRef = useRef<number>(0);

  const t = useCallback(
    (ko: string, en: string, ja: string) =>
      lang === "ko" ? ko : lang === "ja" ? ja : en,
    [lang],
  );

  const storageKey = useMemo(() => {
    if (!guide) return null;
    return `${DONE_STORAGE_PREFIX}${guide.buildHandle}:${guide.treeVersion}`;
  }, [guide]);

  useEffect(() => {
    if (!storageKey) {
      setDoneIds(new Set());
      return;
    }
    setDoneIds(loadDoneSet(storageKey));
  }, [storageKey]);

  const fetchGuide = useCallback(async (targetLang?: OverlayLang) => {
    const gen = ++requestGenRef.current;
    setLoading(true);
    setError(null);
    try {
      const resolvedLang = targetLang ?? langRef.current;
      const data = await invoke<PassiveGuidePayload>("overlay_get_passive_guide", {
        lang: resolvedLang,
      });
      if (gen !== requestGenRef.current) return;
      setGuide(data);
      setWeaponFilter("all");
      setTreeGroup("main");
    } catch (err) {
      if (gen !== requestGenRef.current) return;
      setGuide(null);
      setError(String(err));
    } finally {
      if (gen === requestGenRef.current) {
        setLoading(false);
      }
    }
  }, []);

  const syncStateAndGuide = useCallback(async () => {
    const gen = ++requestGenRef.current;
    try {
      const st = await invoke<HudConnectionSnapshot>("overlay_get_state");
      if (gen !== requestGenRef.current) return;
      const nextLang: OverlayLang =
        st.settings?.lang === "en" || st.settings?.lang === "ja" ? st.settings.lang : "ko";
      setLang(nextLang);
      langRef.current = nextLang;
      if (st.hotkey) setOverlayHotkey(st.hotkey);
      if (st.passiveHudHotkey) setHotkey(st.passiveHudHotkey);
      if (typeof st.passiveHudVisible === "boolean") {
        wasVisibleRef.current = st.passiveHudVisible;
      }
      if (typeof st.passiveHudClickThrough === "boolean") {
        setClickThrough(st.passiveHudClickThrough);
      }
      if (typeof st.settings?.passiveHudOpacity === "number") {
        setOpacity(Math.max(40, Math.min(100, st.settings.passiveHudOpacity)));
      }
      const isPaired = Boolean(st.paired);
      setPaired(isPaired);
      if (isPaired && st.activeBuild) {
        await fetchGuide(nextLang);
      } else {
        setGuide(null);
        setError(null);
        setLoading(false);
      }
    } catch (err) {
      if (gen !== requestGenRef.current) return;
      setError(String(err));
      setLoading(false);
    }
  }, [fetchGuide]);

  useEffect(() => {
    void syncStateAndGuide();
  }, [syncStateAndGuide]);

  useEffect(() => {
    let active = true;
    const unlisteners: Array<() => void> = [];
    void (async () => {
      const u1 = await listen<PassiveHudRuntimeState>("passive-hud-state", (event) => {
        if (!active) return;
        const p = event.payload;
        const prevVisible = wasVisibleRef.current;
        if (typeof p.visible === "boolean") {
          wasVisibleRef.current = p.visible;
        }
        if (typeof p.clickThrough === "boolean") setClickThrough(p.clickThrough);
        if (typeof p.opacity === "number") {
          setOpacity(Math.max(40, Math.min(100, p.opacity)));
        }
        if (typeof p.hotkey === "string" && p.hotkey.trim()) {
          setHotkey(p.hotkey);
        }
        // 숨김 → 표시 전환 시에만 최신 빌드 패시브를 다시 조회한다(투명도·잠금 변경 시 중복 요청 방지).
        if (!prevVisible && p.visible) {
          void syncStateAndGuide();
        }
      });
      const u2 = await listen<{ lang?: OverlayLang }>("overlay-build-switched", (event) => {
        if (!active) return;
        const nextLang = event.payload?.lang;
        if (nextLang === "ko" || nextLang === "en" || nextLang === "ja") {
          setLang(nextLang);
          langRef.current = nextLang;
        }
        void syncStateAndGuide();
      });
      if (!active) {
        u1();
        u2();
        return;
      }
      unlisteners.push(u1, u2);
    })();
    return () => {
      active = false;
      for (const fn of unlisteners) fn();
    };
  }, [syncStateAndGuide]);

  const toggleNodeDone = useCallback(
    (nodeId: number) => {
      if (!storageKey) return;
      setDoneIds((prev) => {
        const next = new Set(prev);
        if (next.has(nodeId)) next.delete(nodeId);
        else next.add(nodeId);
        saveDoneSet(storageKey, next);
        return next;
      });
    },
    [storageKey],
  );

  const resetDone = useCallback(() => {
    if (!storageKey) return;
    const empty = new Set<number>();
    setDoneIds(empty);
    saveDoneSet(storageKey, empty);
  }, [storageKey]);

  const handleToggleClickThrough = useCallback(async () => {
    try {
      const next = !clickThrough;
      await invoke("overlay_set_passive_hud_click_through", { enabled: next });
      setClickThrough(next);
    } catch (err) {
      setError(String(err));
    }
  }, [clickThrough]);

  // 클릭 투과 모드 진입(false -> true) 시 해제 단축키·복귀 경로 토스트를 6초간 표시하고, 해제 시 즉시 닫는다.
  useEffect(() => {
    const prev = prevClickThroughRef.current;
    prevClickThroughRef.current = clickThrough;
    if (lockToastTimerRef.current !== null) {
      window.clearTimeout(lockToastTimerRef.current);
      lockToastTimerRef.current = null;
    }
    if (!clickThrough) {
      setLockToastVisible(false);
      return;
    }
    if (!prev && clickThrough) {
      setLockToastVisible(true);
      lockToastTimerRef.current = window.setTimeout(() => {
        setLockToastVisible(false);
        lockToastTimerRef.current = null;
      }, 6000);
    }
  }, [clickThrough]);

  useEffect(() => {
    return () => {
      if (lockToastTimerRef.current !== null) {
        window.clearTimeout(lockToastTimerRef.current);
      }
    };
  }, []);

  const handleOpacityCommit = useCallback(async (val: number) => {
    const clamped = Math.max(40, Math.min(100, Math.round(val)));
    setOpacity(clamped);
    try {
      await invoke("overlay_update_settings", {
        patch: { passiveHudOpacity: clamped },
      });
    } catch {
      // 설정 저장 실패 시 화면 투명도는 유지
    }
  }, []);

  const handleHide = useCallback(async () => {
    try {
      await invoke("overlay_hide_passive_hud");
    } catch {
      // 무시
    }
  }, []);

  const handleCopyNodeName = useCallback(async (node: PassiveGuideNode) => {
    const text = node.name || node.nameEn || "";
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(node.id);
      window.setTimeout(() => {
        setCopiedId((cur) => (cur === node.id ? null : cur));
      }, 1400);
    } catch {
      // 클립보드 권한 불가 시 무시
    }
  }, []);

  const handleStartDragWindow = useCallback((e: React.MouseEvent) => {
    if (e.button !== 0 || clickThrough) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, input, select, [data-no-drag='true']")) return;
    void getCurrentWindow().startDragging();
  }, [clickThrough]);

  // 노드 맵·인접 리스트·프런티어(다음으로 찍을 인접 미완료 노드) 계산
  const graphModel = useMemo(() => {
    if (!guide) {
      return {
        nodeMap: new Map<number, PassiveGuideNode>(),
        visibleNodes: [] as PassiveGuideNode[],
        visibleEdges: [] as Array<[PassiveGuideNode, PassiveGuideNode, number]>,
        frontierIds: new Set<number>(),
        transform: { scale: 1, offsetX: 0, offsetY: 0 },
        milestoneCount: 0,
        doneCount: 0,
        nonStartCount: 0,
        hasAscendancyGroup: false,
        ascendancyCount: 0,
      };
    }
    const nodeMap = new Map<number, PassiveGuideNode>();
    const adj = new Map<number, number[]>();
    for (const n of guide.nodes) {
      nodeMap.set(n.id, n);
      adj.set(n.id, []);
    }
    for (const [a, b] of guide.edges) {
      adj.get(a)?.push(b);
      adj.get(b)?.push(a);
    }

    // 시작 노드 또는 이미 체크한 노드와 바로 연결된 미완료 노드를 강조한다.
    const frontierIds = new Set<number>();
    for (const n of guide.nodes) {
      if (n.isStart || doneIds.has(n.id)) {
        for (const nb of adj.get(n.id) ?? []) {
          const nbNode = nodeMap.get(nb);
          if (nbNode && !nbNode.isStart && !doneIds.has(nb)) {
            frontierIds.add(nb);
          }
        }
      }
    }

    const ascendancyNodes = guide.nodes.filter((n) => Boolean(n.ascendancy));
    const hasAscendancyGroup = ascendancyNodes.length > 0;
    const effectiveGroup: TreeGroupFilter = hasAscendancyGroup ? treeGroup : "all";

    const visibleNodes = guide.nodes.filter((n) => {
      if (effectiveGroup === "main" && n.ascendancy) return false;
      if (effectiveGroup === "ascendancy" && !n.ascendancy) return false;
      if (weaponFilter === "all") return true;
      if (n.isStart || n.type === "AscendClassStart") return true;
      return n.weaponSet === weaponFilter;
    });
    const visibleIdSet = new Set(visibleNodes.map((n) => n.id));
    const visibleEdges: Array<[PassiveGuideNode, PassiveGuideNode, number]> = [];
    for (const [a, b] of guide.edges) {
      if (!visibleIdSet.has(a) || !visibleIdSet.has(b)) continue;
      const na = nodeMap.get(a);
      const nb = nodeMap.get(b);
      if (!na || !nb) continue;
      const edgeWs = na.weaponSet || nb.weaponSet || 0;
      visibleEdges.push([na, nb, edgeWs]);
    }

    // 현재 표시 그룹(일반 트리 / 전직 별도 그룹)에 맞춰 뷰박스를 자동 프레이밍한다.
    let minX = guide.bounds.minX;
    let maxX = guide.bounds.maxX;
    let minY = guide.bounds.minY;
    let maxY = guide.bounds.maxY;
    if (visibleNodes.length > 0) {
      minX = visibleNodes[0].x;
      maxX = visibleNodes[0].x;
      minY = visibleNodes[0].y;
      maxY = visibleNodes[0].y;
      for (const n of visibleNodes) {
        if (n.x < minX) minX = n.x;
        if (n.x > maxX) maxX = n.x;
        if (n.y < minY) minY = n.y;
        if (n.y > maxY) maxY = n.y;
      }
    }
    const spanX = Math.max(200, maxX - minX);
    const spanY = Math.max(200, maxY - minY);
    const pad = 76;
    const usable = 1000 - pad * 2;
    const scale = Math.min(usable / spanX, usable / spanY);
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    const offsetX = 500 - cx * scale;
    const offsetY = 500 - cy * scale;

    let milestoneCount = 0;
    let doneCount = 0;
    let nonStartCount = 0;
    for (const n of guide.nodes) {
      if (n.isStart || n.type === "AscendClassStart") continue;
      nonStartCount += 1;
      if (n.isMilestone) milestoneCount += 1;
      if (doneIds.has(n.id)) doneCount += 1;
    }

    return {
      nodeMap,
      visibleNodes,
      visibleEdges,
      frontierIds,
      transform: { scale, offsetX, offsetY },
      milestoneCount,
      doneCount,
      nonStartCount,
      hasAscendancyGroup,
      ascendancyCount: ascendancyNodes.filter((n) => !n.isStart && n.type !== "AscendClassStart").length,
    };
  }, [guide, doneIds, weaponFilter, treeGroup]);

  // 목록 탭 필터링 및 시작점 기준 탐색 순번(order) 정렬
  const filteredList = useMemo(() => {
    if (!guide) return [];
    const q = searchQuery.trim().toLowerCase();
    return guide.nodes
      .filter((n) => !n.isStart && n.type !== "AscendClassStart")
      .filter((n) => {
        if (graphModel.hasAscendancyGroup) {
          if (treeGroup === "main" && n.ascendancy) return false;
          if (treeGroup === "ascendancy" && !n.ascendancy) return false;
        }
        if (weaponFilter !== "all" && n.weaponSet !== weaponFilter) return false;
        if (listFilter === "milestones" && !n.isMilestone) return false;
        if (listFilter === "remaining" && doneIds.has(n.id)) return false;
        if (!q) return true;
        return (
          n.name.toLowerCase().includes(q) ||
          (n.nameEn ?? "").toLowerCase().includes(q) ||
          (n.ascendancy ?? "").toLowerCase().includes(q) ||
          n.stats.some((s) => s.toLowerCase().includes(q))
        );
      })
      .sort((a, b) => a.order - b.order || a.id - b.id);
  }, [guide, graphModel.hasAscendancyGroup, treeGroup, weaponFilter, listFilter, doneIds, searchQuery]);

  const hasWeaponSets = Boolean(
    guide &&
      (guide.weaponSetCounts.set1 > 0 ||
        guide.weaponSetCounts.set2 > 0 ||
        guide.weaponSetCounts.set3 > 0),
  );

  const handleSvgWheel = useCallback((e: React.WheelEvent<SVGSVGElement>) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
    setZoom((prev) => Math.max(0.65, Math.min(4.5, Number((prev * factor).toFixed(3)))));
  }, []);

  const handleSvgMouseDown = useCallback((e: React.MouseEvent<SVGSVGElement>) => {
    if (e.button !== 0 || clickThrough) return;
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      baseX: pan.x,
      baseY: pan.y,
      moved: false,
    };
  }, [clickThrough, pan.x, pan.y]);

  const handleSvgMouseMove = useCallback((e: React.MouseEvent<SVGSVGElement>) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
      dragRef.current.moved = true;
    }
    const svgWidth = svgRef.current?.clientWidth || 360;
    const unitPerPx = 1000 / (svgWidth * zoom);
    setPan({
      x: dragRef.current.baseX + dx * unitPerPx,
      y: dragRef.current.baseY + dy * unitPerPx,
    });
  }, [zoom]);

  const handleSvgMouseUp = useCallback(() => {
    dragRef.current.active = false;
  }, []);

  const resetCamera = useCallback(() => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  }, []);

  const nodeTypeLabel = useCallback(
    (node: PassiveGuideNode): string => {
      if (node.ascendancy) return node.ascendancy;
      switch (node.type) {
        case "Keystone":
          return t("키스톤", "Keystone", "キーストーン");
        case "Notable":
          return t("노터블", "Notable", "ノータブル");
        case "Mastery":
          return t("숙련", "Mastery", "マスタリー");
        case "Socket":
          return t("주얼", "Jewel", "ジュエル");
        default:
          return t("일반", "Small", "小ノード");
      }
    },
    [t],
  );

  const bgAlpha = Math.max(0.36, Math.min(0.96, opacity / 100));
  const shellStyle = {
    "--phud-alpha": String(bgAlpha),
  } as React.CSSProperties;

  return (
    <div
      className={`phud-shell ${clickThrough ? "is-click-through" : ""}`}
      style={shellStyle}
    >
      {/* 드래그 가능한 상단 HUD 타이틀바 */}
      <header className="phud-header" onMouseDown={handleStartDragWindow}>
        <div className="phud-brand">
          <GitBranch size={13} className="phud-brand-icon" />
          <span className="phud-title">
            {guide ? guide.buildName : t("패시브 가이드 HUD", "Passive Guide HUD", "パッシブガイド HUD")}
          </span>
          {guide && (
            <span className="phud-game-pill">{guide.game === "poe2" ? "PoE 2" : "PoE 1"}</span>
          )}
        </div>
        {!clickThrough ? (
          <div className="phud-actions" data-no-drag="true">
            <button
              type="button"
              className="phud-lock-btn"
              onClick={() => void handleToggleClickThrough()}
              title={t(
                `클릭 투과 잠금 — 마우스가 게임으로 통과합니다 (${hotkey} · 트레이 · 오버레이에서 해제)`,
                `Lock click-through — mouse passes through to game (unlock via ${hotkey}, tray, or overlay)`,
                `クリック透過固定 — マウス操作がゲームへ透過します (${hotkey}・トレイ・オーバーレイで解除)`,
              )}
              aria-label={t(
                `클릭 투과 잠금 (${hotkey}로 해제)`,
                `Lock click-through (press ${hotkey} to unlock)`,
                `クリック透過固定 (${hotkey}で解除)`,
              )}
            >
              <Unlock size={11} />
              <span>{t("클릭 투과", "Click-through", "クリック透過")}</span>
            </button>
            <button
              type="button"
              className="phud-icon-btn"
              disabled={loading}
              onClick={() => void syncStateAndGuide()}
              title={t("새로고침", "Refresh", "更新")}
              aria-label={t("새로고침", "Refresh", "更新")}
            >
              <RefreshCw size={12} className={loading ? "spin" : undefined} />
            </button>
            <button
              type="button"
              className="phud-icon-btn"
              onClick={() => void handleHide()}
              title={t("숨기기", "Hide", "非表示")}
              aria-label={t("숨기기", "Hide", "非表示")}
            >
              <X size={13} />
            </button>
          </div>
        ) : (
          <span
            className="phud-lock-pill"
            title={t(
              `클릭 투과 잠금 중 · ${hotkey} 또는 트레이 우클릭 / 오버레이 [HUD 잠금 해제]로 복귀`,
              `Click-through locked · Press ${hotkey}, right-click tray, or click [Unlock HUD] in overlay`,
              `クリック透過固定中 · ${hotkey}・トレイ右クリック・オーバーレイの[HUD ロック解除]で復帰`,
            )}
          >
            <Lock size={10} />
            <span>
              {t(
                `투과 잠금 · ${hotkey} / 트레이·오버레이 해제`,
                `Locked · ${hotkey} / Tray·Overlay`,
                `透過固定 · ${hotkey} / トレイ解除`,
              )}
            </span>
          </span>
        )}
      </header>

      {/* 요약 바 & 탭 전환 (잠금 시 슬림 표시) */}
      {guide && (
        <div className="phud-subbar">
          <div className="phud-meta">
            <span className="phud-class-tag">
              {guide.ascendancyName || guide.className}
            </span>
            <span className="phud-progress">
              {t(
                `체크 ${graphModel.doneCount}/${graphModel.nonStartCount}`,
                `Checked ${graphModel.doneCount}/${graphModel.nonStartCount}`,
                `チェック ${graphModel.doneCount}/${graphModel.nonStartCount}`,
              )}
            </span>
          </div>
          {!clickThrough && (
            <div className="phud-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={tab === "map"}
                className={`phud-tab ${tab === "map" ? "is-active" : ""}`}
                onClick={() => setTab("map")}
              >
                <Compass size={11} />
                {t("미니 트리", "Mini Tree", "ミニツリー")}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === "list"}
                className={`phud-tab ${tab === "list" ? "is-active" : ""}`}
                onClick={() => setTab("list")}
              >
                <ListChecks size={11} />
                {t("노드 목록", "Node List", "ノード一覧")}
              </button>
            </div>
          )}
        </div>
      )}

      {/* 일반 트리 / 전직 별도 그룹 + PoE 2 무기 세트 필터 */}
      {guide && (graphModel.hasAscendancyGroup || hasWeaponSets) && !clickThrough && (
        <div className="phud-ws-bar">
          {graphModel.hasAscendancyGroup && (
            <>
              <button
                type="button"
                className={`phud-ws-chip ${treeGroup === "main" ? "is-active" : ""}`}
                onClick={() => {
                  setTreeGroup("main");
                  resetCamera();
                }}
              >
                {t("일반 트리", "Main Tree", "メインツリー")}
              </button>
              <button
                type="button"
                className={`phud-ws-chip is-asc ${treeGroup === "ascendancy" ? "is-active" : ""}`}
                onClick={() => {
                  setTreeGroup("ascendancy");
                  resetCamera();
                }}
              >
                {guide.ascendancyName || t("전직", "Ascendancy", "アセンダンシー")} ({graphModel.ascendancyCount})
              </button>
            </>
          )}
          {hasWeaponSets && (
            <>
              <button
                type="button"
                className={`phud-ws-chip ${weaponFilter === "all" ? "is-active" : ""}`}
                onClick={() => setWeaponFilter("all")}
              >
                {t("전체", "All", "すべて")}
              </button>
              <button
                type="button"
                className={`phud-ws-chip ${weaponFilter === 0 ? "is-active" : ""}`}
                onClick={() => setWeaponFilter(0)}
              >
                {t("공용", "Main", "共通")} ({guide.weaponSetCounts.main})
              </button>
              {guide.weaponSetCounts.set1 > 0 && (
                <button
                  type="button"
                  className={`phud-ws-chip is-ws1 ${weaponFilter === 1 ? "is-active" : ""}`}
                  onClick={() => setWeaponFilter(1)}
                >
                  I ({guide.weaponSetCounts.set1})
                </button>
              )}
              {guide.weaponSetCounts.set2 > 0 && (
                <button
                  type="button"
                  className={`phud-ws-chip is-ws2 ${weaponFilter === 2 ? "is-active" : ""}`}
                  onClick={() => setWeaponFilter(2)}
                >
                  II ({guide.weaponSetCounts.set2})
                </button>
              )}
              {guide.weaponSetCounts.set3 > 0 && (
                <button
                  type="button"
                  className={`phud-ws-chip is-ws3 ${weaponFilter === 3 ? "is-active" : ""}`}
                  onClick={() => setWeaponFilter(3)}
                >
                  III ({guide.weaponSetCounts.set3})
                </button>
              )}
            </>
          )}
        </div>
      )}

      {/* 본문 영역 */}
      <main className="phud-main">
        {clickThrough && lockToastVisible && (
          <div className="phud-lock-toast" role="status" aria-live="polite">
            <div className="phud-lock-toast-head">
              <Lock size={12} />
              <strong>
                {t(
                  "클릭 투과 잠금됨 — 마우스가 게임으로 통과합니다",
                  "Click-through locked — mouse passes through",
                  "クリック透過が有効になりました",
                )}
              </strong>
            </div>
            <div className="phud-lock-toast-desc">
              {t(
                `해제 방법: ${hotkey} · 트레이 우클릭(패시브 HUD 클릭 통과 해제) · 오버레이 [HUD 잠금 해제]`,
                `To unlock: ${hotkey} · Tray right-click (Unlock passive HUD) · Overlay [Unlock HUD]`,
                `解除方法: ${hotkey} · トレイ右クリック(クリック透過を解除) · オーバーレイ [HUD ロック解除]`,
              )}
            </div>
          </div>
        )}
        {loading && !guide ? (
          <div className="phud-empty">
            <Loader2 size={18} className="spin" />
            <span>{t("패시브 트리 불러오는 중…", "Loading passive guide…", "パッシブガイド読込中…")}</span>
          </div>
        ) : error ? (
          <div className="phud-empty">
            <strong className="phud-empty-title">
              {isScopeUpgradeMessage(error)
                ? t("연결 권한 갱신이 필요합니다", "Connection permission update required", "連携権限の更新が必要です")
                : t("패시브 가이드를 불러오지 못했습니다", "Failed to load passive guide", "パッシブガイドを読み込めませんでした")}
            </strong>
            <p className="phud-empty-desc">
              {isScopeUpgradeMessage(error)
                ? t(
                    "기존 기기 연결에는 패시브 조회 권한이 빠져 있습니다. POB AGENT 오버레이 창에서 다시 로그인해 권한을 갱신해 주세요.",
                    "Your existing device connection needs updated passive-guide permission. Please sign in again from the POB AGENT overlay window.",
                    "既存の端末連携にはパッシブ取得権限がありません。POB AGENT オーバーレイ画面から再ログインしてください。",
                  )
                : error}
            </p>
            {!clickThrough && (
              <button
                type="button"
                className="phud-btn"
                onClick={() => void syncStateAndGuide()}
              >
                <RefreshCw size={11} />
                {t("다시 시도", "Retry", "再試行")}
              </button>
            )}
          </div>
        ) : !paired || !guide ? (
          <div className="phud-empty">
            <strong className="phud-empty-title">
              {!paired
                ? t("로그인이 필요합니다", "Sign in required", "ログインが必要です")
                : t("선택된 빌드가 없습니다", "No build selected", "ビルドが選択されていません")}
            </strong>
            <p className="phud-empty-desc">
              {!paired
                ? t(
                    "POB AGENT 오버레이 창에서 Google 계정으로 로그인하고 빌드를 선택하면 패시브 경로가 여기에 표시됩니다.",
                    "Sign in with Google and choose a build in the POB AGENT overlay to show its passive route here.",
                    "POB AGENT オーバーレイ画面でGoogleログインしてビルドを選ぶと、ここにパッシブ経路が表示されます。",
                  )
                : t(
                    "오버레이 상단 드롭다운에서 따라 찍을 빌드를 선택해 주세요.",
                    "Select a build in the overlay top bar to display its passive tree.",
                    "オーバーレイ上部のドロップダウンからビルドを選択してください。",
                  )}
            </p>
            <div className="phud-empty-hint">
              <div>
                {t(
                  `• 오버레이 다시 열기: ${overlayHotkey} 또는 트레이 우클릭 → [오버레이 열기]`,
                  `• Open overlay: ${overlayHotkey} or tray right-click → [Open overlay]`,
                  `• オーバーレイを開く: ${overlayHotkey} またはトレイ右クリック → [オーバーレイを開く]`,
                )}
              </div>
              <div>
                {t(
                  `• 이 HUD 열기/잠금 해제: ${hotkey} 또는 트레이 우클릭 → [패시브 가이드 HUD]`,
                  `• Toggle/unlock HUD: ${hotkey} or tray right-click → [Passive guide HUD]`,
                  `• HUD 開閉/解除: ${hotkey} またはトレイ右クリック → [パッシブガイド HUD]`,
                )}
              </div>
            </div>
            {!clickThrough && (
              <button
                type="button"
                className="phud-btn"
                disabled={loading}
                onClick={() => void syncStateAndGuide()}
              >
                <RefreshCw size={11} className={loading ? "spin" : undefined} />
                {t("상태 다시 확인", "Refresh status", "状態を再確認")}
              </button>
            )}
          </div>
        ) : tab === "map" ? (
          <div className="phud-map-wrap">
            <svg
              ref={svgRef}
              className="phud-svg"
              viewBox="0 0 1000 1000"
              preserveAspectRatio="xMidYMid meet"
              onWheel={handleSvgWheel}
              onMouseDown={handleSvgMouseDown}
              onMouseMove={handleSvgMouseMove}
              onMouseUp={handleSvgMouseUp}
              onMouseLeave={() => {
                handleSvgMouseUp();
                setHoveredNode(null);
              }}
            >
              <g
                transform={`translate(500 500) scale(${zoom}) translate(${pan.x - 500} ${pan.y - 500})`}
              >
                {/* 연결선 */}
                {graphModel.visibleEdges.map(([na, nb, ws]) => {
                  const x1 = na.x * graphModel.transform.scale + graphModel.transform.offsetX;
                  const y1 = na.y * graphModel.transform.scale + graphModel.transform.offsetY;
                  const x2 = nb.x * graphModel.transform.scale + graphModel.transform.offsetX;
                  const y2 = nb.y * graphModel.transform.scale + graphModel.transform.offsetY;
                  const bothDone =
                    (na.isStart || doneIds.has(na.id)) && (nb.isStart || doneIds.has(nb.id));
                  return (
                    <line
                      key={`${na.id}-${nb.id}`}
                      x1={x1}
                      y1={y1}
                      x2={x2}
                      y2={y2}
                      stroke={weaponSetColor(ws)}
                      strokeWidth={bothDone ? 2.6 : 3.8}
                      strokeOpacity={bothDone ? 0.28 : 0.78}
                      strokeLinecap="round"
                    />
                  );
                })}

                {/* 노드 */}
                {graphModel.visibleNodes.map((node) => {
                  const cx = node.x * graphModel.transform.scale + graphModel.transform.offsetX;
                  const cy = node.y * graphModel.transform.scale + graphModel.transform.offsetY;
                  const isDone = doneIds.has(node.id);
                  const isFrontier = graphModel.frontierIds.has(node.id);
                  const isKeystone = node.type === "Keystone";
                  const isNotable = node.type === "Notable";
                  const isSocket = node.type === "Socket";
                  const isMastery = node.type === "Mastery";
                  const r = node.isStart
                    ? 13
                    : isKeystone
                      ? 12.5
                      : isNotable
                        ? 9.5
                        : isSocket || isMastery
                          ? 8.5
                          : 5.5;
                  const attrColor = attributeChoiceColor(node.attributeChoice);
                  const stroke = node.isStart
                    ? "#fef08a"
                    : node.ascendancy
                      ? "#c084fc"
                      : isKeystone
                        ? "#fbbf24"
                        : isSocket
                          ? "#38bdf8"
                          : node.weaponSet > 0
                            ? weaponSetColor(node.weaponSet)
                            : attrColor || (isNotable ? "#eab308" : "#cbd5e1");
                  const fill = isDone
                    ? "#1f3a2e"
                    : node.isStart
                      ? "#854d0e"
                      : isKeystone
                        ? "#451a03"
                        : isNotable
                          ? "#3f2e12"
                          : "#15141c";

                  return (
                    <g
                      key={node.id}
                      className={`phud-node ${isDone ? "is-done" : ""} ${isFrontier ? "is-frontier" : ""}`}
                      onMouseEnter={() => setHoveredNode(node)}
                      onMouseLeave={() => setHoveredNode((cur) => (cur?.id === node.id ? null : cur))}
                      onClick={() => {
                        if (dragRef.current.moved || node.isStart || clickThrough) return;
                        toggleNodeDone(node.id);
                      }}
                    >
                      {isFrontier && !isDone && (
                        <circle
                          cx={cx}
                          cy={cy}
                          r={r + 6}
                          className="phud-frontier-ring"
                        />
                      )}
                      {isKeystone || isSocket ? (
                        <rect
                          x={cx - r}
                          y={cy - r}
                          width={r * 2}
                          height={r * 2}
                          rx={isSocket ? 2 : 3}
                          transform={`rotate(45 ${cx} ${cy})`}
                          fill={fill}
                          stroke={stroke}
                          strokeWidth={isKeystone ? 3.2 : 2.6}
                          opacity={isDone ? 0.42 : 1}
                        />
                      ) : (
                        <circle
                          cx={cx}
                          cy={cy}
                          r={r}
                          fill={fill}
                          stroke={stroke}
                          strokeWidth={node.isStart || isNotable ? 2.8 : 2}
                          opacity={isDone ? 0.42 : 1}
                        />
                      )}
                      {(isKeystone || (isNotable && zoom >= 1.5)) && !isDone && (
                        <text
                          x={cx}
                          y={cy - r - 6}
                          textAnchor="middle"
                          className="phud-svg-label"
                        >
                          {node.name}
                        </text>
                      )}
                    </g>
                  );
                })}
              </g>
            </svg>

            {/* 미니 트리 줌 컨트롤 */}
            {!clickThrough && (
              <div className="phud-map-tools">
                <button
                  type="button"
                  className="phud-icon-btn"
                  onClick={() => setZoom((z) => Math.min(4.5, Number((z * 1.25).toFixed(3))))}
                  title={t("확대", "Zoom in", "拡大")}
                >
                  <ZoomIn size={12} />
                </button>
                <button
                  type="button"
                  className="phud-icon-btn"
                  onClick={() => setZoom((z) => Math.max(0.65, Number((z / 1.25).toFixed(3))))}
                  title={t("축소", "Zoom out", "縮小")}
                >
                  <ZoomOut size={12} />
                </button>
                <button
                  type="button"
                  className="phud-icon-btn"
                  onClick={resetCamera}
                  title={t("전체 보기", "Fit view", "全体表示")}
                >
                  <Maximize2 size={12} />
                </button>
              </div>
            )}

            {/* 호버 노드 상세 툴팁 */}
            {hoveredNode && !clickThrough && (
              <div className="phud-tooltip">
                <div className="phud-tooltip-head">
                  <strong>{hoveredNode.name}</strong>
                  <span className="phud-badge">{nodeTypeLabel(hoveredNode)}</span>
                  {hoveredNode.weaponSet > 0 && (
                    <span className={`phud-badge is-ws${hoveredNode.weaponSet}`}>
                      {t(`무기 ${hoveredNode.weaponSet}`, `Set ${hoveredNode.weaponSet}`, `武器 ${hoveredNode.weaponSet}`)}
                    </span>
                  )}
                </div>
                {hoveredNode.nameEn && hoveredNode.nameEn !== hoveredNode.name && (
                  <div className="phud-tooltip-en">{hoveredNode.nameEn}</div>
                )}
                {hoveredNode.attributeChoice && (
                  <div className="phud-tooltip-attr">
                    {t("선택 능력치:", "Chosen attribute:", "選択ステータス:")}{" "}
                    <strong>{hoveredNode.attributeChoice}</strong>
                  </div>
                )}
                {hoveredNode.stats.length > 0 && (
                  <ul className="phud-tooltip-stats">
                    {hoveredNode.stats.slice(0, 5).map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                )}
                {!hoveredNode.isStart && (
                  <div className="phud-tooltip-foot">
                    {t(
                      `시작점 기준 순번 #${hoveredNode.order} · 클릭하여 완료 체크`,
                      `Start-based sequence #${hoveredNode.order} · Click to toggle check`,
                      `開始基準の順番 #${hoveredNode.order} · クリックでチェック切替`,
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        ) : (
          <div className="phud-list-wrap">
            <div className="phud-list-controls">
              <div className="phud-filter-row">
                <button
                  type="button"
                  className={`phud-filter-btn ${listFilter === "milestones" ? "is-active" : ""}`}
                  onClick={() => setListFilter("milestones")}
                >
                  {t("핵심 노드", "Key Nodes", "主要ノード")} ({graphModel.milestoneCount})
                </button>
                <button
                  type="button"
                  className={`phud-filter-btn ${listFilter === "remaining" ? "is-active" : ""}`}
                  onClick={() => setListFilter("remaining")}
                >
                  {t("미완료", "Remaining", "未完了")} (
                  {Math.max(0, graphModel.nonStartCount - graphModel.doneCount)})
                </button>
                <button
                  type="button"
                  className={`phud-filter-btn ${listFilter === "all" ? "is-active" : ""}`}
                  onClick={() => setListFilter("all")}
                >
                  {t("전체", "All", "すべて")}
                </button>
              </div>
              <div className="phud-search-box">
                <Search size={11} />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={t(
                    "노드명·옵션 검색 (복사 후 게임 Ctrl+F)",
                    "Search nodes (copy for in-game Ctrl+F)",
                    "ノード名・効果検索（コピーしてゲーム内 Ctrl+F）",
                  )}
                />
                {searchQuery && (
                  <button
                    type="button"
                    className="phud-clear-btn"
                    onClick={() => setSearchQuery("")}
                    aria-label={t("검색 지우기", "Clear search", "検索をクリア")}
                  >
                    <X size={10} />
                  </button>
                )}
              </div>
            </div>

            <div className="phud-list-note">
              {t(
                "시작 노드 기준 연결 탐색 순번 정렬 (실제 육성 순서와 다를 수 있음)",
                "Sorted by graph traversal order from start (not actual leveling order)",
                "開始ノードからの探索順表示（実際の育成順とは異なる場合があります）",
              )}
            </div>

            <ul className="phud-node-list">
              {filteredList.map((node) => {
                const isDone = doneIds.has(node.id);
                return (
                  <li
                    key={node.id}
                    className={`phud-list-item ${isDone ? "is-done" : ""} ${
                      node.type === "Keystone" ? "is-keystone" : ""
                    }`}
                  >
                    <button
                      type="button"
                      className="phud-check-btn"
                      onClick={() => toggleNodeDone(node.id)}
                      aria-label={
                        isDone
                          ? t("완료 해제", "Uncheck node", "チェック解除")
                          : t("완료 표시", "Mark node done", "完了チェック")
                      }
                    >
                      {isDone ? (
                        <CheckCircle2 size={14} className="is-checked" />
                      ) : (
                        <Circle size={14} />
                      )}
                    </button>
                    <div
                      className="phud-item-body"
                      onClick={() => toggleNodeDone(node.id)}
                    >
                      <div className="phud-item-top">
                        <span className="phud-item-order">#{node.order}</span>
                        <strong className="phud-item-name">{node.name}</strong>
                        <span className="phud-badge">{nodeTypeLabel(node)}</span>
                        {node.weaponSet > 0 && (
                          <span className={`phud-badge is-ws${node.weaponSet}`}>
                            W{node.weaponSet}
                          </span>
                        )}
                        {node.attributeChoice && (
                          <span className="phud-badge is-attr">{node.attributeChoice}</span>
                        )}
                      </div>
                      {node.nameEn && node.nameEn !== node.name && (
                        <div className="phud-item-en">{node.nameEn}</div>
                      )}
                      {node.stats.length > 0 && (
                        <div className="phud-item-stat">{node.stats[0]}</div>
                      )}
                    </div>
                    <button
                      type="button"
                      className="phud-copy-btn"
                      onClick={() => void handleCopyNodeName(node)}
                      title={t(
                        "노드 이름 복사 (인게임 트리 Ctrl+F 붙여넣기)",
                        "Copy node name (paste in game tree Ctrl+F)",
                        "ノード名をコピー（ゲーム内ツリー Ctrl+F で検索）",
                      )}
                    >
                      {copiedId === node.id ? <Check size={11} /> : <Copy size={11} />}
                    </button>
                  </li>
                );
              })}
              {filteredList.length === 0 && (
                <li className="phud-list-empty">
                  {t("표시할 노드가 없습니다.", "No matching nodes.", "該当するノードがありません。")}
                </li>
              )}
            </ul>
          </div>
        )}
      </main>

      {/* 하단 투명도 & 초기화 컨트롤 (잠금 시 숨김) */}
      {!clickThrough && (
        <footer className="phud-footer">
          <label className="phud-opacity-ctrl">
            <span>{t("투명도", "Opacity", "透明度")}</span>
            <input
              type="range"
              min={40}
              max={100}
              step={2}
              value={opacity}
              onChange={(e) => setOpacity(Number(e.target.value))}
              onMouseUp={(e) => void handleOpacityCommit(Number(e.currentTarget.value))}
              onTouchEnd={(e) => void handleOpacityCommit(Number(e.currentTarget.value))}
            />
            <span className="phud-opacity-val">{opacity}%</span>
          </label>
          <div className="phud-footer-right">
            {guide && graphModel.doneCount > 0 && (
              <button
                type="button"
                className="phud-mini-link"
                onClick={resetDone}
                title={t("체크 표시 모두 초기화", "Reset all checked nodes", "チェックをすべて初期化")}
              >
                <RotateCcw size={10} />
                {t("초기화", "Reset", "初期化")}
              </button>
            )}
            <span className="phud-hotkey-hint">{hotkey}</span>
          </div>
        </footer>
      )}
    </div>
  );
};
