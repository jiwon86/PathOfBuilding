-- The native passive-tree click shared by interactive allocation and its read-only comparison.
local support = require("pob_ai.support")
local passives = require("pob_ai.passives")
local catalogue = require("pob_ai.catalogue")
local weaponSets = require("pob_ai.poe2_weapon_set3")
local wsPassives = require("pob_ai.weapon_set3_passives")

local M = { }
local ATTRIBUTES = { str = "strength", dex = "dexterity", int = "intelligence" }

function M.attributeUnlocked(spec, node, option)
	return not option.unlockedBy or spec:IsUnlockedAttributeForNodeId(node.id, option.dn)
end

function M.attributeIndex(spec, node, rawIndex, rawName)
	if rawIndex == nil and rawName == nil then return nil end
	if not node.isAttribute or not node.options then
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") is not a PoE2 attribute choice node")
	end
	local index
	if rawIndex ~= nil then
		index = support.integer(rawIndex, "attributeIndex")
		if not node.options[index] then support.fail("invalid_argument", "invalid attributeIndex " .. index .. " for node " .. node.id) end
	else
		local name = rawName:lower()
		name = ATTRIBUTES[name] or name
		for idx, option in ipairs(node.options) do
			if tostring(option.dn or option.name or ""):lower() == name then index = idx; break end
		end
		if not index then support.fail("invalid_argument", "unknown attribute '" .. rawName .. "' for node " .. node.id) end
	end
	local option = node.options[index]
	-- SwitchAttributeNode silently ignores locked options. Refuse the click
	-- before it can spend points or preview an unavailable modifier.
	if not M.attributeUnlocked(spec, node, option) then
		support.fail("invalid_argument", "attribute '" .. option.dn .. "' is locked for node " .. node.id)
	end
	return index
end

-- Refunding an unlock can leave the last-used brush pointing at a locked
-- option. Subsequent clicks without an explicit choice use PoB's initial brush.
function M.pathAttribute(spec, path, selected)
	local index = selected or spec.attributeIndex
	if not index then return end
	local brush
	for _, node in ipairs(path) do
		if node.isAttribute then
			local option = node.options[index]
			if not selected and option and not M.attributeUnlocked(spec, node, option) then return 1 end
			brush = M.attributeIndex(spec, node, index)
		end
	end
	return brush
end

M.weaponSetForbidden = wsPassives.weaponSetForbidden

function M.weaponSet(spec, node, raw)
	local mode = raw ~= nil and support.integer(raw, "weaponSet") or nil
	if wsPassives.isMastery(spec, node) then
		local problem = wsPassives.masteryError(spec, node, mode)
		if problem then support.fail("invalid_argument", problem) end
		return mode
	end
	if mode == nil then return nil end
	if mode < 0 or mode > 3 then
		support.fail("invalid_argument", "weaponSet must be 0 (normal) or a weapon set from 1 to 3")
	elseif mode > 0 and spec.allocMode == nil then
		support.fail("invalid_argument", "weapon-set passive allocation is only supported in Path of Exile 2")
	elseif mode == 3 and weaponSets.weaponSetCount(spec) < 3 then
		support.fail("invalid_argument", "weapon set 3 requires Manifold Master (50042)")
	elseif mode > 0 and M.weaponSetForbidden(node) then
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") cannot be allocated to a weapon set")
	end
	return mode
end

-- PassiveSpec:AllocNode reads the allocation mode when finding a route. A preview must
-- see the same route, including promotion of a weapon-set branch, without switching modes.
function M.path(spec, node, mode)
	if wsPassives.isMastery(spec, node) then return { node } end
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
	local dormant = spec.weaponSetDormant and spec.weaponSetDormant[node.id]
	local allocating = (not node.alloc or params.variantEffect ~= nil) and not dormant
	local ids, lines, seen = support.array(), support.array(), { }
	local info = { action = allocating and "allocate" or "deallocate", pathIds = ids, unmodelledLines = lines }
	local add, remove, pathAttr = { }, { }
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
			if dormant then
				ids[1], info.fullBuild = node.id, true
				return
			end
			local rest = { }
			for _, dependent in ipairs(node.depends) do
				if dependent.alloc and not remove[dependent] then
					remove[dependent] = true
					if dependent ~= node then rest[#rest + 1] = dependent.id end
					observe(dependent)
					if wsPassives.isSensitive(spec, dependent) or passives.unlocksChosenAttributes(spec, dependent)
						or dependent.isMultipleChoiceVariant then info.fullBuild = true end
				end
			end
			table.sort(rest)
			ids[1] = node.id
			for _, id in ipairs(rest) do ids[#ids + 1] = id end
			return
		end
		local attr = M.attributeIndex(spec, node, nil, support.optional(params, "attribute", "string"))
		local variant = passives.variantOption(spec, node, support.optional(params, "variantEffect", "number"))
		local mode = M.weaponSet(spec, node, support.optional(params, "weaponSet", "number"))
		if mode == 3 or wsPassives.isSensitive(spec, node) then info.fullBuild = true end
		local path = node.alloc and { node } or M.path(spec, node, mode)
		pathAttr = M.pathAttribute(spec, path, attr)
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
			if wsPassives.isSensitive(spec, original) then info.fullBuild = true end
			local projected = original
			if original == node and effect then
				projected = passives.masteryEffectNode(spec, node, effect)
			elseif original.isMultipleChoiceVariant then
				local option = original == node and variant or passives.variantOption(spec, original)
				projected = passives.variantPreview(spec, original, option)
				info.fullBuild = true
			elseif spec.allocMode ~= nil then
				local allocMode = (node.ascendancyName or M.weaponSetForbidden(original)) and 0 or (mode or spec.allocMode)
				-- Intuitive Leap skips AllocNode's loop that switches attribute path nodes.
				local selected = original.isAttribute and (#node.intuitiveLeapLikesAffecting == 0 or attr)
					and (pathAttr or 1)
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
	if info.fullBuild and allocating then info.pathAttributeIndex = pathAttr end
	return info, { addNodes = next(add) and add, removeNodes = next(remove) and remove }
end

return M
