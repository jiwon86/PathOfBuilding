-- pob_ai engine bridge: passive tree node lookup and description.
local support = require("pob_ai.support")
local weaponSets = require("pob_ai.poe2_weapon_set3")
local wsPassives = require("pob_ai.weapon_set3_passives")

local M = { }

local START_TYPES = { ClassStart = true, AscendClassStart = true }
local CLUSTER_JEWEL_SIZES = { [0] = "Small", [1] = "Medium", [2] = "Large" }
-- Passives added by a cluster jewel are numbered from here on (PassiveSpec:BuildSubgraph).
local FIRST_CLUSTER_PASSIVE_ID = 0x10000

--- Class and ascendancy start nodes follow from the selected class; they are never allocated directly.
function M.isStart(node)
	return START_TYPES[node.type] == true
end

--- Whether an id the spec does not hold right now can come from a cluster jewel: one of the passives
--- it adds, or a jewel socket nested inside it. Those nodes only exist while the jewel's socket is
--- allocated.
function M.isClusterJewelNodeId(spec, nodeId)
	if nodeId >= FIRST_CLUSTER_PASSIVE_ID then
		return true
	end
	local treeNode = spec.tree.nodes[nodeId]
	return treeNode ~= nil and treeNode.expansionJewel ~= nil and treeNode.expansionJewel.parent ~= nil
end

--- The nodes PoB allocates when asked for this unallocated node (PassiveSpec:AllocNode): the node alone
--- when a jewel such as Intuitive Leap lets it be taken without a connection, otherwise the shortest
--- path, the node itself first. nil when the node cannot be allocated from the current tree.
function M.allocationPath(node)
	if node.alloc or not node.path then
		return nil
	end
	if #node.intuitiveLeapLikesAffecting > 0 then
		return { node }
	end
	return node.path
end

--- Passive points it takes to allocate the node: 0 when it is allocated, nil when it cannot be reached.
function M.pathDist(node)
	if node.alloc then
		return 0
	end
	local path = M.allocationPath(node)
	if not path then
		return nil
	end
	return path == node.path and node.pathDist or #path
end

