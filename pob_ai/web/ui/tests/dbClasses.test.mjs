// DB 클래스 탭 회귀 테스트: 전직·혈통 카탈로그(classTreeData)와 클래스 화면 정적 불변식.
// 카탈로그는 로컬 정적 DB 번들(pob_ai/out/db/{game}/tree-layout.json.gz)의 실제 트리로 검증한다.
// 번들이 없으면 해당 테스트는 사유와 함께 건너뛴다(python -m pob_ai.web.build_db_bundle --out pob_ai/out/db).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import { createServer } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");
const DB_DIR = path.resolve(__dirname, "../../../out/db");
const GAMES = ["poe1", "poe2"];
const layoutPath = (game) => path.join(DB_DIR, game, "tree-layout.json.gz");
const missingLayouts = GAMES.filter((game) => !fs.existsSync(layoutPath(game)));
const NEEDS_DB =
  missingLayouts.length > 0
    ? { skip: `로컬 정적 DB 번들의 트리 레이아웃이 없습니다: ${missingLayouts.join(", ")}` }
    : {};

// 캔버스가 그리지 않는 노드 종류(classTreeData의 연결선 규칙과 같은 기준)
const UNDRAWN_EDGE_TYPES = new Set(["ClassStart", "Mastery", "OnlyImage"]);

let server;
let toClassSlug;
let buildClassDbCatalog;
let resolveSelectedAscendancy;
let getVisibleAscendancyView;
const layouts = {};
const catalogs = {};

function readLayout(game) {
  return JSON.parse(zlib.gunzipSync(fs.readFileSync(layoutPath(game))).toString("utf8"));
}

