import assert from 'node:assert/strict';
import test from 'node:test';
import { alignLocaleColumns, matchVariants, translationVariants } from '../scripts/ggpk/i18n.mjs';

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
