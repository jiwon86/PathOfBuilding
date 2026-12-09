// POB AGENT 메인 애플리케이션 — 통합 슬림 헤더 · PoE 캐릭터 스탯 시트 · 풀블리드 패시브 트리 스튜디오

import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  Check,
  Compass,
  Copy,
  Download,
  GitBranch,
  Layers,
  Loader2,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  RefreshCw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Upload,
} from "lucide-react";
import { api } from "./api";
import { BRAND_NAME, BRAND_STAGE } from "./brand";
import { CalcsDiagnoseTab, ConfigTab, type ConfigUpdateRequest } from "./components/ConfigCalcsTab";
import { HeroIndex } from "./components/HeroIndex";
import { ImportPanel } from "./components/ImportModal";
import { ItemsTab } from "./components/ItemsTab";
import { usePoeKeywords } from "./components/PoeKeywords";
import { SinAdvisorWidget } from "./components/SinAdvisorWidget";
import { SkillsTab } from "./components/SkillsTab";
import { TreeCompareStudio } from "./components/TreeCompareStudio";
import { useGameI18n } from "./gameI18n";
import { LangToggle, useI18n } from "./i18n";
import { translatePobWarning } from "./validationI18n";
import type {
  BuildState,
  GameCatalogue,
  GameId,
  RecommendJobSnapshot,
  RecommendRequestOptions,
  SinApplyPayload,
  SinTreeOverlay,
  TreeLayout,
  TreeLayoutNode,
  VariantResult,
} from "./types";

type TabId = "tree" | "skills" | "items" | "config" | "calcs";

function fmtStat(val: unknown): string {
  if (val === undefined || val === null) return "-";
  if (typeof val !== "number") return String(val);
  if (!Number.isFinite(val)) return String(val);
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (Math.abs(val) >= 10_000) return Math.round(val).toLocaleString();
  if (Math.abs(val) >= 100) return Math.round(val).toLocaleString();
  return Number.isInteger(val) ? String(val) : val.toFixed(1);
}

function fmtInt(val: unknown): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "-";
  return Math.round(val).toLocaleString();
}

function pctBar(unreserved: unknown, total: unknown): number {
  const u = Number(unreserved ?? 0);
  const t = Number(total ?? 0);
  if (!Number.isFinite(u) || !Number.isFinite(t) || t <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round((u / t) * 100)));
}

