// Content.ggpk 또는 Steam Bundles2에서 PoE 2 젬 데이터를 읽는다.
// PoB 비교용 수치와 함께 원본 테이블 관계 및 단위를 남긴다.
import * as fs from 'node:fs/promises';
import { createHash, randomUUID } from 'node:crypto';
import * as path from 'node:path';
import { parseArgs } from 'node:util';
import { gunzipSync } from 'node:zlib';
import { buildGemTableLayout } from './ggpk/gem_schema.mjs';
import {
  DiskBundleLoader, GgpkBundleLoader, decodeCsd, loadDatRuntime, parseCsdBlocks,
  readDatTable, SchemaMismatchError,
} from './ggpk/lib.mjs';

const OPTIONS = {
  archive: { type: 'string' },
  schema: { type: 'string' },
  'runtime-dir': { type: 'string' },
  out: { type: 'string' },
  'history-diff': { type: 'string' },
  'player-catalogue': { type: 'boolean' },
  'granted-skills': { type: 'string' },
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

async function readTables(loader, schema, schemaModule, datModule, columns = TABLES, language = '', fingerprint = false) {
  if (schema.version !== schemaModule.SCHEMA_VERSION) {
    throw new Error('Unsupported dat-schema version ' + schema.version);
  }
  const tables = {};
  const metadata = {};
  for (const [name, wanted] of Object.entries(columns)) {
    const definitions = schema.tables.filter(table => table.name === name && (table.validFor & schemaModule.ValidFor.PoE2));
    if (definitions.length !== 1) throw new Error('Expected one PoE 2 schema for ' + name);
    const table = await readDatTable(loader, datModule, 'poe2', name, language);
    if (!table) throw new Error('Required client table is absent: ' + name);
    const { file: filePath, dat } = table;
    if (!dat.rowCount) throw new Error('Required client table is empty: ' + name);
    let layout;
    try {
      layout = buildGemTableLayout(name, dat, definitions[0], wanted, datModule.getHeaderLength);
    } catch (error) {
      if (error instanceof SchemaMismatchError) {
        throw new Error(name + ' row width ' + error.actual + ' does not match schema width ' + error.expected);
      }
      throw error;
    }
    const { headers, schemaLength } = layout;
    const rows = Array.from({ length: dat.rowCount }, () => ({}));
    for (const [column, header] of headers) {
      const values = datModule.readColumn(header, dat);
      for (let i = 0; i < rows.length; i++) rows[i][column] = values[i];
    }
    const addedAttackTime = headers.get('AddedAttackTime');
    tables[name] = rows;
    metadata[name] = { path: filePath, rows: rows.length, rowLength: dat.rowLength, schemaLength,
      trailingBytes: dat.rowLength - schemaLength,
      ...(addedAttackTime ? { addedAttackTimeOffset: addedAttackTime.offset } : {}) };
    if (fingerprint) metadata[name].sha256 = createHash('sha256').update(await loader.tryGetFileContents(filePath)).digest('hex');
  }
  return { tables, metadata };
}

// Additional release evidence for the searchable DB. The balance-history extractor
// keeps its original model so existing fingerprints and cached comparisons stay valid.
const PLAYER_TABLES = {
  ...TABLES,
  ActiveSkills: [...TABLES.ActiveSkills, 'Description'],
  BaseItemTypes: [...TABLES.BaseItemTypes, 'DropLevel'],
  GemEffects: [...TABLES.GemEffects, 'SupportText'],
  GemTags: ['Id', 'Name'],
  GrantedEffectLabels: ['Id', 'Text'],
  SkillCraftingData: ['Id', 'Character'],
  Characters: ['Name'],
  PassiveSkills: ['Id', 'Name', 'GrantedSkill', 'PassiveSkillGraphId', 'Ascendancy'],
  Ascendancy: ['Id', 'Name', 'Disabled'],
  UncutGemTiers: ['ItemClass', 'Tier', 'BaseItemTypes'],
};

// 부여 스킬을 요청했을 때만 추가 표를 읽는다. 기존 젬 비교용 지문은 유지한다.
const GRANTED_TABLES = {
  ...PLAYER_TABLES,
  ActiveSkills: [...PLAYER_TABLES.ActiveSkills, 'Icon_DDSFile'],
  ItemInherentSkills: ['BaseItemType', 'SkillsGranted'],
  ModGrantedSkills: ['Mod', 'Skill'],
  Mods: ['Id'],
};

async function grantedSkills(loader, schema, schemaModule, dat, tables, gems) {
  const fields = { ActiveSkills: ['Id', 'DisplayedName', 'Description'] };
  const ko = await readTables(loader, schema, schemaModule, dat, fields, 'Korean', true);
  const ja = await readTables(loader, schema, schemaModule, dat, fields, 'Japanese', true);
  const localized = (ref, locale) => {
    const row = locale.ActiveSkills[ref];
    if (row.Id !== tables.ActiveSkills[ref].Id) throw new Error('Mismatched ActiveSkills row ' + ref);
    return { name: cleanName(row.DisplayedName), description: cleanName(row.Description) };
  };
  // 진의 명령은 플레이어의 공통 명령 효과와 진이 시전하는 고유 표시 스킬이 분리된다.
  const entries = gems.map(gem => {
    const primary = gem.effects.find(effect => effect.role === 'primary');
    const displays = tables.GrantedEffects.filter(effect => {
      const active = tables.ActiveSkills[effect.ActiveSkill];
      return primary.activeSkillId?.startsWith('command_minion')
        ? cleanName(active?.DisplayedName) === gem.name : effect.Id === primary.effectId;
    }).map(({ Id, ActiveSkill: ref }) => ({
      effectId: Id, activeSkillId: tables.ActiveSkills[ref].Id, icon: tables.ActiveSkills[ref].Icon_DDSFile,
      en: localized(ref, tables), ko: localized(ref, ko.tables), ja: localized(ref, ja.tables),
    }));
    const mods = tables.ModGrantedSkills.filter(row => row.Skill === gem.nativeRow)
      .map(row => tables.Mods[row.Mod].Id);
    const bases = tables.ItemInherentSkills.filter(row => row.SkillsGranted.includes(gem.nativeRow))
      .map(row => tables.BaseItemTypes[row.BaseItemType].Id);
    return { skillGemRow: gem.nativeRow, displays, mods, bases };
  });
  return { entries, localization: { ko: ko.metadata, ja: ja.metadata } };
}

async function playerCatalogue(loader, schema, schemaModule, dat, tables, gems, descriptionPaths) {
  const ko = await readTables(loader, schema, schemaModule, dat, { BaseItemTypes: ['Id', 'Name'] }, 'Korean', true);
  const namesKo = new Map(ko.tables.BaseItemTypes.map(row => [row.Id, row.Name]));
  const grants = [];
  for (const row of tables.PassiveSkills) {
    if (row.GrantedSkill === null) continue;
    const ascendancy = row.Ascendancy === null ? null : tables.Ascendancy[row.Ascendancy];
    if (ascendancy?.Disabled) continue;
    grants.push({ skillGemRow: row.GrantedSkill, graphId: row.PassiveSkillGraphId,
      nodeId: row.Id, nodeName: row.Name, ascendancy: ascendancy?.Name || null });
  }
  const entries = tables.SkillGems.map(row => {
    const item = tables.BaseItemTypes[row.BaseItemType];
    const variants = row.GemEffects.map(id => {
      const variant = tables.GemEffects[id];
      const effect = tables.GrantedEffects[variant.GrantedEffect];
      const active = effect.ActiveSkill === null ? null : tables.ActiveSkills[effect.ActiveSkill];
      return {
        effectId: effect.Id, description: cleanName(effect.IsSupport ? variant.SupportText : active?.Description),
        labels: variant.GemTags.map(ref => cleanName(tables.GemTags[ref].Name)).filter(Boolean),
        additional: variant.AdditionalGrantedEffects.map(ref => {
          const other = tables.GrantedEffects[ref];
          const skill = other.ActiveSkill === null ? null : tables.ActiveSkills[other.ActiveSkill];
          return { effectId: other.Id, description: cleanName(skill?.Description) };
        }),
      };
    });
    return {
      nameKo: cleanName(namesKo.get(item?.Id)), dropLevel: item?.DropLevel,
      craftingClasses: row.CraftingTypes.map(ref => {
        const category = tables.SkillCraftingData[ref];
        return category.Character === null ? null : tables.Characters[category.Character].Name;
      }),
      variants,
    };
  });
  return {
    capturedAt: Math.floor(Date.now() / 1000), entries, grants, localization: ko.metadata,
    descriptions: await playerDescriptions(loader, gems, descriptionPaths),
    uncutTiers: tables.UncutGemTiers.map(row => ({ itemClass: tables.ItemClasses[row.ItemClass].Id,
      tier: row.Tier, item: tables.BaseItemTypes[row.BaseItemTypes].Id })),
    statSetLabels: Object.fromEntries(tables.GrantedEffectLabels.map(row => [row.Id, cleanName(row.Text)])),
  };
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


// 요청한 이력에 있는 클라이언트 스탯의 한국어 설명만 남긴다.
const DESCRIPTION_ROOT = 'Data/StatDescriptions/';
const SHARED_DESCRIPTIONS = [
  'gem_stat_descriptions.csd', 'skill_stat_descriptions.csd',
  'active_skill_gem_stat_descriptions.csd', 'stat_descriptions.csd',
].map(file => DESCRIPTION_ROOT + file);

async function playerDescriptions(loader, gems, paths) {
  const ids = new Set();
  const sources = new Set([...paths, ...SHARED_DESCRIPTIONS, DESCRIPTION_ROOT + 'meta_gem_stat_descriptions.csd']);
  for (const gem of gems) {
    for (const effect of gem.effects) {
      for (const [index, set] of effect.statSets.entries()) {
        if (effect.statDescriptionPath?.includes('statset_0')) {
          sources.add(effect.statDescriptionPath.replace('statset_0', 'statset_' + index));
        }
        for (const row of set.constantStats) ids.add(row.statId);
        for (const id of set.implicitStats) ids.add(id);
      }
      for (const level of effect.levels) {
        for (const set of level.statSets) {
          for (const row of [...set.resolvedStats, ...set.additionalStats]) ids.add(row.statId);
          for (const id of set.flags) ids.add(id);
        }
      }
      for (const quality of effect.qualityStats) {
        for (const row of [...quality.stats, ...quality.altStats]) ids.add(row.statId);
      }
    }
  }
  const files = {};
  for (const file of sources) {
    const bytes = await loader.tryGetFileContents(file);
    if (!bytes?.length) continue;
    const blocks = [];
    // Apply includes and local suppression in the same order as the client file.
    for (const part of decodeCsd(bytes).split(/^[ \t]*(include "[^"\r\n]+"|no_description [^\s]+)[ \t]*\r?$/gm)) {
      if (part.startsWith('include "')) {
        const include = part.slice(9, -1);
        sources.add(include);
        blocks.push({ include });
      } else if (part.startsWith('no_description ')) {
        const id = part.slice(15);
        if (ids.has(id)) blocks.push({ statIds: [id], variants: [] });
      } else if (part.includes('description')) {
        for (const { statIds, statCount, english } of parseCsdBlocks(part)) {
          if (statIds.length === statCount && statIds.some(id => ids.has(id))) {
            blocks.push({ statIds, variants: english });
          }
        }
      }
    }
    files[file] = { sha256: createHash('sha256').update(bytes).digest('hex'), blocks };
  }
  return { files };
}

function readKoreanVariants(raw, statIds, qualityIds) {
  const descriptions = new Map();
  for (const block of parseCsdBlocks(raw)) {
    const [id] = block.statIds;
    if (block.statCount !== 1 || block.statIds.length !== 1 || !statIds.has(id)) continue;
    const korean = [...block.translations].find(([lang]) => lang.toLowerCase() === 'korean');
    if (!korean) continue;
    const variants = descriptions.get(id) ?? [];
    for (const row of korean[1]) {
      if (row.multiline) continue;
      const marker = /\bgem_quality\b/;
      if (qualityIds.has(id) && (marker.test(row.prefix) || marker.test(row.suffix))) {
        const condition = row.prefix.replace(marker, '').trim();
        if (/^\S+$/.test(condition)) {
          variants.push({
            condition,
            text: row.text,
            suffix: row.suffix.replace(marker, '').trim(),
            quality: true,
          });
        }
      } else if (/^\S+$/.test(row.prefix)) {
        variants.push({ condition: row.prefix, text: row.text, suffix: row.suffix });
      }
    }
    descriptions.set(id, variants);
  }
  return descriptions;
}

function nativeStatIds(history) {
  if (history?.game !== 'poe2' || !Array.isArray(history?.entries)) {
    throw new Error('Expected PoE 2 gem history entries');
  }
  const gems = new Map();
  const quality = new Set();
  for (const entry of history.entries) {
    const selected = new Set();
    for (const change of entry.changes) {
      const match = /^(native\.primary\.stat|altQuality)\.(.+)$/.exec(change.field);
      if (!match) continue;
      selected.add(match[2]);
      if (match[1] === 'altQuality') quality.add(match[2]);
    }
    gems.set(entry.gameId, selected);
  }
  return { gems, quality };
}

async function historyDescriptions(loader, descriptions, gems, requests) {
  const byId = new Map(gems.map(gem => [gem.gameId, gem]));
  const selected = new Set([...requests.gems.values()].flatMap(ids => [...ids]));
  const found = new Map();
  for (const sourcePath of new Set([...descriptions, ...SHARED_DESCRIPTIONS])) {
    const bytes = await loader.tryGetFileContents(sourcePath);
    if (!bytes?.length) continue;
    const variants = readKoreanVariants(bytes, selected, requests.quality);
    if (variants.size) found.set(sourcePath, variants);
  }

  const localized = {};
  for (const [gameId, requested] of requests.gems) {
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
    process.stdout.write('Usage: node ggpk_gems_extract.mjs --archive <Content.ggpk|Bundles2|Bundles2/_.index.bin> --schema <schema.min.json> --runtime-dir <dir> --out <json> [--history-diff <json.gz>] [--player-catalogue] [--granted-skills <effectIds>]\n');
    return;
  }
  for (const option of ['archive', 'schema', 'runtime-dir', 'out']) {
    if (!values[option]) throw new Error('Required option: --' + option);
  }
  const archivePath = await fs.realpath(values.archive);
  const schemaPath = await fs.realpath(values.schema);
  const historyInput = values['history-diff'];
  const requested = values['granted-skills']?.split(',');
  if (requested && (historyInput || requested.includes('') || new Set(requested).size !== requested.length)) {
    throw new Error('Expected distinct --granted-skills effect IDs without --history-diff');
  }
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
  const { bundles, dat, schemaModule, schema } = await loadDatRuntime(values['runtime-dir'], schemaPath);
  const historyBytes = historyPath ? await fs.readFile(historyPath) : null;
  const requests = historyBytes
    ? nativeStatIds(JSON.parse(historyInput.endsWith('.gz') ? gunzipSync(historyBytes) : historyBytes))
    : null;
  const isBundles2 = archiveStat.isDirectory() || path.basename(archivePath).toLowerCase() === '_.index.bin';
  const source = isBundles2
    ? await DiskBundleLoader.open(archivePath)
    : await GgpkBundleLoader.open(archivePath);
  let snapshot;
  try {
    const loader = await bundles.FileLoader.create(source);
    const player = Boolean(values['player-catalogue'] || requested);
    const columns = requested ? GRANTED_TABLES : player ? PLAYER_TABLES : TABLES;
    const { tables, metadata } = await readTables(loader, schema, schemaModule, dat, columns, '', player);
    const data = makeModel(tables);
    if (requested) {
      data.gems = data.gems.filter(gem => gem.effects.some(e => e.role === 'primary' && requested.includes(e.effectId)));
      for (const id of requested) {
        const matches = data.gems.filter(gem => gem.effects.some(e => e.role === 'primary' && e.effectId === id));
        if (matches.length !== 1) throw new Error('Missing or ambiguous granted skill: ' + id);
      }
      data.grantedSkills = await grantedSkills(loader, schema, schemaModule, dat, tables, data.gems);
    }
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
      archive: { format: isBundles2 ? 'bundles2' : 'ggpk',
        size: isBundles2 ? null : archiveStat.size, lastModifiedUtc: archiveStat.mtime.toISOString() },
      datSchemaVersion: schema.version,
      coverage: { catalogue: 'SkillGems', obtainableInventoryVerified: false,
        ...(requested ? { requestedEffectIds: requested } : {}) },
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
      ...(player ? { playerCatalogue: await playerCatalogue(loader, schema, schemaModule, dat, tables, data.gems, descriptionPaths) } : {}),
      ...(localizedHistoryStats ? { localizedHistoryStats } : {}),
    };
  } finally {
    await source.close();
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
