// Read-only PoE 2 gem extraction from a standalone GGPK or Steam Bundles2.
// Table relationships and units are kept alongside any PoB-comparable fields.
import * as fs from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { gunzipSync } from 'node:zlib';

const OPTIONS = {
  archive: { type: 'string' },
  schema: { type: 'string' },
  'runtime-dir': { type: 'string' },
  out: { type: 'string' },
  'history-diff': { type: 'string' },
  help: { type: 'boolean', short: 'h' },
};

const TABLES = {
  SkillGems: ['BaseItemType', 'GemEffects', 'MinLevelReq', 'ItemExperienceType',
    'StrengthRequirementPercent', 'DexterityRequirementPercent', 'IntelligenceRequirementPercent',
    'BaseSkillGem', 'GemType', 'GemColour', 'Tier', 'CraftingLevel', 'CraftingTypes'],
  BaseItemTypes: ['Id', 'Name', 'ItemClass'],
  ItemClasses: ['Id'],
  GemEffects: ['Id', 'Name', 'SupportName', 'GrantedEffect', 'AdditionalGrantedEffects',
    'GrantedEffectDisplayOrder', 'GemTags'],
  GrantedEffects: ['Id', 'IsSupport', 'ActiveSkill', 'CastTime', 'StatSet', 'AdditionalStatSets', 'CostTypes'],
  GrantedEffectsPerLevel: ['GrantedEffect', 'Level', 'CostMultiplier', 'StoredUses', 'Cooldown',
    'AttackSpeedMultiplier', 'AttackTime', 'Reservation', 'CostAmounts', 'ActorLevel', 'ReservationMultiplier'],
  GrantedEffectStatSets: ['Id', 'Label', 'ImplicitStats', 'ConstantStats', 'ConstantStatsValues',
    'BaseEffectiveness', 'IncrementalEffectiveness', 'DamageIncrementalEffectiveness', 'UseSetAttackMulti'],
  GrantedEffectStatSetsPerLevel: ['StatSet', 'GemLevel', 'SpellCritChance', 'AttackCritChance',
    'BaseResolvedValues', 'AdditionalStatsValues', 'GrantedEffects', 'AdditionalFlags', 'FloatStats',
    'InterpolationBases', 'AdditionalStats', 'StatInterpolations', 'FloatStatsValues', 'ActorLevel', 'BaseMultiplier'],
  GrantedEffectLabels: ['Id'],
  EffectivenessCostConstants: ['Id'],
  GrantedEffectQualityStats: ['GrantedEffect', 'Stats', 'StatsValuesPermille', 'ApplyToStatSets',
    'AltStats', 'AltStatValuesPermille', 'AltApplyToStatSets'],
  ActiveSkills: ['Id', 'DisplayedName', 'ActiveSkillTypes', 'IsGem', 'HideOnWebsite', 'StatDescription'],
  ActiveSkillType: ['Id'],
  SupportGems: ['SkillGem', 'Family', 'IsLineage'],
  SupportGemFamily: ['Id'],
  Stats: ['Id'],
  GemTags: ['Id'],
  SkillGemSupports: ['SkillGem', 'Supports'],
  CostTypes: ['Id', 'Stat', 'FormatText', 'Divisor', 'PerMinute'],
  SkillCraftingData: ['Id'],
  ItemExperienceTypes: ['Id'],
  ItemExperiencePerLevel: ['ItemExperienceType', 'ItemCurrentLevel', 'Level'],
};

// Observed trailing fields in the target client with dat-schema v7. An unexpected
// row width can mean a changed offset rather than a new trailing field.
const OBSERVED_LAYOUTS = {
  ActiveSkills: [338, 348],
  BaseItemTypes: [360, 365],
  GrantedEffectsPerLevel: [116, 120],
  GrantedEffectStatSets: [101, 125],
};

async function readExact(file, position, length) {
  const bytes = Buffer.allocUnsafe(length);
  for (let offset = 0; offset < length;) {
    const { bytesRead } = await file.read(bytes, offset, length - offset, position + offset);
    if (!bytesRead) throw new Error('Truncated GGPK record at byte ' + (position + offset));
    offset += bytesRead;
  }
  return bytes;
}

class GgpkBundles {
  constructor(file, size) {
    this.file = file;
    this.size = size;
    this.entries = new Map();
  }