export const App: React.FC = () => {
  const { isKo, t } = useI18n();
  const {
    packs,
    loadingGame,
    ensurePack,
    translateClass,
    translateGem,
    translateItemName,
    translateStatLine,
  } = useGameI18n();
  const { ensureKeywords, closeAll: closeKeywordPopups } = usePoeKeywords();
  const [gamesAvailable, setGamesAvailable] = useState({ poe1: true, poe2: false });
  const [state, setState] = useState<BuildState | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>("tree");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [advisorOpen, setAdvisorOpen] = useState(false);
  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState("");
  const [importModalMode, setImportModalMode] = useState<"code" | "url" | "file" | "new" | null>(
    null,
  );
  const [exportModal, setExportModal] = useState<{
    code: string;
    xml: string;
    filename: string;
  } | null>(null);
  const [copiedExport, setCopiedExport] = useState(false);
  const [busy, setBusy] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  // 게임별 정적 카탈로그 및 트리 레이아웃 캐시
  const [catalogues, setCatalogues] = useState<Partial<Record<GameId, GameCatalogue>>>({});
  const [treeLayout, setTreeLayout] = useState<TreeLayout | null>(null);

  // 빌드 추천 작업 & 트리 Diff 오버레이 상태
  const [recJob, setRecJob] = useState<RecommendJobSnapshot | null>(null);
  const [diffVariant, setDiffVariant] = useState<VariantResult | null>(null);
  // 씬(Sin) 조언 카드에서 요청한 패시브 트리 노드 강조(시안 비콘) 및 추천 노드 겹쳐보기 오버레이 상태
  const [sinHighlight, setSinHighlight] = useState<{ ids: number[]; seq: number } | null>(null);
  const [sinOverlay, setSinOverlay] = useState<SinTreeOverlay | null>(null);
  // 패시브 트리 주얼 소켓 클릭 시 장비 탭에서 바로 열 슬롯 이름
  const [pendingItemSlot, setPendingItemSlot] = useState<string | null>(null);
  // PoE2 무기 세트 할당 모드 (0=공용 일반, 1=무기 세트 I, 2=무기 세트 II) — 탭 전환에도 유지
  const [allocMode, setAllocMode] = useState<0 | 1 | 2>(0);
  const sseRef = useRef<EventSource | null>(null);
  // 비동기 씬/전투 설정 응답이 홈 복귀·세션/스펙 전환 이후 화면을 덮어쓰지 않도록 추적
  const activeSessionIdRef = useRef<string | null>(null);
  activeSessionIdRef.current = state?.sessionId ?? null;
  const configReqSeqRef = useRef(0);

  useEffect(() => {
    void api
      .health()
      .then((h) => setGamesAvailable(h.games))
      .catch(() => {});
    return () => {
      sseRef.current?.close();
    };
  }, []);

  // 세션이 열리면 해당 게임 카탈로그 및 PoE2 매커니즘 용어 사전을 자동 로드
  useEffect(() => {
    if (!state) return;
    if (!catalogues[state.game]) {
      void api
        .catalogue(state.game)
        .then((cat) => setCatalogues((prev) => ({ ...prev, [state.game]: cat })))
        .catch(() => {});
    }
    if (state.game === "poe2") {
      ensureKeywords("poe2");
    }
  }, [state?.game, ensureKeywords]);

  // 탭 또는 세션 전환 시 열려 있던 PoE2 매커니즘 중첩 팝업을 깔끔히 닫음
  useEffect(() => {
    closeKeywordPopups();
  }, [activeTab, state?.sessionId, state?.game, closeKeywordPopups]);

  const studioSession = state?.sessionId;
  const dynamicTree = state?.tree.hasDynamicNodes;
  // 트리 변형 주얼(클러스터·타임리스·Voices 등) 장착/교체 시 트리 레이아웃 자동 재동기화
  const jewelSignature = (state?.slots ?? [])
    .filter((s) => s.kind === "jewel" && s.item)
    .map((s) => `${s.name}:${s.item?.id ?? s.item?.name}:${s.active ? 1 : 0}`)
    .join("|");
  useEffect(() => {
    if (!studioSession || activeTab !== "tree") return;
    let alive = true;
    const refreshLayout = () => {
      void api
        .treeLayout(studioSession, dynamicTree)
        .then((layout) => {
          if (alive) setTreeLayout(layout);
        })
        .catch(() => {});
    };
    refreshLayout();
    window.addEventListener("focus", refreshLayout);
    return () => {
      alive = false;
      window.removeEventListener("focus", refreshLayout);
    };
  }, [activeTab, studioSession, dynamicTree, jewelSignature]);

  const subscribeJob = (jobId: string) => {
    sseRef.current?.close();
    const es = new EventSource(`/api/jobs/${jobId}/stream`);
    sseRef.current = es;

    const refresh = () => {
      void api
        .getJob(jobId)
        .then((snap) => {
          setRecJob(snap);
          if (snap.status === "finished" && snap.result?.variants?.length) {
            setDiffVariant((prev) => {
              if (prev) return prev;
              const best =
                snap.result!.variants.find((v) => v.improved && v.id === "balanced") ??
                snap.result!.variants.find((v) => v.improved) ??
                snap.result!.variants[0];
              return best ?? null;
            });
          }
          if (snap.status === "finished" || snap.status === "failed") {
            es.close();
          }
        })
        .catch(() => {});
    };
    es.addEventListener("status", refresh);
    es.addEventListener("progress", refresh);
    es.addEventListener("finished", refresh);
    es.addEventListener("failed", refresh);
    es.onerror = () => {
      refresh();
    };
  };

  const handleStartRecommend = async (
    opts: RecommendRequestOptions = {},
    targetSession?: BuildState,
  ) => {
    const s = targetSession ?? state;
    if (!s) return;
    setBannerError(null);
    setActiveTab("tree");
    setAdvisorOpen(true);
    setDiffVariant(null);
    try {
      const snap = await api.startRecommend(s.sessionId, opts);
      setRecJob(snap);
      subscribeJob(snap.jobId);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleLoaded = (next: BuildState, autoRecommend = false) => {
    configReqSeqRef.current += 1;
    setState(next);
    setImportModalMode(null);
    setRecJob(null);
    setDiffVariant(null);
    setSinHighlight(null);
    setSinOverlay(null);
    setAllocMode(0);
    setEditingName(false);
    setBannerError(null);
    setActiveTab("tree");
    setAdvisorOpen(autoRecommend);
    if (autoRecommend) {
      void handleStartRecommend({ mode: "single", direction: "balanced" }, next);
    }
  };

  const handleExport = async () => {
    if (!state) return;
    setBusy(true);
    try {
      setExportModal(await api.exportSession(state.sessionId));
      setCopiedExport(false);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleToggleNode = async (
    node: TreeLayoutNode,
    currentlyAllocated: boolean,
    opts?: { attribute?: string; attributeIndex?: number; weaponSet?: 0 | 1 | 2 },
  ) => {
    if (!state) return;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    try {
      const next = currentlyAllocated
        ? await api.deallocateNode(state.sessionId, node.id)
        : await api.allocateNode(state.sessionId, node.id, opts);
      setState(next);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleChangeCharacter = async (
    patch: {
      name?: string;
      className?: string;
      ascendancy?: string;
      bloodline?: string;
      level?: number;
      activeWeaponSet?: 1 | 2;
    },
    thenAllocateNodeId?: number,
  ) => {
    if (!state) return;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    try {
      let next = await api.patchCharacter(state.sessionId, patch);
      if (thenAllocateNodeId !== undefined) {
        try {
          next = await api.allocateNode(state.sessionId, thenAllocateNodeId);
        } catch {
          // 시작 노드 등 즉시 할당 대상이 아니면 전직 전환 상태만 유지
        }
      }
      setState(next);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleChangeAllocMode = (mode: 0 | 1 | 2) => {
    setAllocMode(mode);
    // PoE2에서 무기 세트 I/II 브러시를 선택하면 계산 기준 무기 세트도 함께 동기화하여 스탯 변화를 즉시 표시
    if (
      state?.game === "poe2" &&
      (mode === 1 || mode === 2) &&
      (state.tree.activeWeaponSet ?? 1) !== mode
    ) {
      void handleChangeCharacter({ activeWeaponSet: mode });
    }
  };

  const handleUpdateConfig = async (
    body: ConfigUpdateRequest,
  ): Promise<BuildState | null> => {
    if (!state) return null;
    const targetSid = state.sessionId;
    const reqSeq = ++configReqSeqRef.current;
    const { silentError, ...payload } = body;
    setBusy(true);
    if (!silentError) setBannerError(null);
    try {
      const next = await api.updateConfig(targetSid, payload);
      // 세션 전환이나 후속 스펙/설정 요청 이후 늦게 도착한 응답은 폐기
      if (activeSessionIdRef.current !== targetSid || configReqSeqRef.current !== reqSeq) {
        return null;
      }
      setState(next);
      return next;
    } catch (err) {
      if (activeSessionIdRef.current === targetSid && configReqSeqRef.current === reqSeq) {
        if (!silentError) {
          setBannerError(err instanceof Error ? err.message : String(err));
        }
      }
      if (silentError) throw err;
      return null;
    } finally {
      if (configReqSeqRef.current === reqSeq) {
        setBusy(false);
      }
    }
  };

  const handleCommitBuildName = () => {
    setEditingName(false);
    const trimmed = nameDraft.trim();
    if (!state || !trimmed || trimmed === state.summary.name) return;
    void handleChangeCharacter({ name: trimmed });
  };

  const handleAdvisorButtonClick = () => {
    if (!state) return;
    if (activeTab !== "tree") {
      setActiveTab("tree");
      setAdvisorOpen(true);
      if (!recJob) {
        void handleStartRecommend({ mode: "single", direction: "balanced" });
      }
      return;
    }
    if (advisorOpen) {
      setAdvisorOpen(false);
      return;
    }
    setAdvisorOpen(true);
    if (!recJob) {
      void handleStartRecommend({ mode: "single", direction: "balanced" });
    }
  };

  const handleOpenVariant = async (variant: VariantResult) => {
    if (!recJob) return;
    setBusy(true);
    setBannerError(null);
    try {
      const tag =
        recJob.result?.mode === "single" && recJob.result?.direction
          ? recJob.result.direction.toUpperCase()
          : variant.id.toUpperCase();
      const next = await api.openVariant(
        recJob.jobId,
        variant.id,
        `${state?.summary.name ?? "Build"} [${tag}]`,
      );
      setState(next);
      setDiffVariant(null);
      setSinHighlight(null);
      setSinOverlay(null);
      setAllocMode(0);
      setAdvisorOpen(false);
      setActiveTab("tree");
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  // 씬(Sin) 어드바이저 카드에서 [트리에서 보기] 클릭 시 패시브 트리로 이동 및 노드 비콘 강조
  const handleFocusSinTreeNodes = (nodeIds: number[]) => {
    if (nodeIds.length === 0) return;
    setActiveTab("tree");
    setSinHighlight({ ids: nodeIds, seq: Date.now() });
  };

  // 씬(Sin) 어드바이저 추천 카드 원클릭 적용 (노드 할당/회수 · 보조 젬 교체 · 성유 적용 · 캐릭터 변경 · 탭 이동)
  const handleApplySinRecommendation = async (payload: SinApplyPayload) => {
    if (!state) return;
    if (payload.type === "open_tab") {
      setActiveTab(payload.tab);
      return;
    }
    const targetSid = state.sessionId;
    setBusy(true);
    setBannerError(null);
    try {
      let next: BuildState;
      switch (payload.type) {
        case "allocate_node":
          next = await api.allocateNode(targetSid, payload.nodeId);
          if (activeSessionIdRef.current === targetSid) {
            setSinHighlight({ ids: [payload.nodeId], seq: Date.now() });
          }
          break;
        case "deallocate_node":
          next = await api.deallocateNode(targetSid, payload.nodeId);
          break;
        case "patch_gem":
          next = await api.patchSkillGem(targetSid, {
            group: payload.group,
            index: payload.index,
            name: payload.name,
          });
          break;
        case "equip_anoint":
          next = await api.equipItem(targetSid, {
            slot: payload.slot || "Amulet",
            anoint: payload.anoint,
          });
          break;
        case "patch_character":
          next = await api.patchCharacter(targetSid, {
            ...(payload.className !== undefined ? { className: payload.className } : {}),
            ...(payload.ascendancy !== undefined ? { ascendancy: payload.ascendancy } : {}),
            ...(payload.bloodline !== undefined ? { bloodline: payload.bloodline } : {}),
            ...(payload.level !== undefined ? { level: payload.level } : {}),
            ...(payload.activeWeaponSet !== undefined
              ? { activeWeaponSet: payload.activeWeaponSet }
              : {}),
          });
          break;
      }
      if (activeSessionIdRef.current === targetSid) {
        setState(next);
      }
    } catch (err) {
      if (activeSessionIdRef.current === targetSid) {
        const msg = err instanceof Error ? err.message : String(err);
        setBannerError(msg);
      }
      throw err;
    } finally {
      setBusy(false);
    }
  };

  const activeCatalogue = state ? catalogues[state.game] ?? null : null;
  const stats = state?.stats ?? {};
  const errorCount =
    state?.validation.findings.filter((f) => f.weight === "error").length ?? 0;
  const cautionCount =
    state?.validation.findings.filter((f) => f.weight === "caution").length ?? 0;
  const configOverrideCount = Object.keys(state?.config.changed ?? {}).length;
  const recRunning = recJob?.status === "running" || recJob?.status === "queued";
  const recReady = recJob?.status === "finished" && Boolean(recJob.result);

  const primaryDpsVal =
    Number(stats.FullDPS ?? 0) > 0 ? stats.FullDPS : stats.CombinedDPS;
  const primaryDpsLabel = Number(stats.FullDPS ?? 0) > 0 ? "Full DPS" : "Combined DPS";

  const fireRes = Number(stats.FireResist ?? 0);
  const coldRes = Number(stats.ColdResist ?? 0);
  const lightRes = Number(stats.LightningResist ?? 0);
  const chaosRes = Number(stats.ChaosResist ?? 0);
  const eleMaxHit = Math.min(
    Number(stats.FireMaximumHitTaken ?? 0),
    Number(stats.ColdMaximumHitTaken ?? 0),
    Number(stats.LightningMaximumHitTaken ?? 0),
  );

  const strVal = Number(stats.Str ?? 0);
  const dexVal = Number(stats.Dex ?? 0);
  const intVal = Number(stats.Int ?? 0);
  const reqStr = Number(stats.ReqStr ?? 0);
  const reqDex = Number(stats.ReqDex ?? 0);
  const reqInt = Number(stats.ReqInt ?? 0);

  return (
    <div className="app-shell">
      {/* 통합 1줄 슬림 워크스페이스 헤더 (44px) — 브랜드 · 5대 탭 · 빌드 추천 드로어 · 유틸리티 통합 */}
      {state && (
        <header className="topbar-unified">
          <div className="topbar-left">
            <button
              type="button"
              className="brand-title brand-home-btn"
              title={t("메인 검색 화면으로 돌아가기", "Back to home search")}
              onClick={() => {
                sseRef.current?.close();
                setState(null);
                setRecJob(null);
                setDiffVariant(null);
                setSinHighlight(null);
                setSinOverlay(null);
                setAllocMode(0);
                setAdvisorOpen(false);
                setEditingName(false);
                setBannerError(null);
              }}
            >
              {BRAND_NAME}
            </button>
            <span
              className="brand-beta-badge is-compact"
              title={t("현재 베타 버전으로 제공 중입니다", "Currently in Beta")}
            >
              {BRAND_STAGE}
            </span>
            <span className="topbar-sep" aria-hidden="true" />
            <span className={`game-badge ${state.game}`}>
              {state.game === "poe2" ? "PoE 2" : "PoE 1"}
            </span>
            {editingName ? (
              <input
                className="topbar-name-input"
                value={nameDraft}
                autoFocus
                maxLength={64}
                onChange={(e) => setNameDraft(e.target.value)}
                onBlur={handleCommitBuildName}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleCommitBuildName();
                  if (e.key === "Escape") setEditingName(false);
                }}
              />
            ) : (
              <button
                type="button"
                className="topbar-build-name"
                title={t("클릭하여 빌드 이름 변경", "Click to rename build")}
                onClick={() => {
                  setNameDraft(state.summary.name);
                  setEditingName(true);
                }}
              >
                <span>{state.summary.name}</span>
                <Pencil size={11} className="topbar-name-pencil" />
              </button>
            )}
          </div>

          <nav className="topbar-nav" aria-label={t("워크스페이스 탭", "Workspace Tabs")}>
            <button
              type="button"
              className={`nav-tab ${activeTab === "tree" ? "active" : ""}`}
              onClick={() => setActiveTab("tree")}
            >
              <GitBranch size={13} />
              <span>{t("패시브 트리", "Tree")}</span>
              {diffVariant && <span className="nav-dot dot-good" title={`Diff: ${diffVariant.id}`} />}
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "skills" ? "active" : ""}`}
              onClick={() => setActiveTab("skills")}
            >
              <Layers size={13} />
              <span>{t("스킬 · 젬", "Skills")}</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "items" ? "active" : ""}`}
              onClick={() => setActiveTab("items")}
            >
              <Package size={13} />
              <span>{t("장비 · 룬", "Items")}</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "config" ? "active" : ""}`}
              onClick={() => setActiveTab("config")}
            >
              <Settings size={13} />
              <span>{t("전투 설정", "Config")}</span>
              {configOverrideCount > 0 && (
                <span className="nav-count">{configOverrideCount}</span>
              )}
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "calcs" ? "active" : ""}`}
              onClick={() => setActiveTab("calcs")}
            >
              <Activity size={13} />
              <span>{t("계산 · 진단", "Calcs")}</span>
              {errorCount > 0 ? (
                <span className="nav-dot dot-error" />
              ) : cautionCount > 0 ? (
                <span className="nav-dot dot-warn" />
              ) : null}
            </button>
          </nav>

          <div className="topbar-right">
            <button
              type="button"
              className={`btn btn-sm topbar-advisor-btn ${advisorOpen && activeTab === "tree" ? "btn-gold-active" : "btn-gold"}`}
              onClick={handleAdvisorButtonClick}
              title={t(
                "실제 PoB 엔진으로 핵심 1안과 방향성 추천 열기/닫기",
                "Open/toggle PoB-measured upgrade advisor drawer",
              )}
            >
              {recRunning ? (
                <Loader2 size={13} className="spin" />
              ) : (
                <Compass size={13} />
              )}
              <span>
                {recRunning
                  ? t("분석 중...", "Analyzing...")
                  : advisorOpen && activeTab === "tree"
                    ? t("추천 닫기", "Hide Advisor")
                    : recReady
                      ? t("추천 보기", "View Advisor")
                      : t("빌드 추천", "Advise Build")}
              </span>
              {recReady && !advisorOpen && <span className="nav-dot dot-good" />}
            </button>

            <span className="topbar-sep" aria-hidden="true" />

            <div className="topbar-icon-group">
              <button
                type="button"
                className="topbar-icon-btn"
                onClick={() => setImportModalMode("code")}
                title={t("PoB 공유코드 / XML 가져오기", "Import PoB Code / XML")}
              >
                <Upload size={14} />
              </button>
              <button
                type="button"
                className="topbar-icon-btn"
                onClick={() => void handleExport()}
                disabled={busy}
                title={t("공유코드 / XML 내보내기", "Export Code / XML")}
              >
                <Download size={14} />
              </button>
              {isKo && (
                <button
                  type="button"
                  className="topbar-icon-btn"
                  disabled={Boolean(loadingGame[state.game])}
                  onClick={() => void ensurePack(state.game, true)}
                  title={
                    packs[state.game]?.sources?.length
                      ? `공식 한국어 사전 동기화됨 (${packs[state.game]!.sources.join(", ")}) — 클릭 시 재동기화`
                      : "공식 한국어 사전 동기화"
                  }
                >
                  <RefreshCw
                    size={13}
                    className={loadingGame[state.game] ? "spin" : undefined}
                  />
                </button>
              )}
            </div>
            <LangToggle />
          </div>
        </header>
      )}

      {bannerError && (
        <div className="workspace-error-strip">
          <span>{bannerError}</span>
          <button
            type="button"
            className="workspace-error-close"
            onClick={() => setBannerError(null)}
          >
            ×
          </button>
        </div>
      )}

      {!state ? (
        <HeroIndex gamesAvailable={gamesAvailable} onLoaded={handleLoaded} />
      ) : (
        <div className="workspace">
          {/* 접기 가능한 PoE 캐릭터 스탯 시트 좌측 사이드바 */}
          <aside className={`sidebar ${sidebarCollapsed ? "is-collapsed" : ""}`}>
            {sidebarCollapsed ? (
              <div className="sidebar-rail">
                <button
                  type="button"
                  className="sidebar-rail-btn"
                  title={t("스탯 시트 펼치기", "Expand Stat Sheet")}
                  onClick={() => setSidebarCollapsed(false)}
                >
                  <PanelLeftOpen size={15} />
                </button>
                <div className="sidebar-rail-divider" />
                <div className="sidebar-rail-metric" title={`${primaryDpsLabel}: ${fmtStat(primaryDpsVal)}`}>
                  <span className="k">DPS</span>
                  <span className="v gold">{fmtStat(primaryDpsVal)}</span>
                </div>
                <div className="sidebar-rail-metric" title={`Total EHP: ${fmtStat(stats.TotalEHP)}`}>
                  <span className="k">EHP</span>
                  <span className="v good">{fmtStat(stats.TotalEHP)}</span>
                </div>
                <button
                  type="button"
                  className={`sidebar-rail-status ${errorCount > 0 ? "is-err" : cautionCount > 0 ? "is-warn" : "is-ok"}`}
                  title={t(
                    `오류 ${errorCount} · 주의 ${cautionCount} (클릭 시 진단 탭)`,
                    `Errors ${errorCount} · Cautions ${cautionCount}`,
                  )}
                  onClick={() => setActiveTab("calcs")}
                >
                  {errorCount > 0 ? <ShieldAlert size={14} /> : <ShieldCheck size={14} />}
                </button>
              </div>
            ) : (
              <>
                {/* 캐릭터 정체성 & 검증 상태 바 */}
                <div className="sheet-identity">
                  <div className="sheet-identity-top">
                    <div className="sheet-identity-text">
                      <span className="sheet-level">Lv.{state.summary.level}</span>
                      <span className="sheet-asc">
                        {state.summary.ascendClassName && state.summary.ascendClassName !== "None"
                          ? translateClass(state.game, state.summary.ascendClassName).text
                          : translateClass(state.game, state.summary.className).text}
                      </span>
                      {state.summary.ascendClassName &&
                        state.summary.ascendClassName !== "None" && (
                          <span className="sheet-base-cls">
                            {translateClass(state.game, state.summary.className).text}
                          </span>
                        )}
                    </div>
                    <button
                      type="button"
                      className="sidebar-collapse-btn"
                      title={t("사이드바 접기", "Collapse sidebar")}
                      onClick={() => setSidebarCollapsed(true)}
                    >
                      <PanelLeftClose size={14} />
                    </button>
                  </div>

                  <button
                    type="button"
                    className={`sheet-health-strip ${errorCount > 0 ? "is-err" : cautionCount > 0 ? "is-warn" : "is-ok"}`}
                    onClick={() => setActiveTab("calcs")}
                    title={t("클릭하여 상세 진단 보기", "Click to view validation & diagnosis")}
                  >
                    {errorCount > 0 ? <ShieldAlert size={12} /> : <ShieldCheck size={12} />}
                    <span>
                      {errorCount === 0 && cautionCount === 0
                        ? t("검증 정상 · 플레이 가능", "Valid · Playable as calculated")
                        : t(
                            `오류 ${errorCount}건 · 주의 ${cautionCount}건`,
                            `${errorCount} errors · ${cautionCount} cautions`,
                          )}
                    </span>
                  </button>
                </div>

                {/* 핵심 2대 지표 히어로 카드 (DPS / EHP) */}
                <div className="sheet-hero-grid">
                  <div className="sheet-hero-tile">
                    <span className="sheet-hero-label">{primaryDpsLabel}</span>
                    <strong className="sheet-hero-val is-gold">{fmtStat(primaryDpsVal)}</strong>
                    <span className="sheet-hero-sub" title={state.mainSkill.name}>
                      {state.mainSkill.name
                        ? translateGem(state.game, state.mainSkill.name).text
                        : t("스킬 미지정", "No main skill")}
                    </span>
                  </div>
                  <div className="sheet-hero-tile">
                    <span className="sheet-hero-label">Total EHP</span>
                    <strong className="sheet-hero-val is-good">{fmtStat(stats.TotalEHP)}</strong>
                    <span className="sheet-hero-sub">{t("(유효체력)", "(Effective HP)")}</span>
                  </div>
                </div>

                {/* 자원 게이지 (Life / ES / Mana / Spirit) */}
                <div className="sheet-section">
                  <div className="sheet-section-title">{t("자원 풀", "Resource Pools")}</div>
                  <div className="res-gauge">
                    <div className="res-gauge-head">
                      <span className="k">{t("생명력", "Life")}</span>
                      <span className="v" style={{ color: "var(--life)" }}>
                        {fmtInt(stats.LifeUnreserved)} / {fmtInt(stats.Life)}
                      </span>
                    </div>
                    <div className="res-gauge-track">
                      <div
                        className="res-gauge-fill fill-life"
                        style={{ width: `${pctBar(stats.LifeUnreserved, stats.Life)}%` }}
                      />
                    </div>
                  </div>

                  {Number(stats.EnergyShield ?? 0) > 0 && (
                    <div className="res-gauge">
                      <div className="res-gauge-head">
                        <span className="k">{t("에너지 보호막", "Energy Shield")}</span>
                        <span className="v" style={{ color: "var(--es)" }}>
                          {fmtInt(stats.EnergyShield)}
                        </span>
                      </div>
                      <div className="res-gauge-track">
                        <div className="res-gauge-fill fill-es" style={{ width: "100%" }} />
                      </div>
                    </div>
                  )}

                  <div className="res-gauge">
                    <div className="res-gauge-head">
                      <span className="k">{t("마나", "Mana")}</span>
                      <span className="v" style={{ color: "var(--mana)" }}>
                        {fmtInt(stats.ManaUnreserved)} / {fmtInt(stats.Mana)}
                      </span>
                    </div>
                    <div className="res-gauge-track">
                      <div
                        className="res-gauge-fill fill-mana"
                        style={{ width: `${pctBar(stats.ManaUnreserved, stats.Mana)}%` }}
                      />
                    </div>
                  </div>

                  {state.profile.hasSpirit && (
                    <div className="res-gauge">
                      <div className="res-gauge-head">
                        <span className="k">{t("정신력 (Spirit)", "Spirit")}</span>
                        <span className="v" style={{ color: "var(--spirit)" }}>
                          {fmtInt(stats.SpiritUnreserved)} / {fmtInt(stats.Spirit)}
                        </span>
                      </div>
                      <div className="res-gauge-track">
                        <div
                          className="res-gauge-fill fill-spirit"
                          style={{ width: `${pctBar(stats.SpiritUnreserved, stats.Spirit)}%` }}
                        />
                      </div>
                    </div>
                  )}
                </div>

                {/* 핵심 능력치 3칩 (힘 / 민첩 / 지능 + 요구치 부족 경고) */}
                <div className="sheet-attr-grid">
                  <div
                    className={`sheet-attr-chip tone-str ${reqStr > 0 && strVal < reqStr ? "is-short" : ""}`}
                    title={reqStr > 0 ? `Req Str: ${reqStr}` : "Strength"}
                  >
                    <span className="k">{t("힘", "STR")}</span>
                    <strong className="v">{fmtInt(strVal)}</strong>
                    {reqStr > 0 && strVal < reqStr && (
                      <span className="req-warn">/{fmtInt(reqStr)}</span>
                    )}
                  </div>
                  <div
                    className={`sheet-attr-chip tone-dex ${reqDex > 0 && dexVal < reqDex ? "is-short" : ""}`}
                    title={reqDex > 0 ? `Req Dex: ${reqDex}` : "Dexterity"}
                  >
                    <span className="k">{t("민첩", "DEX")}</span>
                    <strong className="v">{fmtInt(dexVal)}</strong>
                    {reqDex > 0 && dexVal < reqDex && (
                      <span className="req-warn">/{fmtInt(reqDex)}</span>
                    )}
                  </div>
                  <div
                    className={`sheet-attr-chip tone-int ${reqInt > 0 && intVal < reqInt ? "is-short" : ""}`}
                    title={reqInt > 0 ? `Req Int: ${reqInt}` : "Intelligence"}
                  >
                    <span className="k">{t("지능", "INT")}</span>
                    <strong className="v">{fmtInt(intVal)}</strong>
                    {reqInt > 0 && intVal < reqInt && (
                      <span className="req-warn">/{fmtInt(reqInt)}</span>
                    )}
                  </div>
                </div>

                {/* 저항 & 전투 요약 */}
                <div className="sheet-section">
                  <div className="sheet-section-title">{t("저항 & 전투 수치", "Resists & Combat")}</div>
                  <div className="resist-bar">
                    <div
                      className={`resist-chip ${fireRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--fire)" }}
                      title={t("화염 저항", "Fire Resist")}
                    >
                      {Math.round(fireRes)}%
                    </div>
                    <div
                      className={`resist-chip ${coldRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--cold)" }}
                      title={t("냉기 저항", "Cold Resist")}
                    >
                      {Math.round(coldRes)}%
                    </div>
                    <div
                      className={`resist-chip ${lightRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--lightning)" }}
                      title={t("번개 저항", "Lightning Resist")}
                    >
                      {Math.round(lightRes)}%
                    </div>
                    <div
                      className={`resist-chip ${chaosRes < 0 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--chaos)" }}
                      title={t("카오스 저항", "Chaos Resist")}
                    >
                      {Math.round(chaosRes)}%
                    </div>
                  </div>
                  <div className="sheet-mini-grid">
                    <div className="sheet-mini-row">
                      <span className="k">{t("속도", "Rate")}</span>
                      <span className="v">{fmtStat(stats.Speed)}/s</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{t("치명타", "Crit")}</span>
                      <span className="v">{fmtStat(stats.CritChance)}%</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{t("물리 Max", "Phys Max")}</span>
                      <span className="v">{fmtStat(stats.PhysicalMaximumHitTaken)}</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{t("원소 Max", "Ele Max")}</span>
                      <span className="v">{fmtStat(eleMaxHit)}</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{t("카오스 Max", "Chaos")}</span>
                      <span className="v">{fmtStat(stats.ChaosMaximumHitTaken)}</span>
                    </div>
                    {Number(stats.Armour ?? 0) > 0 && (
                      <div className="sheet-mini-row">
                        <span className="k">{t("방어도", "Armour")}</span>
                        <span className="v">{fmtStat(stats.Armour)}</span>
                      </div>
                    )}
                    {Number(stats.Evasion ?? 0) > 0 && (
                      <div className="sheet-mini-row">
                        <span className="k">{t("회피", "Evasion")}</span>
                        <span className="v">{fmtStat(stats.Evasion)}</span>
                      </div>
                    )}
                  </div>
                </div>

                {/* 패시브 & PoE2 무기 세트 포인트 */}
                <div className="sheet-section">
                  <div className="sheet-section-title">{t("패시브 포인트", "Passive Points")}</div>
                  <div
                    className="stat-row"
                    title={
                      state.game === "poe2"
                        ? t(
                            "PoE2 총 소모 포인트 = 공용 패시브 + max(무기 세트 I, 무기 세트 II)",
                            "PoE2 total passives = Main + max(Weapon Set I, Weapon Set II)",
                          )
                        : undefined
                    }
                  >
                    <span className="k">{t("총 패시브 / 전직", "Total / Asc.")}</span>
                    <span className="v">
                      {state.tree.points.used}/{state.tree.points.available} ·{" "}
                      {state.tree.points.ascendancyUsed}/{state.tree.points.ascendancyAvailable}
                    </span>
                  </div>
                  {state.game === "poe2" &&
                    (() => {
                      const ws1 = state.tree.points.weaponSet1Used ?? 0;
                      const ws2 = state.tree.points.weaponSet2Used ?? 0;
                      const wsMax = state.tree.points.weaponSetAvailable ?? 24;
                      const normalUsed =
                        state.tree.points.normalUsed ??
                        Math.max(0, (state.tree.points.used ?? 0) - Math.max(ws1, ws2));
                      const activeWs = state.tree.activeWeaponSet ?? 1;
                      const freePairDiff = Math.abs(ws1 - ws2);
                      const freePairSet = ws1 > ws2 ? 2 : 1;
                      return (
                        <div className="sidebar-ws-box">
                          <div className="stat-row" style={{ marginBottom: 5 }}>
                            <span className="k">{t("공용 패시브", "Main Passives")}</span>
                            <span className="v">{normalUsed}</span>
                          </div>
                          <div className="sidebar-ws-row">
                            <button
                              type="button"
                              disabled={busy}
                              className={`sidebar-ws-pill ws-1 ${activeWs === 1 ? "is-active" : ""} ${ws1 > wsMax ? "is-over" : ""}`}
                              onClick={() => {
                                handleChangeAllocMode(1);
                                setActiveTab("tree");
                              }}
                              title={t(
                                "클릭 시 무기 세트 I 활성화 및 빨간색 패시브 할당 모드로 전환",
                                "Activate Weapon Set I & switch tree to Weapon Set I mode",
                              )}
                            >
                              <span>{t("무기 I", "Set I")}</span>
                              <strong>
                                {ws1}/{wsMax}
                              </strong>
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              className={`sidebar-ws-pill ws-2 ${activeWs === 2 ? "is-active" : ""} ${ws2 > wsMax ? "is-over" : ""}`}
                              onClick={() => {
                                handleChangeAllocMode(2);
                                setActiveTab("tree");
                              }}
                              title={t(
                                "클릭 시 무기 세트 II 활성화 및 초록색 패시브 할당 모드로 전환",
                                "Activate Weapon Set II & switch tree to Weapon Set II mode",
                              )}
                            >
                              <span>{t("무기 II", "Set II")}</span>
                              <strong>
                                {ws2}/{wsMax}
                              </strong>
                            </button>
                          </div>
                          {freePairDiff > 0 && (
                            <div className="sidebar-ws-hint">
                              {t(
                                `무기 ${freePairSet === 1 ? "I" : "II"}에 ${freePairDiff}pt 추가 소모 없이 배분 가능`,
                                `${freePairDiff} paired pts free for Set ${freePairSet === 1 ? "I" : "II"}`,
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })()}
                </div>

                {/* 차단 경고가 있을 때만 컴팩트 알림 표시 */}
                {state.warnings.blocking.length > 0 && (
                  <div className="sheet-blocking-box">
                    {state.warnings.blocking.slice(0, 2).map((w, i) => (
                      <div key={i} title={isKo ? w : undefined}>
                        •{" "}
                        {isKo
                          ? translatePobWarning(w, {
                              game: state.game,
                              translateGem,
                              translateItemName,
                              translateStatLine,
                            })
                          : w}
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </aside>

          {/* 우측 메인 콘텐츠 (패시브 트리는 100% 풀블리드) */}
          <main className="main-area">
            <div className={`tab-body ${activeTab === "tree" ? "no-pad" : ""}`}>
              {activeTab === "tree" && (
                <TreeCompareStudio
                  state={state}
                  catalogue={activeCatalogue}
                  treeLayout={treeLayout}
                  recJob={recJob}
                  diffVariant={diffVariant}
                  sinOverlay={sinOverlay}
                  sinHighlight={sinHighlight}
                  allocMode={allocMode}
                  advisorOpen={advisorOpen}
                  busy={busy}
                  onChangeAllocMode={handleChangeAllocMode}
                  onChangeAdvisorOpen={setAdvisorOpen}
                  onSelectDiffVariant={setDiffVariant}
                  onToggleSinOverlay={() =>
                    setSinOverlay((prev) => (prev ? { ...prev, visible: !prev.visible } : null))
                  }
                  onClearSinOverlay={() => setSinOverlay(null)}
                  onClearSinHighlight={() => setSinHighlight(null)}
                  onStartRecommend={(opts) => void handleStartRecommend(opts)}
                  onOpenVariant={(v) => void handleOpenVariant(v)}
                  onToggleNode={(n, alloc, opts) => void handleToggleNode(n, alloc, opts)}
                  onOpenItemSlot={(slotName) => {
                    setPendingItemSlot(slotName);
                    setActiveTab("items");
                  }}
                  onChangeCharacter={(patch, allocId) =>
                    void handleChangeCharacter(patch, allocId)
                  }
                />
              )}

              {activeTab === "skills" && (
                <SkillsTab
                  state={state}
                  catalogue={activeCatalogue}
                  busy={busy}
                  onUpdateSkills={(groups, mainGroup) => {
                    setBusy(true);
                    setBannerError(null);
                    void api
                      .updateSkills(state.sessionId, { groups, mainSocketGroup: mainGroup })
                      .then(setState)
                      .catch((e) => setBannerError(String(e)))
                      .finally(() => setBusy(false));
                  }}
                  onPatchGem={(body) => {
                    setBusy(true);
                    setBannerError(null);
                    void api
                      .patchSkillGem(state.sessionId, body)
                      .then(setState)
                      .catch((e) => setBannerError(String(e)))
                      .finally(() => setBusy(false));
                  }}
                />
              )}

              {activeTab === "items" && (
                <ItemsTab
                  state={state}
                  busy={busy}
                  initialSlot={pendingItemSlot}
                  onConsumeInitialSlot={() => setPendingItemSlot(null)}
                  onFocusTreeNode={(nodeId) => {
                    setSinHighlight({ ids: [nodeId], seq: Date.now() });
                    setActiveTab("tree");
                  }}
                  onRefreshState={setState}
                  onChangeWeaponSet={(ws) => void handleChangeCharacter({ activeWeaponSet: ws })}
                  onError={setBannerError}
                />
              )}

              {activeTab === "config" && (
                <ConfigTab
                  state={state}
                  catalogue={activeCatalogue}
                  busy={busy}
                  onUpdateConfig={handleUpdateConfig}
                />
              )}

              {activeTab === "calcs" && <CalcsDiagnoseTab state={state} />}
            </div>
          </main>
        </div>
      )}

      {state && (
        <SinAdvisorWidget
          state={state}
          treeLayout={treeLayout}
          advisorOpen={advisorOpen && activeTab === "tree"}
          busy={busy}
          onApplyRecommendation={handleApplySinRecommendation}
          onFocusTreeNodes={handleFocusSinTreeNodes}
          onUpdateSinOverlay={setSinOverlay}
        />
      )}

      {importModalMode && (
        <ImportPanel
          gamesAvailable={gamesAvailable}
          initialMode={importModalMode}
          onLoaded={handleLoaded}
          onClose={() => setImportModalMode(null)}
        />
      )}

      {exportModal && (
        <div className="modal-backdrop" onClick={() => setExportModal(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ color: "var(--gold)", fontSize: 15 }}>
                {t("PoB 공유코드 / XML 내보내기", "Export PoB Code / XML")}
              </strong>
              <button className="btn btn-sm" onClick={() => setExportModal(null)}>
                {t("닫기", "Close")}
              </button>
            </div>
            <textarea className="textarea-field" readOnly value={exportModal.code} />
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button
                className="btn btn-gold btn-sm"
                onClick={async () => {
                  await navigator.clipboard.writeText(exportModal.code);
                  setCopiedExport(true);
                }}
              >
                {copiedExport ? <Check size={14} /> : <Copy size={14} />}
                {copiedExport
                  ? t("복사 완료", "Copied")
                  : t("공유코드 복사", "Copy Share Code")}
              </button>
              <button
                className="btn btn-sm"
                onClick={() => {
                  const blob = new Blob([exportModal.xml], { type: "application/xml" });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = exportModal.filename;
                  a.click();
                  URL.revokeObjectURL(url);
                }}
              >
                <Download size={14} /> {exportModal.filename} {t("다운로드", "Download")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
