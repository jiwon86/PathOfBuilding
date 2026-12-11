-- Structured values from the native GemTooltip and SkillsTab quality calculations.
local support = require("pob_ai.support")
local gems = require("pob_ai.gems")

local M = { }
local isPoE2 = support.isPoE2
local reservations = {
	{ "manaReservationFlat", "Mana" }, { "manaReservationPercent", "% Mana" },
	{ "lifeReservationFlat", "Life" }, { "lifeReservationPercent", "% Life" },
	{ "spiritReservationFlat", "Spirit" }, { "spiritReservationPercent", "% Spirit" },
}
local bonusFields = {
	{ "item", "Item" }, { "global", "Global Modifiers" }, { "support", "Supports" },
}

local function clean(value)
	return type(value) == "string" and StripEscapes(value) or nil
end

local function statRequirement(level, attribute, isSupport)
	if isPoE2 then
		return calcLib.getGemStatRequirement(level, attribute or 0, isSupport)
	end
	return calcLib.getGemStatRequirement(level, isSupport, attribute or 0)
end

local function requirements(effect, gemData, level)
	if not gemData then return end
	local required = effect.levels and effect.levels[level] and effect.levels[level].levelRequirement
	if not required then return end
	return support.object({
		level = required,
		str = statRequirement(required, gemData.reqStr, effect.support),
		dex = statRequirement(required, gemData.reqDex, effect.support),
		int = statRequirement(required, gemData.reqInt, effect.support),
	})
end

