import assert from "node:assert/strict";
import test from "node:test";
import {
  detectUnsupportedClipboardLocale,
  isLocaleCapabilityEnabled,
} from "../src/locales/registry.ts";
import {
  looksLikeItemClipboard,
  parseItemClipboard,
} from "../src/overlay/itemClipboardParser.ts";
import { isRunicEquipmentBase } from "../src/tooltip/runicEquipment.ts";

const JA_RARE_CROSSBOW = `アイテムクラス: クロスボウ
レアリティ: レア
苦痛の弓弦
頑丈なクロスボウ
--------
品質: +20% (augmented)
物理ダメージ: 100-200 (augmented)
火ダメージ: 40-60 (fire)
クリティカルヒット率: 6.50%
秒間アタック回数: 1.50
リロード時間: 0.80
--------
装備条件：レベル 62, 114 筋力, 114 器用さ (unmet)
--------
ソケット: S S
--------
アイテムレベル: 78
--------
クロスボウボルトの装填数 +1 (implicit)
--------
物理ダメージが120%増加する
アタックに40〜60の火ダメージを追加する
筋力 +32 (fractured)
--------
フラクチャーアイテム
--------
メモ: ~price 2 divine`;

const JA_ADVANCED_ARMOUR = `アイテムクラス: 鎧
レアリティ: レア
冥界の衣
禁欲の衣
--------
エナジーシールド: 320 (augmented)
--------
装備条件：レベル 58, 130 知性
--------
アイテムレベル: 80
--------
{ コラプトエンハンス }
全ての元素耐性 +8(6-10)% (enchant)
--------
{ 暗黙モッド }
最大ライフ +25(20-30) (implicit)
--------
{ フラクチャー プレフィックスモッド「重厚な」 (ティア: 1) — ライフ }
最大ライフ +115(100-120) (fractured)
{ プレフィックスモッド「堅牢な」 (ティア: 3) — 防御 }
エナジーシールドが82(70-90)%増加する
{ サフィックスモッド 「耐寒の」 (ティア: 2) — 元素, 冷気, 耐性 }
冷気耐性 +42(36-45)%
{ 冒涜 サフィックスモッド 「深淵の」 (ランク: 1, レベル: 75) }
混沌耐性 +24(20-27)% (desecrated)
--------
コラプト状態`;

const JA_CANNOT_USE_UNIQUE_RUNIC = `アイテムクラス: 両手メイス
レアリティ: ユニーク
--------
このアイテムを使用できません。アイテムの効果は無視されます
--------
フリムノルの賛歌
ルーンマスターのオークグレートハンマー
--------
品質: +20% (augmented)
物理ダメージ: 250-450 (augmented)
クリティカルヒット率: 5.00%
秒間アタック回数: 1.05
--------
装備条件：レベル 55, 233 筋力
--------
ソケット: S S
--------
アイテムレベル: 73
--------
スキルを付与: レベル 14 地震 (最大レベル 20)
--------
{ ユニークモッド }
物理ダメージが104(80-120)%増加する
筋力 +15(10-15)
直接使用するスラムスキルが追加の余震を発生させる — スケールできない値
--------
"骨が砕け散る音ほど甘い音楽はない。"
--------
ダブルコラプト状態`;

test("ja clipboard 플래그가 비활성(internal)인 동안 looksLikeItemClipboard는 기본 거부하고 allowDisabledLocales로만 허용한다", () => {
  assert.equal(isLocaleCapabilityEnabled("ja", "clipboard"), false);
  assert.equal(looksLikeItemClipboard(JA_RARE_CROSSBOW), false);
  assert.equal(detectUnsupportedClipboardLocale(JA_RARE_CROSSBOW), "ja");
  assert.equal(
    looksLikeItemClipboard(JA_RARE_CROSSBOW, { allowDisabledLocales: true }),
    true,
  );
  // 전각 콜론(：) 헤더도 허용 옵션에서는 정상 감지한다.
  assert.equal(
    looksLikeItemClipboard("アイテムクラス：指輪\nレアリティ：レア", {
      allowDisabledLocales: true,
    }),
    true,
  );
  // 기존 한·영 클립보드는 기본값 그대로 통과한다.
  assert.equal(looksLikeItemClipboard("Item Class: Rings\nRarity: Rare"), true);
  assert.equal(looksLikeItemClipboard("아이템 종류: 반지\n아이템 희귀도: 희귀"), true);
});