--- The passive a node is an option of (the Ascendant's class picks), as PassiveSpec:AllocNode finds it.
function M.multipleChoiceParent(node)
	return node.isMultipleChoiceOption and node.linked[1] or nil
end

--- Allocated options of the same multiple choice passive. PoB drops them when this node is allocated.
function M.allocatedSiblingOptions(node)
	local siblings = { }
	local parent = M.multipleChoiceParent(node)
	if parent then
		for _, option in ipairs(parent.linked) do
			if option.isMultipleChoiceOption and option.alloc and option ~= node then
				siblings[#siblings + 1] = option
			end
		end
	end
	return siblings
end

-- PoB1's quest schedule is local to buildMode:EstimatePlayerProgress. PoB2 publishes its own
-- schedule on the build after reading the checkout's quest rewards.
local QUEST_POINTS_BY_ACT = {
	{ level = 1, questPoints = 0 }, { level = 12, questPoints = 2 }, { level = 22, questPoints = 4 },
	{ level = 32, questPoints = 6 }, { level = 40, questPoints = 7 }, { level = 44, questPoints = 9 },
	{ level = 50, questPoints = 12 }, { level = 54, questPoints = 15 }, { level = 60, questPoints = 18 },
	{ level = 64, questPoints = 20 }, { level = 67, questPoints = 23 },
}
local MAX_LEVEL = 100
local ASCENDANCY_POINTS = 8
local SECONDARY_ASCENDANCY_POINTS = 8

--- The level PoB estimates a character needs for a number of allocated passives (PoB's own loop).
local function levelForPoints(pointsUsed, extra, acts)
	local act, level = 0, 1
	repeat
		act = act + 1
		local actExtra = (build.acts or act > 2) and extra or 0
		level = math.min(math.max(pointsUsed + 1 - acts[act].questPoints - actExtra, acts[act].level), MAX_LEVEL)
	until act == #acts or level <= acts[act + 1].level
	return level
end

--- Passive points a character of a level has to spend: the most that PoB's estimate fits into it.
function M.pointsAtLevel(level, extra)
	local acts = build.acts or QUEST_POINTS_BY_ACT
	local limit = MAX_LEVEL - 1 + acts[#acts].questPoints + extra
	local points = 0
	while points < limit and levelForPoints(points + 1, extra, acts) <= level do
		points = points + 1
	end
	return points
end

--- The budgets an allocated node is paid from, as PassiveSpec:CountAllocNodes counts it. A bloodline
--- passive counts as an ascendancy passive too; options of a multiple choice passive are free.
function M.pointPools(spec, node)
	if M.isStart(node) or node.isFreeAllocate then
		return { }
	end
	if not node.ascendancyName then
		return { "passive" }
	end
	if node.isMultipleChoiceOption then
		return { }
	end
	local secondary = spec.tree.secondaryAscendNameMap and spec.tree.secondaryAscendNameMap[node.ascendancyName]
	return secondary and { "ascendancy", "secondaryAscendancy" } or { "ascendancy" }
end

--- Points that allocating the node takes from each budget, path included; nil when it cannot be reached.
function M.cost(spec, node)
	if node.alloc then
		return support.object()
	end
	local path = M.allocationPath(node)
	if not path then
		return nil
	end
	local cost = support.object()
	for _, pathNode in ipairs(path) do
		if not pathNode.alloc then
			for _, pool in ipairs(M.pointPools(spec, pathNode)) do
				cost[pool] = (cost[pool] or 0) + 1
			end
		end
	end
	return cost
end

--- Point usage of the spec as PoB counts it, and what a character of the build's level may spend.
function M.points(spec)
	local used, ascendancyUsed, secondaryAscendancyUsed, jewelSockets, weaponSet1, weaponSet2, weaponSet3 = spec:CountAllocNodes()
	local maxWeaponSets, normalUsed, weaponSetCount
	if weaponSet1 then
		-- 각 세트의 같은 순서에 쓰인 포인트는 하나만 소모한다.
		weaponSet3 = weaponSet3 or 0
		normalUsed, used = wsPassives.pointUsage(used, weaponSet1, weaponSet2, weaponSet3)
		weaponSetCount = weaponSets.weaponSetCount(spec)
		local extraWs = build.calcsTab and build.calcsTab.mainOutput and build.calcsTab.mainOutput.PassivePointsToWeaponSetPoints or 0
		maxWeaponSets = (build.maxWeaponSets or 24) + extraWs
	end
	-- Passive points granted by the build itself (e.g. the bandit reward), from the last calculation.
	local extra = build.calcsTab.mainOutput.ExtraPoints or 0
	return support.object({
		used = used,
		normalUsed = normalUsed,
		ascendancyUsed = ascendancyUsed,
		secondaryAscendancyUsed = secondaryAscendancyUsed,
		jewelSockets = jewelSockets,
		extra = extra,
		available = M.pointsAtLevel(build.characterLevel, extra),
		ascendancyAvailable = ASCENDANCY_POINTS,
		secondaryAscendancyAvailable = SECONDARY_ASCENDANCY_POINTS,
		weaponSet1Used = weaponSet1,
		weaponSet2Used = weaponSet2,
		weaponSet3Used = weaponSet3,
		weaponSetAvailable = maxWeaponSets,
		weaponSetCount = weaponSetCount,
	})
end

local function unlockRestoresGeneratedGroups(spec)
	local items, skills = spec.build.itemsTab, spec.build.skillsTab
	for _, slot in ipairs(items.orderedSlots) do
		if slot.weaponSet == 3 then
			local item = items.items[slot.selItemId]
			if item and item.grantedSkills and #item.grantedSkills > 0 then return true end
		end
	end
	local skillSet = skills.skillSets[skills.activeSkillSetId]
	for key, group in pairs(skillSet.removedSocketGroupList or { }) do
		-- PoB keys its cached groups by source, slot, and skill ID separated by NULs.
		local slot = items.slots[key:match("^[^%z]*%z([^%z]+)%z")]
		if slot and slot.weaponSet == 3 and group.enabled ~= false
			and (group.includeInFullDPS or #group.gemList > 0) then return true end
	end
	return false
end

local function refundLowersAutomaticLevel(spec)
	local current = spec.build
	if not current.characterLevelAutoMode or current.characterLevel <= 1 then return false end
	local total, _, _, _, first, second, third = spec:CountAllocNodes()
	local remaining = math.max(first, second)
	if third <= remaining then return false end
	local normal = wsPassives.pointUsage(total, first, second, third)
	local extra = current.calcsTab.mainOutput.ExtraPoints or 0
	return normal + remaining <= M.pointsAtLevel(current.characterLevel - 1, extra)
end

-- Refunding a prerequisite makes BuildAllDependsAndPaths discard the affected
-- travel choices. A calculator override cannot update those saved selections.
function M.unlocksChosenAttributes(spec, node)
	if not node.alloc or not spec.GetAttributeIndexForNodeId then return false end
	for id, override in pairs(spec.hashOverrides) do
		if override.isAttribute then
			local index = spec:GetAttributeIndexForNodeId(id, override.dn)
			local option = spec.tree.nodes[id].options[index]
			if option and option.unlockedBy and isValueInArray(option.unlockedBy, node.id) then return true end
		end
	end
	return false
end

function M.whatIfUnsupported(spec, node)
	if not support.isPoE2 then return false end
	if M.unlocksChosenAttributes(spec, node) then return true end
	local parked = spec.weaponSetDormant
	-- The existing allocation carries its set. An addition would need an explicit choice.
	if (parked and parked[node.id]) or (not node.alloc and wsPassives.isMastery(spec, node)) then return true end
	if not wsPassives.isGate(node) or spec.curAscendClassBaseName ~= node.ascendancyName then return false end
	if node.alloc then
		local skills = spec.build.skillsTab
		local mainGroup = skills.socketGroupList[spec.build.mainSocketGroup]
		-- A rebuild can select a different main skill after removing a generated group.
		return (mainGroup and mainGroup.source ~= nil and not skills:GetSocketGroupWeaponSet(mainGroup, 2))
			or refundLowersAutomaticLevel(spec)
	end
	-- Reopening III can restore saved branches after PoB rebuilds their paths.
	for id, choice in pairs(parked or { }) do
		local candidate = spec.nodes[id]
		if candidate and (wsPassives.isMastery(spec, candidate)
			or choice.mode == 3 and not wsPassives.weaponSetForbidden(candidate)) then return true end
	end
	return unlockRestoresGeneratedGroups(spec)
end

--- Look up a node of the spec by id, failing when the tree has no such node.
function M.node(spec, nodeId)
	local id = support.integer(nodeId, "node id")
	local node = spec.nodes[id]
	if not node then
		support.fail("invalid_argument", "tree " .. spec.treeVersion .. " has no passive node " .. id)
	end
	return node
end

-- PoB2's variant effect is saved in the override, distinct from a mastery or
-- a class-dependent node. AllocNode picks the first option for a new choice.
function M.variantOption(spec, node, effectId)
	if not node.isMultipleChoiceVariant then
		if effectId then support.fail("invalid_argument", "node " .. node.id .. " takes no variantEffect") end
		return
	end
	if not effectId then return spec.hashOverrides[node.id] or node.options[1] end
	for _, option in ipairs(node.options) do
		if option.effectId == effectId then return option end
	end
	support.fail("invalid_argument", "node " .. node.id .. " does not offer variant effect " .. effectId)
end

function M.variantPreview(spec, node, option)
	local projected = setmetatable({ grantedSkills = { } }, { __index = node })
	spec:ReplaceNode(projected, option)
	return projected
end

function M.describeVariant(spec, node, info, dynamic)
	local requirement = node.variantRequirement
	if requirement then
		info.variantRequirement = { nodeId = requirement.nodeId, effectId = requirement.effectId }
	end
	if not node.isMultipleChoiceVariant then return end
	local override = dynamic and spec.hashOverrides[node.id]
	if override then info.variantEffect = override.variantEffectId end
	info.variantOptions = support.array()
	for _, option in ipairs(node.options) do
		info.variantOptions[#info.variantOptions + 1] = {
			effectId = option.effectId, name = option.dn, icon = option.icon,
			stats = support.array({ unpack(option.sd or { }) }),
		}
	end
end

--- Resolve a mastery effect and check that the given mastery node offers it.
function M.masteryEffect(spec, node, effectId)
	local id = support.integer(effectId, "mastery effect id")
	for _, option in ipairs(node.masteryEffects or { }) do
		if option.effect == id then
			return spec.tree.masteryEffects[id]
		end
	end
	support.fail("invalid_argument", "mastery node " .. node.id .. " (" .. tostring(node.dn) .. ") does not offer effect " .. id)
end

--- Fail when another mastery node already uses the effect; PoB allows each effect once per tree.
function M.requireMasteryEffectFree(spec, node, effectId)
	for otherId, otherEffect in pairs(spec.masterySelections) do
		if otherEffect == effectId and otherId ~= node.id then
			support.fail("invalid_argument", "mastery effect " .. effectId .. " is already selected on node " .. otherId)
		end
	end
end

--- A stand-in for a mastery node that carries exactly one effect, for what-if calculations.
--- Mirrors what CalcsTab's node power builder does.
function M.masteryEffectNode(spec, node, effect)
	local effectNode = { id = node.id, type = node.type, name = node.name, sd = { } }
	for index, line in ipairs(effect.sd or { }) do
		effectNode.sd[index] = line
	end
	spec.tree:ProcessStats(effectNode)
	return effectNode
end

--- Whether a line of a node's text says anything. PoB puts a line of one space between a passive's
--- own stats and the ones a timeless jewel adds (PassiveSpec:BuildAllDependsAndPaths, " \n" .. stat).
local function isStatLine(line)
	return line:match("%S") ~= nil
end

local function copyLines(lines)
	local copy = support.array()
	for _, line in ipairs(lines or { }) do
		if isStatLine(line) then
			copy[#copy + 1] = line
		end
	end
	return copy
end

--- PoB2's ProcessNode appends every variant to an unselected node's display text for search.
--- ReplaceNode gives a selected option its own sd and mods, without the display-only suffix.
function M.modifierLines(node)
	if node.isMultipleChoiceVariant then
		local firstChoice = node.mods[#node.stats + 1]
		if firstChoice and firstChoice.isVariantName then return node.stats end
	end
	return node.sd or { }
end

--- Stat lines of the node that PoB could not (fully) turn into modifiers. This reads the node's current
--- modifiers; PoB's own `unknown`/`extra` flags are set once and go stale when a mastery effect is
--- selected or a timeless jewel replaces the node.
function M.unsupportedLines(node)
	local lines = support.array()
	for index, line in ipairs(M.modifierLines(node)) do
		local parsed = node.mods and node.mods[index]
		if isStatLine(line) and parsed and not parsed.combined and (not parsed.list or parsed.extra) then
			lines[#lines + 1] = line
		end
	end
	return lines
end

local effectSupportCache = { }

local function effectIsUnsupported(spec, effectId)
	local key = spec.treeVersion .. ":" .. effectId
	local cached = effectSupportCache[key]
	if cached == nil then
		local probe = { id = 0, type = "Mastery", name = "", sd = copyLines(spec.tree.masteryEffects[effectId].sd) }
		spec.tree:ProcessStats(probe)
		cached = (probe.unknown or probe.extra) and true or false
		effectSupportCache[key] = cached
	end
	return cached
end

--- JSON description of a node in its current state. `withPath` adds the nodes that allocating it takes.
function M.describe(spec, node, withPath)
	local dormant = spec.weaponSetDormant and spec.weaponSetDormant[node.id]
	local info = {
		id = node.id,
		name = node.dn,
		type = node.type,
		ascendancy = node.ascendancyName,
		allocated = node.alloc == true,
		allocMode = (node.alloc and node.allocMode and node.allocMode ~= 0) and node.allocMode or nil,
		dormantWeaponSet = dormant and dormant.mode or nil,
		isWeaponMastery = wsPassives.isMastery(spec, node) and true or nil,
		whatIfUnsupported = M.whatIfUnsupported(spec, node) and true or nil,
		isAttribute = node.isAttribute and true or nil,
		icon = node.isAttribute and node.icon or nil,
		jewelSocket = node.isJewelSocket and true or nil,
		-- The largest cluster jewel the socket takes; absent on sockets that take none.
		clusterJewelSize = node.expansionJewel and CLUSTER_JEWEL_SIZES[node.expansionJewel.size] or nil,
		multipleChoiceOption = node.isMultipleChoiceOption and true or nil,
		-- The passive this node is one option of; only one option per passive can be allocated.
		optionOf = node.isMultipleChoiceOption and M.multipleChoiceParent(node).id or nil,
		-- Nodes that allocating this one takes from the current tree; absent when unreachable.
		pathDist = M.pathDist(node),
		-- What those nodes cost, per budget ("passive", "ascendancy", "secondaryAscendancy").
		cost = M.cost(spec, node),
	}
	local path = withPath and M.allocationPath(node)
	M.describeVariant(spec, node, info, true)
	if path then
		-- The nodes PoB takes when asked for this one, in the order they connect; the node itself last.
		info.path = support.array()
		for index = #path, 1, -1 do
			info.path[#info.path + 1] = path[index].id
		end
	end
	if node.alloc and not M.isStart(node) then
		-- 현재 실제로 할당된 하위 의존 노드만 수집한다(PoB2의 미할당 unlockConstraint 노드가 depends에 섞이는 현상 차단).
		info.dependents = support.array()
		for _, dependent in ipairs(node.depends) do
			if dependent ~= node and dependent.alloc then
				info.dependents[#info.dependents + 1] = dependent.id
			end
		end
	end
	if node.type == "Mastery" then
		local selected = spec.masterySelections[node.id]
		info.selectedEffect = selected
		info.effects = support.array()
		for _, option in ipairs(node.masteryEffects or { }) do
			info.effects[#info.effects + 1] = {
				id = option.effect,
				stats = copyLines(spec.tree.masteryEffects[option.effect].sd),
				unsupported = effectIsUnsupported(spec, option.effect),
			}
		end
		-- An unselected mastery lists every option in node.sd; that is not what the node grants.
		info.stats = selected and copyLines(node.sd) or support.array()
		local unsupportedLines = selected ~= nil and M.unsupportedLines(node) or { }
		info.unsupported = #unsupportedLines > 0
		info.unsupportedLines = info.unsupported and unsupportedLines or nil
	else
		info.stats = copyLines(node.sd)
		local unsupportedLines = M.unsupportedLines(node)
		info.unsupported = #unsupportedLines > 0
		-- Which of the lines PoB cannot (fully) turn into modifiers; absent when it models them all.
		info.unsupportedLines = info.unsupported and unsupportedLines or nil
	end
	return info
end

return M
