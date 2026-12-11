-- 잠긴 무기 세트 할당은 유효 패시브 그래프 밖에 보존한다.
local weaponSets = require("pob_ai.poe2_weapon_set3")

local M = { }
local MANIFOLD_MASTER = 50042
local EMPTY = { }

function M.isGate(node)
	return node and node.id == MANIFOLD_MASTER and (node.dn or node.name) == "Manifold Master"
end

function M.isMastery(spec, node)
	return node and node.isFreeAllocate == true and weaponSets.isMastery(node)
		and M.isGate(spec.nodes[MANIFOLD_MASTER])
end

function M.weaponSetForbidden(node)
	return node.ascendancyName ~= nil or node.type == "Keystone" or node.type == "Socket" or node.containJewelSocket == true
end

function M.pointUsage(rawUsed, ws1, ws2, ws3)
	local normal = rawUsed - ws1 - ws2 - ws3
	return normal, normal + math.max(ws1, ws2, ws3)
end

function M.modeFor(spec, node, includeDormant)
	if node.alloc then return node.allocMode or 0 end
	if includeDormant and spec.weaponSetDormant then
		local parked = spec.weaponSetDormant[node.id]
		return parked and parked.mode
	end
end

function M.isSensitive(spec, node)
	return M.isGate(node) or M.isMastery(spec, node) or node.allocMode == 3
		or spec.weaponSetDormant and spec.weaponSetDormant[node.id] ~= nil
end

function M.resetLockedBrush(spec)
	if spec.allocMode == 3 and not weaponSets.isUnlocked(spec) then spec.allocMode = 0 end
end

function M.masteryError(spec, node, mode)
	if not weaponSets.isUnlocked(spec) then
		return "weapon mastery requires Manifold Master (50042)"
	end
	if not mode or mode < 1 or mode > weaponSets.weaponSetCount(spec) then
		return "weapon mastery requires an explicit weapon set (1, 2, or 3)"
	end
	local previous = M.modeFor(spec, node, true)
	if previous ~= nil and previous ~= mode then
		return "remove the existing weapon mastery allocation before assigning it to a different set"
	end
	for _, sibling in ipairs(spec.nodes[MANIFOLD_MASTER].linked) do
		if sibling ~= node and M.isMastery(spec, sibling) and M.modeFor(spec, sibling, true) == mode then
			return "weapon set " .. mode .. " already has a weapon mastery (node " .. sibling.id .. ")"
		end
	end
end

function M.allocateMastery(spec, node)
	local problem = M.masteryError(spec, node, spec.allocMode)
	if problem then error(problem, 0) end
	if spec.weaponSetDormant then spec.weaponSetDormant[node.id] = nil end
	node.alloc, node.allocMode = true, spec.allocMode
	spec.allocNodes[node.id] = node
	spec:BuildAllDependsAndPaths()
end

local function park(spec, node)
	local parked = spec.weaponSetDormant
	if not parked then parked = { }; spec.weaponSetDormant = parked end
	parked[node.id] = { mode = node.allocMode or 0, effect = spec.masterySelections[node.id] }
	spec.allocNodes[node.id] = nil
	spec.masterySelections[node.id] = nil
	node.alloc, node.allocMode = false, 0
end

local function parkWeaponPassives(spec)
	for _, node in pairs(spec.allocNodes) do
		if node.allocMode == 3 or M.isMastery(spec, node) then park(spec, node) end
	end
end

function M.removeParked(spec, node)
	local parked = spec.weaponSetDormant
	if not parked or not parked[node.id] then return false end
	parked[node.id] = nil
	if node.isAttribute then spec.hashOverrides[node.id] = nil end
	return true
end

function M.beforeRefund(spec, node)
	-- 해금 노드가 같이 환불되면 네이티브 일괄 환불 목록의 숙련도 먼저 보존한다.
	if not weaponSets.isUnlocked(spec) then return end
	for _, dependent in ipairs(node.depends) do
		if M.isGate(dependent) then
			parkWeaponPassives(spec)
			return
		end
	end
end

function M.beforePaths(spec)
	local unlocked = weaponSets.isUnlocked(spec)
	local counts = { }
	if unlocked then
		for _, node in ipairs(spec.nodes[MANIFOLD_MASTER].linked) do
			local mode = M.isMastery(spec, node) and M.modeFor(spec, node, true)
			if mode then counts[mode] = (counts[mode] or 0) + 1 end
		end
	end
	local function eligible(node, mode)
		if M.isMastery(spec, node) then
			return unlocked and mode >= 1 and mode <= 3 and counts[mode] == 1
		end
		if M.isGate(node) then return mode == 0 end
		return mode ~= 3 or unlocked and not M.weaponSetForbidden(node)
	end
	for _, node in pairs(spec.allocNodes) do
		if not eligible(node, node.allocMode or 0) then park(spec, node) end
	end
	local resumed
	for id, choice in pairs(spec.weaponSetDormant or EMPTY) do
		local node = spec.nodes[id]
		if node and eligible(node, choice.mode) then
			-- 복구할 후보의 경로는 PoB가 다시 검증한다. 끊어진 후보도 보존한다.
			node.alloc, node.allocMode = true, choice.mode
			spec.allocNodes[id] = node
			spec.masterySelections[id] = choice.effect
			if not resumed then resumed = { } end
			resumed[id] = true
		end
	end
	return unlocked, resumed
end

function M.afterPaths(spec, unlocked, resumed)
	for id in pairs(resumed or EMPTY) do
		if spec.allocNodes[id] then spec.weaponSetDormant[id] = nil end
	end
	if unlocked and not weaponSets.isUnlocked(spec) then
		-- 경로 정리가 해금 자체를 지웠으면, 같은 작업에서 세트 III 경로도 다시 만든다.
		parkWeaponPassives(spec)
		return true
	end
end

function M.captureParked(spec, nodeIds, modes, effects)
	for id, choice in pairs(spec.weaponSetDormant or EMPTY) do
		nodeIds[#nodeIds + 1] = id
		if choice.mode ~= 0 then modes[id] = choice.mode end
		if choice.effect then effects[id] = choice.effect end
	end
end

return M
