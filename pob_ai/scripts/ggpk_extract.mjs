// PoE1 / PoE2 Standalone Content.ggpk 및 Steam Bundles2 한국어·영문 데이터 일괄 추출기
import * as fs from 'node:fs/promises';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';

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
      args[key] = 'true';
    } else {
      args[key] = next;
      i++;
    }
  }
  const required = ['game', 'archive', 'schema', 'runtime-dir', 'out'];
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
const archivePath = path.resolve(args.archive);
const schemaPath = path.resolve(args.schema);
const runtimeDir = path.resolve(args['runtime-dir']);
const outPath = path.resolve(args.out);
const allowTrailingColumns = args['allow-trailing-columns'] === 'true';

// 스크립트 위치(pob_ai/scripts)와 무관하게 런타임 디렉터리(pob_ai/out/ggpk-extractor)의 패키지를 동적 로드
const req = createRequire(path.join(runtimeDir, 'package.json'));
const bundlesMod = await import(pathToFileURL(req.resolve('pathofexile-dat/bundles.js')).href);
const datMod = await import(pathToFileURL(req.resolve('pathofexile-dat/dat.js')).href);
const schemaMod = await import(pathToFileURL(req.resolve('pathofexile-dat-schema')).href);

const {
  FileLoader,
  decompressSliceInBundle,
  decompressedBundleSize,
  getDirContent,
  readIndexBundle,
} = bundlesMod;
const { getHeaderLength, readColumn, readDatFile } = datMod;
const { SCHEMA_VERSION, ValidFor } = schemaMod;

async function readExact(fh, offset, length) {
  const buf = Buffer.allocUnsafe(length);
  let readTotal = 0;
  while (readTotal < length) {
    const { bytesRead } = await fh.read(
      buf,
      readTotal,
      length - readTotal,
      Number(offset) + readTotal,
    );
    if (bytesRead === 0) break;
    readTotal += bytesRead;
  }
  return buf.subarray(0, readTotal);
}

async function readGgpkRecordHeader(fh, offset) {
  const hdr = await readExact(fh, offset, 8);
  return {
    length: hdr.readUInt32LE(0),
    tag: hdr.subarray(4, 8).toString('ascii'),
  };
}

async function readPdirEntries(fh, pdirOffset) {
  const { length, tag } = await readGgpkRecordHeader(fh, pdirOffset);
  if (tag !== 'PDIR') throw new Error(`Expected PDIR at ${pdirOffset}, got ${tag}`);
  const body = await readExact(fh, pdirOffset + 8n, length - 8);
  const nameLen = body.readUInt32LE(0);
  const entryCount = body.readUInt32LE(4);
  let pos = 8 + 32 + nameLen * 2;
  const entries = [];
  for (let i = 0; i < entryCount; i++) {
    const childOffset = body.readBigUInt64LE(pos + 4);
    pos += 12;
    const ch = await readGgpkRecordHeader(fh, childOffset);
    if (ch.tag === 'PDIR') {
      const chMeta = await readExact(fh, childOffset + 8n, 8);
      const cNameLen = chMeta.readUInt32LE(0);
      const name = (await readExact(fh, childOffset + 48n, cNameLen * 2))
        .toString('utf16le')
        .replace(/\0+$/, '');
      entries.push({ name, tag: 'PDIR', offset: childOffset, length: ch.length });
    } else if (ch.tag === 'FILE') {
      const chMeta = await readExact(fh, childOffset + 8n, 4);
      const cNameLen = chMeta.readUInt32LE(0);
      const name = (await readExact(fh, childOffset + 44n, cNameLen * 2))
        .toString('utf16le')
        .replace(/\0+$/, '');
      const dataOffset = childOffset + 44n + BigInt(cNameLen * 2);
      const dataLen = ch.length - (44 + cNameLen * 2);
      entries.push({ name, tag: 'FILE', dataOffset, dataLen });
    }
  }
  return entries;
}

class GgpkBundleLoader {
  // Standalone Content.ggpk 내부의 Bundles2 디렉터리에서 번들 바이트를 직접 읽는다
  constructor(fh, fileMap) {
    this.fh = fh;
    this.fileMap = fileMap;
    this.cache = new Map();
  }

