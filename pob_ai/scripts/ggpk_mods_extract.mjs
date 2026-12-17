// Extract the raw client catalogue. PoB data is read only by the separate comparison.
import { createHash } from 'node:crypto';
import * as fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import {
  buildHeaders, CdnBundleLoader, decodeCsd, DiskBundleLoader, GgpkBundleLoader, loadDatRuntime,
  parseCsdBlocks, readDatTable,
} from './ggpk/lib.mjs';

const ITEM_TYPES = new Set([
  'Body Armour', 'Helmet', 'Gloves', 'Boots', 'Shield', 'Focus', 'Quiver', 'Ring', 'Amulet', 'Belt',
  'Bow', 'Crossbow', 'Wand', 'Staff', 'Quarterstaff', 'Sceptre', 'Spear', 'Flail', 'Talisman',
  'Dagger', 'Claw', 'One Hand Axe', 'One Hand Mace', 'One Hand Sword', 'Two Hand Axe',
  'Two Hand Mace', 'Two Hand Sword', 'Trap Tool', 'Jewel', 'Flask', 'Charm',
]);
const CLASS_TYPES = {
  TowerShield: 'Shield', Targe: 'Shield', CrestShield: 'Shield', Buckler: 'Shield',
  Warstaff: 'Quarterstaff', TrapTool: 'Trap Tool', LifeFlask: 'Flask', ManaFlask: 'Flask', UtilityFlask: 'Charm',
};
const ITEM_DOMAIN = 1, FLASK_CHARM_DOMAIN = 2, JEWEL_DOMAIN = 11, DESECRATED_DOMAIN = 28;
const COIN_DOMAIN = 40;
const OVERLAY_BASE_DOMAINS = new Set([ITEM_DOMAIN, FLASK_CHARM_DOMAIN, JEWEL_DOMAIN]);
const BASE_DOMAINS = new Set([...OVERLAY_BASE_DOMAINS, COIN_DOMAIN]);
const STAT_SLOTS = Array.from({ length: 8 }, (_, i) => 'Stat' + (i + 1));
const CSD = 'Data/StatDescriptions/stat_descriptions.csd';
const TABLES = {
  BaseItemTypes: ['Id', 'Name', 'ItemClass', 'InheritsFrom', 'DropLevel', 'Tags', 'Implicit_Mods', 'ModDomain', 'Unmodifiable'],
  ItemClasses: ['Id'], Tags: ['Id'], Stats: ['Id'], ModFamily: ['Id'], ModType: ['Name'],
  Mods: ['Id', 'Name', 'Domain', 'GenerationType', 'Level', 'ModType', 'Families', 'Tags',
    'ImplicitTags', 'SpawnWeight_Tags', 'SpawnWeight_Values', 'GenerationWeight_Tags',
    'GenerationWeight_Values', ...STAT_SLOTS.flatMap(name => [name, name + 'Value'])],
  WeaponTypes: ['BaseItemType', 'DamageMin', 'DamageMax', 'CritChance', 'Speed', 'RangeMax'],
  ArmourTypes: ['BaseItemType', 'Armour', 'Evasion', 'EnergyShield', 'Ward', 'IncreasedMovementSpeed'],
  AttributeRequirements: ['BaseItemType', 'ReqStr', 'ReqDex', 'ReqInt'],
};
const digest = bytes => createHash('sha256').update(bytes).digest('hex');

async function readTable(loader, runtime, name, columns, language = '') {
  const { dat, schema, schemaModule } = runtime;
  const definitions = schema.tables.filter(t => t.name === name && (t.validFor & schemaModule.ValidFor.PoE2));
  if (definitions.length !== 1) throw new Error('Expected one PoE 2 DAT schema for ' + name);
  const table = await readDatTable(loader, dat, 'poe2', name, language);
  if (!table?.dat.rowCount) throw new Error('Missing or empty table: ' + language + '/' + name);
  const { headers, schemaLength } = buildHeaders(name, table.dat, definitions[0], columns,
    { getHeaderLength: dat.getHeaderLength, strictColumns: true });
  const rows = Array.from({ length: table.dat.rowCount }, () => ({}));
  for (const [key, header] of headers) {
    const values = dat.readColumn(header, table.dat);
    for (let i = 0; i < rows.length; i++) rows[i][key] = values[i];
  }
  const bytes = await loader.tryGetFileContents(table.file);
  return { rows, source: { path: table.file, rows: rows.length, rowLength: table.dat.rowLength,
    schemaLength, sha256: digest(bytes) } };
}

function lookup(rows, index, field = 'Id') {
  const value = rows[index]?.[field];
  if (value == null) throw new Error('Unresolved ' + field + ' reference at DAT row ' + index);
  return value;
}

