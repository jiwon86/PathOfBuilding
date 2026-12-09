-- The native passive-tree click shared by interactive allocation and its read-only comparison.
local support = require("pob_ai.support")
local passives = require("pob_ai.passives")
local catalogue = require("pob_ai.catalogue")

local M = { }
local ATTRIBUTES = { str = "strength", dex = "dexterity", int = "intelligence" }

function M.attributeIndex(node, rawIndex, rawName)
	if rawIndex == nil and rawName == nil then return nil end
	if not node.isAttribute or not node.options then
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") is not a PoE2 attribute choice node")
	end
	if rawIndex ~= nil then
		local idx = support.integer(rawIndex, "attributeIndex")
		if not node.options[idx] then support.fail("invalid_argument", "invalid attributeIndex " .. idx .. " for node " .. node.id) end
		return idx
	end
	local name = rawName:lower()
	name = ATTRIBUTES[name] or name
	for idx, option in ipairs(node.options) do
		if tostring(option.dn or option.name or ""):lower() == name then return idx end
	end
	support.fail("invalid_argument", "unknown attribute '" .. rawName .. "' for node " .. node.id)
end

function M.weaponSetForbidden(node)
	return node.ascendancyName ~= nil or node.type == "Keystone" or node.type == "Socket" or node.containJewelSocket == true
end

function M.weaponSet(spec, node, raw)
	if raw == nil then return nil end
	local mode = support.integer(raw, "weaponSet")
	if mode < 0 or mode > 2 then
		support.fail("invalid_argument", "weaponSet must be 0 (normal), 1 (weapon set 1), or 2 (weapon set 2)")
	elseif mode > 0 and spec.allocMode == nil then
		support.fail("invalid_argument", "weapon-set passive allocation is only supported in Path of Exile 2")
	elseif mode > 0 and M.weaponSetForbidden(node) then
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") cannot be allocated to a weapon set")
	end
	return mode
end

-- PassiveSpec:AllocNode reads the allocation mode when finding a route. A preview must
-- see the same route, including promotion of a weapon-set branch, without switching modes.
function M.path(spec, node, mode)
	local path
	if spec.GetEffectiveAllocationPath and node.path then
		local view = mode ~= nil and setmetatable({ allocMode = mode }, { __index = spec }) or spec
		path = view:GetEffectiveAllocationPath(node)
		if path and #node.intuitiveLeapLikesAffecting > 0 then path = { node } end
	else
		path = passives.allocationPath(node)
	end
	if not path then
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") cannot be reached from the allocated tree" .. (mode and mode > 0 and (" in weapon set " .. mode) or ""))
	end
	local costs = { ascendancy = 0, secondaryAscendancy = 0 }
	for _, pathNode in ipairs(path) do
		if not pathNode.alloc and pathNode.ascendancyName then
			for _, pool in ipairs(passives.pointPools(spec, pathNode)) do costs[pool] = costs[pool] + 1 end
		end
	end
	if costs.ascendancy > 0 or costs.secondaryAscendancy > 0 then
		local points = passives.points(spec)
		for _, pool in ipairs({ "secondaryAscendancy", "ascendancy" }) do
			local used, available = points[pool .. "Used"], points[pool .. "Available"]
			if costs[pool] > 0 and used + costs[pool] > available then
				local label = pool == "ascendancy" and pool or "secondary ascendancy"
				support.fail("invalid_argument", string.format("cannot allocate node %d (%s): requires %d %s point(s), exceeding limit (%d/%d)", node.id, tostring(node.dn), costs[pool], label, used, available))
			end
		end
	end
	return path
end

-- PoB2's calculator attaches weapon-set conditions to the mods it receives. Supply
-- private mods so hovering one set cannot change the other set's next calculation.
local function projectedNode(spec, node, mode, attribute)
	local projected = setmetatable({ allocMode = mode, grantedSkills = { } }, { __index = node })
	if attribute then
		local option = node.options[attribute]
		spec:ReplaceNode(projected, option)
		projected.sd = { unpack(option.sd) }
		spec.tree:ProcessStats(projected)
	else
		projected.modList = new("ModList"):ModList()
		for _, mod in ipairs(node.modList) do projected.modList:AddMod(copyTable(mod)) end
	end
	return projected