test("PoE 2 일본어 희귀 무기(전각 装備条件：·원소 피해·재장전·분열 플래그·메모)를 정확히 파싱한다", () => {
  const parsed = parseItemClipboard(JA_RARE_CROSSBOW);
  assert.equal(parsed.lang, "ja");
  assert.equal(parsed.copyKind, "normal");
  assert.equal(parsed.category, "crossbow");
  assert.equal(parsed.rarity, "rare");
  assert.equal(parsed.name, "苦痛の弓弦");
  assert.equal(parsed.baseType, "頑丈なクロスボウ");
  assert.equal(parsed.quality, 20);
  assert.equal(parsed.itemLevel, 78);
  assert.equal(parsed.sockets, "S S");
  assert.equal(parsed.hasFractured, true);
  assert.equal(parsed.requirementsText, "レベル 62, 114 筋力, 114 器用さ");
  assert.equal(parsed.equipmentStats.pdps, 225);
  assert.equal(parsed.equipmentStats.edps, 75);
  assert.equal(parsed.equipmentStats.dps, 300);
  assert.equal(parsed.equipmentStats.crit, 6.5);
  assert.equal(parsed.equipmentStats.aps, 1.5);
  assert.equal(parsed.equipmentStats.socketCount, 2);
  assert.equal(parsed.implicitMods.length, 1);
  assert.equal(parsed.explicitMods.length, 3);
  assert.equal(parsed.explicitMods[2].isFractured, true);
  assert.deepEqual(parsed.unrecognizedSections, []);
});

test("PoE 2 일본어 고급 복사(Ctrl+Alt+C) 헤더·롤 완성도·접사 슬롯 계산을 정확히 확정한다", () => {
  const parsed = parseItemClipboard(JA_ADVANCED_ARMOUR);
  assert.equal(parsed.lang, "ja");
  assert.equal(parsed.copyKind, "advanced");
  assert.equal(parsed.category, "body_armour");
  assert.equal(parsed.corrupted, true);
  assert.equal(parsed.hasFractured, true);
  assert.equal(parsed.hasDesecrated, true);
  assert.equal(parsed.equipmentStats.energyShield, 320);

  assert.equal(parsed.enchantMods.length, 1);
  assert.equal(parsed.enchantMods[0].rollPct, 50);
  assert.equal(parsed.implicitMods.length, 1);
  assert.equal(parsed.implicitMods[0].rollPct, 50);

  assert.equal(parsed.explicitMods.length, 4);
  assert.equal(parsed.explicitMods[0].affixSide, "prefix");
  assert.equal(parsed.explicitMods[0].affixName, "重厚な");
  assert.equal(parsed.explicitMods[0].tier, 1);
  assert.equal(parsed.explicitMods[0].isFractured, true);
  assert.equal(parsed.explicitMods[0].rollPct, 75);

  assert.equal(parsed.explicitMods[1].affixSide, "prefix");
  assert.equal(parsed.explicitMods[1].tier, 3);
  assert.equal(parsed.explicitMods[1].rollPct, 60);

  assert.equal(parsed.explicitMods[2].affixSide, "suffix");
  assert.equal(parsed.explicitMods[2].affixName, "耐寒の");
  assert.equal(parsed.explicitMods[2].tier, 2);

  assert.equal(parsed.explicitMods[3].affixSide, "suffix");
  assert.equal(parsed.explicitMods[3].affixName, "深淵の");
  // Rank(ランク)는 Tier(ティア)와 별개이므로 확정 티어로 오인하지 않는다.
  assert.equal(parsed.explicitMods[3].tier, null);
  assert.equal(parsed.explicitMods[3].tierCertainty, "unknown");
  assert.equal(parsed.explicitMods[3].isDesecrated, true);

  assert.equal(parsed.affixCapacity.certainty, "confirmed");
  assert.equal(parsed.affixCapacity.usedPrefixes, 2);
  assert.equal(parsed.affixCapacity.usedSuffixes, 2);
  // 타락 상태이므로 빈 접사 칸은 0으로 닫힌다.
  assert.equal(parsed.affixCapacity.openPrefixes, 0);
  assert.equal(parsed.affixCapacity.openSuffixes, 0);
});

