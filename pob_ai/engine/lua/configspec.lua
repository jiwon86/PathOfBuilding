-- pob_ai engine bridge: the options of PoB's Configuration tab and the values they take.
local support = require("pob_ai.support")

local M = { }

-- 영구 설정과 가상 케이스 모두 PoB가 한 줄 전체를 해석할 수 있는지 확인한다.
function M.customLine(line)
	local text = StripEscapes(line):match("^%s*(.-)%s*$")
	if text == "" or line:find("[\r\n]") then
		return text, false
	end
	local mods, extra = modLib.parseMod(text)
	return text, mods and not extra
end

local NUMERIC = { count = true, integer = true, countAllowZero = true, float = true }
local WHOLE = { count = true, integer = true, countAllowZero = true }

local optionList
local optionsByVar

--- PoB's own option table (Modules/ConfigOptions), indexed by variable name on first use.
local function load()
	if optionList then
		return
	end
	optionList, optionsByVar = { }, { }
	local section
	for _, varData in ipairs(require("Modules.ConfigOptions")) do
		if varData.section then
			section = varData.section
		elseif varData.var then
			local option = { varData = varData, section = section }
			optionList[#optionList + 1] = option
			optionsByVar[varData.var] = option
		end
	end
end

--- Every option in PoB's order, as { varData, section }.
function M.options()
	load()
	return optionList
end

--- The value an option has while nothing is set.
function M.default(varData)
	if varData.defaultIndex then
		return varData.list[varData.defaultIndex].val
	end
	-- CalcDefence uses Average when the option is unset, and clearing a native boss
	-- skill writes that same value when its damage type control becomes editable.
	if varData.var == "enemyDamageType" and varData.defaultState == nil then
		return "Average"
	end
	return varData.defaultState
end

--- Whether a value says the same as leaving the option alone. An unticked checkbox does, and so
--- does a count of zero, which ConfigTab:BuildModList skips except for the kind that allows zero.
function M.isDefault(varData, value)
	local default = M.default(varData)
	if varData.type == "check" then
		return (value or false) == (default or false)
	end
	if value == 0 and default == nil and NUMERIC[varData.type] and varData.type ~= "countAllowZero" then
		return true
	end
	return value == default
end

local function check(varData, value)
	local kind = varData.type
	if kind == "check" then
		if type(value) ~= "boolean" then
			support.fail("invalid_argument", "config '" .. varData.var .. "' is a checkbox and needs true or false")
		end
	elseif NUMERIC[kind] then
		if type(value) ~= "number" or value ~= value or value == math.huge or value == -math.huge then
			support.fail("invalid_argument", "config '" .. varData.var .. "' needs a number")
		end
		if WHOLE[kind] and value ~= math.floor(value) then
			support.fail("invalid_argument", "config '" .. varData.var .. "' needs a whole number")
		end
	elseif kind == "list" then
		local valid = support.array()
		for _, choice in ipairs(varData.list) do
			if choice.val == value then
				return
			end
			valid[#valid + 1] = choice.val
		end
		support.fail("invalid_argument", "config '" .. varData.var .. "' does not accept " .. tostring(value), { choices = valid })
	elseif kind == "text" then
		if type(value) ~= "string" then
			support.fail("invalid_argument", "config '" .. varData.var .. "' needs text")
		end
	else
		support.fail("invalid_argument", "config '" .. varData.var .. "' has type '" .. tostring(kind) .. "', which the bridge cannot set")
	end
end

--- Check an object of option name to value (null restores the default) and return it as a list of
--- { var, value } that can be written to a config set. `what` names the object in error messages.
function M.changes(values, what)
	load()
	if values == nil or values == support.null then
		return { }
	end
	if type(values) ~= "table" then
		support.fail("invalid_argument", "'" .. what .. "' must be an object of option name to value")
	end
	local changes = { }
	for var, value in pairs(values) do
		local option = optionsByVar[var]
		if not option then
			support.fail("invalid_argument", "unknown config option '" .. tostring(var) .. "'")
		end
		if value == support.null then
			changes[#changes + 1] = { var = var, value = M.default(option.varData) }
		else
			check(option.varData, value)
			changes[#changes + 1] = { var = var, value = value }
		end
	end
	return changes
end

--- The config set PoB calculates with.
function M.activeSet()
	local configTab = build.configTab
	return configTab.configSets[configTab.activeConfigSetId]
end

return M
