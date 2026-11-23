-- pob_ai engine bridge: skill gems by name, and gem instances as PoB's socket groups hold them.
local support = require("pob_ai.support")

local M = { }

--- Find a gem by its exact name (case-insensitive). Supports are accepted with or without " Support".
function M.find(name)
	local key = name:lower()
	local gemId = data.gemForBaseName[key] or data.gemForBaseName[key .. " support"]
	local gemData = gemId and data.gems[gemId]
	if not gemData then
		support.fail("unknown_gem", "Path of Building has no gem named '" .. name .. "'")
	end
	return gemData
end

--- A gem instance for a socket group from {name, level?, quality?, enabled?, count?}. `where` names
--- the place in error messages. SkillsTab:ProcessSocketGroup has to run on the group afterwards.
function M.instance(spec, where)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", where .. ": every gem must be an object with a 'name'")
	end
	local gemData = M.find(support.required(spec, "name", "string"))
	local level = support.optional(spec, "level", "number", gemData.naturalMaxLevel)
	local quality = support.optional(spec, "quality", "number", 0)
	local count = support.optional(spec, "count", "number", 1)
	if level < 1 or level ~= math.floor(level) or quality < 0 or quality ~= math.floor(quality) or count < 1 or count ~= math.floor(count) then
		support.fail("invalid_argument", where .. ": gem '" .. gemData.name .. "' needs a whole level >= 1, quality >= 0 and count >= 1")
	end
	return {
		gemId = gemData.id,
		nameSpec = gemData.name,
		level = level,
		quality = quality,
		count = count,
		enabled = support.optional(spec, "enabled", "boolean", true),
		enableGlobal1 = true,
		enableGlobal2 = true,
	}
end

--- Fail unless PoB resolved every gem of a processed socket group.
function M.requireResolved(socketGroup, where)
	for _, gemInstance in ipairs(socketGroup.gemList) do
		if gemInstance.errMsg or not gemInstance.gemData then
			support.fail("unknown_gem", where .. ": " .. StripEscapes(gemInstance.errMsg or ("gem '" .. tostring(gemInstance.nameSpec) .. "' could not be resolved")))
		end
	end
end

--- Check a what-if gem change {group, index, name | null, level?, quality?} against the active skill
--- set and return it in a form M.with can apply. A name replaces the gem at `index` or, one past the
--- end, adds a gem; null takes the gem at `index` out.
function M.change(spec, where)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", where .. ": 'gem' must be an object with 'group' and 'index'")
	end
	local groupIndex = support.integer(support.required(spec, "group", "number"), "gem group")
	local socketGroup = build.skillsTab.socketGroupList[groupIndex]
	if not socketGroup then
		support.fail("invalid_argument", where .. ": there is no socket group " .. groupIndex)
	end
	if socketGroup.source then
		support.fail("invalid_argument", where .. ": socket group " .. groupIndex .. " is granted by " .. socketGroup.source .. " and cannot be changed")
	end
	local index = support.integer(support.required(spec, "index", "number"), "gem index")
	local count = #socketGroup.gemList
	local removes = spec.name == nil or spec.name == support.null
	if index < 1 or index > count + 1 or (removes and index > count) then
		support.fail("invalid_argument", where .. ": socket group " .. groupIndex .. " has " .. count .. " gems; index " .. index .. " is out of range")
	end
	return {
		socketGroup = socketGroup,
		index = index,
		instance = not removes and M.instance(spec, where) or nil,
		where = where,
	}
end

--- Run `fn` while the gem change is in place, then put the socket group back as it was.
function M.with(change, fn)
	local socketGroup, gemList = change.socketGroup, change.socketGroup.gemList
	local original = { }
	for index, gemInstance in ipairs(gemList) do
		original[index] = gemInstance
	end
	local function restore()
		wipeTable(gemList)
		for index, gemInstance in ipairs(original) do
			gemList[index] = gemInstance
		end
		build.skillsTab:ProcessSocketGroup(socketGroup)
	end

	if change.instance then
		gemList[change.index] = change.instance
	else
		table.remove(gemList, change.index)
	end
	build.skillsTab:ProcessSocketGroup(socketGroup)
	local ok, result = pcall(function()
		M.requireResolved(socketGroup, change.where)
		return fn()
	end)
	restore()
	if not ok then
		error(result, 0)
	end
	return result
end

--- JSON description of a gem of PoB's database.
function M.describe(gemData)
	local grantedEffect = gemData.grantedEffect
	local tags = support.array()
	for tag, set in pairs(gemData.tags or { }) do
		if set == true then
			tags[#tags + 1] = tag
		end
	end
	table.sort(tags)
	return {
		name = gemData.name,
		support = grantedEffect.support and true or false,
		tags = tags,
		-- The game's own description of what the gem does.
		description = grantedEffect.description,
		levelReq = grantedEffect.levels[1] and grantedEffect.levels[1].levelRequirement or 1,
		maxLevel = gemData.naturalMaxLevel,
		-- Awakened supports and the Enlighten/Empower/Enhance kind: rarer than ordinary gems.
		exceptional = (gemData.tagString or ""):match("Exceptional") and true or false,
		vaal = gemData.vaalGem and true or false,
		legacy = grantedEffect.legacy and true or false,
		unsupported = grantedEffect.unsupported and true or false,
	}
end

--- The gems PoB offers in its gem dropdown.
function M.list()
	local gems = support.array()
	for _, gemData in pairs(data.gems) do
		if not gemData.grantedEffect.hideFromGemList then
			gems[#gems + 1] = M.describe(gemData)
		end
	end
	table.sort(gems, function(a, b)
		return a.name < b.name
	end)
	return gems
end

return M
