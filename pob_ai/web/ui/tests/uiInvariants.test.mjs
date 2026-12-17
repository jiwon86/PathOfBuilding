// 핵심 헤더·워크스페이스·패시브 트리 HUD UI 불변식(폰트 통일 · 활성 버튼 호버 · 세로 중앙 정렬) 회귀 방지 테스트.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");

const indexHtml = readFileSync(path.join(UI_ROOT, "index.html"), "utf8");
const siteHeaderTsx = readFileSync(path.join(UI_ROOT, "src/components/SiteHeader.tsx"), "utf8");
const stylesCss = readFileSync(path.join(UI_ROOT, "src/styles.css"), "utf8");
const mobileShellCss = readFileSync(path.join(UI_ROOT, "src/mobile-shell.css"), "utf8");
const presetManagerCss = readFileSync(
  path.join(UI_ROOT, "src/components/preset-manager.css"),
  "utf8",
);

/**
 * 주석을 제거하고 최상위 또는 @media 블록 내부의 CSS 규칙 목록을 추출한다.
 * @param {string} css
 * @returns {Array<{ selector: string, body: string, media: string | null, index: number }>}
 */
function parseCssRules(css) {
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const rules = [];

  function walk(src, media, baseOffset) {
    let i = 0;
    while (i < src.length) {
      while (i < src.length && /\s/.test(src[i])) i += 1;
      if (i >= src.length) break;
      const start = i;
      const braceOpen = src.indexOf("{", i);
      if (braceOpen === -1) break;
      const header = src.slice(i, braceOpen).trim();
      let depth = 1;
      let j = braceOpen + 1;
      while (j < src.length && depth > 0) {
        if (src[j] === "{") depth += 1;
        else if (src[j] === "}") depth -= 1;
        j += 1;
      }
      const inner = src.slice(braceOpen + 1, j - 1);
      if (header.startsWith("@media")) {
        walk(inner, header, baseOffset + braceOpen + 1);
      } else if (!header.startsWith("@")) {
        rules.push({ selector: header, body: inner, media, index: baseOffset + start });
      }
      i = j;
    }
  }

  walk(clean, null, 0);
  return rules;
}

/**
 * 규칙 본문에서 속성 값을 추출한다.
 * @param {string} body
 * @param {string} prop
 * @returns {string | null}
 */
function getDecl(body, prop) {
  const re = new RegExp(`(?:^|;)\\s*${prop}\\s*:\\s*([^;]+)`, "i");
  const m = body.match(re);
  return m ? m[1].trim() : null;
}

const styleRules = parseCssRules(stylesCss);
const mobileRules = parseCssRules(mobileShellCss);
const presetRules = parseCssRules(presetManagerCss);

function findDesktopRule(rules, selectorTest) {
  return rules.filter((r) => r.media === null && selectorTest(r.selector));
}

test("한·영 통합 웹폰트(Pretendard)가 로드되어 Windows 영문/한글 높이 편차를 방지한다", () => {
  assert.match(
    indexHtml,
    /pretendardvariable-dynamic-subset\.min\.css/i,
    "index.html에 Pretendard Variable 웹폰트 링크가 유지되어야 합니다.",
  );
  const rootRules = findDesktopRule(styleRules, (s) => s === ":root");
  assert.ok(rootRules.length > 0);
  const fontSans = getDecl(rootRules[0].body, "--font-sans");
  assert.ok(fontSans && fontSans.includes("Pretendard Variable"), "--font-sans에 Pretendard Variable이 선언되어야 합니다.");
});

