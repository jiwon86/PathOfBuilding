import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  abbreviateSha256,
  formatInstallerBytes,
  isDownloadPath,
  isRunningInDesktopApp,
  isSafeRelativeDownloadUrl,
  isWindowsDesktopBrowser,
  parseDesktopAppVersion,
  resolveLocalizedReleaseNotes,
} from "../src/desktopApp.ts";
import { classifyPageviewBucket, reportPageview } from "../src/utils/pageMetrics.ts";
import {
  CRAFT_HOTKEY_PRESETS,
  DEFAULT_CRAFT_HOTKEY,
  DEFAULT_PASSIVE_HUD_HOTKEY,
  DEFAULT_PRICE_HOTKEY,
  DEFAULT_TOGGLE_APP_HOTKEY,
  describePoeConflictHint,
  keyboardEventToHotkey,
  validateOverlayHotkey,
} from "../../../desktop/src/overlayHotkeys.ts";
import {
  clampUpdatePercent,
  computeOrbitalTipPoint,
  computeUpdateStageStep,
  createInitialUpdateStatus,
  formatUpdateBytes,
  isUpdateBusyStage,
} from "../../../desktop/src/overlayUpdater.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");
const DESKTOP_ROOT = path.resolve(__dirname, "../../../desktop");

test("기본 데스크톱 단축키(시세 확인·크래프팅 바로 열기·POB AGENT 토글·패시브 HUD)는 서로 다르고 PoE/OS 예약키와 충돌하지 않는다", () => {
  assert.equal(DEFAULT_PRICE_HOTKEY, "Ctrl+D");
  assert.equal(DEFAULT_TOGGLE_APP_HOTKEY, "Ctrl+Shift+P");
  assert.equal(DEFAULT_PASSIVE_HUD_HOTKEY, "Ctrl+Shift+T");
  assert.equal(DEFAULT_CRAFT_HOTKEY, "Ctrl+Alt+D");
  const allDefaults = [
    DEFAULT_PRICE_HOTKEY,
    DEFAULT_TOGGLE_APP_HOTKEY,
    DEFAULT_PASSIVE_HUD_HOTKEY,
    DEFAULT_CRAFT_HOTKEY,
  ];
  assert.equal(new Set(allDefaults).size, 4);
  for (let i = 0; i < allDefaults.length; i += 1) {
    const others = allDefaults.filter((_, idx) => idx !== i);
    assert.equal(
      validateOverlayHotkey(allDefaults[i], others, true),
      null,
      `기본 단축키 '${allDefaults[i]}'는 나머지 기본 단축키와 충돌하지 않아야 한다`,
    );
  }
  assert.ok(
    validateOverlayHotkey("Ctrl+Shift+T", ["Ctrl+D", "Ctrl+Shift+P", "Ctrl+Shift+T"], true),
    "3번째 단축키 배열 중복도 차단해야 한다",
  );
  assert.ok(
    validateOverlayHotkey("Ctrl+Alt+D", ["Ctrl+D", "Ctrl+Shift+P", "Ctrl+Shift+T", "Ctrl+Alt+D"], true),
    "4번째 단축키 배열 중복도 차단해야 한다",
  );

  // 크래프팅 추천 프리셋 모두 유효하고 서로 중복이 없어야 한다.
  assert.deepEqual([...CRAFT_HOTKEY_PRESETS], ["Ctrl+Alt+D", "Ctrl+Shift+E", "Alt+E", "F11"]);
  assert.equal(new Set(CRAFT_HOTKEY_PRESETS).size, CRAFT_HOTKEY_PRESETS.length);
  for (const preset of CRAFT_HOTKEY_PRESETS) {
    assert.equal(validateOverlayHotkey(preset, [], true), null, `크래프팅 프리셋 '${preset}' 허용`);
  }
});

