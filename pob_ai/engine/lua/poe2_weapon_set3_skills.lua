-- PoE2의 네이티브 스킬 그룹에 세트 III 마스크와 잠긴 그룹 상태를 추가한다.
local path = "Classes/SkillsTab.lua"

local setMethods = [=[function SkillsTabClass:GetSocketGroupWeaponSets(socketGroup, weaponSetCount)
	local count = weaponSetCount or weaponSet3.weaponSetCount(self.build.spec)
	local selected = weaponSet3.getActive(self.build.itemsTab.activeItemSet)
	if selected > count then selected = 1 end
	local sourceSet = sourceWeaponSet(self, socketGroup)
	local forced = not sourceSet and socketGroup and socketGroup.forcedBoth
	local configured, effective = { }, { }
	local active
	for set = 1, 3 do
		local enabled
		if sourceSet then enabled = set == sourceSet
		elseif not socketGroup then enabled = true
		elseif set == 3 then enabled = configuredThird(socketGroup)
		else enabled = socketGroup["set" .. set] ~= false end
		if enabled then configured[#configured + 1] = set end
		if set <= count and (enabled or forced) then
			effective[#effective + 1] = set
			if not active or set == selected then active = set end
		end
	end
	return {
		configured = configured, effective = effective, active = active,
		locked = sourceSet ~= nil or forced == true,
		inactiveReason = not active and "weapon_set_locked" or nil,
	}
end

function SkillsTabClass:GetSocketGroupWeaponSet(socketGroup, weaponSetCount)
	if not socketGroup then
		local selected = weaponSet3.getActive(self.build.itemsTab.activeItemSet)
		return selected <= (weaponSetCount or weaponSet3.weaponSetCount(self.build.spec)) and selected or 1
	end
	return self:GetSocketGroupWeaponSets(socketGroup, weaponSetCount).active
end

]=]

return function(patch, nativeSets)
	local function change(before, after) patch(path, before, after) end
	change([=[local SkillsTabClass = newClass("SkillsTab", "UndoHandler", "ControlHost", "Control")]=], [=[local SkillsTabClass = newClass("SkillsTab", "UndoHandler", "ControlHost", "Control")
local weaponSet3 = require("pob_ai.poe2_weapon_set3")

local function sourceWeaponSet(skillsTab, group)
	if not group then return nil end
	local sourceSlot = (group.sourceItem or group.source) and group.slot and skillsTab.build.itemsTab.slots[group.slot]
	if sourceSlot and sourceSlot.weaponSet then return sourceSlot.weaponSet end
	local nodeMode = group.sourceNode and group.sourceNode.allocMode
	return nodeMode and nodeMode > 0 and nodeMode or nil
end

local function configuredThird(group)
	if group.set3 ~= nil then return group.set3 end
	return group.set1 ~= false and group.set2 ~= false
end]=])
	if nativeSets then
		change([=[function SkillsTabClass:GetSocketGroupWeaponSet(socketGroup)
	local activeSet = self.build.itemsTab.activeItemSet.weaponSet
	if not socketGroup or socketGroup["set" .. activeSet] ~= false then
		return activeSet
	end
	for set = 1, 3 do
		if socketGroup["set" .. set] ~= false then
			return set
		end
	end
	return activeSet
end]=], setMethods)
		change([=[set3 = tostring(socketGroup.set3 ~= false),]=], [=[set3 = (weaponSet3.isUnlocked(self.build.spec)
					or configuredThird(socketGroup) ~= (socketGroup.set1 ~= false and socketGroup.set2 ~= false))
					and tostring(configuredThird(socketGroup)) or nil,]=])
		-- 네이티브 장비 유효성 재검사가 잠긴 III 전용 선택을 I·II로 바꾸지 않게 한다.
		change("if socketGroup.enabled and not self:IsSocketGroupWeaponSetLocked(socketGroup) then",
			"if socketGroup.enabled and not self:IsSocketGroupWeaponSetLocked(socketGroup) and not weaponSet3.isUnlocked(self.build.spec) and not socketGroup.set3 then")
		return
	end
	change([=[	socketGroup.set1 = node.attrib.set1 and node.attrib.set1 == "true"
	socketGroup.set2 = node.attrib.set2 and node.attrib.set2 == "true"]=], [=[	socketGroup.set1 = node.attrib.set1 and node.attrib.set1 == "true"
	socketGroup.set2 = node.attrib.set2 and node.attrib.set2 == "true"
	if node.attrib.set3 ~= nil then socketGroup.set3 = node.attrib.set3 == "true" end]=])
	change([=[			local socketGroup = entry.group
			local node = { elem = "Skill", attrib = {]=], [=[			local socketGroup = entry.group
			local third = configuredThird(socketGroup)
			local defaultThird = socketGroup.set1 ~= false and socketGroup.set2 ~= false
			local saveThird = third ~= defaultThird or weaponSet3.isUnlocked(self.build.spec)
			local node = { elem = "Skill", attrib = {]=])
	change([=[				set2 = tostring(socketGroup.set2 ~= false),]=], [=[				set2 = tostring(socketGroup.set2 ~= false),
				set3 = saveThird and tostring(third) or nil,]=])
	change([=[		local weaponSet = skillText:match("Weapon Set: Set ([12])")
		if weaponSet then
			newGroup.set1 = weaponSet == "1"
			newGroup.set2 = weaponSet == "2"
		end]=], [=[		local weaponSets = skillText:match("Weapon Set: Sets? ([123/]+)")
		if weaponSets then
			newGroup.set1 = weaponSets:find("1", 1, true) ~= nil
			newGroup.set2 = weaponSets:find("2", 1, true) ~= nil
			newGroup.set3 = weaponSets:find("3", 1, true) ~= nil
		end]=])
	change([=[	local sourceSlot = (socketGroup.sourceItem or socketGroup.source == "Default Attack") and socketGroup.slot and self.build.itemsTab.slots[socketGroup.slot]
	if sourceSlot and sourceSlot.weaponSet then
		socketGroup.set1 = sourceSlot.weaponSet ~= 2
		socketGroup.set2 = sourceSlot.weaponSet ~= 1
	else
		socketGroup.set1 = socketGroup.forcedBoth or socketGroup.set1 ~= false
		socketGroup.set2 = socketGroup.forcedBoth or socketGroup.set2 ~= false
	end
	if not socketGroup.set1 and not socketGroup.set2 then
		socketGroup.set1 = true
		socketGroup.set2 = true
	end
end

function SkillsTabClass:IsSocketGroupWeaponSetLocked(socketGroup)
	local sourceSlot = socketGroup and (socketGroup.sourceItem or socketGroup.source == "Default Attack") and socketGroup.slot and self.build.itemsTab.slots[socketGroup.slot]
	return sourceSlot and sourceSlot.weaponSet ~= nil
end

function SkillsTabClass:GetSocketGroupWeaponSet(socketGroup)
	if not socketGroup or socketGroup.set1 ~= false and socketGroup.set2 ~= false then
		return self.build.itemsTab.activeItemSet.useSecondWeaponSet and 2 or 1
	elseif socketGroup.set2 then
		return 2
	end
	return 1
end

function SkillsTabClass:GetSocketGroupWeaponSetLabel(socketGroup)
	if not socketGroup or socketGroup.set1 ~= false and socketGroup.set2 ~= false then
		return "Both"
	elseif socketGroup.set2 then
		return "Set 2"
	end
	return "Set 1"
end]=], [=[	local sourceSet = sourceWeaponSet(self, socketGroup)
	if sourceSet then
		socketGroup.set1 = sourceSet == 1
		socketGroup.set2 = sourceSet == 2
		socketGroup.set3 = sourceSet == 3 or nil
	else
		local legacy = not weaponSet3.isUnlocked(self.build.spec) and socketGroup.set3 == nil
		socketGroup.set1 = (legacy and socketGroup.forcedBoth) or socketGroup.set1 ~= false
		socketGroup.set2 = (legacy and socketGroup.forcedBoth) or socketGroup.set2 ~= false
		if not socketGroup.set1 and not socketGroup.set2 and not socketGroup.set3 then
			socketGroup.set1 = true
			socketGroup.set2 = true
		end
	end
end

function SkillsTabClass:IsSocketGroupWeaponSetLocked(socketGroup)
	return sourceWeaponSet(self, socketGroup) ~= nil
end

]=] .. setMethods .. [=[function SkillsTabClass:GetSocketGroupWeaponSetLabel(socketGroup)
	local sets = self:GetSocketGroupWeaponSets(socketGroup)
	if #sets.configured == 3 then return weaponSet3.isUnlocked(self.build.spec) and "All" or "Both" end
	return (#sets.configured == 1 and "Set " or "Sets ") .. table.concat(sets.configured, "/")
end]=])
	change([=[		if socketGroup.enabled and not self:IsSocketGroupWeaponSetLocked(socketGroup) then
			if socketGroup.forcedBoth then]=], [=[		-- III 마스크는 해금 상태나 장비 검사로 덮어쓰지 않고, 별도 계산 결과로 노출한다.
		if socketGroup.enabled and not self:IsSocketGroupWeaponSetLocked(socketGroup)
			and not weaponSet3.isUnlocked(self.build.spec) and socketGroup.set3 == nil then
			if socketGroup.forcedBoth then]=])
end