before(async () => {
  server = await createServer({
    root: UI_ROOT,
    configFile: false,
    logLevel: "error",
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  const mod = await server.ssrLoadModule("/src/db/classTreeData.ts");
  ({ toClassSlug, buildClassDbCatalog, resolveSelectedAscendancy, getVisibleAscendancyView } = mod);
  if (missingLayouts.length === 0) {
    for (const game of GAMES) {
      layouts[game] = readLayout(game);
      catalogs[game] = buildClassDbCatalog(layouts[game]);
    }
  }
});

after(async () => {
  await server?.close();
});

function prerequisitesOf(node) {
  return node.unlockConstraint?.nodes ?? node.unlockConstraintNodes ?? [];
}

function rawAscendancyNodes(layout, keys) {
  return layout.nodes.filter((n) => n.ascendancy && keys.includes(n.ascendancy) && n.type !== "OnlyImage");
}

function pairKey(a, b) {
  return a < b ? `${a}-${b}` : `${b}-${a}`;
}

function entry(game, slug) {
  const found = catalogs[game].bySlug.get(slug);
  assert.ok(found, `${game} 카탈로그에 ${slug} 전직이 없습니다`);
  return found;
}

test("toClassSlug makes the same address as the backend db_store.to_class_slug", () => {
  // 기대값은 pob_ai.web.db_store.to_class_slug의 실제 출력이다.
  const cases = [
    ["Abyssal Lich", "abyssal-lich"],
    ["Master at Arms", "master-at-arms"],
    ["  Smith  of   Kitava  ", "smith-of-kitava"],
    ["K'Tash", "k-tash"],
    ["--A__b--", "a-b"],
    ["WITCH", "witch"],
    ["Witch\t\n", "witch"],
    ["İstanbul", "i-stanbul"],
    ["Kelvin", "kelvin"],
    ["Straße", "stra-e"],
    ["リッチ", ""],
    ["﻿Witch​", "witch"],
    ["Witch Hunter", "witch-hunter"],
    ["Acolyte of Chayula 2", "acolyte-of-chayula-2"],
    ["", ""],
  ];
  for (const [name, slug] of cases) {
    assert.equal(toClassSlug(name), slug, JSON.stringify(name));
  }
});

test("every class, ascendancy and bloodline gets one address of its own", NEEDS_DB, () => {
  for (const game of GAMES) {
    const roster = layouts[game].characterClasses;
    const catalog = catalogs[game];
    assert.deepEqual(
      new Set(catalog.classes.map((c) => c.name)),
      new Set(roster.classes.map((c) => c.name)),
      game,
    );
    for (const cls of roster.classes) {
      const built = catalog.classBySlug.get(toClassSlug(cls.name));
      assert.ok(built, `${game} ${cls.name}`);
      assert.deepEqual(
        built.ascendancies.map((a) => [a.name, a.className, a.isSecondary]),
        cls.ascendancies.map((a) => [a.name, cls.name, false]),
      );
    }
    const secondaries = roster.secondaryAscendancies ?? [];
    assert.deepEqual(
      catalog.secondaryAscendancies.map((a) => [a.name, a.className, a.isSecondary]),
      secondaries.map((a) => [a.name, null, true]),
    );
    // 백엔드 _class_index는 직업·전직·혈통 주소가 겹치면 예외를 낸다. 프런트도 겹침 없이 같은 수를 가져야 한다.
    const ascCount = roster.classes.reduce((sum, c) => sum + c.ascendancies.length, 0) + secondaries.length;
    const slugs = [...catalog.classBySlug.keys(), ...catalog.bySlug.keys()];
    assert.equal(catalog.allAscendancies.length, ascCount, game);
    assert.equal(new Set(slugs).size, roster.classes.length + ascCount, `${game} 주소 중복`);
    assert.ok(slugs.every((slug) => /^[a-z0-9][a-z0-9-]*$/.test(slug)), game);
  }
});

test("each ascendancy has its nodes, one start, its medal and bounds around them", NEEDS_DB, () => {
  for (const game of GAMES) {
    for (const asc of catalogs[game].allAscendancies) {
      const label = `${game} ${asc.name}`;
      const keys = [asc.name, asc.internalName, asc.replacedAscendancy].filter(Boolean);
      const raw = rawAscendancyNodes(layouts[game], keys);
      assert.ok(raw.length > 0, label);
      assert.deepEqual(
        asc.nodes.map((n) => n.id).sort((a, b) => a - b),
        raw.map((n) => n.id).sort((a, b) => a - b),
        label,
      );
      const starts = asc.nodes.filter((n) => n.isAscendancyStart || n.type === "AscendClassStart");
      assert.equal(starts.length, 1, label);
      assert.equal(asc.startNode?.id, starts[0].id, label);
      assert.equal(asc.backdrop?.name, asc.name, label);
      const { minX, maxX, minY, maxY } = asc.bounds;
      for (const n of asc.nodes) {
        assert.ok(n.x > minX && n.x < maxX && n.y > minY && n.y < maxY, `${label} ${n.id}`);
      }
      const bd = asc.backdrop;
      assert.ok(bd.x - bd.width / 2 >= minX && bd.x + bd.width / 2 <= maxX, label);
      assert.ok(bd.y - bd.height / 2 >= minY && bd.y + bd.height / 2 <= maxY, label);
      assert.equal(asc.notables.length + asc.smallNodes.length, asc.nodes.length - 1, label);
    }
  }
});

test("edges join linked nodes once and curved edges follow their orbit", NEEDS_DB, () => {
  let curved = 0;
  for (const game of GAMES) {
    for (const asc of catalogs[game].allAscendancies) {
      const label = `${game} ${asc.name}`;
      const drawn = new Map(asc.nodes.filter((n) => !UNDRAWN_EDGE_TYPES.has(n.type)).map((n) => [n.id, n]));
      const expected = new Set();
      for (const n of drawn.values()) {
        for (const id of n.linked) if (drawn.has(id)) expected.add(pairKey(n.id, id));
      }
      const got = asc.edges.map((e) => pairKey(e.a.id, e.b.id));
      assert.equal(new Set(got).size, got.length, `${label} 연결선 중복`);
      assert.deepEqual(new Set(got), expected, label);
      for (const e of asc.edges) {
        const arc = e.a.arcs?.[e.b.id] ?? e.b.arcs?.[e.a.id];
        if (!arc) {
          assert.equal(e.orbitX, null, label);
          assert.equal(e.orbitY, null, label);
          continue;
        }
        curved += 1;
        assert.equal(e.orbitX, arc.orbitX, label);
        assert.equal(e.orbitY, arc.orbitY, label);
        // 렌더러는 한쪽 끝점으로 반지름을 잡는다. 두 끝점이 같은 궤도 위에 있어야 호가 노드를 잇는다.
        const ra = Math.hypot(e.a.x - arc.orbitX, e.a.y - arc.orbitY);
        const rb = Math.hypot(e.b.x - arc.orbitX, e.b.y - arc.orbitY);
        assert.ok(Math.abs(ra - rb) <= ra * 0.01, `${label} ${e.a.id}-${e.b.id}`);
      }
    }
  }
  assert.ok(curved > 0, "PoE 2 전직에는 곡선 연결선이 있어야 한다");
});

test("Abyssal Lich shows Lich's tree with its own passives and leaves Lich untouched", NEEDS_DB, () => {
  const layout = readLayout("poe2");
  const rawLich = rawAscendancyNodes(layout, ["Lich"]);
  const before = JSON.stringify(rawLich);
  const catalog = buildClassDbCatalog(layout);
  assert.equal(JSON.stringify(rawLich), before, "원본 Lich 노드가 바뀌었습니다");

  const abyssal = catalog.bySlug.get("abyssal-lich");
  const lich = catalog.bySlug.get("lich");
  assert.equal(abyssal.replacedAscendancy, "Lich");
  assert.equal(lich.replacedAscendancy, null);
  assert.equal(abyssal.backdrop.replace, "Lich");
  const rawById = new Map(rawLich.map((n) => [n.id, n]));
  assert.deepEqual(new Set(abyssal.nodes.map((n) => n.id)), new Set(rawById.keys()));
  assert.deepEqual(new Set(lich.nodes.map((n) => n.id)), new Set(rawById.keys()));

  let switched = 0;
  for (const node of abyssal.nodes) {
    const raw = rawById.get(node.id);
    const option = raw.switchableOptions?.["Abyssal Lich"];
    if (!option) {
      assert.equal(node, raw);
      continue;
    }
    switched += 1;
    assert.equal(node.name, option.name);
    assert.deepEqual(node.stats, option.stats);
    assert.equal(node.variantId, option.id);
    assert.equal(node.icon, option.icon ?? raw.icon);
  }
  assert.ok(switched > 0, "Abyssal Lich 교체 노드가 없습니다");
  for (const node of lich.nodes) {
    const raw = rawById.get(node.id);
    assert.equal(node.name, raw.name);
    assert.deepEqual(node.stats, raw.stats);
    assert.equal(node.variantId, raw.variantId);
  }
  assert.ok(abyssal.grantedSkills.includes("Abyssal Apparition"));
  assert.equal(lich.grantedSkills.includes("Abyssal Apparition"), false);
});

test("a passive lists exactly the hidden passives it unlocks, such as Oracle's The Unseen Path", NEEDS_DB, () => {
  for (const game of GAMES) {
    const unlocks = new Map();
    for (const node of layouts[game].nodes) {
      for (const id of prerequisitesOf(node)) unlocks.set(id, [...(unlocks.get(id) ?? []), node.id]);
    }
    for (const asc of catalogs[game].allAscendancies) {
      const expected = asc.nodes.filter((n) => unlocks.has(n.id)).map((n) => [n.id, unlocks.get(n.id)]);
      const got = [...asc.unlocksHiddenByNodeId].map(([id, nodes]) => [id, nodes.map((n) => n.id)]);
      assert.deepEqual(new Map(got), new Map(expected), `${game} ${asc.name}`);
    }
  }
  const oracle = entry("poe2", "oracle");
  assert.equal(oracle.unlocksHiddenByNodeId.size, 1);
  const [[pathId, hidden]] = [...oracle.unlocksHiddenByNodeId];
  assert.equal(oracle.nodeById.get(pathId).name, "The Unseen Path");
  assert.ok(hidden.length > 1);
  for (const node of hidden) {
    assert.ok(!node.ascendancy, "숨은 노드는 메인 트리 노드다");
    assert.equal(node.unlockConstraint?.ascendancy ?? node.unlockConstraintAscendancy, "Oracle");
  }
});

test("choice and free counts come from the ascendancy's own nodes", NEEDS_DB, () => {
  let choices = 0;
  let free = 0;
  for (const asc of catalogs.poe2.allAscendancies) {
    const passives = asc.nodes.filter((n) => n !== asc.startNode);
    assert.equal(asc.variantNodeCount, passives.filter((n) => n.variantOptions?.length).length, asc.name);
    assert.equal(asc.freeNodeCount, passives.filter((n) => n.isFreeAllocate).length, asc.name);
    choices += asc.variantNodeCount;
    free += asc.freeNodeCount;
  }
  assert.ok(choices > 0 && free > 0, "PoE 2에는 선택형·무료 전직 노드가 있다");
  const masterAtArms = entry("poe2", "master-at-arms");
  assert.ok(masterAtArms.notables.some((n) => n.isFreeAllocate && n.name.startsWith("Weapon Mastery")));
});

test("granted skills read both 'Grants Skill: X' (PoE 2) and 'Grants Level 20 X' (PoE 1)", NEEDS_DB, () => {
  const grants = /^Grants (?:Skill: |Level \d+ )(.+)$/;
  for (const game of GAMES) {
    let total = 0;
    for (const asc of catalogs[game].allAscendancies) {
      const lines = asc.nodes.flatMap((n) => [
        ...(n.stats ?? []),
        ...(n.variantOptions ?? []).flatMap((o) => o.stats ?? []),
      ]);
      const expected = new Set(
        lines.flatMap((s) => s.split("\n")).map((l) => grants.exec(l.trim())?.[1]).filter(Boolean),
      );
      total += expected.size;
      assert.deepEqual(new Set(asc.grantedSkills), expected, `${game} ${asc.name}`);
    }
    assert.ok(total > 0, `${game} 전직에는 부여 스킬이 있다`);
  }
  assert.ok(entry("poe1", "assassin").grantedSkills.includes("Assassin's Mark"));
});

test("with the skill dictionary, bare PoE 1 'Grants X' skills such as Primal Aegis are counted too", NEEDS_DB, () => {
  const skills = new Map([
    ["primal aegis", { id: "PrimalAegis", name: "Primal Aegis" }],
    ["embrace madness", { id: "EmbraceMadness", name: "Embrace Madness" }],
  ]);
  const withDictionary = buildClassDbCatalog(layouts.poe1, skills);
  const elementalist = withDictionary.bySlug.get("elementalist");
  assert.ok(elementalist.grantedSkills.includes("Primal Aegis"));
  assert.equal(entry("poe1", "elementalist").grantedSkills.includes("Primal Aegis"), false);
  const embracing = withDictionary.allAscendancies.filter((a) => a.grantedSkills.includes("Embrace Madness"));
  assert.deepEqual(
    embracing.map((a) => a.name),
    ["Delirious Bloodline"],
  );
  for (const asc of withDictionary.allAscendancies) {
    const without = catalogs.poe1.bySlug.get(asc.slug).grantedSkills;
    const added = asc.grantedSkills.filter((s) => !without.includes(s));
    assert.ok(added.every((s) => s === "Primal Aegis" || s === "Embrace Madness"), asc.name);
  }
});

function assertNoStackedNodes(nodes, label) {
  for (let i = 0; i < nodes.length; i += 1) {
    for (let j = i + 1; j < nodes.length; j += 1) {
      const d = Math.hypot(nodes[i].x - nodes[j].x, nodes[i].y - nodes[j].y);
      assert.ok(d >= 1, `${label}: ${nodes[i].name} / ${nodes[j].name}`);
    }
  }
}

function assertViewOf(asc, view, visible, label) {
  const ids = (list) => list.map((n) => n.id).sort((a, b) => a - b);
  const expected = asc.nodes.filter(visible);
  assert.deepEqual(ids(view.nodes), ids(expected), label);
  const shown = new Set(expected.map((n) => n.id));
  assert.deepEqual(
    view.edges.map((e) => pairKey(e.a.id, e.b.id)).sort(),
    asc.edges.filter((e) => shown.has(e.a.id) && shown.has(e.b.id)).map((e) => pairKey(e.a.id, e.b.id)).sort(),
    label,
  );
  assert.deepEqual(ids([...view.notables, ...view.smallNodes]), ids(expected.filter((n) => n !== asc.startNode)), label);
  assertNoStackedNodes(view.nodes, label);
}

test("an ascendancy shows its placeholders by default and one branch per choice, never stacked", NEEDS_DB, () => {
  let selectorCount = 0;
  for (const game of GAMES) {
    for (const asc of catalogs[game].allAscendancies) {
      const label = `${game} ${asc.name}`;
      const branchNodes = asc.nodes.filter((n) => n.variantRequirement?.effectId != null);
      // 갈래 노드가 매달린 선택형 노드마다 선택 바가 하나씩 있고, 선택지는 그 노드의 variantOptions다.
      const parents = [...new Set(branchNodes.map((n) => n.variantRequirement.nodeId))].sort((a, b) => a - b);
      assert.deepEqual(asc.variantSelectors.map((s) => s.nodeId).sort((a, b) => a - b), parents, label);
      const isPlain = (n) => !n.variantRequirement;
      const isPlaceholder = (n) => n.variantRequirement && n.variantRequirement.effectId == null;
      for (const selections of [undefined, {}]) {
        assertViewOf(asc, getVisibleAscendancyView(asc, selections), (n) => isPlain(n) || isPlaceholder(n), `${label} 기본`);
      }
      const placeholders = asc.nodes.filter(isPlaceholder);
      for (const selector of asc.variantSelectors) {
        selectorCount += 1;
        const parent = asc.nodeById.get(selector.nodeId);
        assert.equal(selector.nodeName, parent.name, label);
        assert.deepEqual(
          selector.options,
          parent.variantOptions.map((o) => ({ effectId: o.effectId, name: o.name })),
          label,
        );
        for (const option of selector.options) {
          const branchLabel = `${label} ${option.name}`;
          const inBranch = (n) =>
            n.variantRequirement?.nodeId === selector.nodeId && n.variantRequirement.effectId === option.effectId;
          const view = getVisibleAscendancyView(asc, { [selector.nodeId]: option.effectId });
          assertViewOf(asc, view, (n) => isPlain(n) || inBranch(n), branchLabel);
          // 선택한 갈래 노드가 자리표시의 자리를 그대로 채운다(인게임과 같은 배치).
          const branch = asc.nodes.filter(inBranch);
          assert.ok(branch.length > 0, `${branchLabel} 갈래 노드가 없습니다`);
          assert.equal(branch.length, placeholders.length, branchLabel);
          const near = (a, b) => Math.hypot(a.x - b.x, a.y - b.y) < 2;
          assert.ok(branch.every((n) => placeholders.some((p) => near(n, p))), branchLabel);
          assert.ok(placeholders.every((p) => branch.some((n) => near(n, p))), branchLabel);
        }
      }
    }
  }
  assert.ok(selectorCount > 0, "Master at Arms에는 갈래 선택이 있다");
  const lessons = entry("poe2", "master-at-arms").variantSelectors.find((s) => s.nodeName === "Lessons in War");
  assert.equal(lessons?.options.length, 3);
});

test("Warden reads Raider's nodes and bloodlines stand apart from the classes", NEEDS_DB, () => {
  const catalog = catalogs.poe1;
  const warden = entry("poe1", "warden");
  assert.equal(warden.internalName, "Raider");
  assert.equal(warden.className, "Ranger");
  assert.equal(warden.backdrop.name, "Warden");
  assert.ok(warden.nodes.every((n) => n.ascendancy === "Raider"));
  // 백엔드는 표시 이름 주소만 둔다. 내부 이름 주소는 없는 페이지다.
  assert.deepEqual(resolveSelectedAscendancy(catalog, "raider"), {
    ascendancy: null,
    notFound: true,
    resolvedFromClass: false,
  });
  assert.equal(resolveSelectedAscendancy(catalog, "warden").ascendancy, warden);

  const inClasses = new Set(catalog.classes.flatMap((c) => c.ascendancies));
  for (const bloodline of catalog.secondaryAscendancies) {
    assert.equal(inClasses.has(bloodline), false, bloodline.name);
    assert.equal(resolveSelectedAscendancy(catalog, bloodline.slug).ascendancy, bloodline);
    assert.ok(bloodline.nodes.every((n) => n.ascendancy === bloodline.internalName), bloodline.name);
  }
  const chaos = entry("poe1", "chaos-bloodline");
  assert.equal(chaos.internalName, "Trialmaster");
  assert.ok(catalog.allAscendancies.every((a) => a.replacedAscendancy === null));
});

test("an address resolves to an ascendancy, a class's first ascendancy or nothing", NEEDS_DB, () => {
  const catalog = catalogs.poe2;
  const witch = catalog.classBySlug.get("witch");
  for (const slug of ["witch", " Witch ", "WITCH"]) {
    assert.deepEqual(resolveSelectedAscendancy(catalog, slug), {
      ascendancy: witch.ascendancies[0],
      notFound: false,
      resolvedFromClass: true,
    });
  }
  assert.deepEqual(resolveSelectedAscendancy(catalog, "Abyssal Lich"), {
    ascendancy: catalog.bySlug.get("abyssal-lich"),
    notFound: false,
    resolvedFromClass: false,
  });
  for (const slug of [undefined, "", "  "]) {
    assert.deepEqual(resolveSelectedAscendancy(catalog, slug), {
      ascendancy: catalog.classes[0].ascendancies[0],
      notFound: false,
      resolvedFromClass: false,
    });
  }
  // 기호만 있어 주소가 비는 입력은 백엔드처럼 없는 페이지다.
  for (const slug of ["no-such-class", "---", "!!"]) {
    assert.deepEqual(resolveSelectedAscendancy(catalog, slug), {
      ascendancy: null,
      notFound: true,
      resolvedFromClass: false,
    }, slug);
  }
});

test("a cancelled touch on the class tree only ends the drag", () => {
  const src = fs.readFileSync(path.join(UI_ROOT, "src/db/DbAscendancyTreeCanvas.tsx"), "utf8");
  const handler = /onPointerCancel=\{(\w+)\}/.exec(src)?.[1];
  assert.ok(handler, "onPointerCancel 핸들러가 없습니다");
  const body = new RegExp(`const ${handler} = \\([^)]*\\) => \\{([\\s\\S]*?)\\n  \\};`).exec(src)?.[1];
  assert.ok(body, `${handler} 본문을 찾지 못했습니다`);
  // 취소는 클릭이 아니다. 선택 콜백이나 노드 판정을 부르면 고정 선택이 바뀐다.
  assert.equal(/onSelectNode|hitTest|handlePointerUp/.test(body), false, body);
});

test("class screens use no sparkle icons", () => {
  const files = [
    "src/db/DbClassesView.tsx",
    "src/db/DbAscendancyTreeCanvas.tsx",
    "src/db/DbTabLayout.tsx",
    "src/db/classTreeData.ts",
  ];
  // lucide Sparkle·Sparkles·WandSparkles 아이콘과 U+2726·U+2727·U+2728 문자를 금지한다.
  const sparkle = /\b(?:Sparkles?|WandSparkles)\b|[✦✧✨]/;
  for (const rel of files) {
    const src = fs.readFileSync(path.join(UI_ROOT, rel), "utf8");
    assert.equal(sparkle.test(src), false, rel);
  }
});

test("classes view provides its own vertical scroll container inside the locked app shell", () => {
  const css = fs.readFileSync(path.join(UI_ROOT, "src/db/db.css"), "utf8");
  const pageRule = /\.db-classes-page\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";
  const shellRule = /\.db-classes-shell\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";
  assert.match(pageRule, /overflow-y:\s*auto/);
  assert.match(pageRule, /min-height:\s*0/);
  assert.match(shellRule, /flex:\s*0\s+0\s+auto/);
});
