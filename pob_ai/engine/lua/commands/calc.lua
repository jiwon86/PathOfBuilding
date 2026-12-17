-- pob_ai engine bridge commands: calc.*
-- Reading the calculation of the active build and asking what-if questions without changing it.
local support = require("pob_ai.support")
local passives = require("pob_ai.passives")
local itemspec = require("pob_ai.itemspec")
local gems = require("pob_ai.gems")
local circumstances = require("pob_ai.circumstances")
local stats = require("pob_ai.stats")
local flasks = require("pob_ai.flasks")
local calculator = require("pob_ai.calculator")
local itemKeys = require("pob_ai.itemkeys")
local offhand = require("pob_ai.offhand")
local weaponSets = require("pob_ai.poe2_weapon_set3")
local wsPassives = require("pob_ai.weapon_set3_passives")

local commands = { }

local REQUIREMENTS = { "Str", "Dex", "Int", "Omni" }

commands["calc.modifier_inputs"] = function(params)
	support.requireBuild()
	local env = build.calcsTab.mainEnv
	local actor = env.player
	local cfg = actor.mainSkill.skillCfg
	local db = actor.mainSkill.skillModList or actor.modDB
	local values = support.object()
	for _, key in ipairs(support.list(params, "keys")) do
		if type(key) ~= "string" then support.fail("invalid_argument", "expected a named modifier input") end
		local kind, name = key:match("^(%w+):(.+)$")
		if kind == "condition" then values[key] = db:GetCondition(name, cfg) and true or false
		-- ConfigTab's ifFlag reads native flags, not the ModFlag bits of a skill.
		elseif kind == "effect" then values[key] = db:Flag(nil, name) and true or false
		-- ConfigTab's ifCond also sees modifiers whose condition is currently false.
		elseif kind == "uses" then values[key] = env.conditionsUsed[name] ~= nil
		elseif kind == "count" then values[key] = db:GetMultiplier(name, cfg)
		elseif kind == "stat" then values[key] = db:GetStat(name, cfg)
		elseif kind == "base" then values[key] = build.calcsTab.mainEnv.modDB:Sum("BASE", nil, name)
		elseif kind == "flag" and ModFlag[name] then values[key] = bit.band(cfg.flags or 0, ModFlag[name]) ~= 0
		elseif kind == "type" and SkillType[name] then values[key] = actor.mainSkill.skillTypes[SkillType[name]] and true or false
		elseif kind == "support" then values[key] = calcLib.canGrantedEffectSupportActiveSkill(gems.find(name, true).grantedEffect, actor.mainSkill) and true or false
		else support.fail("invalid_argument", "unknown named modifier input: " .. key) end
	end
	return values
end

