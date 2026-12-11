-- PoE2 무기 세트 III의 장비 슬롯과 저장 상태를 네이티브 ItemsTab에 연결한다.
return function(patch)
	local function replace(old, new)
		patch("Classes/ItemsTab.lua", old, new)
	end

	replace([=[
local gemTooltip = LoadModule("Classes/GemTooltip")
]=], [=[
local gemTooltip = LoadModule("Classes/GemTooltip")
local weaponSet3 = require("pob_ai.poe2_weapon_set3")

local function visibleWeaponSet(itemsTab)
	local active = weaponSet3.getActive(itemsTab.activeItemSet)
	return active <= weaponSet3.weaponSetCount(itemsTab.build.spec) and active or 1
end

local function loadWeaponSet(itemSet, attrib)
	local active = tonumber(attrib.activeWeaponSet)
	if attrib.activeWeaponSet ~= nil and active ~= 1 and active ~= 2 and active ~= 3 then
		error("Invalid activeWeaponSet in item set XML")
	end
	weaponSet3.setActive(itemSet, active or (attrib.useThirdWeaponSet == "true" and 3)
		or (attrib.useSecondWeaponSet == "true" and 2 or 1))
end

local function weaponSlotFromXML(slotName)
	local hand, suffix = slotName:match("^(Weapon [12]) Swap 2( Jewel Socket %d+)$")
	if not hand then hand = slotName:match("^(Weapon [12]) Swap 2$") end
	return hand and weaponSet3.weaponSlot(hand .. (suffix or ""), 3) or slotName
end

local function hasStoredSlot(entry)
	return (entry.selItemId or 0) ~= 0 or entry.active
		or (entry.pbURL and entry.pbURL ~= "") or (entry.note and entry.note ~= "")
end
]=])

	replace([=[
		local swapSlot
		if slotName:match("Weapon") then
			-- Add alternate weapon slot
			slot.weaponSet = 1
			slot.shown = function()
				return not self.activeItemSet.useSecondWeaponSet
			end
			swapSlot = new("ItemSlotControl"):ItemSlotControl({ "TOPLEFT", prevSlot, "BOTTOMLEFT" }, 0, 2, self, slotName .. " Swap", slotName)
			addSlot(swapSlot)
			swapSlot.weaponSet = 2
			swapSlot.shown = function()
				return self.activeItemSet.useSecondWeaponSet
			end
		elseif slotName == "Ring 3" then
]=], [=[
		local swapSlot, thirdSlot
		if slotName:match("Weapon") then
			slot.weaponSet = 1
			slot.shown = function() return visibleWeaponSet(self) == 1 end
			swapSlot = new("ItemSlotControl"):ItemSlotControl({ "TOPLEFT", prevSlot, "BOTTOMLEFT" }, 0, 2, self, weaponSet3.weaponSlot(slotName, 2), slotName)
			addSlot(swapSlot)
			swapSlot.weaponSet = 2
			swapSlot.shown = function() return visibleWeaponSet(self) == 2 end
			-- XML 트리 로드 전에도 슬롯을 확보하며, 화면에는 해금된 세트만 표시한다.
			thirdSlot = new("ItemSlotControl"):ItemSlotControl({ "TOPLEFT", prevSlot, "BOTTOMLEFT" }, 0, 2, self, weaponSet3.weaponSlot(slotName, 3), slotName)
			addSlot(thirdSlot)
			thirdSlot.weaponSet = 3
			thirdSlot.slotNum = slot.slotNum
			thirdSlot.shown = function() return visibleWeaponSet(self) == 3 end
		elseif slotName == "Ring 3" then
]=])

	replace([=[
				addJewelSockets(slot, function()
					return not self.activeItemSet.useSecondWeaponSet
				end)
				addJewelSockets(swapSlot, function()
					return self.activeItemSet.useSecondWeaponSet
				end)
]=], [=[
				addJewelSockets(slot, slot.shown)
				addJewelSockets(swapSlot, swapSlot.shown)
				addJewelSockets(thirdSlot, thirdSlot.shown)
]=])

	replace([=[
		if self.activeItemSet.useSecondWeaponSet then
			self.activeItemSet.useSecondWeaponSet = false
			self:AddUndoState()
			self.build.buildFlag = true
		end
	end)
	self.controls.weaponSwap1.overSizeText = 3
	self.controls.weaponSwap1.locked = function()
		return not self.activeItemSet.useSecondWeaponSet
	end
	self.controls.weaponSwap2 = new("ButtonControl"):ButtonControl({ "BOTTOMRIGHT", self.slotAnchor, "TOPRIGHT" }, { 0, -2, 18, 18 }, "II", function()
		if not self.activeItemSet.useSecondWeaponSet then
			self.activeItemSet.useSecondWeaponSet = true
			self:AddUndoState()
			self.build.buildFlag = true
		end
	end)
	self.controls.weaponSwap2.overSizeText = 3
	self.controls.weaponSwap2.locked = function()
		return self.activeItemSet.useSecondWeaponSet
	end
]=], [=[
		if visibleWeaponSet(self) ~= 1 then
			weaponSet3.setActive(self.activeItemSet, 1)
			self:AddUndoState()
			self.build.buildFlag = true
		end
	end)
	self.controls.weaponSwap1.overSizeText = 3
	self.controls.weaponSwap1.locked = function() return visibleWeaponSet(self) == 1 end
	self.controls.weaponSwap2 = new("ButtonControl"):ButtonControl({ "BOTTOMRIGHT", self.slotAnchor, "TOPRIGHT" }, { 0, -2, 18, 18 }, "II", function()
		if visibleWeaponSet(self) ~= 2 then
			weaponSet3.setActive(self.activeItemSet, 2)
			self:AddUndoState()
			self.build.buildFlag = true
		end
	end)
	self.controls.weaponSwap2.overSizeText = 3
	self.controls.weaponSwap2.locked = function() return visibleWeaponSet(self) == 2 end
	self.controls.weaponSwap3 = new("ButtonControl"):ButtonControl({ "BOTTOMRIGHT", self.slotAnchor, "TOPRIGHT" }, { 20, -2, 18, 18 }, "III", function()
		if weaponSet3.isUnlocked(self.build.spec) and visibleWeaponSet(self) ~= 3 then
			weaponSet3.setActive(self.activeItemSet, 3)
			self:AddUndoState()
			self.build.buildFlag = true
		end
	end)
	self.controls.weaponSwap3.overSizeText = 3
	self.controls.weaponSwap3.shown = function() return weaponSet3.isUnlocked(self.build.spec) end
	self.controls.weaponSwap3.locked = function() return visibleWeaponSet(self) == 3 end
]=])

	replace([=[
			local slot = self.slots[node.attrib.name or ""]
]=], [=[
			local slot = self.slots[weaponSlotFromXML(node.attrib.name or "")]
]=])

	replace([=[
			itemSet.useSecondWeaponSet = node.attrib.useSecondWeaponSet == "true"
			for _, child in ipairs(node) do
				if child.elem == "Slot" then
					local slotName = child.attrib.name or ""
					if itemSet[slotName] then
]=], [=[
			loadWeaponSet(itemSet, node.attrib)
			local seenThirdSlots = { }
			for _, child in ipairs(node) do
				if child.elem == "Slot" then
					local slotName = weaponSlotFromXML(child.attrib.name or "")
					if self.slots[slotName] and self.slots[slotName].weaponSet == 3 then
						if seenThirdSlots[slotName] then error("Duplicate weapon set III slot in item set XML: " .. slotName) end
						seenThirdSlots[slotName] = true
					end
					if itemSet[slotName] then
]=])

	replace([=[
		self.activeItemSet.useSecondWeaponSet = xml.attrib.useSecondWeaponSet == "true"
]=], [=[
		loadWeaponSet(self.activeItemSet, xml.attrib)
]=])

	replace([=[
		local child = { elem = "ItemSet", attrib = { id = tostring(itemSetId), title = itemSet.title, useSecondWeaponSet = tostring(itemSet.useSecondWeaponSet) } }
		for _, slot in ipairs(self.orderedSlots) do
			local slotName = slot.slotName
			if not slot.parentSlot or itemSet[slotName].selItemId ~= 0 then
]=], [=[
		local child = { elem = "ItemSet", attrib = { id = tostring(itemSetId), title = itemSet.title, useSecondWeaponSet = tostring(itemSet.useSecondWeaponSet) } }
		if weaponSet3.getActive(itemSet) == 3 then child.attrib.activeWeaponSet = "3" end
		for _, slot in ipairs(self.orderedSlots) do
			local slotName = slot.slotName
			if (slot.weaponSet == 3 and hasStoredSlot(itemSet[slotName]))
				or (slot.weaponSet ~= 3 and (not slot.parentSlot or itemSet[slotName].selItemId ~= 0)) then
]=])

	replace([=[
	self.slots["Weapon 2 Swap"]:Populate()
]=], [=[
	self.slots["Weapon 2 Swap"]:Populate()
	if weaponSet3.isUnlocked(self.build.spec) then
		self.slots["Weapon 2 Set 3"]:Populate()
	end
]=])

	replace([=[
	if self.slots[slotName].weaponSet == 1 and itemSet.useSecondWeaponSet then
		-- Redirect to second weapon set
		slotName = slotName .. " Swap"
	end
]=], [=[
	if self.slots[slotName].weaponSet == 1 then
		local active = weaponSet3.getActive(itemSet)
		if active == 3 and not weaponSet3.isUnlocked(self.build.spec) then active = 1 end
		slotName = weaponSet3.weaponSlot(slotName, active)
	end
]=])

	replace([=[
-- Update the item lists for all the slot controls
function ItemsTabClass:PopulateSlots()
	for _, slot in pairs(self.slots) do
		slot:Populate()
	end
end
]=], [=[
-- Update the item lists for all the slot controls
function ItemsTabClass:PopulateSlots()
	for _, slot in pairs(self.slots) do
		if slot.weaponSet ~= 3 then slot:Populate() end
	end
	-- 휴면 세트는 다른 무기/패시브 상태로 검증하며 지우지 않는다.
	if weaponSet3.isUnlocked(self.build.spec) then
		for _, slot in ipairs(self.orderedSlots) do
			if slot.weaponSet == 3 then slot:Populate() end
		end
	end
end

function ItemsTabClass:VisibleWeaponSet()
	return visibleWeaponSet(self)
end

-- 트리 로드 및 실제 해금 변경 뒤에만 현재 장비 선택을 정리한다.
function ItemsTabClass:ReconcileWeaponSet3()
	local unlocked = weaponSet3.isUnlocked(self.build.spec)
	if not unlocked and self.activeItemSet and weaponSet3.getActive(self.activeItemSet) == 3 then
		weaponSet3.setActive(self.activeItemSet, 1)
	end
	if unlocked and not self._weaponSet3Unlocked then
		for _, slot in ipairs(self.orderedSlots) do
			if slot.weaponSet == 3 then slot:Populate() end
		end
	end
	self._weaponSet3Unlocked = unlocked
end
]=])

	replace([=[
	elseif slotName == "Weapon 1" or slotName == "Weapon 1 Swap" or slotName == "Weapon" then
		return item.base.tags.onehand or item.base.tags.twohand
	elseif slotName == "Weapon 2" or slotName == "Weapon 2 Swap" then
		local weapon1Sel = itemSet[slotName == "Weapon 2" and "Weapon 1" or "Weapon 1 Swap"].selItemId or 0
]=], [=[
	elseif weaponSet3.logicalSlot(slotName) == "Weapon 1" or slotName == "Weapon" then
		return item.base.tags.onehand or item.base.tags.twohand
	elseif weaponSet3.logicalSlot(slotName) == "Weapon 2" then
		local mainHand = weaponSet3.weaponSlot("Weapon 1", self.slots[slotName].weaponSet)
		local weapon1Sel = itemSet[mainHand].selItemId or 0
]=])

	replace([=[
		local slotName = itemSet.useSecondWeaponSet and "Weapon 2 Swap" or "Weapon 2"
]=], [=[
		local slotName = weaponSet3.weaponSlot("Weapon 2", visibleWeaponSet(self))
]=])

	replace([=[
		local weaponSet = self.build.calcsTab.mainEnv and self.build.calcsTab.mainEnv.weaponSet or (self.activeItemSet.useSecondWeaponSet and 2 or 1)
]=], [=[
		local weaponSet = self.build.calcsTab.mainEnv and self.build.calcsTab.mainEnv.weaponSet or visibleWeaponSet(self)
]=])

	replace([=[
				slot = self.slots[(slot.slotName:gsub(" Swap", ""):gsub("^Weapon %d", weaponSet == 2 and "%0 Swap" or "%0"))]
]=], [=[
				slot = self.slots[weaponSet3.weaponSlot(weaponSet3.logicalSlot(slot.slotName), weaponSet)]
]=])

	local legacyEquip = [=[
			if self.itemsTab.slots[slotName].weaponSet == 1 and self.itemsTab.activeItemSet.useSecondWeaponSet then
				-- Redirect to second weapon set
				slotName = slotName .. " Swap"
			end
]=]
	local activeEquip = [=[
			if self.itemsTab.slots[slotName].weaponSet == 1 then
				local weaponSet3 = require("pob_ai.poe2_weapon_set3")
				slotName = weaponSet3.weaponSlot(slotName, self.itemsTab:VisibleWeaponSet())
			end
]=]
	patch("Classes/ItemListControl.lua", legacyEquip, activeEquip)
	patch("Classes/ItemDBControl.lua", legacyEquip, activeEquip)
	patch("Classes/ItemDBControl.lua", [=[
		local weaponSet = self.itemsTab.build.calcsTab.mainEnv and self.itemsTab.build.calcsTab.mainEnv.weaponSet or (self.itemsTab.activeItemSet.useSecondWeaponSet and 2 or 1)
]=], [=[
		local weaponSet = self.itemsTab.build.calcsTab.mainEnv and self.itemsTab.build.calcsTab.mainEnv.weaponSet or self.itemsTab:VisibleWeaponSet()
]=])
end
