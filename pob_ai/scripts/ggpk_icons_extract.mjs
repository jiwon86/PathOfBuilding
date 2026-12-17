// Resolve requested DB identities to native inventory or skill artwork. Keep the
// DDS bytes and DAT evidence separate from the distributable WebP pack.
import { createHash } from 'node:crypto';
import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import { parseArgs } from 'node:util';
import { buildGemTableLayout } from './ggpk/gem_schema.mjs';
import {
  buildHeaders, CdnBundleLoader, DiskBundleLoader, GgpkBundleLoader, loadDatRuntime, readDatTable,
} from './ggpk/lib.mjs';

const key = value => (value ?? '').trim().toLowerCase();
const sha256 = value => createHash('sha256').update(value).digest('hex');
const placeholder = file => /(?:^|\/)BlankGem\.dds$/i.test(file);

async function readIconTables(loader, runtime, game) {
  const { dat, schema, schemaModule } = runtime;
  if (schema.version !== schemaModule.SCHEMA_VERSION) throw new Error('Unsupported DAT schema version');
  const second = game === 'poe2';
  const columns = {
    BaseItemTypes: ['Id', 'Name', 'ItemVisualIdentity'],
    ItemVisualIdentity: ['Id', 'DDSFile'],
    UniqueStashLayout: ['WordsKey', 'ItemVisualIdentityKey', 'IsAlternateArt'],
    Words: ['Text'],
    SkillGems: second ? ['BaseItemType', 'GemEffects'] : ['BaseItemTypesKey', 'GemVariants'],
    GemEffects: ['Name', 'SupportName', 'GrantedEffect'],
    GrantedEffects: ['Id', 'IsSupport', 'ActiveSkill'],
    ActiveSkills: ['Id', 'DisplayedName', 'Icon_DDSFile'],
  };
  const tables = {};
  const sources = {};
  for (const [name, requested] of Object.entries(columns)) {
    const validFor = second ? schemaModule.ValidFor.PoE2 : schemaModule.ValidFor.PoE1;
    const definitions = schema.tables.filter(t => t.name === name && (t.validFor & validFor));
    if (definitions.length !== 1) throw new Error('Expected one ' + game + ' schema for ' + name);
    const table = await readDatTable(loader, dat, game, name);
    if (!table?.dat.rowCount) throw new Error('Missing or empty ' + game + ' table: ' + name);
    const layout = second
      ? buildGemTableLayout(name, table.dat, definitions[0], requested, dat.getHeaderLength)
      : buildHeaders(name, table.dat, definitions[0], requested, { getHeaderLength: dat.getHeaderLength, strictColumns: true });
    const rows = Array.from({ length: table.dat.rowCount }, () => ({}));
    for (const [column, header] of layout.headers) {
      const values = dat.readColumn(header, table.dat);
      for (let i = 0; i < rows.length; i++) rows[i][column] = values[i];
    }
    tables[name] = rows;
    sources[table.file] = sha256(await loader.tryGetFileContents(table.file));
  }
  return { tables, sources };
}

function catalogue(t) {
  const inventory = ref => t.ItemVisualIdentity[ref]?.DDSFile || null;
  const bases = t.BaseItemTypes.map(row => ({ id: key(row.Id), name: key(row.Name), file: inventory(row.ItemVisualIdentity) }));
  const effects = t.GrantedEffects.map(row => {
    const active = t.ActiveSkills[row.ActiveSkill];
    return { id: row.Id, support: row.IsSupport, name: key(active?.DisplayedName), file: active?.Icon_DDSFile || null };
  });
  const gems = [];
  for (const gem of t.SkillGems) {
    const base = bases[gem.BaseItemType ?? gem.BaseItemTypesKey];
    if (!base) continue;
    for (const ref of gem.GemEffects ?? gem.GemVariants) {
      const variant = t.GemEffects[ref];
      const effect = effects[variant.GrantedEffect];
      if (!effect) continue;
      gems.push({ base, effect, names: [base.name, key(variant.SupportName), key(variant.Name), effect.name] });
    }
  }
  const uniques = t.UniqueStashLayout.filter(row => !row.IsAlternateArt).map(row =>
    ({ name: key(t.Words[row.WordsKey]?.Text), file: inventory(row.ItemVisualIdentityKey) }));
  return { bases, effects, gems, uniques, activeSkills: t.ActiveSkills };
}

