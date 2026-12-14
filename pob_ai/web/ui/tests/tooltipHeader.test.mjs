import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  isRunicEquipmentBase,
  resolveTooltipHeaderKind,
  resolveTooltipHeaderMeta,
} from "../src/tooltip/tooltipHeaderMeta.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ASSETS_DIR = path.resolve(__dirname, "../src/assets/tooltip-headers");
const TOOLTIP_DIR = path.resolve(__dirname, "../src/tooltip");

const ALL_GAMES = ["poe1", "poe2"];
const ALL_KINDS = ["normal", "magic", "rare", "unique", "foil", "gem", "currency", "quest"];
const ALL_LINES = ["single", "double"];

test("모든 (game, kind, lines, runic) 조합의 실클라이언트 WebP 파일과 manifest 메타데이터가 존재한다", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(ASSETS_DIR, "manifest.json"), "utf8"));
  assert.equal(manifest.schemaVersion, 1);

  for (const game of ALL_GAMES) {
    for (const kind of ALL_KINDS) {
      for (const lines of ALL_LINES) {
        for (const runic of [false, true]) {
          const spec = resolveTooltipHeaderMeta(game, kind, { lines, runic });
          for (const rel of [spec.leftPath, spec.middlePath, spec.rightPath, spec.separatorPath]) {
            const full = path.join(ASSETS_DIR, rel);
            assert.equal(fs.existsSync(full), true, `Missing asset: ${rel}`);
            const buf = fs.readFileSync(full);
            assert.equal(buf.subarray(0, 4).toString("ascii"), "RIFF", `Not RIFF WebP: ${rel}`);
            assert.equal(buf.subarray(8, 12).toString("ascii"), "WEBP", `Not WEBP: ${rel}`);
            assert.ok(buf.length > 200, `Suspiciously small WebP (${buf.length}B): ${rel}`);
          }
          assert.ok(spec.height >= 36 && spec.height <= 64);
          assert.ok(spec.sideWidth > 0 && spec.middleWidth > 0);
          // PoE 1 또는 gem/currency/quest에는 runic이 적용되지 않아야 한다
          if (game === "poe1" || kind === "gem" || kind === "currency" || kind === "quest") {
            assert.equal(spec.runic, false);
          } else {
            assert.equal(spec.runic, runic);
          }
        }
      }
    }
  }
});

test("isRunicEquipmentBase는 룬숙련·룬벼림·마법 접두사·룬 아버지의 사슬옷만 인식하고 화폐·고유명 오탐을 차단한다", () => {
  // 양성 케이스 (PoB2 getRuneforgedPrefix + 마법 접두사 조합)
  for (const ok of [
    "Runemastered Oak Greathammer",
    "Runeforged Shortbow",
    "Sanguine Runeforged Ruby Ring of the Kiln",
    "Runefather's Grasping Mail",
    "룬숙련 참나무 대망치",
    "룬벼림 단궁",
    "특출난 룬벼림 루비 반지",
    "룬 아버지의 탐욕스러운 사슬옷",
  ]) {
    assert.equal(isRunicEquipmentBase(ok), true, `Should be runic: ${ok}`);
  }
  // 음성 케이스 (일반 장비, 화폐, 고유명)
  for (const no of [
    "",
    null,
    undefined,
    "Oak Greathammer",
    "Ruby Ring",
    "룬 아버지의 합금",
    "룬 아버지의 눈",
    "Runefather's Alloy",
    "Runefather's Eye",
    "룬 문자 손아귀",
    "강철 룬",
  ]) {
    assert.equal(isRunicEquipmentBase(no), false, `Should NOT be runic: ${String(no)}`);
  }
});

test("resolveTooltipHeaderKind는 희귀도·젬·혈통·화폐·룬·퀘스트를 정확히 분리 매핑한다", () => {
  assert.equal(resolveTooltipHeaderKind({ rarity: "UNIQUE" }), "unique");
  assert.equal(resolveTooltipHeaderKind({ rarity: "RELIC" }), "foil");
  assert.equal(resolveTooltipHeaderKind({ rarity: "RARE" }), "rare");
  assert.equal(resolveTooltipHeaderKind({ rarity: "MAGIC" }), "magic");
  assert.equal(resolveTooltipHeaderKind({ rarity: "NORMAL" }), "normal");
  assert.equal(resolveTooltipHeaderKind({ isGem: true }), "gem");
  assert.equal(resolveTooltipHeaderKind({ isGem: true, isLineage: true }), "unique");
  assert.equal(resolveTooltipHeaderKind({ rarity: "gem" }), "gem");
  assert.equal(resolveTooltipHeaderKind({ rarity: "currency" }), "currency");
  assert.equal(resolveTooltipHeaderKind({ category: "rune" }), "currency");
  assert.equal(resolveTooltipHeaderKind({ category: "soul_core" }), "currency");
  assert.equal(resolveTooltipHeaderKind({ isQuest: true }), "quest");
});

test("경량 툴팁 모듈 불변량: src/tooltip/*는 Three.js·PassiveTree·DbWorkspace·PoeTooltip 등 무거운 모듈을 import하지 않는다", () => {
  const forbidden = /(?:three|PassiveTree|DbWorkspace|PoeTooltip|gameI18n|AdminDashboard)/i;
  for (const entry of fs.readdirSync(TOOLTIP_DIR)) {
    if (!/\.(?:ts|tsx)$/.test(entry)) continue;
    const src = fs.readFileSync(path.join(TOOLTIP_DIR, entry), "utf8");
    const imports = src.match(/^\s*import\b.+$/gm) ?? [];
    for (const line of imports) {
      assert.equal(
        forbidden.test(line),
        false,
        `Heavy import in src/tooltip/${entry}: ${line}`,
      );
    }
  }
});
