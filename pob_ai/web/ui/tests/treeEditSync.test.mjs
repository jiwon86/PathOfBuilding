// 패시브 트리 동기화가 화면에 쓸 서버 확정 상태를 고르는 규칙을 검증한다.
// 공유 빌드 복사본은 리비전이 0부터 다시 시작하므로 원본 세션의 더 큰 리비전 상태가
// 복사본의 실제 상태를 가리면 안 된다(가려지면 같은 노드를 다시 눌러 400 invalid_argument).
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const UI_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

let server;
let newerConfirmedState;

before(async () => {
  server = await createServer({
    root: UI_ROOT,
    configFile: false,
    logLevel: "error",
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({ newerConfirmedState } = await server.ssrLoadModule("/src/treeEditSync.ts"));
});

after(async () => {
  await server?.close();
});

function buildState(sessionId, revision, allocatedIds) {
  return { sessionId, history: { revision }, tree: { allocatedIds } };
}

test("a newer confirmed state of the same session stays in front of an older render", () => {
  const confirmed = buildState("src", 5, [1, 2, 3]);
  const olderRender = buildState("src", 4, [1, 2]);
  assert.equal(newerConfirmedState(confirmed, olderRender), confirmed);
});

test("a render at the same or a newer revision replaces the confirmed state", () => {
  const confirmed = buildState("src", 5, [1, 2, 3]);
  const sameRevision = buildState("src", 5, [1, 2, 3, 4]);
  const newer = buildState("src", 6, [1, 2]);
  assert.equal(newerConfirmedState(confirmed, sameRevision), sameRevision);
  assert.equal(newerConfirmedState(confirmed, newer), newer);
  assert.equal(newerConfirmedState(null, newer), newer);
});

test("a shared build's copy starts again at revision 0 and is never hidden by the original", () => {
  // 원본(공유) 세션은 리비전 5까지 진행됐고, 첫 편집으로 만든 복사본은 리비전 1에서 노드 4를 할당했다.
  const original = buildState("shared", 5, [1, 2, 3]);
  const copyAfterFirstEdit = buildState("copy", 1, [1, 2, 3, 4]);
  const shown = newerConfirmedState(original, copyAfterFirstEdit);
  assert.equal(shown, copyAfterFirstEdit);
  assert.equal(shown.sessionId, "copy");
  assert.deepEqual(shown.tree.allocatedIds, [1, 2, 3, 4]);
});
