// 초기 HTML 부팅 로드마스크(#pob-boot-mask)를 첫 React 커밋 또는 오류 시 안전하게 해제한다.

interface BootMaskWindow extends Window {
  __pobDismissBootMask?: (instant?: boolean) => void;
}

export function dismissBootMask(instant = false): void {
  if (typeof document === "undefined" || typeof window === "undefined") return;
  const win = window as BootMaskWindow;
  if (typeof win.__pobDismissBootMask === "function") {
    win.__pobDismissBootMask(instant);
    return;
  }
  document.documentElement.classList.remove("pob-js-boot", "pob-js-boot-exit");
  document.getElementById("pob-boot-mask")?.remove();
}