  async read(position, length) {
    if (!Number.isSafeInteger(position) || !Number.isSafeInteger(length)
        || position < 0 || length < 0 || position + length > this.size) {
      throw new Error('GGPK record is outside the archive');
    }
    return readExact(this.file, position, length);
  }

  async header(position) {
    const bytes = await this.read(position, 8);
    const length = bytes.readUInt32LE(0);
    if (length < 8 || position + length > this.size) throw new Error('Invalid GGPK record length');
    return { length, tag: bytes.toString('ascii', 4, 8) };
  }

  async directory(position) {
    const { length, tag } = await this.header(position);
    if (tag !== 'PDIR') throw new Error('Expected GGPK directory at byte ' + position);
    const body = await this.read(position + 8, length - 8);
    const count = body.readUInt32LE(4);
    const start = 40 + body.readUInt32LE(0) * 2;
    if (start + count * 12 !== body.length) throw new Error('Invalid GGPK directory size');

    const result = [];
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
      const dataOffset = child + nameOffset + nameLength;
      result.push({ name, tag: record.tag, child, dataOffset, dataLength: record.length - nameOffset - nameLength });
    }
    return result;
  }

  async index() {
    const meta = await this.read(0, 12);
    const length = meta.readUInt32LE(0);
    if (meta.toString('ascii', 4, 8) !== 'GGPK' || length < 20 || (length - 12) % 8) {
      throw new Error('Expected GGPK archive header');
    }
    const offsets = await this.read(12, length - 12);
    let bundleDir;
    for (let i = 0; i < offsets.length; i += 8) {
      const root = Number(offsets.readBigUInt64LE(i));
      if ((await this.header(root)).tag !== 'PDIR') continue;
      bundleDir = (await this.directory(root)).find(e => e.tag === 'PDIR' && e.name === 'Bundles2');
      if (bundleDir) break;
    }
    if (!bundleDir) throw new Error('Bundles2 is absent from the GGPK root');

    const stack = [{ position: bundleDir.child, prefix: '' }];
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

  async fetchFile(name) {
    const entry = this.entries.get(name.toLowerCase());
    if (!entry) throw new Error('Bundle missing from GGPK: ' + name);
    return this.read(entry.dataOffset, entry.dataLength);
  }
}

function datHeader(column, offset) {
  const integers = /^(?:[ui](?:8|16|32|64)|enumrow)$/.test(column.type);
  const decimals = column.type === 'f32' || column.type === 'f64';
  return {
    name: column.name ?? '',
    offset,
    type: {
      array: column.array,
      interval: column.interval,
      integer: integers ? {
        unsigned: column.type.startsWith('u'),
        size: column.type === 'enumrow' ? 4 : Number(column.type.slice(1)) / 8,
      } : undefined,
      decimal: decimals ? { size: Number(column.type.slice(1)) / 8 } : undefined,
      string: column.type === 'string' ? {} : undefined,
      boolean: column.type === 'bool' ? {} : undefined,
      key: column.type === 'row' || column.type === 'foreignrow'
        ? { foreign: column.type === 'foreignrow' } : undefined,
    },
  };
}

function rowHeaders(name, dat, definition, wanted, getHeaderLength) {
  const select = new Set(wanted);
  const headers = new Map();
  let offset = 0;
  for (const column of definition.columns) {
    const header = datHeader(column, offset);
    const size = getHeaderLength(header, dat);
    if (!Number.isSafeInteger(size) || size <= 0) throw new Error('Invalid schema field in ' + name);
    if (select.has(header.name)) {
      if (headers.has(header.name)) throw new Error(name + ' has conflicting definitions for ' + header.name);
      headers.set(header.name, header);
    }
    offset += size;
  }
  const missing = wanted.filter(column => !headers.has(column));
  if (missing.length) throw new Error(name + ' schema is missing ' + missing.join(', '));
  const observed = OBSERVED_LAYOUTS[name];
  if (dat.rowLength !== offset && !(observed?.[0] === offset && observed[1] === dat.rowLength)) {
    throw new Error(name + ' row width ' + dat.rowLength + ' does not match schema width ' + offset);
  }
  return { headers, schemaLength: offset };
}

