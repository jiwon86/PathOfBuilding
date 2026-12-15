// Python supplies the registry and the requested ClientStrings IDs over stdin.
import { readFileSync } from 'node:fs';
import { buildHeaders, CdnBundleLoader, loadDatRuntime, readDatTable } from './lib.mjs';

const { runtimeDir, schemaPath, cdnUrl, cacheDir, game, folders, ids } =
  JSON.parse(readFileSync(0, 'utf8'));
const { bundles, dat, schemaModule, schema } = await loadDatRuntime(runtimeDir, schemaPath);
const { SCHEMA_VERSION, ValidFor } = schemaModule;
if (schema.version !== SCHEMA_VERSION) {
  throw new Error(`SCHEMA_VERSION_MISMATCH:${schema.version}:${SCHEMA_VERSION}`);
}

const table = 'ClientStrings';
const validFor = game === 'poe2' ? ValidFor.PoE2 : ValidFor.PoE1;
const definition = schema.tables.find(t => t.name === table && (t.validFor & validFor));
if (!definition) throw new Error(`No ${game} schema for ${table}`);

const wanted = new Set(ids);
const cdn = await CdnBundleLoader.open(cdnUrl, cacheDir);
try {
  if (cdn.game !== game) throw new Error('Game and CDN mismatch');
  const loader = await bundles.FileLoader.create(cdn);
  const tables = {};
  for (const [code, folder] of Object.entries(folders)) {
    const found = await readDatTable(loader, dat, game, table, folder);
    if (!found) throw new Error(`Missing ${table} for ${game}/${code}`);
    const { headers } = buildHeaders(table, found.dat, definition, ['Id', 'Text'], {
      getHeaderLength: dat.getHeaderLength, strictColumns: true,
    });
    const keys = dat.readColumn(headers.get('Id'), found.dat);
    const texts = dat.readColumn(headers.get('Text'), found.dat);
    const rows = [];
    for (let i = 0; i < keys.length; i++) {
      if (wanted.has(keys[i])) rows.push([keys[i], texts[i]]);
    }
    tables[code] = { file: found.file, rows };
  }
  process.stdout.write(JSON.stringify({ indexSha256: cdn.indexSha256, tables }));
} finally {
  await cdn.close();
}
