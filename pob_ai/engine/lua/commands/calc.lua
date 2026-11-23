-- pob_ai engine bridge commands: calc.*
-- Reading the calculation of the active build and asking what-if questions without changing it.
local support = require("pob_ai.support")
local passives = require("pob_ai.passives")
local itemspec = require("pob_ai.itemspec")
local gems = require("pob_ai.gems")
local circumstances = require("pob_ai.circumstances")
local stats = require("pob_ai.stats")

local commands = { }

local REQUIREMENTS = { "Str", "Dex", "Int", "Omni" }

local function warnings()
	local lines = support.array()
	for _, line in pairs(build.controls.warnings.lines) do
		lines[#lines + 1] = StripEscapes(tostring(line))
	end
	table.sort(lines)
	return lines
end

local function mainSkill()
	local skill = build.calcsTab.mainEnv.player.mainSkill
	local flags = skill.skillFlags or { }
	return support.object({
		name = skill.activeEffect and skill.activeEffect.grantedEffect and skill.activeEffect.grantedEffect.name or nil,
		disabled = flags.disable and true or false,
		disableReason = skill.disableReason and StripEscapes(skill.disableReason) or nil,
		-- Whether the skill summons minions, and whether they stay: PoB's skill data marks golems,
		-- spectres and zombies (CalcPerform tells "used a minion skill recently" apart by it).
		minion = flags.minion and true or false,
		permanentMinion = flags.permanentMinion and true or false,
	})
end

--- Stats of the active build. `stats`: omitted for PoB's sidebar stats, "all", or a list of output names.
commands["calc.evaluate"] = function(params)
	support.requireBuild()
	local selectPlayer, selectMinion = stats.selectors(params.stats)
	local output = build.calcsTab.mainOutput
	local evaluation = {
		stats = selectPlayer(output),
		mainSkill = mainSkill(),
		warnings = warnings(),
	}
	if build.calcsTab.mainEnv.minion and type(output.Minion) == "table" then
		evaluation.minionStats = selectMinion(output.Minion)
	end
	return support.object(evaluation)
end

--- A character holds one option of a multiple choice passive. PoB swaps the options when another one
--- is allocated; a what-if changes nothing by itself, so the swap has to be spelled out.
local function checkOptions(addedOptions, removeNodes, caseIndex)
	local chosen = { }
	for _, node in ipairs(addedOptions) do
		local parent = passives.multipleChoiceParent(node)
		local other = chosen[parent]
		if other and other ~= node then
			support.fail("invalid_argument", "case " .. caseIndex .. ": nodes " .. other.id .. " and " .. node.id .. " are options of the same passive; only one of them can be allocated")
		end
		chosen[parent] = node
		for _, sibling in ipairs(passives.allocatedSiblingOptions(node)) do
			if not (removeNodes and removeNodes[sibling]) then
				support.fail("invalid_argument", "case " .. caseIndex .. ": node " .. node.id .. " replaces the allocated option " .. sibling.id .. " (" .. tostring(sibling.dn) .. ") of the same passive; list " .. sibling.id .. " in 'removeNodes'")
			end
		end
	end
end

local function nodeSet(spec, case, caseIndex)
	local addNodes, removeNodes
	local addedOptions = { }
	local addList = support.list(case, "addNodes", true)
	if addList then
		addNodes = { }
		local effects = case.masteryEffects
		if effects == support.null then
			effects = nil
		end
		local includePath = support.optional(case, "includePath", "boolean", false)
		for _, nodeId in ipairs(addList) do
			local node = passives.node(spec, nodeId)
			if node.alloc then
				support.fail("invalid_argument", "case " .. caseIndex .. ": node " .. node.id .. " is already allocated")
			end
			if includePath then
				-- The nodes that allocating this one would really take.
				local path = passives.allocationPath(node)
				if not path then
					support.fail("invalid_argument", "case " .. caseIndex .. ": node " .. node.id .. " cannot be reached from the allocated tree")
				end
				for _, pathNode in ipairs(path) do
					if pathNode ~= node and not pathNode.alloc then
						addNodes[pathNode] = true
					end
				end
			end
			if node.isMultipleChoiceOption then
				addedOptions[#addedOptions + 1] = node
			end
			if node.type == "Mastery" then
				local effectId = type(effects) == "table" and effects[tostring(node.id)]
				if not effectId then
					support.fail("invalid_argument", "case " .. caseIndex .. ": mastery node " .. node.id .. " needs an entry in 'masteryEffects'")
				end
				local effect = passives.masteryEffect(spec, node, effectId)
				passives.requireMasteryEffectFree(spec, node, effectId)
				addNodes[passives.masteryEffectNode(spec, node, effect)] = true
			else
				addNodes[node] = true
			end
		end
	end
	local removeList = support.list(case, "removeNodes", true)
	if removeList then
		removeNodes = { }
		local includeDependents = support.optional(case, "includeDependents", "boolean", false)
		for _, nodeId in ipairs(removeList) do
			local node = passives.node(spec, nodeId)
			if not node.alloc or passives.isStart(node) then
				support.fail("invalid_argument", "case " .. caseIndex .. ": node " .. node.id .. " is not an allocated passive")
			end
			removeNodes[node] = true
			if includeDependents then
				for _, dependent in ipairs(node.depends) do
					removeNodes[dependent] = true
				end
			end
		end
	end
	checkOptions(addedOptions, removeNodes, caseIndex)
	return addNodes, removeNodes
end

--- Whether something the build wears applies magic utility flasks by itself, as Mageblood does.
--- PoB then takes those flasks from the item slots as they are (CalcPerform, "Special handling of
--- Mageblood"), not from a calculation's stand-in.
local function appliesFlasksItself()
	local modDB = build.calcsTab.mainEnv.modDB
	return modDB:Sum("BASE", nil, "LeftActiveMagicUtilityFlasks") > 0 or modDB:Sum("BASE", nil, "RightActiveMagicUtilityFlasks") > 0
end

--- Turn a case into what the calculator takes: an override for nodes and items, and a gem change
--- that has to be put in place around the calculation.
local function prepare(spec, case, caseIndex)
	if type(case) ~= "table" then
		support.fail("invalid_argument", "case " .. caseIndex .. " must be an object")
	end
	local override = { }
	local gemChange
	if case.gem ~= nil and case.gem ~= support.null then
		gemChange = gems.change(case.gem, "case " .. caseIndex)
	end
	local conditions = circumstances.prepare(case, "case " .. caseIndex)
	override.addNodes, override.removeNodes = nodeSet(spec, case, caseIndex)
	local itemCase = case.item
	if itemCase ~= nil and itemCase ~= support.null then
		if type(itemCase) ~= "table" then
			support.fail("invalid_argument", "case " .. caseIndex .. ": 'item' must be an object with 'slot' and 'raw' or 'unique'")
		end
		local slotName = support.required(itemCase, "slot", "string")
		local slot = build.itemsTab.slots[slotName]
		if not slot then
			support.fail("invalid_argument", "case " .. caseIndex .. ": there is no item slot named '" .. slotName .. "'")
		end
		local item = itemspec.create(itemCase)
		if not build.itemsTab:IsItemValidForSlot(item, slotName) then
			support.fail("invalid_slot", "case " .. caseIndex .. ": a " .. tostring(item.type) .. " (" .. item.name .. ") cannot go into the " .. slotName .. " slot")
		end
		-- A stand-in item only contributes its own modifiers. Jewels that rewrite the tree around their
		-- socket would be reported as if they did nothing, so those have to be equipped for real.
		local current = build.itemsTab.items[slot.selItemId]
		local treeChanger = (itemspec.changesPassiveTree(item) and item) or (itemspec.changesPassiveTree(current) and current)
		if treeChanger then
			support.fail("unsupported_what_if", "case " .. caseIndex .. ": " .. treeChanger.name .. " changes the passive tree around its socket, which a what-if cannot stand in for; equip the item and evaluate instead")
		end
		-- A stand-in flask would be judged next to the flask it replaces.
		if slot.controls.activate and appliesFlasksItself() then
			support.fail("unsupported_what_if", "case " .. caseIndex .. ": the build applies magic utility flasks by an item it wears (Mageblood), and Path of Building takes those from the flasks really equipped, so a what-if cannot stand a flask in; equip the flask and evaluate instead")
		end
		override.repSlotName = slotName
		override.repItem = item
	end
	return { override = override, gemChange = gemChange, circumstances = conditions }
end

--- Evaluate hypothetical changes without applying them. Each case may combine:
---   addNodes: [ids], includePath?: bool, masteryEffects?: {nodeId: effectId}
---   removeNodes: [ids], includeDependents?: bool
---   item: {slot, raw | unique | craft, variant?}   (stands in for whatever the slot holds)
---   gem: {group, index, name | null, level?, quality?}   (replaces, adds or takes out one gem)
---   config: {option: value | null}   (the build as it is, judged under other configuration)
---   flasks: {slot: boolean}   (which flasks count as in use)
---   customMods: boolean   (false: the custom modifiers of the configuration count for nothing)
--- Returns `base` (the unchanged build) and one entry per case, all from the same calculation mode so
--- they can be compared directly. `fullDps` also recomputes the build's Full DPS for every case.
--- Refused with `unsupported_what_if`: putting in or taking out a jewel that changes the tree itself
--- (cluster jewels, timeless jewels, Intuitive Leap-like jewels).
commands["calc.what_if"] = function(params)
	local spec = support.requireBuild().spec
	local cases = support.list(params, "cases")
	local fullDps = support.optional(params, "fullDps", "boolean", false)
	local selectPlayer = stats.selectors(params.stats)

	local prepared = { }
	for index, case in ipairs(cases) do
		prepared[index] = prepare(spec, case, index)
	end

	local calcFunc, baseOutput = build.calcsTab:GetMiscCalculator()
	local results = support.array()
	-- PoB recomputes Full DPS on every what-if while its tree view is selected, whatever the caller
	-- asked for. Park the view on another tab for the duration so `fullDps = false` is honoured.
	local viewMode = build.viewMode
	if not fullDps then
		build.viewMode = "CALCS"
	end
	local ok, err = pcall(function()
		for index, case in ipairs(prepared) do
			local function calculate()
				return selectPlayer(calcFunc(case.override, fullDps))
			end
			local function withGems()
				return case.gemChange and gems.with(case.gemChange, calculate) or calculate()
			end
			results[index] = { stats = case.circumstances and circumstances.with(case.circumstances, withGems) or withGems() }
		end
	end)
	build.viewMode = viewMode
	if not ok then
		error(err, 0)
	end
	return support.object({ base = { stats = selectPlayer(baseOutput) }, results = results })
end

local function unsupportedItems()
	local entries = support.array()
	for _, slot in ipairs(build.itemsTab.orderedSlots) do
		local item = slot.selItemId ~= 0 and build.itemsTab.items[slot.selItemId] or nil
		local counted = item and (not slot.nodeId or build.spec.allocNodes[slot.nodeId] ~= nil)
		if counted then
			local lines = itemspec.unsupportedLines(item)
			if #lines > 0 then
				entries[#entries + 1] = { slot = slot.slotName, item = item.name, lines = lines }
			end
		end
	end
	return entries
end

local function unsupportedPassives()
	local entries = support.array()
	for _, node in pairs(build.spec.allocNodes) do
		local lines = passives.unsupportedLines(node)
		if #lines > 0 then
			entries[#entries + 1] = { id = node.id, name = node.dn, lines = lines }
		end
	end
	table.sort(entries, function(a, b)
		return a.id < b.id
	end)
	return entries
end

local function unsupportedGems()
	local entries = support.array()
	for index, socketGroup in ipairs(build.skillsTab.socketGroupList) do
		for _, gemInstance in ipairs(socketGroup.gemList) do
			if gemInstance.errMsg then
				entries[#entries + 1] = { group = index, gem = gemInstance.nameSpec, message = StripEscapes(gemInstance.errMsg) }
			end
		end
	end
	return entries
end

--- What PoB itself reports about the validity of the active build, plus everything the calculation
--- silently leaves out because PoB cannot model it.
commands["calc.diagnostics"] = function()
	support.requireBuild()
	local output = build.calcsTab.mainOutput
	local requirements = support.object()
	for _, attribute in ipairs(REQUIREMENTS) do
		local required = output["Req" .. attribute]
		if type(required) == "number" then
			requirements[attribute] = { required = required, available = support.scalar(output[attribute]) or 0 }
		end
	end
	return support.object({
		warnings = warnings(),
		mainSkill = mainSkill(),
		points = passives.points(build.spec),
		requirements = requirements,
		unsupported = support.object({
			items = unsupportedItems(),
			passives = unsupportedPassives(),
			gems = unsupportedGems(),
		}),
	})
end

return commands
