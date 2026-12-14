// 시작 스플래시 진입점: Vite 번들 에셋 연결 및 Rust가 주입한 현재 단축키 반영
import splashEmblemUrl from "./assets/splash-emblem.webp";
import "./splash.css";

const artEl = document.getElementById("splash-art") as HTMLImageElement | null;
if (artEl) {
  artEl.src = splashEmblemUrl;
}

const injected = (window as unknown as { __POB_SPLASH_HOTKEY__?: string }).__POB_SPLASH_HOTKEY__;
const hotkeyEl = document.getElementById("splash-hotkey");
if (hotkeyEl && typeof injected === "string" && injected.trim()) {
  hotkeyEl.textContent = injected.trim();
}
