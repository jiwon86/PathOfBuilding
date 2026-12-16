// PoE1 / PoE2 Content.ggpk, Steam Bundles2, GGG CDN 다국어 데이터 일괄 추출기
import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import {
  buildHeaders, CdnBundleLoader, CdnTransportError, DiskBundleLoader, GgpkBundleLoader,
  loadDatRuntime, parseCsdBlocks, readDatTable, SchemaMismatchError,
} from './ggpk/lib.mjs';

import {
  alignLocaleColumns, clipboardTables, matchVariants, restoreJapaneseBaseNames, translationVariants,
} from './ggpk/i18n.mjs';

const BOOLEAN_FLAGS = new Set(['allow-trailing-columns']);

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (!token.startsWith('--')) continue;
    const key = token.slice(2);
    if (BOOLEAN_FLAGS.has(key)) {
      args[key] = 'true';
      continue;
    }
    const next = argv[i + 1];
    if (!next || next.startsWith('--')) {
      throw new Error(`인자 값이 누락되었습니다: --${key}`);
    }
    args[key] = next;
    i++;
  }
  if (Boolean(args.archive) === Boolean(args['cdn-url'])) {
    throw new Error('--archive 또는 --cdn-url 중 하나만 지정해야 합니다.');
  }
  if (args['cdn-cache'] && !args['cdn-url']) {
    throw new Error('--cdn-cache는 --cdn-url과 함께 사용해야 합니다.');
  }
  const required = ['game', 'schema', 'runtime-dir', 'out'];
  for (const key of required) {
    if (!args[key]) {
      throw new Error(`필수 인자가 누락되었습니다: --${key}`);
    }
  }
  if (args.game !== 'poe1' && args.game !== 'poe2') {
    throw new Error(`지원하지 않는 게임 식별자입니다: ${args.game}`);
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const game = args.game;
const archivePath = args.archive ? path.resolve(args.archive) : null;
const schemaPath = path.resolve(args.schema);
const runtimeDir = path.resolve(args['runtime-dir']);
const outPath = path.resolve(args.out);
const allowTrailingColumns = args['allow-trailing-columns'] === 'true';
const cdn = args['cdn-url'] ? await CdnBundleLoader.open(args['cdn-url'], args['cdn-cache']) : null;
if (cdn && cdn.game !== game) {
  throw new Error('--cdn-url과 --game의 게임이 일치하지 않습니다.');
}

const { bundles, dat, schemaModule, schema } = await loadDatRuntime(runtimeDir, schemaPath);
const {
  FileLoader,
  decompressSliceInBundle,
  decompressedBundleSize,
  getDirContent,
  readIndexBundle,
} = bundles;
const { getHeaderLength, readColumn } = dat;
const { SCHEMA_VERSION, ValidFor } = schemaModule;

const TEXT_COLUMNS = new Set([
  'Name',
  'DisplayedName',
  'Description',
  'ShortDescription',
  'Text',
  'FlavourText',
  'Term',
  'Definition',
  'SupportText',
  'SupportName',
]);
const BAD_CONTROL_RE = /[\x00-\x08\x0B\x0C\x0E-\x1F\uFFFD]/;

function tableHeaders(name, datFile, columns) {
  const matches = schema.tables.filter(table => table.name === name);
  const definition = matches.find(table => (table.validFor & validForBit) !== 0) ?? matches[0];
  if (!definition) throw new Error(`스키마에 테이블 정의가 없습니다: ${name}`);
  return buildHeaders(name, datFile, definition, columns, { getHeaderLength, allowTrailingColumns });
}

const hasKo = (s) => typeof s === 'string' && /[가-힣]/.test(s);
const hasLocalizedText = (s) => typeof s === 'string' && /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Cyrillic}]/u.test(s);
const cleanText = (s) => {
  if (typeof s !== 'string') return '';
  return s
    .replace(/\[([^\[\]|]+)(?:\|([^\[\]]+))?\]/g, (_, a, b) => b || a)
    .replace(/<[a-zA-Z0-9_]+>\{\{([^}]*)\}\}/g, '$1')
    .replace(/<[a-zA-Z0-9_]+>\{([^}]*)\}/g, '$1')
    .replace(/\r\n/g, '\n')
    .trim();
};