async function readTables(loader, schema, schemaModule, datModule) {
  if (schema.version !== schemaModule.SCHEMA_VERSION) {
    throw new Error('Unsupported dat-schema version ' + schema.version);
  }
  const tables = {};
  const metadata = {};
  for (const [name, wanted] of Object.entries(TABLES)) {
    const definitions = schema.tables.filter(table => table.name === name && (table.validFor & schemaModule.ValidFor.PoE2));
    if (definitions.length !== 1) throw new Error('Expected one PoE 2 schema for ' + name);
    let filePath;
    let contents;
    for (const directory of ['Data/Balance', 'Data']) {
      filePath = directory + '/' + name + '.datc64';
      contents = await loader.tryGetFileContents(filePath);
      if (contents) break;
    }
    if (!contents) throw new Error('Required client table is absent: ' + name);
    const dat = datModule.readDatFile('.datc64', contents);
    if (!dat.rowCount) throw new Error('Required client table is empty: ' + name);
    const { headers, schemaLength } = rowHeaders(name, dat, definitions[0], wanted, datModule.getHeaderLength);
    const rows = Array.from({ length: dat.rowCount }, () => ({}));
    for (const [column, header] of headers) {
      const values = datModule.readColumn(header, dat);
      for (let i = 0; i < rows.length; i++) rows[i][column] = values[i];
    }
    if (name === 'GrantedEffectsPerLevel' && schemaLength === 116 && dat.rowLength === 120) {
      // The 1.0 suffix matches the patch-note Added Attack Time in ms for
      // Sunder (700), Boneshatter (450), and Armour Breaker (150).
      for (let i = 0; i < rows.length; i++) {
        rows[i].AddedAttackTime = dat.readerFixed.getInt32(i * dat.rowLength + schemaLength, true);
      }
    }
    tables[name] = rows;
    metadata[name] = { path: filePath, rows: rows.length, rowLength: dat.rowLength, schemaLength,
      trailingBytes: dat.rowLength - schemaLength };
  }
  return { tables, metadata };
}

function groupRows(rows, key) {
  const groups = new Map();
  for (const row of rows) {
    if (!groups.has(row[key])) groups.set(row[key], []);
    groups.get(row[key]).push(row);
  }
  return groups;
}

function cleanName(value) {
  return value?.replace(/\[([^\[|\]]+)(?:\|([^\]]+))?\]/g, (_, key, name) => name ?? key).trim() || null;
}

const INTERNAL_MARKER = /(?:\bDNT\b|Unknown|Unusable|Playtest)/i;

