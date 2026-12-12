-- PoE2의 계산 환경과 물리 장비 슬롯을 세 번째 무기 세트까지 확장한다.
local function patchSetCalculations(patch, setup)
	local anchor = 'local calcs = require("Modules.CalcBase")'
	patch(setup, anchor, anchor .. [=[

local weaponSets = require("pob_ai.poe2_weapon_set3")
local function effectiveWeaponSetCount(spec, override)
	-- 변경 미리보기에서는 실제 트리나 장비 선택을 바꾸지 않는다.
	if not override.addNodes and not override.removeNodes then
		return weaponSets.weaponSetCount(spec)
	end
	local unlock = spec.allocNodes[50042]
	if unlock and override.removeNodes and override.removeNodes[unlock] then
		unlock = nil
	end
	for node in pairs(override.addNodes or { }) do
		if node.id == 50042 then
			unlock = node
			break
		end
	end
	return weaponSets.isUnlocked(spec, { [50042] = unlock }) and 3 or 2
end

local function effectiveWeaponSet(build, group, count)
	return build.skillsTab:GetSocketGroupWeaponSet(group, count)
		or build.skillsTab:GetSocketGroupWeaponSet(nil, count)
end

local function isUsablePassive(env, node)
	local mode = node.allocMode or 0
	if mode > env.weaponSetCount then
		return false
	end
	return node.ascendancyName ~= "Master at Arms" or not weaponSets.isMastery(node)
		or (env.weaponSetCount == 3 and mode == env.weaponSet)
end

local function isPhysicalSlotInSet(env, slotName)
	local slot = slotName and env.build.itemsTab.slots[slotName]
	return not (slot and slot.weaponSet and slot.weaponSet ~= env.weaponSet)
end
]=])
	patch(setup, [=[
	if hasExplode then
		if modList:Flag(nil, "CanExplode") then
			t_insert(env.explodeSources, node)
]=], [=[
	if hasExplode and (env.weaponSetCount == 2 or (node.allocMode or 0) == 0 or node.allocMode == env.weaponSet) then
		if modList:Flag(nil, "CanExplode") then
			t_insert(env.explodeSources, node)
]=])
	patch(setup, [=[
	local mainSocketGroup = build.skillsTab.socketGroupList[env.mainSocketGroup]
	env.weaponSet = override.weaponSet or build.skillsTab:GetSocketGroupWeaponSet(mainSocketGroup)
]=], [=[
	local mainSocketGroup = build.skillsTab.socketGroupList[env.mainSocketGroup]
	env.weaponSetCount = effectiveWeaponSetCount(env.spec, override)
	local forcedWeaponSet = override.weaponSet
	if forcedWeaponSet and forcedWeaponSet > env.weaponSetCount then
		forcedWeaponSet = nil
	end
	env.weaponSet = forcedWeaponSet or effectiveWeaponSet(build, mainSocketGroup, env.weaponSetCount)
]=])
	patch(setup, [=[
		env.allocNodes = nodes
		for nodeId, node in pairs(env.allocNodes) do
			if node.isGrantedPassive and node.isFreeAllocate then
				env.allocNodes[nodeId] = nil
			end
		end
	end

	local nodesModsList = calcs.buildModListForNodeList(env, env.allocNodes, true, true)
]=], [=[
		env.allocNodes = nodes
		env.excludedWeaponNotables = 0
		env.excludedWeaponArmourNotables = 0
		for nodeId, node in pairs(env.allocNodes) do
			local unusable = not isUsablePassive(env, node)
			if unusable and node.type == "Notable" then
				env.excludedWeaponNotables = env.excludedWeaponNotables + 1
				if node.applyToArmour then
					env.excludedWeaponArmourNotables = env.excludedWeaponArmourNotables + 1
				end
			end
			if unusable or node.isGrantedPassive and node.isFreeAllocate then
				env.allocNodes[nodeId] = nil
			end
		end
	end
	-- 세트 밖 숙련은 직접 효과와 할당된 주요 노드 배율에서 모두 제외한다.
	if allocatedNotableCount and env.excludedWeaponNotables then
		allocatedNotableCount = allocatedNotableCount - env.excludedWeaponNotables
	end
	if allocatedSmithBodyArmourNodeCount and env.excludedWeaponArmourNotables then
		allocatedSmithBodyArmourNodeCount = allocatedSmithBodyArmourNodeCount - env.excludedWeaponArmourNotables
	end

	local nodesModsList = calcs.buildModListForNodeList(env, env.allocNodes, true, true)
]=])
	patch(setup, [=[
								or build.skillsTab:GetSocketGroupWeaponSet(socketGroup) == build.itemsTab.slots[grantedSkill.slotName].weaponSet) then
]=], [=[
								or build.skillsTab:GetSocketGroupWeaponSet(socketGroup, env.weaponSetCount) == build.itemsTab.slots[grantedSkill.slotName].weaponSet) then
]=])
	patch(setup, [=[
						if socketGroup.source ~= "Thorns" and socketGroup.enabled ~= false then
]=], [=[
						if socketGroup.source ~= "Thorns" and socketGroup.enabled ~= false
							and build.skillsTab:GetSocketGroupWeaponSet(socketGroup, env.weaponSetCount) then
]=])
	patch(setup, [=[
				local resolvedWeaponSet = build.skillsTab:GetSocketGroupWeaponSet(resolvedGroup)
]=], [=[
				local resolvedWeaponSet = effectiveWeaponSet(build, resolvedGroup, env.weaponSetCount)
]=])
	patch(setup, [=[
			group.usingSkillSet = build.skillsTab:GetSocketGroupWeaponSet(group)
]=], [=[
			group.usingSkillSet = build.skillsTab:GetSocketGroupWeaponSet(group, env.weaponSetCount)
]=])
	patch(setup, [=[
													if otherSocketGroup.slot and otherSocketGroup.slot == crossLinkedSupportSlot then
]=], [=[
													if weaponSets.logicalSlot(otherSocketGroup.slot) == crossLinkedSupportSlot
														and isPhysicalSlotInSet(env, otherSocketGroup.slot) then
]=])
	patch(setup, [=[
												for _, supportGroup in pairs(supportLists[crossLinkedSupportSlot]) do
													for _, supportEffect in ipairs(supportGroup) do
														addBestSupport(supportEffect, appliedSupportList, env.mode)
													end
												end
]=], [=[
												for sourceGroup, supportGroup in pairs(supportLists[crossLinkedSupportSlot]) do
													if isPhysicalSlotInSet(env, sourceGroup.slot) then
														for _, supportEffect in ipairs(supportGroup) do
															addBestSupport(supportEffect, appliedSupportList, env.mode)
														end
													end
												end
]=])
	patch(setup, [=[
				elseif not group.displaySkillList then
					group.displaySkillList = { }
				end
			elseif env.mode == "CALCS" and group.usingSkillSet == env.weaponSet then
				group.displaySkillListCalcs = socketGroupSkillList
			end

			-- Check for enabled energy blade to see if we need to regenerate everything.
			if not modDB.conditions["AffectedByEnergyBlade"] and group.enabled then
]=], [=[
				elseif not group.usingSkillSet or not group.displaySkillList then
					group.displaySkillList = { }
				end
			elseif env.mode == "CALCS" and (not group.usingSkillSet or group.usingSkillSet == env.weaponSet) then
				group.displaySkillListCalcs = socketGroupSkillList
			end

			-- Check for enabled energy blade to see if we need to regenerate everything.
			if not modDB.conditions["AffectedByEnergyBlade"] and group.enabled and group.usingSkillSet then
]=])
end