test("validateOverlayHotkey는 PoE 인게임 키·한영 IME 키·OS 예약키·이중 단축키 중복을 모두 차단한다", () => {
  const blocked = [
    "Ctrl+C",
    "Ctrl+Alt+C",
    "Ctrl+V",
    "Ctrl+Space",
    "Alt+F4",
    "F1",
    "F8",
    "P",
    "Space",
    "Meta+P",
  ];
  for (const combo of blocked) {
    assert.ok(
      validateOverlayHotkey(combo, "Alt+Q", true),
      `Expected '${combo}' to be rejected`,
    );
  }

  // 시세 확인 키와 POB AGENT 토글 키 중복 차단
  assert.ok(validateOverlayHotkey("Ctrl+D", "Ctrl+D", true));
  assert.ok(validateOverlayHotkey("ctrl+shift+p", "Ctrl+Shift+P", false));

  // 안전한 대안 키 허용
  for (const safe of ["Alt+D", "Ctrl+Alt+P", "F9", "F2", "Ctrl+Shift+D"]) {
    assert.equal(validateOverlayHotkey(safe, "Alt+Q", true), null, `Expected '${safe}' allowed`);
  }

  // 비차단 주의 안내 확인
  assert.ok(describePoeConflictHint("Shift+Space", true));
  assert.ok(describePoeConflictHint("F5", true));
  assert.equal(describePoeConflictHint("Ctrl+Shift+P", true), null);

  // 일본어("ja") 안내 메시지 출력 확인
  const jaBlocked = validateOverlayHotkey("Ctrl+C", "Alt+Q", "ja");
  assert.ok(jaBlocked && /競合/.test(jaBlocked));
  const jaHint = describePoeConflictHint("F5", "ja");
  assert.ok(jaHint && /隠れ家/.test(jaHint));
});

test("데스크톱 앱은 표시 언어 일본어(ja)와 트레이 Setting 바로열기 이벤트를 지원한다", () => {
  const overlaySrc = fs.readFileSync(path.join(DESKTOP_ROOT, "src/OverlayApp.tsx"), "utf8");
  const settingsSrc = fs.readFileSync(
    path.join(DESKTOP_ROOT, "src/OverlaySettingsModal.tsx"),
    "utf8",
  );
  const rustLibSrc = fs.readFileSync(
    path.join(DESKTOP_ROOT, "src-tauri/src/lib.rs"),
    "utf8",
  );
  assert.match(settingsSrc, /日本語/);
  assert.match(settingsSrc, /handleToggleSetting\("lang",\s*"ja"\)/);
  assert.match(overlaySrc, /overlay-open-settings/);
  assert.match(overlaySrc, /LanguageDropdown/);
  assert.match(rustLibSrc, /"open_settings"/);
  assert.match(rustLibSrc, /overlay-open-settings/);

  // 공용 국기+언어명 드롭다운 컴포넌트(LanguageDropdown) 구조 및 재사용 확인
  const dropdownSrc = fs.readFileSync(
    path.join(UI_ROOT, "src/components/LanguageDropdown.tsx"),
    "utf8",
  );
  const i18nSrc = fs.readFileSync(path.join(UI_ROOT, "src/i18n.tsx"), "utf8");
  assert.match(dropdownSrc, /export const LocaleFlag/);
  assert.match(dropdownSrc, /role="listbox"/);
  assert.match(i18nSrc, /<LanguageDropdown\b/);
});

test("keyboardEventToHotkey는 수식키 단독 입력을 무시하고 정상 키 조합을 정규화한다", () => {
  assert.equal(
    keyboardEventToHotkey({
      code: "ControlLeft",
      ctrlKey: true,
      altKey: false,
      shiftKey: false,
      metaKey: false,
    }),
    null,
  );
  assert.equal(
    keyboardEventToHotkey({
      code: "KeyP",
      ctrlKey: true,
      altKey: false,
      shiftKey: true,
      metaKey: false,
    }),
    "Ctrl+Shift+P",
  );
  assert.equal(
    keyboardEventToHotkey({
      code: "F9",
      ctrlKey: false,
      altKey: false,
      shiftKey: false,
      metaKey: false,
    }),
    "F9",
  );
  assert.equal(
    keyboardEventToHotkey({
      code: "KeyD",
      ctrlKey: false,
      altKey: false,
      shiftKey: false,
      metaKey: true,
    }),
    "Meta+Unsupported",
  );
});

