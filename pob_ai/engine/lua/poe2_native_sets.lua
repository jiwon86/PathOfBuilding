-- PoB2 v0.25의 슬롯과 계산 환경을 사용하고 앱의 잠금·이전 XML 계약만 연결한다.
return function(patch, read)
	local items = "Classes/ItemsTab.lua"
	patch(items, [=[local function loadWeaponSet(attrib)
	return tonumber(attrib.weaponSet) or attrib.useSecondWeaponSet == "true" and 2 or 1
end]=], [=[local weaponSets = require("pob_ai.poe2_weapon_set3")
local loadWeaponSet = weaponSets.fromXML]=])
	patch(items, [=[weaponSet = tostring(self.activeItemSet.weaponSet),]=], [=[weaponSet = tostring(self.activeItemSet.weaponSet),
		activeWeaponSet = self.activeItemSet.weaponSet == 3 and "3" or nil,
		useSecondWeaponSet = tostring(self.activeItemSet.weaponSet == 2),]=])
	patch(items, [=[weaponSet = tostring(itemSet.weaponSet) } }]=], [=[weaponSet = tostring(itemSet.weaponSet),
			activeWeaponSet = itemSet.weaponSet == 3 and "3" or nil,
			useSecondWeaponSet = tostring(itemSet.weaponSet == 2) } }]=])
	patch(items, [=[function ItemsTabClass:GetWeaponSetCount(modDB)
	local mainEnv = self.build.calcsTab and self.build.calcsTab.mainEnv
	modDB = modDB or mainEnv and mainEnv.modDB
	return (self.activeItemSet and self.activeItemSet.weaponSet == 3 or modDB and modDB:Flag(nil, "AdditionalWeaponSet")) and 3 or 2
end]=], [=[function ItemsTabClass:GetWeaponSetCount()
	return weaponSets.weaponSetCount(self.build.spec)
end

function ItemsTabClass:ReconcileWeaponSet3()
	if self.activeItemSet and self.activeItemSet.weaponSet == 3 and self:GetWeaponSetCount() < 3 then
		self.activeItemSet.weaponSet = 1
	end
end]=])

	local setup = "Modules/CalcSetup.lua"
	-- v0.26부터 ItemTools의 getDefaultSkills가 조합별 기본 공격과 Any를 직접 처리한다.
	if not read(setup):find("itemLib.getDefaultSkills(mainItem, offItem)", 1, true) then
		patch(setup, "local defaultGems = skillsForMainHand and skillsForMainHand[getCharacterMeleeSkillClass(offItem)]",
			"local defaultGems = skillsForMainHand and (skillsForMainHand[getCharacterMeleeSkillClass(offItem)] or skillsForMainHand.Any)")
	end
	-- 미리보기에서는 변경 후보 노드 기준으로만 잠금을 판정한다.
	patch(setup, "m_max(build.itemsTab:GetWeaponSetCount(env.modDB), build.itemsTab:GetWeaponSetCount(nodesModsList))",
		"env.weaponSetCount")
	patch(setup, "for set = 1, build.itemsTab:GetWeaponSetCount(env.modDB) do", "for set = 1, env.weaponSetCount do")
	patch(setup, "local weaponSetCount = build.itemsTab:GetWeaponSetCount(env.modDB)", "local weaponSetCount = env.weaponSetCount")
	patch(setup, "if group.enabled and group.usingSkillSet ~= env.weaponSet and group.usingSkillSet <= weaponSetCount",
		"if group.enabled and group.usingSkillSet and group.usingSkillSet ~= env.weaponSet and group.usingSkillSet <= weaponSetCount")
	-- 잠긴 III 전용 그룹은 보관하되 주 스킬·보조·Full DPS에서 제외한다.
	for _, line in ipairs({
		"-- if group is main skill or group is enabled",
		"for index, group in ipairs(build.skillsTab.socketGroupList) do",
		'local socketGroupSkillList = socketGroupSkillListList[slotName or "noSlot"][group]',
	}) do
		local prefix = line .. "\n\t\t\t"
		patch(setup, prefix .. "if index == env.mainSocketGroup or group.enabled then",
			prefix .. "if group.usingSkillSet and (index == env.mainSocketGroup or group.enabled) then")
	end
end
