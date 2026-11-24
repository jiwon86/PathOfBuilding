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

local function extraModsText(case, where)
	if case.extraMods == nil then
		return nil
	end
	local lines = support.list(case, "extraMods")
	if (getmetatable(lines) or { }).__jsontype ~= "array" then
		support.fail("invalid_argument", where .. ": 'extraMods' must be an array of modifier lines")
	end
	local checked = { }
	for i, line in ipairs(lines) do
		if type(line) ~= "string" then
			support.fail("invalid_argument", where .. ": extraMods entry " .. i .. " must be a string")
		end
		local text, parsed = configspec.customLine(line)
		if not parsed then
			support.fail("unsupported_modifier", where .. ": PoB cannot parse extraMods entry " .. i, { line = line })
		end
		checked[i] = text
	end
	return #checked > 0 and table.concat(checked, "\n") or nil
end

-- 모든 케이스를 먼저 검증한 뒤 계산을 시작한다.
function M.prepare(case, where)
	local config = configspec.changes(case.config, "config")
	local standIn = type(case.item) == "table" and case.item.slot or nil
	local flasks = flaskChanges(case.flasks, where, standIn)
	local modsOff = customModsOff(case.customMods, where)
	local extra = extraModsText(case, where)
	if #config == 0 and #flasks == 0 and not modsOff and not extra then
		return nil
	end
	return { config = config, flasks = flasks, customModsOff = modsOff, extraMods = extra }
end

--- Run `fn` while the circumstances are in place, then put configuration, flasks and custom
--- modifiers back. The calculator reads them from the build every time it runs (calcs.initEnv),
--- so nothing else has to be rebuilt than the configuration's modifier lists.
function M.with(prepared, fn)
	local configSet = configspec.activeSet()
	local configBefore, flasksBefore = { }, { }
	for index, change in ipairs(prepared.config) do
		configBefore[index] = { var = change.var, value = configSet.input[change.var] }
		configSet.input[change.var] = change.value
	end
	for index, change in ipairs(prepared.flasks) do
		flasksBefore[index] = { slot = change.slot, active = change.slot.active }
		change.slot.active = change.active
	end
	local originalGroups = configSet.customModsList
	local legacyText = configSet.input.customMods
	local replaceGroups = prepared.customModsOff or prepared.extraMods ~= nil
	if replaceGroups then
		local temporary = { }
		if not prepared.customModsOff then
			local hasBlockText = false
			for _, group in ipairs(originalGroups or { }) do
				temporary[#temporary + 1] = group
				hasBlockText = hasBlockText or (group.enabled ~= false and group.text and #group.text > 0)
			end
			-- 처음 활성 블록을 추가하면 PoB가 구형 설정의 텍스트를 읽지 않으므로 함께 보존한다.
			if not hasBlockText and legacyText and #legacyText > 0 then
				temporary[#temporary + 1] = { title = "Default", enabled = true, text = legacyText }
			end
		end
		if prepared.extraMods then
			temporary[#temporary + 1] = { title = "What-if", enabled = true, text = prepared.extraMods }
		end
		configSet.customModsList = temporary
		configSet.input.customMods = nil
	end
	local rebuildConfig = #prepared.config > 0 or replaceGroups
	local ok, result = pcall(function()
		if rebuildConfig then
			build.configTab:BuildModList()
		end
		return fn()
	end)

	for _, entry in ipairs(configBefore) do
		configSet.input[entry.var] = entry.value
	end
	for _, entry in ipairs(flasksBefore) do
		entry.slot.active = entry.active
	end
	if replaceGroups then
		configSet.customModsList = originalGroups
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
