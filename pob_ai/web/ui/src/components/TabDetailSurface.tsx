import { useLayoutEffect, useRef, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";

const compactLayout = window.matchMedia("(max-width: 860px)");

function subscribe(listener: () => void) {
  compactLayout.addEventListener("change", listener);
  return () => compactLayout.removeEventListener("change", listener);
}

export function useCompactWorkspace() {
  return useSyncExternalStore(subscribe, () => compactLayout.matches);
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
