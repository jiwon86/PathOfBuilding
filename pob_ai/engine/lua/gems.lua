-- pob_ai engine bridge: skill gems by name, and gem instances as PoB's socket groups hold them.
local support = require("pob_ai.support")

local M = { }
local isPoE2 = support.isPoE2
local socketColors = { "str", "dex", "int", "white" }

-- Both SkillsTab:ProcessSocketGroup implementations use the native granted effect color.
function M.socketColor(grantedEffect)
	return socketColors[grantedEffect and grantedEffect.color] or "white"
end

--- PoB2 may attach catalogue data to a skill granted by a weapon or a passive.
function M.isSocketed(instance)
	return instance.gemData ~= nil and not (instance.fromItem or instance.fromTree or instance.fromNode)
end

local typeNames = { }
for name, id in pairs(SkillType) do
	typeNames[id] = name
end

--- Whether PoB's gem dropdown offers the gem for a socket (GemSelectControl:PopulateGemList). The
--- 3.30 imbued-only supports (Constriction, Destitution and the like) are never socketed: the game
--- only ever has them as a skill's imbued support.
function M.offered(gemData)
	local effect = gemData.grantedEffect
	return not effect.hideFromGemList and not effect.imbuedOnly
end

--- PoE 2 업스트림 데이터에서 Tier > 0인 정식 각인 스킬 젬(예: Living Bomb)에
--- 잘못 남아 있는 fromItem 플래그를 부팅 시 제거해 목록·장착·검증 일관성을 맞춘다.
function M.normalizeEngravableGems()
	if not isPoE2 or type(data) ~= "table" or type(data.gems) ~= "table" then
		return
	end
	for _, gemData in pairs(data.gems) do
		local effect = gemData.grantedEffect
		if effect
			and not effect.support
			and (gemData.Tier or 0) > 0
			and gemData.tags
			and gemData.tags.grants_active_skill
			and effect.fromItem
		then
			effect.fromItem = nil
		end
	end
end

function M.typeName(id)
	return typeNames[id] or support.fail("unsupported_modifier", "modifier has an unknown SkillType: " .. tostring(id))
end

function M.mainEnvFlags(skill)
	-- PoB2 keeps flags on the stat set calculated for this skill.
	return skill.skillFlags or skill.activeEffect.statSet.skillFlags
end