function makeModel(tables) {
  const issues = new Map();
  const report = (code, example) => {
    if (!issues.has(code)) issues.set(code, { code, count: 0, examples: [] });
    const issue = issues.get(code);
    issue.count++;
    if (issue.examples.length < 10) issue.examples.push(example);
  };
  const by = (table, key) => groupRows(tables[table], key);
  const levelGroups = by('GrantedEffectsPerLevel', 'GrantedEffect');
  const setGroups = by('GrantedEffectStatSetsPerLevel', 'StatSet');
  const experienceGroups = by('ItemExperiencePerLevel', 'ItemExperienceType');
  const supportGroups = by('SupportGems', 'SkillGem');
  const supportRecommendations = by('SkillGemSupports', 'SkillGem');
  const qualityGroups = by('GrantedEffectQualityStats', 'GrantedEffect');

  function lookup(table, index, context) {
    if (index === null) return undefined;
    const row = tables[table][index];
    if (!row) throw new Error(context + ' has an invalid ' + table + ' reference ' + index);
    return row;
  }

  const ids = (table, refs, context) => refs.map(index => lookup(table, index, context)?.Id ?? null);

  function pairStats(refs, values, source, context, valueKey = 'value') {
    if (refs.length !== values.length) {
      report('stat-vector-length-mismatch', { source, context, statCount: refs.length, valueCount: values.length });
      return { reason: 'count-mismatch', statIds: ids('Stats', refs, context), values };
    }
    return refs.map((ref, i) => ({ statId: lookup('Stats', ref, context)?.Id ?? null, [valueKey]: values[i] }));
  }

  function statSet(index, role, context) {
    const row = lookup('GrantedEffectStatSets', index, context);
    if (!row) return null;
    const constant = pairStats(row.ConstantStats, row.ConstantStatsValues, 'ConstantStats', context);
    return {
      nativeRow: index,
      statSetId: row.Id,
      role,
      labelId: lookup('GrantedEffectLabels', row.Label, context)?.Id ?? null,
      constantStats: Array.isArray(constant) ? constant : [],
      unpairedConstantStats: Array.isArray(constant) ? undefined : constant,
      implicitStats: ids('Stats', row.ImplicitStats, context),
      native: { baseEffectiveness: row.BaseEffectiveness, incrementalEffectiveness: row.IncrementalEffectiveness,
        damageIncrementalEffectiveness: row.DamageIncrementalEffectiveness, useSetAttackMulti: row.UseSetAttackMulti },
    };
  }

  function statSetLevel(set, effectIndex, level, context) {
    const rows = (setGroups.get(set.nativeRow) ?? []).filter(row => row.GemLevel === level);
    const linked = rows.filter(row => row.GrantedEffects.includes(effectIndex));
    const candidates = linked.length ? linked : rows.filter(row => !row.GrantedEffects.length);
    if (candidates.length !== 1) {
      if (candidates.length > 1) report('ambiguous-stat-set-level', { context, statSetId: set.statSetId, level });
      return null;
    }
    const row = candidates[0];
    const pairs = {
      resolvedStats: pairStats(row.FloatStats, row.BaseResolvedValues, 'BaseResolvedValues', context),
      additionalStats: pairStats(row.AdditionalStats, row.AdditionalStatsValues, 'AdditionalStatsValues', context),
      floatStats: pairStats(row.FloatStats, row.FloatStatsValues, 'FloatStatsValues', context),
    };
    const native = {
      spellCritChanceColumn: row.SpellCritChance,
      attackCritChanceColumn: row.AttackCritChance,
      baseMultiplier: row.BaseMultiplier,
      actorLevel: row.ActorLevel,
      interpolations: row.StatInterpolations,
      interpolationBaseIds: ids('EffectivenessCostConstants', row.InterpolationBases, context),
    };
    return {
      statSetId: set.statSetId,
      role: set.role,
      flags: ids('Stats', row.AdditionalFlags, context),
      ...Object.fromEntries(Object.entries(pairs).map(([key, value]) => [key, Array.isArray(value) ? value : []])),
      unpairedStats: Object.fromEntries(Object.entries(pairs).filter(([, value]) => !Array.isArray(value))),
      native,
    };
  }

  function requirements(gem, context) {
    const nativeLevelType = lookup('ItemExperienceTypes', gem.ItemExperienceType, context);
    const levelRows = experienceGroups.get(gem.ItemExperienceType) ?? [];
    let maxRequired = 0;
    const exactOrder = levelRows.every((row, i) => row.ItemCurrentLevel === i + 1 && Number.isInteger(row.Level) && row.Level >= 0);
    if (!exactOrder) report('unexpected-experience-progression', { context, experienceType: nativeLevelType?.Id });
    const progression = levelRows.map(row => {
      maxRequired = Math.max(maxRequired, row.Level);
      return { level: row.ItemCurrentLevel, playerLevel: row.Level, reqLevel: exactOrder ? maxRequired : null };
    });
    return {
      minLevel: gem.MinLevelReq,
      strengthPercent: gem.StrengthRequirementPercent,
      dexterityPercent: gem.DexterityRequirementPercent,
      intelligencePercent: gem.IntelligenceRequirementPercent,
      experienceType: nativeLevelType?.Id ?? null,
      progression,
    };
  }

  function costEntries(effect, level, context) {
    if (effect.CostTypes.length !== level.CostAmounts.length) {
      report('cost-vector-length-mismatch', context);
      return null;
    }
    return effect.CostTypes.map((index, i) => {
      const cost = lookup('CostTypes', index, context);
      const amount = level.CostAmounts[i];
      if (!cost) return { resourceId: null, amount };
      return {
        resourceId: cost.Id,
        statId: lookup('Stats', cost.Stat, context)?.Id ?? null,
        amount,
        divisor: cost.Divisor,
        perMinute: cost.PerMinute,
        displayUnit: cost.FormatText === '{0} Mana' ? 'Mana' : null,
      };
    });
  }

  function levelFields(effect, level, sets, costs, activeTypes, tags, name) {
    const fields = {};
    if (level.Cooldown >= 0) fields.cooldown = level.Cooldown / 1000;
    if (level.StoredUses > 0) fields.storedUses = level.StoredUses;
    if (effect.IsSupport) {
      if (level.CostMultiplier > 0) fields.costMultiplier = level.CostMultiplier;
      if (level.ReservationMultiplier > 0) fields.reservationMultiplier = level.ReservationMultiplier;
      if (level.Reservation > 0) fields.additionalReservation = level.Reservation;
      return fields;
    }
    if (costs?.length === 1) {
      const [cost] = costs;
      if (cost.resourceId === 'Mana' && cost.displayUnit === 'Mana' && !cost.perMinute
          && cost.divisor > 0 && cost.amount >= 0) {
        fields.cost = Math.round(cost.amount * 100 / cost.divisor) / 100 + ' Mana';
      }
    }
    if (level.Reservation > 0 && !/spectre|companion|tame\s*beast/i.test(effect.Id + ' ' + name)) {
      fields.reservation = level.Reservation + ' Spirit';
    }
    const attack = tags.includes('attack') || activeTypes.includes('Attack');
    const primary = sets.find(set => set.role === 'primary')?.native;
    if (!attack && effect.CastTime > 0) fields.castTime = effect.CastTime / 1000;
    if (attack) {
      if (level.AttackTime > 0) fields.attackTime = level.AttackTime / 1000;
      if (level.AddedAttackTime > 0) fields.addedAttackTime = level.AddedAttackTime / 1000;
      fields.attackSpeedPct = 100 + level.AttackSpeedMultiplier;
      if (primary && primary.baseMultiplier !== 0) {
        fields.attackDamagePct = 100 + primary.baseMultiplier / 100;
      }
    }
    if (primary && activeTypes.includes('Spell') && !attack &&
        primary.spellCritChanceColumn > 0 && primary.attackCritChanceColumn === 0) {
      fields.critChance = primary.spellCritChanceColumn / 100;
    } else if (primary && attack && !activeTypes.includes('Spell') &&
        primary.attackCritChanceColumn > 0 && primary.spellCritChanceColumn === 0) {
      fields.critChance = primary.attackCritChanceColumn / 100;
    }
    return fields;
  }

  function gemEffect(index, gemEffectRow, variantIndex, role, requirementsRow, tags, context) {
    const effect = lookup('GrantedEffects', index, context);
    if (!effect) return null;
    const active = lookup('ActiveSkills', effect.ActiveSkill, context);
    const activeTypes = active ? ids('ActiveSkillType', active.ActiveSkillTypes, context) : [];
    const statSets = [
      statSet(effect.StatSet, 'primary', context),
      ...effect.AdditionalStatSets.map(ref => statSet(ref, 'additional', context)),
    ].filter(Boolean);
    const displayName = cleanName(active?.DisplayedName || gemEffectRow.SupportName || gemEffectRow.Name);
    const rawLevels = levelGroups.get(index) ?? [];
    const levelCounts = groupRows(rawLevels, 'Level');
    if (!rawLevels.length) report('effect-without-level-rows', { context, effectId: effect.Id });
    const canUseProgression = rawLevels.every((row, i) => row.Level === i + 1);
    const levels = rawLevels.map(level => {
      const sets = statSets.map(set => statSetLevel(set, index, level.Level, context)).filter(Boolean);
      const costs = costEntries(effect, level, context);
      const reqLevel = canUseProgression ? requirementsRow.progression[level.Level - 1]?.reqLevel : null;
      const fields = levelCounts.get(level.Level).length === 1 && level.Level > 0
        ? levelFields(effect, level, sets, costs, activeTypes, tags, displayName) : {};
      return {
        level: level.Level,
        reqLevel: reqLevel ?? null,
        fields,
        costs,
        statSets: sets,
        native: { actorLevel: level.ActorLevel, costMultiplier: level.CostMultiplier, cooldownMs: level.Cooldown,
          storedUses: level.StoredUses, attackSpeedMultiplier: level.AttackSpeedMultiplier,
          attackTimeMs: level.AttackTime, addedAttackTimeMs: level.AddedAttackTime,
          reservation: level.Reservation, costAmounts: level.CostAmounts,
          reservationMultiplier: level.ReservationMultiplier },
      };
    });
    return {
      nativeRow: index, effectId: effect.Id, gemEffectId: gemEffectRow.Id, variantIndex,
      activeSkillId: active?.Id ?? null, name: displayName, isSupport: effect.IsSupport, role,
      internalMarker: [effect.Id, gemEffectRow.Id, active?.DisplayedName].some(value => value && INTERNAL_MARKER.test(value)),
      statDescriptionPath: active?.StatDescription || null,
      activeTypes, statSets, levels,
      native: { castTimeMs: effect.CastTime, hiddenOnWebsite: active?.HideOnWebsite ?? null, isGem: active?.IsGem ?? null },
      qualityStats: (qualityGroups.get(index) ?? []).map(row => ({
        stats: pairStats(row.Stats, row.StatsValuesPermille, 'StatsValuesPermille', context, 'valuePermille'),
        applyToStatSets: row.ApplyToStatSets,
        altStats: pairStats(row.AltStats, row.AltStatValuesPermille, 'AltStatValuesPermille', context, 'valuePermille'),
        altApplyToStatSets: row.AltApplyToStatSets,
      })),
    };
  }

  function gemItemId(gemRow, context) {
    if (gemRow === null) return null;
    const gem = lookup('SkillGems', gemRow, context);
    return lookup('BaseItemTypes', gem.BaseItemType, context)?.Id ?? null;
  }

  const gems = tables.SkillGems.map((row, nativeRow) => {
    const context = 'SkillGems[' + nativeRow + ']';
    const item = lookup('BaseItemTypes', row.BaseItemType, context);
    const gemReq = requirements(row, context);
    const variantRows = row.GemEffects.map(ref => lookup('GemEffects', ref, context)).filter(Boolean);
    const variantTags = variantRows.map(variant => ids('GemTags', variant.GemTags, context).filter(Boolean));
    const tags = [...new Set(variantTags.flat())];
    const effects = variantRows.flatMap((variant, n) => [
      gemEffect(variant.GrantedEffect, variant, n, 'primary', gemReq, variantTags[n], context),
      ...variant.AdditionalGrantedEffects.map(ref =>
        gemEffect(ref, variant, n, 'additional', gemReq, variantTags[n], context)),
    ]).filter(Boolean);
    const primaryEffects = effects.filter(effect => effect.role === 'primary');
    const supportTypes = new Set(primaryEffects.map(effect => effect.isSupport));
    if (!item?.Id) report('skill-gem-without-base-item', context);
    if (!primaryEffects.length) report('skill-gem-without-primary-effect', context);
    const supports = supportGroups.get(nativeRow) ?? [];
    return {
      nativeRow,
      gameId: item?.Id ?? null,
      name: cleanName(item?.Name),
      isSupport: supportTypes.size === 1 ? primaryEffects[0].isSupport : null,
      internalMarker: Boolean(item?.Name && INTERNAL_MARKER.test(item.Name)) ||
        (primaryEffects.length > 0 && primaryEffects.every(effect => effect.internalMarker)),
      tags,
      requirements: gemReq,
      effects,
      native: {
        baseItemRow: row.BaseItemType,
        itemClassId: item ? lookup('ItemClasses', item.ItemClass, context)?.Id ?? null : null,
        itemGemType: row.GemType,
        gemColour: row.GemColour, tier: row.Tier, craftingLevel: row.CraftingLevel,
        craftingTypes: ids('SkillCraftingData', row.CraftingTypes, context),
        baseGameId: gemItemId(row.BaseSkillGem, context),
        effectDisplayOrders: variantRows.map(variant => variant.GrantedEffectDisplayOrder),
        supportGemRows: supports.map(support => ({
          isLineage: support.IsLineage, familyIds: ids('SupportGemFamily', support.Family, context),
        })),
        recommendedSupportGameIds: (supportRecommendations.get(nativeRow) ?? [])
          .flatMap(recommendation => recommendation.Supports.map(ref => gemItemId(ref, context))),
      },
    };
  });

  return { gems, diagnostics: [...issues.values()] };
}


