-- pob_ai engine bridge commands: skills.*
-- Socket groups (linked gems) of the active skill set.
local support = require("pob_ai.support")
local gems = require("pob_ai.gems")

local commands = { }

local function grantedBy(group, gem)
	if group.sourceNode then
		return group.sourceNode.id, nil
	elseif group.sourceItem then
		return nil, group.slot
	end
	-- 폭발 그룹은 여러 출처를 합치므로 젬마다 실제로 부여한 패시브나 장비를 확인한다.
	local source = gem.explodeSource
	if source then
		if build.spec.allocNodes[source.id] == source then
			return source.id, nil
		end
		for _, slot in ipairs(build.itemsTab.orderedSlots) do
			if build.itemsTab.items[slot.selItemId] == source then
				return nil, slot.slotName
			end
		end
	end
end

local function describeGroups()
	local groups = support.array()
	for index, socketGroup in ipairs(build.skillsTab.socketGroupList) do
		local entries = support.array()
		for _, gemInstance in ipairs(socketGroup.gemList) do
			local grantedEffect = gemInstance.grantedEffect or (gemInstance.gemData and gemInstance.gemData.grantedEffect)
			local passive, slot = grantedBy(socketGroup, gemInstance)
			entries[#entries + 1] = {
				-- Skills granted by items and passives have no gem; PoB only fills in their nameSpec on load.
				name = (gemInstance.gemData and gemInstance.gemData.name) or (grantedEffect and grantedEffect.name) or gemInstance.nameSpec,
				level = gemInstance.level,
				quality = gemInstance.quality,
				skillPart = gemInstance.skillPart,
				enabled = gemInstance.enabled ~= false,
				count = gemInstance.count or 1,
				support = grantedEffect and grantedEffect.support and true or false,
				exceptional = gemInstance.gemData and gems.isExceptional(gemInstance.gemData) or nil,
				sourcePassive = passive,
				sourceSlot = slot,
				error = gemInstance.errMsg and StripEscapes(gemInstance.errMsg) or nil,
			}
		end
		groups[#groups + 1] = {
			index = index,
			label = socketGroup.label,
			slot = socketGroup.slot,
			enabled = socketGroup.enabled ~= false,
			includeInFullDPS = socketGroup.includeInFullDPS == true,
			-- PoB reads a missing index as 1 (CalcSetup) and only writes it down when the build is loaded.
			mainActiveSkill = socketGroup.mainActiveSkill or 1,
			-- Set for groups PoB creates itself from items and passives; those are not editable.
			source = socketGroup.source,
			gems = entries,
		}
	end
	-- 비활성 무기 세트와 꺼진 젬은 실제로 계산된 스킬 목록에서 제외된다.
	local activeGolems = 0
	for _, skill in ipairs(build.calcsTab.mainEnv.player.activeSkillList) do
		if skill.skillTypes[SkillType.Golem] and not skill.skillFlags.disable then
			activeGolems = activeGolems + (skill.activeEffect.srcInstance.count or 1)
		end
	end
	return support.object({
		mainSocketGroup = build.mainSocketGroup, groups = groups, activeGolems = activeGolems,
		ignoreAttributeRequirements = build.calcsTab.mainEnv.player.modDB:Flag(nil, "IgnoreAttributeRequirements") and true or false,
	})
end

