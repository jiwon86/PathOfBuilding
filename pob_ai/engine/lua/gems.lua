-- pob_ai engine bridge: skill gems by name, and gem instances as PoB's socket groups hold them.
local support = require("pob_ai.support")

local M = { }

local typeNames = { }
for name, id in pairs(SkillType) do
	typeNames[id] = name
end

function M.typeName(id)
	return typeNames[id] or support.fail("unsupported_modifier", "modifier has an unknown SkillType: " .. tostring(id))
end

local function typeExpression(ids)
	local names = support.array()
	for _, id in ipairs(ids or { }) do
		names[#names + 1] = M.typeName(id)
	end
	return names
end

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
	local parts = gemData.grantedEffect.parts
	local part = support.optional(spec, "skillPart", "number")
	if part then
		if not parts or not parts[part] then
			support.fail("invalid_argument", where .. ": unknown skillPart for " .. gemData.name)
		end
	elseif parts and parts[1] and parts[1].stages then
		-- 새 젬에는 PoB가 직접 계산하는 지속 가능 모드를 사용한다. 원본 XML의 선택은 유지한다.
		for index, candidate in ipairs(parts) do
			if candidate.name:find("Maximum Sustainable", 1, true) then
				part = index
				break
			end
		end
	end
	if level < 1 or level ~= math.floor(level) or quality < 0 or quality ~= math.floor(quality) or count < 1 or count ~= math.floor(count) then
		support.fail("invalid_argument", where .. ": gem '" .. gemData.name .. "' needs a whole level >= 1, quality >= 0 and count >= 1")
	end
	return {
		gemId = gemData.id,
		skillPart = part,
		skillPartCalcs = part,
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

function M.group(spec, groupIndex)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", "every socket group must be an object with 'gems'")
	end
	local slot = support.optional(spec, "slot", "string")
	if slot then
		local slotControl = build.itemsTab.slots[slot]
		if not slotControl or slotControl.nodeId or slotControl.controls.activate then
			support.fail("invalid_argument", "group " .. groupIndex .. ": '" .. slot .. "' is not an equipment slot")
		end
	end
	local socketGroup = {
		label = support.optional(spec, "label", "string", ""),
		slot = slot,
		enabled = support.optional(spec, "enabled", "boolean", true),
		includeInFullDPS = support.optional(spec, "includeInFullDPS", "boolean", false),
		mainActiveSkill = support.integer(support.optional(spec, "mainActiveSkill", "number", 1), "mainActiveSkill"),
		mainActiveSkillCalcs = 1,
		gemList = { },
	}
	local where = "group " .. groupIndex
	for _, gemSpec in ipairs(support.list(spec, "gems")) do
		socketGroup.gemList[#socketGroup.gemList + 1] = M.instance(gemSpec, where)
	end
	if #socketGroup.gemList == 0 then
		support.fail("invalid_argument", where .. " has no gems")
	end
	build.skillsTab:ProcessSocketGroup(socketGroup)
	M.requireResolved(socketGroup, where)
	return socketGroup
end

--- Check a what-if gem change {group, index, name | null, level?, quality?} against the active skill
--- set and return it in a form M.with can apply. A name replaces the gem at `index` or, one past the
--- end, adds a gem; null takes the gem at `index` out.
function M.change(spec, where)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", where .. ": 'gem' must be an object with 'group' and 'index'")
	end
	local groupIndex = support.integer(support.required(spec, "group", "number"), "gem group")
	local groups = build.skillsTab.socketGroupList
	local socketGroup = groups[groupIndex]
	local append = groupIndex == #groups + 1
	local slot = support.optional(spec, "slot", "string")
	if slot then
		local control = build.itemsTab.slots[slot]
		if not append or not control or control.nodeId or control.controls.activate then
			support.fail("invalid_argument", where .. ": 'slot' must be equipment for a new socket group")
		end
	end
	if append then
		socketGroup = { enabled = true, label = "", slot = slot, mainActiveSkill = 1, mainActiveSkillCalcs = 1, gemList = { } }
	end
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
		append = append,
		index = index,
		instance = not removes and M.instance(spec, where) or nil,
		where = where,
	}
end

-- An incompatible gem still occupies a socket and can raise attribute requirements. Partition
-- these candidates by their actual native requirements and colours, never by damage alone.
local eligibilityEnv, eligibilityGroups
local function independentSkills(env, group)
	if not group.enabled or next(env.crossLinkedSupportGroups) then return false end
	local db = env.player.modDB
	while db do
		if db.mods.SocketProperty or db.mods.GroupProperty then return false end
		for _, mod in ipairs(db.mods.GemProperty or { }) do
			if mod.value.key == "req" then return false end
		end
		db = db.parent
	end
	local skills, linked = { }, { }
	for _, active in ipairs(env.player.activeSkillList) do
		if active.socketGroup == group then
			if active.minion or active.skillTypes[SkillType.Minion] or active.triggeredBy then return false end
			for _, sup in ipairs(active.supportList) do
				local effect = sup.grantedEffect
				if next(effect.addSkillTypes or { }) then return false end
				linked[effect.id] = true
				if effect.plusVersionOf then linked[effect.plusVersionOf] = true end
			end
			skills[#skills + 1] = active
		elseif group.slot and active.socketGroup and active.socketGroup.slot == group.slot and active.socketGroup.source then
			return false
		end
	end
	return #skills > 0 and { skills = skills, linked = linked, inactive = { } }
end

function M.inactiveSupportKey(change)
	if change.append or not change.instance then return end
	local group = change.socketGroup
	local old = group.gemList[change.index]
	if old and (not old.gemData or not old.gemData.grantedEffect.support or old.gemData.secondaryGrantedEffect) then return end
	local gem = data.gems[change.instance.gemId]
	local effect = gem.grantedEffect
	if not effect.support or gem.secondaryGrantedEffect or next(effect.addSkillTypes or { })
		or effect.isTrigger or effect.name == "Combustion" then return end
	local env = build.calcsTab.mainEnv
	if eligibilityEnv ~= env then eligibilityEnv, eligibilityGroups = env, { } end
	if eligibilityGroups[group] == nil then eligibilityGroups[group] = independentSkills(env, group) end
	local context = eligibilityGroups[group]
	if not context or context.linked[effect.id] or (effect.plusVersionOf and context.linked[effect.plusVersionOf]) then return end
	if context.inactive[effect] == nil then
		context.inactive[effect] = true
		for _, active in ipairs(context.skills) do
			if calcLib.canGrantedEffectSupportActiveSkill(effect, active) then context.inactive[effect] = false; break end
		end
	end
	if not context.inactive[effect] then return end
	local level = effect.levels[change.instance.level]
	if not level then return end -- ProcessSocketGroup owns level normalization.
	local req = level.levelRequirement
	return table.concat({ tostring(group), change.index, req,
		calcLib.getGemStatRequirement(req, true, gem.reqStr), calcLib.getGemStatRequirement(req, true, gem.reqDex),
		calcLib.getGemStatRequirement(req, true, gem.reqInt), gem.tags.strength and 1 or 0,
		gem.tags.dexterity and 1 or 0, gem.tags.intelligence and 1 or 0 }, ":")
end

--- 검증한 교체를 실제 그룹에 적용한다. 가상 계산이나 실패 시 원래 젬 인스턴스를 복원한다.
function M.withChange(change, fn, commit)
	local socketGroup, gemList = change.socketGroup, change.socketGroup.gemList
	local groups = build.skillsTab.socketGroupList
	local original = { }
	for index, gemInstance in ipairs(gemList) do
		original[index] = gemInstance
	end
	local function restore()
		if change.append then
			for index, group in ipairs(groups) do
				if group == socketGroup then table.remove(groups, index); break end
			end
			return
		end
		wipeTable(gemList)
		for index, gemInstance in ipairs(original) do
			gemList[index] = gemInstance
		end
		build.skillsTab:ProcessSocketGroup(socketGroup)
	end

	if change.append then
		groups[#groups + 1] = socketGroup
	end
	if change.instance then
		gemList[change.index] = change.instance
	elseif change.index then
		table.remove(gemList, change.index)
	end
	local ok, result = pcall(function()
		build.skillsTab:ProcessSocketGroup(socketGroup)
		M.requireResolved(socketGroup, change.where)
		return fn()
	end)
	if not (commit and ok) then
		restore()
		if commit then
			support.rebuild()
		end
	end
	if not ok then
		error(result, 0)
	end
	return result
end

--- JSON description of a gem of PoB's database.
function M.reservesLife(effect)
	for _, stat in ipairs(effect.stats or { }) do
		if stat == "base_skill_reserve_life_instead_of_mana" then return true end
	end
	return false
end

function M.isExceptional(gemData)
	return (gemData.tagString or ""):match("Exceptional") ~= nil or gemData.name:match("^Awakened ") ~= nil
end

function M.describe(gemData, withTypes, withLevels)
	local grantedEffect = gemData.grantedEffect
	local tags = support.array()
	for tag, set in pairs(gemData.tags or { }) do
		if set == true then
			tags[#tags + 1] = tag
		end
	end
	table.sort(tags)
	local entry = {
		name = gemData.name,
		support = grantedEffect.support and true or false,
		tags = tags,
		-- The game's own description of what the gem does.
		description = grantedEffect.description,
		levelReq = grantedEffect.levels[1] and grantedEffect.levels[1].levelRequirement or 1,
		maxLevel = gemData.naturalMaxLevel,
		-- Awakened supports and the Enlighten/Empower/Enhance kind: rarer than ordinary gems.
		exceptional = M.isExceptional(gemData),
		vaal = gemData.vaalGem and true or false,
		legacy = grantedEffect.legacy and true or false,
		unsupported = grantedEffect.unsupported and true or false,
	}
	if grantedEffect.parts then
		entry.parts = support.array()
		for _, part in ipairs(grantedEffect.parts) do
			table.insert(entry.parts, part.name)
		end
	end
	if withTypes then
		entry.reservesLife = M.reservesLife(grantedEffect) or nil
		if grantedEffect.support then
			entry.requiresTypes = typeExpression(grantedEffect.requireSkillTypes)
			entry.excludesTypes = typeExpression(grantedEffect.excludeSkillTypes)
			entry.addsTypes = typeExpression(grantedEffect.addSkillTypes)
		else
			entry.skillTypes = support.array()
			for id, enabled in pairs(grantedEffect.skillTypes or { }) do
				if enabled then
					table.insert(entry.skillTypes, M.typeName(id))
				end
			end
			table.sort(entry.skillTypes)
		end
	end
	if withLevels then
		entry.requirements = support.array()
		for level = 1, gemData.naturalMaxLevel do
			local effect = grantedEffect.levels[level]
			if effect and effect.levelRequirement then
				local req = effect.levelRequirement
				local isSupport = grantedEffect.support
				entry.requirements[#entry.requirements + 1] = { level = level, character = req,
					flatReservation = effect.manaReservationFlat or effect.lifeReservationFlat,
					Str = calcLib.getGemStatRequirement(req, isSupport, gemData.reqStr or 0),
					Dex = calcLib.getGemStatRequirement(req, isSupport, gemData.reqDex or 0),
					Int = calcLib.getGemStatRequirement(req, isSupport, gemData.reqInt or 0) }
			end
		end
	end
	return entry
end

--- The gems PoB offers in its gem dropdown.
function M.list(withTypes, withLevels)
	local gems = support.array()
	for _, gemData in pairs(data.gems) do
		if not gemData.grantedEffect.hideFromGemList then
			gems[#gems + 1] = M.describe(gemData, withTypes, withLevels)
		end
	end
	table.sort(gems, function(a, b)
		return a.name < b.name
	end)
	return gems
end

return M
