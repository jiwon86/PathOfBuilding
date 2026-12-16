// 부여 스킬 칩 호버 시 정적 DB(/api/db/{game}/gems/{id})에서 스킬 상세를 불러와
// 부모 패시브·아이템 툴팁 주변 4방향 비겹침 위치 또는 선택 패널·모바일 시트 내부에
// 컴팩트 인게임 스타일 PoeGemTooltip을 지연 렌더링하는 전역 호스트

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { formatApiError } from "../api";
import { useDbDetail } from "../db/data";
import { useI18n } from "../i18n";
import { lazyWithRecovery } from "../lazyWithRecovery";
import { computeNonOverlappingTooltipPos } from "../tooltipPosition";
import type { GameId } from "../types";
import { usePoeKeywords } from "./PoeKeywords";
import { SectionErrorBoundary } from "./SectionErrorBoundary";

// 초기 번들 스플리팅을 유지하기 위해 PoeGemTooltip은 스킬 상세 카드가 열릴 때만 지연 로드한다.
// 툴팁 청크 실패로 페이지 전체를 새로고침하면 작업 중 입력이 사라지므로, 이 카드 안에서만 실패를 알린다.
const LazyPoeGemTooltip = lazyWithRecovery(
  () => import("./PoeTooltip").then((m) => ({ default: m.PoeGemTooltip })),
  { reloadOnFail: false },
);

export interface SkillInspectPayload {
  game: GameId;
  skillId: string;
  skillNameEn: string;
  iconUrl?: string | null;
}

export interface SkillHoverPayload extends SkillInspectPayload {
  anchorEl: HTMLElement;
}

export type GrantedSkillChipMode = "hover" | "inline" | "disabled";

interface GrantedSkillChipModeContextValue {
  mode: GrantedSkillChipMode;
  onInspect?: (payload: SkillInspectPayload) => void;
}

const GrantedSkillChipModeContext = createContext<GrantedSkillChipModeContextValue>({
  mode: "hover",
});

export const GrantedSkillChipModeProvider: React.FC<{
  mode: GrantedSkillChipMode;
  onInspect?: (payload: SkillInspectPayload) => void;
  children: React.ReactNode;
}> = ({ mode, onInspect, children }) => {
  const value = useMemo<GrantedSkillChipModeContextValue>(
    () => ({ mode, onInspect }),
    [mode, onInspect],
  );
  return (
    <GrantedSkillChipModeContext.Provider value={value}>
      {children}
    </GrantedSkillChipModeContext.Provider>
  );
};

export function useGrantedSkillChipMode(): GrantedSkillChipModeContextValue {
  return useContext(GrantedSkillChipModeContext);
}

export interface GrantedSkillDetailCardProps extends SkillInspectPayload {
  floating?: boolean;
  compact?: boolean;
  className?: string;
}

export const GrantedSkillDetailCard: React.FC<GrantedSkillDetailCardProps> = ({
  game,
  skillId,
  skillNameEn,
  iconUrl,
  floating = false,
  compact = true,
  className,
}) => {
  const { isKo, t } = useI18n();
  const detail = useDbDetail(game, "gems", skillId);
  const gemData = detail.data?.category === "gems" ? detail.data.value : null;
  const unavailable = (
    <div className="poe-granted-skill-fallback is-error">
      {t("스킬 정보를 표시하지 못했습니다.", "Could not show skill details.")}
    </div>
  );

  const gemTooltip = gemData?.tooltip
    ? {
        ...gemData.tooltip,
        nameKo: gemData.tooltip.nameKo ?? gemData.nameKo ?? null,
        nameJa: gemData.tooltip.nameJa ?? gemData.nameJa ?? null,
      }
    : null;

  // 툴팁 렌더 실패는 이 카드 안에서 끝낸다. 빈 칸 대신 알림을 남겨 패널·모바일 시트가 비어 보이지 않게 한다.
  const content = gemTooltip ? (
    <SectionErrorBoundary name="granted-skill-tooltip" resetKey={skillId} fallback={unavailable}>
      <React.Suspense
        fallback={
          <div className="poe-granted-skill-fallback">
            {t("스킬 정보 불러오는 중…", "Loading skill info…")}
          </div>
        }
      >
        <LazyPoeGemTooltip
          floating={floating}
          compact={compact}
          game={game}
          tooltip={gemTooltip}
          iconUrl={gemData?.iconUrl ?? iconUrl}
        />
      </React.Suspense>
    </SectionErrorBoundary>
  ) : detail.error != null ? (
    <div className="poe-granted-skill-fallback is-error">
      {formatApiError(detail.error, isKo)}
    </div>
  ) : gemData ? (
    unavailable
  ) : (
    <div className="poe-granted-skill-fallback" role="status" aria-label={skillNameEn}>
      {t("스킬 상세 정보 불러오는 중…", "Loading skill details…")}
    </div>
  );

  return className ? <div className={className}>{content}</div> : content;
};

