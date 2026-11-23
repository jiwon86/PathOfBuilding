-- pob_ai engine bridge: picking values out of a PoB calculation output table.
local support = require("pob_ai.support")

local M = { }

local function resolve(output, name)
	local value = output[name]
	if value ~= nil then
		return value
	end
	-- "MainHand.Accuracy" style paths reach into nested output tables.
	local current = output
	for part in name:gmatch("[^%.]+") do
		if type(current) ~= "table" then
			return nil
		end
		current = current[part]
	end
	return current
end

local function pick(output, names)
	local stats = support.object()
	for _, name in ipairs(names) do
		local value = support.scalar(resolve(output, name))
		if value ~= nil then
			stats[name] = value
		end
	end
	return stats
end

local function all(output)
	local stats = support.object()
	for name, value in pairs(output) do
		if type(name) == "string" then
			local scalar = support.scalar(value)
			if scalar ~= nil then
				stats[name] = scalar
			end
		end
	end
	return stats
end

local function namesOf(displayStats, extraNames)
	local names, seen = { }, { }
	local function add(name)
		if not seen[name] then
			seen[name] = true
			names[#names + 1] = name
		end
	end
	for _, statData in ipairs(displayStats) do
		-- SkillDPS is a per-skill table, not a value.
		if statData.stat and statData.stat ~= "SkillDPS" then
			add(statData.stat .. (statData.childStat and ("." .. statData.childStat) or ""))
		end
	end
	for _, name in ipairs(extraNames or { }) do
		add(name)
	end
	return names
end

--- Turn the `stats` request parameter into functions that extract player and minion stats.
---   absent -> the stats PoB shows in its sidebar
---   "all"  -> every scalar value of the output table
---   array  -> exactly the named values ("Minion.CombinedDPS" style paths are allowed)
---@return fun(output: table): table playerStats
---@return fun(minionOutput: table): table minionStats
function M.selectors(param)
	if param == nil or param == support.null then
		local playerNames = namesOf(build.displayStats, build.extraSaveStats)
		local minionNames = namesOf(build.minionDisplayStats)
		return function(output)
			return pick(output, playerNames)
		end, function(minionOutput)
			return pick(minionOutput, minionNames)
		end
	end
	if param == "all" then
		return all, all
	end
	if type(param) ~= "table" then
		support.fail("invalid_argument", "'stats' must be omitted, \"all\" or an array of output names")
	end
	for _, name in ipairs(param) do
		if type(name) ~= "string" then
			support.fail("invalid_argument", "'stats' entries must be strings")
		end
	end
	return function(output)
		return pick(output, param)
	end, function()
		-- Explicit names address minion values through "Minion.<name>".
		return nil
	end
end

return M
