-- Support eligibility and applied supports for the current native calculation.
local support = require("pob_ai.support")
local gems = require("pob_ai.gems")

local M = { }
local isPoE2 = tostring(liveTargetVersion or ""):match("^0_") ~= nil
local catalogue

local function socketedEffect(instance)
	return instance.grantedEffect or (instance.gemData and instance.gemData.grantedEffect)
end

local function lineageName(instance)
	local gemData = instance.gemData
	local effect = gemData and gemData.grantedEffect
	if instance.enabled and effect and effect.support and effect.isLineage then
		return gemData.name
	end
end

--- Index evaluated skills and their applied support instances by native socket group.
function M.context(mainEnv)
	local result = { activeByGroup = { }, appliedByGroup = { } }
	for _, skill in ipairs(mainEnv.player.activeSkillList) do
		local group = skill.socketGroup
		if group and group.enabled and not gems.mainEnvFlags(skill).disable then
			local active = result.activeByGroup[group]
			local applied = result.appliedByGroup[group]
			if not active then
				active, applied = { }, { }
				result.activeByGroup[group], result.appliedByGroup[group] = active, applied
			end
			active[#active + 1] = skill
			for _, effect in ipairs(skill.effectList) do
				if effect.srcInstance and effect.grantedEffect.support then
					applied[effect.srcInstance] = true
				end
			end
		end
	end
	if isPoE2 then
		-- Match SkillsTab:UpdateGlobalGemCountAssignments. CalcPerform limits each name separately.
		result.lineageCounts = { }
		result.usedLineageCount = 0
		for _, group in ipairs(build.skillsTab.socketGroupList) do
			if group.enabled then
				for _, instance in ipairs(group.gemList) do
					local name = lineageName(instance)
					if name then
						result.lineageCounts[name] = (result.lineageCounts[name] or 0) + 1
						result.usedLineageCount = result.usedLineageCount + 1
					end
				end
			end
		end
	end
	return result
end

local function supportCatalogue()
	if not catalogue then
		catalogue = { }
		for _, gemData in pairs(data.gems) do
			local effect = gemData.grantedEffect
			if effect.support and not effect.hideFromGemList then
				local metadata = gems.describe(gemData, false, false)
				catalogue[#catalogue + 1] = { effect = effect, metadata = {
					name = metadata.name,
					color = metadata.color,
					support = true,
					tags = metadata.tags,
					description = metadata.description or support.null,
					gemFamily = support.array({ unpack(effect.gemFamily or { }) }),
					isLineage = effect.isLineage == true,
					tier = gemData.Tier or support.null,
				} }
			end
		end
		table.sort(catalogue, function(a, b) return a.metadata.name < b.metadata.name end)
	end
	return catalogue
end

local function socketConflicts(group, replaceIndex)
	local names, families = { }, { }
	for index, instance in ipairs(group.gemList) do
		local effect = socketedEffect(instance)
		if index ~= replaceIndex and effect and effect.support then
			names[(instance.gemData and instance.gemData.name) or effect.name] = true
			for _, family in ipairs(effect.gemFamily or { }) do
				families[family] = true
			end
		end
	end
	return names, families
end

local function incompatibility(candidate, activeSkills, names, families, lineageCounts, maxLineageCount, replacingLineage)
	local canSupport = false
	for _, skill in ipairs(activeSkills) do
		if calcLib.canGrantedEffectSupportActiveSkill(candidate.effect, skill) then
			canSupport = true
			break
		end
	end
	if not canSupport then
		return "incompatible"
	end
	local metadata = candidate.metadata
	if names[metadata.name] then
		return "already_socketed"
	end
	for _, family in ipairs(metadata.gemFamily) do
		if families[family] then
			return "same_family"
		end
	end
	if metadata.isLineage then
		local count = lineageCounts[metadata.name] or 0
		if replacingLineage == metadata.name then
			count = count - 1
		end
		if count >= maxLineageCount then
			return "lineage_limit"
		end
	end
end

local function selectedActiveSkill(player, group, activeSkills)
	for _, skill in ipairs(activeSkills) do
		if player.mainSkill == skill then
			return skill
		end
	end
	-- PoB's selection indexes the group before skills with disabled calculations are filtered out.
	local index = group.mainActiveSkill or 1
	for _, skill in ipairs(player.activeSkillList) do
		if skill.socketGroup == group then
			index = index - 1
			if index == 0 then
				if not gems.mainEnvFlags(skill).disable then
					return skill
				end
				break
			end
		end
	end
	return activeSkills[1]
end

function M.compatible(params)
	local groupIndex = support.integer(support.required(params, "group", "number"), "group")
	local group = build.skillsTab.socketGroupList[groupIndex]
	if not group then
		support.fail("invalid_argument", "unknown socket group " .. groupIndex)
	end
	local replaceIndex = support.optional(params, "replaceIndex", "number")
	local replacing
	if replaceIndex then
		replaceIndex = support.integer(replaceIndex, "replaceIndex")
		replacing = group.gemList[replaceIndex]
		local effect = replacing and socketedEffect(replacing)
		if not (effect and effect.support) then
			support.fail("invalid_argument", "replaceIndex must identify a support gem in group " .. groupIndex)
		end
	end

	local mainEnv = build.calcsTab.mainEnv
	local context = M.context(mainEnv)
	local activeSkills = context.activeByGroup[group]
	local result = { groupIndex = groupIndex, activeSkillName = support.null, supports = support.array() }
	if activeSkills then
		local active = selectedActiveSkill(mainEnv.player, group, activeSkills)
		result.activeSkillName = active.activeEffect.grantedEffect.name
	end
	if group.noSupports or (not isPoE2 and group.source) then
		result.reason = "no_support_sockets"
		return result
	elseif not activeSkills then
		result.reason = "no_active_skill"
		return result
	end

	local names, families = socketConflicts(group, replaceIndex)
	local maxLineageCount = isPoE2 and mainEnv.player.modDB:Sum("BASE", nil, "MaxLineageCount") or 0
	local replacingLineage = replacing and lineageName(replacing)
	local conflicts = { }
	for _, candidate in ipairs(supportCatalogue()) do
		local reason = incompatibility(candidate, activeSkills, names, families, context.lineageCounts, maxLineageCount, replacingLineage)
		local entry = copyTable(candidate.metadata, true)
		entry.compatible = reason == nil
		entry.reason = reason or support.null
		local entries = reason and conflicts or result.supports
		entries[#entries + 1] = entry
	end
	for _, entry in ipairs(conflicts) do
		result.supports[#result.supports + 1] = entry
	end
	return result
end

return M
