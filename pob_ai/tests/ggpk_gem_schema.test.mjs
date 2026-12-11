import assert from 'node:assert/strict';
import test from 'node:test';
import { buildGemTableLayout } from '../scripts/ggpk/gem_schema.mjs';

const tableName = 'GrantedEffectsPerLevel';
const signedColumn = name => ({ name, type: 'i32', array: false, interval: false });
const baseColumns = [
  signedColumn('GrantedEffect'),
  ...Array.from({ length: 28 }, () => signedColumn(null)),
];

function readLayout(columns, rowLength = 120) {
  return buildGemTableLayout(tableName, { rowLength }, { columns }, ['GrantedEffect'],
    ({ type }) => type.array ? 16 : type.integer.size * (type.interval ? 2 : 1));
}

for (const [shape, columns, schemaLength] of [
  ['legacy trailing bytes', baseColumns, 116],
  ['anonymous signed column', [...baseColumns, signedColumn(null)], 120],
  ['named signed column', [...baseColumns, signedColumn('AddedAttackTime')], 120],
]) {
  test(`additional attack time keeps its signed offset with ${shape}`, () => {
    const layout = readLayout(columns);
    const header = layout.headers.get('AddedAttackTime');
    assert.equal(layout.schemaLength, schemaLength);
    assert.equal(header.offset, 116);
    assert.deepEqual(header.type.integer, { size: 4, unsigned: false });
    assert.equal(layout.headers.get('GrantedEffect').offset, 0);
  });
}

test('additional attack time is absent on pre-1.0 rows', () => {
  assert.equal(readLayout(baseColumns, 116).headers.has('AddedAttackTime'), false);
});

for (const [shape, column] of [
  ['anonymous unsigned column', { ...signedColumn(null), type: 'u32' }],
  ['different named column', signedColumn('Unrelated')],
]) {
  test(`rejects ${shape} at the observed offset`, () => {
    assert.throws(() => readLayout([...baseColumns, column]), /expected AddedAttackTime field at byte 116/);
  });
}

test('rejects an anonymous array in place of the signed scalar', () => {
  const prefix = baseColumns.slice(0, -3);
  const tail = { ...signedColumn(null), array: true };
  assert.throws(() => readLayout([...prefix, tail]), /expected AddedAttackTime field at byte 116/);
});

test('rejects an anonymous interval in place of the signed scalar', () => {
  const prefix = baseColumns.slice(0, -1);
  const tail = { ...signedColumn(null), interval: true };
  assert.throws(() => readLayout([...prefix, tail]), /expected AddedAttackTime field at byte 116/);
});

test('rejects a named field with a different type or offset', () => {
  const unsigned = { ...signedColumn('AddedAttackTime'), type: 'u32' };
  assert.throws(() => readLayout([...baseColumns, unsigned]), /unexpected AddedAttackTime layout/);

  const misplaced = [signedColumn('AddedAttackTime'), ...baseColumns];
  assert.throws(() => readLayout(misplaced), /unexpected AddedAttackTime layout/);
});

test('rejects an unknown row-width extension', () => {
  assert.throws(() => readLayout(baseColumns, 124), /SCHEMA_TRAILING_EXTENSION/);
});
