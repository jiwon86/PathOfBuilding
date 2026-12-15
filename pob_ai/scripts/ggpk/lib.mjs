import { createHash, randomUUID } from 'node:crypto';
import * as fs from 'node:fs/promises';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

export async function loadDatRuntime(runtimeDir, schemaPath) {
  // 프로젝트 소스와 분리된 런타임에서 동일한 파서 버전을 로드한다.
  const runtime = createRequire(path.resolve(runtimeDir, 'package.json'));
  const load = name => import(pathToFileURL(runtime.resolve(name)).href);
  const [bundles, dat, schemaModule, schemaText] = await Promise.all([
    load('pathofexile-dat/bundles.js'),
    load('pathofexile-dat/dat.js'),
    load('pathofexile-dat-schema'),
    fs.readFile(schemaPath, 'utf8'),
  ]);
  return { bundles, dat, schemaModule, schema: JSON.parse(schemaText) };
}

class BundleLoader {
  #cache = new Map();

  async fetchFile(name) {
    const key = name.toLowerCase();
    if (this.#cache.has(key)) return this.#cache.get(key);
    const bytes = await this.readFile(name);
    // 번들을 다시 쓰는 경로는 많지만 열린 추출기 수명 전체에 보관하지 않는다.
    if (this.#cache.size > 64) this.#cache.clear();
    this.#cache.set(key, bytes);
    return bytes;
  }

  async close() {}
}

export class GgpkBundleLoader extends BundleLoader {
  constructor(file, size) {
    super();
    this.file = file;
    this.size = size;
    this.entries = new Map();
  }

  static async open(archivePath) {
    const file = await fs.open(archivePath, 'r');
    try {
      const { size } = await file.stat();
      const loader = new GgpkBundleLoader(file, size);
      await loader.index();
      return loader;
    } catch (error) {
      await file.close();
      throw error;
    }
  }

  async read(position, length) {
    if (!Number.isSafeInteger(position) || !Number.isSafeInteger(length)
        || position < 0 || length < 0 || length > this.size - position) {
      throw new Error('GGPK record is outside the archive');
    }
    const bytes = Buffer.allocUnsafe(length);
    for (let offset = 0; offset < length;) {
      const { bytesRead } = await this.file.read(bytes, offset, length - offset, position + offset);
      if (!bytesRead) throw new Error('Truncated GGPK record at byte ' + (position + offset));
      offset += bytesRead;
    }
    return bytes;
  }

  async header(position) {
    const bytes = await this.read(position, 8);
    const length = bytes.readUInt32LE(0);
    if (length < 8 || length > this.size - position) throw new Error('Invalid GGPK record length');
    return { length, tag: bytes.toString('ascii', 4, 8) };
  }

  async directory(position) {
    const { length, tag } = await this.header(position);
    if (tag !== 'PDIR') throw new Error('Expected GGPK directory at byte ' + position);
    const body = await this.read(position + 8, length - 8);
    const count = body.readUInt32LE(4);
    const start = 40 + body.readUInt32LE(0) * 2;
    if (start + count * 12 !== body.length) throw new Error('Invalid GGPK directory size');

    const entries = [];
    for (let i = 0; i < count; i++) {
      const child = Number(body.readBigUInt64LE(start + 12 * i + 4));
      const record = await this.header(child);
      if (record.tag !== 'PDIR' && record.tag !== 'FILE') {
        throw new Error('Invalid child record type ' + record.tag);
      }
      const nameLength = (await this.read(child + 8, 4)).readUInt32LE(0) * 2;
      const nameOffset = record.tag === 'PDIR' ? 48 : 44;
      if (nameOffset + nameLength > record.length) throw new Error('Invalid GGPK child name length');
      const name = (await this.read(child + nameOffset, nameLength)).toString('utf16le').replace(/\0+$/, '');
      entries.push({
        name,
        tag: record.tag,
        child,
        dataOffset: child + nameOffset + nameLength,
        dataLength: record.length - nameOffset - nameLength,
      });
    }
    return entries;
  }

  async index() {
    const header = await this.read(0, 12);
    const length = header.readUInt32LE(0);
    if (header.toString('ascii', 4, 8) !== 'GGPK' || length < 20 || (length - 12) % 8) {
      throw new Error('Expected GGPK archive header');
    }
    const offsets = await this.read(12, length - 12);
    let bundlesDir;
    for (let i = 0; i < offsets.length; i += 8) {
      const root = Number(offsets.readBigUInt64LE(i));
      if ((await this.header(root)).tag !== 'PDIR') continue;
      bundlesDir = (await this.directory(root)).find(entry => entry.tag === 'PDIR' && entry.name === 'Bundles2');
      if (bundlesDir) break;
    }
    if (!bundlesDir) throw new Error('Bundles2 is absent from the GGPK root');

    const stack = [{ position: bundlesDir.child, prefix: '' }];
    const visited = new Set();
    while (stack.length) {
      const { position, prefix } = stack.pop();
      if (visited.has(position)) throw new Error('GGPK directory records are linked more than once');
      visited.add(position);
      for (const entry of await this.directory(position)) {
        const relative = prefix + entry.name;
        if (entry.tag === 'PDIR') stack.push({ position: entry.child, prefix: relative + '/' });
        else this.entries.set(relative.toLowerCase(), entry);
      }
    }
  }

  async readFile(name) {
    const entry = this.entries.get(name.toLowerCase());
    if (!entry) throw new Error('Bundle missing from GGPK: ' + name);
    return this.read(entry.dataOffset, entry.dataLength);
  }

  async close() {
    await this.file.close();
  }
}

export class DiskBundleLoader extends BundleLoader {
  constructor(directory) {
    super();
    this.directory = directory;
  }

  static async open(targetPath) {
    const stat = await fs.stat(targetPath);
    return new DiskBundleLoader(stat.isDirectory() ? targetPath : path.dirname(targetPath));
  }

  readFile(name) {
    return fs.readFile(path.join(this.directory, ...name.split('/')));
  }
}

// URL 정규화 전에 검사한다. URL 파서가 '..' 또는 인코딩된 경로를 지우기 전이어야 한다.
const CDN_ROOT = /^https:\/\/(patch-poe2\.poecdn\.com|patch\.poecdn\.com|poe\.gdn\.gamecdn\.net\/live\/patch)\/(\d+(?:\.\d+){2,6})\/?$/;
const MAX_BUNDLE_BYTES = 256 * 1024 * 1024; // PoE 2 인덱스만 약 142 MB
// Akamai 에지의 네거티브 404 캐시(최대 ~60초)와 일시적 5xx를 넘길 수 있도록 제한된 백오프를 둔다.
const CDN_RETRY_DELAYS_MS = [2_000, 8_000, 20_000, 35_000];
const CDN_RETRYABLE_STATUSES = new Set([408, 429, 500, 502, 503, 504]);

function isRetryableCdnStatus(status, url) {
  if (CDN_RETRYABLE_STATUSES.has(status)) return true;
  // 인덱스에 명시된 동일 버전 번들이 CDN 에지에서 일시적으로 404를 반환한다.
  return status === 404 && url.endsWith('.bundle.bin');
}

async function downloadBundle(url) {
  const request = (retrying) => fetch(url, {
    redirect: 'error',
    signal: AbortSignal.timeout(300_000),
    headers: retrying
      ? {
        'Accept-Encoding': 'identity',
        'Cache-Control': 'no-cache',
        Pragma: 'no-cache',
        Connection: 'close',
      }
      : { 'Accept-Encoding': 'identity' },
  });
  let response = await request(false);
  for (const wait of CDN_RETRY_DELAYS_MS) {
    if (!isRetryableCdnStatus(response.status, url)) break;
    await response.body?.cancel();
    console.warn(`CDN HTTP ${response.status}, retrying after ${wait} ms: ${url}`);
    await delay(wait);
    response = await request(true);
  }
  const length = Number(response.headers.get('content-length'));
  if (response.status !== 200 || !response.body || length > MAX_BUNDLE_BYTES) {
    await response.body?.cancel();
    throw new Error(`Invalid CDN response (HTTP ${response.status}, ${length} bytes): ${url}`);
  }
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > MAX_BUNDLE_BYTES) throw new Error('Oversized CDN bundle: ' + url);
    chunks.push(chunk);
  }
  if (!size || (length && length !== size)) throw new Error('Incomplete CDN bundle: ' + url);
  return Buffer.concat(chunks, size);
}

