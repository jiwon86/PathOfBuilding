-- 동일 배치의 네이티브 기본 모드와 Full DPS 계산을 재사용한다.
local M = { }

-- 부모 DB로 옮기면 설정의 OVERRIDE가 장비보다 뒤로 밀린다. 기본 모드는 네이티브
-- 초기화와 같은 위치·순서에 삽입하고, 조건이 바뀐 계산은 해당 환경에서 다시 만든다.
function M.withBaseMods(calcs, fn)
	local original = calcs.initModDB
	local buildNode = calcs.buildModListForNode
	local plain = { }
	local transforms = { PassiveSkillHasNoEffect = true, AllocatedPassiveSkillHasNoEffect = true,
		PassiveSkillEffect = true, PassiveSkillHasOtherEffect = true, ExtraSkill = true, CanExplode = true,
		JewelSmallPassiveSkillEffect = true, JewelNotablePassiveSkillEffect = true, SmallPassiveSkillEffect = true }
	-- PoB2의 buildModListForNode(env, node, scratch, incSmallPassiveSkill, includeKeystoneMods) 4·5번째 인수를 보존한다.
	-- Hulking Form(incSmallPassiveSkill ~= 0)이나 반경 주얼/키스톤/특수 변환 노드는 반드시 원본 네이티브 경로를 탄다.
	calcs.buildModListForNode = function(env, node, scratch, incSmallPassiveSkill, includeKeystoneMods, ...)
		if scratch and #env.radiusJewelList == 0 and node.type ~= "Keystone"
			and (incSmallPassiveSkill == nil or incSmallPassiveSkill == 0)
			and not includeKeystoneMods then
			if plain[node] == nil then
				plain[node] = true
				for _, mod in ipairs(node.modList) do
					if transforms[mod.name] then plain[node] = false; break end
				end
			end
			if plain[node] then
				node.grantedSkills = wipeTable(node.grantedSkills)
				return node.modList
			end
		end
		return buildNode(env, node, scratch, incSmallPassiveSkill, includeKeystoneMods, ...)
	end
	local templates = { }
	calcs.initModDB = function(env, db)
		local key = (env.mode_buffs and 1 or 0) + (env.mode_combat and 2 or 0) + (env.mode_effective and 4 or 0)
		local template = templates[key]
		if not template then
			template = new("ModList"):ModList()
			original(env, template)
			templates[key] = template
		end
		db:AddList(template)
		for name, value in pairs(template.conditions) do db.conditions[name] = value end
	end
	local ok, result = pcall(fn)
	calcs.initModDB = original
	calcs.buildModListForNode = buildNode
	if not ok then error(result, 0) end
	return result
end

-- initEnv의 두 번째부터 네 번째 반환값은 후속 Full DPS용 기본 DB 복사본이다.
-- 주 계산만 요청하면 이 복사본의 소비자가 없다. 첫 복사 지점 이후의 네이티브
-- 재귀 계산은 각자 원래의 복사 함수를 사용한다. 오류 때도 반드시 원복한다.
local function mainEnv(calcs, override, needsCopies)
	if needsCopies then return calcs.initEnv(build, "CALCULATOR", override) end
	local copy = specCopy
	specCopy = function(env)
		specCopy = copy
		if env.override ~= override or env.mode ~= "CALCULATOR" or env.build ~= build then
			return copy(env)
		end
	end
	local ok, env = pcall(calcs.initEnv, build, "CALCULATOR", override)
	specCopy = copy
	if not ok then error(env, 0) end
	return env
end

-- 같은 주 계산에서 가동률과 출력을 읽고, 필요한 경우에만 이 케이스의 DB와
-- 트리거 캐시를 네이티브 Full DPS에 넘긴다.
function M.evaluate(calcs, override, fullDps, baseOutput)
	local calculateFull = fullDps and baseOutput.SkillDPS and #baseOutput.SkillDPS > 0
	local env, player, enemy, minion = mainEnv(calcs, override, calculateFull)
	env.triggerSourceCache = { }
	calcs.perform(env)
	local output = env.player.output
	if calculateFull then
		local uuid = cacheSkillUUID(env.player.mainSkill, env)
		local entry = GlobalCache.cachedData["CALCULATOR"][uuid]
		if entry and entry.Env == env then env.triggerSourceCache[uuid] = entry end
		local full = calcs.calcFullDPS(build, "CALCULATOR", override, {
			cachedPlayerDB = player, cachedEnemyDB = enemy, cachedMinionDB = minion,
			triggerSourceCache = env.triggerSourceCache,
		})
		output.SkillDPS, output.FullDPS, output.FullDotDPS = full.skills, full.combinedDPS, full.TotalDotDPS
	end
	return env, output