test("PoE 2 일본어 착용 불가 고유 룬숙련 무기(스킬 부여·스케일 불가·서사·더블 타락)를 정확히 파싱한다", () => {
  const parsed = parseItemClipboard(JA_CANNOT_USE_UNIQUE_RUNIC);
  assert.equal(parsed.lang, "ja");
  assert.equal(parsed.cannotUse, true);
  assert.equal(parsed.corrupted, true);
  assert.equal(parsed.rarity, "unique");
  assert.equal(parsed.category, "mace");
  assert.equal(parsed.name, "フリムノルの賛歌");
  assert.equal(parsed.baseType, "ルーンマスターのオークグレートハンマー");
  assert.equal(parsed.isRunic, true);
  assert.equal(parsed.equipmentStats.pdps, 367.5);

  const granted = parsed.implicitMods.find((m) => m.text.startsWith("スキルを付与:"));
  assert.ok(granted);
  assert.equal(granted.grantedSkillLevel, 14);
  assert.equal(granted.grantedSkillMaxLevel, 20);

  assert.equal(parsed.explicitMods.length, 3);
  assert.equal(
    parsed.explicitMods[2].text,
    "直接使用するスラムスキルが追加の余震を発生させる",
  );
  assert.equal(parsed.flavourText, '"骨が砕け散る音ほど甘い音楽はない。"');
});

test("일본어 룬 장비 베이스 판별은 화폐·고유명을 오탐하지 않는다", () => {
  assert.equal(isRunicEquipmentBase("ルーンマスターのヘビーベルト"), true);
  assert.equal(isRunicEquipmentBase("ルーンフォージの行軍のメイス"), true);
  assert.equal(isRunicEquipmentBase("ルーンファーザーのグラスピングメイル"), true);
  assert.equal(isRunicEquipmentBase("ルーンファーザーの合金"), false);
  assert.equal(isRunicEquipmentBase("ルーンファザーの眼"), false);
});

test("PoE 2 일본어 특수 아이템 종류(オーグメント·ジュエル·矢筒·セプター·タリスマン·トラップ)를 정확히 분류한다", () => {
  const soulCore = parseItemClipboard(
    "アイテムクラス: オーグメント\nレアリティ: カレンシー\nハヨキの耐熱のソウルコア",
  );
  assert.equal(soulCore.category, "soul_core");

  const thesisCore = parseItemClipboard(
    "アイテムクラス: オーグメント\nレアリティ: カレンシー\nグアテリッツィの命題",
  );
  assert.equal(thesisCore.category, "soul_core");

  const enThesisCore = parseItemClipboard(
    "Item Class: Augment\nRarity: Currency\nGuatelitzi's Thesis",
  );
  assert.equal(enThesisCore.category, "soul_core");

  const idol = parseItemClipboard(
    "アイテムクラス: オーグメント\nレアリティ: カレンシー\nシリウスのアイドル",
  );
  assert.equal(idol.category, "currency");

  const enIdol = parseItemClipboard(
    "Item Class: Augment\nRarity: Currency\nIdol of Sirrius",
  );
  assert.equal(enIdol.category, "currency");

  const rune = parseItemClipboard(
    "アイテムクラス: オーグメント\nレアリティ: カレンシー\n鉄のルーン",
  );
  assert.equal(rune.category, "rune");

  const enNamedRune = parseItemClipboard(
    "Item Class: Augment\nRarity: Currency\nAncient Rune of Animosity",
  );
  assert.equal(enNamedRune.category, "rune");

  const jewel = parseItemClipboard(
    [
      "アイテムクラス: ジュエル",
      "レアリティ: レア",
      "知恵の破片",
      "サファイア",
      "--------",
      "アイテムレベル: 79",
      "--------",
      "個数制限: 1",
      "半径: 大",
      "--------",
      "最大エナジーシールドが12%増加する",
      "--------",
      "パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。",
    ].join("\n"),
  );
  assert.equal(jewel.category, "jewel");
  assert.equal(jewel.explicitMods.length, 1);
  assert.deepEqual(jewel.unrecognizedSections, []);

  const quiver = parseItemClipboard(
    [
      "アイテムクラス: 矢筒",
      "レアリティ: ノーマル",
      "幅広の矢筒",
      "--------",
      "アイテムレベル: 70",
      "--------",
      "弓装備時のみ装備可能",
    ].join("\n"),
  );
  assert.equal(quiver.category, "quiver");
  assert.equal(quiver.explicitMods.length, 0);
  assert.deepEqual(quiver.unrecognizedSections, []);

  const sceptre = parseItemClipboard(
    [
      "アイテムクラス: セプター",
      "レアリティ: ノーマル",
      "ガラガラセプター",
      "--------",
      "スピリット: 100",
      "--------",
      "アイテムレベル: 70",
    ].join("\n"),
  );
  assert.equal(sceptre.category, "sceptre");
  assert.equal(sceptre.equipmentStats.spirit, 100);

  const talisman = parseItemClipboard(
    "アイテムクラス: タリスマン\nレアリティ: ノーマル\nアッシュバークタリスマン",
  );
  assert.equal(talisman.category, "talisman");

  const trap = parseItemClipboard(
    "アイテムクラス: トラップ\nレアリティ: ノーマル\n鋼鉄のトラップ",
  );
  assert.equal(trap.category, "trap");
});