export class CdnBundleLoader extends BundleLoader {
  constructor(baseUrl, cacheDir) {
    super();
    const match = CDN_ROOT.exec(baseUrl);
    if (!match) throw new Error('Invalid GGG CDN URL');
    this.game = match[1] === 'patch-poe2.poecdn.com' ? 'poe2' : 'poe1';
    this.cdnVersion = match[2];
    this.cdnUrl = `https://${match[1]}/${this.cdnVersion}/`;
    this.cacheDir = cacheDir
      ? path.resolve(cacheDir, `${new URL(this.cdnUrl).hostname}-${this.cdnVersion}`)
      : null;
  }

  static async open(baseUrl, cacheDir) {
    const loader = new CdnBundleLoader(baseUrl, cacheDir);
    if (loader.cacheDir) {
      await fs.mkdir(loader.cacheDir, { recursive: true });
      if (!(await fs.lstat(loader.cacheDir)).isDirectory()) throw new Error('Invalid CDN cache directory');
    }
    return loader;
  }

  async readFile(name) {
    const index = name === '_.index.bin';
    if (!index && (name.includes('..') || !/^(?:[\w -][\w .-]*\/)*[\w -][\w .-]*\.bundle\.bin$/.test(name))) {
      throw new Error('Invalid CDN bundle path');
    }
    const url = this.cdnUrl + 'Bundles2/' + name;
    const bytes = this.cacheDir ? await this.#cachedBundle(name, url) : await downloadBundle(url);
    if (index) this.indexSha256 = createHash('sha256').update(bytes).digest('hex');
    return bytes;
  }

