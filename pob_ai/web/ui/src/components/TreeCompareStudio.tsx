// 풀블리드 패시브 트리 스튜디오 + 우측 슬라이드오버 빌드 어드바이저 드로어 & Diff HUD

import React, { useRef, useState } from "react";
import { Maximize2, Minimize2, X } from "lucide-react";
import { BRAND_NAME } from "../brand";
import { useI18n } from "../i18n";
import { PoeAtlasOracleIcon } from "./PoeIcons";
import type {
  BuildState,
  RecommendJobSnapshot,
  RecommendRequestOptions,
  PresetScope,
  SelectPresetRequest,
  ServerCapacity,
  SinTreeOverlay,
  TreeLayout,
  TreeLayoutNode,
  TreeSyncStatus,
  VariantResult,
  WeaponSetAllocMode,
  WeaponSetNumber,
} from "../types";
import { PassiveTreeCanvas } from "./PassiveTreeCanvas";
import { RecommendCompareView } from "./RecommendCompareView";

interface Props {
  state: BuildState;
  visible: boolean;
  treeLayout: TreeLayout | null;
  recJob: RecommendJobSnapshot | null;
  recError?: string | null;
  serverCapacity?: ServerCapacity | null;
  onClearRecError?: () => void;
  diffVariant: VariantResult | null;
  sinOverlay?: SinTreeOverlay | null;
  sinHighlight?: { ids: number[]; seq: number } | null;
  allocMode: WeaponSetAllocMode;
  advisorOpen: boolean;
  busy: boolean;
  onChangeAllocMode: (mode: WeaponSetAllocMode) => void;
  onChangeAdvisorOpen: (open: boolean) => void;
  onSelectDiffVariant: (variant: VariantResult | null) => void;
  onToggleSinOverlay?: () => void;
  onClearSinOverlay?: () => void;
  onClearSinHighlight?: () => void;
  onStartRecommend: (opts: RecommendRequestOptions) => void;
  onOpenVariant: (variant: VariantResult) => void;
  onToggleNode: (
    node: TreeLayoutNode,
    currentlyAllocated: boolean,
    opts?: {
      attribute?: string;
      attributeIndex?: number;
      weaponSet?: WeaponSetAllocMode;
      masteryEffect?: number;
      variantEffect?: number;
    },
  ) => void;
  onOpenItemSlot?: (slotName: string) => void;
  onRefreshState?: (next: BuildState) => void;
  onError?: (msg: string) => void;
  onChangeCharacter: (
    patch: {
      className?: string;
      ascendancy?: string;
      bloodline?: string;
      level?: number;
      activeWeaponSet?: WeaponSetNumber;
    },
    thenAllocateNodeId?: number,
  ) => void;
  onUndo?: () => void;
  onRedo?: () => void;
  onSelectPreset?: (body: SelectPresetRequest) => void;
  onOpenPresetManager?: (scope: PresetScope) => void;
  onUpdateConfig?: (body: { values: Record<string, unknown> }) => Promise<unknown> | void;
  onExportBuildPlanner?: () => void;
  exportingBuildFile?: boolean;
  treeSyncStatus?: TreeSyncStatus;
  pickNodeMode?: boolean;
  onPickNode?: (node: TreeLayoutNode) => void;
}

