-- pob_ai engine bridge: replacing the whole passive allocation of a spec, exactly.
--
-- PoB's entry point for this, PassiveSpec:ImportFromNodeList, is written for input PoB trusts (the
-- game's API and its own save files): it allocates every id it is given and it carries cluster jewel
-- passives over from earlier allocations. A caller that composes trees itself needs more: the list is
-- checked before it is applied and the result is compared with it afterwards.
local support = require("pob_ai.support")
local passives = require("pob_ai.passives")
local wsPassives = require("pob_ai.weapon_set3_passives")

local M = { }

--- Check a requested node list and return its ids. Start nodes are refused because allocating the
--- start of another class or ascendancy would connect passives the character cannot reach, and so
--- are two options of one multiple choice passive. Ids that only a cluster jewel can provide pass;
--- whether they exist is known once the tree has been applied.
function M.requestedNodeIds(spec, rawIds)
	local nodeIds, chosenOption = { }, { }
	for _, rawId in ipairs(rawIds) do
		local nodeId = support.integer(rawId, "node id")
		local node = spec.nodes[nodeId]
		if node then
			if passives.isStart(node) then
				support.fail("invalid_argument", "node " .. nodeId .. " (" .. tostring(node.dn) .. ") is a start node; start nodes follow from the class and ascendancy")
			end
			local parent = passives.multipleChoiceParent(node)
			if parent then
				local other = chosenOption[parent.id]
				if other and other ~= nodeId then
					support.fail("invalid_argument", "nodes " .. other .. " and " .. nodeId .. " are options of the same passive (" .. tostring(parent.dn) .. "); only one of them can be allocated")
				end
				chosenOption[parent.id] = nodeId
			end
		elseif not passives.isClusterJewelNodeId(spec, nodeId) then
			support.fail("invalid_argument", "tree " .. spec.treeVersion .. " has no passive node " .. nodeId)
		end
		nodeIds[#nodeIds + 1] = nodeId
	end
	return nodeIds
end

--- Everything that defines the spec's allocation, as plain values that M.apply can put back.
function M.capture(spec)
	local nodeIds, weaponSets = { }, { }
	for nodeId, node in pairs(spec.allocNodes) do
		if not passives.isStart(node) then
			nodeIds[#nodeIds + 1] = nodeId
			if node.allocMode and node.allocMode ~= 0 then
				weaponSets[nodeId] = node.allocMode
			end
		end
	end
	local masterySelections = { }
	for nodeId, effectId in pairs(spec.masterySelections) do
		masterySelections[nodeId] = effectId
	end
	wsPassives.captureParked(spec, nodeIds, weaponSets, masterySelections)
	return {
		classId = spec.curClassId,
		ascendClassId = spec.curAscendClassId,
		secondaryAscendClassId = spec.curSecondaryAscendClassId or 0,
		nodeIds = nodeIds,
		weaponSets = weaponSets,
		masterySelections = masterySelections,
		-- The attempted import may drop an unlock and invalidate its overrides.
		overrides = spec.SwitchVariantNode and copyTable(spec.hashOverrides, true) or nil,
	}
end

--- Hand an allocation ({classId, ascendClassId, secondaryAscendClassId, nodeIds, masterySelections})
--- to PoB, in the order PoB itself uses when it loads a tree (PassiveSpec:Load, then PostLoad).
--- PoB drops what is not connected, so compare with M.difference afterwards.
function M.apply(spec, allocation)
	local overrides = allocation.overrides
	if not overrides then
		if spec.SwitchVariantNode then
			-- Retain choices only for nodes the new allocation keeps.
			overrides = { }
			for _, id in ipairs(allocation.nodeIds) do overrides[id] = spec.hashOverrides[id] end
		else
			overrides = copyTable(spec.hashOverrides, true)
		end
	end
	-- PoB keeps the cluster jewel passives it restored after rebuilding a cluster and allocates them
	-- again on every import, including the ones deallocated since. Here the list is the whole tree.
	wipeTable(spec.allocExtendedNodes)
	if spec.allocMode ~= nil then
		spec:ImportFromNodeList(nil, allocation.classId, allocation.ascendClassId, allocation.secondaryAscendClassId, allocation.nodeIds, allocation.weaponSets, overrides, allocation.masterySelections)
		if spec.SwitchVariantNode and not allocation.overrides then
			-- Import infers a variant from requested dependents. A new parent
			-- without dependents still needs the same default as AllocNode.
			for id, node in pairs(spec.allocNodes) do
				if node.isMultipleChoiceVariant and not spec.hashOverrides[id] then
					spec:SwitchVariantNode(id, node.options[1].effectId)
				end
			end
		end
	else
		spec:ImportFromNodeList(nil, allocation.classId, allocation.ascendClassId, allocation.secondaryAscendClassId, allocation.nodeIds, overrides, allocation.masterySelections)
	end
	-- Cluster jewel passives exist only while their socket is allocated.
	spec:BuildClusterJewelGraphs()
end

--- Compare the spec with the node list it was asked to hold.
---@return integer[] missing requested ids that are not allocated
---@return integer[] unrequested allocated passives that were not asked for
function M.difference(spec, nodeIds)
	local wanted, missing, unrequested = { }, { }, { }
	local allocated = M.allocatedSet(spec)
	for _, nodeId in ipairs(nodeIds) do
		if not wanted[nodeId] then
			wanted[nodeId] = true
			if not allocated[nodeId] then
				missing[#missing + 1] = nodeId
			end
		end
	end
	for nodeId, node in pairs(spec.allocNodes) do
		if not wanted[nodeId] and not passives.isStart(node) then
			unrequested[#unrequested + 1] = nodeId
		end
	end
	for nodeId in pairs(spec.weaponSetDormant or { }) do
		if not wanted[nodeId] then unrequested[#unrequested + 1] = nodeId end
	end
	table.sort(missing)
	table.sort(unrequested)
	return missing, unrequested
end

--- Ids of all allocated nodes as a set, for M.changesSince.
function M.allocatedSet(spec)
	local set = { }
	for nodeId in pairs(spec.allocNodes) do
		set[nodeId] = true
	end
	for nodeId in pairs(spec.weaponSetDormant or { }) do set[nodeId] = true end
	return set
end

--- What PoB allocated and deallocated since `before` (from M.allocatedSet). Newly allocated ids come
--- in the order of `expectedOrder` first, so a path reads from the tree outwards.
function M.changesSince(spec, before, expectedOrder)
	local allocated, deallocated, listed = support.array(), support.array(), { }
	local after = M.allocatedSet(spec)
	for _, nodeId in ipairs(expectedOrder or { }) do
		if after[nodeId] and not before[nodeId] and not listed[nodeId] then
			listed[nodeId] = true
			allocated[#allocated + 1] = nodeId
		end
	end
	local others = { }
	for nodeId in pairs(after) do
		if not before[nodeId] and not listed[nodeId] then
			others[#others + 1] = nodeId
		end
	end
	table.sort(others)
	for _, nodeId in ipairs(others) do
		allocated[#allocated + 1] = nodeId
	end
	for nodeId in pairs(before) do
		if not after[nodeId] then
			deallocated[#deallocated + 1] = nodeId
		end
	end
	table.sort(deallocated)
	return allocated, deallocated
end

return M
