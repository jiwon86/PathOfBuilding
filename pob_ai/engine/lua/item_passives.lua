-- Native passive-tree effects of items already equipped in the active build.
local support = require("pob_ai.support")

local M = { }

local function addGrant(env, byItem, itemId, node)
	if not node or not env.grantedPassives[node.id] then return end
	local nodes = byItem[itemId] or { }
	nodes[node.id] = env.allocNodes[node.id] or node
	byItem[itemId] = nodes
end

function M.grants(env)
	local byItem = { }
	if not next(env.grantedPassives) then return byItem end
	local spec = env.spec
	local tree = spec.tree
	local pairsByName = { }
	-- CalcSetup grants passives from the active mod DB. Tabulate preserves each
	-- source ID, which is lost in its List call and in env.grantedPassives.
	for _, row in ipairs(env.modDB:Tabulate("LIST", { source = "Item" }, "GrantedPassive", "GrantedAscendancyNode")) do
		local itemId = tonumber(row.mod.source:match("^Item:(%d+):"))
		local passive = row.value
		if itemId and row.mod.name == "GrantedPassive" then
			if spec.ResolveGrantedPassiveNodes then
				for _, node in ipairs(spec:ResolveGrantedPassiveNodes(passive)) do
					addGrant(env, byItem, itemId, node)
				end
			elseif type(passive) == "string" then
				local node = tree.notableMap[passive] or tree.ascendancyMap[passive] or build.latestTree.ascendancyMap[passive]
				addGrant(env, byItem, itemId, node)
			end
		elseif itemId and type(passive) == "table" then
			local sources = pairsByName[passive.name] or { }
			sources[#sources + 1] = { itemId = itemId, side = passive.side }
			pairsByName[passive.name] = sources
		end
	end
	-- Forbidden Flesh and Flame provide a matching ascendancy passive together.
	local conditions = env.itemModDB.conditions
	if conditions.ForbiddenFlesh == spec.curClassName and conditions.ForbiddenFlame == spec.curClassName then
		for name, sources in pairs(pairsByName) do
			local node = tree.ascendancyMap[name] or build.latestTree.ascendancyMap[name]
			for _, source in ipairs(sources) do
				if source.side ~= sources[1].side then
					for _, contributor in ipairs(sources) do addGrant(env, byItem, contributor.itemId, node) end
					break
				end
			end
		end
	end
	return byItem
end

local function radiusCenters(tree, socket, jewel)
	local keystones = jewel.fromNothingKeystone and jewel.fromNothingKeystones
		or jewel.impossibleEscapeKeystone and jewel.impossibleEscapeKeystones
	if keystones then
		local centers = { }
		for name in pairs(keystones) do
			local node = tree.keystoneMap[name]
			if node and node.x and node.y then centers[node.id] = node end
		end
		return centers
	end
	return { [socket.id] = socket }
end

local function radiusAllocation(spec, socket, center, radiusIndex)
	local ids = support.array()
	for id in pairs(center.nodesInRadius and center.nodesInRadius[radiusIndex] or { }) do
		local node = spec.nodes[id]
		for _, source in ipairs(node and node.intuitiveLeapLikesAffecting or { }) do
			if source == socket then
				ids[#ids + 1] = id
				break
			end
		end
	end
	table.sort(ids)
	return ids
end

local function describeRadius(description, item, slot, env, applied)
	local spec = env.spec
	local socket = slot.nodeId and spec.nodes[slot.nodeId]
	if not socket or not item.jewelRadiusIndex then return end
	local jewel = item.jewelData or { }
	local index = spec.GetJewelRadiusIndex and spec:GetJewelRadiusIndex(item) or item.jewelRadiusIndex
	local radius = data.jewelRadius[index]
	local active = applied and not socket.sinister and not jewel.limitDisabled
	local radii = support.array()
	for id, center in pairsSortByKey(radiusCenters(spec.tree, socket, jewel)) do
		-- Native membership is tested against the squared radii in tree coordinates.
		-- In PoE2 these include PassiveTreeJewelDistanceMultiplier.
		local entry = { nodeId = id, inner = math.sqrt(radius.innerSquared), outer = math.sqrt(radius.outerSquared),
			label = radius.label, active = active and true or false }
		if active and (jewel.intuitiveLeapLike or jewel.fromNothingKeystone or jewel.impossibleEscapeKeystone) then
			entry.allocatableNodeIds = radiusAllocation(spec, socket, center, index)
		end
		radii[#radii + 1] = entry
	end
	if #radii == 1 then
		description.jewelRadius = radii[1]
	elseif #radii > 1 then
		description.jewelRadii = radii
	end
end

function M.describe(description, item, slot, env, byItem)
	local slotName = slot.slotName
	local rightWeaponSet = not slot.weaponSet or slot.weaponSet == env.weaponSet
	if slot.weaponSet == 2 then slotName = slotName:gsub(" Swap", "") end
	if slot.weaponSet == 3 then slotName = require("pob_ai.poe2_weapon_set3").logicalSlot(slotName) end
	local applied = rightWeaponSet and env.player.itemList[slotName] == item
	if applied then
		local nodes = (byItem or M.grants(env))[item.id]
		if nodes then
			description.grantedNodeIds = support.array()
			description.grantedPassives = support.array()
			for id, node in pairsSortByKey(nodes) do
				local stats = support.array()
				for _, line in ipairs(node.sd or { }) do stats[#stats + 1] = StripEscapes(line) end
				description.grantedNodeIds[#description.grantedNodeIds + 1] = id
				description.grantedPassives[#description.grantedPassives + 1] = { id = id, name = StripEscapes(node.dn), type = node.type, stats = stats }
			end
		end
	end
	describeRadius(description, item, slot, env, applied)
end

return M
