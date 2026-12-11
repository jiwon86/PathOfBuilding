-- pob_ai engine bridge: the off hand next to the main hand.
--
-- An off-hand slot ("Weapon 2", "Weapon 2 Swap") holds what Path of Building accepts next to the
-- weapon in the main hand of its weapon set (ItemsTab:IsItemValidForSlot). When that weapon really
-- changes, PoB empties the off hand if it no longer accepts what it holds (ItemsTab:PopulateSlots),
-- and PoB2 empties the active off hand when the passive tree stops granting Giant's Blood,
-- Instruments of Power or Lord of the Wilds (CalcSetup, ItemsTab:ValidateWeaponSlots).
--
-- The calculator's item override does neither. It keeps the off hand next to a main hand that leaves
-- no room for it, and next to a main hand it takes for two-handed it drops the off hands of both
-- weapon sets, although the skills that items of the weapon set not in use grant still count.
-- `plan` and `around` put the slots as really making the change leaves them for the duration of a
-- calculation, so that a what-if equals the change.
local support = require("pob_ai.support")
local crafting = require("pob_ai.crafting")

local M = { }

local isPoE2 = support.isPoE2
local weaponSet3 = isPoE2 and require("pob_ai.poe2_weapon_set3")

local OFF_HAND = { ["Weapon 1"] = "Weapon 2", ["Weapon 1 Swap"] = "Weapon 2 Swap" }
local MAIN_HAND = { ["Weapon 2"] = "Weapon 1", ["Weapon 2 Swap"] = "Weapon 1 Swap" }
if isPoE2 then
	OFF_HAND["Weapon 1 Set 3"] = "Weapon 2 Set 3"
	MAIN_HAND["Weapon 2 Set 3"] = "Weapon 1 Set 3"
end
-- PoB2's flags that let a two-handed main hand keep an off hand, keyed as CalcSetup's weaponFlagState.
local WEAPON_FLAGS = { giantsBlood = "GiantsBlood", instrumentsOfPower = "InstrumentsOfPower", lordOfTheWilds = "LordOfTheWilds", arcaneArchery = "ArcaneArchery" }

function M.isOffHand(slotName)
	return MAIN_HAND[slotName] ~= nil
end

local function selected(slotName)
	local tab = build.itemsTab
	local slot = tab.slots[slotName]
	local id = slot and slot.selItemId or 0
	return id ~= 0 and tab.items[id] or nil
end

-- The off hand of the active weapon set, the one ValidateWeaponSlots checks.
local function activeOffHand()
	local itemSet = build.itemsTab.activeItemSet
	if weaponSet3 then
		local active = weaponSet3.getActive(itemSet)
		return weaponSet3.weaponSlot("Weapon 2", active <= weaponSet3.weaponSetCount(build.spec) and active or 1)
	end
	return itemSet.useSecondWeaponSet and "Weapon 2 Swap" or "Weapon 2"
end

-- The off hand of the weapon set PoB's main calculation used: PoB2 calculates the weapon set of the
-- main skill's socket group (CalcSetup's env.weaponSet), PoB1 the active one.
local function calculatedOffHand(env)
	if weaponSet3 and env.weaponSet then
		return weaponSet3.weaponSlot("Weapon 2", env.weaponSet)
	end
	return activeOffHand()
end

--- Run fn(id) while the item is in the item list under that id, the way slots refer to items, and
--- take it out again afterwards, also after an error.
local function withListed(item, fn)
	local items = build.itemsTab.items
	if item.id and items[item.id] == item then
		return fn(item.id)
	end
	local id, previousId = #items + 1, item.id
	items[id], item.id = item, id
	local ok, result = pcall(fn, id)
	items[id], item.id = nil, previousId
	if not ok then error(result, 0) end
	return result
end

--- Whether PoB accepts offItem in offSlot next to mainItem (nil: an empty main hand). flagState stands
--- in for PoB2's keystone flags, as IsItemValidForSlot's own last parameter; PoB1 has none.
local function accepts(offSlot, offItem, mainItem, flagState)
	local tab = build.itemsTab
	local mainSlot = MAIN_HAND[offSlot]
	local function check(mainId)
		local itemSet = setmetatable({ [mainSlot] = { selItemId = mainId } }, { __index = tab.activeItemSet })
		return tab:IsItemValidForSlot(offItem, offSlot, itemSet, flagState) and true or false
	end
	if mainItem == nil then
		return check(0)
	end
	return withListed(mainItem, check)
end

