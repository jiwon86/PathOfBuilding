// PoE1 / PoE2 Content.ggpk, Steam Bundles2, GGG CDN 한국어·영문 데이터 일괄 추출기
import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import {
  buildHeaders, CdnBundleLoader, CdnTransportError, DiskBundleLoader, GgpkBundleLoader,
  loadDatRuntime, parseCsdBlocks, readDatTable, SchemaMismatchError,
} from './ggpk/lib.mjs';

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

const warnings = [];
const tableCounts = {};

try {
  const loader = await FileLoader.create(rawLoader);

  async function readPairedColumns(table, cols, { required = true } = {}) {
    const english = await readDatTable(loader, dat, game, table);
    const korean = await readDatTable(loader, dat, game, table, 'Korean');
    if (!english || !korean) {
      if (required) {
        throw new Error(
          `필수 테이블을 찾을 수 없습니다: ${table} (en=${Boolean(english)}, ko=${Boolean(korean)})`,
        );
      }
      warnings.push(`선택 테이블 누락으로 건너뜀: ${table}`);
      return null;
    }

    const enDat = english.dat;
    const koDat = korean.dat;
    let enMeta;
    let koMeta;
    try {
      enMeta = tableHeaders(table, enDat, cols);
      koMeta = tableHeaders(table, koDat, cols);
    } catch (err) {
      if (err instanceof SchemaMismatchError && !required) {
        warnings.push(`선택 테이블 스키마 불일치로 건너뜀: ${err.message}`);
        return null;
      }
      throw err;
    }

    const enHdrs = enMeta.headers;
    const koHdrs = koMeta.headers;
    const hasTrailing = enMeta.trailingExtension || koMeta.trailingExtension;
    if (hasTrailing) {
      warnings.push(
        `후행 컬럼 확장 감지(${table}: schema=${enMeta.schemaLength}, actual=${enDat.rowLength}) — 읽는 컬럼 무결성 검증 후 진행`,
      );
    }

    const n = Math.min(enDat.rowCount, koDat.rowCount);
    tableCounts[table] = n;
    const en = {};
    const ko = {};
    for (const col of cols) {
      const eh = enHdrs.get(col);
      const kh = koHdrs.get(col);
      if (!eh || !kh) {
        warnings.push(`컬럼 누락(${table}.${col})으로 빈 값 처리`);
        en[col] = [];
        ko[col] = [];
        continue;
      }
      try {
        en[col] = readColumn(eh, enDat);
        ko[col] = readColumn(kh, koDat);
      } catch (err) {
        throw new SchemaMismatchError(
          'SCHEMA_MISMATCH',
          table,
          enMeta.schemaLength,
          enDat.rowLength,
          `readColumn(${col}):${err?.message || err}`,
        );
      }
    }

    if (hasTrailing) {
      // 후행 확장 테이블은 실제 읽은 텍스트 컬럼에 제어문자 깨짐이 없고 유효 한글이 최소 1건 이상 존재하는지 검증
      const textCols = cols.filter((c) => TEXT_COLUMNS.has(c));
      if (textCols.length > 0 && n > 0) {
        let validKoCount = 0;
        let badControlSamples = 0;
        for (const col of textCols) {
          let checked = 0;
          for (let i = 0; i < n; i++) {
            const ev = en[col][i];
            const kv = ko[col][i];
            if (typeof ev === 'string' && ev.trim()) {
              if (checked < 50 && BAD_CONTROL_RE.test(ev)) badControlSamples++;
              checked++;
            }
            if (typeof kv === 'string' && kv.trim()) {
              if (checked < 50 && BAD_CONTROL_RE.test(kv)) badControlSamples++;
              if (hasKo(kv) && !BAD_CONTROL_RE.test(kv)) validKoCount++;
            }
          }
        }
        if (badControlSamples > 0 || validKoCount === 0) {
          throw new SchemaMismatchError(
            'SCHEMA_MISMATCH',
            table,
            enMeta.schemaLength,
            enDat.rowLength,
            `sanity_failed(validKo=${validKoCount},badCtrl=${badControlSamples})`,
          );
        }
      }
    }

    return { count: n, en, ko };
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
  const nativeSkillStatPaths = new Set();

  const addPair = (map, enRaw, koRaw) => {
    const en = cleanText(enRaw);
    const ko = cleanText(koRaw);
    if (en && ko && en !== ko && hasKo(ko) && !(en in map)) {
      map[en] = ko;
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
      const ko = cleanText(ps.ko.Name[i]);
      if (en && ko && hasKo(ko)) {
        if (gid > 0 && gid < 65536) {
          nodesById[String(gid)] = { name: ko, en };
        }
        if (en !== ko && !(en in nodeNames)) {
          nodeNames[en] = ko;
        }
      }
      const flEn = cleanText(ps.en.FlavourText[i]);
      const flKo = cleanText(ps.ko.FlavourText[i]);
      if (flEn && flKo && hasKo(flKo)) {
        flavourPairs.push([flEn, flKo]);
      }
    }
    // 패시브 포인트·무기 세트 포인트 부여 문구는 .csd가 아닌 ClientStrings에 수록되어 있어 함께 추출한다.
    const cs = await readPairedColumns('ClientStrings', ['Id', 'Text'], { required: false });
    if (cs) {
      for (let i = 0; i < cs.count; i++) {
        const id = String(cs.en.Id[i] || '').trim();
        if (!id.startsWith('PassiveNodeGrants')) continue;
        const enNorm = normalizeCsdPlaceholders(cs.en.Text[i]);
        const koNorm = normalizeCsdPlaceholders(cs.ko.Text[i]);
        if (enNorm && koNorm && enNorm !== koNorm && hasKo(koNorm)) {
          statPairs.push([enNorm, koNorm]);
        }
      }
    }
  }

  // 2. Characters & Ascendancy
  for (const tbl of ['Characters', 'Ascendancy']) {
    const cols = tbl === 'Ascendancy' ? ['Name', 'FlavourText'] : ['Name'];
    const data = await readPairedColumns(tbl, cols);
    for (let i = 0; i < data.count; i++) {
      addPair(classes, data.en.Name[i], data.ko.Name[i]);
      if (tbl === 'Ascendancy') {
        const flEn = cleanText(data.en.FlavourText[i]);
        const flKo = cleanText(data.ko.FlavourText[i]);
        if (flEn && flKo && hasKo(flKo)) flavourPairs.push([flEn, flKo]);
      }
    }
  }

  // 3. BaseItemTypes, ItemClasses, Words
  {
    const bit = await readPairedColumns('BaseItemTypes', ['Id', 'Name']);
    for (let i = 0; i < bit.count; i++) {
      const en = cleanText(bit.en.Name[i]);
      const ko = cleanText(bit.ko.Name[i]);
      if (!en || !ko || !hasKo(ko)) continue;
      const bid = String(bit.en.Id[i] || '');
      if (
        bid.includes('/SkillGems/') ||
        bid.includes('/SupportGems/') ||
        bid.includes('/Gems/') ||
        bid.includes('/Gem/')
      ) {
        addPair(gems, en, ko);
      } else {
        addPair(items, en, ko);
      }
    }
    const ic = await readPairedColumns('ItemClasses', ['Name']);
    for (let i = 0; i < ic.count; i++) addPair(items, ic.en.Name[i], ic.ko.Name[i]);
    const words = await readPairedColumns('Words', ['Wordlist', 'Text', 'Text2']);
    for (let i = 0; i < words.count; i++) {
      addPair(items, words.en.Text[i], words.ko.Text[i]);
      if (words.en.Text2[i]) addPair(items, words.en.Text2[i], words.ko.Text2[i]);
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
      addPair(gems, as.en.DisplayedName[i], as.ko.DisplayedName[i]);
      const dEn = cleanText(as.en.Description[i]);
      const dKo = cleanText(as.ko.Description[i]);
      if (dEn && dKo && hasKo(dKo)) exactPairs.push([dEn, dKo]);
      const sEn = cleanText(as.en.ShortDescription[i]);
      const sKo = cleanText(as.ko.ShortDescription[i]);
      if (sEn && sKo && hasKo(sKo)) exactPairs.push([sEn, sKo]);
    }
    const ge = await readPairedColumns('GemEffects', ['Name', 'SupportText', 'SupportName']);
    for (let i = 0; i < ge.count; i++) {
      addPair(gems, ge.en.Name[i], ge.ko.Name[i]);
      addPair(gems, ge.en.SupportName[i], ge.ko.SupportName[i]);
      const stEn = cleanText(ge.en.SupportText[i]);
      const stKo = cleanText(ge.ko.SupportText[i]);
      if (stEn && stKo && hasKo(stKo)) exactPairs.push([stEn, stKo]);
    }
    const gel = await readPairedColumns('GrantedEffectLabels', ['Text'], { required: false });
    if (gel) {
      for (let i = 0; i < gel.count; i++) {
        const lEn = cleanText(gel.en.Text[i]);
        const lKo = cleanText(gel.ko.Text[i]);
        if (lEn && lKo && hasKo(lKo)) exactPairs.push([lEn, lKo]);
      }
    }
  }

  // 5. FlavourText & KeywordPopups
  {
    const fl = await readPairedColumns('FlavourText', ['Text']);
    for (let i = 0; i < fl.count; i++) {
      const en = cleanText(fl.en.Text[i]);
      const ko = cleanText(fl.ko.Text[i]);
      if (en && ko && hasKo(ko)) flavourPairs.push([en, ko]);
    }
    const kp = await readPairedColumns(
      'KeywordPopups',
      ['Id', 'Term', 'Definition'],
      { required: false },
    );
    if (kp) {
      for (let i = 0; i < kp.count; i++) {
        const id = String(kp.en.Id[i] || '').trim();
        const termEn = cleanText(kp.en.Term[i]);
        const termKo = cleanText(kp.ko.Term[i]);
        const defEn = cleanText(kp.en.Definition[i]);
        const defKo = cleanText(kp.ko.Definition[i]);
        if (id && termEn && defEn && (hasKo(termKo) || hasKo(defKo))) {
          keywords[id] = {
            termEn,
            termKo: hasKo(termKo) ? termKo : '',
            definitionEn: defEn,
            definitionKo: hasKo(defKo) ? defKo : '',
          };
        }
      }
    }
  }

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

  function translationVariants(rows, statCount) {
    return rows.filter(row => !/\btable_only\b/.test(row.prefix)).map(row => {
      const conditions = row.prefix.split(/\s+/).slice(0, statCount).join(' ');
      const negate = /\bnegate\b/.test(row.suffix) ? 1 : 0;
      return {
        cond: `${conditions}|neg=${negate}`,
        gemQuality: game === 'poe2' && /\bgem_quality\b/.test(row.prefix),
        text: row.text.replace(/\\\\/g, '\\'),
      };
    });
  }

  let csdBlocks = 0;
  for (const statPath of allStatFiles) {
    const raw = await loader.tryGetFileContents(statPath);
    if (!raw) continue;
    for (const block of parseCsdBlocks(raw)) {
      // cleanText strips [id|label]. Preserve the official links for the
      // existing PoE 2 tooltip alias matcher before normalizing the strings.
      if (cdn && game === 'poe2' && isPriorityFile(statPath)) {
        const linked = rows => rows.filter(row => row.text.includes('[')).map(row => ({ string: row.text }));
        const English = linked(block.english);
        const Korean = linked(block.translations.get('Korean') ?? []);
        if (English.length || Korean.length) keywordStats.push({ ids: block.statIds, English, Korean });
      }
      const enVariants = translationVariants(block.english, block.statCount);
      const koVariants = translationVariants(block.translations.get('Korean') ?? [], block.statCount);
      if (!enVariants.length || !koVariants.length) continue;
      csdBlocks++;
      const koByCond = new Map();
      const koByQualityCond = new Map();
      for (const kv of koVariants) {
        const previous = koByCond.get(kv.cond);
        if (previous === undefined) koByCond.set(kv.cond, kv.text);
        else if (previous !== kv.text) koByCond.set(kv.cond, null);
        const key = `${kv.cond}|quality=${kv.gemQuality}`;
        if (!koByQualityCond.has(key)) koByQualityCond.set(key, kv.text);
      }
      for (const ev of enVariants) {
        const qualityKey = `${ev.cond}|quality=${ev.gemQuality}`;
        // 언어별로 gem_quality 표기가 다를 때 수치 조건의 대응 문구가 하나면 사용한다.
        const kText = koByQualityCond.get(qualityKey) ?? koByCond.get(ev.cond);
        if (!kText) continue;
        const enNorm = normalizeCsdPlaceholders(ev.text);
        const koNorm = normalizeCsdPlaceholders(kText);
        if (enNorm && koNorm && enNorm !== koNorm && hasKo(koNorm)) {
          statPairs.push([enNorm, koNorm]);
        }
      }
    }
  }

  if (cdn) warnings.push(...cdn.retryEvents);
  const outPayload = {
    meta: {
      game,
      ...(cdn ? {
        format: 'cdn',
        cdnUrl: cdn.cdnUrl,
        cdnVersion: cdn.cdnVersion,
        indexSha256: cdn.indexSha256,
      } : { archive: archivePath }),
      schemaVersion: schema.version,
      csdFiles: allStatFiles.length,
      csdBlocks,
      tableCounts,
    },
    warnings,
    nodesById,
    nodeNames,
    classes,
    gems,
    items,
    exactPairs,
    statPairs,
    ...(cdn && game === 'poe2' ? { keywordStats } : {}),
    flavourPairs,
    keywords,
  };
  await fs.mkdir(path.dirname(outPath), { recursive: true });
  await fs.writeFile(outPath, JSON.stringify(outPayload), 'utf8');
  console.log(
    JSON.stringify({
      ok: true,
      outPath,
      meta: outPayload.meta,
      counts: {
        nodesById: Object.keys(nodesById).length,
        nodeNames: Object.keys(nodeNames).length,
        classes: Object.keys(classes).length,
        gems: Object.keys(gems).length,
        items: Object.keys(items).length,
        exactPairs: exactPairs.length,
        statPairs: statPairs.length,
        flavourPairs: flavourPairs.length,
        keywords: Object.keys(keywords).length,
      },
      warnings,
    }),
  );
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