test("언어 판별은 혼합 헤더 비공개 차단·영문 헤더+한글 본문 ko 유지·메모 회귀 보호를 단일 규칙으로 일관 처리한다", () => {
  const enWithJaNote = parseItemClipboard(
    "Item Class: Rings\nRarity: Normal\nRuby Ring\n--------\nNote: 日本語メモ",
  );
  assert.equal(enWithJaNote.lang, "en");
  assert.equal(
    looksLikeItemClipboard("Item Class: Rings\nRarity: Normal\nRuby Ring\n--------\nNote: 日本語メモ"),
    true,
  );

  const koWithJaNote = parseItemClipboard(
    "아이템 종류: 반지\n아이템 희귀도: 일반\n루비 반지\n--------\n참고: 日本語メモ",
  );
  assert.equal(koWithJaNote.lang, "ko");

  const jaWithKoNote = parseItemClipboard(
    "アイテムクラス: 指輪\nレアリティ: ノーマル\nルビーの指輪\n--------\nメモ: 한국어 메모",
  );
  assert.equal(jaWithKoNote.lang, "ja");

  // 영문 헤더 + 일본어 레어리티 혼합은 ja 비활성 상태에서 기본 거부되어 미지원 안내로 연결된다.
  const mixedEnJa = "Item Class: Rings\nレアリティ：ユニーク\nカランドラの接触\n指輪";
  assert.equal(looksLikeItemClipboard(mixedEnJa), false);
  assert.equal(detectUnsupportedClipboardLocale(mixedEnJa), "ja");
  assert.equal(looksLikeItemClipboard(mixedEnJa, { allowDisabledLocales: true }), true);
  assert.equal(parseItemClipboard(mixedEnJa).lang, "ja");

  // 영문 헤더 + 번체 혼합도 비지원 언어이므로 기본 거부한다.
  const mixedEnTw = "Item Class: Rings\n稀有度：稀有\n金戒指\n--------\n附註：한글";
  assert.equal(looksLikeItemClipboard(mixedEnTw), false);

  // 영문 헤더 + 한글 본문은 기존/서버와 동일하게 ko로 판정한다.
  const enHeaderKoBody = "Item Class: Rings\nRarity: Unique\n도둑의 고통\n분광 반지";
  assert.equal(looksLikeItemClipboard(enHeaderKoBody), true);
  assert.equal(parseItemClipboard(enHeaderKoBody).lang, "ko");
});