// Only read localized description variants for native stats in the requested history.
const DESCRIPTION_ROOT = 'Data/StatDescriptions/';
const SHARED_DESCRIPTIONS = [
  'gem_stat_descriptions.csd', 'skill_stat_descriptions.csd',
  'active_skill_gem_stat_descriptions.csd', 'stat_descriptions.csd',
].map(file => DESCRIPTION_ROOT + file);
const DESCRIPTION_BLOCK = /^\s*(?:description|no_description|include\b)/;
const KOREAN_ROW = /^\s*(\S+)\s+"((?:[^"\\]|\\.)*)"\s*(.*)$/;

function decodeDescription(bytes) {
  const data = Buffer.from(bytes);
  const wide = (data[0] === 0xff && data[1] === 0xfe) ||
    (data.length > 2 && data[1] === 0);
  return data.toString(wide ? 'utf16le' : 'utf8').replace(/^\ufeff/, '');
}

function readKoreanVariants(source, statIds) {
  const lines = source.split(/\r?\n/);
  const descriptions = new Map();
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() !== 'description') continue;
    let cursor = i + 1;
    while (cursor < lines.length && !lines[cursor].trim()) cursor++;
    const header = lines[cursor]?.trim().split(/\s+/);
    if (header?.length !== 2 || header[0] !== '1' || !statIds.has(header[1])) continue;
    while (++cursor < lines.length && !DESCRIPTION_BLOCK.test(lines[cursor])) {
      if (!/^\s*lang\s+"Korean"\s*$/i.test(lines[cursor])) continue;
      do { cursor++; } while (cursor < lines.length && !lines[cursor].trim());
      const count = Number(lines[cursor]?.trim());
      if (!Number.isInteger(count) || count < 1 || cursor + count >= lines.length) break;
      const variants = descriptions.get(header[1]) ?? [];
      for (let j = 0; j < count; j++) {
        const row = KOREAN_ROW.exec(lines[++cursor]);
        if (row) variants.push({
          condition: row[1], text: row[2].replace(/\\n/g, '\n').replace(/\\"/g, '"'),
          suffix: row[3].trim(),
        });
      }
      descriptions.set(header[1], variants);
      break;
    }
  }
  return descriptions;
}

