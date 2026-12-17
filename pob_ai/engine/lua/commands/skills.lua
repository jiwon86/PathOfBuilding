-- pob_ai engine bridge commands: skills.*
-- Socket groups (linked gems) of the active skill set.
local support = require("pob_ai.support")
local gems = require("pob_ai.gems")
local gemTooltip = require("pob_ai.gem_tooltip")
local skillSupports = require("pob_ai.skill_supports")

local commands = { }

--- Classify catalogue support gems against the selected group without rebuilding the character.
commands["skills.compatible_supports"] = function(params)
	support.requireBuild()
	return skillSupports.compatible(params)
end

local function grantedBy(group, gemIndex)
	if group.sourceNode then
		return group.sourceNode.id, nil
	elseif group.sourceItem then
		return nil, group.slot
	end
	-- PoB는 현재 출처 순서로 젬을 만들지만, 재사용한 젬은 이전 패시브 객체를 가리킬 수 있다.
	local source = group.explodeSources and group.explodeSources[gemIndex]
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

local function groupWeaponSets(group)
	if not support.isPoE2 then return nil end
	local sets = build.skillsTab:GetSocketGroupWeaponSets(group)
	return support.object({
		configured = support.array(sets.configured),
		effective = support.array(sets.effective),
		active = sets.active or support.null,
		locked = sets.locked,
		inactiveReason = sets.inactiveReason,
	})
end