test("OverlayApp은 상단 인라인 핫키 버튼 대신 별도 앱 설정 팝업과 비교 오류/공용 슬롯명을 사용한다", () => {
  const overlaySrc = fs.readFileSync(path.join(DESKTOP_ROOT, "src/OverlayApp.tsx"), "utf8");
  const settingsSrc = fs.readFileSync(
    path.join(DESKTOP_ROOT, "src/OverlaySettingsModal.tsx"),
    "utf8",
  );
  const libRs = fs.readFileSync(path.join(DESKTOP_ROOT, "src-tauri/src/lib.rs"), "utf8");
  const tauriConf = JSON.parse(
    fs.readFileSync(path.join(DESKTOP_ROOT, "src-tauri/tauri.conf.json"), "utf8"),
  );
  assert.equal(overlaySrc.includes("hud-hotkey-btn"), false);
  assert.match(overlaySrc, /<OverlaySettingsModal\b/);
  assert.match(overlaySrc, /equipmentSlotLabel\(slot, lang\)/);
  assert.match(overlaySrc, /slotState\?\.blockedNormalization/);
  assert.match(overlaySrc, /overlay_set_toggle_app_hotkey/);
  assert.match(overlaySrc, /overlay_set_craft_hotkey/);
  assert.match(overlaySrc, /overlay_open_craft_item/);
  assert.match(overlaySrc, /onOpenCraftManager=/);
  assert.match(overlaySrc, /craftManagerBusy=/);
  assert.match(overlaySrc, /overlay_update_settings/);
  assert.match(overlaySrc, /overlay_open_main_app/);
  assert.match(settingsSrc, /DEFAULT_CRAFT_HOTKEY/);
  assert.match(settingsSrc, /CRAFT_HOTKEY_PRESETS/);
  assert.match(settingsSrc, /onSaveCraftHotkey/);
  assert.equal(settingsSrc.includes("Sparkles"), false);
  assert.match(libRs, /__POB_DESKTOP_CRAFT_HANDOFF__/);
  assert.match(libRs, /pob-desktop-craft-handoff/);
  assert.match(libRs, /"open_craft"/);
  assert.deepEqual(tauriConf.app.security.capabilities, ["overlay-local", "tree-hud-local"]);
});

test("관리자 대시보드와 에러 로그 패널은 데스크톱 앱 접속 현황과 클라이언트 필터를 노출한다", () => {
  const dashSrc = fs.readFileSync(path.join(UI_ROOT, "src/components/AdminDashboard.tsx"), "utf8");
  const errSrc = fs.readFileSync(path.join(UI_ROOT, "src/components/AdminErrorsPanel.tsx"), "utf8");
  assert.match(dashSrc, /overview\?\.desktopApp/);
  assert.match(dashSrc, /Windows 데스크톱 앱 접속 현황/);
  assert.match(dashSrc, /formatClientKindBadge/);
  assert.match(errSrc, /clientFilter/);
  assert.match(errSrc, /client:\s*clientFilter/);
  assert.match(errSrc, /formatErrorClientLabel/);
});