--- The gems of PoB's database, as its gem dropdown offers them. `support` narrows the list to
--- support gems (true) or skill gems (false).
commands["skills.gems"] = function(params)
	local wanted = support.optional(params, "support", "boolean")
	local listed = support.array()
	for _, gem in ipairs(gems.list(support.optional(params, "types", "boolean", false), support.optional(params, "requirements", "boolean", false))) do
		if wanted == nil or gem.support == wanted then
			listed[#listed + 1] = gem
		end
	end
	return support.object({ gems = listed })
end

--- The socket groups of the active skill set, including the ones PoB derives from items.
commands["skills.get"] = function(params)
	support.requireBuild()
	local result = describeGroups()
	if support.optional(params, "appliedSupports", "boolean", false) then
		local player = build.calcsTab.mainEnv.player
		local main = player.mainSkill
		local flags = main.skillFlags
		if flags.selfCast and not (flags.disable or flags.triggered or main.triggeredBy or flags.brand or flags.minion or main.skillTypes[SkillType.Vaal]) then
			if flags.spell then result.mainDelivery = "spell"
			elseif flags.attack and player.weaponData1.type == "Bow" then result.mainDelivery = "bow" end
		end
		-- 아이템이 부여했거나 다른 그룹에 배치한 토템도 같은 소환 한도를 쓴다.
		local activeGroups = { }
		for _, skill in ipairs(player.activeSkillList) do
			if skill.socketGroup and skill.skillFlags.totem and not skill.skillFlags.disable then
				activeGroups[skill.socketGroup] = true
			end
		end
		result.activeTotemGroups = support.array()
		for index, group in ipairs(build.skillsTab.socketGroupList) do
			if activeGroups[group] then table.insert(result.activeTotemGroups, index) end
		end
		-- 실제 주 스킬에 적용된 보조 효과를 장착한 젬 이름으로 돌려준다.
		result.appliedSupports = support.array()
		for _, effect in ipairs(build.calcsTab.mainEnv.player.mainSkill.effectList or { }) do
			if effect.grantedEffect.support and effect.srcInstance and effect.srcInstance.gemData then
				table.insert(result.appliedSupports, effect.srcInstance.gemData.name)
			end
		end
	end
	return result
end

-- 그룹의 반입 설정과 젬을 보존하면서 계산할 주 스킬과 Full DPS 체크를 바꾼다.
commands["skills.select_group"] = function(params)
	support.requireBuild()
	local index = support.integer(support.required(params, "group", "number"), "group")
	local group = build.skillsTab.socketGroupList[index]
	if not group then support.fail("invalid_argument", "unknown socket group " .. index) end
	local include = support.optional(params, "includeInFullDPS", "boolean")
	if include ~= nil then group.includeInFullDPS = include end
	build.mainSocketGroup = index
	build.modFlag = true
	support.rebuild(group)
	return describeGroups()
end

--- Replace all socket groups. Each group: {label?, slot?, enabled?, includeInFullDPS?, mainActiveSkill?,
--- gems: [{name, level?, quality?, enabled?, count?}]}. `mainSocketGroup` (1-based) picks the main skill.
commands["skills.set"] = function(params)
	support.requireBuild()
	local groupSpecs = support.list(params, "groups")
	local socketGroups = { }
	for index, groupSpec in ipairs(groupSpecs) do
		socketGroups[index] = gems.group(groupSpec, index)
	end
	local mainSocketGroup = support.integer(support.optional(params, "mainSocketGroup", "number", 1), "mainSocketGroup")
	if mainSocketGroup < 1 or (#socketGroups > 0 and mainSocketGroup > #socketGroups) then
		support.fail("invalid_argument", "mainSocketGroup must be between 1 and " .. math.max(#socketGroups, 1))
	end

	local skillsTab = build.skillsTab
	-- The list object is shared with the active skill set, so it is refilled rather than replaced.
	wipeTable(skillsTab.socketGroupList)
	for index, socketGroup in ipairs(socketGroups) do
		skillsTab.socketGroupList[index] = socketGroup
	end
	skillsTab:SetDisplayGroup(socketGroups[1])
	build.mainSocketGroup = mainSocketGroup
	build.modFlag = true
	support.rebuild()
	return describeGroups()
end

-- 기존 그룹의 스킬 단계와 소환수 선택을 유지한다. 새 그룹은 전부 검증한 후에 붙인다.
commands["skills.add_groups"] = function(params)
	support.requireBuild()
	local groups = build.skillsTab.socketGroupList
	local selected = groups[build.mainSocketGroup]
	local effect = build.calcsTab.mainEnv.player.mainSkill.activeEffect
	local added = { }
	for index, spec in ipairs(support.list(params, "groups")) do
		added[index] = gems.group(spec, #groups + index)
	end
	for _, group in ipairs(added) do
		groups[#groups + 1] = group
	end
	build.modFlag = true
	support.rebuild(selected, effect)
	return describeGroups()
end

--- 다른 소켓 그룹과 반입한 젬의 스킬 단계 및 소환수 선택을 그대로 두고 한 자리만 바꾼다.
commands["skills.change_gem"] = function(params)
	support.requireBuild()
	local change = gems.change(params, "skills.change_gem")
	return gems.withChange(change, function()
		build.modFlag = true
		support.rebuild()
		return describeGroups()
	end, true)
end

return commands
