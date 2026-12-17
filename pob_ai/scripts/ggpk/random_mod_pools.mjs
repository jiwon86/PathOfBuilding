// Python(extract_db_random_mod_pools.py)이 stdin으로 넘긴 표·열·스탯 설명만 읽어 그대로 돌려준다.
// 외래 키는 행 번호로 두고 해석은 Python이 한다. 언어 폴더에 표가 없으면 null로 알린다.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import {
  buildHeaders, CdnBundleLoader, DiskBundleLoader, GgpkBundleLoader, loadDatRuntime, parseCsdBlocks,
  readDatTable,
} from './lib.mjs';

const { runtimeDir, schemaPath, game, archive, tables = [], csd = null } =
  JSON.parse(readFileSync(0, 'utf8'));
const { bundles, dat, schemaModule, schema } = await loadDatRuntime(runtimeDir, schemaPath);
const { SCHEMA_VERSION, ValidFor } = schemaModule;
if (schema.version !== SCHEMA_VERSION) {
  throw new Error(`SCHEMA_VERSION_MISMATCH:${schema.version}:${SCHEMA_VERSION}`);
}
const validFor = game === 'poe2' ? ValidFor.PoE2 : ValidFor.PoE1;
const digest = bytes => createHash('sha256').update(bytes).digest('hex');

// HTTPS 주소면 CDN 번들 로더를 쓰고, 로컬 경로는 기존 GGPK/Bundles2 로더를 유지한다.
const raw = archive.startsWith('https://')
  ? await CdnBundleLoader.open(archive, path.join(runtimeDir, 'cdn-i18n'))
  : archive.toLowerCase().endsWith('.ggpk')
    ? await GgpkBundleLoader.open(archive)
    : await DiskBundleLoader.open(archive);

try {
  const loader = await bundles.FileLoader.create(raw);

  async function readTable({ name, columns }, folder) {
    const definitions = schema.tables.filter(t => t.name === name && (t.validFor & validFor));
    if (definitions.length !== 1) throw new Error(`Expected one ${game} DAT schema for ${name}`);
    const found = await readDatTable(loader, dat, game, name, folder);
    if (!found) return null;
    const { headers } = buildHeaders(name, found.dat, definitions[0], columns, {
      getHeaderLength: dat.getHeaderLength, strictColumns: true, allowTrailingColumns: true,
    });
    const values = columns.map(column => dat.readColumn(headers.get(column), found.dat));
    const rows = Array.from({ length: found.dat.rowCount }, (_, i) =>
      Object.fromEntries(columns.map((column, c) => [column, values[c][i]])));
    return { file: found.file, sha256: digest(await loader.tryGetFileContents(found.file)), rows };
  }

  const out = { tables: {}, csd: [] };
  for (const spec of tables) {
    out.tables[spec.name] = {};
    for (const folder of spec.folders) out.tables[spec.name][folder] = await readTable(spec, folder);
  }
  if (csd) {
    const wanted = new Set(csd.stats);
    for (const file of csd.files) {
      const bytes = await loader.tryGetFileContents(file);
      if (!bytes) throw new Error(`Missing stat description file ${file}`);
      const blocks = [];
      for (const block of parseCsdBlocks(bytes)) {
        if (!block.statIds.some(id => wanted.has(id))) continue;
        const langs = { English: block.english };
        for (const language of csd.languages) langs[language] = block.translations.get(language) ?? null;
        blocks.push({ statIds: block.statIds, langs });
      }
      out.csd.push({ file, sha256: digest(bytes), blocks });
    }
  }
  process.stdout.write(JSON.stringify(out));
} finally {
  await raw.close();
}