test("overlayUpdater 헬퍼는 바이트·진행률·4단계 파이프라인 상태를 정확히 계산한다", () => {
  assert.equal(formatUpdateBytes(0), "0 B");
  assert.equal(formatUpdateBytes(512), "512 B");
  assert.equal(formatUpdateBytes(1536), "1.5 KB");
  assert.equal(formatUpdateBytes(15 * 1024 * 1024), "15.0 MB");

  assert.equal(clampUpdatePercent(-5), 0);
  assert.equal(clampUpdatePercent(42.36), 42.4);
  assert.equal(clampUpdatePercent(150), 100);
  assert.equal(clampUpdatePercent(null), null);

  assert.equal(computeUpdateStageStep("idle"), 0);
  assert.equal(computeUpdateStageStep("checking"), 1);
  assert.equal(computeUpdateStageStep("downloading"), 2);
  assert.equal(computeUpdateStageStep("verifying"), 3);
  assert.equal(computeUpdateStageStep("installing"), 4);
  assert.equal(computeUpdateStageStep("restarting"), 4);

  assert.equal(isUpdateBusyStage("downloading"), true);
  assert.equal(isUpdateBusyStage("verifying"), true);
  assert.equal(isUpdateBusyStage("available"), false);
  assert.equal(isUpdateBusyStage("up_to_date"), false);

  const initial = createInitialUpdateStatus("0.1.0");
  assert.equal(initial.currentVersion, "0.1.0");
  assert.equal(initial.endpoint, "https://pobagent.com/desktop/latest.json");
  assert.equal(initial.progress.stage, "idle");

  // SVG 궤도 끝점 좌표: 12시(0%) -> 3시(25%) -> 6시(50%) -> 9시(75%) -> 12시(100%)
  assert.deepEqual(computeOrbitalTipPoint(0), { x: 400, y: 27 });
  assert.deepEqual(computeOrbitalTipPoint(25), { x: 598, y: 225 });
  assert.deepEqual(computeOrbitalTipPoint(50), { x: 400, y: 423 });
  assert.deepEqual(computeOrbitalTipPoint(75), { x: 202, y: 225 });
  assert.deepEqual(computeOrbitalTipPoint(100), { x: 400, y: 27 });
});

test("데스크톱 업데이트 UI·스플래시·NSIS 브랜드 에셋이 일체형 SVG 좌표계로 배치되어 있다", () => {
  const overlaySrc = fs.readFileSync(path.join(DESKTOP_ROOT, "src/OverlayApp.tsx"), "utf8");
  const updateModalSrc = fs.readFileSync(
    path.join(DESKTOP_ROOT, "src/OverlayUpdateModal.tsx"),
    "utf8",
  );
  const splashHtml = fs.readFileSync(path.join(DESKTOP_ROOT, "splash.html"), "utf8");
  assert.match(overlaySrc, /<OverlayUpdateModal\b/);
  assert.match(overlaySrc, /overlay_get_update_status/);
  assert.match(overlaySrc, /overlay_check_update/);
  assert.match(overlaySrc, /overlay_install_update/);
  assert.match(overlaySrc, /overlay-update-available/);
  assert.match(overlaySrc, /overlay-update-progress/);
  assert.match(overlaySrc, /overlay-open-update/);
  assert.match(splashHtml, /viewBox="0 0 800 450"/);
  assert.match(splashHtml, /splash-orbit-sweep/);
  assert.match(splashHtml, /splash-version/);
  assert.match(splashHtml, /splash-toggle-hotkey/);
  assert.match(updateModalSrc, /viewBox="190 15 420 420"/);
  assert.match(updateModalSrc, /hud-emblem-mask/);
  assert.match(updateModalSrc, /computeOrbitalTipPoint/);
  assert.equal(
    fs.existsSync(path.join(DESKTOP_ROOT, "src/assets/update-rune-ring.webp")),
    false,
    "이질적인 별도 금속 링 에셋은 제거되어야 한다",
  );

  // NSIS 24-bit BMP 헤더(BM 매직바이트 및 정확한 크기 164x314, 150x57) 확인
  const sidebarBuf = fs.readFileSync(path.join(DESKTOP_ROOT, "src-tauri/icons/nsis-sidebar.bmp"));
  assert.equal(sidebarBuf.subarray(0, 2).toString("ascii"), "BM");
  assert.equal(sidebarBuf.readInt32LE(18), 164);
  assert.equal(Math.abs(sidebarBuf.readInt32LE(22)), 314);

  const headerBuf = fs.readFileSync(path.join(DESKTOP_ROOT, "src-tauri/icons/nsis-header.bmp"));
  assert.equal(headerBuf.subarray(0, 2).toString("ascii"), "BM");
  assert.equal(headerBuf.readInt32LE(18), 150);
  assert.equal(Math.abs(headerBuf.readInt32LE(22)), 57);
});

