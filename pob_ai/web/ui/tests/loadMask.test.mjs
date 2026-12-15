import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const uiRoot = path.resolve(__dirname, "..");

test("POB AGENT 썸네일 로드마스크: 초기 HTML 부팅 마스크 SEO 안전성 및 전역 라우트/탭 전환 적용 불변량", () => {
  const indexHtml = fs.readFileSync(path.join(uiRoot, "index.html"), "utf8");
  const mainTsx = fs.readFileSync(path.join(uiRoot, "src/main.tsx"), "utf8");
  const errBoundary = fs.readFileSync(path.join(uiRoot, "src/components/AppErrorBoundary.tsx"), "utf8");
  const appTsx = fs.readFileSync(path.join(uiRoot, "src/App.tsx"), "utf8");
  const maskTsx = fs.readFileSync(path.join(uiRoot, "src/components/PobLoadMask.tsx"), "utf8");
  const maskCss = fs.readFileSync(path.join(uiRoot, "src/components/PobLoadMask.css"), "utf8");
  const emblemPath = path.join(uiRoot, "src/assets/brand/pob-emblem.webp");

  // 1. 썸네일 에셋 존재 및 index.html SSR 마커 보존
  assert.ok(fs.existsSync(emblemPath), "POB AGENT 썸네일 에셋(pob-emblem.webp)이 존재해야 한다");
  assert.ok(
    indexHtml.includes('<div id="root"></div>'),
    "db_seo.py SSR 주입 마커(<div id=\"root\"></div>)가 원본 그대로 유지되어야 한다",
  );

  // 2. 초기 HTML 부팅 마스크는 JS 비활성(크롤러)에서 숨김 유지 + 오류/타임아웃/첫 React 커밋에서 반드시 해제
  assert.ok(indexHtml.includes("#pob-boot-mask {") && indexHtml.includes("display: none;"));
  assert.ok(indexHtml.includes('id="pob-boot-mask" aria-hidden="true"'));
  assert.ok(indexHtml.includes('src="/src/assets/brand/pob-emblem.webp"'));
  assert.ok(indexHtml.includes('addEventListener("error"'));
  assert.ok(indexHtml.includes('addEventListener("unhandledrejection"'));
  assert.ok(indexHtml.includes("6000"), "부팅 마스크 안전 타임아웃 해제가 있어야 한다");
  assert.ok(mainTsx.includes("dismissBootMask"), "main.tsx가 첫 React 커밋 시 부팅 마스크를 해제해야 한다");
  assert.ok(errBoundary.includes("dismissBootMask(true)"), "ErrorBoundary가 렌더 오류 시 부팅 마스크를 즉시 해제해야 한다");

  // 3. App.tsx의 지연 로딩 라우트/세션 복구 화면이 모두 PobLoadMask를 사용하고 텍스트 단독 fallback 제거
  assert.ok(appTsx.includes("<PobLoadMask"));
  assert.equal(appTsx.includes("route-loading-fallback"), false, "App.tsx에 구형 텍스트 단독 route-loading-fallback이 남으면 안 된다");
  assert.equal(appTsx.includes("session-restoring-screen"), false, "App.tsx에 구형 텍스트 단독 session-restoring-screen이 남으면 안 된다");

  // 4. PobLoadMask 컴포넌트 및 접근성(reduced motion) 불변량
  assert.ok(maskTsx.includes("pob-emblem.webp") && maskTsx.includes('role="status"'));
  assert.ok(maskCss.includes("prefers-reduced-motion: reduce"));
});
