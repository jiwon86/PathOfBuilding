-- 일반 장비의 네이티브 계산 입력을 비교한다. 분류할 수 없는 아이템은 그대로 계산한다.
local flasks = require("pob_ai.flasks")
local M = { }

-- Lua 테이블 순서나 JSON 숫자 반올림에 의존하지 않는 길이 구분 키.
local function encode(value)
	local kind = type(value)
	if kind == "number" then return string.format("d%.17g;", value) end
	if kind == "string" then return "s" .. #value .. ":" .. value end
	if kind == "boolean" then return value and "t" or "f" end
	if kind ~= "table" then return end
	local fields = { }
	for k, v in pairs(value) do
		local a, b = encode(k), encode(v)
		if not (a and b) then return end
		fields[#fields + 1] = a .. b
	end
	table.sort(fields)
	return "{" .. table.concat(fields) .. "}"
end

local function simpleMods(list, item)
	local tokens = { }
	for _, mod in ipairs(list or { }) do
		if mod[1] or type(mod.value) ~= "number" or (mod.type ~= "BASE" and mod.type ~= "INC") then return end
		local token = { }
		for k, v in pairs(mod) do
			if k ~= "sourceSlot" then token[k] = v end
		end
		if token.source == item.modSource then token.source = "item" end
		if item.type == "Flask" then
			-- 플라스크는 버프 목록을 원래 순서대로 사용해 적용 그룹을 정한다.
			tokens[#tokens + 1] = token
		else
			local stream = tokens[mod.name] or { }
			stream[#stream + 1] = token
			tokens[mod.name] = stream
		end
	end
	return tokens
end

local function plainJewel(item)
	if item.base.subType or item.clusterJewel or item.jewelRadiusIndex or item.limit then return false end
	for k, v in pairs(item.jewelData or { }) do
		if k ~= "impossibleEscapeKeystones" or next(v) then return false end
	end
	return true
end

local specialNames = { }
local function namedUnique(name)
	if specialNames[name] == nil then
		specialNames[name] = false
		for _, unique in pairs(launch.main.uniqueDB.list) do
			if name:find(unique.title, 1, true) then specialNames[name] = true; break end
		end
	end
	return specialNames[name]
end

local function itemKey(item, slot, nameObserved)
	if not item then return "empty" end
	if item.classRestriction or item.corrupted or item.mirrored or item.fractured
		or item.synthesised or item.foulborn or item.abyssalSocketCount ~= 0 or next(item.grantedSkills)
		or item.type == "Tincture" or item.type == "Graft" or item.type == "Viscera" then return end
	if item.isUnique and item.type ~= "Ring" and item.type ~= "Jewel" then return end
	for _, field in ipairs({ "runeModLines", "enchantModLines", "implicitModLines", "explicitModLines",
		"crucibleModLines", "scourgeModLines", "classRequirementModLines" }) do
		for _, line in ipairs(item[field] or { }) do
			-- 일부 반사/복제 효과는 파싱된 모드 대신 CalcSetup에서 직접 적용된다.
			if item:CheckModLineVariant(line) and (line.extra or not line.modList or #line.modList == 0) then return end
		end
	end
	local jewel = item.type == "Jewel"
	if jewel and not plainJewel(item) then return end
	local base = simpleMods(item.baseModList, item)
	local mods = simpleMods(item.modList or item.slotModList and item.slotModList[slot.slotNum], item)
	local buffs = simpleMods(item.buffModList, item)
	if not (base and mods and buffs) then return end
	-- 일반 트리 주얼은 베이스 색상을 계산에서 사용하지 않는다. 나머지 슬롯은
	-- 베이스별 카운터, 플라스크 버프 키와 무기 이름을 포함한 원래 식별자를 보존한다.
	local identity = item.name
	if not item.isUnique and not item.weaponData and item.type ~= "Flask" and not nameObserved and not namedUnique(item.name) then
		identity = ""
	end
	return encode({ item.type, item.rarity, identity, base, mods, buffs, item.requirements,
		item.sockets, item.weaponData or false, item.armourData or false, item.flaskData or false,
		item.quality or 0, item.socketedJewelEffectModifier, item.shaper or false, item.elder or false,
		item.adjudicator or false, item.basilisk or false, item.crusader or false, item.eyrie or false,
		item.base.subType or false, not jewel and item.baseName or false,
		item.namePrefix or "", item.nameSuffix or "" })
end

local function positionState()
	local env, tab = build.calcsTab.mainEnv, build.itemsTab
	local blocked, segments, occupied, visited = { }, { }, { }, { }
	local function inspect(tag)
		if type(tag) ~= "table" or visited[tag] then return end
		visited[tag] = true
		if tag.nameCond or (type(tag.source) == "string" and tag.source:sub(1, 5) == "Item:") then blocked.names = true end
		for _, v in pairs(tag) do
			if type(v) == "table" then inspect(v)
			elseif type(v) == "string" then
				if v:find("Ring [123]") or v:find("{OtherSlotNum}", 1, true) then blocked.Ring = true end
				if v:find("Flask [1-5]") then blocked.Flask = true end
				if v:find("Jewel %d") then blocked.Jewel = true end
			end
		end
	end
	local function scan(list)
		for _, mod in ipairs(list or { }) do
			if mod.name == "MagicFlaskNoAdjacentEffect" or mod.name == "LeftActiveMagicUtilityFlasks"
				or mod.name == "RightActiveMagicUtilityFlasks" then blocked.Flask = true end
			for _, tag in ipairs(mod) do inspect(tag) end
			inspect(mod.value)
		end
	end
	local db = env.modDB
	while db do
		for _, bucket in pairs(db.mods or { }) do scan(bucket) end
		db = db.parent
	end
	for _, node in pairs(build.spec.allocNodes) do scan(node.modList) end
	scan(build.configTab.modList)
	for _, skill in ipairs(env.player.activeSkillList) do scan(skill.skillModList) end
	local boundary, first, lastRaw, lastActive = 0, 0
	for _, slot in ipairs(tab.orderedSlots) do
		local item = tab.items[slot.selItemId]
		segments[slot] = boundary
		if item then
			boundary = boundary + 1
			if item.raw ~= lastRaw or slot.active ~= lastActive then first = boundary end
			lastRaw, lastActive, occupied[slot] = item.raw, slot.active, first
			scan(item.baseModList)
			if item.type == "Ring" and item.isUnique then blocked.Ring = true end
			if item.type == "Jewel" and not plainJewel(item) then blocked.Jewel = true end
		end
	end
	for _, group in ipairs(build.skillsTab.socketGroupList) do
		if group.slot and group.slot:match("^Ring [12]$") then blocked.Ring = true end
	end
	local left, right = flasks.automaticCounts(env)
	blocked.Flask = blocked.Flask or left > 0 or right > 0 or env.modDB:Sum("INC", {actor = "player"}, "MagicFlaskNoAdjacentEffect") ~= 0
	blocked.Jewel = blocked.Jewel or next(env.radiusJewelList) or next(build.spec.splitPersonalityPath or { })
	return blocked, segments, occupied
end

-- 동일한 기존 아이템 사이로 새 아이템을 옮겨도 각 스탯의 덧셈 순서가 보존되는지 확인한다.
-- 공통 스탯의 값이 다르면 부동소수점 덧셈 순서를 바꿀 수 있으므로 개별 계산한다.
local function sameOrder(current, replacement, slot)
	local function streams(item)
		local byStat = { }
		for _, mod in ipairs(item and (item.modList or item.slotModList[slot.slotNum]) or { }) do
			local series = byStat[mod.name] or { }
			series[#series + 1] = { mod.type, mod.value, mod.flags, mod.keywordFlags }
			byStat[mod.name] = series
		end
		return byStat
	end
	local other = streams(replacement)
	for name, series in pairs(streams(current)) do
		if other[name] and encode(series) ~= encode(other[name]) then return false end
	end
	return true
end

local cacheEnv, cacheSelection, cache, count, blocked, segments, occupied
function M.forSelection(selection, fullDps)
	local env = build.calcsTab.mainEnv
	local shape = encode({ selection or false, fullDps })
	if env ~= cacheEnv then
		cacheEnv, blocked, cacheSelection = env, nil, nil
		specialNames = { }
	end
	if shape ~= cacheSelection then cacheSelection, cache, count = shape, { }, 0 end
	local function key(case)
		local o = case.override
		if not o.repSlotName or case.gemChange or o.addNodes or o.removeNodes then return end
		local slot = build.itemsTab.slots[o.repSlotName]
		local active = slot.active == true
		local c = case.circumstances
		if c then
			if #c.config > 0 or c.customModsOff or c.extraMods or #c.flasks ~= 1 or c.flasks[1].slot ~= slot then return end
			active = c.flasks[1].active
		end
		if not blocked then blocked, segments, occupied = positionState() end
		local effect = itemKey(o.repItem, slot, blocked.names)
		if not effect then return end
		local place, kind = o.repSlotName, nil
		if place:match("^Ring [12]$") then kind = "Ring"
		elseif place:match("^Flask [1-5]$") then kind = "Flask"
		elseif slot.nodeId and build.spec.tree.nodes[slot.nodeId] and build.spec.allocNodes[slot.nodeId]
			and not slot.parentSlot and not build.spec.nodes[slot.nodeId].containJewelSocket then kind = "Jewel" end
		if kind and not blocked[kind] and type(selection) == "table" then
			local observed = false
			for _, stat in ipairs(selection) do if stat:find(kind, 1, true) then observed = true end end
			if not observed then
				local current = build.itemsTab.items[slot.selItemId]
				if not current then place = kind .. ":empty:" .. segments[slot]
				else
					local old = itemKey(current, slot, blocked.names)
					if old and (old == effect or (kind ~= "Flask" and sameOrder(current, o.repItem, slot))) then
						place = kind .. ":occupied:" .. occupied[slot]
					end
				end
			end
		end
		return encode({ place, active, effect })
	end
	return key, function(k) return cache[k] end, function(k, v)
		if count >= 2048 then cache, count = { }, 0 end
		cache[k], count = v, count + 1
	end
end

return M