function orderedWeights(tags, indices, weights, id) {
  if (indices.length !== weights.length) throw new Error(id + ': different tag and weight counts');
  return indices.map((index, i) => ({ tag: lookup(tags, index), weight: weights[i] }));
}

// Template operations are ordered. A child may remove or restore a parent tag.
export async function inheritedTags(name, read, cache = new Map(), ancestors = new Set()) {
  if (name === 'nothing') cache.set(name, []);
  if (cache.has(name)) return cache.get(name);
  if (ancestors.has(name)) throw new Error('Cyclic item template: ' + name);
  const bytes = await read(name + '.it');
  if (!bytes) throw new Error('Missing item template: ' + name);
  const tags = new Set();
  for (const line of decodeCsd(bytes).split(/\r?\n/)) {
    const match = /^\s*(extends\s+|(?:remove_tag|tag)\s*=\s*)"([^"]+)"/.exec(line);
    if (!match) continue;
    if (match[1].startsWith('extends')) {
      for (const tag of await inheritedTags(match[2], read, cache, new Set([...ancestors, name]))) tags.add(tag);
    } else if (match[1].startsWith('remove_tag')) {
      tags.delete(match[2]);
    } else {
      tags.add(match[2]);
    }
  }
  const result = [...tags];
  cache.set(name, result);
  return result;
}

function craftingFamily(row, classes, domains) {
  if (row.Unmodifiable || !domains.has(row.ModDomain)) return null;
  const itemClass = lookup(classes, row.ItemClass);
  // 동전은 장비와 같은 default 태그를 쓰지만 전용 도메인에서만 옵션을 뽑는다.
  if (row.ModDomain === COIN_DOMAIN) return "Prospero's Coin";
  const family = CLASS_TYPES[itemClass] ?? itemClass;
  return ITEM_TYPES.has(family) ? family : null;
}

function collectBases(tables, templates, koNames, domains) {
  const weapons = new Map(tables.WeaponTypes.map(row => [row.BaseItemType, row]));
  const armours = new Map(tables.ArmourTypes.map(row => [row.BaseItemType, row]));
  const attributes = new Map(tables.AttributeRequirements.map(row => [row.BaseItemType, row]));
  const result = [];
  for (const [index, row] of tables.BaseItemTypes.entries()) {
    let family = craftingFamily(row, tables.ItemClasses, domains);
    if (!family) continue;
    const tags = new Set([...templates.get(row.InheritsFrom), ...row.Tags.map(i => lookup(tables.Tags, i))]);
    for (const i of row.Implicit_Mods) {
      for (const tag of lookup(tables.Mods, i, 'Tags')) tags.add(lookup(tables.Tags, tag));
    }
    if (family === 'Staff' && tags.has('warstaff')) family = 'Quarterstaff';
    if (family === 'Jewel' && (tags.has('radius_jewel') || tags.has('abyss_jewel') ||
      ['strjewel', 'dexjewel', 'intjewel'].filter(tag => tags.has(tag)).length !== 1)) continue;
    const component = armours.get(index) ?? weapons.get(index);
    const { BaseItemType, ...baseStats } = component ?? {};
    const req = attributes.get(index);
    const usesDropLevel = family === 'Flask' || family === 'Charm' ? row.DropLevel > 2 : (component || req) && row.DropLevel > 4;
    const level = Math.max(usesDropLevel ? row.DropLevel : 1,
      ...row.Implicit_Mods.map(i => Math.floor(lookup(tables.Mods, i, 'Level') * 0.8)));
    result.push({ id: row.Id, name: row.Name, nameKo: koNames.get(row.Id) || null, family, domain: row.ModDomain,
      dataRow: index, dropLevel: row.DropLevel, inheritsFrom: row.InheritsFrom, tags: [...tags].sort(),
      requirements: { level, str: req?.ReqStr ?? 0, dex: req?.ReqDex ?? 0, int: req?.ReqInt ?? 0 },
      implicitModIds: row.Implicit_Mods.map(i => lookup(tables.Mods, i)), baseStats: component ? baseStats : null });
  }
  return result;
}

