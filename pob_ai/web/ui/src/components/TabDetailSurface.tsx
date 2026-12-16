import { useLayoutEffect, useRef, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";

const compactLayout = window.matchMedia("(max-width: 860px)");
// 매커니즘 키워드 팝업은 실제 모바일(호버 불가·터치 <=860px) 또는 초소형 폭(<=560px)에서만 하단 시트로 전환
// PC 마우스의 좁은 분할 창(561~860px)에서는 기존 노드 옆 플로팅 카드 유지
const compactTooltipSheet = window.matchMedia(
  "(max-width: 560px), (max-width: 860px) and (hover: none), (max-width: 860px) and (pointer: coarse)",
);

function subscribe(listener: () => void) {
  compactLayout.addEventListener("change", listener);
  return () => compactLayout.removeEventListener("change", listener);
}

function subscribeTooltipSheet(listener: () => void) {
  compactTooltipSheet.addEventListener("change", listener);
  return () => compactTooltipSheet.removeEventListener("change", listener);
}

export function useCompactWorkspace() {
  return useSyncExternalStore(
    subscribe,
    () => compactLayout.matches,
    () => false,
  );
}

export function useCompactTooltipSheet() {
  return useSyncExternalStore(
    subscribeTooltipSheet,
    () => compactTooltipSheet.matches,
    () => false,
  );
}

type Props = {
  compact: boolean;
  open?: boolean;
  label: string;
  onClose: () => void;
  children: ReactNode;
};

/** Shares the inspector content between a desktop panel and a modal touch sheet. */
export function TabDetailSurface({ compact, open = true, label, onClose, children }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    dialog.showModal();
    return () => dialog.close();
  }, [compact, open]);

  if (!compact) return <>{children}</>;
  if (!open) return null;
  return createPortal(
    <dialog
      ref={ref}
      className="tab-detail-sheet"
      aria-label={label}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") event.stopPropagation();
      }}
      onClick={(event) => {
        if (event.target !== event.currentTarget) return;
        const box = event.currentTarget.getBoundingClientRect();
        if (
          event.clientX < box.left || event.clientX > box.right ||
          event.clientY < box.top || event.clientY > box.bottom
        ) {
          onClose();
        }
      }}
    >
      {children}
    </dialog>,
    document.body,
  );
}