const normalizeCsdPlaceholders = (s) => {
  // .csd의 {0:+d}, {0:d}, {0:.1f} 등 포맷 지정자를 Python 인덱싱 규격(+{0}, {0})으로 변환
  return cleanText(s).replace(/\{(\d+):([^}]*)\}/g, (_, idx, fmt) => {
    const plus = fmt.includes('+') ? '+' : '';
    return `${plus}{${idx}}`;
  });
};

if (schema.version !== SCHEMA_VERSION) {
  console.error(
    `SCHEMA_VERSION_MISMATCH:${schema.version}:${SCHEMA_VERSION}`,
  );
  process.exit(2);
}

const validForBit = game === 'poe2' ? ValidFor.PoE2 : ValidFor.PoE1;
const rawLoader = cdn ?? (archivePath.toLowerCase().endsWith('.ggpk')
  ? await GgpkBundleLoader.open(archivePath)
  : await DiskBundleLoader.open(archivePath));

// The no-flag output remains the original Korean client-source snapshot.
const locales = args.locales
  ? JSON.parse(args.locales)
  : [{ code: 'ko', datFolder: 'Korean', csdLang: 'Korean' }];

try {
  const loader = await FileLoader.create(rawLoader);
  const englishTables = new Map();
  const nativeSkillStatPaths = new Set();
  const includeClipboard = game === 'poe2' && locales.some(locale => locale.code === 'ja');

  async function readColumns(table, columns, folder) {
    const found = await readDatTable(loader, dat, game, table, folder);
    if (!found) return null;
    const { headers, schemaLength, trailingExtension } = tableHeaders(table, found.dat, columns);
    const { rowLength, rowCount } = found.dat;
    const values = {};
    for (const column of columns) {
      const header = headers.get(column);
      if (!header) {
        values[column] = [];
        continue;
      }
      try {
        values[column] = readColumn(header, found.dat);
      } catch (err) {
        throw new SchemaMismatchError(
          'SCHEMA_MISMATCH', table, schemaLength, rowLength,
          `readColumn(${column}):${err?.message || err}`,
        );
      }
    }
    return { values, schemaLength, rowLength, rowCount, trailingExtension };
  }

  async function extractTables({ code, datFolder, csdLang }) {
    const legacy = code === 'ko';
    const hasText = legacy ? hasKo : hasLocalizedText;
    const tableCounts = {};
    const warnings = [];
    async function readPairedColumns(table, columns, { required = true } = {}) {
      const cols = table === 'Words' || columns.includes('Id') ? columns : ['Id', ...columns];
      let source;
      let target;
      try {
        if (!englishTables.has(table)) {
          englishTables.set(table, await readColumns(table, cols, ''));
        }
        source = englishTables.get(table);
        target = await readColumns(table, cols, datFolder);
      } catch (err) {
        if (err instanceof SchemaMismatchError && !required) {
          warnings.push(`선택 테이블 스키마 불일치로 건너뜀: ${err.message}`);
          return null;
        }
        throw err;
      }
      if (!source || !target) {
        if (required) {
          throw new Error(`필수 테이블을 찾을 수 없습니다: ${table} (en=${Boolean(source)}, ${code}=${Boolean(target)})`);
        }
        warnings.push(`선택 테이블 누락으로 건너뜀: ${table}`);
        return null;
      }
      const en = source.values;
      const local = target.values;
      const n = source.rowCount;
      alignLocaleColumns(table, en, local, n);
      for (const column of cols) {
        if (n && !en[column].length) warnings.push(`컬럼 누락(${table}.${column})으로 빈 값 처리`);
      }
      if (table === 'PassiveSkills' && en.PassiveSkillGraphId.some((gid, i) => gid !== local.PassiveSkillGraphId[i])) {
        throw new Error(`${table}: PassiveSkillGraphId mismatch for ${code}`);
      }
      tableCounts[table] = n;
      if (source.trailingExtension || target.trailingExtension) {
        const { schemaLength, rowLength } = source;
        warnings.push(`후행 컬럼 확장 감지(${table}: schema=${schemaLength}, actual=${rowLength}) — 읽는 컬럼 무결성 검증 후 진행`);
        const textCols = cols.filter(c => TEXT_COLUMNS.has(c));
        if (textCols.length && n > 0) {
          let valid = 0;
          for (const col of textCols) {
            for (const values of [en[col], local[col]]) {
              if (values.some(value => typeof value === 'string' && BAD_CONTROL_RE.test(value))) {
                throw new SchemaMismatchError('SCHEMA_MISMATCH', table, schemaLength, rowLength, 'bad text: ' + col);
              }
            }
            valid += local[col].filter(hasText).length;
          }
          if (!valid) throw new SchemaMismatchError('SCHEMA_MISMATCH', table, schemaLength, rowLength, 'no localized text');
        }
      }
      return { count: n, en, local };
    }

    const nodesById = {};
    const nodeNames = {};
    const classes = {};
    const gems = {};
    const items = {};
    const exactPairs = [];
    const statPairs = [];
    const keywordStats = [];
    const flavourPairs = [];
    const keywords = {};
    const conflictingNames = new Map();

    const addPair = (map, enRaw, localRaw) => {
      const en = cleanText(enRaw);
      const translated = cleanText(localRaw);
      if (!en || !translated || en === translated || !hasText(translated)) return;
      if (legacy) {
        if (!(en in map)) map[en] = translated;
        return;
      }
      // A flat dictionary cannot represent multiple translations of one English name.
      if (conflictingNames.get(map)?.has(en)) return;
      if (Object.hasOwn(map, en) && map[en] !== translated) {
        if (!conflictingNames.has(map)) conflictingNames.set(map, new Set());
        conflictingNames.get(map).add(en);
        delete map[en];
      } else {
        map[en] = translated;
      }
    };

    // 1. PassiveSkills
    {
      const ps = await readPairedColumns('PassiveSkills', [
        'PassiveSkillGraphId',
        'Name',
        'FlavourText',
      ]);
      for (let i = 0; i < ps.count; i++) {
        const gid = ps.en.PassiveSkillGraphId[i];
        const en = cleanText(ps.en.Name[i]);
        const translated = cleanText(ps.local.Name[i]);
        if (en && translated && hasText(translated)) {
          if (gid > 0 && gid < 65536) {
            nodesById[String(gid)] = { name: translated, en };
          }
          addPair(nodeNames, en, translated);
        }
        const flEn = cleanText(ps.en.FlavourText[i]);
        const flLocal = cleanText(ps.local.FlavourText[i]);
        if (flEn && flLocal && hasText(flLocal)) {
          flavourPairs.push([flEn, flLocal]);
        }
      }
      // 패시브 포인트·무기 세트 포인트 부여 문구는 .csd가 아닌 ClientStrings에 수록되어 있어 함께 추출한다.
      const cs = await readPairedColumns('ClientStrings', ['Id', 'Text'], { required: false });
      if (cs) {
        for (let i = 0; i < cs.count; i++) {
          const id = String(cs.en.Id[i] || '').trim();
          if (!id.startsWith('PassiveNodeGrants')) continue;
          const enNorm = normalizeCsdPlaceholders(cs.en.Text[i]);
          const localNorm = normalizeCsdPlaceholders(cs.local.Text[i]);
          if (enNorm && localNorm && enNorm !== localNorm && hasText(localNorm)) {
            statPairs.push([enNorm, localNorm]);
          }
        }
      }
    }

    // 2. Characters & Ascendancy
    for (const tbl of ['Characters', 'Ascendancy']) {
      const cols = tbl === 'Ascendancy' ? ['Name', 'FlavourText'] : ['Name'];
      const data = await readPairedColumns(tbl, cols);
      for (let i = 0; i < data.count; i++) {
        addPair(classes, data.en.Name[i], data.local.Name[i]);
        if (tbl === 'Ascendancy') {
          const flEn = cleanText(data.en.FlavourText[i]);
          const flLocal = cleanText(data.local.FlavourText[i]);
          if (flEn && flLocal && hasText(flLocal)) flavourPairs.push([flEn, flLocal]);
        }
      }
    }

    // 3. BaseItemTypes, ItemClasses, Words
    let clipboard, tradeBases;
    {
      const baseColumns = ['Id', 'Name'];
      if (game === 'poe2') baseColumns.push('ItemClass', 'ModDomain');
      const bit = await readPairedColumns('BaseItemTypes', baseColumns);
      for (let i = 0; i < bit.count; i++) {
        const en = cleanText(bit.en.Name[i]);
        const translated = cleanText(bit.local.Name[i]);
        if (!en || !translated || !hasText(translated)) continue;
        const bid = String(bit.en.Id[i] || '');
        if (
          bid.includes('/SkillGems/') ||
          bid.includes('/SupportGems/') ||
          bid.includes('/Gems/') ||
          bid.includes('/Gem/')
        ) {
          addPair(gems, en, translated);
        } else {
          addPair(items, en, translated);
        }
      }
      const ic = await readPairedColumns('ItemClasses', ['Name']);
      for (let i = 0; i < ic.count; i++) addPair(items, ic.en.Name[i], ic.local.Name[i]);
      const wordColumns = ['Wordlist', 'Text', 'Text2'];
      if (includeClipboard) wordColumns.push('HASH32');
      const words = await readPairedColumns('Words', wordColumns);
      const mods = game === 'poe2'
        ? await readPairedColumns('Mods', ['Id', 'Name', 'GenerationType', 'Domain']) : null;
      if (game === 'poe2' && code === 'ko') {
        // The public items map also contains Words (including unique titles).
        // Keep the native class and matching affix domain for trade-only bases.
        const tradeClasses = new Set([
          'Map', 'TowerAugmentation', 'Relic', 'SoulCore', 'StackableCurrency', 'Omen',
          'MapFragment', 'PinnacleKeyStackable', 'Breachstone', 'VaultKey', 'BrequelFruit',
          'ItemisedSanctum', 'UltimatumKey', 'Expedition2Logbooks',
          'UncutSkillGemStackable', 'UncutSupportGemStackable', 'UncutReservationGemStackable',
        ]);
        const magicClasses = new Set(['Map', 'TowerAugmentation', 'Relic']);
        tradeBases = {};
        for (let i = 0; i < bit.count; i++) {
          const ref = bit.en.ItemClass[i];
          const id = ic.en.Id[ref];
          if (!tradeClasses.has(id)) continue;
          const en = cleanText(bit.en.Name[i]), ko = cleanText(bit.local.Name[i]);
          if (!en || !ko || !hasKo(ko) || /\bDNT\b/i.test(en)) continue;
          const label = cleanText(ic.en.Name[ref]);
          const group = tradeBases[label] ??= {
            ko: cleanText(ic.local.Name[ref]), bases: [], prefixes: [], suffixes: [],
          };
          if (!group.bases.includes(en)) group.bases.push(en);
          if (group.bases.length !== 1 || !magicClasses.has(id)) continue;
          for (let j = 0; j < mods.count; j++) {
            if (mods.en.Domain[j] !== bit.en.ModDomain[i]) continue;
            const type = mods.en.GenerationType[j];
            if (type !== 1 && type !== 2) continue;
            const labels = type === 1 ? group.prefixes : group.suffixes;
            for (const name of [mods.en.Name[j], mods.local.Name[j]]) {
              const affix = cleanText(name);
              if (affix && !labels.includes(affix)) labels.push(affix);
            }
          }
        }
      }
      if (includeClipboard && code === 'ja') {
        const stash = await readColumns('UniqueStashLayout', ['WordsKey', 'IsAlternateArt'], '');
        if (!stash || !stash.values.WordsKey.length || !stash.values.IsAlternateArt.length) {
          throw new Error('Missing UniqueStashLayout columns');
        }
        tableCounts.UniqueStashLayout = stash.rowCount;
        clipboard = clipboardTables(bit, ic, words, stash, mods, cleanText);
      }
      for (let i = 0; i < words.count; i++) {
        addPair(items, words.en.Text[i], words.local.Text[i]);
        if (words.en.Text2[i]) addPair(items, words.en.Text2[i], words.local.Text2[i]);
      }
    }

    // 4. ActiveSkills, GemEffects, GrantedEffectLabels
    {
      const asCols = ['Id', 'DisplayedName', 'Description', 'ShortDescription'];
      if (game === 'poe2') asCols.push('StatDescription');
      const as = await readPairedColumns('ActiveSkills', asCols);
      for (let i = 0; i < as.count; i++) {
        const statPath = as.en.StatDescription?.[i];
        if (typeof statPath === 'string' && /^data\/statdescriptions\/.+\.(?:csd|txt)$/i.test(statPath)) {
          nativeSkillStatPaths.add(statPath.toLowerCase());
        }
        addPair(gems, as.en.DisplayedName[i], as.local.DisplayedName[i]);
        const dEn = cleanText(as.en.Description[i]);
        const dLocal = cleanText(as.local.Description[i]);
        if (dEn && dLocal && hasText(dLocal)) exactPairs.push([dEn, dLocal]);
        const sEn = cleanText(as.en.ShortDescription[i]);
        const sLocal = cleanText(as.local.ShortDescription[i]);
        if (sEn && sLocal && hasText(sLocal)) exactPairs.push([sEn, sLocal]);
      }
      const ge = await readPairedColumns('GemEffects', ['Name', 'SupportText', 'SupportName']);
      for (let i = 0; i < ge.count; i++) {
        addPair(gems, ge.en.Name[i], ge.local.Name[i]);
        addPair(gems, ge.en.SupportName[i], ge.local.SupportName[i]);
        const stEn = cleanText(ge.en.SupportText[i]);
        const stLocal = cleanText(ge.local.SupportText[i]);
        if (stEn && stLocal && hasText(stLocal)) exactPairs.push([stEn, stLocal]);
      }
      const gel = await readPairedColumns('GrantedEffectLabels', ['Text'], { required: false });
      if (gel) {
        for (let i = 0; i < gel.count; i++) {
          const lEn = cleanText(gel.en.Text[i]);
          const lLocal = cleanText(gel.local.Text[i]);
          if (lEn && lLocal && hasText(lLocal)) exactPairs.push([lEn, lLocal]);
        }
      }
    }

    if (game === 'poe2' && code === 'ja') restoreJapaneseBaseNames(clipboard, gems, items);

    // 5. FlavourText & KeywordPopups
    {
      const fl = await readPairedColumns('FlavourText', ['Text']);
      for (let i = 0; i < fl.count; i++) {
        const en = cleanText(fl.en.Text[i]);
        const translated = cleanText(fl.local.Text[i]);
        if (en && translated && hasText(translated)) flavourPairs.push([en, translated]);
      }
    }
    if (legacy) {
      const kp = await readPairedColumns(
        'KeywordPopups',
        ['Id', 'Term', 'Definition'],
        { required: false },
      );
      if (kp) {
        for (let i = 0; i < kp.count; i++) {
          const id = String(kp.en.Id[i] || '').trim();
          const termEn = cleanText(kp.en.Term[i]);
          const termLocal = cleanText(kp.local.Term[i]);
          const defEn = cleanText(kp.en.Definition[i]);
          const defLocal = cleanText(kp.local.Definition[i]);
          if (id && termEn && defEn && (hasText(termLocal) || hasText(defLocal))) {
            keywords[id] = {
              termEn,
              termKo: hasText(termLocal) ? termLocal : '',
              definitionEn: defEn,
              definitionKo: hasText(defLocal) ? defLocal : '',
            };
          }
        }
      }
    }

    return {
      code, csdLang, legacy, hasText, tableCounts, warnings, csdBlocks: 0, statMetadata: [],
      nodesById, nodeNames, classes, gems, items, exactPairs, statPairs, keywordStats,
      flavourPairs, keywords, clipboard, tradeBases,
    };
  }

  const dictionaries = [];
  for (const locale of locales) dictionaries.push(await extractTables(locale));
  englishTables.clear();

  // 6. StatDescriptions (.csd / .txt) 재귀 탐색 및 파싱
  const indexBin = await rawLoader.fetchFile('_.index.bin');
  const idxDec = new Uint8Array(decompressedBundleSize(indexBin));
  decompressSliceInBundle(indexBin, 0, idxDec);
  const idx = readIndexBundle(idxDec);
  const pathsDec = new Uint8Array(decompressedBundleSize(idx.pathRepsBundle));
  decompressSliceInBundle(idx.pathRepsBundle, 0, pathsDec);

  // 목록에서 빠진 내부 스킬별 설명 파일은 ActiveSkills 경로로 보완한다.
  const statFilesSet = new Set(nativeSkillStatPaths);
  const walkStatDir = (dir) => {
    let listing;
    try {
      listing = getDirContent(dir, pathsDec, idx.dirsInfo);
    } catch {
      return;
    }
    for (const f of listing.files) {
      const lower = f.toLowerCase();
      if (lower.endsWith('.csd') || lower.endsWith('.txt')) {
        statFilesSet.add(f);
      }
    }
    for (const d of listing.dirs) walkStatDir(d);
  };

  const statRoots =
    game === 'poe2'
      ? ['data/statdescriptions']
      : ['metadata/statdescriptions', 'data/statdescriptions'];
  for (const root of statRoots) {
    walkStatDir(root);
  }

  const allStatFiles = [...statFilesSet];
  // 글로벌 스탯 설명 파일을 우선순위로 정렬하고 specific_skill_stat_descriptions를 뒤에 배치
  const isPriorityFile = (p) => {
    const base = path.posix.basename(p.toLowerCase());
    return (
      base === 'stat_descriptions.csd' ||
      base === 'stat_descriptions.txt' ||
      base === 'passive_skill_stat_descriptions.csd' ||
      base === 'passive_skill_stat_descriptions.txt' ||
      base === 'skill_stat_descriptions.csd' ||
      base === 'skill_stat_descriptions.txt' ||
      base === 'active_skill_gem_stat_descriptions.csd' ||
      base === 'active_skill_gem_stat_descriptions.txt' ||
      base === 'gem_stat_descriptions.csd' ||
      base === 'gem_stat_descriptions.txt'
    );
  };
  allStatFiles.sort((a, b) => {
    const pa = isPriorityFile(a) ? 0 : a.includes('specific_skill_stat_descriptions') ? 2 : 1;
    const pb = isPriorityFile(b) ? 0 : b.includes('specific_skill_stat_descriptions') ? 2 : 1;
    return pa !== pb ? pa - pb : a.localeCompare(b);
  });

  for (const statPath of allStatFiles) {
    const raw = await loader.tryGetFileContents(statPath);
    if (!raw) continue;
    for (const block of parseCsdBlocks(raw)) {
      const english = translationVariants(block.english, block.statCount, game);
      for (const dict of dictionaries) {
        const rows = block.translations.get(dict.csdLang) ?? [];
        if (dict.legacy && cdn && game === 'poe2' && isPriorityFile(statPath)) {
          const linked = entries => entries.filter(row => row.text.includes('[')).map(row => ({ string: row.text }));
          const English = linked(block.english);
          const Korean = linked(rows);
          if (English.length || Korean.length) dict.keywordStats.push({ ids: block.statIds, English, Korean });
        }
        const translated = translationVariants(rows, block.statCount, game);
        if (!english.length || !translated.length) continue;
        dict.csdBlocks++;
        for (const [source, target] of matchVariants(english, translated, dict.legacy)) {
          const en = normalizeCsdPlaceholders(source.text);
          const text = normalizeCsdPlaceholders(target.text);
          if (!en || !text || en === text || !dict.hasText(text)) continue;
          if (!dict.legacy) {
            // Keep the exact CSD formatting, signs and conversion instructions in
            // the raw extraction for auditing, never in the served dictionary.
            dict.statMetadata.push({
              pair: dict.statPairs.length, file: statPath, ids: block.statIds, source, target,
            });
          }
          dict.statPairs.push([en, text]);
        }
      }
    }
  }

  const meta = {
    game,
    ...(cdn ? {
      format: 'cdn', cdnUrl: cdn.cdnUrl, cdnVersion: cdn.cdnVersion, indexSha256: cdn.indexSha256,
    } : { archive: archivePath }),
    schemaVersion: schema.version,
    csdFiles: allStatFiles.length,
  };
  const payloads = {};
  const totals = {};
  for (const dict of dictionaries) {
    if (cdn) dict.warnings.push(...cdn.retryEvents);
    const {
      code, legacy, csdBlocks, tableCounts, nodesById, nodeNames, classes, gems,
      items, exactPairs, statPairs, keywordStats, flavourPairs, keywords, statMetadata,
    } = dict;
    payloads[code] = {
      meta: { ...meta, csdBlocks, tableCounts, ...(args.locales ? { lang: code } : {}) },
      warnings: dict.warnings, nodesById, nodeNames, classes, gems, items, exactPairs, statPairs,
      ...(legacy && cdn && game === 'poe2' ? { keywordStats } : {}),
      flavourPairs,
      ...(legacy ? { keywords } : { statMetadata }),
      ...(dict.clipboard ? { clipboard: dict.clipboard } : {}),
      ...(dict.tradeBases ? { tradeBases: dict.tradeBases } : {}),
    };
    totals[code] = {
      nodesById: Object.keys(nodesById).length,
      nodeNames: Object.keys(nodeNames).length,
      classes: Object.keys(classes).length,
      gems: Object.keys(gems).length,
      items: Object.keys(items).length,
      exactPairs: exactPairs.length,
      statPairs: statPairs.length,
      flavourPairs: flavourPairs.length,
      keywords: Object.keys(keywords).length,
    };
  }
  const outPayload = args.locales ? { meta, locales: payloads } : payloads.ko;
  const counts = args.locales ? totals : totals.ko;
  const warnings = [...new Set(dictionaries.flatMap(dict => dict.warnings))];
  await fs.mkdir(path.dirname(outPath), { recursive: true });
  await fs.writeFile(outPath, JSON.stringify(outPayload), 'utf8');
  console.log(JSON.stringify({ ok: true, outPath, meta: outPayload.meta, counts, warnings }));
} catch (err) {
  if (err instanceof CdnTransportError) {
    console.error('CDN_TRANSPORT: ' + err.message);
    process.exitCode = 3;
  } else if (err instanceof SchemaMismatchError) {
    console.error(err.message);
    process.exitCode = 2;
  } else {
    console.error(err?.stack || String(err));
    process.exitCode = 1;
  }
} finally {
  await rawLoader.close();
}