test("웹 데스크톱 다운로드 헬퍼·다국어 릴리즈노트·실제 ItemDecisionCard 미리보기·개발자 용어 순화 불변량", () => {
  assert.equal(isDownloadPath("/download"), true);
  assert.equal(isDownloadPath("/download/"), true);
  assert.equal(isDownloadPath("/download?lang=ja"), true);
  assert.equal(isDownloadPath("/downloads"), false);
  assert.equal(isDownloadPath("/"), false);

  assert.equal(isRunningInDesktopApp("Mozilla/5.0 Chrome/130.0"), false);
  assert.equal(isRunningInDesktopApp("POB-AGENT-Desktop/0.1.0 (MainWindow)"), true);
  assert.equal(parseDesktopAppVersion("POB-AGENT-Desktop/0.1.0 (MainWindow)"), "0.1.0");
  assert.equal(parseDesktopAppVersion("Mozilla/5.0"), null);

  assert.equal(isSafeRelativeDownloadUrl("/desktop/download"), true);
  assert.equal(isSafeRelativeDownloadUrl("/desktop/releases/POB-AGENT_0.1.0_x64-setup.exe"), true);
  assert.equal(isSafeRelativeDownloadUrl("https://evil.example/a.exe"), false);
  assert.equal(isSafeRelativeDownloadUrl("/desktop/releases/../secret.exe"), false);

  assert.equal(formatInstallerBytes(5_324_754), "5.08 MB");
  assert.equal(
    abbreviateSha256("5b1339819c81b8aecc7d7ee94b4b8e0f8b88564c291c18a73e0acb6febc61424"),
    "5b1339819c81…ebc61424",
  );

  // 선택 언어별 릴리즈 노트 우선 선택 및 폴백 검증
  const sampleRelease = {
    notes: "기본 노트",
    notesByLang: {
      ko: "한국어 업데이트 내역",
      en: "English release notes",
      ja: "日本語アップデート内容",
    },
  };
  assert.equal(resolveLocalizedReleaseNotes(sampleRelease, "ko"), "한국어 업데이트 내역");
  assert.equal(resolveLocalizedReleaseNotes(sampleRelease, "en"), "English release notes");
  assert.equal(resolveLocalizedReleaseNotes(sampleRelease, "ja"), "日本語アップデート内容");
  assert.equal(resolveLocalizedReleaseNotes({ notes: "기본만 있음", notesByLang: null }, "ja"), "기본만 있음");

  const downloadSrc = fs.readFileSync(
    path.join(UI_ROOT, "src/components/DesktopDownloadPage.tsx"),
    "utf8",
  );
  const headerSrc = fs.readFileSync(
    path.join(UI_ROOT, "src/components/SiteHeader.tsx"),
    "utf8",
  );
  const heroSrc = fs.readFileSync(
    path.join(UI_ROOT, "src/components/HeroIndex.tsx"),
    "utf8",
  );
  const stylesSrc = fs.readFileSync(path.join(UI_ROOT, "src/styles.css"), "utf8");
  const viteSrc = fs.readFileSync(path.join(UI_ROOT, "vite.config.ts"), "utf8");

  assert.match(downloadSrc, /api\.getDesktopRelease/);
  assert.match(downloadSrc, /<ItemDecisionCard\b/);
  assert.match(downloadSrc, /<SlotImpactGrid\b/);
  assert.match(downloadSrc, /resolveLocalizedReleaseNotes/);
  // 일반 사용자용 /download UI 본문에 개발자 전문 용어 미노출 확인
  for (const jargon of ["Ed25519", "Authenticode", "WebView2", "UIPI", "DPAPI", "NSIS"]) {
    assert.equal(
      downloadSrc.includes(jargon),
      false,
      `/download 페이지에 개발자 용어 '${jargon}'이 노출되면 안 됩니다.`,
    );
  }
  assert.match(headerSrc, /site-download-btn/);
  assert.match(headerSrc, /isRunningInDesktopApp/);
  assert.match(heroSrc, /hero-desktop-app-link/);
  assert.match(stylesSrc, /\.site-download-btn\s*\{[^}]*height:\s*28px;/);
  assert.match(viteSrc, /"\/desktop"/);
});

