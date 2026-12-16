// 시작 스플래시 진입점: 단일 SVG 좌표계에 엠블럼 에셋을 연결하고 Rust가 주입한 버전·이중 단축키·언어를 반영한다.
import splashEmblemUrl from "./assets/splash-emblem.webp";
import "./splash.css";

interface SplashGlobals {
  __POB_SPLASH_HOTKEY__?: string;
  __POB_SPLASH_TOGGLE_HOTKEY__?: string;
  __POB_SPLASH_VERSION__?: string;
  __POB_SPLASH_LANG__?: string;
}

const artEl = document.getElementById("splash-art");
if (artEl) {
  artEl.setAttribute("href", splashEmblemUrl);
}

const globals = window as unknown as SplashGlobals;
const priceKey =
  typeof globals.__POB_SPLASH_HOTKEY__ === "string" && globals.__POB_SPLASH_HOTKEY__.trim()
    ? globals.__POB_SPLASH_HOTKEY__.trim()
    : "Ctrl+D";
const toggleKey =
  typeof globals.__POB_SPLASH_TOGGLE_HOTKEY__ === "string" &&
  globals.__POB_SPLASH_TOGGLE_HOTKEY__.trim()
    ? globals.__POB_SPLASH_TOGGLE_HOTKEY__.trim()
    : "Ctrl+Shift+P";
const lang =
  globals.__POB_SPLASH_LANG__ === "en" || globals.__POB_SPLASH_LANG__ === "ja"
    ? globals.__POB_SPLASH_LANG__
    : "ko";

const versionEl = document.getElementById("splash-version");
if (
  versionEl &&
  typeof globals.__POB_SPLASH_VERSION__ === "string" &&
  globals.__POB_SPLASH_VERSION__.trim()
) {
  const v = globals.__POB_SPLASH_VERSION__.trim();
  versionEl.textContent = v.startsWith("v") ? v : `v${v}`;
}

const subEl = document.querySelector(".splash-sub");
const statusEl = document.querySelector(".splash-status");
if (subEl) {
  subEl.replaceChildren();
  const kbdPrice = document.createElement("kbd");
  kbdPrice.id = "splash-hotkey";
  kbdPrice.textContent = priceKey;
  const kbdToggle = document.createElement("kbd");
  kbdToggle.id = "splash-toggle-hotkey";
  kbdToggle.textContent = toggleKey;

  if (lang === "ja") {
    subEl.append(kbdPrice, " 相場 · ", kbdToggle, " メインアプリ");
  } else if (lang === "en") {
    subEl.append(kbdPrice, " Price · ", kbdToggle, " Main App");
  } else {
    subEl.append(kbdPrice, " 시세 · ", kbdToggle, " 메인 앱");
  }
}

if (statusEl) {
  statusEl.textContent =
    lang === "ja"
      ? "システムトレイで待機準備完了"
      : lang === "en"
        ? "Ready in system tray"
        : "시스템 트레이에서 대기 준비 완료";
}
