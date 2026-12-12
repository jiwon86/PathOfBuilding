-- PoB2 네이티브 패시브 경로, 저장, 실행 취소, 진행도에 세 번째 세트를 연결한다.
local spec = "Classes/PassiveSpec.lua"
local build = "Modules/Build.lua"

return function(patch, nativeSets)
	patch(spec, [=[local PassiveSpecClass = newClass("PassiveSpec", "UndoHandler")]=], [=[local PassiveSpecClass = newClass("PassiveSpec", "UndoHandler")
local wsPassives = require("pob_ai.weapon_set3_passives")]=])
	patch(spec, [=[
function PassiveSpecClass:ImportFromNodeList(className, classId, ascendClassId, secondaryAscendClassId, hashList, weaponSets, hashOverrides, masteryEffects, treeVersion)
  if hashOverrides == nil then hashOverrides = {} end
]=], [=[
function PassiveSpecClass:ImportFromNodeList(className, classId, ascendClassId, secondaryAscendClassId, hashList, weaponSets, hashOverrides, masteryEffects, treeVersion)
	self.weaponSetDormant = nil
  if hashOverrides == nil then hashOverrides = {} end
]=])
	patch(spec, [=[
				local weaponSet = tonumber(node.elem:match("^WeaponSet(%d)"))
				for nodeId in node.attrib.nodes:gmatch("%d+") do
					weaponSets[tonumber(nodeId)] = weaponSet
				end
]=], [=[
				local weaponSet = tonumber(node.elem:match("^WeaponSet([123])$"))
				if not weaponSet then
					launch:ShowErrMsg("^1Error parsing '%s': invalid weapon set element '%s'", dbFileName, node.elem)
					return true
				end
				for nodeId in node.attrib.nodes:gmatch("%d+") do
					local id = tonumber(nodeId)
					if weaponSets[id] and weaponSets[id] ~= weaponSet then
						launch:ShowErrMsg("^1Error parsing '%s': passive %d belongs to multiple weapon sets", dbFileName, id)
						return true
					end
					weaponSets[id] = weaponSet
				end
]=])
	patch(spec, [=[
	local sortedAllocNodeIds = { }
	for nodeId in pairs(self.allocNodes) do
		t_insert(sortedAllocNodeIds, nodeId)
	end
	table.sort(sortedAllocNodeIds)
	for _, nodeId in ipairs(sortedAllocNodeIds) do
		local node = self.allocNodes[nodeId]
		if not (node.isGrantedPassive and node.isFreeAllocate) then
			t_insert(allocNodeIdList, nodeId)
		end
		if self.nodes[nodeId].allocMode and self.nodes[nodeId].allocMode ~= 0 then
			local weaponSet = self.nodes[nodeId].allocMode
			if not weaponSets[weaponSet] then
				weaponSets[weaponSet] = { }
			end
			t_insert(weaponSets[weaponSet], nodeId)
		end
	end
	local masteryNodeIdList = { }
	for mastery in pairs(self.masterySelections) do
		t_insert(masteryNodeIdList, mastery)
	end
	table.sort(masteryNodeIdList)
	local masterySelections = { }
	for _, mastery in ipairs(masteryNodeIdList) do
		t_insert(masterySelections, "{"..mastery..","..self.masterySelections[mastery].."}")
	end
]=], [=[
	local sortedAllocNodeIds, dormantModes, dormantEffects = { }, { }, { }
	for nodeId in pairs(self.allocNodes) do
		t_insert(sortedAllocNodeIds, nodeId)
	end
	wsPassives.captureParked(self, sortedAllocNodeIds, dormantModes, dormantEffects)
	table.sort(sortedAllocNodeIds)
	for _, nodeId in ipairs(sortedAllocNodeIds) do
		local node = self.allocNodes[nodeId]
		if not node or not (node.isGrantedPassive and node.isFreeAllocate) then
			t_insert(allocNodeIdList, nodeId)
		end
		local weaponSet = node and node.allocMode or dormantModes[nodeId]
		if weaponSet and weaponSet ~= 0 then
			if not weaponSets[weaponSet] then
				weaponSets[weaponSet] = { }
			end
			t_insert(weaponSets[weaponSet], nodeId)
		end
	end
	local masteryNodeIdList = { }
	for mastery, effect in pairs(self.masterySelections) do
		dormantEffects[mastery] = effect
	end
	for mastery in pairs(dormantEffects) do t_insert(masteryNodeIdList, mastery) end
	table.sort(masteryNodeIdList)
	local masterySelections = { }
	for _, mastery in ipairs(masteryNodeIdList) do
		t_insert(masterySelections, "{"..mastery..","..dormantEffects[mastery].."}")
	end
]=])
	if not nativeSets then
		patch(spec, [=[if #weaponSets > 0 then]=], [=[if next(weaponSets) ~= nil then]=])
	end
	patch(spec, [=[
	self.ignoreAllocatingSubgraph = false

	-- There are 3 allocation modes, [0] normal points, [1] weapon set 1, [2] weapon set 2
]=], [=[
	self.ignoreAllocatingSubgraph = false
	self.weaponSetDormant = nil

	-- 공용 0, 무기 세트 I/II/III는 1/2/3이다.
]=])
	patch(spec, [=[
function PassiveSpecClass:AllocNode(node, altPath)
	self.build.treeTab.viewer.searchStrCached = ""
]=], [=[
function PassiveSpecClass:AllocNode(node, altPath)
	self.build.treeTab.viewer.searchStrCached = ""
	if wsPassives.isMastery(self, node) then return wsPassives.allocateMastery(self, node) end
]=])
	patch(spec, [=[
function PassiveSpecClass:DeallocNode(node)
	self.build.treeTab.viewer.searchStrCached = ""
	for _, depNode in ipairs(node.depends) do
]=], [=[
function PassiveSpecClass:DeallocNode(node)
	self.build.treeTab.viewer.searchStrCached = ""
	wsPassives.beforeRefund(self, node)
	for _, depNode in ipairs(node.depends) do
		if not depNode.alloc then goto parkedWeaponNode end
]=])
	patch(spec, [=[
		self:DeallocSingleNode(depNode)
	end

	-- Rebuild all paths and dependencies for all allocated nodes
]=], [=[
		self:DeallocSingleNode(depNode)
		::parkedWeaponNode::
	end

	-- Rebuild all paths and dependencies for all allocated nodes
]=])
	-- 두 버전 모두 일반 패시브에 비용을 부과하는 지점에서 세트 사용량을 센다.
	local third = nativeSets and ", weaponSet3Used" or ""
	local counters = "weaponSet1Used, weaponSet2Used" .. third
	patch(spec, "local used, ascUsed, secondaryAscUsed, sockets, " .. counters
		.. " = 0, 0, 0, 0, 0, 0" .. (nativeSets and ", 0" or ""), [=[local used, ascUsed, secondaryAscUsed, sockets = 0, 0, 0, 0
	local weaponPoints = { 0, 0, 0 }]=])
	patch(spec, [=[
			else
				used = used + 1
			end
			if node.type == "Socket" then
				sockets = sockets + 1
			end
		end

		if node.allocMode == 1 then
			weaponSet1Used = weaponSet1Used + 1
		elseif node.allocMode == 2 then
			weaponSet2Used = weaponSet2Used + 1
]=] .. (nativeSets and [=[
		elseif node.allocMode == 3 then
			weaponSet3Used = weaponSet3Used + 1
]=] or "") .. [=[
		end
	end
	return used, ascUsed, secondaryAscUsed, sockets, ]=] .. counters, [=[
			else
				used = used + 1
				if weaponPoints[node.allocMode] then
					weaponPoints[node.allocMode] = weaponPoints[node.allocMode] + 1
				end
			end
			if node.type == "Socket" then sockets = sockets + 1 end
		end
	end
	return used, ascUsed, secondaryAscUsed, sockets, unpack(weaponPoints)]=])
	patch(spec, [=[function PassiveSpecClass:BuildAllDependsAndPaths()]=], [=[function PassiveSpecClass:BuildAllDependsAndPaths()
	local wasUnlocked, resumedWeaponNodes = wsPassives.beforePaths(self)]=])
	patch(spec, [=[
	self:BuildNodePathsToRootNodes(alternateClassStartNodesArray)
end
]=], [=[
	self:BuildNodePathsToRootNodes(alternateClassStartNodesArray)
	if wsPassives.afterPaths(self, wasUnlocked, resumedWeaponNodes) then self:BuildAllDependsAndPaths() end
end
]=])
	patch(spec, [=[
	local selections = { }
	for mastery, effect in pairs(self.masterySelections) do
		selections[mastery] = effect
	end
	local classInternalId = self.tree.classes[self.curClassId].integerId
]=], [=[
	local selections = { }
	for mastery, effect in pairs(self.masterySelections) do
		selections[mastery] = effect
	end
	wsPassives.captureParked(self, allocNodeIdList, weaponSets, selections)
	local classInternalId = self.tree.classes[self.curClassId].integerId
]=])

	patch(build, [=[local buildMode = new("ControlHost"):ControlHost()]=], [=[local buildMode = new("ControlHost"):ControlHost()
local wsPassives = require("pob_ai.weapon_set3_passives")
local ws3 = require("pob_ai.poe2_weapon_set3")]=])
	patch(build, [=[
	self.outputRevision = 1
	self.calcsTab:BuildOutput()
]=], [=[
	self.outputRevision = 1
	wsPassives.resetLockedBrush(self.spec)
	self.itemsTab:ReconcileWeaponSet3()
	self.calcsTab:BuildOutput()
]=])
	patch(build, [=[
		self.outputRevision = self.outputRevision + 1
		self.buildFlag = false
		self.calcsTab:BuildOutput()
]=], [=[
		self.outputRevision = self.outputRevision + 1
		self.buildFlag = false
		wsPassives.resetLockedBrush(self.spec)
		self.itemsTab:ReconcileWeaponSet3()
		self.calcsTab:BuildOutput()
]=])
	if nativeSets then return end
	patch(build, [=[
		local PointsUsed, AscUsed, SecondaryAscUsed, socketsUsed, weaponSet1Used, weaponSet2Used = self.spec:CountAllocNodes()
]=], [=[
		local rawUsed, AscUsed, SecondaryAscUsed, socketsUsed, weaponSet1Used, weaponSet2Used, weaponSet3Used = self.spec:CountAllocNodes()
		local _, PointsUsed = wsPassives.pointUsage(rawUsed, weaponSet1Used, weaponSet2Used, weaponSet3Used)
]=])
	patch(build, [=[ - extra - m_min(weaponSet1Used, weaponSet2Used),]=], [=[ - extra,]=])
	patch(build, [=[local normalPassives = PointsUsed - m_min(weaponSet1Used, weaponSet2Used)]=], [=[local normalPassives = PointsUsed]=])
	patch(build, [=[
		-- if you are using more than maxWeaponSets + extraWeaponSets, you are using too many weapon sets
		local warningsWeaponSet = false
		if weaponSet1Used > (maxWeaponSets + extraWeaponSets) then
			warningsWeaponSet = true
			InsertIfNew(self.controls.warnings.lines, string.format(
				"You have allocated %d too many weapon set 1 passives",
				math.abs((maxWeaponSets + extraWeaponSets) - weaponSet1Used)
			))
		end
		if weaponSet2Used > (maxWeaponSets + extraWeaponSets) then
			warningsWeaponSet = true
			InsertIfNew(self.controls.warnings.lines, string.format(
				"You have allocated %d too many weapon set 2 passives",
				math.abs((maxWeaponSets + extraWeaponSets) - weaponSet2Used)
			))
		end

		if not warningsWeaponSet and weaponSet1Used ~= weaponSet2Used then
			-- The set with fewer allocated points is the one with points to
			-- spare, since a node allocated in both sets is only paid for once.
			InsertIfNew(self.controls.warnings.lines, string.format(
				"You have %d Weapon set %d passives available",
				math.abs(weaponSet2Used - weaponSet1Used),
				weaponSet1Used < weaponSet2Used and 1 or 2
			))
		end
]=], [=[
		local weaponSetLimit = maxWeaponSets + extraWeaponSets
		local mostUsed = math.max(weaponSet1Used, weaponSet2Used, weaponSet3Used)
		local setUsage = { weaponSet1Used, weaponSet2Used, weaponSet3Used }
		local weaponSetCount = ws3.weaponSetCount(self.spec)
		for set = 1, weaponSetCount do
			local spent = setUsage[set]
			if spent > weaponSetLimit then
				InsertIfNew(self.controls.warnings.lines, string.format("You have allocated %d too many weapon set %d passives", spent - weaponSetLimit, set))
			elseif mostUsed <= weaponSetLimit and spent < mostUsed then
				InsertIfNew(self.controls.warnings.lines, string.format("You have %d Weapon set %d passives available", mostUsed - spent, set))
			end
		end
		if next(self.spec.weaponSetDormant or { }) then
			InsertIfNew(self.controls.warnings.lines, "Some saved weapon-set passives are inactive and can be removed.")
		end
]=])
	patch(build, [=[self.spec.allocMode = (self.spec.allocMode + 1) % 3]=], [=[self.spec.allocMode = (self.spec.allocMode + 1) % (ws3.weaponSetCount(self.spec) + 1)]=])
end
