// 성능 점검 항목 1(가이드 게임 확정 전 로딩 보류)·2(목록 CLS 스켈레톤 예약)·4(진입 경로별 코드 스플리팅) 회귀 방지 테스트.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");

const appTsx = readFileSync(path.join(UI_ROOT, "src/App.tsx"), "utf8");
const guideEntityTsx = readFileSync(path.join(UI_ROOT, "src/guides/GuideEntity.tsx"), "utf8");
const guideReaderTsx = readFileSync(path.join(UI_ROOT, "src/guides/GuideReaderPage.tsx"), "utf8");
const guideDirTsx = readFileSync(path.join(UI_ROOT, "src/guides/GuideDirectoryPage.tsx"), "utf8");
const guideHubCss = readFileSync(path.join(UI_ROOT, "src/guides/guide-hub.css"), "utf8");

test("항목 1: 가이드 상세는 게임이 확정되기 전 PoE 2 사전·키워드를 선행 요청하지 않는다", () => {
  assert.doesNotMatch(
    guideReaderTsx,
    /useGuideLanguage\(\s*detail\?\.guide\.game\s*\?\?\s*["']poe2["']/,
    "GuideReaderPage는 게임 미확정 시 poe2 폴백으로 useGuideLanguage를 호출하면 안 됩니다.",
  );
  assert.doesNotMatch(
    guideReaderTsx,
    /useGuide(?:Index|Tree|Assets)\(\s*guide\?\.game\s*\?\?\s*["']poe2["']/,
    "GuideReaderPage의 훅들은 게임 미확정 시 poe2 폴백을 넘기면 안 됩니다.",
  );
  assert.match(
    guideEntityTsx,
    /export function useGuideLanguage\([\s\S]*?if\s*\(!game\)\s*return;/,
    "useGuideLanguage는 game이 null/undefined일 때 사전·키워드 로딩을 보류해야 합니다.",
  );
});

test("항목 2: 가이드 목록은 초기 로딩 시 열 수를 예약하고 푸터를 데이터 응답 후 마운트해 CLS를 방지한다", () => {
  assert.match(
    guideDirTsx,
    /gd-skeleton-stage \$\{viewMode === "list" \? "is-list" : "is-grid"\}/,
    "가이드 목록 스켈레톤은 현재 보기 모드(grid/list)에 맞는 레이아웃을 렌더링해야 합니다.",
  );
  assert.match(
    guideDirTsx,
    /\{\(!loading \|\| Boolean\(data\)\) && \(\s*<footer className="gd-editorial-footer"/,
    "에디토리얼 푸터는 초기 로딩 스켈레톤 직후 밀림(CLS) 방지를 위해 데이터 응답 후 마운트해야 합니다.",
  );
  assert.match(
    guideHubCss,
    /\.gd-skeleton-stage\.is-grid\s*\{\s*grid-template-columns:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\)/,
    "데스크톱 그리드 스켈레톤은 실제 쇼케이스와 동일한 3열을 예약해야 합니다.",
  );
});

test("항목 4: App.tsx 공통 진입 번들에서 워크스페이스 탭·추천·모달을 지연 청크로 분리하고 프리로드한다", () => {
  const forbiddenStaticImports = [
    /import\s+\{[^}]*\bTreeCompareStudio\b[^}]*\}\s+from\s+["']\.\/components\/TreeCompareStudio["']/,
    /import\s+\{[^}]*\bSkillsTab\b[^}]*\}\s+from\s+["']\.\/components\/SkillsTab["']/,
    /import\s+\{[^}]*\bItemsTab\b[^}]*\}\s+from\s+["']\.\/components\/ItemsTab["']/,
    /import\s+\{[^}]*\b(?:ConfigTab|CalcsDiagnoseTab)\b[^}]*\}\s+from\s+["']\.\/components\/ConfigCalcsTab["']/,
    /import\s+\{[^}]*\bSinAdvisorWidget\b[^}]*\}\s+from\s+["']\.\/components\/SinAdvisorWidget["']/,
    /import\s+\{[^}]*\bImportPanel\b[^}]*\}\s+from\s+["']\.\/components\/ImportModal["']/,
    /import\s+\{[^}]*\bFeedbackModal\b[^}]*\}\s+from\s+["']\.\/components\/FeedbackModal["']/,
  ];
  for (const pat of forbiddenStaticImports) {
    assert.doesNotMatch(appTsx, pat, `App.tsx에 무거운 워크스페이스 정적 import가 남아 있습니다: ${pat}`);
  }

  // 동적 import 로더 및 홈 진입 의도 프리로드 존재 확인
  assert.match(appTsx, /const loadTreeCompareStudio = \(\) => import\("\.\/components\/TreeCompareStudio"\)/);
  assert.match(appTsx, /const loadSkillsTab = \(\) => import\("\.\/components\/SkillsTab"\)/);
  assert.match(appTsx, /const loadItemsTab = \(\) => import\("\.\/components\/ItemsTab"\)/);
  assert.match(appTsx, /const loadConfigCalcsTab = \(\) => import\("\.\/components\/ConfigCalcsTab"\)/);
  assert.match(appTsx, /const loadSinAdvisorWidget = \(\) => import\("\.\/components\/SinAdvisorWidget"\)/);
  assert.match(appTsx, /function preloadWorkspaceTree\(\)/);
  assert.match(appTsx, /onPointerDownCapture=\{\(e\) => \{\s*if \(isHeroWorkspaceTrigger\(e\.target\)\) preloadWorkspaceTree\(\);/);
});