local function typeExpression(ids)
	local names = support.array()
	for _, id in ipairs(ids or { }) do
		names[#names + 1] = M.typeName(id)
	end
	return names
end

--- Find a gem by its exact name (case-insensitive). Supports are accepted with or without " Support".
function M.find(name, preferSupport, explicitSupport)
	local key = name:lower()
	local supportKey = key .. " support"
	local exactId = data.gemForBaseName[key]
	local supportId = data.gemForBaseName[supportKey]
	local function matchesKind(cand)
		if not cand or not cand.grantedEffect then
			return false
		end
		if explicitSupport == nil then
			return true
		end
		return (cand.grantedEffect.support == true) == explicitSupport
	end
	local firstId, secondId
	if preferSupport then
		firstId, secondId = supportId, exactId
	else
		firstId, secondId = exactId, supportId
	end
	-- The preferred name can be missing. Still use PoB's other indexed
	-- match before scanning display names shared by item-only effects.
	local function indexedGem(id)
		local cand = id and data.gems[id]
		if matchesKind(cand) then return cand end
	end
	local gemData = indexedGem(firstId) or indexedGem(secondId)
	-- PoB2 renames its generic Spectre and Companion entries after building the native name index.
	if not gemData then
		for _, candidate in pairs(data.gems) do
			local cname = candidate.name and candidate.name:lower()
			if (cname == key or (explicitSupport ~= false and cname == supportKey)) and matchesKind(candidate) then
				gemData = candidate
				break
			end
		end
	end
	if not gemData then
		if explicitSupport ~= nil then
			local kindLabel = explicitSupport and "support" or "skill"
			support.fail("unknown_gem", "Path of Building has no " .. kindLabel .. " gem named '" .. name .. "'")
		end
		support.fail("unknown_gem", "Path of Building has no gem named '" .. name .. "'")
	end
	return gemData
end

-- PoE2 engraving starts at the gem's tier. Return the lowest character requirement
-- and, when a character level is supplied, the highest gem level it can use.
local function engravingLevels(gemData, characterLevel)
	local effect, tier = gemData.grantedEffect, gemData.Tier or 0
	if tier <= 0 or effect.support or effect.fromItem or effect.fromTree then
		return nil
	end
	local minimum, available
	for level = tier, gemData.naturalMaxLevel do
		local row = effect.levels[level]
		local required = row and row.levelRequirement
		if required then
			minimum = minimum and math.min(minimum, required) or required
			if characterLevel and required <= characterLevel then
				available = level
			end
		end
	end
	return minimum, available
end

--- A gem instance for a socket group from {name, level?, quality?, enabled?, count?, support?}. `where` names
--- the place in error messages. SkillsTab:ProcessSocketGroup has to run on the group afterwards.
function M.instance(spec, where, preferSupport)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", where .. ": every gem must be an object with a 'name'")
	end
	local explicitSupport = support.optional(spec, "support", "boolean")
	if explicitSupport ~= nil then
		preferSupport = explicitSupport
	end
	local gemData = M.find(support.required(spec, "name", "string"), preferSupport, explicitSupport)
	if explicitSupport ~= nil and (gemData.grantedEffect.support == true) ~= explicitSupport then
		local kindLabel = explicitSupport and "support" or "skill"
		support.fail("invalid_argument", where .. ": " .. gemData.name .. " is not a " .. kindLabel .. " gem")
	end
	if gemData.grantedEffect.imbuedOnly then
		support.fail("invalid_argument", where .. ": " .. gemData.name .. " is only ever a skill's imbued support and cannot be socketed")
	end
	local level = support.optional(spec, "level", "number")
	if not level and isPoE2 and not gemData.grantedEffect.support then
		local minimum
		minimum, level = engravingLevels(gemData, build.characterLevel)
		if not minimum then
			support.fail("invalid_argument", where .. ": " .. gemData.name .. " is not an engravable skill gem")
		end
		if not level then
			support.fail("invalid_argument", where .. ": " .. gemData.name .. " requires a higher character level")
		end
	end
	level = level or gemData.naturalMaxLevel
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
	for index, gemInstance in ipairs(socketGroup.gemList) do
		local granted = isPoE2 and socketGroup.source and index == 1 and gemInstance.grantedEffect
		if gemInstance.errMsg or not (gemInstance.gemData or granted) then
			support.fail("unknown_gem", where .. ": " .. StripEscapes(gemInstance.errMsg or ("gem '" .. tostring(gemInstance.nameSpec) .. "' could not be resolved")))
		end
	end
end

-- 새 그룹과 기존 그룹 편집은 같은 입력 검증을 사용한다.
function M.configureWeaponSets(group, sets)
	if not support.isPoE2 then
		support.fail("invalid_argument", "skill group weapon sets require PoE 2")
	end
	local count = require("pob_ai.poe2_weapon_set3").weaponSetCount(build.spec)
	if #sets == 0 or #sets > count then
		support.fail("invalid_argument", "weaponSets must contain at least one unlocked set")
	end
	local chosen = { }
	for index, set in pairs(sets) do
		if type(index) ~= "number" or index < 1 or index > #sets or index % 1 ~= 0 then
			support.fail("invalid_argument", "weaponSets must be an array")
		end
		set = support.integer(set, "weapon set")
		if set < 1 or set > count or chosen[set] then
			support.fail("invalid_argument", "weaponSets must contain distinct unlocked sets")
		end
		chosen[set] = true
	end
	group.set1, group.set2, group.set3 = chosen[1] == true, chosen[2] == true, chosen[3] == true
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
		if slotControl.weaponSet == 3 and not require("pob_ai.poe2_weapon_set3").isUnlocked(build.spec) then
			support.fail("invalid_argument", "group " .. groupIndex .. ": weapon set 3 is locked")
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
	local weaponSets = support.list(spec, "weaponSets", true)
	if weaponSets then M.configureWeaponSets(socketGroup, weaponSets) end
	local where = "group " .. groupIndex
	for index, gemSpec in ipairs(support.list(spec, "gems")) do
		socketGroup.gemList[index] = M.instance(gemSpec, where, isPoE2 and index > 1)
	end
	if #socketGroup.gemList == 0 then
		support.fail("invalid_argument", where .. " has no gems")
	end
	build.skillsTab:ProcessSocketGroup(socketGroup)
	M.requireResolved(socketGroup, where)
	return socketGroup
end

local function socketedEffect(instance)
	return instance and (instance.grantedEffect or (instance.gemData and instance.gemData.grantedEffect))
end

local function requireLevel(effect, level, where)
	if level and (not effect.levels or not effect.levels[level]) then
		support.fail("invalid_argument", where .. ": " .. effect.name .. " has no data for level " .. level)
	end
end

local function gemEdits(spec, old, where)
	local effect = socketedEffect(old)
	if not M.isSocketed(old) or not effect then
		support.fail("invalid_argument", where .. ": the socket has no editable gem")
	end
	local edits = {
		level = support.optional(spec, "level", "number"),
		quality = support.optional(spec, "quality", "number"),
		count = support.optional(spec, "count", "number"),
		enabled = support.optional(spec, "enabled", "boolean"),
	}
	for _, key in ipairs({ "level", "quality", "count" }) do
		local value = edits[key]
		local minimum = key == "quality" and 0 or 1
		if value and (value < minimum or value == math.huge or value ~= math.floor(value)) then
			support.fail("invalid_argument", where .. ": gem " .. key .. " must be a whole number >= " .. minimum)
		end
	end
	requireLevel(effect, edits.level, where)
	local part = support.optional(spec, "skillPart", "number")
	if part and not (effect.parts and effect.parts[part]) then
		support.fail("invalid_argument", where .. ": unknown skillPart for " .. effect.name)
	end
	edits.skillPart, edits.skillPartCalcs = part, part
	return edits
end

--- Check a gem change against the active skill set. A new name replaces or appends a gem; null
--- removes it. Patch requests can omit the name or keep the same gem to edit only supplied fields.
function M.change(spec, where, patch)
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
	if socketGroup.source and not isPoE2 then
		support.fail("invalid_argument", where .. ": socket group " .. groupIndex .. " is granted by " .. socketGroup.source .. " and cannot be changed")
	end
	local index = support.integer(support.required(spec, "index", "number"), "gem index")
	local count = #socketGroup.gemList
	local name = spec.name
	local removes = name == support.null or (not patch and name == nil)
	if index < 1 or index > count + 1 or ((removes or name == nil) and index > count) then
		support.fail("invalid_argument", where .. ": socket group " .. groupIndex .. " has " .. count .. " gems; index " .. index .. " is out of range")
	end
	local old = socketGroup.gemList[index]
	local oldEffect = socketedEffect(old)
	-- PoE2 패시브·장비가 부여한 메타 스킬(예: Tree:59913 Called Shots)은 내장 메타 보조 효과
	-- (additionalGrantedEffects/grantedEffectList/secondaryGrantedEffect)가 허용하는 액티브 스킬 젬도
	-- 2번 이후 슬롯에 소켓 연결·수정·해제할 수 있다.
	local metaSupports = { }
	if socketGroup.source and isPoE2 and not socketGroup.noSupports then
		local rootGem = socketGroup.gemList[1]
		local rootEffect = rootGem and socketedEffect(rootGem)
		local seenMeta = { }
		local function collectMeta(list)
			if type(list) ~= "table" then return end
			for _, extra in ipairs(list) do
				if extra and extra ~= rootEffect and extra.support and not seenMeta[extra] then
					seenMeta[extra] = true
					metaSupports[#metaSupports + 1] = extra
				end
			end
		end
		if rootGem and rootGem.gemData then
			collectMeta(rootGem.gemData.additionalGrantedEffects)
			collectMeta(rootGem.gemData.grantedEffectList)
			if rootGem.gemData.secondaryGrantedEffect then
				collectMeta({ rootGem.gemData.secondaryGrantedEffect })
			end
		end
		if rootEffect and rootEffect.additionalGrantedEffects then
			collectMeta(rootEffect.additionalGrantedEffects)
		end
	end
	local function metaAcceptsActive(gemData, effect)
		if #metaSupports == 0 or not effect or effect.support then return false end
		local player = build.calcsTab and build.calcsTab.mainEnv and build.calcsTab.mainEnv.player
		local grantedList = (gemData and gemData.grantedEffectList) or { effect }
		for _, activeEff in ipairs(grantedList) do
			if activeEff and not activeEff.support then
				local probeSkill = {
					actor = player,
					activeEffect = {
						grantedEffect = activeEff,
						gemData = gemData,
						level = 1,
						quality = 0,
					},
					skillTypes = activeEff.skillTypes or { },
					skillFlags = { },
				}
				for _, supEffect in ipairs(metaSupports) do
					if player and calcLib and calcLib.canGrantedEffectSupportActiveSkill then
						if calcLib.canGrantedEffectSupportActiveSkill(supEffect, probeSkill) then
							return true
						end
					elseif calcLib and calcLib.doesTypeExpressionMatch then
						local excluded = supEffect.excludeSkillTypes and supEffect.excludeSkillTypes[1]
							and calcLib.doesTypeExpressionMatch(supEffect.excludeSkillTypes, probeSkill.skillTypes)
						local required = not (supEffect.requireSkillTypes and supEffect.requireSkillTypes[1])
							or calcLib.doesTypeExpressionMatch(supEffect.requireSkillTypes, probeSkill.skillTypes)
						if not excluded and required then
							return true
						end
					end
				end
			end
		end
		return false
	end
	local function requireEditableGrantedSlot(gemData, effect, allowingExisting)
		if effect and effect.support then return end
		if allowingExisting and #metaSupports > 0 and gemData ~= nil then return end
		if not allowingExisting and metaAcceptsActive(gemData, effect) then return end
		if #metaSupports > 0 then
			local label = (gemData and gemData.name) or (effect and effect.name) or "gem"
			support.fail("invalid_argument", where .. ": granted meta skill " .. socketGroup.source
				.. " only accepts supports or compatible meta target skills (rejected " .. label .. ")")
		end
		support.fail("invalid_argument", where .. ": only supports can change on the granted skill " .. socketGroup.source)
	end
	if socketGroup.source then
		if socketGroup.noSupports or index == 1 then
			support.fail("invalid_argument", where .. ": only supports can change on the granted skill " .. socketGroup.source)
		end
		-- A removed gem (e.g. Catharsis in PoB2 v0.26) has no effect to
		-- classify. Only removal or a validated replacement can repair it.
		local repair = old and old.errMsg and not oldEffect and (removes or name ~= nil)
		if old and not repair then
			requireEditableGrantedSlot(old.gemData, oldEffect, true)
		end
	end
	local instance, edits
	if not removes then
		local explicitSupport = support.optional(spec, "support", "boolean")
		-- Lua의 `and/or` 삼항식은 false를 거짓으로 취급하므로 명시적 if/else로 분기한다.
		local preferSupport
		if explicitSupport ~= nil then
			preferSupport = explicitSupport
		else
			preferSupport = isPoE2 and index > 1
		end
		if name ~= nil then
			name = support.required(spec, "name", "string")
		end
		local gemData = old and old.gemData
		-- PoB2's active and support variants can have the same displayed name (Unleash).
		local oldSupport = (gemData and gemData.grantedEffect and gemData.grantedEffect.support) == true
		local sameKind = explicitSupport == nil or oldSupport == explicitSupport
		local sameGem = patch and old and sameKind and (name == nil or (gemData and (
			gemData.name:lower() == name:lower() or gemData == M.find(name, preferSupport, explicitSupport))))
		if sameGem then
			edits = gemEdits(spec, old, where)
		else
			instance = M.instance(spec, where, preferSupport)
			local newGemData = data.gems[instance.gemId]
			local effect = newGemData.grantedEffect
			if socketGroup.source then requireEditableGrantedSlot(newGemData, effect, false) end
			if patch then requireLevel(effect, instance.level, where) end
		end
	end
	return {
		socketGroup = socketGroup,
		append = append,
		index = index,
		instance = instance,
		edits = edits,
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
	-- Preserve the gem's identity so PoB can reselect the same active effect after recalculation.
	local edited = change.edits and gemList[change.index]
	local priorFields = edited and copyTable(edited, true)
	local function restore()
		if change.append then
			for index, group in ipairs(groups) do
				if group == socketGroup then table.remove(groups, index); break end
			end
			return
		end
		if edited then
			wipeTable(edited)
			for key, value in pairs(priorFields) do edited[key] = value end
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
	if edited then
		for key, value in pairs(change.edits) do edited[key] = value end
	elseif change.instance then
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
		color = M.socketColor(grantedEffect),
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
		if isPoE2 then
			entry.tier = gemData.Tier
			entry.minEngraveLevel = engravingLevels(gemData)
			entry.fromItem = grantedEffect.fromItem or nil
			entry.fromTree = grantedEffect.fromTree or nil
		end
		entry.reservesLife = M.reservesLife(grantedEffect) or nil
		if grantedEffect.support then
			entry.requiresTypes = typeExpression(grantedEffect.requireSkillTypes)
			entry.excludesTypes = typeExpression(grantedEffect.excludeSkillTypes)
			entry.addsTypes = typeExpression(grantedEffect.addSkillTypes)
			-- PoE2 0.5 보조 젬 계통(동일 그룹 배타) 및 Lineage(전역 MaxLineageCount 제한) 메타데이터 노출
			if grantedEffect.gemFamily then
				entry.gemFamily = support.array({ unpack(grantedEffect.gemFamily) })
			end
			if grantedEffect.isLineage then
				entry.isLineage = true
			end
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
		local function statReq(req, isSupport, multi)
			if isPoE2 then
				return calcLib.getGemStatRequirement(req, multi, isSupport)
			end
			return calcLib.getGemStatRequirement(req, isSupport, multi)
		end
		entry.requirements = support.array()
		for level = 1, gemData.naturalMaxLevel do
			local effect = grantedEffect.levels[level]
			if effect and effect.levelRequirement then
				local req = effect.levelRequirement
				local isSupport = grantedEffect.support
				entry.requirements[#entry.requirements + 1] = { level = level, character = req,
					flatReservation = effect.manaReservationFlat or effect.lifeReservationFlat,
					spiritReservationFlat = effect.spiritReservationFlat,
					Str = statReq(req, isSupport, gemData.reqStr or 0),
					Dex = statReq(req, isSupport, gemData.reqDex or 0),
					Int = statReq(req, isSupport, gemData.reqInt or 0) }
			end
		end
	end
	return entry
end

--- The gems PoB offers in its gem dropdown.
function M.list(withTypes, withLevels)
	local gems = support.array()
	for _, gemData in pairs(data.gems) do
		if M.offered(gemData) then
			gems[#gems + 1] = M.describe(gemData, withTypes, withLevels)
		end
	end
	table.sort(gems, function(a, b)
		if a.name ~= b.name then
			return a.name < b.name
		end
		-- 동일 이름 젬(예: PoE2 1.0 일반 Spark vs 장비 부여 fromItem Spark)은 실제 소켓 젬을 우선 정렬한다.
		local aGranted = (a.fromItem or a.fromTree) and 1 or 0
		local bGranted = (b.fromItem or b.fromTree) and 1 or 0
		if aGranted ~= bGranted then
			return aGranted < bGranted
		end
		return (a.tier or 0) > (b.tier or 0)
	end)
	return gems
end

return M