test("글로벌 주 메뉴(POB · 빌드 가이드 · DB · 제작 · 정복전)는 모두 동일한 폰트 크기·굵기와 <span> 구조를 유지한다", () => {
  const navMatches = siteHeaderTsx.match(/className=\{`site-nav-item\b/g) ?? [];
  assert.equal(navMatches.length, 5, "주 메뉴는 POB · 빌드 가이드 · DB · 제작 · 정복전 5개 항목이어야 합니다.");
  assert.match(siteHeaderTsx, /<span>\{plannerLabel\}<\/span>/);
  assert.match(siteHeaderTsx, /<span>\{tKey\("nav\.guides", "Build Guides"\)\}<\/span>/);
  assert.match(siteHeaderTsx, /<span>\{tKey\("nav\.db", "DB"\)\}<\/span>/);
  assert.match(siteHeaderTsx, /<span className="site-nav-craft-emblem"[^>]*>[\s\S]*?<Hammer\b[^>]*className="site-nav-craft-icon"[^>]*\/>[\s\S]*?<\/span>\s*<span>\{tKey\("nav\.craft", "Craft"\)\}<\/span>/);
  assert.match(siteHeaderTsx, /<span>\{tKey\("nav\.war", "War Map"\)\}<\/span>/);

  const baseNav = findDesktopRule(styleRules, (s) => s.includes(".site-nav-item") && !s.includes(":hover") && !s.includes(".is-db") && !s.includes(".is-craft") && !s.includes(".is-war") && !s.includes(".is-active") && !s.includes(":focus-visible") && !s.includes("> span"));
  const dbNav = findDesktopRule(styleRules, (s) => s.includes(".site-nav-item.is-db") && !s.includes(":hover") && !s.includes("::before"));
  const craftNav = findDesktopRule(styleRules, (s) => s.includes(".site-nav-item.is-craft") && !s.includes(":hover") && !s.includes(".is-active") && !s.includes("::before") && !s.includes("> ") && !s.includes(".site-nav-craft-icon"));
  const warNav = findDesktopRule(styleRules, (s) => s.includes(".site-nav-item.is-war") && !s.includes(":hover") && !s.includes(".is-active") && !s.includes("::before") && !s.includes("::after") && !s.includes("> "));
  assert.ok(baseNav.length > 0, ".site-nav-item 기본 규칙이 존재해야 합니다.");
  assert.ok(dbNav.length > 0, ".site-nav-item.is-db 규칙이 존재해야 합니다.");
  assert.ok(craftNav.length > 0, ".site-nav-item.is-craft 규칙이 존재해야 합니다.");
  assert.ok(warNav.length > 0, ".site-nav-item.is-war 규칙이 존재해야 합니다.");

  const baseSize = getDecl(baseNav[baseNav.length - 1].body, "font-size");
  const baseWeight = getDecl(baseNav[baseNav.length - 1].body, "font-weight");
  const dbSize = getDecl(dbNav[dbNav.length - 1].body, "font-size") ?? baseSize;
  const dbWeight = getDecl(dbNav[dbNav.length - 1].body, "font-weight") ?? baseWeight;
  const craftSize = getDecl(craftNav[craftNav.length - 1].body, "font-size") ?? baseSize;
  const craftWeight = getDecl(craftNav[craftNav.length - 1].body, "font-weight") ?? baseWeight;
  const warSize = getDecl(warNav[warNav.length - 1].body, "font-size") ?? baseSize;
  const warWeight = getDecl(warNav[warNav.length - 1].body, "font-weight") ?? baseWeight;

  assert.equal(baseSize, "13px", "주 메뉴 기본 폰트 크기는 13px로 고정되어야 합니다.");
  assert.equal(dbSize, baseSize, "DB 탭의 폰트 크기가 다른 주 메뉴 항목과 동일해야 합니다.");
  assert.equal(dbWeight, baseWeight, "DB 탭의 폰트 굵기가 다른 주 메뉴 항목과 동일해야 합니다.");
  assert.equal(craftSize, baseSize, "제작 탭의 폰트 크기가 다른 주 메뉴 항목과 동일해야 합니다.");
  assert.equal(craftWeight, baseWeight, "제작 탭의 폰트 굵기가 다른 주 메뉴 항목과 동일해야 합니다.");
  assert.equal(warSize, baseSize, "정복전 탭의 폰트 크기가 다른 주 메뉴 항목과 동일해야 합니다.");
  assert.equal(warWeight, baseWeight, "정복전 탭의 폰트 굵기가 다른 주 메뉴 항목과 동일해야 합니다.");
});

test("활성 황금 버튼(.btn.btn-gold-active)은 호버 시 .btn:hover 회색 스타일에 덮이지 않는다", () => {
  const btnHover = findDesktopRule(styleRules, (s) => s === ".btn:hover:not(:disabled)");
  const goldActiveHover = findDesktopRule(
    styleRules,
    (s) => s.includes(".btn.btn-gold-active:hover:not(:disabled)"),
  );
  assert.ok(btnHover.length > 0, ".btn:hover:not(:disabled) 규칙이 존재해야 합니다.");
  assert.ok(
    goldActiveHover.length > 0,
    ".btn.btn-gold-active:hover:not(:disabled) 규칙이 존재해야 합니다.",
  );
  assert.ok(
    goldActiveHover[goldActiveHover.length - 1].index > btnHover[btnHover.length - 1].index,
    ".btn.btn-gold-active:hover 규칙은 .btn:hover 뒤에 위치해야 합니다.",
  );
  const bg = getDecl(goldActiveHover[goldActiveHover.length - 1].body, "background") ?? "";
  assert.match(bg, /linear-gradient/i, "활성 황금 버튼 호버 배경은 황금 그라데이션을 유지해야 합니다.");
  assert.doesNotMatch(bg, /#27232a|#1c191f/i, "활성 황금 버튼 호버가 회색 버튼 배경으로 역전되면 안 됩니다.");
});

test("패시브 트리 HUD 컨트롤(직업/전직/Lv./레벨/+ 트리)은 26px 높이와 세로 중앙 정렬을 유지한다", () => {
  const charSelect = findDesktopRule(styleRules, (s) => s === ".tree-char-select").at(-1);
  const levelWrap = findDesktopRule(styleRules, (s) => s === ".tree-level-wrap").at(-1);
  const levelSpan = findDesktopRule(styleRules, (s) => s === ".tree-level-wrap > span").at(-1);
  const levelInput = findDesktopRule(styleRules, (s) => s === ".tree-level-input").at(-1);
  const presetBtn = findDesktopRule(presetRules, (s) => s === ".preset-manage-button").at(-1);
  const presetSpan = findDesktopRule(presetRules, (s) => s === ".preset-manage-button > span").at(-1);

  assert.ok(charSelect && levelWrap && levelSpan && levelInput && presetBtn && presetSpan);

  // 모두 26px 동일 높이 기준 (이중 화살표 방지를 위해 커스텀 SVG background-image 금지)
  assert.equal(getDecl(charSelect.body, "height"), "26px");
  assert.equal(getDecl(charSelect.body, "line-height"), "24px");
  assert.equal(getDecl(charSelect.body, "background-image"), null);

  assert.equal(getDecl(levelWrap.body, "height"), "26px");
  assert.equal(getDecl(levelWrap.body, "align-items"), "center");
  assert.equal(getDecl(levelSpan.body, "align-items"), "center");
  assert.equal(getDecl(levelSpan.body, "line-height"), "1");

  assert.equal(getDecl(levelInput.body, "height"), "26px");
  assert.equal(getDecl(levelInput.body, "line-height"), "24px");

  assert.equal(getDecl(presetBtn.body, "height"), "26px");
  assert.equal(getDecl(presetBtn.body, "align-items"), "center");
  assert.equal(getDecl(presetBtn.body, "line-height"), "1");
  assert.equal(getDecl(presetBtn.body, "padding"), "0 8px");
  assert.equal(getDecl(presetSpan.body, "align-items"), "center");
  assert.equal(getDecl(presetSpan.body, "line-height"), "1");
});

test("좁은 화면(<=1160px)에서 워크스페이스 서브바(.topbar-unified.is-subbar)는 2줄 줄바꿈 시 height: auto를 보장해 하단 HUD와 겹치지 않는다", () => {
  const wideMedia = styleRules.filter(
    (r) => r.media === "@media (max-width: 1520px)" && r.selector.includes(".topbar-unified"),
  );
  const compactMedia = styleRules.filter(
    (r) =>
      r.media === "@media (max-width: 1160px)" &&
      r.selector.includes(".topbar-unified.is-subbar"),
  );
  assert.ok(wideMedia.length > 0, "@media (max-width: 1520px) .topbar-unified 규칙이 존재해야 합니다.");
  assert.ok(
    compactMedia.length > 0,
    "@media (max-width: 1160px) .topbar-unified.is-subbar 규칙이 존재해야 합니다.",
  );
  const lastWide = wideMedia[wideMedia.length - 1];
  const lastCompact = compactMedia[compactMedia.length - 1];
  assert.ok(
    lastCompact.index > lastWide.index,
    "@media (max-width: 1160px) 규칙은 @media (max-width: 1520px) 뒤에 선언되어 덮어쓰임을 방지해야 합니다.",
  );
  assert.equal(getDecl(lastCompact.body, "height"), "auto");
  assert.equal(getDecl(lastCompact.body, "flex-wrap"), "wrap");

  const mobileSubbar = mobileRules.filter(
    (r) =>
      r.media === "@media (max-width: 860px)" &&
      r.selector.includes(".topbar-unified.is-subbar"),
  );
  assert.ok(
    mobileSubbar.length > 0,
    "mobile-shell.css @media (max-width: 860px)에서도 .topbar-unified.is-subbar를 단일 행으로 복원해야 합니다.",
  );
  assert.equal(getDecl(mobileSubbar[mobileSubbar.length - 1].body, "flex-wrap"), "nowrap");
  assert.equal(getDecl(mobileSubbar[mobileSubbar.length - 1].body, "height"), "46px");
});

test("내 빌드 드로어(MyBuildsDrawer)는 필터 범위 한정 다건 선택 삭제·2단계 확인·부분 실패 보존을 지원한다", () => {
  const accountMenuTsx = readFileSync(path.join(UI_ROOT, "src/components/AccountMenu.tsx"), "utf8");
  const appTsx = readFileSync(path.join(UI_ROOT, "src/App.tsx"), "utf8");

  assert.match(accountMenuTsx, /mybuilds-select-toggle/);
  assert.match(accountMenuTsx, /mybuilds-bulk-bar/);
  assert.match(accountMenuTsx, /selectedVisibleIds/);
  assert.match(accountMenuTsx, /confirmBulkDelete/);
  assert.match(accountMenuTsx, /setSelectedIds\(result\.failedIds\)/);
  assert.equal(accountMenuTsx.includes("Sparkles"), false);
  assert.match(appTsx, /handleDeleteAccountBuilds/);
  assert.match(appTsx, /onDeleteBuilds=\{handleDeleteAccountBuilds\}/);
  assert.match(appTsx, /onDeleteGuides=\{handleDeleteMyGuides\}/);
});