local function warnings()
	local lines = support.array()
	for _, line in pairs(build.controls.warnings.lines) do
		lines[#lines + 1] = StripEscapes(tostring(line))
	end
	if build.itemsTab.unresolvedRuneItems then
		for name, slot in pairs(build.itemsTab.activeItemSet) do
			if type(slot) == "table" and slot.unresolvedRuneItem and slot.selItemId == 0 then
				lines[#lines + 1] = name .. " has an unknown rune base. The item is saved but excluded from calculations."
			end
		end
	end
	table.sort(lines)
	return lines
end

local function mainSkill()
	local skill = build.calcsTab.mainEnv.player.mainSkill
	local flags = gems.mainEnvFlags(skill)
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
	local curses = support.array()
	for _, curse in ipairs(build.calcsTab.mainEnv.curseSlots or { }) do
		curses[#curses + 1] = { name = curse.name, mark = curse.isMark == true }
	end
	local evaluation = {
		stats = selectPlayer(output, build.calcsTab.mainEnv),
		curses = curses,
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
	local function requireScalarNode(node)
		if passives.whatIfUnsupported(spec, node) then
			support.fail("unsupported_what_if", "case " .. caseIndex .. ": changes through passive " .. node.id .. " need a full tree edit; use node_delta for a single click")
		end
	end
	local addList = support.list(case, "addNodes", true)
	if addList then
		addNodes = { }
		local variants = { }
		local function addNode(node)
			if node.variantRequirement and (not node.variantRequirement.effectId or not spec:IsNodeVariantVisible(node)) then
				support.fail("invalid_argument", "case " .. caseIndex .. ": node " .. node.id .. " requires a different passive variant")
			end
			if node.isMultipleChoiceVariant then
				-- Match AllocNode even when a variant is only an intermediate path node.
				variants[node] = variants[node] or passives.variantPreview(spec, node, passives.variantOption(spec, node))
				node = variants[node]
			end
			addNodes[node] = true
		end
		local effects = case.masteryEffects
		if effects == support.null then
			effects = nil
		end
		local includePath = support.optional(case, "includePath", "boolean", false)
		for _, nodeId in ipairs(addList) do
			local node = passives.node(spec, nodeId)
			requireScalarNode(node)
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
						requireScalarNode(pathNode)
						-- A path to a variant may first grant a new skill group
						-- (Virtuous Barrier before Implanted Gems). Only a full
						-- tree click creates it before computing the chosen effect.
						if node.isMultipleChoiceVariant and pathNode.modList:List(nil, "ExtraSkill")[1] then
							support.fail("unsupported_what_if", "case " .. caseIndex .. ": path to variant " .. node.id .. " grants a skill; use node_delta for the full tree edit")
						end
						addNode(pathNode)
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
				addNode(node)
			end
		end
	end
	local removeList = support.list(case, "removeNodes", true)
	if removeList then
		removeNodes = { }
		local includeDependents = support.optional(case, "includeDependents", "boolean", false)
		for _, nodeId in ipairs(removeList) do
			local node = passives.node(spec, nodeId)
			requireScalarNode(node)
			if not node.alloc or passives.isStart(node) then
				support.fail("invalid_argument", "case " .. caseIndex .. ": node " .. node.id .. " is not an allocated passive")
			end
			removeNodes[node] = true
			if includeDependents then
				for _, dependent in ipairs(node.depends) do
					if dependent.alloc then
						requireScalarNode(dependent)
						removeNodes[dependent] = true
					end
				end
			end
		end
	end
	checkOptions(addedOptions, removeNodes, caseIndex)
	return addNodes, removeNodes
end

local function losesKeystoneRadiusPath(spec, socket, replacement, removed)
	local jewel = replacement and replacement.jewelData
	for _, node in ipairs(socket.depends) do
		if spec.allocNodes[node.id] and not node.connectedToStart and not removed[node]
			and isValueInArray(node.intuitiveLeapLikesAffecting, socket) then
			if not (jewel and jewel.fromNothingKeystones and replacement.jewelRadiusIndex
				and spec:NodeInKeystoneRadius(jewel.fromNothingKeystones, node.id, replacement.jewelRadiusIndex)) then
				return true
			end
		end
	end
	return false
end

local function losesAlternateClassPath(spec, socket, className, replacement, removed)
	local function startNode(jewel)
		local name = jewel and jewel.jewelData and jewel.jewelData.alternateClassStart
		return spec.nodes[spec.tree.classStartNodeNameMap[name]]
	end
	local oldStart = spec.nodes[spec.tree.classStartNodeNameMap[className]]
	if not oldStart or oldStart.alloc then return false end

	local alternateStarts = { }
	for nodeId, itemId in pairs(spec.jewels) do
		local node = spec.allocNodes[nodeId]
		if node and node ~= socket and not removed[node] then
			local start = startNode(spec:GetJewel(itemId))
			if start then alternateStarts[start.id] = start end
		end
	end
	local newStart = startNode(replacement)
	if newStart then alternateStarts[newStart.id] = newStart end
	if alternateStarts[oldStart.id] then return false end

	for _, neighbor in ipairs(oldStart.linked) do
		if neighbor.alloc then
			local visited = { }
			local connected = spec:FindStartFromNode(neighbor, visited, nil, neighbor.allocMode, alternateStarts)
			for _, node in ipairs(visited) do node.visited = false end
			if not connected then
				for _, node in ipairs(visited) do
					if not removed[node] and not node.isFreeAllocate and #node.intuitiveLeapLikesAffecting == 0 then
						return true
					end
				end
			end
		end
	end
	return false
end

--- The native calculator re-evaluates jewel modifiers, but cannot refund regular
--- passives whose disconnected allocation depended on the original jewel.
local function losesJewelPath(spec, nodeId, current, replacement, removed)
	local socket = nodeId and spec.allocNodes[nodeId]
	local jewel = current and current.jewelData
	if not socket or not jewel or not (jewel.fromNothingKeystone or jewel.alternateClassStart) then return false end
	removed = removed or { }
	if removed[socket] then replacement = nil end
	return (jewel.fromNothingKeystone and losesKeystoneRadiusPath(spec, socket, replacement, removed))
		or (jewel.alternateClassStart and losesAlternateClassPath(spec, socket, jewel.alternateClassStart, replacement, removed))
end

--- Turn a case into what the calculator takes: an override for nodes and items, and a gem change
--- that has to be put in place around the calculation.
local function prepare(spec, case, caseIndex, needsUptime)
	if type(case) ~= "table" then
		support.fail("invalid_argument", "case " .. caseIndex .. " must be an object")
	end
	local override = { }
	local gemChange
	if case.gem ~= nil and case.gem ~= support.null then
		gemChange = gems.change(case.gem, "case " .. caseIndex)
	end
	if case.addGroup ~= nil and case.addGroup ~= support.null then
		if gemChange then support.fail("invalid_argument", "case " .. caseIndex .. ": give either 'addGroup' or 'gem'") end
		local group = gems.group(case.addGroup, #build.skillsTab.socketGroupList + 1)
		gemChange = { append = true, socketGroup = group, where = "case " .. caseIndex }
	end
	local conditions = circumstances.prepare(case, "case " .. caseIndex)
	override.addNodes, override.removeNodes = nodeSet(spec, case, caseIndex)
	local unlocksWeaponSet3 = false
	if support.isPoE2 and override.addNodes then
		for node in pairs(override.addNodes) do
			if wsPassives.isGate(node) and spec.curAscendClassBaseName == node.ascendancyName then
				unlocksWeaponSet3 = true
				break
			end
		end
	end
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
		if slot.weaponSet == 3 and weaponSets.weaponSetCount(spec) < 3 then
			support.fail("invalid_argument", "case " .. caseIndex .. ": weapon set 3 requires Manifold Master (50042)")
		end
		local remove = support.optional(itemCase, "remove", "boolean", false)
		local item
		if remove then
			if type(case.flasks) == "table" and case.flasks[slotName] == true then
				support.fail("invalid_argument", "case " .. caseIndex .. ": cannot activate the " .. slotName .. " slot while removing its flask")
			end
			for field in pairs(itemCase) do
				if field ~= "remove" and field ~= "slot" then
					support.fail("invalid_argument", "case " .. caseIndex .. ": removing an item cannot specify " .. field)
				end
			end
		else
			item = itemspec.createForEquip(itemCase)
		end
		if item and not build.itemsTab:IsItemValidForSlot(item, slotName) then
			support.fail("invalid_slot", "case " .. caseIndex .. ": a " .. tostring(item.type) .. " (" .. item.name .. ") cannot go into the " .. slotName .. " slot")
		end
		-- A stand-in item only contributes its own modifiers. Jewels that rewrite the tree around their
		-- socket would be reported as if they did nothing, so those have to be equipped for real.
		local current = build.itemsTab.items[slot.selItemId]
		local treeChanger = (itemspec.changesPassiveTree(item) and item) or (itemspec.changesPassiveTree(current) and current)
		if treeChanger then
			support.fail("unsupported_what_if", "case " .. caseIndex .. ": " .. treeChanger.name .. " changes the passive tree around its socket, which a what-if cannot stand in for; equip the item and evaluate instead")
		end
		if losesJewelPath(spec, slot.nodeId, current, item, override.removeNodes) then
			support.fail("unsupported_what_if", "case " .. caseIndex .. ": changing " .. current.name .. " would refund passives it connects. Apply the change and evaluate to include those refunds.")
		end
		-- A stand-in flask would be judged next to the flask it replaces.
		if slot.controls.activate and not needsUptime then
			local left, right = flasks.automaticCounts(build.calcsTab.mainEnv)
			if left > 0 or right > 0 then
				support.fail("unsupported_what_if", "case " .. caseIndex .. ": the build applies magic utility flasks by an item it wears (Mageblood), and Path of Building takes those from the flasks really equipped, so a what-if cannot stand a flask in; equip the flask and evaluate instead")
			end
		end
		override.repSlotName = slotName
		override.repItem = item
	end
	return { override = override, gemChange = gemChange, circumstances = conditions, unlocksWeaponSet3 = unlocksWeaponSet3 }
end

local function jsonType(value)
	local meta = getmetatable(value)
	return meta and meta.__jsontype
end

-- perCaseStatus에서 케이스 하나만 거절되는 오류. 케이스를 준비하는 동안 나는 오류만 해당하고,
-- 그 밖의 오류는 배치 전체를 거절한다(pob_ai/engine/what_if.py의 _PER_CASE_CODES와 같아야 한다).
local perCaseCodes = {
	unsupported_what_if = true,
	invalid_argument = true,
	invalid_item = true,
	invalid_slot = true,
}

local function prepareCases(spec, params, needsUptime, perCaseStatus, results)
	local cases = support.list(params, "cases")
	if perCaseStatus and jsonType(cases) ~= "array" then
		support.fail("invalid_argument", "parameter 'cases' must be an array")
	end
	local prepared = { }
	for index, case in ipairs(cases) do
		if perCaseStatus then
			if jsonType(case) ~= "object" then
				support.fail("invalid_argument", "case " .. index .. " must be an object")
			end
			local name = support.optional(case, "name", "string", support.null)
			local ok, value = pcall(prepare, spec, case, index, needsUptime)
			if ok then
				value.resultIndex, value.name = index, name
				prepared[#prepared + 1] = value
			elseif type(value) == "table" and value.pobAiError and perCaseCodes[value.code] then
				-- A cached case or worker shard can have a different ordinal on its next use.
				local reason = value.message:gsub("^case " .. index .. ": ", "")
				results[index] = { name = name, status = "unsupported", code = value.code, reason = reason }
			else
				error(value, 0)
			end
		else
			prepared[index] = prepare(spec, case, index, needsUptime)
		end
	end
	return prepared
end

--- Evaluate hypothetical changes without applying them. Each case may combine:
---   addNodes: [ids], includePath?: bool, masteryEffects?: {nodeId: effectId}
---   removeNodes: [ids], includeDependents?: bool
---   item: {slot, raw | unique | craft, variant?, alt_variants?} 또는 {slot, remove: true}
---   gem: {group, index, name | null, level?, quality?}   (replaces, adds or takes out one gem)
---   config: {option: value | null}   (the build as it is, judged under other configuration)
---   flasks: {slot: boolean}   (which flasks count as in use)
---   customMods: boolean   (false: the custom modifiers of the configuration count for nothing)
---   extraMods: [모디파이어 문자열]   (이 케이스에서만 활성화)
--- Returns `base` (the unchanged build) and one entry per case, all from the same calculation mode so
--- they can be compared directly. `fullDps` also recomputes the build's Full DPS for every case.
--- A case that changes a main-hand weapon or the passives granting a PoB2 weapon keystone is
--- calculated with the off hands as really making the change leaves them (offhand.lua).
--- Refused with `unsupported_what_if`: putting in or taking out a jewel that changes the tree itself
--- (cluster jewels, timeless jewels, Intuitive Leap-like jewels), or removing a grant that an
--- allocated passive relies on when the case leaves that passive allocated.
local function whatIf(params, prepared)
	local spec = support.requireBuild().spec
	local fullDps = support.optional(params, "fullDps", "boolean", false)
	local accelerated = support.optional(params, "accelerate", "boolean", false)
	local perCaseStatus = support.optional(params, "perCaseStatus", "boolean", false)
	if perCaseStatus and jsonType(params.stats) == "object" then
		support.fail("invalid_argument", "'stats' must be omitted, \"all\" or an array of output names")
	end
	local selectPlayer, _, needsUptime, needsEnvironment = stats.selectors(params.stats)
	local results = support.array()
	prepared = prepared or prepareCases(spec, params, needsUptime, perCaseStatus, results)

	support.resetItemSupportFlags()
	local calcFunc, baseOutput = build.calcsTab:GetMiscCalculator()
	-- PoB recomputes Full DPS on every what-if while its tree view is selected, whatever the caller
	-- asked for. Park the view on another tab for the duration so `fullDps = false` is honoured.
	local viewMode = build.viewMode
	if not fullDps then
		build.viewMode = "CALCS"
	end
	local function run()
		local known = { }
		local nodeKey
		local itemKey, lookup, remember
		if accelerated then itemKey, lookup, remember = itemKeys.forSelection(params.stats, fullDps) end
		for index, case in ipairs(prepared) do
			-- The off hands as really making the change leaves them (offhand.lua).
			local slots = offhand.plan(case.override)
			local function calculate()
				support.resetItemSupportFlags()
				return offhand.around(slots, case.override, function(override)
					local calcs = build.calcsTab.calcs
					local env, output
					if accelerated then
						env, output = calculator.evaluate(calcs, override, fullDps, baseOutput)
					elseif needsUptime or needsEnvironment then
						-- GetMiscCalculator returns only output. Some stats read this case's actor or modifier DB.
						env = calcs.initEnv(build, "CALCULATOR", override)
						env.triggerSourceCache = { }
						calcs.perform(env)
					end
					output = output or (env and not fullDps and env.player.output or calcFunc(override, fullDps))
					local activatesGroups = case.unlocksWeaponSet3 or case.gemChange and case.gemChange.append
					if fullDps and activatesGroups and not baseOutput.FullDPS then
						-- 원본에 집계 대상이 없으면 네이티브 비교기는 새로 활성화된 그룹도 건너뛴다.
						local full = calcs.calcFullDPS(build, "CALCULATOR", override)
						output.FullDPS, output.FullDotDPS = full.combinedDPS, full.TotalDotDPS
					end
					return selectPlayer(output, env)
				end)
			end
			local function withSlot()
				if needsUptime and case.override.repSlotName and case.override.repSlotName:match("^Flask %d$") then
					return flasks.withReplacement(case.override, calculate)
				end
				return calculate()
			end
			local function withGems()
				return case.gemChange and gems.withChange(case.gemChange, withSlot) or withSlot()
			end
			if accelerated and not nodeKey and (case.override.addNodes or case.override.removeNodes) then
				nodeKey = calculator.nodeKeys()
			end
			local key = nodeKey and nodeKey(case)
			if accelerated and case.gemChange and not case.circumstances and not (case.override.repSlotName
				or case.override.addNodes or case.override.removeNodes) then
				support.resetItemSupportFlags()
				key = gems.inactiveSupportKey(case.gemChange)
			end
			local inventoryKey = itemKey and itemKey(case)
			local outcome = inventoryKey and lookup(inventoryKey) or key and known[key]
			if not outcome then
				outcome = { stats = case.circumstances and circumstances.with(case.circumstances, withGems) or withGems() }
				if key then known[key] = outcome end
				if inventoryKey then remember(inventoryKey, outcome) end
			end
			if perCaseStatus then
				results[case.resultIndex] = { name = case.name, status = "ok", stats = outcome.stats }
			else
				results[index] = outcome
			end
		end
	end
	local ok, err
	if accelerated and #prepared > 1 then
		ok, err = pcall(calculator.withBaseMods, build.calcsTab.calcs, run)
	else
		ok, err = pcall(run)
	end
	build.viewMode = viewMode
	if not ok then
		error(err, 0)
	end
	return support.object({ base = { stats = selectPlayer(baseOutput, build.calcsTab.mainEnv) }, results = results })
end

commands["calc.what_if"] = whatIf

commands["calc.node_delta"] = function(params)
	local spec = support.requireBuild().spec
	local node = passives.node(spec, support.required(params, "nodeId", "number"))
	local info, override = require("pob_ai.passive_click").preview(spec, node, params)
	if override and not info.fullBuild then
		info.comparison = whatIf({ stats = params.stats, fullDps = true }, { { override = override } })
	end
	return info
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
