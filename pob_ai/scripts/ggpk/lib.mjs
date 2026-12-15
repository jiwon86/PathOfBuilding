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
const CDN_RETRY_DELAYS_MS = [2_000, 8_000, 20_000, 35_000, 60_000, 60_000];
const MAX_TOTAL_RETRY_MS = 600_000;
const CDN_RETRYABLE_STATUSES = new Set([408, 429, 500, 502, 503, 504]);

function isRetryableCdnStatus(status, url) {
  if (CDN_RETRYABLE_STATUSES.has(status)) return true;
  // 인덱스에 명시된 번들에서만 동일한 URL의 404 이후 정상 응답을 확인했다.
  return status === 404 && url.endsWith('.bundle.bin');
}

const CDN_NETWORK_ERRORS = new Set([
  'EAI_AGAIN', 'ECONNRESET', 'ECONNREFUSED', 'ECONNABORTED', 'ETIMEDOUT',
  'EHOSTUNREACH', 'ENETUNREACH', 'EPIPE', 'ERR_STREAM_PREMATURE_CLOSE',
  'UND_ERR_SOCKET', 'UND_ERR_CONNECT_TIMEOUT', 'UND_ERR_HEADERS_TIMEOUT',
  'UND_ERR_BODY_TIMEOUT', 'UND_ERR_RES_CONTENT_LENGTH_MISMATCH',
]);

export class CdnTransportError extends Error {
  constructor(message) {
    super(message);
    this.name = 'CdnTransportError';
  }
}

function numericHeader(value) {
  return /^\d+$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : null;
}

// 원본 헤더와 에지 호스트명은 기록하지 않고 공개 캐시 지시자와 TCP_* 토큰만 남긴다.
function cacheDiagnostics(headers) {
  const tcp = key => headers?.get(key)?.match(/\bTCP_[A-Z0-9_]+\b/g)?.join(', ') || null;
  const directives = headers?.get('cache-control')?.split(',').map(s => s.trim()).filter(s =>
    /^(?:public|private|no-cache|no-store|no-transform|must-revalidate|proxy-revalidate|immutable|(?:s-maxage|max-age|stale-if-error|stale-while-revalidate)=\d+)$/i.test(s));
  const retry = headers?.get('retry-after');
  const date = Date.parse(retry);
  return {
    age: numericHeader(headers?.get('age')),
    cacheControl: directives?.join(', ') || null,
    retryAfter: numericHeader(retry) !== null || (Number.isFinite(date) && new Date(date).toUTCString() === retry)
      ? retry : null,
    xCache: tcp('x-cache'),
    xCacheRemote: tcp('x-cache-remote'),
  };
}

function requestFailure(error, signal) {
  const code = error.cause?.code ?? error.code;
  if (signal.aborted || error.name === 'TimeoutError') return { reason: 'TimeoutError', retryable: true };
  if (CDN_NETWORK_ERRORS.has(code)) return { reason: code, retryable: true };
  return { reason: 'CDN request failed' };
}

async function readCdnAttempt(url, info) {
  const signal = AbortSignal.timeout(300_000);
  let response;
  try {
    response = await fetch(url, {
      redirect: 'error',
      signal,
      headers: { 'Accept-Encoding': 'identity' },
    });
  } catch (error) {
    return requestFailure(error, signal);
  }
  const length = numericHeader(response.headers.get('content-length'));
  info.status = response.status;
  info.bytes = length;
  info.headers = response.headers;
  if (length > MAX_BUNDLE_BYTES || response.status !== 200 || !response.body) {
    await response.body?.cancel();
    if (length > MAX_BUNDLE_BYTES) return { reason: 'Oversized CDN bundle' };
    if (response.status === 200) return { reason: 'Empty CDN bundle' };
    return { reason: `HTTP ${response.status}`, retryable: isRetryableCdnStatus(response.status, url) };
  }
  const chunks = [];
  info.bytes = 0;
  try {
    for await (const chunk of response.body) {
      info.bytes += chunk.length;
      if (info.bytes > MAX_BUNDLE_BYTES) return { reason: 'Oversized CDN bundle' };
      chunks.push(chunk);
    }
  } catch (error) {
    return requestFailure(error, signal);
  }
  if (length !== null && info.bytes < length) return { reason: 'Incomplete CDN bundle', retryable: true };
  if (!info.bytes || (length !== null && info.bytes !== length)) return { reason: 'Invalid CDN bundle length' };
  return { data: Buffer.concat(chunks, info.bytes) };
}

export class CdnBundleLoader extends BundleLoader {
  // 한 추출에서 모든 파일의 재시도 대기 시간을 합산한다. 전송 시간은 제외한다.
  #remainingRetryMs = MAX_TOTAL_RETRY_MS;
  retryEvents = [];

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
    const download = () => this.#downloadBundle(url, name);
    const bytes = this.cacheDir ? await this.#cachedBundle(name, download) : await download();
    if (index) this.indexSha256 = createHash('sha256').update(bytes).digest('hex');
    return bytes;
  }

  async #downloadBundle(url, file) {
    let last;
    for (let attempt = 1; ; attempt++) {
      const info = { status: null, bytes: null };
      const { data, reason, retryable } = await readCdnAttempt(url, info);
      if (data) {
        if (last) this.retryEvents.push(`CDN retry recovered: ${file} (retries=${attempt - 1}, last=${last})`);
        return data;
      }
      const nextMs = retryable ? CDN_RETRY_DELAYS_MS[attempt - 1] ?? null : null;
      const overBudget = nextMs !== null && nextMs > this.#remainingRetryMs;
      const retryMs = overBudget ? null : nextMs;
      console.warn('CDN ' + JSON.stringify({
        utc: new Date().toISOString(), file, attempt, status: info.status, bytes: info.bytes,
        ...cacheDiagnostics(info.headers), reason, retryMs,
      }));
      if (!retryable) throw new Error(`${reason}: ${file}`);
      if (overBudget) {
        throw new CdnTransportError(`CDN retry wait limit reached: ${file} (${reason})`);
      }
      if (retryMs === null) {
        throw new CdnTransportError(`CDN transport failed after ${attempt} attempts: ${file} (${reason})`);
      }
      this.#remainingRetryMs -= retryMs;
      last = reason;
      await delay(retryMs);
    }
  }

  async #cachedBundle(name, download) {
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
    const bytes = await download();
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
