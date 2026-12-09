-- pob_ai engine bridge: picking values out of a PoB calculation output table.
local support = require("pob_ai.support")
local flasks = require("pob_ai.flasks")

local M = { }
local resistanceStats = { }
for _, element in ipairs({ "Fire", "Cold", "Lightning" }) do
	for suffix, field in pairs({ ResistMitigatesHits = "damageShiftTable", ResistMitigatesDots = "damageOverTimeShiftTable", EnemyResistEqualToYours = "enemy" }) do
		resistanceStats[element .. suffix] = { element = element, field = field }
	end
	for suffix, field in pairs({ DamageFromHitsTakenAsOther = "damageShiftTable", DamageOverTimeTakenAsOther = "damageOverTimeShiftTable" }) do
		resistanceStats[element .. suffix] = { element = element, field = field, shifted = true }
	end
end

local function resistanceValue(actor, stat)
	-- CalcDefence가 피해 종류별로 계산한 잔여 비율을 읽어 피격과 지속 피해를 각각 검증한다.
	if stat.shifted then return 100 - actor[stat.field][stat.element][stat.element] end
	if stat.field == "enemy" then
		return actor.modDB:Flag(nil, "Enemy"..stat.element.."ResistEqualToYours") and 1 or 0
	end
	if actor.modDB:Flag(nil, "SelfIgnore"..stat.element.."Resistance") then return 0 end
	-- 전환 후 다른 원소나 물리 피해가 이 저항으로 들어오는 경우도 포함한다.
	for _, destinations in pairs(actor[stat.field]) do
		if destinations[stat.element] > 0 then return 1 end
	end
	return 0
end
local uptimeStats = { }
for index = 1, 5 do
	for stat, field in pairs({ MinUptime = "minUptime", AvgUptime = "avgUptime" }) do
		uptimeStats["Flask" .. index .. stat] = { slot = index, field = field }
	end
end

local function withUptime(selectStats, requested)
	return function(output, env)
		local chosen = selectStats(output, env)
		local states = flasks.slots(env)
		for name, stat in pairs(requested) do
			local state = states[stat.slot]
			if state then chosen[name] = state[stat.field] end
		end
		return chosen
	end
end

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

-- PoE2's CalcPerform uses this floor even when a legacy item reduces the raw sum below one.
function M.surroundedMinimum(actor)
	if actor.output.SurroundedRadius then
		return math.max(1, actor.modDB:Sum("BASE", nil, "SurroundedMinimum"))
	end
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
		return withUptime(function(output, env)
			local chosen = all(output)
			chosen.SurroundedMinimum = M.surroundedMinimum(env.player)
			for name, stat in pairs(resistanceStats) do
				if stat.shifted then chosen[name] = resistanceValue(env.player, stat) end
			end
			return chosen
		end, uptimeStats), all, true, true
	end
	if type(param) ~= "table" then
		support.fail("invalid_argument", "'stats' must be omitted, \"all\" or an array of output names")
	end
	local requested, resistance = { }, { }
	local needsSurroundedMinimum = false
	for _, name in ipairs(param) do
		if type(name) ~= "string" then
			support.fail("invalid_argument", "'stats' entries must be strings")
		end
		requested[name] = uptimeStats[name]
		resistance[name] = resistanceStats[name]
		if name == "SurroundedMinimum" then needsSurroundedMinimum = true end
	end
	local function selectNamed(output, env)
		local chosen = pick(output, param)
		if needsSurroundedMinimum then chosen.SurroundedMinimum = M.surroundedMinimum(env.player) end
		for name, stat in pairs(resistance) do chosen[name] = resistanceValue(env.player, stat) end
		return chosen
	end
	local needsUptime = next(requested) ~= nil
	return needsUptime and withUptime(selectNamed, requested) or selectNamed, function()
		-- Explicit names address minion values through "Minion.<name>".
		return nil
	end, needsUptime, needsSurroundedMinimum or next(resistance) ~= nil
end

return M
