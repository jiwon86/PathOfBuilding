import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

import { classifyPageviewBucket } from "../src/utils/pageMetrics.ts";
import { WAR_ROUTE_PATH, buildWarUrl, isWarPath, parseWarQuery } from "../src/war/route.ts";
import {
  DEFAULT_TARGET_FILTER,
  WAR_WATCHLIST_STORAGE_KEY,
  buildChronicleSteps,
  countFactions,
  decodeFactionCode,
  filterSiegeTargets,
  loadWarWatchlist,
  matchesWarQuery,
  recomputeFrontlines,
  resolveTimelapseCastles,
  saveWarWatchlist,
  toggleWatchAccount,
  toggleWatchCastle,
  watchlistAlerts,
} from "../src/war/warAnalytics.ts";
import {
  fillWarText,
  formatWarRelativeTime,
  formatWarUtcShort,
  warEventLabel,
  warFactionLabel,
  warText,
} from "../src/war/warI18n.ts";

// 정복전 아틀라스(/war) 셸·데이터·패널. 전황 픽스처는 백엔드의 실제 _build_state와 WarStore로 만든다(모킹 없음).

const UI_ROOT = fileURLToPath(new URL("../", import.meta.url));
const REPO_ROOT = path.resolve(UI_ROOT, "../../..");

// 공식 API 행 형식(snake_case)으로 두 시점을 만들고, 실제 저장소에 넣어 이력 프레임과 이벤트까지 받는다.
// 79번은 공식 응답에 없고 4·5번이 가리키므로 백엔드가 중립지로 복원한다.
const BACKEND_FIXTURE = `
import json, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from pob_ai.web.war_service import _build_state
from pob_ai.web.war_store import WarStore

now = datetime.now(timezone.utc).replace(microsecond=0)

def row(index, x, y, faction, account, captured, strength, commanders, adjacent, flags=None):
    out = {"index": index, "block_x": x, "block_y": y, "faction": faction, "account": account,
           "captured": captured, "relative_strength": strength, "commanders": commanders,
           "adjacent_castle_indices": adjacent}
    if flags is not None:
        out["flags"] = flags
    return out

rows1 = [
    row(1, 10, 10, "Ezomyte", "Alpha#0001", "2026-12-10T00:00:00+00:00", 0.8, 500, [2, 3]),
    row(2, 20, 10, "Maraketh", "Beta#0002", "2026-12-11T00:00:00+00:00", 0.1411, 178, [1, 4], {"UnderAttack": True}),
    row(3, 10, 20, "Ezomyte", "Alpha#0001", "2026-12-12T00:00:00+00:00", 0.5, 120, [1, 5]),
    row(4, 20, 20, "Karui", "키안세르#5047", "2026-12-13T00:00:00+00:00", 0.3, 40, [2, 79]),
    row(5, 10, 30, "Karui", "Gamma#0003", "2026-12-14T00:00:00+00:00", 0.9, 1000, [3, 79], {}),
]
rows2 = [dict(r) for r in rows1]
t1 = now - timedelta(minutes=10)
t2 = now - timedelta(minutes=5)
rows2[1] = row(2, 20, 10, "Ezomyte", "Alpha#0001", (t2 - timedelta(minutes=1)).isoformat(), 0.05, 10, [1, 4], {"UnderAttack": False})
rows2[4] = row(5, 10, 30, "Karui", "Delta#0004", "2026-12-15T00:00:00+00:00", 0.6, 900, [3, 79])

def raw(rows, at):
    return {"meta": {"last_update": at.isoformat()}, "data": rows}

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    store = WarStore(Path(tmp) / "war.sqlite3")
    s1 = _build_state(raw(rows1, t1), store.coords(), t1 + timedelta(seconds=3))
    store.save(s1)
    s2 = _build_state(raw(rows2, t2), store.coords(), t2 + timedelta(seconds=3))
    store.save(s2)
    history = json.loads(store.history_json("24h", now))
    s2["recentEvents"] = store.events(40)
    s2["historySummary"] = store.summary()
print(json.dumps({"now": now.isoformat(), "state1": s1, "state2": s2, "history": history}, ensure_ascii=False))
`;