  static async open(ggpkPath) {
    const fh = await fs.open(ggpkPath, 'r');
    try {
      const rootMeta = await readExact(fh, 0n, 28);
      const rootCount = (rootMeta.readUInt32LE(0) - 12) / 8;
      let bundles2Offset = null;
      for (let i = 0; i < rootCount; i++) {
        const off = rootMeta.readBigUInt64LE(12 + i * 8);
        const { tag } = await readGgpkRecordHeader(fh, off);
        if (tag === 'PDIR') {
          const b2 = (await readPdirEntries(fh, off)).find(
            (e) => e.tag === 'PDIR' && e.name === 'Bundles2',
          );
          if (b2) bundles2Offset = b2.offset;
        }
      }
      if (!bundles2Offset) throw new Error('Bundles2 PDIR not found inside Content.ggpk');
      const fileMap = new Map();
      const walk = async (dirOff, prefix) => {
        for (const e of await readPdirEntries(fh, dirOff)) {
          const rel = prefix ? `${prefix}/${e.name}` : e.name;
          if (e.tag === 'PDIR') await walk(e.offset, rel);
          else if (e.tag === 'FILE') fileMap.set(rel.toLowerCase(), e);
        }
      };
      await walk(bundles2Offset, '');
      return new GgpkBundleLoader(fh, fileMap);
    } catch (err) {
      await fh.close();
      throw err;
    }
  }

  async fetchFile(name) {
    const k = name.toLowerCase();
    let hit = this.cache.get(k);
    if (hit) return hit;
    const entry = this.fileMap.get(k);
    if (!entry) throw new Error(`Bundle not found in GGPK: ${name}`);
    const buf = await readExact(this.fh, entry.dataOffset, entry.dataLen);
    hit = new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
    if (this.cache.size > 64) this.cache.clear();
    this.cache.set(k, hit);
    return hit;
  }

  async close() {
    await this.fh.close();
  }
}

class DiskBundleLoader {
  // Steam 클라이언트의 Bundles2 디렉터리에서 번들 파일을 직접 읽는다
  constructor(bundlesDir) {
    this.bundlesDir = bundlesDir;
    this.cache = new Map();
  }

  static async open(targetPath) {
    const st = await fs.stat(targetPath);
    const bundlesDir = st.isDirectory() ? targetPath : path.dirname(targetPath);
    return new DiskBundleLoader(bundlesDir);
  }

  async fetchFile(name) {
    const k = name.toLowerCase();
    let hit = this.cache.get(k);
    if (hit) return hit;
    const diskPath = path.join(this.bundlesDir, ...name.split('/'));
    const buf = await fs.readFile(diskPath);
    hit = new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
    if (this.cache.size > 64) this.cache.clear();
    this.cache.set(k, hit);
    return hit;
  }

  async close() {}
}

class SchemaMismatchError extends Error {
  constructor(code, table, expected, actual, detail = '') {
    const suffix = detail ? `:${detail}` : '';
    super(`${code}:${table}:${expected}:${actual}${suffix}`);
    this.name = 'SchemaMismatchError';
    this.code = code;
    this.table = table;
    this.expected = expected;
    this.actual = actual;
  }
}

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

