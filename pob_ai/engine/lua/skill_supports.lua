-- Support eligibility and applied supports for the current native calculation.
local support = require("pob_ai.support")
local gems = require("pob_ai.gems")

local M = { }
local isPoE2 = support.isPoE2
local catalogue
local activeList

local function socketedEffect(instance)
	return instance.grantedEffect or (instance.gemData and instance.gemData.grantedEffect)
end

local function gemDisplayName(instance, effect)
	return (instance.gemData and instance.gemData.name) or (effect and effect.name) or instance.nameSpec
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
			if effect.support and gems.offered(gemData) then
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

-- 메타·트리거 스킬 및 PoE1 다중 액티브 그룹에 연결할 수 있는 액티브 젬 카탈로그를 1회 캐시한다.
local function activeCatalogue()
	if not activeList then
		activeList = { }
		for _, gemData in pairs(data.gems) do
			local effect = gemData.grantedEffect
			-- PoE2는 각인(engrave) 가능한 Tier > 0 스킬 젬만 실제 소켓에 장착할 수 있다.
			local engravable = (not isPoE2) or ((gemData.Tier or 0) > 0)
			if effect and not effect.support and not effect.fromItem and not effect.fromTree and engravable and gems.offered(gemData) then
				local metadata = gems.describe(gemData, false, false)
				activeList[#activeList + 1] = {
					effect = effect,
					gemData = gemData,
					metadata = {
						name = metadata.name,
						color = metadata.color,
						support = false,
						tags = metadata.tags,
						description = metadata.description or support.null,
						gemFamily = support.array({ unpack(effect.gemFamily or { }) }),
						isLineage = false,
						tier = gemData.Tier or support.null,
					},
				}
			end
		end
		table.sort(activeList, function(a, b) return a.metadata.name < b.metadata.name end)
	end
	return activeList
end