test("PoE 2 Build Planner(.build) 1클릭 적용과 PoE 1·2 투명 패시브 HUD 및 연결 동의가 연결돼 있다", () => {
  const overlaySrc = fs.readFileSync(path.join(DESKTOP_ROOT, "src/OverlayApp.tsx"), "utf8");
  const hudSrc = fs.readFileSync(path.join(DESKTOP_ROOT, "src/PassiveHudApp.tsx"), "utf8");
  const desktopViteSrc = fs.readFileSync(path.join(DESKTOP_ROOT, "vite.config.ts"), "utf8");
  const pairSrc = fs.readFileSync(path.join(UI_ROOT, "src/overlay/OverlayPairPage.tsx"), "utf8");
  const treeSrc = fs.readFileSync(path.join(UI_ROOT, "src/components/PassiveTreeCanvas.tsx"), "utf8");

  assert.match(overlaySrc, /overlay_save_poe2_build_planner/);
  assert.match(overlaySrc, /빌드 플래너 적용\(\.build\)/);
  assert.match(overlaySrc, /overlay_toggle_passive_hud/);
  assert.match(overlaySrc, /overlay_set_passive_hud_hotkey/);
  assert.match(overlaySrc, /passive_consent_required/);
  assert.match(hudSrc, /overlay_get_passive_guide/);
  assert.match(hudSrc, /overlay_set_passive_hud_click_through/);
  assert.match(hudSrc, /passive_consent_required/);
  assert.match(desktopViteSrc, /passive-hud\.html/);
  assert.match(pairSrc, /passiveAccess:\s*true/);
  assert.match(treeSrc, /onExportBuildPlanner/);
  // AI 4각 스파클 아이콘 미사용 규칙 검증
  assert.equal(hudSrc.includes("Sparkles"), false);
  assert.equal(overlaySrc.includes("Sparkles"), false);

  // 시작 시 새 버전 감지 → 스플래시 종료 후 오버레이 및 업데이트 안내 창 자동 표시 불변량
  const updaterRs = fs.readFileSync(path.join(DESKTOP_ROOT, "src-tauri/src/updater.rs"), "utf8");
  const libRs = fs.readFileSync(path.join(DESKTOP_ROOT, "src-tauri/src/lib.rs"), "utf8");
  const hooksNsh = fs.readFileSync(
    path.join(DESKTOP_ROOT, "src-tauri/windows/hooks.nsh"),
    "utf8",
  );
  assert.match(libRs, /Duration::from_millis\(300\)/);
  assert.match(updaterRs, /startup_prompt_pending/);
  assert.match(updaterRs, /show_overlay_window\(app\)/);
  assert.match(overlaySrc, /startupPromptPending/);
  assert.match(overlaySrc, /startupUpdatePromptShownRef/);
  assert.match(overlaySrc, /openedForStartupUpdateRef/);
  assert.match(hooksNsh, /NSIS_HOOK_POSTINSTALL/);
  assert.match(hooksNsh, /SHChangeNotify/);
});

