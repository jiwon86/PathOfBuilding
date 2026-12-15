// ID 없는 Words는 행 수와 Wordlist 배열이 동일할 때만 위치로 조인한다.
// 같은 ID가 여럿이면 순서까지 일치해야 한다. 모호한 재배열은 허용하지 않는다.
export function alignLocaleColumns(table, english, translated, count) {
  const key = table === 'Words' ? 'Wordlist' : 'Id';
  const source = english[key];
  const target = translated[key];
  if (source.length !== count || target.length !== count) {
    throw new Error(`${table}: missing or mismatched ${key} rows`);
  }
  if (source.every((id, i) => id === target[i])) return;
  if (key === 'Wordlist') throw new Error('Words: Wordlist order differs');

  const byId = new Map(target.map((id, i) => [id, i]));
  if (byId.size !== count || new Set(source).size !== count) {
    throw new Error(`${table}: ambiguous duplicate IDs`);
  }
  const order = source.map(id => {
    const index = byId.get(id);
    if (index === undefined) throw new Error(`${table}: missing ID ${id}`);
    return index;
  });
  for (const [column, values] of Object.entries(translated)) {
    if (values.length) translated[column] = order.map(i => values[i]);
  }
}

export function translationVariants(rows, statCount, game) {
  return rows.filter(row => !/\btable_only\b/.test(row.prefix)).map(row => {
    const conditions = row.prefix.split(/\s+/).slice(0, statCount).join(' ');
    const negate = /\bnegate\b/.test(row.suffix) ? 1 : 0;
    return {
      cond: `${conditions}|neg=${negate}`,
      gemQuality: game === 'poe2' && /\bgem_quality\b/.test(row.prefix),
      prefix: row.prefix,
      suffix: row.suffix,
      text: row.text.replace(/\\\\/g, '\\'),
    };
  });
}

// Keep the established Korean condition ranking. New dictionaries also require
// matching conversion directives and omit conflicting variants of the same key.
export function* matchVariants(english, translated, legacy) {
  const byCondition = new Map();
  const byQuality = new Map();
  const condition = row => legacy ? row.cond : row.cond + '|' + row.suffix;
  const quality = row => condition(row) + '|quality=' + row.gemQuality;
  const add = (map, key, row) => {
    if (!map.has(key)) map.set(key, row);
    else if (map.get(key)?.text !== row.text) map.set(key, null);
  };
  for (const row of translated) {
    add(byCondition, condition(row), row);
    if (!legacy || !byQuality.has(quality(row))) add(byQuality, quality(row), row);
  }
  for (const row of english) {
    const local = byQuality.get(quality(row)) ?? byCondition.get(condition(row));
    if (local) yield [row, local];
  }
}
