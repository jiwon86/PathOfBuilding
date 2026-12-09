-- Read the desktop Configuration tab's native rows and descriptions.
local support = require("pob_ai.support")
local configspec = require("pob_ai.configspec")

local M = { }
local sections, options, optionsById, varCounts

local function plainText(value)
	if type(value) == "string" then
		return StripEscapes(value)
	end
end

local function loadLayout()
	if sections then return end
	sections, options, optionsById, varCounts = { }, { }, { }, { }
	local section, subSection
	-- ConfigTab constructs one control per non-section row, including headings.
	-- varControls is keyed by var and loses the earlier row when two rows share it.
	for _, varData in ipairs(require("Modules.ConfigOptions")) do
		if varData.section then
			section = { name = varData.section, rowCount = 0 }
			sections[#sections + 1] = section
			subSection = nil
		else
			section.rowCount = section.rowCount + 1
			if varData.var then
				local optionId = #sections .. "-" .. section.rowCount
				local option = {
					varData = varData,
					optionId = optionId,
					section = section.name,
					sectionIndex = #sections,
					row = section.rowCount,
					subSection = subSection,
				}
				options[#options + 1] = option
				optionsById[optionId] = option
				varCounts[varData.var] = (varCounts[varData.var] or 0) + 1
			else
				subSection = plainText(varData.label)
			end
		end
	end
end

function M.options(withVisibility)
	loadLayout()
	local result = support.array()
	for _, option in ipairs(options) do
		local varData = option.varData
		local entry = {
			optionId = option.optionId,
			var = varData.var,
			type = varData.type,
			section = plainText(option.section),
			subSection = option.subSection,
			label = plainText(varData.label),
			tooltip = plainText(varData.tooltip),
			hasDynamicTooltip = type(varData.tooltip) == "function" or type(varData.tooltipFunc) == "function",
			default = support.scalar(configspec.default(varData)),
			sharedVar = varCounts[varData.var] > 1,
		}
		if withVisibility then
			entry.visibility = support.object()
			for key, value in pairs(varData) do
				if type(key) == "string" and (key:match("^if[A-Z]") or key == "includeTransfigured") then
					entry.visibility[key] = value
				end
			end
		end
		if varData.type == "list" then
			entry.choices = support.array()
			for _, choice in ipairs(varData.list) do
				entry.choices[#entry.choices + 1] = { value = choice.val, label = plainText(choice.label) }
			end
		end
		result[#result + 1] = entry
	end
	return result
end

local function nativeSections(configTab)
	local native = configTab.sectionList
	assert(#native == #sections, "Configuration section count differs from the native option table")
	for index, section in ipairs(sections) do
		local actual = native[index]
		assert(actual.label == section.name, "Configuration section order differs from the native option table")
		-- Custom Modifiers builds its add button and groups separately from static rows.
		if actual ~= configTab.customSection or section.rowCount > 0 then
			assert(#actual.varControlList == section.rowCount, "Configuration row count differs in " .. section.name)
		end
	end
	return native
end

function M.activeView()
	support.requireBuild()
	loadLayout()
	local configTab = build.configTab
	local native = nativeSections(configTab)
	local visible, disabled = support.array(), support.array()
	for _, option in ipairs(options) do
		local control = native[option.sectionIndex].varControlList[option.row]
		if control:IsShown() then
			visible[#visible + 1] = option.optionId
			if not control:IsEnabled() then
				disabled[#disabled + 1] = option.optionId
			end
		end
	end
	return {
		activeSetId = tostring(configTab.activeConfigSetId),
		activeSetTitle = plainText(configspec.activeSet().title or "Default"),
		visibleOptionIds = visible,
		disabledOptionIds = disabled,
	}
end

function M.tooltip(optionId)
	support.requireBuild()
	loadLayout()
	local option = optionsById[optionId]
	if not option then
		support.fail("invalid_argument", "unknown configuration option id '" .. tostring(optionId) .. "'")
	end
	local varData = option.varData
	local configTab = build.configTab
	local tooltip = varData.tooltip
	if type(tooltip) == "function" then
		tooltip = tooltip(configTab.modList, build)
	end
	local lines = { }
	if type(tooltip) == "string" then lines[#lines + 1] = tooltip end
	if type(varData.tooltipFunc) == "function" then
		local native = nativeSections(configTab)
		local control = native[option.sectionIndex].varControlList[option.row]
		local body = new("Tooltip"):Tooltip()
		-- Use the original callback as DropDownControl:Draw does for its body.
		-- The ConfigTab wrapper compares a different value by modifying the active build.
		if varData.type == "list" then
			local index = control.selIndex
			varData.tooltipFunc(body, "BODY", index, control.list[index])
		else
			varData.tooltipFunc(body)
		end
		for _, line in ipairs(body.lines) do lines[#lines + 1] = line.text or "" end
	end
	local text = plainText(table.concat(lines, "\n")):match("^%s*(.-)%s*$")
	return { optionId = optionId, tooltip = text ~= "" and text or support.null }
end

return M
