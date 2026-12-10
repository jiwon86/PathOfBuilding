-- pob_ai engine bridge commands: build.*
-- Creating, loading and saving builds, and the character-level facts (class, ascendancy, level).
local support = require("pob_ai.support")
local classes = require("pob_ai.classes")
local passives = require("pob_ai.passives")
local allocation = require("pob_ai.allocation")

local commands = { }

local function summary()
	local spec = build.spec
	local activeSet = build.itemsTab and build.itemsTab.activeItemSet
	local activeWeaponSet = activeSet and (activeSet.useSecondWeaponSet and 2 or 1) or nil
	return support.object({
		name = build.buildName,
		level = build.characterLevel,
		levelAutoMode = build.characterLevelAutoMode == true,
		className = spec.curClassName,
		ascendClassName = spec.curAscendClassName,
		secondaryAscendClassName = spec.curSecondaryAscendClassName or "None",
		treeVersion = spec.treeVersion,
		points = passives.points(spec),
		activeWeaponSet = activeWeaponSet,
		mainSocketGroup = build.mainSocketGroup,
		socketGroupCount = #build.skillsTab.socketGroupList,
	})
end

--- Switch the engine to a new build (empty when xmlText is nil) and make sure it really came up.
local function startBuild(name, xmlText)
	support.setBuildActive(false)
	local main = launch.main
	-- Build:Init resets its output revision to 1. PoB2 can otherwise reuse a
	-- previous build's Time-Lost jewel modifiers in its first sidebar calculation.
	wipeGlobalCache()
	-- PoB2's import tab reads the outgoing build's tree, skill and item sets as the next build starts
	-- (ImportTab:RefreshBuildPlannerSets) and fails on an empty list, then on every later build. A
	-- build PoB refused at a tree version it does not know leaves a tree tab without a spec; it is
	-- dropped, as Build:Init replaces it, so the next build starts as PoB's first one does.
	if build.treeTab and not build.treeTab.specList[1] then
		build.treeTab = nil
	end
	main:SetMode("BUILD", false, name, xmlText)
	local ok, err = pcall(support.runFrame)
	local ready = ok and main.mode == "BUILD" and not main.newMode and build.targetVersion ~= nil
		and build.calcsTab ~= nil and build.calcsTab.mainOutput ~= nil
	if ready then
		support.setBuildActive(true)
		if build.characterLevelAutoMode then
			-- Loading may have re-derived the level from the passive tree after the first calculation.
			support.rebuild()
		end
		return
	end

	local reason
	if not ok then
		reason = type(err) == "table" and err.message or tostring(err)
	elseif main.mode == "BUILD" and build.targetVersion == nil then
		-- PoB opens its conversion dialog for a build whose game version is not its own (Build:Init).
		local made = xmlText and xmlText:match('<Build%s[^>]-targetVersion="([^"]+)"') or legacyTargetVersion
		reason = "the build targets game version " .. made .. ", not this Path of Building's " .. liveTargetVersion
			.. ": an older build loads only after converting it in the Path of Building app, a newer one needs a newer Path of Building"
	else
		reason = "Path of Building rejected the build"
		-- PoB says why in a message, as for a passive tree version it does not know (TreeTab:Load).
		local popup = main.popups[1]
		local lines = { }
		for _, control in ipairs(popup and popup.controls or { }) do
			if type(control.label) == "string" and control.label ~= "" then
				lines[#lines + 1] = StripEscapes(control.label)
			end
		end
		if #lines > 0 then
			reason = reason .. (popup.title and " (" .. popup.title .. ")" or "") .. ": " .. table.concat(lines, " ")
		end
	end
	-- Leave the engine settled: drop the dialog it may have opened and let a queued switch to its
	-- build list run, so the next build.new or build.load_xml starts from a clean state.
	main.popups = { }
	if main.newMode then
		pcall(runCallback, "OnFrame")
	end
	launch.promptMsg = nil
	support.fail("build_load_failed", reason)
end

local function composeXml()
	require("pob_ai.party").linkExport()
	local xmlText = build:SaveDB("pob_ai")
	if not xmlText then
		support.checkEngineError()
		support.fail("internal", "Path of Building could not compose the build XML")
	end
	return xmlText
end

--- Start an empty build on the latest passive tree (Scion, level 1, no skills or items).
commands["build.new"] = function(params)
	startBuild(support.optional(params, "name", "string", "pob_ai build"))
	return summary()
end

--- Load a build from Path of Building XML.
commands["build.load_xml"] = function(params)
	local xmlText = support.required(params, "xml", "string")
	startBuild(support.optional(params, "name", "string", "pob_ai build"), xmlText)
	return summary()
end

--- The active build as Path of Building XML (the format of the files in PoB's Builds folder).
commands["build.save_xml"] = function()
	support.requireBuild()
	return support.object({ xml = composeXml() })
end

-- 선택한 주 스킬의 젬 단계·소환수·변형을 PoB의 저장 형식 그대로 빈 트리에 옮긴다.
commands["build.core_template"] = function(params)
	support.requireBuild()
	local tabs = build.skillsTab
	local group = tabs.socketGroupList[build.mainSocketGroup]
	local active = build.calcsTab.mainEnv.player.mainSkill.activeEffect
	if not group or not active.srcInstance then
		support.fail("invalid_argument", "the matrix needs a selected skill from a gem or a pinned item")
	end
	local slots, wanted, held = { }, { }, { }
	for _, slot in ipairs(support.list(params, "slots")) do slots[slot] = true end
	for _, name in ipairs(support.list(params, "supports")) do wanted[name] = true end
	local skills = { elem = "Skills" }
	tabs:Save(skills)
	local activeSet
	for _, set in ipairs(skills) do
		if tonumber(set.attrib.id) == tabs.activeSkillSetId then activeSet = set; break end
	end
	local selected = activeSet[build.mainSocketGroup]
	local node = { elem = "Skill", attrib = copyTable(selected.attrib) }
	for i, gem in ipairs(group.gemList) do
		local data = gem.gemData
		if gem == active.srcInstance or (gem.enabled ~= false and data and data.grantedEffect.support and wanted[data.name]) then
			node[#node + 1] = selected[i]
			held[gem] = true
			if data then wanted[data.name] = nil end
		end
	end
	if node.attrib.imbuedSupport and wanted[node.attrib.imbuedSupport] then
		wanted[node.attrib.imbuedSupport] = nil
	else
		node.attrib.imbuedSupport = nil
	end
	if not held[active.srcInstance] then support.fail("invalid_argument", "could not resolve the selected main gem") end
	node.attrib.groupCount, node.attrib.includeInFullDPS = nil, "true"
	local index = 0
	for _, skill in ipairs(group.displaySkillList or { }) do
		if held[skill.activeEffect.srcInstance] then
			index = index + 1
			if skill.activeEffect.srcInstance == active.srcInstance and skill.activeEffect.grantedEffect == active.grantedEffect then break end
		end
	end
	node.attrib.mainActiveSkill = tostring(math.max(1, index))
	node.attrib.mainActiveSkillCalcs = node.attrib.mainActiveSkill
	local keptSet = { elem = "SkillSet", attrib = { id = "1" }, node }
	-- 장비가 부여하는 스킬은 별도 그룹에 장착한 보조 젬을 사용할 수 있다.
	if next(wanted) then
		local linked = { }
		for _, gem in ipairs(group.displayGemList or { }) do
			linked[gem] = true
		end
		for groupIndex, other in ipairs(tabs.socketGroupList) do
			if other ~= group and not other.source then
				local stored = activeSet[groupIndex]
				local kept = { elem = "Skill", attrib = copyTable(stored.attrib) }
				for gemIndex, gem in ipairs(other.gemList) do
					local data = gem.gemData
					local name = data and data.name
					local sameItem = group.sourceItem and other.slot == group.slot
					if other.enabled ~= false and gem.enabled ~= false and data and data.grantedEffect.support and wanted[name] and (sameItem or linked[gem]) then
						kept[#kept + 1] = stored[gemIndex]
						wanted[name] = nil
					end
				end
				if #kept > 0 then
					kept.attrib.imbuedSupport = nil
					keptSet[#keptSet + 1] = kept
				end
			end
		end
	end
	if next(wanted) then support.fail("invalid_argument", "support is not linked to the main skill: " .. next(wanted)) end
	local xml = { elem = "PathOfBuilding", attrib = { },
		{ elem = "Build", attrib = { level = tostring(build.characterLevel), characterLevelAutoMode = "false", targetVersion = build.targetVersion, mainSocketGroup = "1" } },
		{ elem = "Tree", attrib = { activeSpec = "1" }, { elem = "Spec", attrib = { classId = "0", ascendClassId = "0", treeVersion = build.spec.treeVersion, nodes = "" } } },
		{ elem = "Skills", attrib = { activeSkillSet = "1" }, keptSet },
	}
	-- 장비가 부여하는 주 스킬은 그 장비가 실제로 고정된 경우에만 새 빌드에서 살아남는다.
	if group.source then
		if not group.sourceItem or not slots[group.slot] then
			support.fail("invalid_argument", "the source of the granted main skill must be a pinned equipment slot")
		end
		local items = { elem = "Items" }
		build.itemsTab:Save(items)
		local kept = { elem = "Items", attrib = { activeItemSet = "1" } }
		local set = { elem = "ItemSet", attrib = { id = "1" } }
		local id = build.itemsTab.slots[group.slot].selItemId
		for _, child in ipairs(items) do
			if child.elem == "Item" and tonumber(child.attrib.id) == id then kept[#kept + 1] = child end
		end
		set[1] = { elem = "Slot", attrib = { name = group.slot, itemId = tostring(id) } }
		kept[#kept + 1], xml[#xml + 1] = set, kept
	end
	local text, err = common.xml.ComposeXML(xml)
	if not text then support.fail("internal", tostring(err)) end
	return support.object({ xml = text })
end

--- The active build as a share code, as produced by PoB's "Generate" button on the Import/Export tab.
commands["build.export_code"] = function()
	support.requireBuild()
	local deflated, deflateError = Deflate(composeXml())
	if not deflated then
		support.fail("internal", "could not compress the build XML: " .. tostring(deflateError))
	end
	local code = common.base64.encode(deflated):gsub("+", "-"):gsub("/", "_")
	return support.object({ code = code })
end

--- Load a build from a share code.
commands["build.import_code"] = function(params)
	local code = support.required(params, "code", "string"):gsub("%s+", "")
	local decoded = common.base64.decode((code:gsub("-", "+"):gsub("_", "/")))
	if type(decoded) ~= "string" or #decoded == 0 then
		support.fail("invalid_argument", "the build code is not base64 data")
	end
	local xmlText, inflateError = Inflate(decoded)
	if not xmlText then
		support.fail("invalid_argument", "the build code could not be decompressed: " .. tostring(inflateError))
	end
	startBuild(support.optional(params, "name", "string", "pob_ai build"), xmlText)
	return summary()
end

--- Name, class, level and passive point usage of the active build.
commands["build.summary"] = function()
	support.requireBuild()
	return summary()
end

--- Assign the active build's display name without reloading or writing its XML.
commands["build.set_name"] = function(params)
	local current = support.requireBuild()
	local name = support.required(params, "name", "string")
	if not name:find("%S") or name:find("%c") then
		support.fail("invalid_argument", "build name must be nonempty and contain no control characters")
	end
	-- Like the native Save As dialog, the display name is separate from the file path.
	current.buildName = name
	return summary()
end

--- Classes and ascendancies available on the active build's passive tree.
commands["build.classes"] = function()
	return classes.list(support.requireBuild().spec)
end

--- Set class and ascendancy by name. With connect, take PoB's path to the new class start first.
commands["build.set_class"] = function(params)
	local spec = support.requireBuild().spec
	local className = support.required(params, "className", "string")
	local classId, ascendClassId = classes.resolve(spec, className, support.optional(params, "ascendClassName", "string"))
	local secondaryName = support.optional(params, "secondaryAscendClassName", "string")
	local secondaryId = secondaryName and classes.resolveSecondary(spec, secondaryName)
	local connect = support.optional(params, "connect", "boolean", false)
	local previousNodes = connect and allocation.capture(spec).nodeIds
	local mainGroup = connect and build.skillsTab.socketGroupList[build.mainSocketGroup]
	local mainEffect = mainGroup and build.calcsTab.mainEnv.player.mainSkill.activeEffect
	local selectedBefore = support.itemSelections()
	if classId ~= spec.curClassId then
		-- Build.lua's class dropdown offers ConnectToClass only for a nonempty, disconnected tree.
		-- It finds the path before allocating any nodes, so a failed search leaves the build intact.
		if connect and spec:CountAllocNodes() > 0 and not spec:IsClassConnected(classId) then
			if not spec:ConnectToClass(classId) then
				support.fail("invalid_tree", "could not connect the passive tree to the " .. className .. " start")
			end
		end
		spec:SelectClass(classId)
	end
	spec:SelectAscendClass(ascendClassId)
	if secondaryId then
		spec:SelectSecondaryAscendClass(secondaryId)
	end
	support.rebuild(mainGroup, mainEffect)
	local result = summary()
	-- PoB2 empties the active off hand when the new tree no longer grants its weapon keystone.
	result.displaced = support.displacedSlots(selectedBefore)
	if connect then
		local removed, added = allocation.difference(spec, previousNodes)
		result.connected = support.array(added)
		result.deallocated = support.array(removed)
		local currentEffect = build.calcsTab.mainEnv.player.mainSkill.activeEffect
		if mainEffect and mainEffect.grantedEffect ~= currentEffect.grantedEffect then
			result.mainSkillChanged = { before = mainEffect.grantedEffect.name, after = currentEffect.grantedEffect.name }
		end
	end
	return result
end

--- Set the character level (1-100). This switches PoB's level field from automatic to manual.
commands["build.set_level"] = function(params)
	support.requireBuild()
	local level = support.integer(support.required(params, "level", "number"), "level")
	if level < 1 or level > 100 then
		support.fail("invalid_argument", "level must be between 1 and 100")
	end
	build.characterLevel = level
	build.characterLevelAutoMode = false
	build.controls.characterLevel:SetText(level)
	build.controls.levelScalingButton.label = "Manual"
	build.configTab:BuildModList()
	support.rebuild()
	return summary()
end

--- Set active weapon set (1 or 2) used for PoE2 calculations and weapon-set passive evaluation.
commands["build.set_weapon_set"] = function(params)
	support.requireBuild()
	local ws = support.integer(support.required(params, "weaponSet", "number"), "weaponSet")
	if ws ~= 1 and ws ~= 2 then
		support.fail("invalid_argument", "weaponSet must be 1 or 2")
	end
	local activeSet = build.itemsTab and build.itemsTab.activeItemSet
	if not activeSet then
		support.fail("invalid_argument", "active item set is unavailable")
	end
	local selectedBefore = support.itemSelections()
	activeSet.useSecondWeaponSet = (ws == 2)
	build.modFlag = true
	support.rebuild()
	local result = summary()
	result.displaced = support.displacedSlots(selectedBefore)
	return result
end

return commands