end

-- CalcSetup iterates a numeric-ID table. Even with equal modKeys, moving a node can change
-- the order of other nodes' overrides or floating point modifiers. Compare the native order
-- within each stat bucket, keeping grants, radius effects and transformed nodes as barriers.
function M.nodeKeys()
	local env, spec = build.calcsTab.mainEnv, build.spec
	local positional = next(spec.splitPersonalityPath or { }) or next(env.grantedPassives)
	local radius, descriptions, families = { }, { }, { }
	for _, jewel in ipairs(env.radiusJewelList) do
		for id in pairs(jewel.nodes) do radius[id] = true end
	end
	for id, itemId in pairs(spec.jewels) do
		local socket, item = spec.allocNodes[id], build.itemsTab.items[itemId]
		if socket and item and item.jewelRadiusIndex and socket.nodesInRadius then
			for nodeId in pairs(socket.nodesInRadius[item.jewelRadiusIndex] or { }) do radius[nodeId] = true end
		end
	end
	local function describe(node)
		if descriptions[node] ~= nil then return descriptions[node] end
		descriptions[node] = false
		if positional or radius[node.id] or (node.type ~= "Normal" and node.type ~= "Notable")
			or node.ascendancyName or node.conqueredBy or node.isTattoo or node.overrideType
			or node.isMultipleChoiceOption or node.isMultipleChoice or node.unknown or node.extra
			or next(node.intuitiveLeapLikesAffecting or { }) or not node.modKey or not node.modList
			or next(node.grantedSkills or { }) then return end
		local mods, signature = { }, { node.type, node.modKey }
		for _, mod in ipairs(node.modList) do
			if (mod.type ~= "BASE" and mod.type ~= "INC") or type(mod.value) ~= "number"
				or mod.value ~= math.floor(mod.value) or mod[1] then return end
			local token = modLib.formatMod(mod)
			mods[#mods + 1] = { name = mod.name, token = token }
			signature[#signature + 1] = token
		end
		local result = { mods = mods, key = table.concat(signature, "\1") }
		descriptions[node] = result
		return result
	end
	local function keys(nodes)
		if not nodes then return "-", "-" end
		local ids, effects, simple = { }, { }, true
		for node in pairs(nodes) do
			if node.type == "Mastery" or not node.id then return end
			ids[#ids + 1] = node.id
			local desc = describe(node)
			if desc then effects[#effects + 1] = desc.key else simple = false end
		end
		table.sort(effects)
		return table.concat(ids, ","), simple and table.concat(effects, "\2")
	end
	local function nativeOrder(override)
		local nodes, ordered, buckets = { }, { }, { }
		for node in pairs(override.addNodes or { }) do nodes[node.id] = node end
		for _, node in pairs(spec.allocNodes) do
			if not (override.removeNodes and override.removeNodes[node]) then nodes[node.id] = node end
		end
		local function finishRun()
			local streams = { }
			for name, tokens in pairs(buckets) do streams[#streams + 1] = name .. "=" .. table.concat(tokens, "\1") end
			table.sort(streams)
			ordered[#ordered + 1] = table.concat(streams, "\2")
			buckets = { }
		end
		for _, node in pairs(nodes) do
			local desc = describe(node)
			if desc then
				for _, mod in ipairs(desc.mods) do
					local stream = buckets[mod.name] or { }
					stream[#stream + 1] = mod.token
					buckets[mod.name] = stream
				end
			else
				finishRun()
				ordered[#ordered + 1] = tostring(node.id)
			end
		end
		finishRun()
		return table.concat(ordered, "\3")
	end
	return function(case)
		if case.gemChange or case.circumstances or case.override.repSlotName then return end
		local add, addEffects = keys(case.override.addNodes)
		local remove, removeEffects = keys(case.override.removeNodes)
		if not add or not remove then return end
		local exact = add .. "/" .. remove
		if not addEffects or not removeEffects or positional then return exact end
		local signature = addEffects .. "\4" .. removeEffects
		local family = families[signature]
		if not family then
			families[signature] = { first = case.override, exact = exact, orders = { } }
			return exact
		end
		if family.exact == exact then return exact end
		if family.first then
			family.orders[nativeOrder(family.first)] = family.exact
			family.first = nil
		end
		local order = nativeOrder(case.override)
		family.orders[order] = family.orders[order] or exact
		return family.orders[order]
	end
end

return M