function loadBackendFixture() {
  const run = spawnSync("python", ["-c", BACKEND_FIXTURE], {
    cwd: REPO_ROOT,
    encoding: "utf8",
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  if (run.status !== 0) {
    throw new Error(`백엔드 정복전 픽스처 생성 실패 (exit ${run.status}): ${run.stderr || run.error}`);
  }
  return JSON.parse(run.stdout);
}

const NEIGHBOR_FIELDS = ["isFrontline", "enemyNeighborCount", "friendlyNeighborCount"];
const FRAME_FIELDS = ["faction", "account", "relativeStrength", "commanders", "underAttack", "isNeutral", ...NEIGHBOR_FIELDS];
const pick = (castle, fields) => Object.fromEntries(fields.map((field) => [field, castle[field]]));

let fixture, server, WarIntelPanel, WarTimelineBar, hadWindow, prevWindow;
before(async () => {
  fixture = loadBackendFixture();
  hadWindow = "window" in globalThis;
  prevWindow = globalThis.window;
  if (!hadWindow) {
    globalThis.window = {
      matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
      localStorage: { getItem: () => null, setItem() {} },
      location: { origin: "https://pobagent.example", pathname: "/war", search: "" },
    };
  }
  server = await createServer({
    root: UI_ROOT,
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({ WarIntelPanel } = await server.ssrLoadModule("/src/war/WarIntelPanel.tsx"));
  ({ WarTimelineBar } = await server.ssrLoadModule("/src/war/WarTimelineBar.tsx"));
});
after(async () => {
  await server?.close();
  if (!hadWindow) delete globalThis.window;
  else globalThis.window = prevWindow;
});

test("/war 경로는 페이지뷰 war 버킷이고 비슷한 경로는 아니다", () => {
  assert.equal(classifyPageviewBucket("/war"), "war");
  assert.equal(classifyPageviewBucket("/war/"), "war");
  assert.equal(classifyPageviewBucket("/war?castle=18"), "war");
  assert.equal(classifyPageviewBucket("/war/castle/18"), "war");
  assert.equal(classifyPageviewBucket("/warlord"), null);
  assert.equal(classifyPageviewBucket("/db"), "db");
});

test("딥링크는 성채 0~99, 계정, 세력만 받고 buildWarUrl과 왕복한다", () => {
  assert.equal(WAR_ROUTE_PATH, "/war");
  assert.equal(isWarPath("/war"), true);
  assert.equal(isWarPath("/war/"), true);
  assert.equal(isWarPath("/war/x"), true);
  assert.equal(isWarPath("/warx"), false);
  assert.equal(isWarPath("/db/war"), false);

  assert.deepEqual(parseWarQuery("?castle=18&account=%ED%82%A4%EC%95%88%EC%84%B8%EB%A5%B4%235047&faction=ezomyte"), {
    castle: 18,
    account: "키안세르#5047",
    faction: "Ezomyte",
  });
  for (const bad of ["018", "-1", "1.5", "100", "", "abc", " "]) {
    assert.equal(parseWarQuery(`castle=${bad}`).castle, null, `castle=${bad}`);
  }
  assert.equal(parseWarQuery("castle=0").castle, 0);
  assert.equal(parseWarQuery("castle=99").castle, 99);
  assert.equal(parseWarQuery("faction=Atlantis").faction, null);
  assert.equal(parseWarQuery(`account=${"a".repeat(65)}`).account, null);
  assert.equal(parseWarQuery("account=%01bad").account, null);

  assert.equal(buildWarUrl({}), "/war");
  assert.equal(buildWarUrl({ castle: 18 }), "/war?castle=18");
  assert.equal(buildWarUrl({ castle: 100 }), "/war");
  const url = buildWarUrl({ castle: 4, account: "키안세르#5047", faction: "Karui" });
  assert.ok(url.includes("%235047"), url);
  assert.deepEqual(parseWarQuery(url.slice(url.indexOf("?"))), { castle: 4, account: "키안세르#5047", faction: "Karui" });
});

test("전선 재계산은 백엔드 _graph와 같은 값을 낸다(중립 이웃 제외, 중립지는 전선 아님)", () => {
  for (const state of [fixture.state1, fixture.state2]) {
    assert.deepEqual(recomputeFrontlines(state.castles), state.castles);
  }
  const neutral = fixture.state1.castles.find((castle) => castle.index === 79);
  assert.equal(neutral.isNeutral, true);
  assert.equal(neutral.isEstimatedCoords, true);
  assert.equal(neutral.isFrontline, false);
});

test("기록 프레임을 현재 지도에 겹치면 그 시점의 백엔드 전황과 세력·전선이 같다", () => {
  const { frames } = fixture.history;
  assert.equal(frames.length, 2);
  const base = fixture.state2.castles;

  const first = resolveTimelapseCastles(base, frames[0], null);
  assert.deepEqual(first.missingIndices, []);
  assert.equal(first.flippedIndices.size, 0);
  assert.deepEqual(
    first.castles.map((castle) => pick(castle, FRAME_FIELDS)),
    fixture.state1.castles.map((castle) => pick(castle, FRAME_FIELDS)),
  );
  assert.deepEqual(countFactions(first.castles), frames[0].factions);
  const castle2 = first.castles.find((castle) => castle.index === 2);
  // 그 시점의 군주가 지금과 다르면 현재 점령 시각을 옮겨 붙이지 않는다.
  assert.equal(castle2.captured, null);
  assert.deepEqual(castle2.flags, { UnderAttack: true });
  assert.equal(first.castles.find((castle) => castle.index === 1).captured, fixture.state1.castles[0].captured);

  const second = resolveTimelapseCastles(base, frames[1], frames[0]);
  assert.deepEqual([...second.flippedIndices], [2]);
  assert.deepEqual(
    second.castles.map((castle) => pick(castle, FRAME_FIELDS)),
    fixture.state2.castles.map((castle) => pick(castle, FRAME_FIELDS)),
  );
  const flips = fixture.history.events.filter((event) => event.eventType === "faction_flip").map((e) => e.castleIndex);
  assert.deepEqual(flips, [...second.flippedIndices]);

  // 프레임에 없는 성채는 지도에서 빼고 따로 알린다.
  const partial = { ...frames[0], castles: { ...frames[0].castles } };
  delete partial.castles["79"];
  const view = resolveTimelapseCastles(base, partial, null);
  assert.deepEqual(view.missingIndices, [79]);
  assert.equal(view.castles.some((castle) => castle.index === 79), false);

  assert.throws(() => decodeFactionCode("X"), /세력 코드/);
  assert.throws(
    () => resolveTimelapseCastles(base, { ...frames[0], castles: { 1: ["Z", 0, 0, null, 0] } }, null),
    /세력 코드/,
  );
});

test("점령 연대기는 공식 점령 시각 순서로 칠하고 마지막 단계가 현재 지도와 같다", () => {
  const castles = fixture.state2.castles;
  const steps = buildChronicleSteps(castles);
  const captured = castles.filter((castle) => !castle.isNeutral);
  assert.equal(steps.length, captured.length);
  assert.deepEqual(steps.at(-1).castles, castles);
  assert.deepEqual(steps.at(-1).factions, fixture.state2.factions);
  // 가장 먼저 점령된 #1만 첫 단계에 칠해진다.
  assert.deepEqual(steps[0].capturedIndices, [1]);
  assert.deepEqual(
    steps[0].castles.filter((castle) => !castle.isNeutral).map((castle) => castle.index),
    [1],
  );
  for (const step of steps) {
    const total = Object.values(step.factions).reduce((sum, count) => sum + count, 0);
    assert.equal(total, castles.length);
    assert.equal(step.castles.find((castle) => castle.index === 79).isNeutral, true);
  }
  // 공격 여부는 현재 상태라 마지막 단계 전에는 그리지 않는다(state1에서 #2가 공격받는 중).
  const sieged = buildChronicleSteps(fixture.state1.castles);
  assert.equal(sieged.at(-1).castles.find((castle) => castle.index === 2).underAttack, true);
  assert.ok(sieged.slice(0, -1).some((step) => step.castles.find((castle) => castle.index === 2).faction === "Maraketh"));
  for (const step of sieged.slice(0, -1)) {
    assert.equal(step.castles.some((castle) => castle.underAttack), false, step.timestamp);
    assert.equal(step.castles.some((castle) => Object.keys(castle.flags).length > 0), false, step.timestamp);
  }
  const times = steps.map((step) => Date.parse(step.timestamp));
  assert.deepEqual([...times].sort((a, b) => a - b), times);

  const grouped = buildChronicleSteps(castles, 2);
  assert.equal(grouped.length, 2);
  assert.equal(grouped.flatMap((step) => step.capturedIndices).length, captured.length);
  assert.deepEqual(buildChronicleSteps(castles.filter((castle) => castle.isNeutral)), []);
  assert.throws(() => buildChronicleSteps(castles, 0), /단계 수/);
  assert.throws(
    () => buildChronicleSteps([{ ...captured[0], captured: null }]),
    /점령 시각이 없습니다/,
  );
});

test("공성 타겟은 공격받는 중 → 전선 → 낮은 방어력 → 많은 사령관 순이고 조건을 모두 적용한다", () => {
  const castles = fixture.state1.castles;
  const all = filterSiegeTargets(castles, DEFAULT_TARGET_FILTER);
  assert.equal(all.some((castle) => castle.isNeutral), false);
  assert.equal(all[0].index, 2, "공격받는 #2가 맨 앞");
  for (let i = 1; i < all.length; i += 1) {
    const [a, b] = [all[i - 1], all[i]];
    const key = (c) => [Number(!c.underAttack), Number(!c.isFrontline), c.relativeStrength, -c.commanders, c.index];
    const ka = key(a);
    const kb = key(b);
    const cmp = ka.findIndex((value, j) => value !== kb[j]);
    assert.ok(cmp === -1 || ka[cmp] < kb[cmp], `${a.index} before ${b.index}`);
  }
  const weakKarui = filterSiegeTargets(castles, { ...DEFAULT_TARGET_FILTER, faction: "Karui", maxStrength: 0.5 });
  assert.deepEqual(weakKarui.map((castle) => castle.index), [4]);
  assert.deepEqual(
    filterSiegeTargets(castles, { ...DEFAULT_TARGET_FILTER, minCommanders: 150, maxCommanders: 600 }).map((c) => c.index),
    [2, 1],
  );
  assert.deepEqual(filterSiegeTargets(castles, { ...DEFAULT_TARGET_FILTER, underAttackOnly: true }).map((c) => c.index), [2]);
  assert.equal(
    filterSiegeTargets(castles, { ...DEFAULT_TARGET_FILTER, frontlineOnly: true }).every((castle) => castle.isFrontline),
    true,
  );
  assert.deepEqual(filterSiegeTargets(castles, { ...DEFAULT_TARGET_FILTER, faction: "Neutral" }).map((c) => c.index), [79]);
  assert.deepEqual(filterSiegeTargets(castles, { ...DEFAULT_TARGET_FILTER, query: "#5" }).map((c) => c.index), [5]);
  assert.deepEqual(filterSiegeTargets(castles, { ...DEFAULT_TARGET_FILTER, query: "alpha" }).map((c) => c.index).sort(), [1, 3]);
  // 공격·전선·방어력이 같으면 사령관이 많은 성채(값진 목표)가 먼저, 그다음 번호 순이다.
  const tied = fixture.state1.castles
    .filter((castle) => castle.index === 3 || castle.index === 4)
    .map((castle) => ({ ...castle, relativeStrength: 0.3, isFrontline: true, underAttack: false }));
  assert.deepEqual(filterSiegeTargets(tied, DEFAULT_TARGET_FILTER).map((c) => [c.index, c.commanders]), [[3, 120], [4, 40]]);
  const sameCommanders = tied.map((castle) => ({ ...castle, commanders: 50 }));
  assert.deepEqual(filterSiegeTargets([...sameCommanders].reverse(), DEFAULT_TARGET_FILTER).map((c) => c.index), [3, 4]);
  assert.equal(matchesWarQuery({ index: 4, account: "키안세르#5047" }, "키안"), true);
  assert.equal(matchesWarQuery({ index: 4, account: null }, "키안"), false);
});

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    map,
  };
}

test("관심 목록은 localStorage에 왕복 저장되고 깨진 값은 경고 후 빈 목록으로 시작한다", () => {
  const storage = memoryStorage();
  assert.deepEqual(loadWarWatchlist(storage), { castles: [], accounts: [] });
  let list = toggleWatchCastle({ castles: [], accounts: [] }, 18);
  list = toggleWatchAccount(list, "키안세르#5047");
  list = toggleWatchCastle(list, 84);
  saveWarWatchlist(list, storage);
  assert.deepEqual(loadWarWatchlist(storage), { castles: [18, 84], accounts: ["키안세르#5047"] });
  list = toggleWatchCastle(list, 18);
  list = toggleWatchAccount(list, "키안세르#5047");
  assert.deepEqual(list, { castles: [84], accounts: [] });

  const warnings = [];
  const originalWarn = console.warn;
  console.warn = (...args) => warnings.push(args.join(" "));
  try {
    for (const broken of ["{", "[]", '{"castles":[-1],"accounts":[]}', '{"castles":[1],"accounts":[""]}']) {
      const bad = memoryStorage({ [WAR_WATCHLIST_STORAGE_KEY]: broken });
      assert.deepEqual(loadWarWatchlist(bad), { castles: [], accounts: [] }, broken);
    }
  } finally {
    console.warn = originalWarn;
  }
  assert.equal(warnings.length, 4);

  const failing = { setItem() { throw new Error("QuotaExceededError"); } };
  assert.throws(() => saveWarWatchlist(list, failing), /QuotaExceededError/);

  const alerts = watchlistAlerts({ castles: [2], accounts: ["Delta#0004"] }, fixture.state2.recentEvents);
  assert.deepEqual([...alerts.keys()].sort(), [2, 5]);
  assert.equal(alerts.get(5).eventType, "lord_change");
});

test("세 언어 사전은 키와 자리표시자가 같고 세력은 공식 번역 이름을 쓴다", () => {
  const dicts = { ko: warText("ko"), en: warText("en"), ja: warText("ja") };
  const keys = Object.keys(dicts.en).sort();
  const placeholders = (value) => [...value.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
  for (const [lang, dict] of Object.entries(dicts)) {
    assert.deepEqual(Object.keys(dict).sort(), keys, lang);
    for (const key of keys) {
      assert.equal(typeof dict[key], "string");
      assert.ok(dict[key].trim().length > 0, `${lang}.${key}`);
      assert.deepEqual(placeholders(dict[key]), placeholders(dicts.en[key]), `${lang}.${key}`);
    }
  }
  assert.equal(warText("zh-tw"), dicts.en);
  assert.deepEqual(
    ["Ezomyte", "Maraketh", "Karui", "Neutral"].map((f) => [warFactionLabel(f, "ko"), warFactionLabel(f, "ja")]),
    [["에조미어", "エゾマイト"], ["마라케스", "マラケス"], ["카루이", "カルイ"], ["중립", "中立"]],
  );
  // 캔버스(WarAtlasCanvas.tsx)가 읽는 키가 모두 있다.
  const canvasSrc = fs.readFileSync(path.join(UI_ROOT, "src/war/WarAtlasCanvas.tsx"), "utf8");
  for (const m of canvasSrc.matchAll(/\btxt\.(\w+)/g)) assert.ok(keys.includes(m[1]), `canvas key ${m[1]}`);
  assert.equal(fillWarText("{count} / {missing}", { count: 3 }), "3 / {missing}");
});

test("이벤트 문구·상대 시각·UTC 표기는 다섯 종류 이벤트와 세 언어를 모두 다룬다", () => {
  const base = { id: 1, snapshotId: 2, occurredAt: "2026-12-17T03:00:00Z", castleIndex: 2, prevStrength: 0.1, newStrength: 0.2 };
  const flip = { ...base, eventType: "faction_flip", prevFaction: "Maraketh", newFaction: "Ezomyte", prevAccount: "B#2", newAccount: "A#1" };
  assert.equal(warEventLabel(flip, "ko"), "세력 전환: 마라케스 → 에조미어");
  assert.equal(warEventLabel(flip, "en"), "Faction flip: Maraketh → Ezomyte");
  assert.equal(warEventLabel(flip, "ja"), "勢力交代: マラケス → エゾマイト");
  assert.equal(warEventLabel({ ...flip, eventType: "lord_change", prevFaction: "Karui", newFaction: "Karui" }, "en"), "Lord change: B#2 → A#1");
  assert.equal(
    warEventLabel({ ...flip, eventType: "first_capture", prevFaction: "Neutral", prevAccount: null }, "ko"),
    "최초 점령: 에조미어 (A#1)",
  );
  assert.equal(warEventLabel({ ...flip, eventType: "siege_start" }, "en"), "Siege began: Ezomyte (A#1)");
  assert.equal(warEventLabel({ ...flip, eventType: "siege_end" }, "ja"), "攻城終了: エゾマイト (A#1)");
  for (const event of fixture.history.events) {
    for (const lang of ["ko", "en", "ja"]) assert.ok(warEventLabel(event, lang).length > 0);
  }

  const now = Date.parse("2026-12-17T12:00:00Z");
  assert.equal(formatWarRelativeTime("2026-12-17T11:59:30Z", "ko", now), "방금 전");
  assert.equal(formatWarRelativeTime("2026-12-17T12:05:00Z", "en", now), "just now");
  assert.equal(formatWarRelativeTime("2026-12-17T11:55:00Z", "ko", now), "5분 전");
  assert.equal(formatWarRelativeTime("2026-12-17T09:00:00Z", "en", now), "3h ago");
  assert.equal(formatWarRelativeTime("2026-12-15T12:00:00Z", "ja", now), "2日前");
  assert.equal(formatWarRelativeTime("not-a-date", "ko", now), "not-a-date");
  assert.equal(formatWarUtcShort("2026-12-07T05:09:00+09:00"), "12-06 20:09 UTC");
  assert.equal(formatWarUtcShort("garbage"), "garbage");
});

const noop = () => {};
function renderPanel(overrides = {}) {
  return renderToStaticMarkup(
    h(WarIntelPanel, {
      lang: "ko",
      activeTab: "castle",
      onTabChange: noop,
      state: fixture.state2,
      castles: fixture.state2.castles,
      selectedCastleIndex: null,
      selectedCastleDetail: null,
      loadingCastleDetail: false,
      highlightedAccount: null,
      watchlist: { castles: [], accounts: [] },
      targetFilter: DEFAULT_TARGET_FILTER,
      onTargetFilterChange: noop,
      onSelectCastle: noop,
      onSelectAccount: noop,
      onToggleWatchCastle: noop,
      onToggleWatchAccount: noop,
      onCopyShareLink: noop,
      ...overrides,
    }),
  );
}

function castleDetail(index) {
  const state = fixture.state2;
  const castle = state.castles.find((c) => c.index === index);
  return {
    castle,
    neighbors: castle.adjacentIndices.map((i) => state.castles.find((c) => c.index === i)),
    events: state.recentEvents.filter((event) => event.castleIndex === index),
    lordCastles: state.castles.filter((c) => castle.account && c.account === castle.account).map((c) => c.index),
  };
}

test("성채 탭은 선택한 성채의 군주·지표·인접 성채·이력과 관심/공유 버튼을 보여 준다", () => {
  const empty = renderPanel();
  assert.match(empty, /성채를 선택하세요/);
  assert.match(empty, /role="tab"[^>]*aria-selected="true"[^>]*>.*?성채/);

  const html = renderPanel({ selectedCastleIndex: 2, selectedCastleDetail: castleDetail(2) });
  assert.match(html, /성채 #2/);
  assert.match(html, /war-badge-ezomyte">에조미어/);
  assert.match(html, /Alpha#0001/);
  assert.match(html, /5%/);
  assert.match(html, /이 성채 링크 복사/);
  assert.match(html, /관심 성채로 등록/);
  assert.match(html, /이 군주의 성채를 지도에 강조/);
  assert.match(html, /세력 전환: 마라케스 → 에조미어/);
  assert.match(html, /공성 종료/);
  // 인접 성채 #1, #4와 같은 군주의 다른 성채 #1, #3 바로가기.
  assert.ok(html.includes("#1") && html.includes("#4") && html.includes("#3"));

  const loading = renderPanel({ selectedCastleIndex: 2, selectedCastleDetail: castleDetail(1), loadingCastleDetail: true });
  assert.match(loading, /이력을 불러오는 중/);
  assert.doesNotMatch(loading, /세력 전환/);

  const missing = renderPanel({ selectedCastleIndex: 42 });
  assert.match(missing, /성채 #42/);
  assert.match(missing, /이 성채 정보가 없습니다/);

  const watched = renderPanel({
    selectedCastleIndex: 2,
    watchlist: { castles: [2], accounts: ["Alpha#0001"] },
    highlightedAccount: "Alpha#0001",
  });
  assert.match(watched, /관심 성채에서 빼기/);
  assert.match(watched, /관심 군주에서 빼기/);
  assert.match(watched, /강조 해제/);

  const neutral = renderPanel({ lang: "en", selectedCastleIndex: 79 });
  assert.match(neutral, /Unclaimed castle/);
  assert.match(neutral, /estimated position/);
  assert.doesNotMatch(neutral, /Copy link[\s\S]*Highlight this lord/);
});

test("랭킹·피드·타겟 탭은 백엔드 순서를 그대로 그리고 관심 목록 변화를 표시한다", () => {
  const rankings = renderPanel({ activeTab: "rankings", lang: "en" });
  const lords = fixture.state2.lords.map((lord) => lord.account);
  const positions = lords.map((account) => rankings.indexOf(account));
  assert.ok(positions.every((pos) => pos >= 0), "every lord rendered");
  assert.deepEqual([...positions].sort((a, b) => a - b), positions);
  assert.match(rankings, /Top lords/);

  const feed = renderPanel({ activeTab: "feed", lang: "ja" });
  assert.match(feed, /勢力交代: マラケス → エゾマイト/);
  assert.match(feed, /君主交代: Gamma#0003 → Delta#0004/);
  for (const capture of fixture.state2.recentCaptures) assert.ok(feed.includes(`#${capture.index}`));
  const quietFeed = renderPanel({ activeTab: "feed", state: { ...fixture.state2, recentEvents: [] } });
  assert.match(quietFeed, /서버가 변화를 기록하기 시작하면/);

  const finder = renderPanel({ activeTab: "finder" });
  const order = filterSiegeTargets(fixture.state2.castles, DEFAULT_TARGET_FILTER).map((c) => `#${c.index}<`);
  const at = order.map((token) => finder.indexOf(token));
  assert.ok(at.every((pos) => pos >= 0), "every target rendered");
  assert.deepEqual([...at].sort((a, b) => a - b), at);
  assert.match(finder, new RegExp(`취약 순 ${order.length}곳`));
  assert.match(finder, /이 브라우저에 관심 목록으로 저장됩니다/);

  const watching = renderPanel({ activeTab: "finder", watchlist: { castles: [5], accounts: ["키안세르#5047"] } });
  assert.match(watching, /군주 교체: Gamma#0003 → Delta#0004/);
  assert.match(watching, /현재 성채 1곳/);
});

test("타임라인 바는 모드별로 재생 도구·스크러버·이벤트 마커를 그린다", () => {
  const props = {
    lang: "ko",
    mode: "timelapse",
    onModeChange: noop,
    historyWindow: "24h",
    onHistoryWindowChange: noop,
    playing: false,
    onTogglePlay: noop,
    speed: 4,
    onSpeedChange: noop,
    frameIndex: 1,
    frameCount: 2,
    onSeekFrame: noop,
    currentTimestamp: fixture.history.frames[1].capturedAt,
    currentFactions: fixture.history.frames[1].factions,
    snapshotCount: fixture.history.summary.snapshotCount,
    historyLoading: false,
    eventMarkers: [{ frameIndex: 1, eventType: "faction_flip" }],
  };
  const timelapse = renderToStaticMarkup(h(WarTimelineBar, props));
  assert.match(timelapse, /type="range"[^>]*max="1"/);
  assert.match(timelapse, /war-timeline-marker is-faction-flip" style="left:100%"/);
  assert.match(timelapse, /aria-checked="true"[^>]*>4x/);
  assert.match(timelapse, /2 \/ 2/);
  assert.match(timelapse, /스냅샷 2개/);
  assert.match(timelapse, /24시간/);

  const live = renderToStaticMarkup(h(WarTimelineBar, { ...props, mode: "live" }));
  assert.doesNotMatch(live, /type="range"/);
  assert.doesNotMatch(live, /24시간/);
  assert.match(live, /가장 최근 현황/);

  const loading = renderToStaticMarkup(h(WarTimelineBar, { ...props, historyLoading: true }));
  assert.match(loading, /기록을 불러오는 중/);
  assert.match(loading, /aria-label="재생"[^>]*disabled=""/);

  const empty = renderToStaticMarkup(h(WarTimelineBar, { ...props, frameCount: 0, frameIndex: 0, eventMarkers: [] }));
  assert.match(empty, /아직 저장된 스냅샷이 없습니다/);

  const chronicle = renderToStaticMarkup(h(WarTimelineBar, { ...props, mode: "chronicle", lang: "en" }));
  assert.match(chronicle, /Not a recording/);
});

test("정복전 화면에는 4각 반짝임 아이콘을 쓰지 않는다", () => {
  const dir = path.join(UI_ROOT, "src/war");
  const sources = fs.readdirSync(dir).filter((name) => /\.(tsx?|css)$/.test(name));
  const files = [...sources.map((name) => path.join(dir, name)), path.join(UI_ROOT, "src/components/SiteHeader.tsx")];
  for (const file of files) {
    const src = fs.readFileSync(file, "utf8");
    assert.doesNotMatch(src, /\bSparkles\b|\bWandSparkles\b|\bSparkle\b|✨/, file);
  }
  const html = renderPanel({ selectedCastleIndex: 2 }) + renderPanel({ activeTab: "finder" });
  assert.doesNotMatch(html, /lucide-sparkle/);
});
