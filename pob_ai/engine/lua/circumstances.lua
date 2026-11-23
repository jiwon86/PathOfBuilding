-- pob_ai engine bridge: the circumstances a what-if is judged in. Configuration values, which
-- flasks are in use and whether the custom modifiers count are put in place around a calculation
-- and taken back afterwards, so the build itself is never changed.
local support = require("pob_ai.support")
local configspec = require("pob_ai.configspec")

local M = { }

--- `standInSlot` is the slot the same case stands an item in: a flask put there for the
--- calculation can count as in use although the build holds none (CalcSetup reads the stand-in
--- and `slot.active` together).
local function flaskChanges(flasks, where, standInSlot)
	if flasks == nil or flasks == support.null then
		return { }
	end
	if type(flasks) ~= "table" then
		support.fail("invalid_argument", where .. ": 'flasks' must be an object of flask slot to true or false")
	end
	local changes = { }
	for slotName, active in pairs(flasks) do
		local slot = build.itemsTab.slots[slotName]
		if not slot or not slot.controls.activate then
			support.fail("invalid_argument", where .. ": '" .. tostring(slotName) .. "' is not a flask slot")
		end
		if type(active) ~= "boolean" then
			support.fail("invalid_argument", where .. ": flask slot '" .. slotName .. "' needs true or false")
		end
		if active and slot.selItemId == 0 and slotName ~= standInSlot then
			support.fail("invalid_argument", where .. ": the " .. slotName .. " slot is empty")
		end
		changes[#changes + 1] = { slot = slot, active = active }
	end
	return changes
end

--- `customMods`: false leaves the custom modifier groups out of the case, true counts them as the
--- build does.
local function customModsOff(customMods, where)
	if customMods == nil or customMods == support.null then
		return false
	end
	if type(customMods) ~= "boolean" then
		support.fail("invalid_argument", where .. ": 'customMods' needs true or false")
	end
	return not customMods
end

--- Check the `config` ({ option = value | null }), `flasks` ({ slot = boolean }) and `customMods`
--- (boolean) of a what-if case. Returns nil when the case changes none of them.
function M.prepare(case, where)
	local config = configspec.changes(case.config, "config")
	local standIn = type(case.item) == "table" and case.item.slot or nil
	local flasks = flaskChanges(case.flasks, where, standIn)
	local modsOff = customModsOff(case.customMods, where)
	if #config == 0 and #flasks == 0 and not modsOff then
		return nil
	end
	return { config = config, flasks = flasks, customModsOff = modsOff }
end

--- Run `fn` while the circumstances are in place, then put configuration, flasks and custom
--- modifiers back. The calculator reads them from the build every time it runs (calcs.initEnv),
--- so nothing else has to be rebuilt than the configuration's modifier lists.
function M.with(prepared, fn)
	local configSet = configspec.activeSet()
	local configBefore, flasksBefore, groupsBefore = { }, { }, { }
	for index, change in ipairs(prepared.config) do
		configBefore[index] = { var = change.var, value = configSet.input[change.var] }
		configSet.input[change.var] = change.value
	end
	for index, change in ipairs(prepared.flasks) do
		flasksBefore[index] = { slot = change.slot, active = change.slot.active }
		change.slot.active = change.active
	end
	-- ConfigTab:BuildModList applies the enabled groups, and the text of a build saved before
	-- groups existed when no group has any.
	local legacyText = configSet.input.customMods
	if prepared.customModsOff then
		for index, group in ipairs(configSet.customModsList or { }) do
			groupsBefore[index] = { group = group, enabled = group.enabled }
			group.enabled = false
		end
		configSet.input.customMods = nil
	end
	local rebuildConfig = #prepared.config > 0 or prepared.customModsOff
	if rebuildConfig then
		build.configTab:BuildModList()
	end

	local ok, result = pcall(fn)

	for _, entry in ipairs(configBefore) do
		configSet.input[entry.var] = entry.value
	end
	for _, entry in ipairs(flasksBefore) do
		entry.slot.active = entry.active
	end
	for _, entry in ipairs(groupsBefore) do
		entry.group.enabled = entry.enabled
	end
	if prepared.customModsOff then
		configSet.input.customMods = legacyText
	end
	if rebuildConfig then
		build.configTab:BuildModList()
	end
	if not ok then
		error(result, 0)
	end
	return result
end

return M