test("숫자 없는 단독 고유 효과(カランドラの接触·スリルスティール)와 오프핸드 스킬 부여·絆 충돌을 정확히 처리한다", () => {
  const kalandra = parseItemClipboard(
    [
      "アイテムクラス: 指輪",
      "レアリティ: ユニーク",
      "カランドラの接触",
      "指輪",
      "--------",
      "もう一個の指輪を反射する",
    ].join("\n"),
  );
  assert.equal(kalandra.explicitMods.length, 1);
  assert.equal(kalandra.explicitMods[0].text, "もう一個の指輪を反射する");
  assert.deepEqual(kalandra.unrecognizedSections, []);

  const thrillsteel = parseItemClipboard(
    [
      "アイテムクラス: 兜",
      "レアリティ: ユニーク",
      "スリルスティール",
      "尖塔のグレートヘルム",
      "--------",
      "アイテムレベル: 60",
      "--------",
      "猛攻",
      "--------",
      '"血が沸き立つ音に耳を澄ませ。"',
    ].join("\n"),
  );
  assert.equal(thrillsteel.explicitMods.length, 1);
  assert.equal(thrillsteel.explicitMods[0].text, "猛攻");
  assert.equal(thrillsteel.flavourText, '"血が沸き立つ音に耳を澄ませ。"');

  const offhandSkill = parseItemClipboard(
    [
      "アイテムクラス: フォーカス",
      "レアリティ: レア",
      "星屑の焦点",
      "枝角のフォーカス",
      "--------",
      "アイテムレベル: 72",
      "--------",
      "オフハンド装備時にスキルを付与: レベル 12 スパーク",
    ].join("\n"),
  );
  assert.equal(offhandSkill.implicitMods.length, 1);
  assert.equal(offhandSkill.implicitMods[0].grantedSkillLevel, 12);

  // 絆(Bonded) 줄에 (rune) 누락 또는 (crafted)/(fractured)/(desecrated) 충돌이 있으면
  // 일반 명시 옵션으로 통과시키지 않고 미확인으로 드러내며 파생 플래그·접사 확정도 오염시키지 않는다.
  const bondedConflict = parseItemClipboard(
    [
      "アイテムクラス: 兜",
      "レアリティ: レア",
      "冥界の兜",
      "尖塔のグレートヘルム",
      "--------",
      "アイテムレベル: 75",
      "--------",
      "絆: 最大ライフが5%増加する (crafted)",
      "絆: 最大ライフが5%増加する (fractured)",
      "絆 最大マナ +20 (desecrated)",
      "絆 最大ライフが5%増加する (rune)",
    ].join("\n"),
  );
  assert.equal(bondedConflict.explicitMods.length, 0);
  assert.equal(bondedConflict.runeMods.length, 1);
  assert.equal(bondedConflict.unrecognizedSections.length, 3);
  assert.equal(bondedConflict.hasFractured, false);
  assert.equal(bondedConflict.hasDesecrated, false);

  const bondedAdvConflict = parseItemClipboard(
    [
      "アイテムクラス: 兜",
      "レアリティ: レア",
      "冥界の兜",
      "尖塔のグレートヘルム",
      "--------",
      "アイテムレベル: 75",
      "--------",
      "{ フラクチャー プレフィックスモッド「血色良い」 (ティア: 3) }",
      "絆 最大ライフが5%増加する (rune)",
    ].join("\n"),
  );
  assert.equal(bondedAdvConflict.explicitMods.length, 0);
  assert.equal(bondedAdvConflict.runeMods.length, 0);
  assert.equal(bondedAdvConflict.unrecognizedSections.length, 1);
  assert.equal(bondedAdvConflict.hasFractured, false);
  assert.equal(bondedAdvConflict.affixCapacity.usedPrefixes, null);
  assert.equal(bondedAdvConflict.affixCapacity.certainty, "unknown");

  // 기존 PoE 1 비고유 아이템의 명시 옵션 이전 상태 구역(Synthesised Item 등)은 헛된 미해석 경고를 만들지 않는다.
  const poe1Synth = parseItemClipboard(
    [
      "Item Class: Rings",
      "Rarity: Rare",
      "Vortex Coil",
      "Ruby Ring",
      "--------",
      "Item Level: 84",
      "--------",
      "Synthesised Item",
      "--------",
      "+55 to maximum Life",
    ].join("\n"),
  );
  assert.equal(poe1Synth.explicitMods.length, 1);
  assert.deepEqual(poe1Synth.unrecognizedSections, []);
});
