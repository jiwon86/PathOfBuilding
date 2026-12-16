import { useLayoutEffect, useRef, type DialogHTMLAttributes, type RefObject } from "react";

interface Props extends Pick<DialogHTMLAttributes<HTMLDialogElement>, "className" | "aria-label" | "aria-labelledby" | "children"> {
  initialFocus: RefObject<HTMLElement | null>;
  onDismiss: () => void;
}

export function ModalDialog({ initialFocus, onDismiss, ...props }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const native = typeof HTMLDialogElement !== "undefined" &&
    typeof HTMLDialogElement.prototype.showModal === "function" &&
    typeof HTMLDialogElement.prototype.close === "function";

  useLayoutEffect(() => {
    const dialog = ref.current!;
    const trigger = document.activeElement;
    if (native) {
      // 이미 비모달로 열려 있으면 먼저 닫아야 showModal()로 전환할 수 있다.
      if (dialog.open) dialog.close();
      dialog.showModal();
    }
    initialFocus.current?.focus({ preventScroll: true });
    return () => {
      if (native && dialog.open) dialog.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true });
    };
  }, [initialFocus, native]);

  const dialog = (
    <dialog
      {...props}
      ref={ref}
      open={native ? undefined : true}
      role="dialog"
      aria-modal="true"
      style={native ? undefined : { display: "block", position: "relative", maxHeight: "85vh", overflow: "auto" }}
      onCancel={(event) => {
        event.preventDefault();
        onDismiss();
      }}
      onClick={(event) => {
        if (!native || event.target !== event.currentTarget) return;
        const r = event.currentTarget.getBoundingClientRect();
        if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) {
          onDismiss();
        }
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          if (!native && !event.nativeEvent.isComposing) {
            event.preventDefault();
            onDismiss();
          }
        }
        // showModal이 없을 때도 Tab으로 모달 뒤의 컨트롤로 빠져나가지 않게 한다.
        if (native || event.key !== "Tab") return;
        const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>("button:enabled, input:enabled"))
          .filter((el) => el.tabIndex >= 0);
        const index = controls.indexOf(event.target as HTMLElement);
        if (index >= 0 && (event.shiftKey ? index > 0 : index < controls.length - 1)) return;
        event.preventDefault();
        controls[event.shiftKey ? controls.length - 1 : 0]?.focus();
      }}
    />
  );
  if (native) return dialog;
  return (
    <div className="modal-backdrop" onClick={(event) => {
      if (event.target === event.currentTarget) onDismiss();
    }}>
      {dialog}
    </div>
  );
}
