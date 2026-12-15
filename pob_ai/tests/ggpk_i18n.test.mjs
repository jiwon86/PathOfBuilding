import assert from 'node:assert/strict';
import test from 'node:test';
import { alignLocaleColumns, clipboardTables, matchVariants, restoreJapaneseBaseNames, translationVariants } from '../scripts/ggpk/i18n.mjs';

test('Japanese base names resolve cross-table collisions without picking between native homonyms', () => {
  const base = (id, en, ja, itemClass = null) => ({ id: 'Metadata/Items/' + id, en, ja, itemClass });
  const baseCandidates = [
    base('Gem/SkillGemArchmage', 'Archmage', 'アーチメイジ'),
    base('Gems/SkillGemArchmage2', 'Archmage', 'アーチメイジ'),
    base('Gems/SkillGemWitheringPresence', 'Withering Presence', '衰弱'),
    base('Gems/UniqueSkillGemWitheringPresence2', 'Withering Presence', '衰弱のオーラ'),
    base('Gems/SkillGemOther', 'Other', '他'),
    base('SoulCores/UlamansGaze', "Ulaman's Gaze", 'ウラマンの凝視', 'Augment'),
    base('SoulCores/Live', 'Live', 'コア', 'Augment'),
    base('SoulCores/MissingClass', 'MissingClass', '別物'),
    base('Armours/Test', 'Test', '装備'),
  ];
  const uniqueWords = [
    { en: "Ulaman's Gaze", ja: 'ウルマンの凝視', inStash: false },
    { en: 'Live', ja: '固有', inStash: true },
  ];
  const gems = { Other: '既存' };
  const items = {};
  restoreJapaneseBaseNames({ baseCandidates, uniqueWords }, gems, items);
  assert.deepEqual(gems, { Archmage: 'アーチメイジ', Other: '既存' });
  assert.deepEqual(items, { "Ulaman's Gaze": 'ウラマンの凝視' });
});

test('DAT names follow IDs, not the order of translated rows', () => {
  const local = { Id: ['b', 'a'], Name: ['乙', '甲'], Optional: [] };
  alignLocaleColumns('BaseItemTypes', { Id: ['a', 'b'] }, local, 2);
  assert.deepEqual(local, { Id: ['a', 'b'], Name: ['甲', '乙'], Optional: [] });
  for (const Id of [['a'], ['c', 'b'], ['a', 'a']]) {
    assert.throws(() => alignLocaleColumns('BaseItemTypes', { Id: ['a', 'b'] }, { Id }, 2));
  }
  assert.throws(() => alignLocaleColumns('Words', { Wordlist: [1, 2] }, { Wordlist: [2, 1] }, 2));
});

test('CSD conditions, quality, conversion and literal slot formats stay paired', () => {
  const row = (text, prefix = '#', suffix = '') => ({ text, prefix, suffix });
  const variants = rows => translationVariants(rows, 1, 'poe2');
  const en = variants([row('{0:+d} Life'), row('Quality {0}', '# gem_quality')]);
  const local = variants([
    row('品質 {0}', '# gem_quality'), row('ライフ {0:+d}'),
    row('別の単位', '#', 'divide_by_one_hundred 1'), row('別の条件', '1|#'),
  ]);
  const pairs = [...matchVariants(en, local, false)];
  assert.deepEqual(pairs.map(([, target]) => target.text), ['ライフ {0:+d}', '品質 {0}']);
  const conflict = variants([row('甲'), row('乙')]);
  assert.deepEqual([...matchVariants(en, conflict, false)], []);
  assert.equal([...matchVariants(en, conflict, true)][0][1].text, '甲');
});

test('clipboard joins native rows without flattening homonyms or mixing unique name columns', () => {
  const table = (en, local) => ({ count: Object.values(en)[0].length, en, local: { ...en, ...local } });
  const classes = table({ Id: ['Gloves'], Name: ['Gloves'] }, { Name: ['手袋'] });
  const bases = table({
    Id: ['Metadata/1', 'Metadata/2'], Name: ['Grim Gloves', 'Ominous Gloves'], ItemClass: [0, 0],
  }, { Name: ['不気味な手袋', '不気味な手袋'] });
  const words = table({
    Wordlist: [1, 6], HASH32: [50, 60], Text: ['Other', 'Kingsguard'], Text2: ['', 'The Biting Gale'],
  }, { Text2: ['', '凍てつく旋風'] });
  const stash = { rowCount: 1, values: { WordsKey: [1], IsAlternateArt: [false] } };
  const mods = table({
    Id: ['a', 'b', 'c', 'd'], Name: ['Sanguine', 'of the Kiln', 'TBD', 'Other'], GenerationType: [1, 2, 1, 3],
  }, { Name: ['血色良い', '窯の', 'TBD', '他'] });
  const extract = () => clipboardTables(bases, classes, words, stash, mods, s => s.trim());
  const data = extract();
  assert.deepEqual(data.baseCandidates.map(r => [r.id, r.ja, r.itemClass]), [
    ['Metadata/1', '不気味な手袋', 'Gloves'], ['Metadata/2', '不気味な手袋', 'Gloves'],
  ]);
  assert.deepEqual(data.uniqueWords, [{ en: 'The Biting Gale', ja: '凍てつく旋風', inStash: true }]);
  assert.deepEqual(data.affixNames, [
    { id: 'a', en: 'Sanguine', ja: '血色良い', type: 'Prefix' },
    { id: 'b', en: 'of the Kiln', ja: '窯の', type: 'Suffix' },
  ]);
  words.local.HASH32 = [50, 70];
  assert.throws(extract, /mismatched identity/);
  words.local.HASH32 = words.en.HASH32;
  mods.local.GenerationType = [2, 2, 1, 3];
  assert.throws(extract, /generation type mismatch/);
});
