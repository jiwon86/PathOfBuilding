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

// Clipboard lookup is a relation, not the UI's single translation per name.
// Keep native IDs until the producer has joined the matching PoB revision.
export function clipboardTables(bases, classes, words, stash, mods, cleanText) {
  for (const [table, columns] of [
    [bases, ['Name', 'ItemClass']], [classes, ['Name']], [words, ['HASH32', 'Text', 'Text2']],
    [mods, ['Name', 'GenerationType']],
  ]) {
    for (const column of columns) {
      if (!table.count || table.en[column].length !== table.count || table.local[column].length !== table.count) {
        throw new Error(`Missing clipboard column: ${column}`);
      }
    }
  }
  const pair = (table, i, column = 'Name') => ({
    en: cleanText(table.en[column][i]),
    ja: cleanText(table.local[column][i]),
  });
  const itemClasses = [];
  for (let i = 0; i < classes.count; i++) {
    const names = pair(classes, i);
    if (names.en && names.ja) itemClasses.push({ id: classes.en.Id[i], ...names });
  }
  const baseCandidates = [];
  for (let i = 0; i < bases.count; i++) {
    const names = pair(bases, i);
    if (!names.en || !names.ja) continue;
    const index = bases.en.ItemClass[i];
    if (!classes.en.Id[index]) throw new Error(`Unknown ItemClass for ${bases.en.Id[i]}`);
    baseCandidates.push({
      id: bases.en.Id[i], ...names, itemClass: cleanText(classes.en.Name[index]) || null,
    });
  }
  // Wordlist 6 also contains unused names. Require a live stash entry or an
  // exact match in the PoB unique index (joined by the Python compiler).
  const slots = new Set();
  for (let i = 0; i < stash.rowCount; i++) {
    if (stash.values.IsAlternateArt[i]) continue;
    const index = stash.values.WordsKey[i];
    if (words.en.Wordlist[index] === 6) slots.add(index);
  }
  if (!slots.size) throw new Error('Missing unique stash words');
  const uniqueWords = [];
  for (let i = 0; i < words.count; i++) {
    if (words.en.Wordlist[i] !== 6) continue;
    if (words.en.HASH32[i] !== words.local.HASH32[i]) {
      throw new Error(`Words: mismatched identity at row ${i}`);
    }
    // Text and Text2 can name different items. Never pair across these columns.
    const names = pair(words, i, words.en.Text2[i] ? 'Text2' : 'Text');
    if (names.en && names.ja) uniqueWords.push({ ...names, inStash: slots.has(i) });
  }
  const affixNames = [];
  for (let i = 0; i < mods.count; i++) {
    const type = mods.en.GenerationType[i];
    if (type !== 1 && type !== 2) continue;
    if (type !== mods.local.GenerationType[i]) {
      throw new Error(`Mods: generation type mismatch for ${mods.en.Id[i]}`);
    }
    const names = pair(mods, i);
    if (names.en && names.ja && names.en !== 'TBD') {
      affixNames.push({ id: mods.en.Id[i], ...names, type: type === 1 ? 'Prefix' : 'Suffix' });
    }
  }
  return { itemClasses, baseCandidates, uniqueWords, affixNames };
}

// PoE 2 gem tooltips name the gem base, not a same-name skill or effect.
// Soul cores likewise use the augment name unless a live unique shares it.
export function restoreJapaneseBaseNames({ baseCandidates, uniqueWords }, gems, items) {
  const live = new Set(uniqueWords.filter(row => row.inStash).map(row => row.en));
  const gemNames = new Map();
  const coreNames = new Map();
  for (const { id, en, ja, itemClass } of baseCandidates) {
    let names;
    if (/^Metadata\/Items\/(?:Gems?|SkillGems|SupportGems)\//.test(id)) {
      names = gemNames;
    } else if (id.startsWith('Metadata/Items/SoulCores/') && itemClass === 'Augment' && !live.has(en)) {
      names = coreNames;
    } else {
      continue;
    }
    // Multiple IDs may agree. Never choose one of several native spellings.
    if (!names.has(en)) names.set(en, ja);
    else if (names.get(en) !== ja) names.set(en, null);
  }
  for (const [candidates, target] of [[gemNames, gems], [coreNames, items]]) {
    for (const [en, ja] of candidates) {
      if (ja && ja !== en && /[ぁ-ゖァ-ヺ一-鿿々]/u.test(ja) && !(en in target)) target[en] = ja;
    }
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