-- 소켓 그룹 내 메타 스킬의 내장 보조 효과(PoE2 additionalGrantedEffects / PoE1 grantedEffectList·secondaryGrantedEffect)와 트리거/일반 보조 효과를 수집한다.
local function groupActiveLinkContext(group, replaceIndex)
	local metaEffects = { }
	local metaNames = support.array()
	local metaSeen = { }
	local socketedActives = { }
	local socketedSupports = { }
	local function addMeta(supEffect, gemName)
		metaEffects[#metaEffects + 1] = supEffect
		if gemName and not metaSeen[gemName] then
			metaSeen[gemName] = true
			metaNames[#metaNames + 1] = gemName
		end
	end
	for index, instance in ipairs(group.gemList) do
		if index ~= replaceIndex and instance.enabled ~= false then
			local effect = socketedEffect(instance)
			local name = gemDisplayName(instance, effect)
			local secondarySupports = { }
			local seenEffect = { }
			local function collectExtra(list)
				if type(list) ~= "table" then return end
				for _, extra in ipairs(list) do
					if extra and extra ~= effect and extra.support and not seenEffect[extra] then
						seenEffect[extra] = true
						secondarySupports[#secondarySupports + 1] = extra
					end
				end
			end
			if instance.gemData then
				-- PoE2는 additionalGrantedEffects, PoE1은 grantedEffectList/secondaryGrantedEffect에 보조 효과를 보관한다.
				collectExtra(instance.gemData.additionalGrantedEffects)
				collectExtra(instance.gemData.grantedEffectList)
				if instance.gemData.secondaryGrantedEffect then
					collectExtra({ instance.gemData.secondaryGrantedEffect })
				end
			end
			if effect and effect.additionalGrantedEffects then
				collectExtra(effect.additionalGrantedEffects)
			end
			if effect then
				if effect.support then
					socketedSupports[#socketedSupports + 1] = effect
					-- PoE1 트리거 보조(Mark On Hit, CWDT) 및 2중 보조(Hextouch, Cast On Critical Strike 등)는 운반/발동 효과를 모두 메타 목록에 포함한다.
					if not isPoE2 and (effect.isTrigger or #secondarySupports > 0) then
						addMeta(effect, name)
					end
				elseif name then
					socketedActives[name] = true
				end
			end
			for _, addEffect in ipairs(secondarySupports) do
				socketedSupports[#socketedSupports + 1] = addEffect
				addMeta(addEffect, name)
			end
		end
	end
	return metaEffects, metaNames, socketedActives, socketedSupports
end

-- 후보 액티브 젬(징표·저주·주문·공격 등)이 그룹의 메타/보조 효과와 네이티브 규칙상 호환되는지 판정한다.
local function activeCanBeSupportedBy(candidate, supportEffects, player)
	local grantedList = (candidate.gemData and candidate.gemData.grantedEffectList) or { candidate.effect }
	for _, activeEff in ipairs(grantedList) do
		if activeEff and not activeEff.support then
			local probeSkill = {
				actor = player,
				activeEffect = {
					grantedEffect = activeEff,
					gemData = candidate.gemData,
					level = 1,
					quality = 0,
				},
				skillTypes = activeEff.skillTypes or { },
				skillFlags = { },
			}
			for _, supEffect in ipairs(supportEffects) do
				if calcLib.canGrantedEffectSupportActiveSkill(supEffect, probeSkill) then
					return true
				end
			end
		end
	end
	return false
end

local function compatibleActivesForGroup(group, mainEnv, replaceIndex)
	-- 부여 그룹(group.source)은 PoE2 메타 부여 스킬(예: Called Shots)의 2번 이상 슬롯에 한해
	-- 메타 보조 효과가 실제로 허용하는 액티브 대상 스킬만 연결을 허용한다.
	if group.source then
		if not isPoE2 or group.noSupports or replaceIndex == 1 then
			return false, support.array(), support.array()
		end
	end
	local metaEffects, metaNames, socketedActives, socketedSupports = groupActiveLinkContext(group, replaceIndex)
	local accepts = #metaEffects > 0 or (not isPoE2 and not group.source)
	local entries = support.array()
	if not accepts then
		return false, metaNames, entries
	end
	local checkEffects = #metaEffects > 0 and metaEffects or socketedSupports
	local conflicts = { }
	for _, candidate in ipairs(activeCatalogue()) do
		local reason
		if socketedActives[candidate.metadata.name] then
			reason = "already_socketed"
		elseif #checkEffects > 0 and not activeCanBeSupportedBy(candidate, checkEffects, mainEnv.player) then
			reason = "incompatible"
		end
		local entry = copyTable(candidate.metadata, true)
		entry.compatible = reason == nil
		entry.reason = reason or support.null
		local bucket = reason and conflicts or entries
		bucket[#bucket + 1] = entry
	end
	for _, entry in ipairs(conflicts) do
		entries[#entries + 1] = entry
	end
	return true, metaNames, entries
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
		-- 보조 젬뿐 아니라 2번 이상 슬롯에 연결된 액티브(징표·저주·트리거 스킬) 교체도 허용한다.
		if not effect or (not effect.support and replaceIndex < 2) then
			support.fail("invalid_argument", "replaceIndex must identify a support or linked gem in group " .. groupIndex)
		end
	end

	local mainEnv = build.calcsTab.mainEnv
	local context = M.context(mainEnv)
	local activeSkills = context.activeByGroup[group]
	local result = {
		groupIndex = groupIndex,
		activeSkillName = support.null,
		supports = support.array(),
		acceptsActiveGems = false,
		metaSupports = support.array(),
		compatibleActives = support.array(),
	}
	if activeSkills then
		local active = selectedActiveSkill(mainEnv.player, group, activeSkills)
		result.activeSkillName = active.activeEffect.grantedEffect.name
	end
	if group.noSupports or (not isPoE2 and group.source) then
		result.reason = "no_support_sockets"
		return result
	end

	-- 메타 스킬(예: Blasphemy, Cast on Critical 등)은 주 계산 대상 액티브가 비어 있어도 연결 가능한 액티브/징표/저주를 반환해야 한다.
	local acceptsActives, metaNames, compatActives = compatibleActivesForGroup(group, mainEnv, replaceIndex)
	result.acceptsActiveGems = acceptsActives
	result.metaSupports = metaNames
	result.compatibleActives = compatActives

	if not activeSkills then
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