function candidates(target, db) {
  const ids = new Set(target.baseIds.map(key));
  const effects = new Set(target.effectIds.map(key));
  const names = new Set(target.names.map(key));
  if (target.category === 'grantNames') {
    // 이름밖에 없는 장비 문구는 해당 표시명의 스킬 그림만 대조한다.
    const rows = db.activeSkills.filter(row => names.has(key(row.DisplayedName)));
    return [{ via: 'active-skill-name', files: rows.map(row => row.Icon_DDSFile) }];
  }
  if (target.map === 'bases' || target.map === 'runes') {
    const matched = db.bases.filter(row => ids.size ? ids.has(row.id) : names.has(row.name));
    return [{ via: ids.size ? 'base-id' : 'base-name', files: matched.map(row => row.file) }];
  }
  if (target.map === 'uniques') {
    let files = db.uniques.filter(row => names.has(row.name)).map(row => row.file);
    if (new Set(files).size > 1 && target.variant) {
      const variant = key(target.variant).replace(/\s*\(pre [\d.]+\s*\)$/, '');
      files = files.filter(file => {
        const stem = path.posix.basename(file || '', '.dds');
        const tokens = stem.replace(/([a-z])([A-Z])/g, '$1 $2').split(/[ _-]+/);
        return key(tokens.at(-1)) === variant;
      });
    }
    return [{ via: 'unique-stash-visual', files }];
  }
  const typed = db.gems.filter(row => row.effect.support === target.support);
  const byId = typed.filter(row => ids.has(row.base.id) && (!effects.size || effects.has(key(row.effect.id))));
  const byEffect = typed.filter(row => effects.has(key(row.effect.id)));
  const selected = byId.length ? byId : (effects.size || ids.size) ? byEffect : typed.filter(row => row.names.some(name => names.has(name)));
  const nativeEffects = db.effects.filter(row => effects.has(key(row.id)));
  const skill = { via: 'granted-effect-active-skill', files: (nativeEffects.length ? nativeEffects : selected.map(r => r.effect)).map(row => row.file) };
  const gem = { via: 'skill-gem-inventory', files: selected.map(row => row.base.file) };
  // 일반 젬으로도 부여되는 효과는 같은 효과 ID의 실제 젬 그림까지만 허용한다.
  if (target.category === 'effects') return [skill, gem];
  // 물리 젬이 없는 부여 스킬은 연결된 효과의 아이콘만 허용한다.
  if (target.map === 'skills' && effects.size && !ids.size) return [skill];
  // A retained physical base can outlive its SkillGems -> GrantedEffect link.
  if (target.map === 'skills') return [skill, gem];
  const physicalBases = db.bases.filter(row => ids.has(row.id));
  const named = physicalBases.filter(row => names.has(row.name));
  const current = named.length ? named : physicalBases;
  const physicalBase = {
    via: named.length ? 'gem-base-id' : 'retained-gem-base-id',
    files: current.map(row => row.file),
    bases: current.map(row => ({ id: row.id, name: row.name })),
  };
  return [gem, physicalBase, skill];
}

function* artworkRequests(targets) {
  for (const target of targets) {
    yield target;
    for (const variant of target.variants || []) {
      const label = target.key + ' (' + key(variant) + ')';
      yield { ...target, key: label, label, variant, variantOnly: true };
    }
  }
}