function affix(row, index, tables, koNames) {
  const stats = [];
  for (const slot of STAT_SLOTS) {
    if (row[slot] == null) continue;
    const [min, max] = row[slot + 'Value'];
    stats.push({ id: lookup(tables.Stats, row[slot]), min, max });
  }
  return { id: row.Id, dataRow: index, domain: row.Domain, type: row.GenerationType === 1 ? 'Prefix' : 'Suffix',
    name: row.Name, nameKo: koNames.get(row.Id) || null, minItemLevel: row.Level,
    group: lookup(tables.ModType, row.ModType, 'Name'), families: row.Families.map(i => lookup(tables.ModFamily, i)),
    tags: row.Tags.map(i => lookup(tables.Tags, i)), implicitTags: row.ImplicitTags.map(i => lookup(tables.Tags, i)),
    spawnWeights: orderedWeights(tables.Tags, row.SpawnWeight_Tags, row.SpawnWeight_Values, row.Id),
    generationWeights: orderedWeights(tables.Tags, row.GenerationWeight_Tags, row.GenerationWeight_Values, row.Id),
    stats };
}

// Rank eligible natural affixes on this tag set. Equal ilvl shares a rank.
// This is derived from the levels; Mods.datc64 has no named display-tier column.
export function makePool(mods, tags) {
  const series = new Map();
  const entries = [];
  for (const mod of mods) {
    const spawnWeight = mod.spawnWeights.find(entry => tags.has(entry.tag))?.weight ?? 0;
    const multiplier = mod.generationWeights.find(entry => tags.has(entry.tag))?.weight ?? 100;
    const weight = spawnWeight * multiplier / 100;
    if (weight <= 0) continue;
    const key = JSON.stringify([mod.type, mod.group, mod.stats.map(stat => stat.id)]);
    if (!series.has(key)) series.set(key, []);
    const entry = { modId: mod.id, spawnWeight, weight, tier: null };
    series.get(key).push([mod.minItemLevel, entry]);
    entries.push(entry);
  }
  for (const members of series.values()) {
    const levels = [...new Set(members.map(([level]) => level))].sort((a, b) => b - a);
    for (const [level, entry] of members) entry.tier = 1 + levels.indexOf(level);
  }
  return entries;
}

export function linkDescriptions(bytes, mods) {
  const byStat = new Map();
  for (const mod of mods) {
    mod.descriptionIds = [];
    for (const id of new Set(mod.stats.map(stat => stat.id))) {
      if (!byStat.has(id)) byStat.set(id, []);
      byStat.get(id).push(mod);
    }
  }
  const descriptions = [];
  for (const block of parseCsdBlocks(bytes)) {
    const matches = new Set(block.statIds.flatMap(id => byStat.get(id) ?? []));
    if (!matches.size) continue;
    const index = descriptions.length;
    descriptions.push({ statIds: block.statIds, en: block.english, ko: block.translations.get('Korean') ?? [] });
    for (const mod of matches) mod.descriptionIds.push(index);
  }
  return descriptions;
}

export function buildPilot(tables, templates, ko, csd, domains = BASE_DOMAINS) {
  const bases = collectBases(tables, templates, ko.BaseItemTypes, domains);
  const catalogue = [];
  for (const [index, row] of tables.Mods.entries()) {
    if ((domains.has(row.Domain) || row.Domain === DESECRATED_DOMAIN) &&
      (row.GenerationType === 1 || row.GenerationType === 2)) {
      catalogue.push(affix(row, index, tables, ko.Mods));
    }
  }
  const pools = [];
  const catalogueByDomain = new Map();
  const byTags = new Map();
  const eligible = new Set();
  for (const base of bases) {
    const key = JSON.stringify([base.domain, base.tags]);
    if (!byTags.has(key)) {
      const mayDesecrate = base.domain === ITEM_DOMAIN || base.domain === JEWEL_DOMAIN;
      if (!catalogueByDomain.has(base.domain)) catalogueByDomain.set(base.domain,
        catalogue.filter(mod => mod.domain === base.domain || (mayDesecrate && mod.domain === DESECRATED_DOMAIN)));
      const rolls = makePool(catalogueByDomain.get(base.domain), new Set(base.tags));
      byTags.set(key, pools.length);
      pools.push({ domain: base.domain, tags: base.tags, rolls });
      for (const roll of rolls) eligible.add(roll.modId);
    }
    base.affixPool = byTags.get(key);
  }
  const mods = catalogue.filter(mod => eligible.has(mod.id));
  if (!mods.length) throw new Error('No eligible item affixes in the client tables');
  const statDescriptions = linkDescriptions(csd, mods);
  return { families: [...new Set(bases.map(b => b.family))].sort(), bases, mods, pools, statDescriptions };
}