local function effectProperties(effect, gem, level)
	local properties = support.object()
	local row = effect.levels and effect.levels[level] or { }
	local resourceParts, reservationParts = { }, { }
	if row.cost and not effect.support then
		for _, resource in ipairs(data.costs) do
			local value = row.cost[resource.Resource]
			if value then
				resourceParts[#resourceParts + 1] = clean(resource.ResourceString:gsub("{0}",
					string.format("%g", round(value / resource.Divisor, 2))))
			end
		end
	end
	if #resourceParts > 0 then properties.cost = table.concat(resourceParts, ", ") end

	-- PoB2 derives the reservation of an individually selected Spectre or Companion from its monster.
	local spectre = isPoE2 and gem.skillMinion and data.spectres[gem.skillMinion]
	local name = gem.nameSpec or effect.name or ""
	for _, reservation in ipairs(reservations) do
		local field, unit = reservation[1], reservation[2]
		local value = row[field]
		if spectre and field == "spiritReservationFlat" and name:match("^Spectre:") then
			value = spectre.spectreReservation
		elseif spectre and field == "spiritReservationPercent" and name:match("^Companion:") then
			value = spectre.companionReservation
		end
		if value ~= nil and not (isPoE2 and effect.support) then
			local suffix = unit:sub(1, 1) == "%" and unit or " " .. unit
			reservationParts[#reservationParts + 1] = tostring(value) .. suffix
		end
	end
	if #reservationParts > 0 then properties.reservation = table.concat(reservationParts, ", ") end

	if effect.support then
		if row.manaMultiplier then properties.costMultiplier = 100 + row.manaMultiplier end
		local multiplier = isPoE2 and row.reservationMultiplier or not isPoE2 and row.manaMultiplier
		if multiplier then properties.reservationMultiplier = 100 + multiplier end
		if isPoE2 then properties.additionalReservation = row.spiritReservationFlat end
	elseif not effect.hidden then
		local gemData = gem.gemData
		local attack = gemData and gemData.tags and gemData.tags.attack or effect.skillTypes and effect.skillTypes[SkillType.Attack]
		if attack then
			if row.attackSpeedMultiplier then properties.attackSpeedPct = 100 + row.attackSpeedMultiplier end
			if row.attackTime then properties.attackTime = row.attackTime / 1000 end
			if row.baseMultiplier then properties.attackDamagePct = row.baseMultiplier * 100 end
		elseif isPoE2 or type(effect.castTime) == "number" then
			if (effect.castTime or 0) > 0 then properties.castTime = effect.castTime else properties.instant = true end
		end
	end
	if gem.gemData and not effect.hidden then
		properties.weaponRequirements = clean(gem.gemData.weaponRequirements)
	end
	properties.cooldown = row.cooldown
	properties.storedUses = row.storedUses
	properties.vaalStoredUses = row.vaalStoredUses
	properties.vaalSouls = row.vaalStoredUses and row.cost and row.cost.Soul
	properties.soulPreventionDuration = row.soulPreventionDuration
	properties.critChance = row.critChance
	if row.damageEffectiveness then properties.damageEffectiveness = row.damageEffectiveness * 100 end
	return properties
end

local function addBonus(rows, delta, source)
	if delta and delta ~= 0 then rows[#rows + 1] = { delta = delta, source = source } end
end

local function bonuses(gem, display)
	local levels, quality = support.array(), support.array()
	if not isPoE2 then
		for _, pair in ipairs(bonusFields) do
			addBonus(levels, display[pair[1] .. "Level"], pair[2])
			addBonus(quality, display[pair[1] .. "Quality"], pair[2])
		end
		addBonus(quality, display.socketQuality, "Socket Colour")
	elseif display ~= gem then
		local globalLevel, globalQuality = 0, 0
		for _, mod in ipairs(display.gemPropertyInfo or { }) do
			local property = mod.value
			if property and property.key == "level" then
				globalLevel = globalLevel + (property.value or 0)
			elseif property and property.key == "quality" then
				globalQuality = globalQuality + (property.value or 0)
			end
		end
		local corruption = display.corruptLevel or gem.corruptLevel or 0
		addBonus(levels, corruption, "Corruption")
		addBonus(levels, globalLevel, "Global Modifiers")
		addBonus(quality, globalQuality, "Global Modifiers")
		local baseLevel = gem.level or display.level
		local supportLevel = (display.level or baseLevel) - baseLevel - corruption - globalLevel
		local supportQuality = (display.quality or gem.quality or 0) - (gem.quality or 0) - globalQuality
		-- Native GemTooltip attributes the positive remainder to support effects.
		if supportLevel > 0 then addBonus(levels, supportLevel, "Supports") end
		if supportQuality > 0 then addBonus(quality, supportQuality, "Supports") end
	end
	return levels, quality
end

local function statLines(stats, statSet, altStats, quality, statName)
	local lines = support.array()
	if not next(stats) then return lines end
	if not statSet.statDescriptionScope then
		-- Skills PoB makes up itself, such as the explosion an explode source adds (CalcSetup,
		-- "EnemyExplode"), have stats but no description file, so PoB has no text for them. They are
		-- listed by id and marked, not described (StatDescriber cannot load a scope without a name).
		local ids = { }
		for stat in pairs(stats) do ids[#ids + 1] = stat end
		table.sort(ids)
		for _, stat in ipairs(ids) do
			lines[#lines + 1] = {
				text = stat,
				undescribed = true,
				unsupported = not ((statSet.statMap and statSet.statMap[stat]) or build.data.skillStatMap[stat]),
				altQuality = altStats[stat] == true,
			}
		end
		return lines
	end
	local descriptions, lineMap = build.data.describeStats(stats, statSet.statDescriptionScope, quality)
	for _, description in ipairs(descriptions) do
		local stat = lineMap[description] or statName
		local understood = stat and ((statSet.statMap and statSet.statMap[stat]) or build.data.skillStatMap[stat])
		lines[#lines + 1] = {
			text = clean(description),
			unsupported = not understood,
			altQuality = stat ~= nil and altStats[stat] == true,
		}
	end
	return lines
end

local function effectStatSets(result, effect, instance, includeAltQuality, mergedEffect)
	local altStats = { }
	if includeAltQuality then
		for _, stat in ipairs(effect.altQualityStats or { }) do altStats[stat[1]] = true end
	end
	if isPoE2 then
		for _, statSet in ipairs(effect.statSets or { }) do
			local values = statSet.levels[instance.level] or statSet.levels[1]
			if values then
				local stats = calcLib.buildSkillInstanceStats(instance, effect, statSet, includeAltQuality)
				result[#result + 1] = support.object({
					label = clean(statSet.label ~= "" and statSet.label or effect.name),
					critChance = values.critChance,
					attackDamagePct = values.baseMultiplier and 100 * values.baseMultiplier,
					stats = statLines(stats, statSet, altStats),
				})
			end
		end
	elseif effect.stats and effect.levels and effect.levels[instance.level] then
		local stats = calcLib.buildSkillInstanceStats(instance, effect)
		if mergedEffect and mergedEffect.stats and mergedEffect.levels and mergedEffect.levels[instance.level] then
			for stat, value in pairs(calcLib.buildSkillInstanceStats(instance, mergedEffect)) do
				stats[stat] = (stats[stat] or 0) + value
			end
		end
		result[#result + 1] = support.object({
			label = clean(effect.name),
			stats = statLines(stats, effect, altStats),
		})
	end
end

-- SkillsTab presents the quality preview at 20%, independently of the socketed gem's quality.
local function qualityLines(result, effect, qualityStats, alternate)
	for _, quality in ipairs(qualityStats or { }) do
		local name, value = quality[1], quality[2]
		local statSet = isPoE2 and effect.statSets and
			(effect.statSets[((quality[3] or { })[1] or 0) + 1] or effect.statSets[1]) or effect
		if name and type(value) == "number" and statSet then
			for _, line in ipairs(statLines({ [name] = 20 * value }, statSet, { [name] = alternate }, true, name)) do
				result[#result + 1] = line
			end
		end
	end
end

local function displayFor(gem, effect, activeByGem)
	local active = activeByGem and activeByGem[gem]
	local display = active and active[effect] or gem.displayEffect or gem
	if display.level and display.quality then return display end
	-- Granted skills and old disabled XML instances may not have quality populated.
	local instance = copyTable(display, true)
	instance.level = instance.level or gem.level or 1
	instance.quality = instance.quality or gem.quality or 0
	return instance
end

local function describeEffect(gem, effect, display, includeAltQuality, mergedEffect, includeAltQualityPreview)
	local dataRow = gem.gemData
	local isGem = gems.isSocketed(gem)
	local level = gem.level or display.level
	local quality = gem.quality or 0
	local levelSources, qualitySources = bonuses(gem, display)
	local statSets, qualityStats, altQualityStats, flavourText = support.array(), support.array(), support.array(), support.array()
	effectStatSets(statSets, effect, display, includeAltQuality, mergedEffect)
	qualityLines(qualityStats, effect, effect.qualityStats, false)
	-- PoE 2 젬링 리저네어 추가 퀄리티 효과: 빌드 활성화 또는 DB/미리보기 요청 시 별도 필드로 제공한다.
	if isPoE2 and (includeAltQuality or includeAltQualityPreview) then
		qualityLines(altQualityStats, effect, effect.altQualityStats, true)
	end
	if mergedEffect then qualityLines(qualityStats, mergedEffect, mergedEffect.qualityStats, false) end
	for _, line in ipairs(effect.flavourText or { }) do flavourText[#flavourText + 1] = clean(line) end
	local family = dataRow and dataRow.gemFamily or effect.gemFamily
	if type(family) == "string" then family = { family } end
	return support.object({
		name = clean(effect.name),
		isGem = isGem,
		gemType = isGem and (dataRow.gemType or (effect.support and "Support Gem" or "Skill Gem")) or "Granted Skill",
		support = effect.support == true,
		color = gems.socketColor(effect),
		isLineage = effect.isLineage == true,
		exceptional = dataRow ~= nil and gems.isExceptional(dataRow),
		vaal = effect.skillTypes and effect.skillTypes[SkillType.Vaal] == true or false,
		legacy = effect.legacy == true,
		corrupted = gem.corrupted == true or display.corrupted == true,
		tier = dataRow and dataRow.Tier,
		tagString = dataRow and clean(dataRow.tagString),
		gemFamily = type(family) == "table" and support.array({ unpack(family) }) or nil,
		level = level,
		effectiveLevel = display.level,
		maxLevel = isGem and effect.levels and effect.levels[dataRow.naturalMaxLevel] and dataRow.naturalMaxLevel or nil,
		levelSources = levelSources,
		quality = quality,
		effectiveQuality = display.quality,
		qualitySources = qualitySources,
		properties = effectProperties(effect, gem, display.level),
		requirements = isGem and requirements(effect, dataRow, level) or nil,
		description = clean(effect.description),
		statSets = statSets,
		qualityStats = qualityStats,
		altQualityStats = #altQualityStats > 0 and altQualityStats or nil,
		secondary = support.null,
		flavourText = flavourText,
	})
end

function M.describe(gem, activeByGem, opts)
	local gemData = gem.gemData
	local effect = gemData and gemData.grantedEffect or gem.grantedEffect
	if not effect then return end
	local env = build.calcsTab.mainEnv
	local includeAltQuality = isPoE2 and env.modDB:Flag(nil, "GemlingQuality") or false
	local includeAltQualityPreview = isPoE2 and type(opts) == "table" and opts.includeAltQualityPreview == true or false
	local secondary = gemData and gemData.secondaryGrantedEffect
	local merged = not isPoE2 and secondary and secondary.support and not gemData.secondaryEffectName and secondary or nil
	local result = describeEffect(gem, effect, displayFor(gem, effect, activeByGem), includeAltQuality, merged, includeAltQualityPreview)
	if gemData then
		result.name = clean(gemData.name)
		if not isPoE2 and secondary and not merged then
			result.secondary = describeEffect(gem, secondary, displayFor(gem, secondary, activeByGem), false, nil, false)
			result.secondary.name = clean(gemData.secondaryEffectName) or result.secondary.name
		elseif isPoE2 then
			for _, additional in ipairs(gemData.additionalGrantedEffects or { }) do
				local display = displayFor(gem, additional, activeByGem)
				if not additional.support and result.secondary == support.null then
					result.secondary = describeEffect(gem, additional, display, includeAltQuality, nil, includeAltQualityPreview)
				else
					effectStatSets(result.statSets, additional, display, includeAltQuality)
					qualityLines(result.qualityStats, additional, additional.qualityStats, false)
					if includeAltQuality or includeAltQualityPreview then
						local extraAlt = support.array()
						qualityLines(extraAlt, additional, additional.altQualityStats, true)
						if #extraAlt > 0 then
							result.altQualityStats = result.altQualityStats or support.array()
							for _, line in ipairs(extraAlt) do
								result.altQualityStats[#result.altQualityStats + 1] = line
							end
						end
					end
				end
			end
		end
	end
	return result
end

function M.preview(params)
	local name = support.required(params, "name", "string")
	local isSupport = support.optional(params, "support", "boolean")
	local gemData = gems.find(name, isSupport)
	local effect = gemData.grantedEffect
	if isSupport ~= nil and (effect.support == true) ~= isSupport then
		support.fail("invalid_argument", "gem '" .. gemData.name .. "' does not match the requested gem type")
	end
	local level = support.optional(params, "level", "number")
	local quality = support.optional(params, "quality", "number", 0)
	if not level then
		level = gemData.naturalMaxLevel
		-- The native table sometimes provides a single fixed level for a granted skill listed in the catalogue.
		if not level or not effect.levels[level] then
			level = nil
			for candidate in pairs(effect.levels) do
				if type(candidate) == "number" and (not level or candidate < level) then level = candidate end
			end
		end
	end
	if not level or level < 1 or level ~= math.floor(level) or not effect.levels[level] then
		support.fail("invalid_argument", "gem '" .. gemData.name .. "' has no data for level " .. tostring(level))
	end
	if quality < 0 or quality ~= math.floor(quality) or quality == math.huge then
		support.fail("invalid_argument", "gem quality must be a non-negative whole number")
	end
	local includeAltQualityPreview = support.optional(params, "includeAltQualityPreview", "boolean")
	if includeAltQualityPreview == nil then
		includeAltQualityPreview = isPoE2
	end
	return M.describe(
		{ gemData = gemData, nameSpec = gemData.name, level = level, quality = quality },
		nil,
		{ includeAltQualityPreview = includeAltQualityPreview }
	)
end

return M
