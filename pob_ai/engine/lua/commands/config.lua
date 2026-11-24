-- pob_ai engine bridge commands: config.*
-- The Configuration tab: the scenario a build is evaluated in (enemy, conditions, charges, custom mods).
local support = require("pob_ai.support")
local configspec = require("pob_ai.configspec")

local commands = { }

local function customModsText(configSet)
	local blocks = { }
	for _, block in ipairs(configSet.customModsList or { }) do
		if block.enabled ~= false and block.text and #block.text > 0 then
			blocks[#blocks + 1] = block.text
		end
	end
	return table.concat(blocks, "\n")
end

local function currentConfig()
	local configSet = configspec.activeSet()
	local values, placeholders, changed = support.object(), support.object(), support.object()
	for _, option in ipairs(configspec.options()) do
		local var = option.varData.var
		local value = support.scalar(configSet.input[var])
		if value ~= nil then
			values[var] = value
			-- A new build already holds the defaults of many options; `changed` leaves those out.
			if not configspec.isDefault(option.varData, value) then
				changed[var] = value
			end
		end
		-- Placeholders are the values PoB fills in itself (e.g. boss stats) while the field is empty.
		local placeholder = support.scalar(configSet.placeholder[var])
		if placeholder ~= nil then
			placeholders[var] = placeholder
		end
	end
	return support.object({ values = values, changed = changed, placeholders = placeholders, customMods = customModsText(configSet) })
end

--- Lines of custom modifier text that PoB cannot fully parse (it would silently ignore them).
local function unparsedLines(text)
	local lines = support.array()
	for line in text:gmatch("[^\r\n]+") do
		local stripped, parsed = configspec.customLine(line)
		if #stripped > 0 and not parsed then
			lines[#lines + 1] = stripped
		end
	end
	return lines
end

--- Every option of PoB's Configuration tab.
commands["config.options"] = function(params)
	local withVisibility = support.optional(params, "visibility", "boolean", false)
	local options = support.array()
	for _, option in ipairs(configspec.options()) do
		local varData = option.varData
		local entry = {
			var = varData.var,
			type = varData.type,
			section = option.section,
			label = type(varData.label) == "string" and StripEscapes(varData.label) or nil,
			default = support.scalar(configspec.default(varData)),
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
				entry.choices[#entry.choices + 1] = { value = choice.val, label = type(choice.label) == "string" and StripEscapes(choice.label) or nil }
			end
		end
		options[#options + 1] = entry
	end
	return support.object({ options = options })
end

--- Current values of the active config set.
commands["config.get"] = function()
	support.requireBuild()
	return currentConfig()
end

--- Change config values. `values` maps option names to a value, or to null to restore the default.
--- `customMods` replaces the custom modifier text. Nothing is applied unless everything is valid.
commands["config.set"] = function(params)
	support.requireBuild()
	local changes = configspec.changes(params.values, "values")
	local customMods = support.optional(params, "customMods", "string")
	if customMods then
		local rejected = unparsedLines(customMods)
		if #rejected > 0 then
			support.fail("unsupported_modifier", "Path of Building cannot parse " .. #rejected .. " custom modifier line(s)", { lines = rejected })
		end
	end

	local configTab = build.configTab
	local configSet = configspec.activeSet()
	for _, change in ipairs(changes) do
		configSet.input[change.var] = change.value
	end
	if customMods then
		configSet.customModsList = { { title = "Default", enabled = true, text = customMods } }
		configSet.input.customMods = nil
	end
	configTab:UpdateControls()
	configTab:BuildModList()
	build.modFlag = true
	support.rebuild()
	return currentConfig()
end

return commands