interface GrantedSkillTooltipContextValue {
  openSkillHover: (payload: SkillHoverPayload) => void;
  scheduleCloseSkillHover: () => void;
  cancelCloseSkillHover: () => void;
  closeSkillHoverImmediate: () => void;
}

const GrantedSkillTooltipContext = createContext<GrantedSkillTooltipContextValue>({
  openSkillHover: () => {},
  scheduleCloseSkillHover: () => {},
  cancelCloseSkillHover: () => {},
  closeSkillHoverImmediate: () => {},
});

const HOVER_OPEN_DELAY_MS = 150;
const HOVER_CLOSE_DELAY_MS = 140;
const VIEWPORT_PAD = 10;
const TOOLTIP_GAP = 10;

interface PortalProps {
  hover: SkillHoverPayload;
  onMouseEnter: () => void;
  onMouseLeave: () => void;
}

const GrantedSkillHoverPortal: React.FC<PortalProps> = ({
  hover,
  onMouseEnter,
  onMouseLeave,
}) => {
  const detail = useDbDetail(hover.game, "gems", hover.skillId);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const naturalWidthRef = useRef<number>(0);
  const [pos, setPos] = useState<{
    left: number;
    top: number;
    maxWidth?: number;
    maxHeight?: number;
    visible: boolean;
  }>({
    left: 0,
    top: 0,
    visible: false,
  });

  useLayoutEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    naturalWidthRef.current = 0;

    const position = () => {
      const anchorContainer =
        (hover.anchorEl.closest(
          ".poe-tooltip, .poe-choice-panel, .poe-choice-picker, .tree-mobile-inspect-sheet",
        ) as HTMLElement | null) ?? hover.anchorEl;
      if (!anchorContainer.isConnected) return;
      const anchor = anchorContainer.getBoundingClientRect();
      const rect = el.getBoundingClientRect();
      if (naturalWidthRef.current === 0 && rect.width > 0) {
        naturalWidthRef.current = rect.width;
      }
      const boxW = Math.max(rect.width, naturalWidthRef.current);
      const boxH = Math.max(rect.height, el.scrollHeight);

      const next = computeNonOverlappingTooltipPos(
        anchor,
        { width: boxW, height: boxH },
        { width: window.innerWidth, height: window.innerHeight },
        TOOLTIP_GAP,
        VIEWPORT_PAD,
      );

      setPos((prev) =>
        prev.visible &&
        prev.left === next.left &&
        prev.top === next.top &&
        prev.maxWidth === next.maxWidth &&
        prev.maxHeight === next.maxHeight
          ? prev
          : {
              left: next.left,
              top: next.top,
              maxWidth: next.maxWidth,
              maxHeight: next.maxHeight,
              visible: true,
            },
      );
    };

    const handleResize = () => {
      naturalWidthRef.current = 0;
      let cleared = false;
      setPos((prev) => {
        if (prev.maxWidth === undefined && prev.maxHeight === undefined) return prev;
        cleared = true;
        return { ...prev, maxWidth: undefined, maxHeight: undefined };
      });
      if (!cleared) {
        position();
      } else {
        window.requestAnimationFrame(position);
      }
    };

    position();
    const obs = typeof ResizeObserver !== "undefined" ? new ResizeObserver(position) : null;
    obs?.observe(el);
    window.addEventListener("resize", handleResize);
    return () => {
      obs?.disconnect();
      window.removeEventListener("resize", handleResize);
    };
  }, [hover.anchorEl, hover.skillId, detail.data, detail.loading, detail.error]);

  return createPortal(
    <div
      ref={boxRef}
      className="poe-granted-skill-portal"
      role="dialog"
      aria-label={hover.skillNameEn}
      style={{
        left: pos.left,
        top: pos.top,
        maxWidth: pos.maxWidth,
        maxHeight: pos.maxHeight,
        overflowY: pos.maxHeight !== undefined ? "auto" : undefined,
        visibility: pos.visible ? "visible" : "hidden",
      }}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      onPointerDown={(ev) => ev.stopPropagation()}
      onMouseDown={(ev) => ev.stopPropagation()}
      onClick={(ev) => ev.stopPropagation()}
    >
      <GrantedSkillDetailCard
        game={hover.game}
        skillId={hover.skillId}
        skillNameEn={hover.skillNameEn}
        iconUrl={hover.iconUrl}
        floating
        compact
      />
    </div>,
    document.body,
  );
};