export const TreeCompareStudio: React.FC<Props> = ({
  state,
  visible,
  treeLayout,
  recJob,
  recError,
  serverCapacity,
  onClearRecError,
  diffVariant,
  sinOverlay,
  sinHighlight,
  allocMode,
  advisorOpen,
  busy,
  onChangeAllocMode,
  onChangeAdvisorOpen,
  onSelectDiffVariant,
  onToggleSinOverlay,
  onClearSinOverlay,
  onClearSinHighlight,
  onStartRecommend,
  onOpenVariant,
  onToggleNode,
  onOpenItemSlot,
  onRefreshState,
  onError,
  onChangeCharacter,
  onUndo,
  onRedo,
  onSelectPreset,
  onOpenPresetManager,
  onUpdateConfig,
  onExportBuildPlanner,
  exportingBuildFile,
  treeSyncStatus,
  pickNodeMode,
  onPickNode,
}) => {
  const { t } = useI18n();
  const [advisorWide, setAdvisorWide] = useState(false);
  const [focusDiffSignal, setFocusDiffSignal] = useState(0);

  const handleFocusTreeDiff = (variant: VariantResult) => {
    onSelectDiffVariant(variant);
    if (advisorWide) {
      setAdvisorWide(false);
    }
    // 모바일에서는 풀스크린 추천 시트를 닫아 패시브 트리 겹쳐보기를 바로 확인
    if (typeof window !== "undefined" && window.innerWidth <= 860) {
      onChangeAdvisorOpen(false);
    }
    setFocusDiffSignal((s) => s + 1);
  };

  const hasResult = Boolean(recJob?.result);
  // 새 BuildState 객체가 내려올 때마다 증가하는 세대 카운터로 툴팁 변화량 캐시를 확실하게 무효화
  const stateGenRef = useRef(0);
  const lastStateRef = useRef(state);
  if (lastStateRef.current !== state) {
    lastStateRef.current = state;
    stateGenRef.current += 1;
  }
  const deltaSignature = `${state.sessionId}:${stateGenRef.current}:${allocMode}`;
  const sinAddCount = sinOverlay
    ? sinOverlay.addIds.filter((id) => !state.tree.allocatedIds.includes(id)).length
    : 0;
  const sinRefundCount = sinOverlay
    ? sinOverlay.refundIds.filter((id) => state.tree.allocatedIds.includes(id)).length
    : 0;
  const hasSinOverlay = sinAddCount > 0 || sinRefundCount > 0;
  const overlayActive = Boolean(diffVariant) || Boolean(hasSinOverlay && sinOverlay?.visible);

  return (
    <div className="studio-shell">
      {/* 풀블리드 패시브 트리 영역 (100% 캔버스 + 플로팅 HUD) */}
      <section className="studio-tree-pane">
        <PassiveTreeCanvas
          visible={visible}
          buildState={state}
          sessionId={state.sessionId}
          deltaSignature={deltaSignature}
          layout={treeLayout}
          allocatedIds={state.tree.allocatedIds}
          slots={state.slots}
          weaponSets={state.tree.weaponSets}
          dormantWeaponSets={state.tree.dormantWeaponSets}
          attributeChoices={state.tree.attributeChoices}
          variantChoices={state.tree.variantChoices}
          masterySelections={state.tree.masterySelections}
          activeWeaponSet={state.summary.activeWeaponSet ?? state.tree.activeWeaponSet}
          weaponSetCount={state.summary.weaponSetCount ?? state.tree.weaponSetCount}
          allocMode={allocMode}
          onChangeAllocMode={onChangeAllocMode}
          treePoints={state.tree.points}
          selectedClass={state.summary.className}
          selectedAscendancy={state.summary.ascendClassName}
          secondaryAscendancy={state.summary.secondaryAscendClassName}
          hasBloodline={state.profile.hasBloodline}
          level={state.summary.level}
          diffVariant={diffVariant}
          focusDiffSignal={focusDiffSignal}
          sinOverlay={sinOverlay}
          sinHighlight={sinHighlight}
          onClearSinHighlight={onClearSinHighlight}
          busy={busy}
          onToggleNode={onToggleNode}
          onOpenItemSlot={onOpenItemSlot}
          onRefreshState={onRefreshState}
          onError={onError}
          onChangeCharacter={onChangeCharacter}
          history={state.history}
          onUndo={onUndo}
          onRedo={onRedo}
          presets={state.presets}
          onSelectPreset={onSelectPreset}
          onOpenPresetManager={onOpenPresetManager}
          configValues={state.config?.values}
          onUpdateConfig={onUpdateConfig}
          onExportBuildPlanner={onExportBuildPlanner}
          exportingBuildFile={exportingBuildFile}
          treeSyncStatus={treeSyncStatus}
          pickNodeMode={pickNodeMode}
          onPickNode={onPickNode}
        />

        {/* 추천 결과 또는 씬 추천 오버레이가 있을 때 우측 상단 플로팅 겹쳐보기 컨트롤 + 색상 범례 */}
        {(hasResult || hasSinOverlay) && (!advisorOpen || !advisorWide) && (
          <div
            className="tree-diff-hud-wrap"
            style={advisorOpen ? { right: "min(488px, 47vw)" } : undefined}
          >
            <div className="tree-diff-hud">
              {(hasResult || hasSinOverlay) && (
                <button
                  type="button"
                  className={`hud-chip ${!diffVariant && !(hasSinOverlay && sinOverlay?.visible) ? "active" : ""}`}
                  onClick={() => {
                    onSelectDiffVariant(null);
                    onClearSinOverlay?.();
                  }}
                  title={t("추천·씬 비교 오버레이를 모두 끄고 현재 노드만 보기", "Hide all overlays and show current nodes only")}
                >
                  {t("현재만", "Current")}
                </button>
              )}
              {hasResult && recJob?.result && (
                <>
                  {recJob.result.variants.map((v) => {
                    const badge =
                      recJob.result?.mode === "single" && recJob.result?.direction
                        ? recJob.result.direction.toUpperCase()
                        : v.id.toUpperCase();
                    return (
                      <button
                        key={v.id}
                        type="button"
                        className={`hud-chip ${diffVariant?.id === v.id ? "active is-overlay-on" : ""}`}
                        onClick={() => handleFocusTreeDiff(v)}
                        title={t(
                          "현재 노드를 유지한 채 추천 노드를 시안 색상으로 겹쳐 표시",
                          "Keep current nodes and overlay recommended nodes in cyan",
                        )}
                      >
                        <span>
                          {t("겹쳐보기", "Overlay")} · {badge}
                        </span>
                        <span className="diff-add">
                          +{v.changes?.tree?.allocated?.length ?? 0}
                        </span>
                        <span className="diff-rem">
                          -{v.changes?.tree?.refunded?.length ?? 0}
                        </span>
                      </button>
                    );
                  })}
                </>
              )}

              {hasSinOverlay && sinOverlay && (
                <div className="sin-overlay-pill-group">
                  <button
                    type="button"
                    className={`hud-chip sin-overlay-chip ${sinOverlay.visible ? "active" : ""}`}
                    onClick={onToggleSinOverlay}
                    title={t(
                      "현재 노드를 유지한 채 씬 추천 노드를 시안 색상으로 겹쳐보기 켜기/끄기",
                      "Toggle Sin recommended nodes overlay on current tree",
                    )}
                  >
                    <span>{t("씬 추천 겹쳐보기", "Sin Overlay")}</span>
                    {sinAddCount > 0 && <span className="diff-add">+{sinAddCount}</span>}
                    {sinRefundCount > 0 && <span className="diff-rem">-{sinRefundCount}</span>}
                  </button>
                  {onClearSinOverlay && (
                    <button
                      type="button"
                      className="hud-icon-btn sin-overlay-clear-btn"
                      title={t("씬 추천 오버레이 지우기", "Clear Sin recommendation overlay")}
                      onClick={onClearSinOverlay}
                    >
                      <X size={11} />
                    </button>
                  )}
                </div>
              )}
            </div>

            {overlayActive && (
              <div className="tree-overlay-legend" aria-label={t("노드 색상 범례", "Node color legend")}>
                <span className="legend-item">
                  <i className="legend-dot is-current" />
                  {t("현재 노드 유지", "Current")}
                </span>
                <span className="legend-item">
                  <i className="legend-dot is-add" />
                  {t("추천 추가", "Recommended")}
                </span>
                <span className="legend-item">
                  <i className="legend-dot is-refund" />
                  {t("회수 제안", "Refund")}
                </span>
              </div>
            )}
          </div>
        )}
      </section>

      {/* 우측 슬라이드오버 빌드 어드바이저 드로어 */}
      {advisorOpen && (
        <aside className={`advisor-drawer ${advisorWide ? "is-wide" : ""}`}>
          <div className="advisor-drawer-head">
            <div className="advisor-drawer-title">
              <PoeAtlasOracleIcon size={15} color="var(--gold)" />
              <span>{t(`${BRAND_NAME} · PoB 실측 추천`, `${BRAND_NAME} · PoB-Measured`)}</span>
            </div>
            <div className="advisor-drawer-actions topbar-icon-group">
              <button
                type="button"
                className="topbar-icon-btn advisor-expand-desktop-only"
                title={
                  advisorWide
                    ? t("트리와 함께 보기", "Side-by-side with tree")
                    : t("추천 분석 전체 화면으로 보기", "Expand advisor panel")
                }
                onClick={() => setAdvisorWide((w) => !w)}
              >
                {advisorWide ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
              </button>
              <button
                type="button"
                className="topbar-icon-btn"
                title={t("추천 패널 닫기", "Close advisor")}
                onClick={() => onChangeAdvisorOpen(false)}
              >
                <X size={14} />
              </button>
            </div>
          </div>

          <div className="advisor-drawer-body">
            <RecommendCompareView
              sessionName={state.summary.name}
              game={state.game}
              job={recJob}
              startError={recError}
              serverCapacity={serverCapacity}
              onDismissStartError={onClearRecError}
              compact={!advisorWide}
              selectedVariantId={diffVariant?.id ?? null}
              onSelectVariant={handleFocusTreeDiff}
              onStartRecommend={onStartRecommend}
              onOpenVariant={onOpenVariant}
              onShowTreeDiff={handleFocusTreeDiff}
            />
          </div>
        </aside>
      )}
    </div>
  );
};