end

function M.preview(spec, node, params)
	local allocating = not node.alloc
	local ids, lines, seen = support.array(), support.array(), { }
	local info = { action = allocating and "allocate" or "deallocate", pathIds = ids, unmodelledLines = lines }
	local add, remove = { }, { }
	local skill = build.calcsTab.mainEnv.player.mainSkill
	local source = { db = skill.skillModList or build.calcsTab.mainEnv.player.modDB, cfg = skill.skillCfg }
	local inactive = { }
	local function observe(changed)
		for _, line in ipairs(passives.unsupportedLines(changed)) do
			if not seen[line] then lines[#lines + 1] = line; seen[line] = true end
		end
		if not allocating then
			for _, line in ipairs(catalogue.passiveLines(changed, source)) do
				for _, effect in ipairs(line.effects) do
					if effect.dormant then inactive[line.line] = true; break end
				end
			end
		end
		-- An occupied socket changes the item/cluster graph. Selecting a different
		-- main skill or scaling character level also requires PoB's full build pass.
		if (spec.jewels[changed.id] or 0) ~= 0 or next(changed.grantedSkills or { })
			or changed.modList:List(nil, "ExtraSkill")[1] then info.fullBuild = true end
	end
	local function plan()
		if passives.isStart(node) then support.fail("invalid_argument", "Class and ascendancy starts are fixed by the character's class.") end
		if not allocating then
			local rest = { }
			for _, dependent in ipairs(node.depends) do
				if dependent.alloc and not remove[dependent] then
					remove[dependent] = true
					if dependent ~= node then rest[#rest + 1] = dependent.id end
					observe(dependent)
				end
			end
			table.sort(rest)
			ids[1] = node.id
			for _, id in ipairs(rest) do ids[#ids + 1] = id end
			return
		end
		local attr = M.attributeIndex(node, nil, support.optional(params, "attribute", "string"))
		local mode = M.weaponSet(spec, node, support.optional(params, "weaponSet", "number"))
		local path = M.path(spec, node, mode)
		local effectId = support.optional(params, "masteryEffect", "number")
		local effect
		if node.type == "Mastery" then
			if not effectId then support.fail("invalid_argument", "Select a mastery effect to preview this node.") end
			effect = passives.masteryEffect(spec, node, effectId)
			passives.requireMasteryEffectFree(spec, node, effectId)
		elseif effectId then
			support.fail("invalid_argument", "Only mastery nodes accept a mastery effect.")
		end
		for index = #path, 1, -1 do
			local original = path[index]
			local projected = original
			if original == node and effect then
				projected = passives.masteryEffectNode(spec, node, effect)
			elseif spec.allocMode ~= nil then
				local allocMode = (node.ascendancyName or M.weaponSetForbidden(original)) and 0 or (mode or spec.allocMode)
				-- Intuitive Leap skips AllocNode's loop that switches attribute path nodes.
				local selected = original.isAttribute and (#node.intuitiveLeapLikesAffecting == 0 or attr)
					and (attr or spec.attributeIndex or 1)
				projected = projectedNode(spec, original, allocMode, selected)
				if selected and original.conqueredBy then info.fullBuild = true end
			end
			if original.alloc then remove[original] = true else ids[#ids + 1] = original.id end
			add[projected] = true
			observe(projected)
		end
		for _, sibling in ipairs(passives.allocatedSiblingOptions(node)) do
			remove[sibling] = true
			observe(sibling)
		end
	end
	local ok, err = pcall(plan)
	if not ok then
		if type(err) ~= "table" or err.code ~= "invalid_argument" then error(err, 0) end
		return { action = info.action, pathIds = support.array(), unmodelledLines = lines, reason = err.message }
	end
	info.inactiveLines = support.array()
	for line in pairs(inactive) do info.inactiveLines[#info.inactiveLines + 1] = line end
	table.sort(info.inactiveLines)
	info.fullBuild = info.fullBuild or build.characterLevelAutoMode or nil
	if info.fullBuild and allocating then info.pathAttributeIndex = spec.attributeIndex end
	return info, { addNodes = next(add) and add, removeNodes = next(remove) and remove }
end

return M