async function main() {
  const { values } = parseArgs({ options: { archive: { type: 'string' }, 'runtime-dir': { type: 'string' },
    schema: { type: 'string' }, out: { type: 'string' }, 'pob-024-overlay': { type: 'boolean' } } });
  // 0.24 기준 오버레이 재생성 시 최초 릴리스와 같은 템플릿과 지문을 사용한다.
  const domains = values['pob-024-overlay'] ? OVERLAY_BASE_DOMAINS : BASE_DOMAINS;
  const runtime = await loadDatRuntime(values['runtime-dir'], values.schema);
  if (runtime.schema.version !== runtime.schemaModule.SCHEMA_VERSION) throw new Error('Unsupported DAT schema version');
  const isCdn = values.archive.startsWith('https://');
  let stat = null;
  let disk = false;
  let source;
  if (isCdn) {
    // HTTPS 경로는 CDN 번들 로더로 열고 로컬 GGPK/Bundles2 경로는 기존 방식을 유지한다.
    source = await CdnBundleLoader.open(values.archive, path.join(values['runtime-dir'], 'cdn-i18n'));
  } else {
    stat = await fs.stat(values.archive);
    disk = stat.isDirectory() || path.basename(values.archive).toLowerCase() === '_.index.bin';
    source = await (disk ? DiskBundleLoader : GgpkBundleLoader).open(values.archive);
  }
  try {
    const loader = await runtime.bundles.FileLoader.create(source);
    const tables = {}, sources = [], ko = {};
    for (const [name, columns] of Object.entries(TABLES)) {
      const data = await readTable(loader, runtime, name, columns);
      tables[name] = data.rows;
      sources.push(data.source);
    }
    for (const name of ['BaseItemTypes', 'Mods']) {
      const data = await readTable(loader, runtime, name, ['Id', 'Name'], 'Korean');
      ko[name] = new Map(data.rows.map(row => [row.Id, row.Name]));
      sources.push(data.source);
    }
    const templates = new Map();
    const readTemplate = async file => {
      const bytes = await loader.tryGetFileContents(file);
      if (bytes) sources.push({ path: file, sha256: digest(bytes) });
      return bytes;
    };
    for (const row of tables.BaseItemTypes) {
      if (craftingFamily(row, tables.ItemClasses, domains)) {
        await inheritedTags(row.InheritsFrom, readTemplate, templates);
      }
    }
    const csd = await loader.tryGetFileContents(CSD);
    if (!csd) throw new Error('Missing ' + CSD);
    sources.push({ path: CSD, sha256: digest(csd) });
    const pack = { schemaVersion: 1, game: 'poe2',
      provenance: { copyright: 'Grinding Gear Games', archive: isCdn
        ? { format: 'cdn', cdnUrl: source.cdnUrl, cdnVersion: source.cdnVersion,
            indexSha256: source.indexSha256 ?? null }
        : { format: disk ? 'bundles2' : 'ggpk',
            size: stat.isFile() ? stat.size : null, lastModifiedUtc: stat.mtime.toISOString() },
        datSchemaVersion: runtime.schema.version, schemaSha256: digest(await fs.readFile(values.schema)), sources },
      scope: { bases: domains.has(COIN_DOMAIN)
          ? "Modifiable bases in crafting domains 1, 2, 11 and 40: equipment, regular single-colour jewels, flasks, charms and Prospero's Coins in BaseItemTypes. Static definitions do not establish availability in play."
          : 'Modifiable bases in crafting domains 1, 2 and 11: equipment, regular single-colour jewels, flasks and charms in BaseItemTypes. Static definitions do not establish availability in play.',
        mods: domains.has(COIN_DOMAIN)
          ? 'Positive first-match eligibility on a compatible base. Domains 1, 2, 11, 28 and 40 cover equipment, flasks/charms, jewels, desecrated and coin affixes. Item-level filtering is separate.'
          : 'Positive first-match eligibility on a compatible base. Domains 1, 2, 11 and 28 cover equipment, flasks/charms, jewels and desecrated affixes. Item-level filtering is separate.',
        tier: 'Derived per base tag set, affix type, ModType and ordered stat IDs; rank 1 is the highest distinct minimum item level.',
        weights: 'spawnWeight is the first matching integer in Mods.SpawnWeight_Values; weight includes the first matching generation multiplier / 100. Client eligibility does not provide server-side roll probabilities.',
        descriptions: 'Original English and Korean CSD variants including value predicates and transforms; referenced by descriptionIds.',
        baseRequirements: 'Attributes from AttributeRequirements. Comparable level uses drop level above 2 for flasks/charms or above 4 for bases with weapon/armour/attribute data, and floor(0.8 x implicit mod level), minimum 1.' },
      ...buildPilot(tables, templates, ko, csd, domains) };
    await fs.writeFile(values.out, JSON.stringify(pack));
  } finally {
    await source.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  main().catch(error => { console.error(error.message); process.exitCode = 1; });
}