function nativeStatIds(history) {
  if (history?.game !== 'poe2' || !Array.isArray(history?.entries)) {
    throw new Error('Expected PoE 2 gem history entries');
  }
  return new Map(history.entries.map(entry => [
    entry.gameId, [...new Set(entry.changes.flatMap(change => {
      const match = /^native\.primary\.stat\.(.+)$/.exec(change.field);
      return match ? [match[1]] : [];
    }))],
  ]));
}

async function historyDescriptions(loader, descriptions, gems, requests) {
  const byId = new Map(gems.map(gem => [gem.gameId, gem]));
  const selected = new Set([...requests.values()].flat());
  const found = new Map();
  for (const sourcePath of new Set([...descriptions, ...SHARED_DESCRIPTIONS])) {
    const bytes = await loader.tryGetFileContents(sourcePath);
    if (!bytes?.length) continue;
    const variants = readKoreanVariants(decodeDescription(bytes), selected);
    if (variants.size) found.set(sourcePath, variants);
  }

  const localized = {};
  for (const [gameId, requested] of requests) {
    const gem = byId.get(gameId);
    const paths = gem?.effects
      .filter(effect => effect.role === 'primary')
      .map(effect => effect.statDescriptionPath)
      .filter(Boolean) ?? [];
    const entries = {};
    for (const id of requested) {
      const preferred = [...new Set([...paths, ...SHARED_DESCRIPTIONS])];
      let stat = preferred.map(sourcePath => ({
        sourcePath, variants: found.get(sourcePath)?.get(id),
      })).find(record => record.variants?.length);
      if (!stat) {
        const other = [...found.entries()].filter(([, variants]) => variants.get(id)?.length);
        if (other.length === 1) {
          const [[sourcePath, variants]] = other;
          stat = { sourcePath, variants: variants.get(id) };
        }
      }
      if (stat) entries[id] = stat;
    }
    if (Object.keys(entries).length) localized[gameId] = entries;
  }
  return localized;
}