  async #cachedBundle(name, url) {
    // 인덱스에 든 경로로 캐시 하위 디렉터리를 따라가지 않는다.
    const target = path.join(this.cacheDir, name.replaceAll('/', '@'));
    try {
      const stat = await fs.lstat(target);
      if (!stat.isFile() || !stat.size || stat.size > MAX_BUNDLE_BYTES) {
        throw new Error('Invalid cached CDN bundle: ' + target);
      }
      return await fs.readFile(target);
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
    }
    const bytes = await downloadBundle(url);
    const temporary = path.join(this.cacheDir, randomUUID() + '.tmp');
    try {
      await fs.writeFile(temporary, bytes, { flag: 'wx' });
      await fs.rename(temporary, target);
    } finally {
      await fs.rm(temporary, { force: true });
    }
    return bytes;
  }
}

// 정확히 검증된 폭 조합과 이전 i18n CLI의 명시적 허용을 구분한다.
export class SchemaMismatchError extends Error {
  constructor(code, table, expected, actual, detail = '') {
    super([code, table, expected, actual, ...(detail ? [detail] : [])].join(':'));
    this.name = 'SchemaMismatchError';
    this.code = code;
    this.table = table;
    this.expected = expected;
    this.actual = actual;
  }
}

function datHeader(column, offset) {
  const integer = /^(?:[ui](?:8|16|32|64)|enumrow)$/.test(column.type);
  const decimal = column.type === 'f32' || column.type === 'f64';
  return {
    name: column.name ?? '',
    offset,
    type: {
      array: column.array,
      interval: column.interval,
      integer: integer ? {
        unsigned: column.type.startsWith('u'),
        size: column.type === 'enumrow' ? 4 : Number(column.type.slice(1)) / 8,
      } : undefined,
      decimal: decimal ? { size: Number(column.type.slice(1)) / 8 } : undefined,
      string: column.type === 'string' ? {} : undefined,
      boolean: column.type === 'bool' ? {} : undefined,
      key: column.type === 'row' || column.type === 'foreignrow'
        ? { foreign: column.type === 'foreignrow' } : undefined,
    },
  };
}