function buildHeaders(name, datFile, schema, validForBit, neededCols) {
  const matches = schema.tables.filter((s) => s.name === name);
  const sch = matches.find((s) => (s.validFor & validForBit) !== 0) ?? matches[0];
  if (!sch) throw new Error(`스키마에 테이블 정의가 없습니다: ${name}`);
  const headers = new Map();
  let offset = 0;
  for (const column of sch.columns) {
    const hdr = {
      name: column.name || '',
      offset,
      type: {
        array: column.array,
        interval: column.interval,
        integer:
          column.type === 'u16'
            ? { unsigned: true, size: 2 }
            : column.type === 'u32'
              ? { unsigned: true, size: 4 }
              : column.type === 'i16'
                ? { unsigned: false, size: 2 }
                : column.type === 'i32'
                  ? { unsigned: false, size: 4 }
                  : column.type === 'enumrow'
                    ? { unsigned: false, size: 4 }
                    : undefined,
        decimal: column.type === 'f32' ? { size: 4 } : undefined,
        string: column.type === 'string' ? {} : undefined,
        boolean: column.type === 'bool' ? {} : undefined,
        key:
          column.type === 'row' || column.type === 'foreignrow'
            ? { foreign: column.type === 'foreignrow' }
            : undefined,
      },
    };
    const colSize = getHeaderLength(hdr, datFile);
    if (hdr.name) {
      headers.set(hdr.name, hdr);
      if (neededCols.includes(hdr.name) && offset + colSize > datFile.rowLength) {
        throw new SchemaMismatchError(
          'SCHEMA_MISMATCH',
          name,
          offset + colSize,
          datFile.rowLength,
          `col=${hdr.name}`,
        );
      }
    }
    offset += colSize;
  }
  if (offset > datFile.rowLength) {
    throw new SchemaMismatchError('SCHEMA_MISMATCH', name, offset, datFile.rowLength);
  }
  let trailingExtension = false;
  if (offset < datFile.rowLength) {
    if (!allowTrailingColumns) {
      throw new SchemaMismatchError(
        'SCHEMA_TRAILING_EXTENSION',
        name,
        offset,
        datFile.rowLength,
      );
    }
    trailingExtension = true;
  }
  return { headers, schemaLength: offset, trailingExtension };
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

const schema = JSON.parse(await fs.readFile(schemaPath, 'utf8'));
if (schema.version !== SCHEMA_VERSION) {
  console.error(
    `SCHEMA_VERSION_MISMATCH:${schema.version}:${SCHEMA_VERSION}`,
  );
  process.exit(2);
}

const validForBit = game === 'poe2' ? ValidFor.PoE2 : ValidFor.PoE1;
const rawLoader = archivePath.toLowerCase().endsWith('.ggpk')
  ? await GgpkBundleLoader.open(archivePath)
  : await DiskBundleLoader.open(archivePath);

const warnings = [];
const tableCounts = {};

try {
  const loader = await FileLoader.create(rawLoader);

  async function tryReadTableFile(relPaths) {
    for (const rel of relPaths) {
      const bin = await loader.tryGetFileContents(rel);
      if (bin) return bin;
    }
    return null;
  }

  async function readPairedColumns(table, cols, { required = true } = {}) {
    const enCandidates =
      game === 'poe2'
        ? [`Data/Balance/${table}.datc64`, `Data/${table}.datc64`]
        : [`Data/${table}.datc64`];
    const koCandidates =
      game === 'poe2'
        ? [`Data/Balance/Korean/${table}.datc64`, `Data/Korean/${table}.datc64`]
        : [`Data/Korean/${table}.datc64`];

    const enBin = await tryReadTableFile(enCandidates);
    const koBin = await tryReadTableFile(koCandidates);
    if (!enBin || !koBin) {
      if (required) {
        throw new Error(
          `필수 테이블을 찾을 수 없습니다: ${table} (en=${Boolean(enBin)}, ko=${Boolean(koBin)})`,
        );
      }
      warnings.push(`선택 테이블 누락으로 건너뜀: ${table}`);
      return null;
    }

    const enDat = readDatFile('.datc64', enBin);
    const koDat = readDatFile('.datc64', koBin);
    let enMeta;
    let koMeta;
    try {
      enMeta = buildHeaders(table, enDat, schema, validForBit, cols);
      koMeta = buildHeaders(table, koDat, schema, validForBit, cols);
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

  // Bundle directory listings omit some nested PoE2 stat sets.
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

  function parseCsdText(text) {
    const lines = text.split(/\r?\n/);
    const blocks = [];
    let i = 0;
    const readVariants = (statCount) => {
      while (i < lines.length && !lines[i].trim()) i++;
      if (i >= lines.length) return [];
      const countLine = lines[i].trim();
      if (!/^\d+$/.test(countLine)) return [];
      const n = Number(countLine);
      i++;
      const variants = [];
      for (let k = 0; k < n && i < lines.length; k++) {
        let rawLine = lines[i++];
        const quoteFirst = rawLine.indexOf('"');
        if (quoteFirst !== -1) {
          const hasClosing = (s, start) => {
            for (let p = start + 1; p < s.length; p++) {
              if (s[p] === '\\') {
                p++;
                continue;
              }
              if (s[p] === '"') return p;
            }
            return -1;
          };
          while (hasClosing(rawLine, quoteFirst) === -1 && i < lines.length) {
            rawLine += '\n' + lines[i++];
          }
          const qStart = rawLine.indexOf('"');
          let qEnd = -1;
          for (let p = qStart + 1; p < rawLine.length; p++) {
            if (rawLine[p] === '\\') {
              p++;
              continue;
            }
            if (rawLine[p] === '"') {
              qEnd = p;
              break;
            }
          }
          if (qEnd !== -1) {
            const prefix = rawLine.slice(0, qStart).trim();
            const suffix = rawLine.slice(qEnd + 1).trim();
            if (!/\btable_only\b/.test(prefix)) {
              const condTokens = prefix.split(/\s+/).slice(0, statCount).join(' ');
              const hasNegate = /\bnegate\b/.test(suffix);
              const unescaped = rawLine
                .slice(qStart + 1, qEnd)
                .replace(/\\n/g, '\n')
                .replace(/\\"/g, '"')
                .replace(/\\\\/g, '\\');
              variants.push({
                cond: `${condTokens}|neg=${hasNegate ? 1 : 0}`,
                gemQuality: game === 'poe2' && /\bgem_quality\b/.test(prefix),
                text: unescaped,
              });
            }
          }
        }
      }
      return variants;
    };

    while (i < lines.length) {
      const trimmed = lines[i].trim();
      if (trimmed === 'description') {
        i++;
        while (i < lines.length && !lines[i].trim()) i++;
        if (i >= lines.length) break;
        const headerMatch = lines[i].trim().match(/^(\d+)\s+(.+)$/);
        if (!headerMatch) continue;
        const statCount = Number(headerMatch[1]);
        i++;
        const enVariants = readVariants(statCount);
        let koVariants = [];
        while (i < lines.length) {
          const cur = lines[i].trim();
          if (!cur) {
            i++;
            continue;
          }
          if (
            cur === 'description' ||
            cur.startsWith('no_description') ||
            cur.startsWith('include ')
          ) {
            break;
          }
          const langMatch = cur.match(/^lang\s+"([^"]+)"/);
          if (langMatch) {
            i++;
            const vs = readVariants(statCount);
            if (langMatch[1] === 'Korean') koVariants = vs;
            continue;
          }
          break;
        }
        if (enVariants.length && koVariants.length) {
          blocks.push({ enVariants, koVariants });
        }
      } else {
        i++;
      }
    }
    return blocks;
  }

  let csdBlocks = 0;
  for (const statPath of allStatFiles) {
    const raw = await loader.tryGetFileContents(statPath);
    if (!raw) continue;
    const text =
      raw[0] === 0xff && raw[1] === 0xfe
        ? Buffer.from(raw).subarray(2).toString('utf16le')
        : Buffer.from(raw).toString('utf8');
    for (const blk of parseCsdText(text)) {
      csdBlocks++;
      const koByCond = new Map();
      const koByQualityCond = new Map();
      for (const kv of blk.koVariants) {
        const previous = koByCond.get(kv.cond);
        if (previous === undefined) koByCond.set(kv.cond, kv.text);
        else if (previous !== kv.text) koByCond.set(kv.cond, null);
        const key = `${kv.cond}|quality=${kv.gemQuality}`;
        if (!koByQualityCond.has(key)) koByQualityCond.set(key, kv.text);
      }
      for (const ev of blk.enVariants) {
        const qualityKey = `${ev.cond}|quality=${ev.gemQuality}`;
        // The other language sometimes omits gem_quality on a shared string.
        // Fall back only if the numeric condition has one possible translation.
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

  const outPayload = {
    meta: {
      game,
      archive: archivePath,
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
  if (err instanceof SchemaMismatchError) {
    console.error(err.message);
    process.exit(2);
  }
  console.error(err?.stack || String(err));
  process.exit(1);
} finally {
  await rawLoader.close();
}
