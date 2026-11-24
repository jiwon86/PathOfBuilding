-- pob_ai engine bridge commands: tree.*
-- The passive tree of the active spec: listing nodes and changing the allocation.
local support = require("pob_ai.support")
local classes = require("pob_ai.classes")
local passives = require("pob_ai.passives")
local allocation = require("pob_ai.allocation")

local commands = { }

commands["tree.cluster_nodes"] = function(params)
	local spec = support.requireBuild().spec
	local socket = passives.node(spec, support.required(params, "socket", "number"))
	if not socket.expansionJewel then support.fail("invalid_argument", "expected a cluster socket node") end
	local nodes = support.array()
	for _, graph in pairs(spec.subGraphs) do
		if graph.parentSocket.id == socket.id then
			for _, node in ipairs(graph.nodes) do
				if node.type == "Socket" or node.type == "Notable" or node.type == "Normal" or node.type == "Keystone" then
					nodes[#nodes + 1] = passives.describe(spec, node, true)
				end
			end
			break
		end
	end
	table.sort(nodes, function(a, b) return a.id < b.id end)
	return { nodes = nodes }
end

commands["tree.anoints"] = function()
	local spec = support.requireBuild().spec
	local nodes = support.array()
	for _, node in pairs(spec.tree.nodes) do
		if node.recipe and #node.recipe >= 1 then
			local lines = passives.unsupportedLines(node)
			nodes[#nodes + 1] = { id = node.id, name = node.dn, allocated = spec.allocNodes[node.id] ~= nil,
				unsupported = #lines > 0 or not (spec.tree.notableMap[node.dn:lower()] or spec.tree.ascendancyMap[node.dn:lower()]),
				hidden = node.isBlighted == true }
		end
	end
	table.sort(nodes, function(a, b) return a.id < b.id end)
	return { nodes = nodes }
end

local function result(spec, extra)
	local value = extra or { }
	value.points = passives.points(spec)
	return support.object(value)
end

--- JSON object keys are strings; mastery selections are keyed by node id. Every selection has to belong
--- to a mastery that is part of the requested tree.
local function masterySelections(spec, raw, requestedIds)
	local selections = { }
	if raw == nil or raw == support.null then
		return selections
	end
	if type(raw) ~= "table" then
		support.fail("invalid_argument", "'masteryEffects' must be an object of mastery node id to effect id")
	end
	local requested = { }
	for _, nodeId in ipairs(requestedIds) do
		requested[nodeId] = true
	end
	for nodeKey, effectId in pairs(raw) do
		local nodeId = tonumber(nodeKey)
		if not nodeId then
			support.fail("invalid_argument", "mastery node id '" .. tostring(nodeKey) .. "' is not a number")
		end
		local node = passives.node(spec, nodeId)
		if node.type ~= "Mastery" then
			support.fail("invalid_argument", "node " .. nodeId .. " (" .. tostring(node.dn) .. ") is not a mastery")
		end
		if not requested[nodeId] then
			support.fail("invalid_argument", "'masteryEffects' selects an effect for mastery " .. nodeId .. " (" .. tostring(node.dn) .. "), which is not in 'nodes'")
		end
		passives.masteryEffect(spec, node, effectId)
		for otherId, otherEffect in pairs(selections) do
			if otherEffect == effectId then
				support.fail("invalid_argument", "mastery effect " .. effectId .. " is selected on both node " .. otherId .. " and node " .. nodeId)
			end
		end
		selections[nodeId] = effectId
	end
	return selections
end

--- List passive nodes with their current state. Optional filters:
---   allocated: boolean, types: ["Normal"|"Notable"|"Keystone"|"Mastery"|"Socket"|...],
---   maxPathDist: only nodes reachable with at most that many points (allocated nodes count as 0)
---   paths: boolean; nodes that can be allocated also list the `path` of nodes that takes
commands["tree.nodes"] = function(params)
	local spec = support.requireBuild().spec
	local allocated = support.optional(params, "allocated", "boolean")
	local maxPathDist = support.optional(params, "maxPathDist", "number")
	local paths = support.optional(params, "paths", "boolean", false)
	local ascendancy = support.optional(params, "ascendancy", "string")
	local typeSet
	local types = support.list(params, "types", true)
	if types then
		typeSet = { }
		for _, nodeType in ipairs(types) do
			typeSet[nodeType] = true
		end
	end

	local nodes = support.array()
	for _, node in pairs(spec.nodes) do
		local include = (allocated == nil or (node.alloc == true) == allocated) and (not typeSet or typeSet[node.type])
			and (not ascendancy or node.ascendancyName == ascendancy)
		if include and maxPathDist then
			include = (passives.pathDist(node) or math.huge) <= maxPathDist
		end
		if include then
			nodes[#nodes + 1] = passives.describe(spec, node, paths)
		end
	end
	table.sort(nodes, function(a, b)
		return a.id < b.id
	end)
	return result(spec, { treeVersion = spec.treeVersion, nodes = nodes })
end

--- Why PoB did not allocate the requested nodes. Has to run while the refused tree is still applied.
local function describeDropped(spec, missing, selections)
	local dropped = support.array()
	for _, nodeId in ipairs(missing) do
		local node = spec.nodes[nodeId]
		local reason = "not connected to the class start"
		if not node then
			reason = "no allocated cluster jewel provides this passive"
		elseif node.type == "Mastery" and not selections[nodeId] then
			reason = "mastery without a selected effect"
		elseif node.ascendancyName and node.ascendancyName ~= spec.curAscendClassBaseName
			and not (spec.curSecondaryAscendClass and node.ascendancyName == spec.curSecondaryAscendClass.id) then
			reason = "belongs to another ascendancy"
		end
		dropped[#dropped + 1] = { id = nodeId, name = node and node.dn or nil, reason = reason }
	end
	return dropped
end

--- Put a captured allocation back after a refused change. A tree that does not come back as it was
--- would leave the build in an unknown state, so that is checked too.
local function restore(spec, previous)
	allocation.apply(spec, previous)
	local missing, unrequested = allocation.difference(spec, previous.nodeIds)
	support.rebuild()
	if #missing > 0 or #unrequested > 0 then
		support.fail("internal", "the previous passive tree could not be restored", { missing = support.array(missing), unrequested = support.array(unrequested) })
	end
end

--- Replace the whole allocation. `nodes` lists every passive to allocate, including the ones cluster
--- jewels add (start nodes are implied and may not be listed), `masteryEffects` maps mastery node ids
--- to effect ids, `className`/`ascendClassName` optionally change the class. A tree is either applied
--- exactly or not at all: when PoB cannot allocate a requested node the previous tree is kept and the
--- error names the nodes.
commands["tree.set"] = function(params)
	local spec = support.requireBuild().spec
	local requested = allocation.requestedNodeIds(spec, support.list(params, "nodes"))
	local selections = masterySelections(spec, params.masteryEffects, requested)

	local previous = allocation.capture(spec)
	local classId, ascendClassId = previous.classId, previous.ascendClassId
	local className = support.optional(params, "className", "string")
	local ascendClassName = support.optional(params, "ascendClassName", "string")
	if className then
		classId, ascendClassId = classes.resolve(spec, className, ascendClassName)
	elseif ascendClassName then
		classId, ascendClassId = classes.resolve(spec, spec.curClassName, ascendClassName)
	end

	allocation.apply(spec, {
		classId = classId,
		ascendClassId = ascendClassId,
		secondaryAscendClassId = previous.secondaryAscendClassId,
		nodeIds = requested,
		masterySelections = selections,
	})
	local missing, unrequested = allocation.difference(spec, requested)
	if #missing > 0 then
		local dropped = describeDropped(spec, missing, selections)
		restore(spec, previous)
		support.fail("invalid_tree", #dropped .. " requested node(s) cannot be allocated; the previous tree was kept", { dropped = dropped })
	end
	if #unrequested > 0 then
		restore(spec, previous)
		support.fail("internal", "Path of Building allocated " .. #unrequested .. " passive(s) that were not requested; the previous tree was kept", { unrequested = support.array(unrequested) })
	end

	build.modFlag = true
	support.rebuild()
	return result(spec)
end

--- Allocate one node the way a click in PoB's tree does: together with the shortest path to it, or
--- alone when a jewel such as Intuitive Leap covers it. A mastery needs `masteryEffect`; calling this for
--- an allocated mastery changes its effect. Returns what was `allocated` (the node last) and what PoB
--- `deallocated` in turn (the other option of a multiple choice passive).
commands["tree.allocate"] = function(params)
	local spec = support.requireBuild().spec
	local node = passives.node(spec, support.required(params, "nodeId", "number"))
	local effectId = support.optional(params, "masteryEffect", "number")
	if passives.isStart(node) then
		support.fail("invalid_argument", "node " .. node.id .. " is a start node; use build.set_class")
	end

	local pathIds = { }
	if not node.alloc then
		local path = passives.allocationPath(node)
		if not path then
			support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") cannot be reached from the allocated tree")
		end
		for index = #path, 1, -1 do
			pathIds[#pathIds + 1] = path[index].id
		end
	elseif node.type ~= "Mastery" then
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") is already allocated")
	end

	local before = allocation.allocatedSet(spec)
	if node.type == "Mastery" then
		if not effectId then
			support.fail("invalid_argument", "node " .. node.id .. " is a mastery; give 'masteryEffect'")
		end
		local effect = passives.masteryEffect(spec, node, effectId)
		passives.requireMasteryEffectFree(spec, node, effectId)
		-- Same steps as TreeTab:SaveMasteryPopup.
		node.sd = effect.sd
		node.allMasteryOptions = false
		node.reminderText = { "Tip: Right click to select a different effect" }
		spec.tree:ProcessStats(node)
		spec.masterySelections[node.id] = effect.id
		if not node.alloc then
			spec:AllocNode(node)
		end
	else
		if effectId then
			support.fail("invalid_argument", "node " .. node.id .. " is not a mastery and takes no 'masteryEffect'")
		end
		spec:AllocNode(node)
	end
	local allocated, deallocated = allocation.changesSince(spec, before, pathIds)

	build.modFlag = true
	support.rebuild()
	return result(spec, { allocated = allocated, deallocated = deallocated })
end

--- Deallocate a node and everything that is only connected to the tree through it.
commands["tree.deallocate"] = function(params)
	local spec = support.requireBuild().spec
	local node = passives.node(spec, support.required(params, "nodeId", "number"))
	if passives.isStart(node) then
		support.fail("invalid_argument", "node " .. node.id .. " is a start node and cannot be deallocated")
	end
	if not node.alloc then
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") is not allocated")
	end
	local before = allocation.allocatedSet(spec)
	spec:DeallocNode(node)
	local _, deallocated = allocation.changesSince(spec, before)
	build.modFlag = true
	support.rebuild()
	return result(spec, { deallocated = deallocated })
end

return commands