return function(patch, nativeSets)
	local setup = "Modules/CalcSetup.lua"
	local perform = "Modules/CalcPerform.lua"
	local activeSkill = "Modules/CalcActiveSkill.lua"
	local parser = "Modules/ModParser.lua"
	local calcBase = 'local calcs = require("Modules.CalcBase")'
	local calcBaseWithWeaponSets = calcBase .. '\nlocal weaponSets = require("pob_ai.poe2_weapon_set3")'
	patchSetCalculations(patch, setup)
	if nativeSets then return end
	for _, file in ipairs({ perform, activeSkill }) do
		patch(file, calcBase, calcBaseWithWeaponSets)
	end

	patch(parser, [=[
	["(%d+) passive skill points become weapon set skill points"] = function(num) return { mod("PassivePointsToWeaponSetPoints", "BASE", num) } end,
]=], [=[
	["(%d+) passive skill points become weapon set skill points"] = function(num) return { mod("PassivePointsToWeaponSetPoints", "BASE", num) } end,
	["martial weapons have (%d+)%% reduced attribute requirements"] = function(num) return { mod("GlobalWeaponAttributeRequirements", "INC", -num) } end,
]=])
	patch(parser, [=[
	["triple attribute requirements of martial weapons"] = function() return { mod("GlobalWeaponAttributeRequirements", "MORE", 200) } end,
]=], [=[
	["triple attribute requirements of martial weapons"] = function() return { mod("GlobalWeaponAttributeRequirements", "MORE", 200) } end,
	["gain an additional weapon set"] = { flag("AdditionalWeaponSet") },
	["select 1 free weapon mastery for each weapon set"] = { flag("FreeWeaponMasteryPerSet") },
]=])

	patch(setup, [=[
local defaultAttackSlots = {
	{ "Weapon 1", "Weapon 2" },
	{ "Weapon 1 Swap", "Weapon 2 Swap" },
}
]=], [=[
local defaultAttackSlots = {
	{ "Weapon 1", "Weapon 2" },
	{ "Weapon 1 Swap", "Weapon 2 Swap" },
	{ "Weapon 1 Set 3", "Weapon 2 Set 3" },
}
]=])
	patch(setup, [=[
local function replaceWeaponSetActiveSkills(targetEnv, sourceEnv, sourceSet)
	local replacements = { }
	for _, activeSkill in ipairs(sourceEnv.player.activeSkillList) do
]=], [=[
local function replaceWeaponSetActiveSkills(targetEnv, sourceSkills, sourceSet)
	local replacements = { }
	for _, activeSkill in ipairs(sourceSkills) do
]=])
	patch(setup, [=[
local grantedSkillGroupStateFields = { "label", "enabled", "includeInFullDPS", "groupCount", "set1", "set2", "mainActiveSkill", "mainActiveSkillCalcs" }
]=], [=[
local grantedSkillGroupStateFields = { "label", "enabled", "includeInFullDPS", "groupCount", "set1", "set2", "set3", "mainActiveSkill", "mainActiveSkillCalcs" }
]=])
	patch(setup, [=[
		or not (sourceSlot and sourceSlot.weaponSet) and (group.set1 == false or group.set2 == false)
]=], [=[
		or not (sourceSlot and sourceSlot.weaponSet) and (group.set1 == false or group.set2 == false
			or group.set3 ~= nil and group.set3 ~= (group.set1 ~= false and group.set2 ~= false))
]=])
	patch(setup, [=[
		for _, slot in pairs(build.itemsTab.orderedSlots) do
			local slotName = slot.slotName
			-- ignore item in Ring 3 if The Unseen Hand is not allocated
]=], [=[
		for _, slot in pairs(build.itemsTab.orderedSlots) do
			local slotName = slot.slotName
			if slot.weaponSet and slot.weaponSet > env.weaponSetCount then
				goto continue
			end
			-- ignore item in Ring 3 if The Unseen Hand is not allocated
]=])
	patch(setup, [=[
			local overrideTwoHand = override.repItem and override.repItem.base.type and not (env.data.weaponTypeInfo[override.repItem.base.type] or {}).oneHand
			if overrideTwoHand and override.repSlotName and override.repSlotName:match("^Weapon 1") and slotName:match("^Weapon 2") then
				local allowLordOfTheWilds = lordOfTheWilds and override.repItem.base.type == "Talisman" and item and item.base.type == "Sceptre" and item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC"
				local allowInstrumentsOfPower = instrumentsOfPower and override.repItem.base.type == "Staff" and item and item.base.type == "Focus"
				local allowGiantsBlood = giantsBlood and item and item.type ~= "Quiver" and (override.repItem.base.type == "Two Hand Sword" or override.repItem.base.type == "Two Hand Axe" or override.repItem.base.type == "Two Hand Mace")
				local allowArcaneArchery = weaponFlagState.arcaneArchery and override.repItem.base.type == "Bow" and item and item.base.type == "Wand"
				local allowQuiver = (override.repItem.base.type == "Bow" and item and item.base.type == "Quiver")
]=], [=[
			local overrideTwoHand = override.repItem and override.repItem.base.type and not (env.data.weaponTypeInfo[override.repItem.base.type] or {}).oneHand
			local parentSlot = slot.parentSlot or slot
			if overrideTwoHand and slot.weaponSet and parentSlot.slotName:match("^Weapon 2")
				and override.repSlotName == weaponSets.weaponSlot("Weapon 1", slot.weaponSet) then
				local offHand = slot.parentSlot and build.itemsTab.items[parentSlot.selItemId] or item
				local allowLordOfTheWilds = lordOfTheWilds and override.repItem.base.type == "Talisman" and offHand and offHand.base.type == "Sceptre" and offHand.rarity ~= "UNIQUE" and offHand.rarity ~= "RELIC"
				local allowInstrumentsOfPower = instrumentsOfPower and override.repItem.base.type == "Staff" and offHand and offHand.base.type == "Focus"
				local allowGiantsBlood = giantsBlood and offHand and offHand.type ~= "Quiver" and (override.repItem.base.type == "Two Hand Sword" or override.repItem.base.type == "Two Hand Axe" or override.repItem.base.type == "Two Hand Mace")
				local allowArcaneArchery = weaponFlagState.arcaneArchery and override.repItem.base.type == "Bow" and offHand and offHand.base.type == "Wand"
				local allowQuiver = (override.repItem.base.type == "Bow" and offHand and offHand.base.type == "Quiver")
]=])
	patch(setup, [=[
			if item and item.baseModList and item.baseModList:Flag(nil, "CanExplode") then
				t_insert(env.explodeSources, item)
			end

			if slot.weaponSet and slot.weaponSet ~= env.weaponSet then
				goto continue
			end
			if slot.weaponSet == 2 and env.weaponSet == 2 then
				slotName = slotName:gsub(" Swap","")
			end
]=], [=[
			if item and item.baseModList and item.baseModList:Flag(nil, "CanExplode")
				and (env.weaponSetCount == 2 or not slot.weaponSet or slot.weaponSet == env.weaponSet) then
				t_insert(env.explodeSources, item)
			end
			if slot.weaponSet and slot.weaponSet ~= env.weaponSet then
				goto continue
			end
			if slot.weaponSet then
				slotName = weaponSets.logicalSlot(slotName)
			end
]=])
	patch(setup, [=[
			for _, slot in pairs(build.itemsTab.orderedSlots) do
				local slotName = slot.slotName
				if items[slotName] then
]=], [=[
			for _, slot in pairs(build.itemsTab.orderedSlots) do
				local slotName = weaponSets.logicalSlot(slot.slotName)
				if (not slot.weaponSet or slot.weaponSet == env.weaponSet) and items[slotName] then
]=])
	patch(setup, [=[
		env.itemSlotIndex = { }
		for _, slot in pairs(build.itemsTab.orderedSlots) do
			local slotName = slot.slotName
			local item = items[slotName]
]=], [=[
		env.itemSlotIndex = { }
		for _, slot in pairs(build.itemsTab.orderedSlots) do
			local slotName = weaponSets.logicalSlot(slot.slotName)
			local item = (not slot.weaponSet or slot.weaponSet == env.weaponSet) and items[slotName] or nil
]=])
	patch(setup, [=[
				local parentItem = env.player.itemList[slot.parentSlot.slotName]
]=], [=[
				local parentItem = env.player.itemList[weaponSets.logicalSlot(slot.parentSlot.slotName)]
]=])
	patch(setup, [=[
			-- Keep both sets available, independently of the Items tab's selected set.
			for _, slots in ipairs(defaultAttackSlots) do
]=], [=[
			-- 선택한 장비 세트와 관계없이 해금된 세트별 기본 공격을 보존한다.
			for weaponSet, slots in ipairs(defaultAttackSlots) do
				if weaponSet > env.weaponSetCount then
					break
				end
]=])
	patch(setup, [=[
			-- if group is main skill or group is enabled
			if index == env.mainSocketGroup or group.enabled then
				local slotName = group.slot and group.slot:gsub(" Swap","")
]=], [=[
			-- 해금되지 않은 세트 전용 그룹은 원본 설정만 보존한다.
			if group.usingSkillSet and (index == env.mainSocketGroup or group.enabled) then
				local slotName = group.slot and weaponSets.logicalSlot(group.slot)
]=])
	patch(setup, [=[
		-- Process active skills adding the applicable supports
		local socketGroupSkillListList = { }
		for index, group in ipairs(build.skillsTab.socketGroupList) do
			if index == env.mainSocketGroup or group.enabled then
				local slotName = group.slot and group.slot:gsub(" Swap","")
]=], [=[
		-- Process active skills adding the applicable supports
		local socketGroupSkillListList = { }
		for index, group in ipairs(build.skillsTab.socketGroupList) do
			if group.usingSkillSet and (index == env.mainSocketGroup or group.enabled) then
				local slotName = group.slot and weaponSets.logicalSlot(group.slot)
]=])
	patch(setup, [=[
		-- Process calculated active skill lists
		for index, group in ipairs(build.skillsTab.socketGroupList) do
			local slotName = group.slot and group.slot:gsub(" Swap","")
			socketGroupSkillListList[slotName or "noSlot"] = socketGroupSkillListList[slotName or "noSlot"] or {}
			socketGroupSkillListList[slotName or "noSlot"][group] = socketGroupSkillListList[slotName or "noSlot"][group] or {}
			local socketGroupSkillList = socketGroupSkillListList[slotName or "noSlot"][group]
			if index == env.mainSocketGroup or group.enabled then
]=], [=[
		-- Process calculated active skill lists
		for index, group in ipairs(build.skillsTab.socketGroupList) do
			local slotName = group.slot and weaponSets.logicalSlot(group.slot)
			socketGroupSkillListList[slotName or "noSlot"] = socketGroupSkillListList[slotName or "noSlot"] or {}
			socketGroupSkillListList[slotName or "noSlot"][group] = socketGroupSkillListList[slotName or "noSlot"][group] or {}
			local socketGroupSkillList = socketGroupSkillListList[slotName or "noSlot"][group]
			if group.usingSkillSet and (index == env.mainSocketGroup or group.enabled) then
]=])
	patch(setup, [=[
		-- Rebuild auxiliary groups assigned exclusively to the other weapon set in
		-- that set's actor context. Their skill modifier lists retain that context
		-- when their buffs and debuffs are applied to the selected main skill.
		if not override.skipWeaponSetContexts then
			local otherSet
			local otherSetMainGroup
			for index, group in ipairs(build.skillsTab.socketGroupList) do
				-- Bare default attacks have no auxiliary effects; evaluate their set when selected.
				if group.enabled and group.usingSkillSet ~= env.weaponSet
					and (group.source ~= "Default Attack" or #group.gemList > 1 or group.includeInFullDPS) then
					otherSet = group.usingSkillSet
					otherSetMainGroup = index
					break
				end
			end
			if otherSet then
				local contextOverride = copyTable(override, true)
				contextOverride.weaponSet = otherSet
				contextOverride.mainSocketGroup = otherSetMainGroup
				contextOverride.skipWeaponSetContexts = true
				local contextMode = env.mode == "CALCS" and "CALCS" or "CALCULATOR"
				local weaponSetEnv = calcs.initEnv(build, contextMode, contextOverride)
				env.weaponSetEnvs = { [otherSet] = weaponSetEnv }
				-- Preserve the uncomposed lists for checkbox validation; the composed lists
				-- below intentionally replace groups with their assigned-set versions.
				env.weaponSetValidationSkillList = env.player.activeSkillList
				weaponSetEnv.weaponSetValidationSkillList = weaponSetEnv.player.activeSkillList
				replaceWeaponSetActiveSkills(env, weaponSetEnv, otherSet)
				replaceWeaponSetActiveSkills(weaponSetEnv, env, env.weaponSet)
			end
		end
]=], [=[
		-- 각 세트의 원본 스킬 목록을 먼저 모은 뒤 세트별 효과를 합성한다.
		if not override.skipWeaponSetContexts then
			local mainGroups = { }
			for index, group in ipairs(build.skillsTab.socketGroupList) do
				local set = group.usingSkillSet
				-- 보조 효과가 없는 기본 공격은 주 스킬로 선택될 때 계산한다.
				if set and set ~= env.weaponSet and not mainGroups[set] and group.enabled
					and (group.source ~= "Default Attack" or #group.gemList > 1 or group.includeInFullDPS) then
					mainGroups[set] = index
				end
			end
			local contexts = { [env.weaponSet] = env }
			local originalSkills = { [env.weaponSet] = env.player.activeSkillList }
			local contextMode = env.mode == "CALCS" and "CALCS" or "CALCULATOR"
			for set = 1, env.weaponSetCount do
				if mainGroups[set] then
					local contextOverride = copyTable(override, true)
					contextOverride.weaponSet = set
					contextOverride.mainSocketGroup = mainGroups[set]
					contextOverride.skipWeaponSetContexts = true
					local context = calcs.initEnv(build, contextMode, contextOverride)
					contexts[set] = context
					originalSkills[set] = context.player.activeSkillList
					env.weaponSetEnvs = env.weaponSetEnvs or { }
					env.weaponSetEnvs[set] = context
				end
			end
			if env.weaponSetEnvs then
				for targetSet = 1, env.weaponSetCount do
					local target = contexts[targetSet]
					if target then
						target.weaponSetValidationSkillList = originalSkills[targetSet]
						for sourceSet = 1, env.weaponSetCount do
							if sourceSet ~= targetSet and originalSkills[sourceSet] then
								replaceWeaponSetActiveSkills(target, originalSkills[sourceSet], sourceSet)
							end
						end
					end
				end
			end
		end
]=])

	patch(perform, [=[
					if slot.weaponSet == 1 and minion.itemSet.useSecondWeaponSet then
						slotName = slotName .. " Swap"
					end
					item = env.build.itemsTab.items[minion.itemSet[slotName].selItemId]
]=], [=[
					local set = weaponSets.getActive(minion.itemSet)
					if set > env.weaponSetCount then
						set = 1
					end
					local itemSlot = minion.itemSet[slot.weaponSet == 1 and weaponSets.weaponSlot(slotName, set) or slotName]
					item = itemSlot and env.build.itemsTab.items[itemSlot.selItemId]
]=])
	for hand = 1, 2 do
		local slot = '"Weapon ' .. hand .. '"'
		local original = '\t\t\t\t\t\tlocal item = env.build.itemsTab.items[minion.itemSet[minion.itemSet.useSecondWeaponSet and "Weapon ' .. hand .. ' Swap" or ' .. slot .. '].selItemId]'
		local replacement = [=[
						local set = weaponSets.getActive(minion.itemSet)
						if set > env.weaponSetCount then set = 1 end
]=] .. '\t\t\t\t\t\tlocal itemSlot = minion.itemSet[weaponSets.weaponSlot(' .. slot .. ', set)]\n'
			.. '\t\t\t\t\t\tlocal item = itemSlot and env.build.itemsTab.items[itemSlot.selItemId]'
		patch(activeSkill, original, replacement)
	end
end
