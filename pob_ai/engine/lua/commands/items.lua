-- pob_ai engine bridge commands: items.*
-- Equipment, flasks and jewels of the active item set, and PoB's unique item database.
local support = require("pob_ai.support")
local itemspec = require("pob_ai.itemspec")
local crafting = require("pob_ai.crafting")
local allocation = require("pob_ai.allocation")
local flasks = require("pob_ai.flasks")
local itemPassives = require("pob_ai.item_passives")
local offhand = require("pob_ai.offhand")
local weaponSet3 = support.isPoE2 and require("pob_ai.poe2_weapon_set3")

local commands = { }

commands["items.ambiguous_uniques"] = function()
	local seen, repeated = { }, { }
	for _, item in pairs(launch.main.uniqueDB.list) do
		if item.title then
			local key = item.title:lower()
			if seen[key] then repeated[key] = true end
			seen[key] = true
		end
	end
	local titles = support.array()
	for title in pairs(repeated) do titles[#titles + 1] = title end
	table.sort(titles)
	return { titles = titles }
end

commands["items.candidates"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local slot = itemspec.slot(support.required(params, "slot", "string"))
	local entries = support.array()
	local selection = support.optional(params, "selection", "boolean", false)
	for index, spec in ipairs(support.list(params, "items")) do
		local item = itemspec.create(spec)
		entries[index] = { fits = not not itemsTab:IsItemValidForSlot(item, slot.slotName),
			name = item.name, baseName = item.baseName, type = item.type, weaponForm = crafting.weaponForm(item.base), title = item.title, classRestriction = item.classRestriction,
			variant = item.variantList and item.variantList[item.variant], leftFlaskCount = itemspec.leftFlaskCount(item),
			rarity = item.rarity, levelReq = item.requirements.level or 0,
			unsupported = #itemspec.unsupportedLines(item) > 0 }
		if selection then
			entries[index].physical = itemspec.physicalJewel(item) or false
			entries[index].treeChanging = itemspec.changesPassiveTree(item) or false
			entries[index].lines = itemspec.unsupportedLines(item)
			entries[index].mutations = item.mutatedLines and itemspec.mutations(item) or nil
			entries[index].pathAllocation = (item.jewelData or {}).intuitiveLeapLike or nil
		end
	end
	return { entries = entries }
end

local requireSlot = itemspec.slot

-- 위커맨 부위는 일반 희귀 장비처럼 제작하지 않고 PoB가 제공하는 완제품 풀에서 고른다.
commands["items.viscera"] = function(params)
	local tab = support.requireBuild().itemsTab
	local slot = requireSlot(support.required(params, "slot", "string"))
	local rows = support.array()
	if not slot:IsShown() or not launch.main.visceraDB then return { items = rows } end
	for _, item in pairs(launch.main.visceraDB.list) do
		if tab:IsItemValidForSlot(item, slot.slotName) then rows[#rows + 1] = item:BuildRaw() end
	end
	table.sort(rows)
	return { items = rows }
end

local function slotKind(slot)
	if slot.nodeId then
		return "jewel"
	elseif slot.slotName:match("Abyssal Socket") then
		return "abyssal"
	elseif slot.slotName:match("^Flask") then
		return "flask"
	elseif slot.slotName:match("^Charm") then
		return "charm"
	elseif slot.slotName:match("^Prospero's Coin") then
		return "coin"
	end
	return "equipment"
end

--- Whether anything still points at the item: a slot of any item set or a jewel socket of any spec.
local function isReferenced(itemId)
	local itemsTab = build.itemsTab
	for _, slot in pairs(itemsTab.slots) do
		if slot.selItemId == itemId then
			return true
		end
	end
	for _, itemSet in pairs(itemsTab.itemSets) do
		for _, entry in pairs(itemSet) do
			if type(entry) == "table" and entry.selItemId == itemId then
				return true
			end
		end
	end
	for _, spec in pairs(build.treeTab.specList) do
		for _, socketedId in pairs(spec.jewels) do
			if socketedId == itemId then
				return true
			end
		end
	end
	return false
end

--- Remove an item from the build's item list once nothing uses it, so long sessions do not pile up items.
local function discardIfUnused(itemId)
	local item = itemId and itemId ~= 0 and build.itemsTab.items[itemId]
	if item and not isReferenced(itemId) then
		build.itemsTab:DeleteItem(item, true)
	end
end

local function describeSlot(slot, flaskStates, grants)
	local item = slot.selItemId ~= 0 and build.itemsTab.items[slot.selItemId] or nil
	local env = build.calcsTab.mainEnv
	local entry = {
		name = slot.slotName,
		kind = slotKind(slot),
		item = item and itemspec.describe(item, slot.slotNum or 1) or nil,
	}
	local set3 = slot.weaponSet == 3
	if weaponSet3 and slot.weaponSet then
		entry.weaponSet = slot.weaponSet
		entry.available = not set3 or weaponSet3.isUnlocked(build.spec)
	end
	if slot.nodeId then
		entry.nodeId = slot.nodeId
		-- A jewel only counts while its socket is allocated.
		entry.allocated = build.spec.allocNodes[slot.nodeId] ~= nil
		entry.active = entry.allocated
	elseif slot.parentSlot then
		entry.parent = slot.parentSlot.slotName
		entry.active = not slot.inactive and (not set3 or slot:IsShown())
	else
		entry.active = slot:IsShown() and true or false
	end
	if item then itemPassives.describe(entry.item, item, slot, env, grants) end
	if offhand.isOffHand(slot.slotName) then
		-- What PoB lets the off hand hold next to its main hand, and whether the character dual wields.
		entry.slotMeta = offhand.meta(slot.slotName)
	end
	if slot.controls.activate then
		-- `flaskApplied` reports what PoB selects for the calculation: checked flasks and
		-- tinctures, as well as flasks selected by equipment such as Mageblood. The calculator
		-- can still suppress or redirect those effects (Toad's Price, Umbilicus Immortalis).
		entry.flaskActive = slot.active == true
		local appliedFlasks = env and env.flasks or { }
		local tinctures = env and env.tinctures or { }
		local appliedCharms = env and env.charms or { }
		entry.flaskApplied = item ~= nil and (appliedFlasks[item] == true or tinctures[item] == true or appliedCharms[item] == true)
		local flaskIndex = tonumber(slot.slotName:match("^Flask (%d+)$"))
		if flaskIndex then
			local states = flaskStates or flasks.slots(env)
			if states[flaskIndex] then
				for key, value in pairs(states[flaskIndex]) do entry[key] = value end
			end
		end
	end
	return entry
end

local function describeSlots(itemsTab)
	local slots = support.array()
	local env = build.calcsTab.mainEnv
	local flaskStates = flasks.slots(env)
	local grants = itemPassives.grants(env)
	local showThird = weaponSet3 and weaponSet3.isUnlocked(build.spec)
	local hasDormantThird = false
	if weaponSet3 and not showThird then
		for _, slot in ipairs(itemsTab.orderedSlots) do
			if slot.weaponSet == 3 and (slot.selItemId or 0) ~= 0 then
				hasDormantThird = true
				break
			end
		end
	end
	for _, slot in ipairs(itemsTab.orderedSlots) do
		if slot.weaponSet ~= 3 or showThird or (slot.selItemId or 0) ~= 0 or (hasDormantThird and not slot.parentSlot) then
			slots[#slots + 1] = describeSlot(slot, flaskStates, grants)
		end
	end
	return slots
end

--- All item slots with what they hold.
commands["items.slots"] = function()
	return support.object({ slots = describeSlots(support.requireBuild().itemsTab) })
end

--- The item in a slot, with its full text.
commands["items.get"] = function(params)
	support.requireBuild()
	local slot = requireSlot(support.required(params, "slot", "string"), false)
	local entry = describeSlot(slot)
	if entry.item then
		local item = build.itemsTab.items[slot.selItemId]
		itemspec.addEditDetails(item, entry.item)
	end
	return support.object(entry)
end

--- Clipboard comparisons offer active slots and the explicitly requested unlocked third set.
local function pasteTarget(itemsTab, slots, item, requested)
	local candidates, selected = support.array(), nil
	for _, entry in ipairs(slots) do
		local explicitlySelectedThird = requested == entry.name and entry.weaponSet == 3 and entry.available
			and not itemsTab.slots[entry.name].inactive
		if (entry.active or explicitlySelectedThird) and itemsTab:IsItemValidForSlot(item, entry.name) then
			candidates[#candidates + 1] = entry.name
			if not selected and (not requested or requested == entry.name) then selected = entry end
		end
	end
	if not selected then
		support.fail("invalid_slot", "Choose an active slot that accepts this item", { candidateSlots = candidates })
	end
	if selected.item then
		local slot = itemsTab.slots[selected.name]
		selected.item.raw = itemspec.raw(itemsTab.items[slot.selItemId])
	end
	return selected, candidates
end

local function itemForSlot(itemsTab, slotName, params)
	local item = itemspec.createForEquip(params)
	if not itemsTab:IsItemValidForSlot(item, slotName) then
		local details = { slot = slotName, itemType = item.type }
		if offhand.isOffHand(slotName) then
			-- 활성 세트가 아닌 경우에도 대상 슬롯과 같은 세트의 주무기를 기준으로 설명한다.
			local meta = offhand.meta(slotName)
			details.mainHandSlot = meta.mainHandSlot
			details.reasonCode = meta.reasonCode
			details.allowedItemTypes = meta.allowedItemTypes
			details.canDualWield = meta.canDualWield
			details.giantsBlood = meta.giantsBlood
		end
		support.fail("invalid_slot", "a " .. tostring(item.type) .. " (" .. item.name .. ") cannot go into the " .. slotName .. " slot", details)
	end
	return item
end

--- Follow ItemsTab:IsItemValidForSlot and the equipped tooltip's slot number without adding the item.
commands["items.preview"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local item, selected, candidates, slots
	local forEquip = support.optional(params, "forEquip", "boolean", false)
	if forEquip then support.required(params, "raw", "string") end
	if support.optional(params, "craft", "table") or forEquip then
		-- 제작과 장착 전 검증은 items.equip과 같은 슬롯 검사를 거친다. 비교에만 활성 후보가 필요하다.
		local slot = requireSlot(support.required(params, "slot", "string"))
		item = itemForSlot(itemsTab, slot.slotName, params)
		slots = describeSlots(itemsTab)
		selected = describeSlot(slot)
	else
		item = itemspec.createForEquip({ raw = support.required(params, "raw", "string") })
		local requested = support.optional(params, "slot", "string")
		if requested and itemsTab.slots[requested] and itemsTab.slots[requested].weaponSet == 3 then requireSlot(requested) end
		slots = describeSlots(itemsTab)
		selected, candidates = pasteTarget(itemsTab, slots, item, requested)
	end
	local slot = itemsTab.slots[selected.name]
	local hasDependents = false
	for _, entry in ipairs(slots) do
		if entry.item and (entry.parent == selected.name or (entry.slotMeta and entry.slotMeta.mainHandSlot == selected.name)) then
			hasDependents = true
			break
		end
	end
	return support.object({
		slot = selected.name, candidateSlots = candidates, hasDependentItems = hasDependents,
		item = itemspec.describe(item, slot.slotNum or 1), currentItem = selected.item or support.null,
	})
end

--- Include passives granted or refunded by the change and other slots that lost their old item.
local function changedSlot(slot, allocatedBefore, selectedBefore)
	if build.itemsTab.unresolvedRuneItems and not slot.nodeId then
		build.itemsTab.activeItemSet[slot.slotName].unresolvedRuneItem = nil
	end
	local entry = describeSlot(slot)
	entry.allocatedNodeIds, entry.deallocated = allocation.changesSince(build.spec, allocatedBefore)
	entry.displaced = support.displacedSlots(selectedBefore, slot.slotName)
	return support.object(entry)
end

local function applyFlaskActivation(slot, active)
	slot.active = active
	build.itemsTab.activeItemSet[slot.slotName].active = active
	slot.controls.activate.state = active
end

--- Put an item into a slot, replacing what was there. The item is `raw` text, a `unique` title or a
--- `craft` spec.
commands["items.equip"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local slotName = support.required(params, "slot", "string")
	local slot = requireSlot(slotName)
	local flaskActive = support.optional(params, "flaskActive", "boolean")
	if flaskActive ~= nil and not slot.controls.activate then
		support.fail("invalid_argument", "'" .. slotName .. "' does not support flask activation")
	end
	local item = itemForSlot(itemsTab, slotName, params)

	local allocatedBefore, selectedBefore = allocation.allocatedSet(build.spec), support.itemSelections()
	local previousId = slot.selItemId
	itemsTab:AddItem(item, true)
	slot:SetSelItemId(item.id)
	itemsTab:PopulateSlots()
	if slot.selItemId ~= item.id then
		itemsTab:DeleteItem(item, true)
		slot:SetSelItemId(previousId)
		itemsTab:PopulateSlots()
		support.fail("invalid_slot", "Path of Building refused " .. item.name .. " in the " .. slotName .. " slot")
	end
	discardIfUnused(previousId)
	if flaskActive ~= nil then applyFlaskActivation(slot, flaskActive) end
	build.modFlag = true
	support.rebuild()
	return changedSlot(slot, allocatedBefore, selectedBefore)
end

--- Empty a slot.
commands["items.unequip"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local slot = requireSlot(support.required(params, "slot", "string"), false)
	local allocatedBefore, selectedBefore = allocation.allocatedSet(build.spec), support.itemSelections()
	local previousId = slot.selItemId
	slot:SetSelItemId(0)
	itemsTab:PopulateSlots()
	discardIfUnused(previousId)
	build.modFlag = true
	support.rebuild()
	return changedSlot(slot, allocatedBefore, selectedBefore)
end

--- Mark the flask in a slot as in use or not, like the checkbox next to PoB's flask slots.
commands["items.set_flask_active"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local slotName = support.required(params, "slot", "string")
	local slot = requireSlot(slotName)
	local active = support.required(params, "active", "boolean")
	if not slot.controls.activate then
		support.fail("invalid_argument", "'" .. slotName .. "' is not a flask slot")
	end
	if active and slot.selItemId == 0 then
		support.fail("invalid_argument", "the " .. slotName .. " slot is empty")
	end
	applyFlaskActivation(slot, active)
	build.modFlag = true
	support.rebuild()
	return support.object(describeSlot(slot))
end

-- PoE 2 캐릭터 문신 룬 칸(Runic Meridians). PoB2 ItemsTab의 runeSlots 드롭다운을 그 UI처럼 읽고 바꾼다.
-- 칸 이름과 칸마다 고를 수 있는 룬 목록(그 몸 부위에 새길 수 있는 룬)은 PoB2가 정한 그대로다.
local function characterRuneSlots(itemsTab)
	if not itemsTab.runeSlots or not itemsTab.runeSlotOrder then
		support.fail("invalid_argument", "character rune slots exist only in Path of Exile 2 builds")
	end
	return itemsTab.runeSlots
end

-- ItemsTab이 문신 룬 칸을 보여 주는 조건(runeSlot.shown)이자 CalcSetup이 그 룬을 더하는 조건이다.
local function characterRunesCount()
	return build.calcsTab.mainEnv.modDB:Flag(nil, "SocketRunesOnCharacter") and true or false
end

local function runeLines(rune)
	local lines = support.array()
	for _, line in ipairs(rune.lines or { }) do
		lines[#lines + 1] = line
	end
	return lines
end

local function describeCharacterRune(slotName, dropdown, withChoices)
	local selected = dropdown:GetSelValue()
	local entry = {
		name = slotName,
		rune = selected.name ~= "None" and selected.name or support.null,
		lines = selected.name ~= "None" and runeLines(selected) or support.array(),
	}
	if withChoices then
		entry.choices = support.array()
		for _, rune in ipairs(dropdown.list) do
			if rune.name ~= "None" then
				entry.choices[#entry.choices + 1] = { name = rune.name, lines = runeLines(rune), levelReq = rune.req, limit = rune.limit }
			end
		end
	end
	return entry
end

--- 캐릭터 문신 룬 칸과 각 칸의 룬. `active`는 그 칸을 여는 효과(Runic Meridians)가 있어 룬이 계산에 들어가는지다.
--- `choices`를 주면 칸마다 새길 수 있는 룬과 그 줄도 돌려준다.
commands["items.character_runes"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local runeSlots = characterRuneSlots(itemsTab)
	local withChoices = support.optional(params, "choices", "boolean", false)
	local slots = support.array()
	for _, slotName in ipairs(itemsTab.runeSlotOrder) do
		slots[#slots + 1] = describeCharacterRune(slotName, runeSlots[slotName], withChoices)
	end
	return support.object({ active = characterRunesCount(), slots = slots })
end

--- 캐릭터 문신 룬 칸 하나에 룬을 새기거나(`rune`) 비운다(`rune` 없음). PoB2 룬 드롭다운의 선택 처리
--- (ItemsTab의 runeSlot 콜백과 SetActiveItemSet)를 따르므로 내보낸 빌드에는 <RuneSlot>으로 남는다.
commands["items.set_character_rune"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local runeSlots = characterRuneSlots(itemsTab)
	local slotName = support.required(params, "slot", "string")
	local dropdown = runeSlots[slotName]
	if not dropdown then
		support.fail("invalid_argument", "there is no character rune slot named '" .. slotName .. "'")
	end
	local runeName = support.optional(params, "rune", "string") or "None"
	local known = false
	for _, rune in ipairs(dropdown.list) do
		if rune.name == runeName then
			known = true
			break
		end
	end
	if not known then
		support.fail("invalid_item", "'" .. runeName .. "' is not a rune that can be tattooed into the " .. slotName .. " slot")
	end
	if runeName ~= "None" and not characterRunesCount() then
		support.fail("invalid_argument", "character rune slots are locked; allocate Runic Meridians to use '" .. slotName .. "'")
	end
	dropdown:SelByValue(runeName, "name")
	itemsTab.activeItemSet[slotName].runeName = runeName
	build.modFlag = true
	support.rebuild()
	return support.object(describeCharacterRune(slotName, dropdown, false))
end

--- PoB's unique item database. Optional filters: `type` (base type such as "Amulet" or "Body Armour")
--- and `slot` (only uniques that may go into that slot of the active build). `text` adds every
--- unique's modifier lines (`implicits`, `explicits`) and which of them PoB cannot model.
commands["items.uniques"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local itemType = support.optional(params, "type", "string")
	local slotName = support.optional(params, "slot", "string")
	if slotName then
		requireSlot(slotName)
	end
	local withText = support.optional(params, "text", "boolean", false)
	local choices = support.optional(params, "choices", "boolean", false)
	local uniques = support.array()
	local byTitle = itemspec.uniqueIndex()
	for _, item in pairs(launch.main.uniqueDB.list) do
		if (not choices or byTitle[item.title:lower()] == item)
			and (not itemType or item.type == itemType) and (not slotName or itemsTab:IsItemValidForSlot(item, slotName)) then
			local implicits, explicits, altSlots, altVariants
			if withText then
				implicits, explicits = itemspec.modLines(item)
				altSlots, altVariants = itemspec.altVariants(item)
			end
			uniques[#uniques + 1] = {
				altVariantSlots = altSlots and altSlots > 0 and altSlots or nil,
				altVariants = altSlots and altSlots > 0 and altVariants or nil,
				variants = altSlots and altSlots > 0 and support.array({ unpack(item.variantList) }) or nil,
				weaponForm = crafting.weaponForm(item.base),
				classRestriction = item.classRestriction,
				implicits = implicits,
				explicits = explicits,
				unsupported = withText and itemspec.unsupportedLines(item) or nil,
				title = item.title,
				choices = choices and itemspec.choices(item) or nil,
				requiresVariant = itemspec.requiresVariant(item) or nil,
				baseName = item.baseName,
				type = item.type,
				league = item.league,
				levelReq = item.requirements and item.requirements.level or 0,
				unsupportedLines = #itemspec.unsupportedLines(item),
				-- Jewels that rewrite the tree around their socket; calc.what_if cannot stand in for them.
				changesPassiveTree = itemspec.changesPassiveTree(item) or nil,
			}
		end
	end
	table.sort(uniques, function(a, b)
		if a.title ~= b.title then
			return a.title < b.title
		end
		return a.baseName < b.baseName
	end)
	return support.object({ uniques = uniques })
end

--- One unique from the database with its full text and the lines PoB does not support.
commands["items.unique"] = function(params)
	local item = itemspec.unique(support.required(params, "title", "string"), support.optional(params, "unique_base", "string"))
	local info = itemspec.describe(item, 1)
	itemspec.addEditDetails(item, info)
	info.league = item.league
	return info
end

--- Parsed modifiers by line for a unique, raw, or crafted item spec.
commands["items.modifiers"] = function(params)
	local item = itemspec.create(params)
	return support.object({ item = itemspec.describe(item), lines = itemspec.modifiers(item) })
end

return commands
