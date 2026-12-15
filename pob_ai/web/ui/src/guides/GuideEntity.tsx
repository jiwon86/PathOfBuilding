import {
  useEffect, useLayoutEffect, useMemo, useRef, useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { Gem, Network, X } from "lucide-react";
import { api, formatApiError } from "../api";
import { usePoeKeywords } from "../components/PoeKeywords";
import { PoeGemTooltip, PoeItemTooltip, PoePassiveTooltip, PoeRuneTooltip } from "../components/PoeTooltip";
import { indexPath, readIndex, useDbDetail, useDbResource } from "../db/data";
import { facetLabel } from "../db/rows";
import type { DbCategory, DbIndex } from "../db/types";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type {
  GameId, GemEntry, SkillGroup, SlotEntry, TreeAssetManifest, TreeLayout, TreeLayoutNode,
} from "../types";
import { guideApi } from "./api";
import type { GuideStageSnapshot } from "./types";
import "./guide-entities.css";

// 같은 문서의 문단·피커가 참조하는 공개 DB는 한 번만 읽는다. 실패한 요청은 재시도할 수 있다.
const indexRequests = new Map<GameId, Promise<DbIndex>>();
const manifestRequests = new Map<string, Promise<TreeAssetManifest>>();

export function useGuideIndex(game: GameId | null | undefined, enabled: boolean) {
  return useDbResource(game && enabled ? indexPath(game) : null, () => {
    const cached = indexRequests.get(game!);
    if (cached) return cached;
    const request = readIndex(game!, new AbortController().signal).catch(error => {
      indexRequests.delete(game!);
      throw error;
    });
    indexRequests.set(game!, request);
    return request;
  });
}

export function useGuideAssets(game: GameId | null | undefined, version?: string) {
  const key = game && version ? `${game}/${version}` : null;
  return useDbResource(key, () => {
    const cached = manifestRequests.get(key!);
    if (cached) return cached;
    const request = api.treeAssetsManifest(game!, version!).catch(error => {
      manifestRequests.delete(key!);
      throw error;
    });
    manifestRequests.set(key!, request);
    return request;
  });
}

export interface UseGuideLanguageOptions {
  /** 영어 UI에서도 한글 엔티티 검색이 필요한 피커 등에서는 한국어 팩을 선행 로드한다. */
  alwaysLoadPack?: boolean;
}

export function useGuideLanguage(
  game: GameId | null | undefined,
  options?: UseGuideLanguageOptions,
) {
  const { isKo } = useI18n();
  const language = useGameI18n();
  const { ensurePack } = language;
  const { ensureKeywords } = usePoeKeywords();
  const alwaysLoadPack = Boolean(options?.alwaysLoadPack);
  useEffect(() => {
    // 게임이 확정되기 전에는 기본 게임(PoE 2) 사전·키워드를 미리 받지 않는다.
    if (!game) return;
    if (isKo || alwaysLoadPack) void ensurePack(game);
    if (game === "poe2") ensureKeywords(game);
  }, [game, isKo, alwaysLoadPack, ensurePack, ensureKeywords]);
  return language;
}

// 공개 독자는 세션·일반 트리 API를 사용하지 않는다. 작성 중에는 에디터가 가진 레이아웃을 그대로 쓴다.
export function useGuideTree(
  game: GameId | null | undefined, guideId?: string, version?: string, supplied?: TreeLayout | null,
) {
  const { t } = useI18n();
  const existing =
    game && supplied?.game === game && (!version || supplied.treeVersion === version) ? supplied : undefined;
  const key = !existing && game && guideId && version ? JSON.stringify([game, guideId, version]) : null;
  const resource = useDbResource(key, async () => {
    const data = await guideApi.getTreeLayout(guideId!, version!);
    if (data.game !== game || data.treeVersion !== version || !Array.isArray(data.nodes)) {
      throw new Error(t("공략의 트리 버전이 일치하지 않습니다.", "This tree does not match the guide version."));
    }
    return data;
  });
  return { ...resource, data: existing ?? resource.data };
}

export function stageNode(node: TreeLayoutNode, snapshot: GuideStageSnapshot): TreeLayoutNode {
  const variants = node.switchableOptions;
  const choice = variants?.[snapshot.className] ?? variants?.[snapshot.ascendancy];
  if (!choice) return node;
  return {
    ...node,
    name: choice.name,
    stats: choice.stats,
    icon: choice.icon ?? node.icon,
    activeIcon: choice.icon ?? node.activeIcon,
    inactiveIcon: choice.icon ?? node.inactiveIcon,
    variantId: choice.id,
  };
}

export function mainGroupGem(group: SkillGroup) {
  const active = group.gems.filter(gem => !gem.support);
  return active[group.mainActiveSkill - 1] ?? active[0] ?? group.gems[0];
}

export function GuideIcon({ icon, node, assets, size = 18 }: {
  icon?: string | null;
  node?: TreeLayoutNode;
  assets?: TreeAssetManifest;
  size?: number;
}) {
  if (icon) return <img src={icon} alt="" width={size} height={size} loading="lazy" />;
  const key = node?.iconKey ?? node?.icon;
  const sprite = key ? assets?.icons[key] : undefined;
  const rect = sprite?.active ?? sprite?.inactive ?? sprite?.connected;
  const sheet = assets && rect && api.treeAssetSheetUrl(assets, rect.sheet);
  if (rect && sheet) {
    return (
      <svg aria-hidden="true" width={size} height={size} viewBox={[rect.x, rect.y, rect.w, rect.h].join(" ")}>
        <image href={sheet} />
      </svg>
    );
  }
  const Icon = node ? Network : Gem;
  return <Icon aria-hidden="true" size={size} />;
}

export function GuideSlotTooltip({ game, slot }: { game: GameId; slot: SlotEntry }) {
  return slot.item ? (
    <PoeItemTooltip game={game} item={slot.item} slotName={slot.name} slotInactive={!slot.active} floating />
  ) : null;
}

export function GuideGemTooltip({ game, gem }: { game: GameId; gem: GemEntry }) {
  const { t } = useI18n();
  return gem.tooltip ? <PoeGemTooltip game={game} tooltip={gem.tooltip} iconUrl={gem.iconUrl} floating /> : (
    <div className="guide-preview-note">
      <strong>{gem.name}</strong>
      <span>{t("레벨", "Level")} {gem.level} · {t("퀄리티", "Quality")} {gem.quality}%</span>
      <span>{gem.error || t("저장된 상세 설명이 없습니다.", "This snapshot has no detailed tooltip.")}</span>
    </div>
  );
}

export function GuideDbTooltip({ game, category, id }: {
  game: GameId; category: Exclude<DbCategory, "passives">; id: string;
}) {
  const { t, isKo } = useI18n();
  const detail = useDbDetail(game, category, id);
  if (detail.error != null) return <span className="guide-preview-note">{formatApiError(detail.error, isKo)}</span>;
  const data = detail.data;
  if (!data) return <span role="status" className="guide-preview-note">{t("상세 정보 로딩 중…", "Loading details…")}</span>;
  if (data.category === "gems") {
    return <PoeGemTooltip floating game={game} tooltip={data.value.tooltip} iconUrl={data.value.iconUrl} />;
  }
  if (data.category === "items" || data.value.item) {
    return <PoeItemTooltip floating game={game} item={data.value.item!} />;
  }
  const entry = data.value;
  const slot = entry.slotOrder?.[0] ?? Object.keys(entry.runeBySlot ?? {})[0];
  const meta = entry.runeBySlot?.[slot];
  return meta ? (
    <PoeRuneTooltip floating game={game} name={entry.name} meta={meta} iconUrl={entry.iconUrl}
      slotLabel={facetLabel("slot", slot, game, isKo)} />
  ) : <span className="guide-preview-note">{t("적용 부위 정보가 없습니다.", "No slot data available.")}</span>;
}

interface GuideEntityButtonProps {
  children: ReactNode;
  preview: ReactNode;
  className?: string;
  onActivate?: () => void;
  label?: string;
}

// 호버와 키보드 포커스는 임시 미리보기, 클릭/터치는 고정 카드 또는 공략 위치 이동이다.
export function GuideEntityButton({ children, preview, className, onActivate, label }: GuideEntityButtonProps) {
  const { t } = useI18n();
  const { hasOpenPopupsRef } = usePoeKeywords();
  const anchor = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const [mode, setMode] = useState<"hover" | "pinned" | null>(null);
  const clearTimer = () => window.clearTimeout(timer.current);
  const close = () => {
    clearTimer();
    setMode(null);
  };
  useEffect(() => clearTimer, []);

  useLayoutEffect(() => {
    const box = popup.current;
    const button = anchor.current;
    if (!mode || !box || !button) return;
    const place = () => {
      const rect = button.getBoundingClientRect();
      const width = box.offsetWidth;
      const height = box.offsetHeight;
      const pad = 10;
      const right = rect.right + pad;
      const left = rect.left - width - pad;
      const below = rect.bottom + pad;
      const fitsSide = right + width <= innerWidth - pad || left >= pad;
      const x = right + width <= innerWidth - pad ? right : left;
      const y = fitsSide ? rect.top : below + height <= innerHeight - pad ? below : rect.top - height - pad;
      box.style.left = Math.max(pad, Math.min(x, innerWidth - width - pad)) + "px";
      box.style.top = Math.max(pad, Math.min(y, innerHeight - height - pad)) + "px";
    };
    const outside = (event: Event) => {
      const target = event.target;
      if (hasOpenPopupsRef.current || (target instanceof Node && (box.contains(target) || button.contains(target)))) return;
      close();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !hasOpenPopupsRef.current) close();
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(box);
    window.addEventListener("keydown", escape);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", outside, true);
    window.addEventListener("pointerdown", outside, true);
    window.addEventListener("focusin", outside, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("keydown", escape);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", outside, true);
      window.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("focusin", outside, true);
    };
  }, [mode, hasOpenPopupsRef]);

  const hideLater = () => {
    clearTimer();
    if (mode === "hover") timer.current = window.setTimeout(close, 180);
  };
  return (
    <>
      <button
        ref={anchor} type="button" className={className} aria-label={label}
        aria-expanded={onActivate ? undefined : mode === "pinned"}
        onPointerEnter={event => {
          if (event.pointerType === "touch" || mode === "pinned") return;
          clearTimer();
          timer.current = window.setTimeout(() => setMode("hover"), 110);
        }}
        onPointerLeave={hideLater}
        onFocus={event => {
          if (event.currentTarget.matches(":focus-visible")) setMode("hover");
        }}
        onBlur={hideLater}
        onClick={() => {
          clearTimer();
          if (onActivate) {
            close();
            onActivate();
          } else {
            setMode(mode === "pinned" ? null : "pinned");
          }
        }}
      >
        {children}
      </button>
      {mode && createPortal(
        <div className="guide-entity-preview" ref={popup} onPointerEnter={clearTimer} onPointerLeave={hideLater}>
          {mode === "pinned" && (
            <button className="guide-preview-close" type="button" aria-label={t("상세 닫기", "Close details")} onClick={close}>
              <X size={16} />
            </button>
          )}
          {preview}
        </div>,
        document.body,
      )}
    </>
  );
}

interface ChipProps {
  name: string;
  icon?: string | null;
  tone?: string;
  preview: ReactNode;
  onActivate?: () => void;
  node?: TreeLayoutNode;
  assets?: TreeAssetManifest;
}

export function GuideChip({ name, icon, tone, preview, onActivate, node, assets }: ChipProps) {
  return (
    <GuideEntityButton className={"guide-chip tone-" + (tone ?? "normal").toLowerCase()}
      preview={preview} onActivate={onActivate}>
      <GuideIcon icon={icon} node={node} assets={assets} />
      <span>{name}</span>
    </GuideEntityButton>
  );
}

export function GuidePassiveChip({ game, nodeId, version, guideId, snapshot, treeLayout, onActivate }: {
  game: GameId;
  nodeId: number;
  version?: string;
  guideId?: string;
  snapshot?: GuideStageSnapshot;
  treeLayout?: TreeLayout | null;
  onActivate?: () => void;
}) {
  const { t } = useI18n();
  const { translateNode } = useGuideLanguage(game);
  const tree = useGuideTree(game, guideId, version, treeLayout);
  const assets = useGuideAssets(game, tree.data?.treeVersion);
  const modified = snapshot?.tree.modifiedNodes?.[nodeId];
  const node = useMemo(() => {
    const found = snapshot?.tree.dynamicNodes?.[nodeId] ?? tree.data?.nodes.find(n => n.id === nodeId);
    if (!found) return;
    if (!snapshot) return found;
    const base = stageNode(found, snapshot);
    const variantChoice = snapshot.tree.variantChoices?.[nodeId];
    const choice = variantChoice ?? snapshot.tree.attributeChoices?.[nodeId];
    return {
      ...base,
      name: modified?.name ?? choice?.name ?? base.name,
      stats: modified?.stats ?? choice?.stats ?? base.stats,
      icon: choice?.icon ?? base.icon,
      variantEffect: variantChoice?.effectId ?? base.variantEffect,
    };
  }, [snapshot, tree.data, nodeId, modified]);
  const label = t("패시브", "Passive") + " #" + nodeId;
  if (!node && tree.error != null) {
    return <button type="button" className="guide-ref-retry" onClick={tree.retry}>{label} · {t("다시 시도", "Retry")}</button>;
  }
  if (!node) return <span className="guide-ref-missing">{label}{tree.loading ? "…" : t(" (참조 없음)", " (unavailable)")}</span>;
  return (
    <GuideChip name={translateNode(game, node).name.text} node={node} assets={assets.data}
      tone="passive" onActivate={onActivate}
      preview={<PoePassiveTooltip game={game} node={node} assets={assets.data}
        lineDiffs={modified?.stats?.map(text => ({ text }))} />} />
  );
}