async function run() {
  const { values } = parseArgs({ options: OPTIONS });
  if (values.help) {
    process.stdout.write('Usage: node ggpk_gems_extract.mjs --archive <Content.ggpk|Bundles2> --schema <schema.min.json> --runtime-dir <dir> --out <json> [--history-diff <json.gz>]\n');
    return;
  }
  for (const option of ['archive', 'schema', 'runtime-dir', 'out']) {
    if (!values[option]) throw new Error('Required option: --' + option);
  }
  const archivePath = await fs.realpath(values.archive);
  const schemaPath = await fs.realpath(values.schema);
  const historyInput = values['history-diff'];
  const historyPath = historyInput ? await fs.realpath(historyInput) : null;
  const outputPath = path.resolve(values.out);
  const archiveStat = await fs.stat(archivePath);
  const existingOutput = await fs.realpath(outputPath).catch(error => {
    if (error.code !== 'ENOENT') throw error;
    return null;
  });
  const inputs = new Set([archivePath, schemaPath, historyPath].filter(Boolean));
  if ([outputPath, existingOutput].some(filename => inputs.has(filename))) {
    throw new Error('Output would replace an input file');
  }
  const req = createRequire(path.resolve(values['runtime-dir'], 'package.json'));
  const load = name => import(pathToFileURL(req.resolve(name)).href);
  const [bundles, dat, schemaModule, schemaText] = await Promise.all([
    load('pathofexile-dat/bundles.js'), load('pathofexile-dat/dat.js'), load('pathofexile-dat-schema'),
    fs.readFile(schemaPath, 'utf8'),
  ]);
  const schema = JSON.parse(schemaText);
  const historyBytes = historyPath ? await fs.readFile(historyPath) : null;
  const requests = historyBytes
    ? nativeStatIds(JSON.parse(historyInput.endsWith('.gz') ? gunzipSync(historyBytes) : historyBytes))
    : null;
  let ggpkFile;
  let snapshot;
  try {
    let source;
    if (archiveStat.isDirectory()) {
      source = { fetchFile: name => fs.readFile(path.join(archivePath, ...name.split('/'))) };
    } else {
      ggpkFile = await fs.open(archivePath, 'r');
      source = new GgpkBundles(ggpkFile, archiveStat.size);
      await source.index();
    }
    const loader = await bundles.FileLoader.create(source);
    const { tables, metadata } = await readTables(loader, schema, schemaModule, dat);
    const data = makeModel(tables);
    const descriptions = ['Data/StatDescriptions/skill_stat_descriptions.csd',
      'Data/StatDescriptions/gem_stat_descriptions.csd',
      ...data.gems.flatMap(gem => gem.effects.map(effect => effect.statDescriptionPath))];
    const descriptionPaths = [...new Set(descriptions.filter(Boolean))].sort();
    const statDescriptions = [];
    for (const sourcePath of descriptionPaths) {
      statDescriptions.push({ path: sourcePath, present: Boolean(await loader.tryGetFileContents(sourcePath)) });
    }
    const localizedHistoryStats = requests
      ? await historyDescriptions(loader, descriptionPaths, data.gems, requests)
      : null;
    snapshot = {
      schemaVersion: 1, game: 'poe2',
      archive: { format: archiveStat.isDirectory() ? 'bundles2' : 'ggpk',
        size: archiveStat.isDirectory() ? null : archiveStat.size, lastModifiedUtc: archiveStat.mtime.toISOString() },
      datSchemaVersion: schema.version,
      coverage: { catalogue: 'SkillGems', obtainableInventoryVerified: false },
      fieldSources: {
        reqLevel: 'ItemExperiencePerLevel.Level via SkillGems.ItemExperienceType, max across ascending gem levels',
        cost: 'GrantedEffectsPerLevel.CostAmounts / CostTypes.Divisor, sole Mana resource',
        reservation: 'GrantedEffectsPerLevel.Reservation (flat Spirit)',
        additionalReservation: 'GrantedEffectsPerLevel.Reservation (flat Spirit on support)',
        costMultiplier: 'GrantedEffectsPerLevel.CostMultiplier (percent)',
        reservationMultiplier: 'GrantedEffectsPerLevel.ReservationMultiplier (percent)',
        cooldown: 'GrantedEffectsPerLevel.Cooldown / 1000 (seconds)',
        storedUses: 'GrantedEffectsPerLevel.StoredUses',
        castTime: 'GrantedEffects.CastTime / 1000 (seconds)',
        attackTime: 'GrantedEffectsPerLevel.AttackTime / 1000 (seconds)',
        addedAttackTime: 'GGPK 1.0 GrantedEffectsPerLevel signed int32 at byte 116 / 1000 (seconds)',
        attackSpeedPct: '100 + GrantedEffectsPerLevel.AttackSpeedMultiplier',
        attackDamagePct: '100 + primary GrantedEffectStatSetsPerLevel.BaseMultiplier / 100',
        critChance: 'Primary stat-set spell or attack column / 100 for unambiguous effect types only',
        damageEffectiveness: 'Raw stat-set coefficients retained without equating them to PoB damage effectiveness',
      },
      tables: metadata, statDescriptions, ...data,
      ...(localizedHistoryStats ? { localizedHistoryStats } : {}),
    };
  } finally {
    if (ggpkFile) await ggpkFile.close();
  }
  await fs.mkdir(path.dirname(outputPath), { recursive: true });
  const temporary = outputPath + '.' + randomUUID() + '.tmp';
  try {
    await fs.writeFile(temporary, JSON.stringify(snapshot) + '\n', { flag: 'wx' });
    await fs.rename(temporary, outputPath);
  } finally {
    await fs.unlink(temporary).catch(error => {
      if (error.code !== 'ENOENT') throw error;
    });
  }
}

await run().catch(error => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exitCode = 1;
});