local function describeGroups(includeTooltips, includeSupportState)
	local mainEnv = build.calcsTab.mainEnv
	local supportState = includeSupportState and skillSupports.context(mainEnv)
	local activeByGem = { }
	if includeTooltips then
		for _, skill in ipairs(mainEnv.player.activeSkillList) do
			local effect = skill.activeEffect
			local instance = effect and effect.srcInstance
			if instance and effect.grantedEffect then
				local effects = activeByGem[instance] or { }
				effects[effect.grantedEffect] = effect
				activeByGem[instance] = effects
			end
		end
	end
	local groups = support.array()
	for index, socketGroup in ipairs(build.skillsTab.socketGroupList) do
		local entries = support.array()
		local active = supportState and supportState.activeByGroup[socketGroup]
		local applied = supportState and supportState.appliedByGroup[socketGroup]
		for gemIndex, gemInstance in ipairs(socketGroup.gemList) do
			local grantedEffect = gemInstance.grantedEffect or (gemInstance.gemData and gemInstance.gemData.grantedEffect)
			local socketed = gems.isSocketed(gemInstance)
			local passive, slot = grantedBy(socketGroup, gemIndex)
			local entry = {
				-- Skills granted by items and passives have no gem; PoB only fills in their nameSpec on load.
				name = (gemInstance.gemData and gemInstance.gemData.name) or (grantedEffect and grantedEffect.name) or gemInstance.nameSpec,
				-- 같은 이름의 기본 공격과 부여 스킬은 실제 효과 ID로 구분한다.
				effectId = not socketed and grantedEffect and grantedEffect.id or nil,
				color = gems.socketColor(grantedEffect),
				level = gemInstance.level,
				quality = gemInstance.quality,
				skillPart = gemInstance.skillPart,
				enabled = gemInstance.enabled ~= false,
				count = gemInstance.count or 1,
				support = grantedEffect and grantedEffect.support and true or false,
				exceptional = gemInstance.gemData and gems.isExceptional(gemInstance.gemData) or nil,
				gemFamily = grantedEffect and grantedEffect.gemFamily and support.array({ unpack(grantedEffect.gemFamily) }) or nil,
				isLineage = grantedEffect and grantedEffect.isLineage and true or nil,
				sourcePassive = passive,
				sourceSlot = slot,
				error = gemInstance.errMsg and StripEscapes(gemInstance.errMsg) or nil,
			}
			if includeSupportState then
				if entry.support and entry.enabled and active and #active > 0 then
					-- Only an evaluated, enabled support can be marked as ineffective.
					entry.supported = applied ~= nil and applied[gemInstance] == true
				elseif grantedEffect and not entry.support and grantedEffect.parts then
					entry.parts = support.array()
					for _, part in ipairs(grantedEffect.parts) do
						entry.parts[#entry.parts + 1] = part.name
					end
				end
			end
			if includeTooltips then
				entry.isGem = socketed
				entry.tooltip = gemTooltip.describe(gemInstance, activeByGem)
			end
			entries[#entries + 1] = entry
		end
		groups[#groups + 1] = {
			index = index,
			label = socketGroup.label,
			slot = socketGroup.slot,
			enabled = socketGroup.enabled ~= false,
			includeInFullDPS = socketGroup.includeInFullDPS == true,
			-- PoB reads a missing index as 1 (CalcSetup) and only writes it down when the build is loaded.
			mainActiveSkill = socketGroup.mainActiveSkill or 1,
			-- The source owns the granted skill. PoB2 can socket supports on its group.
			source = socketGroup.source,
			noSupports = socketGroup.noSupports or nil,
			weaponSets = groupWeaponSets(socketGroup),
			gems = entries,
		}
	end
	-- 비활성 무기 세트와 꺼진 젬은 실제로 계산된 스킬 목록에서 제외된다.
	local activeGolems = 0
	for _, skill in ipairs(build.calcsTab.mainEnv.player.activeSkillList) do
		if skill.skillTypes[SkillType.Golem] and not gems.mainEnvFlags(skill).disable then
			activeGolems = activeGolems + (skill.activeEffect.srcInstance.count or 1)
		end
	end
	local modDB = mainEnv.modDB or mainEnv.player.modDB
	local maxLineageCount = modDB and modDB:Sum("BASE", nil, "MaxLineageCount") or 0
	local skillSlots = modDB and modDB:Sum("BASE", nil, "SkillSlots") or 0
	local usedSkillSlots = type(GlobalGemAssignments) == "table" and GlobalGemAssignments["GemGroupCount"] or nil
	return support.object({
		mainSocketGroup = build.mainSocketGroup, groups = groups, activeGolems = activeGolems,
		ignoreAttributeRequirements = mainEnv.player.modDB:Flag(nil, "IgnoreAttributeRequirements") and true or false,
		maxLineageCount = maxLineageCount > 0 and maxLineageCount or nil,
		usedLineageCount = supportState and supportState.usedLineageCount or nil,
		skillSlots = skillSlots > 0 and skillSlots or nil,
		usedSkillSlots = usedSkillSlots,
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
	local result = describeGroups(
		support.optional(params, "includeTooltips", "boolean", false),
		support.optional(params, "includeSupportState", "boolean", false)
	)
	if support.optional(params, "appliedSupports", "boolean", false) then
		local player = build.calcsTab.mainEnv.player
		local main = player.mainSkill
		local flags = gems.mainEnvFlags(main)
		if flags.selfCast and not (flags.disable or flags.triggered or main.triggeredBy or flags.brand or flags.minion or main.skillTypes[SkillType.Vaal]) then
			if flags.spell then result.mainDelivery = "spell"
			elseif flags.attack and player.weaponData1.type == "Bow" then result.mainDelivery = "bow" end
		end
		-- 아이템이 부여했거나 다른 그룹에 배치한 토템도 같은 소환 한도를 쓴다.
		local activeGroups = { }
		for _, skill in ipairs(player.activeSkillList) do
			local flags = gems.mainEnvFlags(skill)
			if skill.socketGroup and flags.totem and not flags.disable then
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

--- Preview the named catalogue gem at a level and quality without changing the build.
commands["skills.gem_tooltip"] = function(params)
	support.requireBuild()
	return gemTooltip.preview(params)
end

-- 그룹의 반입 설정과 젬을 보존하면서 계산할 주 스킬과 Full DPS 체크를 바꾼다.
commands["skills.select_group"] = function(params)
	support.requireBuild()
	local index = support.integer(support.required(params, "group", "number"), "group")
	local group = build.skillsTab.socketGroupList[index]
	if not group then support.fail("invalid_argument", "unknown socket group " .. index) end
	if support.isPoE2 and not build.skillsTab:GetSocketGroupWeaponSet(group) then
		support.fail("invalid_argument", "socket group " .. index .. " is assigned only to a locked weapon set")
	end
	local include = support.optional(params, "includeInFullDPS", "boolean")
	if include ~= nil then group.includeInFullDPS = include end
	build.mainSocketGroup = index
	build.modFlag = true
	support.rebuild(group)
	return describeGroups()
end

-- 사용자 그룹 하나의 지정만 바꾼다. 부여 스킬·항상 점유 스킬의 지정은 출처가 관리한다.
commands["skills.set_group_weapon_sets"] = function(params)
	support.requireBuild()
	if not support.isPoE2 then support.fail("invalid_argument", "skill group weapon sets require PoE 2") end
	local index = support.integer(support.required(params, "group", "number"), "group")
	local skillsTab = build.skillsTab
	local group = skillsTab.socketGroupList[index]
	if not group then support.fail("invalid_argument", "unknown socket group " .. index) end
	if skillsTab:GetSocketGroupWeaponSets(group).locked then
		support.fail("invalid_argument", "socket group " .. index .. " has a fixed weapon set assignment")
	end
	local set1, set2, set3 = group.set1, group.set2, group.set3
	local modFlag, mainGroup = build.modFlag, build.mainSocketGroup
	gems.configureWeaponSets(group, support.list(params, "weaponSets"))
	local ok, err = pcall(support.rebuild)
	if not ok then
		group.set1, group.set2, group.set3 = set1, set2, set3
		build.modFlag, build.mainSocketGroup = modFlag, mainGroup
		support.rebuild()
		error(err, 0)
	end
	build.modFlag = true
	skillsTab:AddUndoState()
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
	local change = gems.change(params, "skills.change_gem", support.optional(params, "patch", "boolean", false))
	return gems.withChange(change, function()
		build.modFlag = true
		support.rebuild()
		return describeGroups()
	end, true)
end

return commands