-- One base for every combination of item type, subtype and base tags, the parts of a base item that
-- IsItemValidForSlot reads to place it (affixes never matter), so that the probes stand for every base
-- the craft dialog offers.
local probeCache = setmetatable({ }, { __mode = "k" })
local function baseProbes()
	local cached = probeCache[data.itemBases]
	if cached then return cached end
	local offered, names = crafting.offered(), { }
	for name, base in pairs(offered) do
		if base.type and base.tags then names[#names + 1] = name end
	end
	table.sort(names)
	local seen, probes = { }, { }
	for _, name in ipairs(names) do
		local base = offered[name]
		local baseName = crafting.itemBaseName(name, base)
		local tags = { }
		for tag, present in pairs(base.tags) do
			if present then tags[#tags + 1] = tag end
		end
		table.sort(tags)
		local signature = base.type .. "|" .. tostring(base.subType) .. "|" .. table.concat(tags, ",")
		if not seen[signature] then
			seen[signature] = true
			probes[#probes + 1] = { type = base.type, base = base, baseName = baseName, name = baseName, rarity = "RARE" }
		end
	end
	probeCache[data.itemBases] = probes
	return probes
end

-- A weapon in the off hand makes the character dual wield (CalcPerform: both hands have weapon data).
local function isWeaponType(itemType)
	return itemType ~= "None" and data.weaponTypeInfo[itemType] ~= nil
end

--- The item types PoB accepts in offSlot now, sorted, and whether one of them is a weapon.
local function acceptedTypes(offSlot, flagState)
	local tab = build.itemsTab
	local found, types, weapon = { }, support.array(), false
	for _, probe in ipairs(baseProbes()) do
		if not found[probe.type] and tab:IsItemValidForSlot(probe, offSlot, nil, flagState) then
			found[probe.type] = true
			types[#types + 1] = probe.type
			weapon = weapon or isWeaponType(probe.type)
		end
	end
	table.sort(types)
	return types, weapon
end

local function currentFlags(offSlot)
	local env = build.calcsTab.mainEnv
	local slot = build.itemsTab.slots[offSlot]
	if weaponSet3 and env and env.weaponSetEnvs and slot then
		env = env.weaponSetEnvs[slot.weaponSet] or env
	end
	local flags = { }
	for key, flag in pairs(WEAPON_FLAGS) do
		flags[key] = env ~= nil and env.modDB:Flag(nil, flag) and true or false
	end
	return flags
end

local function article(word)
	return word:match("^[AEIOUaeiou]") and "an " or "a "
end

local function listOf(types)
	if #types == 1 then return types[1] end
	return table.concat(types, ", ", 1, #types - 1) .. " or " .. types[#types]
end

--- Why the off hand cannot hold a weapon next to what the main hand holds: a reason code and the
--- reason in words.
local function noWeaponReason(offSlot, allowed, flags)
	local mainSlot = MAIN_HAND[offSlot]
	local mainItem = selected(mainSlot)
	local holds = mainItem and (mainSlot .. " holds " .. article(mainItem.base.type) .. mainItem.base.type) or (mainSlot .. " is empty")
	if #allowed > 0 then
		return "off_hand_gear_only", holds .. ": the off hand takes only " .. article(allowed[1]) .. listOf(allowed)
	end
	-- Only PoE2 has a keystone that frees the off hand next to a two-handed weapon.
	if isPoE2 and not flags.giantsBlood then
		local _, weapon = acceptedTypes(offSlot, { giantsBlood = true, instrumentsOfPower = flags.instrumentsOfPower,
			lordOfTheWilds = flags.lordOfTheWilds, arcaneArchery = flags.arcaneArchery })
		if weapon then
			return "giants_blood_required", holds .. ": the off hand can hold a weapon next to it only with Giant's Blood"
		end
	end
	return "two_handed_main_hand", holds .. ", a two-handed weapon that leaves the off hand nothing to hold"
end

--- What the off-hand slot can hold next to its main hand now, and whether the character dual wields
--- with it. `allowedItemTypes` are the item types PoB accepts there; `canDualWield` says whether one
--- of them is a weapon; `dualWieldActive` whether PoB's calculation has the character dual wielding
--- with this weapon set (false for the weapon set it does not calculate); `giantsBlood` whether the character
--- has Giant's Blood. Without a weapon to hold, `reasonCode` and `reason` say why:
--- "giants_blood_required", "two_handed_main_hand" or "off_hand_gear_only"; otherwise both are null.
function M.meta(offSlot)
	local mainSlot = MAIN_HAND[offSlot]
	if not mainSlot then
		support.fail("invalid_argument", "'" .. offSlot .. "' is not an off-hand slot")
	end
	local env = build.calcsTab.mainEnv
	local flags = currentFlags(offSlot)
	if offSlot == "Weapon 2 Set 3" and not weaponSet3.isUnlocked(build.spec) then
		return support.object({ mainHandSlot = mainSlot, canDualWield = false, dualWieldActive = false,
			allowedItemTypes = support.array(), giantsBlood = flags.giantsBlood,
			reasonCode = "weapon_set_locked", reason = "weapon set 3 is locked" })
	end
	local allowed, weapon = acceptedTypes(offSlot, isPoE2 and flags or nil)
	local reasonCode, reason
	if not weapon then
		reasonCode, reason = noWeaponReason(offSlot, allowed, flags)
	end
	return support.object({
		mainHandSlot = mainSlot,
		canDualWield = weapon,
		dualWieldActive = env ~= nil and offSlot == calculatedOffHand(env) and env.player.modDB.conditions.DualWielding == true,
		allowedItemTypes = allowed,
		giantsBlood = flags.giantsBlood,
		reasonCode = reasonCode or support.null,
		reason = reason or support.null,
	})
end

local function grantsFlag(node, flag)
	return node.modList ~= nil and node.modList:Flag(nil, flag) and true or false
end

--- Whether the passives grant flag once the override's changes are made: the allocated ones it keeps
--- and the ones it adds.
local function passivesGrant(override, flag)
	for _, node in pairs(build.spec.allocNodes) do
		if not override.removeNodes[node] and grantsFlag(node, flag) then return true end
	end
	for node in pairs(override.addNodes or { }) do
		if grantsFlag(node, flag) then return true end
	end
	return false
end

--- The flag state PoB2's main pass compares after the override's passive changes, when they take away
--- a flag the last main pass had, else nil. CalcSetup takes the flags from the allocated passives (and
--- from modifiers that neither passives nor items add, which these keystones do not come from).
local function lostWeaponFlags(override)
	local last = build.itemsTab.lastWeaponFlagState
	if not last or not override.removeNodes then return nil end
	local after
	for key, flag in pairs(WEAPON_FLAGS) do
		if last[key] then
			local removes = false
			for node in pairs(override.removeNodes) do
				if grantsFlag(node, flag) then removes = true; break end
			end
			if removes and not passivesGrant(override, flag) then
				after = after or { giantsBlood = last.giantsBlood, instrumentsOfPower = last.instrumentsOfPower,
					lordOfTheWilds = last.lordOfTheWilds, arcaneArchery = last.arcaneArchery }
				after[key] = false
			end
		end
	end
	return after
end

--- What a calculator override needs so that the calculation equals really making its change, or nil:
--- `emptied`, the off-hand slots the change empties; `standIn`, a main-hand item to put into its slot in
--- place of the override, because CalcSetup takes an override weaponTypeInfo does not call one-handed
--- for two-handed and then leaves out every off hand, in both weapon sets.
function M.plan(override)
	local emptied, standIn = { }, nil
	local slotName = override.repSlotName
	local offSlot = slotName and OFF_HAND[slotName]
	if offSlot then
		local item = override.repItem
		local offItem = selected(offSlot)
		if offItem and not accepts(offSlot, offItem, item, isPoE2 and currentFlags(offSlot) or nil) then
			emptied[offSlot] = true
		end
		if item and not (data.weaponTypeInfo[item.base.type] or { }).oneHand then
			for otherOff in pairs(MAIN_HAND) do
				if not emptied[otherOff] and selected(otherOff)
					and (otherOff ~= "Weapon 2 Set 3" or weaponSet3.isUnlocked(build.spec)) then
					standIn = { slot = slotName, item = item }
				end
			end
		end
	end
	local flags = lostWeaponFlags(override)
	if flags then
		local off = activeOffHand()
		local offItem = not emptied[off] and selected(off)
		if offItem then
			local mainSlot = MAIN_HAND[off]
			local mainItem
			if slotName == mainSlot then
				mainItem = override.repItem
			else
				mainItem = selected(mainSlot)
			end
			if not accepts(off, offItem, mainItem, flags) then
				emptied[off] = true
			end
		end
	end
	if standIn or next(emptied) then
		return { emptied = emptied, standIn = standIn }
	end
end

--- Run calculate(override) with the plan in place, and put the slots back afterwards, also after an
--- error. A stood-in item is calculated from its slot, with an override that leaves it out.
function M.around(plan, override, calculate)
	if not plan then
		return calculate(override)
	end
	local tab = build.itemsTab
	local changed = { }
	local function put(slotName, id)
		local slot, entry = tab.slots[slotName], tab.activeItemSet[slotName]
		changed[#changed + 1] = { slot = slot, entry = entry, slotId = slot.selItemId, entryId = entry and entry.selItemId }
		slot.selItemId = id
		if entry then entry.selItemId = id end
	end
	local function run(standInId)
		local used = override
		if standInId then
			used = { }
			for key, value in pairs(override) do used[key] = value end
			used.repSlotName, used.repItem = nil, nil
			put(plan.standIn.slot, standInId)
		end
		for slotName in pairs(plan.emptied) do put(slotName, 0) end
		return calculate(used)
	end
	local ok, result
	if plan.standIn then
		ok, result = pcall(withListed, plan.standIn.item, run)
	else
		ok, result = pcall(run)
	end
	for index = #changed, 1, -1 do
		local change = changed[index]
		change.slot.selItemId = change.slotId
		if change.entry then change.entry.selItemId = change.entryId end
	end
	if not ok then error(result, 0) end
	return result
end

return M