test("JS 페이지뷰 비컨(pageMetrics): 허용 버킷 분류·관리자/자동화 제외·중복 억제·프라이버시 헤더 검증", () => {
  assert.equal(classifyPageviewBucket("/"), "home");
  assert.equal(classifyPageviewBucket("/b/abc123"), "build");
  assert.equal(classifyPageviewBucket("/b/abc123/extra"), null);
  assert.equal(classifyPageviewBucket("/db"), "db");
  assert.equal(classifyPageviewBucket("/db/poe2/items/headhunter"), "db");
  assert.equal(classifyPageviewBucket("/guides"), "guides");
  assert.equal(classifyPageviewBucket("/g/guide01"), "guides");
  assert.equal(classifyPageviewBucket("/download"), "download");
  assert.equal(classifyPageviewBucket("/overlay/pair"), "overlay_pair");
  assert.equal(classifyPageviewBucket("/admin"), null);
  assert.equal(classifyPageviewBucket("/admin/logs"), null);
  assert.equal(classifyPageviewBucket("/api/health"), null);

  const calls = [];
  const prevWindow = globalThis.window;
  const prevFetch = globalThis.fetch;
  const prevNavigatorDesc = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  try {
    globalThis.window = {};
    Object.defineProperty(globalThis, "navigator", {
      value: { webdriver: false },
      configurable: true,
    });
    globalThis.fetch = async (url, init) => {
      calls.push({ url, init });
      return { ok: true, status: 204 };
    };

    // 정상 브라우저 첫 진입 1회 전송
    assert.equal(reportPageview("/download?lang=ko"), true);
    // 쿼리만 달라진 동일 경로 연속 호출은 중복 억제
    assert.equal(reportPageview("/download?lang=ja"), false);
    // 다른 경로로 전환 시 정상 전송
    assert.equal(reportPageview("/db/poe2/items"), true);
    // 관리자 경로는 전송하지 않음
    assert.equal(reportPageview("/admin"), false);

    // 자동화 브라우저(navigator.webdriver === true)는 전송하지 않음
    Object.defineProperty(globalThis, "navigator", {
      value: { webdriver: true },
      configurable: true,
    });
    assert.equal(reportPageview("/guides"), false);

    assert.equal(calls.length, 2);
    assert.equal(calls[0].url, "/api/metrics/pageview");
    assert.equal(calls[0].init.method, "POST");
    assert.equal(calls[0].init.headers["X-POB-Pageview"], "1");
    assert.equal(calls[0].init.credentials, "omit");
    assert.equal(calls[0].init.referrerPolicy, "no-referrer");
    assert.equal(calls[0].init.body, JSON.stringify({ page: "download" }));
    assert.equal(calls[1].init.body, JSON.stringify({ page: "db" }));
  } finally {
    globalThis.window = prevWindow;
    globalThis.fetch = prevFetch;
    if (prevNavigatorDesc) {
      Object.defineProperty(globalThis, "navigator", prevNavigatorDesc);
    } else {
      delete globalThis.navigator;
    }
  }
});

test("isWindowsDesktopBrowser는 일반 Windows 웹 브라우저에서만 true를 반환한다(앱 내부·모바일·타 OS 제외)", () => {
  assert.equal(
    isWindowsDesktopBrowser(
      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    ),
    true,
  );
  assert.equal(
    isWindowsDesktopBrowser(
      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 POB-AGENT-Desktop/0.1.3 (MainWindow)",
    ),
    false,
  );
  assert.equal(
    isWindowsDesktopBrowser(
      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0",
    ),
    false,
  );
  assert.equal(
    isWindowsDesktopBrowser(
      "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Mobile Safari/537.36",
    ),
    false,
  );
  assert.equal(isWindowsDesktopBrowser(""), false);
});

test("AdminDashboard는 데스크톱 다운로드 KPI와 신규 앱 기능 라벨을 포함하고, ItemsTab/WarAtlasPage는 Windows 전용 앱 안내를 노출한다", () => {
  const adminSrc = fs.readFileSync(path.join(UI_ROOT, "src/components/AdminDashboard.tsx"), "utf8");
  for (const key of ["desktop_heartbeat", "desktop_download", "overlay_passive_guide", "overlay_build_export"]) {
    assert.ok(adminSrc.includes(key), `AdminDashboard should label ${key}`);
  }
  assert.match(adminSrc, /desktopApp\?\.downloads24h/);
  assert.match(adminSrc, /desktopApp\?\.downloadUv24h/);

  const itemsSrc = fs.readFileSync(path.join(UI_ROOT, "src/components/ItemsTab.tsx"), "utf8");
  assert.match(itemsSrc, /isWindowsDesktopBrowser\(\)/);
  assert.match(itemsSrc, /items-desktop-tip/);

  const warSrc = fs.readFileSync(path.join(UI_ROOT, "src/war/WarAtlasPage.tsx"), "utf8");
  assert.match(warSrc, /isWindowsDesktopBrowser\(\)/);
  assert.match(warSrc, /war-desktop-cta/);
});