export function buildHeaders(table, datFile, definition, needed, {
  getHeaderLength,
  strictColumns = false,
  allowTrailingColumns = false,
  observedLayout,
}) {
  const selected = new Set(needed);
  const headers = new Map();
  let schemaLength = 0;
  for (const column of definition.columns) {
    const header = datHeader(column, schemaLength);
    const size = getHeaderLength(header, datFile);
    if (!Number.isSafeInteger(size) || size <= 0) throw new Error('Invalid schema field in ' + table);
    schemaLength += size;
    if (!selected.has(header.name)) continue;
    if (strictColumns && headers.has(header.name)) {
      throw new Error(table + ' has conflicting definitions for ' + header.name);
    }
    if (!strictColumns && schemaLength > datFile.rowLength) {
      throw new SchemaMismatchError('SCHEMA_MISMATCH', table, schemaLength, datFile.rowLength, 'col=' + header.name);
    }
    headers.set(header.name, header);
  }
  if (strictColumns) {
    const missing = needed.filter(name => !headers.has(name));
    if (missing.length) throw new Error(table + ' schema is missing ' + missing.join(', '));
  }
  if (schemaLength > datFile.rowLength) {
    throw new SchemaMismatchError('SCHEMA_MISMATCH', table, schemaLength, datFile.rowLength);
  }
  const trailingExtension = schemaLength < datFile.rowLength;
  const matchesObserved = observedLayout?.[0] === schemaLength && observedLayout[1] === datFile.rowLength;
  if (trailingExtension && !allowTrailingColumns && !matchesObserved) {
    throw new SchemaMismatchError('SCHEMA_TRAILING_EXTENSION', table, schemaLength, datFile.rowLength);
  }
  return { headers, schemaLength, trailingExtension };
}

export async function readDatTable(loader, datModule, game, table, language = '') {
  const roots = game === 'poe2' ? ['Data/Balance', 'Data'] : ['Data'];
  for (const root of roots) {
    const file = [root, ...(language ? [language] : []), table + '.datc64'].join('/');
    const contents = await loader.tryGetFileContents(file);
    if (contents) return { file, dat: datModule.readDatFile('.datc64', contents) };
  }
  return null;
}

export function decodeCsd(bytes) {
  const data = Buffer.from(bytes);
  const wide = (data[0] === 0xff && data[1] === 0xfe) ||
    (data.length > 2 && data[1] === 0);
  return data.toString(wide ? 'utf16le' : 'utf8').replace(/^\ufeff/, '');
}

const CSD_HEADER = /^(\d+)\s+(.+)$/;
const CSD_LANG = /^lang\s+"([^"]+)"/;
const CSD_QUOTE = /"(?:[^"\\]|\\[\s\S])*"/;

function csdVariant(line) {
  const quote = CSD_QUOTE.exec(line);
  if (!quote) return null;
  return {
    prefix: line.slice(0, quote.index).trim(),
    suffix: line.slice(quote.index + quote[0].length).trim(),
    text: quote[0].slice(1, -1).replace(/\\n/g, '\n').replace(/\\"/g, '"'),
    multiline: line.includes('\n'),
  };
}

export function* parseCsdBlocks(raw) {
  const lines = decodeCsd(raw).split(/\r?\n/);
  let position = 0;
  const skipBlankLines = () => {
    while (position < lines.length && !lines[position].trim()) position++;
  };
  const readVariants = () => {
    skipBlankLines();
    const count = lines[position]?.trim();
    if (!count || !/^\d+$/.test(count)) return [];
    position++;
    const variants = [];
    for (let index = 0; index < Number(count) && position < lines.length; index++) {
      let rawLine = lines[position++];
      const firstQuote = rawLine.indexOf('"');
      if (firstQuote === -1) continue;
      let variant = csdVariant(rawLine);
      while (!variant && position < lines.length) {
        rawLine += '\n' + lines[position++];
        variant = csdVariant(rawLine);
      }
      if (variant) variants.push(variant);
    }
    return variants;
  };

  // 수치 조건과 포맷 지정자는 원본대로 보존하고 소비자가 필요한 것만 해석한다.
  while (position < lines.length) {
    if (lines[position++].trim() !== 'description') continue;
    skipBlankLines();
    const header = CSD_HEADER.exec(lines[position]?.trim() ?? '');
    if (!header) continue;
    position++;
    const statIds = header[2].trim().split(/\s+/).slice(0, Number(header[1]));
    const english = readVariants();
    const translations = new Map();
    while (position < lines.length) {
      skipBlankLines();
      const lang = CSD_LANG.exec(lines[position]?.trim() ?? '');
      if (!lang) break;
      position++;
      translations.set(lang[1], readVariants());
    }
    yield { statIds, statCount: Number(header[1]), english, translations };
  }
}
