import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("관리자 에러 로그는 응답 전 0건으로 단정하지 않고 API·화면 오류 및 정제 원문 보관 정책을 안내한다", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  try {
    const { AdminErrorsPanel, renderDetailSection } = await server.ssrLoadModule(
      "/src/components/AdminErrorsPanel.tsx",
    );
    const html = renderToStaticMarkup(createElement(AdminErrorsPanel, { refreshSeq: 0 }));
    assert.match(html, /API 요청 · 화면 오류/);
    assert.match(html, /화면 로딩 · 렌더링/);
    assert.match(html, /실패한 공식 게임 아이템 복사본은 메모·ID 제거 후 7일간 보관/);
    assert.doesNotMatch(html, /시간대별 추이 \(0h\)|해당하는 에러·이상 로그가 없습니다/);

    const baseRow = {
      id: 10,
      occurredAt: "2026-12-17T00:00:00Z",
      level: "warn",
      category: "item_error",
      code: "item_clipboard_blocked",
      statusCode: 422,
      method: "POST",
      path: "/api/craft/import",
      game: "poe2",
      feature: "craft",
      country: "KR",
      mobile: false,
      sessionId: null,
      message: "미지원 아이템",
      detail: null,
      itemClipboard: null,
    };

    // detail과 itemClipboard가 모두 없으면 확장 섹션을 렌더링하지 않는다.
    assert.equal(renderDetailSection(baseRow), null);

    // detail이 비어 있어도 itemClipboard가 있으면 원문 뷰어·복사 버튼을 표시하고 빈 원본 JSON은 숨긴다.
    const clipboardOnlyHtml = renderToStaticMarkup(
      renderDetailSection({
        ...baseRow,
        itemClipboard: "아이템 종류: 반지\n아이템 희귀도: 희귀\n피의 고리",
      }),
    );
    assert.match(clipboardOnlyHtml, /실패한 아이템 원문 \(메모·ID 제거 · 7일 후 자동 파기\)/);
    assert.match(clipboardOnlyHtml, /원문 복사/);
    assert.match(clipboardOnlyHtml, /class="admin-err-clipboard-pre"/);
    assert.match(clipboardOnlyHtml, /아이템 종류: 반지/);
    assert.doesNotMatch(clipboardOnlyHtml, /원본 상세 JSON 보기/);

    // unresolvedLines와 itemClipboard가 함께 있으면 unresolvedLines 바로 아래에 itemClipboard를 배치한다.
    const combinedHtml = renderToStaticMarkup(
      renderDetailSection({
        ...baseRow,
        detail: { unresolvedLines: ["알 수 없는 속성 +10%"] },
        itemClipboard: "Item Class: Rings\nRarity: Rare",
      }),
    );
    const unresolvedIdx = combinedHtml.indexOf("미해석 클립보드 줄");
    const clipboardIdx = combinedHtml.indexOf("실패한 아이템 원문");
    const rawJsonIdx = combinedHtml.indexOf("원본 상세 JSON 보기");
    assert.ok(unresolvedIdx >= 0 && clipboardIdx > unresolvedIdx && rawJsonIdx > clipboardIdx);
  } finally {
    await server.close();
  }
});