async function extract(loader, db, targets, directory) {
  const records = [];
  const assets = new Map();
  async function load(file) {
    if (assets.has(file)) return assets.get(file);
    const bytes = await loader.tryGetFileContents(file);
    const digest = bytes?.length ? sha256(bytes) : null;
    if (digest) await fs.writeFile(path.join(directory, digest + '.dds'), bytes);
    assets.set(file, digest);
    return digest;
  }
  for (const target of artworkRequests(targets)) {
    const record = { map: target.map, category: target.category, id: target.id, key: target.key, label: target.label,
      historical: target.historical, primary: target.ordinal === 0 || target.default === true };
    if (target.variantOnly) record.variantOnly = true;
    if (target.runtimeEffectId) record.runtimeEffectId = target.runtimeEffectId;
    if (target.lookupAliases) record.lookupAliases = target.lookupAliases;
    const observed = new Set();
    const options = candidates(target, db);
    if (target.referenceFile && !target.variantOnly) {
      // An earlier published row can still name real art in this client even after its DAT row
      // was retired. Read the DDS from the archive and retain the source method in the manifest.
      options.push({ via: 'published-path-in-client', files: [target.referenceFile] });
    }
    for (const choice of options) {
      const files = [...new Set(choice.files.filter(Boolean))].sort();
      for (const file of files) observed.add(file);
      const found = [];
      for (const file of files.filter(f => !placeholder(f))) {
        if (!/^Art\/(?:[A-Za-z0-9_.' -]+\/)+[A-Za-z0-9_.' -]+\.dds$/i.test(file)
            || file.split('/').some(part => /^[ .]|[ .]$/.test(part))) {
          throw new Error('Invalid client art path for ' + target.key + ': ' + file);
        }
        const digest = await load(file);
        if (digest) found.push({ file, digest });
      }
      if (!found.length) continue;
      if (new Set(found.map(x => x.digest)).size > 1) {
        record.reason = 'multiple distinct native icons for the same DB name';
      } else {
        Object.assign(record, found[0], { via: choice.via });
        if (choice.via === 'retained-gem-base-id') record.nativeBases = choice.bases;
      }
      break;
    }
    if (!record.file) {
      record.observed = [...observed].sort();
      record.reason ??= observed.size ? 'referenced artwork is blank or absent from client' : 'no matching native art reference';
    }
    records.push(record);
  }
  return records;
}

async function main() {
  const { values } = parseArgs({ options: {
    archive: { type: 'string' }, schema: { type: 'string' }, 'runtime-dir': { type: 'string' },
    targets: { type: 'string' }, 'out-dir': { type: 'string' }, help: { type: 'boolean', short: 'h' },
  } });
  if (values.help) {
    console.log('ggpk_icons_extract.mjs --archive <Content.ggpk|Bundles2> --schema <json> --runtime-dir <dir> --targets <json> --out-dir <staging>');
    return;
  }
  for (const arg of ['archive', 'schema', 'runtime-dir', 'targets', 'out-dir']) {
    if (!values[arg]) throw new Error('Required option: --' + arg);
  }
  const inputs = JSON.parse(await fs.readFile(values.targets, 'utf8'));
  if (inputs.schemaVersion !== 1 || !['poe1', 'poe2'].includes(inputs.game) || !Array.isArray(inputs.targets)) {
    throw new Error('Expected a PoE DB icon target list');
  }
  const runtime = await loadDatRuntime(values['runtime-dir'], values.schema);
  let source;
  if (values.archive.startsWith('https://')) {
    // HTTPS 경로는 CDN 번들 로더로 열고 로컬 GGPK/Bundles2 경로는 기존 방식을 유지한다.
    source = await CdnBundleLoader.open(values.archive, path.join(values['runtime-dir'], 'cdn-i18n'));
  } else {
    const archive = await fs.realpath(values.archive);
    const stat = await fs.stat(archive);
    source = stat.isDirectory() || path.basename(archive).toLowerCase() === '_.index.bin'
      ? await DiskBundleLoader.open(archive) : await GgpkBundleLoader.open(archive);
  }
  try {
    const loader = await runtime.bundles.FileLoader.create(source);
    const { tables, sources } = await readIconTables(loader, runtime, inputs.game);
    const out = values['out-dir'];
    await fs.mkdir(out, { recursive: true });
    const records = await extract(loader, catalogue(tables), inputs.targets, out);
    await fs.writeFile(path.join(out, 'extraction.json'), JSON.stringify({ game: inputs.game, sources, records }));
  } finally {
    await source.close();
  }
}

await main().catch(error => { console.error(error.message); process.exitCode = 1; });