export const GrantedSkillTooltipProvider: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => {
  const { setExternalHoverOpen } = usePoeKeywords();
  const [hover, setHover] = useState<SkillHoverPayload | null>(null);
  const hoverRef = useRef<SkillHoverPayload | null>(null);
  hoverRef.current = hover;
  const openTimerRef = useRef<number | null>(null);
  const closeTimerRef = useRef<number | null>(null);

  const cancelOpenSkillHover = useCallback(() => {
    if (openTimerRef.current !== null) {
      window.clearTimeout(openTimerRef.current);
      openTimerRef.current = null;
    }
  }, []);

  const cancelCloseSkillHover = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const closeSkillHoverImmediate = useCallback(() => {
    cancelOpenSkillHover();
    cancelCloseSkillHover();
    setHover(null);
  }, [cancelOpenSkillHover, cancelCloseSkillHover]);

  const scheduleCloseSkillHover = useCallback(() => {
    cancelOpenSkillHover();
    cancelCloseSkillHover();
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      setHover(null);
    }, HOVER_CLOSE_DELAY_MS);
  }, [cancelOpenSkillHover, cancelCloseSkillHover]);

  const openSkillHover = useCallback(
    (payload: SkillHoverPayload) => {
      cancelCloseSkillHover();
      cancelOpenSkillHover();
      // 이미 다른 스킬 툴팁이 열려 있을 때는 지연 없이 즉시 내용을 교체한다.
      if (hoverRef.current !== null) {
        setHover(payload);
        return;
      }
      openTimerRef.current = window.setTimeout(() => {
        openTimerRef.current = null;
        setHover(payload);
      }, HOVER_OPEN_DELAY_MS);
    },
    [cancelCloseSkillHover, cancelOpenSkillHover],
  );

  // 호버 스킬 툴팁이 열려 있는 동안 부모 패시브 툴팁이 닫히지 않도록 PoeKeywords 상태와 동기화한다.
  useEffect(() => {
    setExternalHoverOpen(Boolean(hover));
    return () => setExternalHoverOpen(false);
  }, [hover, setExternalHoverOpen]);

  useEffect(() => {
    return () => {
      cancelOpenSkillHover();
      cancelCloseSkillHover();
    };
  }, [cancelOpenSkillHover, cancelCloseSkillHover]);

  // ESC 키 또는 바깥 클릭 시 스킬 호버 툴팁을 즉시 닫는다.
  useEffect(() => {
    if (!hover) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        closeSkillHoverImmediate();
      }
    };
    const onPointerDown = (ev: PointerEvent) => {
      const target = ev.target as HTMLElement | null;
      if (!target) return;
      if (
        target.closest(
          ".poe-granted-skill-portal, .poe-kw-card, .poe-kw-link, [data-granted-skill-chip]",
        )
      ) {
        return;
      }
      closeSkillHoverImmediate();
    };
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("pointerdown", onPointerDown, true);
    return () => {
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("pointerdown", onPointerDown, true);
    };
  }, [hover, closeSkillHoverImmediate]);

  const value = useMemo<GrantedSkillTooltipContextValue>(
    () => ({
      openSkillHover,
      scheduleCloseSkillHover,
      cancelCloseSkillHover,
      closeSkillHoverImmediate,
    }),
    [openSkillHover, scheduleCloseSkillHover, cancelCloseSkillHover, closeSkillHoverImmediate],
  );

  return (
    <GrantedSkillTooltipContext.Provider value={value}>
      {children}
      {hover && typeof document !== "undefined" && (
        <GrantedSkillHoverPortal
          hover={hover}
          onMouseEnter={cancelCloseSkillHover}
          onMouseLeave={scheduleCloseSkillHover}
        />
      )}
    </GrantedSkillTooltipContext.Provider>
  );
};

export function useGrantedSkillTooltip(): GrantedSkillTooltipContextValue {
  return useContext(GrantedSkillTooltipContext);
}
