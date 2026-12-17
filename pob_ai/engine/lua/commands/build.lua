-- pob_ai engine bridge commands: build.*
-- Creating, loading and saving builds, and the character-level facts (class, ascendancy, level).
local support = require("pob_ai.support")
local classes = require("pob_ai.classes")
local passives = require("pob_ai.passives")
local allocation = require("pob_ai.allocation")
local weaponSet3 = support.isPoE2 and require("pob_ai.poe2_weapon_set3")

local commands = { }
local startedBuilds = 0

local function summary()
	local spec = build.spec
	local activeSet = build.itemsTab and build.itemsTab.activeItemSet
	local activeWeaponSet = activeSet and (weaponSet3 and weaponSet3.getActive(activeSet)
		or (activeSet.useSecondWeaponSet and 2 or 1)) or nil
	local weaponSetCount = weaponSet3 and weaponSet3.weaponSetCount(spec) or 2
	local env = build.calcsTab and build.calcsTab.mainEnv
	local calculationWeaponSet = weaponSet3 and (env and env.weaponSet or activeWeaponSet) or activeWeaponSet
	-- 미할당 클러스터·타임리스·반경 주얼 및 노드 치환 여부까지 네이티브 상태에서 정확히 판별한다.
	local hasDynamicNodes = (spec.subGraphs ~= nil and next(spec.subGraphs) ~= nil)
		or (spec.hashOverrides ~= nil and next(spec.hashOverrides) ~= nil)
	if not hasDynamicNodes and build.itemsTab and build.itemsTab.slots then
		for _, slot in pairs(build.itemsTab.slots) do
			if slot.nodeId and spec.allocNodes and spec.allocNodes[slot.nodeId] and (slot.selItemId or 0) ~= 0 then
				local item = build.itemsTab.items[slot.selItemId]
				if item and (item.clusterJewel or item.jewelRadiusIndex or item.type == "Timeless Jewel"
					or (item.baseName and (item.baseName:find("Cluster Jewel", 1, true)
						or item.baseName:find("Timeless Jewel", 1, true)
						or item.baseName:find("Time-Lost", 1, true)))) then
					hasDynamicNodes = true
					break
				end
			end
		end
	end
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
		calculationWeaponSet = calculationWeaponSet,
		weaponSetCount = weaponSetCount,
		mainSocketGroup = build.mainSocketGroup,
		socketGroupCount = #build.skillsTab.socketGroupList,
		hasDynamicNodes = hasDynamicNodes,
	})
end

--- Switch the engine to a new build (empty when xmlText is nil) and make sure it really came up.
local function startBuild(name, xmlText)
	local collectAfter = startedBuilds > 0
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
		startedBuilds = startedBuilds + 1
		support.setBuildActive(true)
		if build.characterLevelAutoMode then
			-- Loading may have re-derived the level from the passive tree after the first calculation.
			support.rebuild()
		end
		if collectAfter then
			-- 워커 재사용(Warm Handoff·빌드 전환) 시 이전 빌드 잔여 테이블을 즉시 회수해 LuaJIT 힙이 2배로 팽창하는 OOM을 방지한다.
			collectgarbage("collect")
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
	if collectAfter then
		collectgarbage("collect")
	end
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

---------------------------------------------------------------------------------------------------
-- Presets: PoB's loadouts and the tree specs, skill sets, item sets and config sets they combine
---------------------------------------------------------------------------------------------------

--- Build:SyncLoadouts refreshes the loadout dropdown and selects the entry of the active sets with
--- DropDownControl:SetSel. That also runs the callback of a user's pick, which applies the loadout of
--- the selected name (Build:GetLoadoutByName) and so replaces an active set whose title only contains
--- the loadout's. The bridge applies sets itself; while it syncs, the dropdown only shows the entry.
local function withoutLoadoutPick(fn)
	local dropdown = build.controls.buildLoadouts
	local pick = dropdown.selFunc
	dropdown.selFunc = nil
	local ok, err = pcall(fn)
	dropdown.selFunc = pick
	if not ok then
		error(err, 0)
	end
end

-- 구버전(아카이브) 트리 스펙의 제목과 일치하는 단일/동명 세트 ID를 찾는다.
local function findSetByTitle(orderList, sets, title)
	if #orderList == 1 then
		return orderList[1]
	end
	for _, id in ipairs(orderList) do
		if (sets[id].title or "Default") == title then
			return id
		end
	end
	return nil
end

--- The loadouts Build:SyncLoadouts puts in the dropdown, between its "Loadouts:" heading and the
--- separator before its own entries (those begin with "^7^7", which no title can match), each with
--- the sets Build:GetLoadoutByName selects for it.
local function loadouts()
	local list = support.array()
	local matchedSpecs = { }
	local entries = build.controls.buildLoadouts.list
	if entries[1] == "^7^7Loadouts:" then
		for index = 2, #entries do
			local raw = entries[index]
			if raw == "^7^7-----" then
				break
			end
			local sets = build:GetLoadoutByName(raw)
			if not (sets and sets.specId and sets.skillSetId and sets.itemSetId and sets.configSetId) then
				support.fail("internal", "Path of Building lists the loadout '" .. StripEscapes(raw) .. "' but does not resolve all four of its sets")
			end
			matchedSpecs[sets.specId] = true
			list[#list + 1] = support.object({
				name = StripEscapes(raw),
				rawName = raw,
				specId = sets.specId,
				skillSetId = sets.skillSetId,
				itemSetId = sets.itemSetId,
				configSetId = sets.configSetId,
			})
		end
	end
	-- 원본 Build:SyncLoadouts는 구버전 트리(예: 1_0 엔진의 0_5 스펙) 제목 앞에 "[0.5] "를 붙여
	-- 스킬·장비·설정 세트와 이름 매칭이 깨지는 문제가 있어, 원본 제목 기준 일치 로드아웃을 보완한다.
	local skillsTab, itemsTab, configTab = build.skillsTab, build.itemsTab, build.configTab
	for specId, spec in ipairs(build.treeTab.specList) do
		if not matchedSpecs[specId] and spec.treeVersion ~= latestTreeVersion then
			local raw = spec.title or "Default"
			if not raw:match("%{([%w,]+)%}") then
				local skillSetId = findSetByTitle(skillsTab.skillSetOrderList, skillsTab.skillSets, raw)
				local itemSetId = findSetByTitle(itemsTab.itemSetOrderList, itemsTab.itemSets, raw)
				local configSetId = findSetByTitle(configTab.configSetOrderList, configTab.configSets, raw)
				if skillSetId and itemSetId and configSetId then
					list[#list + 1] = support.object({
						name = StripEscapes(raw),
						rawName = raw,
						specId = specId,
						skillSetId = skillSetId,
						itemSetId = itemSetId,
						configSetId = configSetId,
					})
				end
			end
		end
	end
	return list
end

local function activeSets()
	return {
		specId = build.treeTab.activeSpec,
		skillSetId = build.skillsTab.activeSkillSetId,
		itemSetId = build.itemsTab.activeItemSetId,
		configSetId = build.configTab.activeConfigSetId,
	}
end

local function setTitle(title)
	return StripEscapes(title or "Default")
end

--- Skill, item and config sets are kept by id and listed in their tab's order.
local function orderedSets(orderList, sets, activeId, describe)
	local list = support.array()
	for _, id in ipairs(orderList) do
		local set = sets[id]
		local entry = support.object({ id = id, title = setTitle(set.title), active = id == activeId })
		if describe then
			describe(entry, set)
		end
		list[#list + 1] = entry
	end
	return list
end

--- Every loadout, tree spec, skill set, item set and config set of the build. The active loadout is
--- the one whose four sets are all active; PoB's dropdown also selects one whose titles only match.
local function presets()
	withoutLoadoutPick(function()
		build:SyncLoadouts()
	end)
	local active = activeSets()
	local list = loadouts()
	local activeLoadout
	for _, loadout in ipairs(list) do
		if loadout.specId == active.specId and loadout.skillSetId == active.skillSetId
			and loadout.itemSetId == active.itemSetId and loadout.configSetId == active.configSetId then
			activeLoadout = loadout
			break
		end
	end
	local specs = support.array()
	for id, spec in ipairs(build.treeTab.specList) do
		local used, ascendancyUsed = spec:CountAllocNodes()
		specs[#specs + 1] = support.object({
			id = id,
			title = setTitle(spec.title),
			active = id == active.specId,
			className = spec.curClassName,
			ascendClassName = spec.curAscendClassName,
			treeVersion = spec.treeVersion,
			nodeCount = used,
			ascendancyNodeCount = ascendancyUsed,
		})
	end
	local skillsTab, itemsTab, configTab = build.skillsTab, build.itemsTab, build.configTab
	return support.object({
		activeLoadout = activeLoadout and activeLoadout.name or support.null,
		activeLoadoutRaw = activeLoadout and activeLoadout.rawName or support.null,
		loadouts = list,
		treeSpecs = specs,
		activeTreeSpecId = active.specId,
		skillSets = orderedSets(skillsTab.skillSetOrderList, skillsTab.skillSets, active.skillSetId, function(entry, set)
			entry.groupCount = #set.socketGroupList
		end),
		activeSkillSetId = active.skillSetId,
		itemSets = orderedSets(itemsTab.itemSetOrderList, itemsTab.itemSets, active.itemSetId),
		activeItemSetId = active.itemSetId,
		configSets = orderedSets(configTab.configSetOrderList, configTab.configSets, active.configSetId),
		activeConfigSetId = active.configSetId,
	})
end

--- The loadout a request names, by its dropdown entry or by that entry without colour codes.
local function namedLoadout(name)
	local list = loadouts()
	local matches = { }
	for _, loadout in ipairs(list) do
		if loadout.rawName == name then
			return loadout
		end
		if loadout.name == name then
			matches[#matches + 1] = loadout
		end
	end
	for _, loadout in ipairs(matches) do
		if loadout.rawName ~= matches[1].rawName then
			support.fail("invalid_argument", "several loadouts show the name '" .. name .. "'; pass the rawName of one")
		end
	end
	if matches[1] then
		return matches[1]
	end
	local names = { }
	for _, loadout in ipairs(list) do
		names[#names + 1] = "'" .. loadout.name .. "'"
	end
	support.fail("invalid_argument", "the build has no loadout '" .. name .. "'; it has "
		.. (names[1] and table.concat(names, ", ") or "none"))
end

--- A set id of the request, which has to name a set of the build.
local function requestedSetId(params, name, kind, exists)
	local value = support.optional(params, name, "number")
	if value == nil then
		return nil
	end
	local id = support.integer(value, name)
	if not exists(id) then
		support.fail("invalid_argument", name .. " " .. id .. " is not a " .. kind .. " of this build")
	end
	return id
end

--- What the sets hold in every item slot: the item set's selections and the tree spec's jewels.
local function storedSelections(sets)
	local selections = { }
	local itemSet = build.itemsTab.itemSets[sets.itemSetId]
	local spec = build.treeTab.specList[sets.specId]
	for name, slot in pairs(build.itemsTab.slots) do
		if slot.nodeId then
			selections[name] = spec.jewels[slot.nodeId] or 0
		else
			selections[name] = itemSet[name] and itemSet[name].selItemId or 0
		end
	end
	return selections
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

local function requiresWeaponSet3(group)
	if not weaponSet3 or not group then return false end
	local source = group.slot and build.itemsTab.slots[group.slot]
	return (source and source.weaponSet == 3) or (group.set3 and group.set1 == false and group.set2 == false)
end

-- 선택한 주 스킬의 젬 단계·소환수·변형을 PoB의 저장 형식 그대로 빈 트리에 옮긴다.
commands["build.core_template"] = function(params)
	support.requireBuild()
	local tabs = build.skillsTab
	local group = tabs.socketGroupList[build.mainSocketGroup]
	local env = build.calcsTab.mainEnv
	local active = env.player.mainSkill.activeEffect
	if not group or not active.srcInstance then
		support.fail("invalid_argument", "the matrix needs a selected skill from a gem or a pinned item")
	end
	if (weaponSet3 and env.weaponSet == 3) or requiresWeaponSet3(group) then
		support.fail("invalid_argument", "a weapon set 3 skill requires Manifold Master and cannot be copied to an empty passive tree")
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
					if requiresWeaponSet3(other) then
						support.fail("invalid_argument", "a weapon set 3 support group cannot be copied to an empty passive tree")
					end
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

-- PoE 2 인게임 Build Planner(.build JSON) 내보내기 (업스트림 BuildExportPoE2 연동)
commands["build.export_poe2_build"] = function(params)
	if not support.isPoE2 then
		support.fail("invalid_argument", "PoE 2 Build Planner (.build) export is only available for PoE 2")
	end
	local current = support.requireBuild()
	local BuildExportPoE2 = require("Modules.BuildExportPoE2")
	local buildName = support.optional(params, "name", "string") or current.buildName
	local metadata = {
		name = buildName,
		author = support.optional(params, "author", "string"),
		description = support.optional(params, "description", "string"),
		useGeneratedItemText = support.optional(params, "useGeneratedItemText", "boolean", true),
	}
	local selection = {
		specIndex = current.treeTab and current.treeTab.activeSpec or 1,
		skillSetId = current.skillsTab and current.skillsTab.activeSkillSetId or 1,
		itemSetId = current.itemsTab and current.itemsTab.activeItemSetId or 1,
	}
	local lang = support.optional(params, "lang", "string") or "en"
	if lang ~= "ko" and lang ~= "ja" then
		lang = "en"
	end
	local attrLabels = {
		ko = { Strength = "힘", Dexterity = "민첩", Intelligence = "지능" },
		ja = { Strength = "筋力", Dexterity = "器用さ", Intelligence = "知性" },
	}
	local function formatAttributeHint(dn)
		if lang == "ko" then
			return "권장 능력치: " .. (attrLabels.ko[dn] or dn)
		elseif lang == "ja" then
			return "推奨ステータス: " .. (attrLabels.ja[dn] or dn)
		end
		return "Recommended attribute: " .. dn
	end
	local function formatWeaponSet3Warning()
		if lang == "ko" then
			return "무기 세트 III 패시브가 포함되어 있습니다. PoE 2 인게임 빌드 플래너 버전에 따라 표시가 다를 수 있습니다."
		elseif lang == "ja" then
			return "武器セット III のパッシブが含まれています。PoE 2 ゲーム内ビルドプランナーの仕様により表示が異なる場合があります。"
		end
		return "The in-game planner may not display passives assigned to weapon set III."
	end
	-- 같은 stringId를 가진 노드가 있으므로 직렬화 전에 숫자 ID별 메모를 보강한다.
	-- 편집 중인 빌드나 작성자의 원본 메모는 바꾸지 않는다.
	local spec = BuildExportPoE2.ResolveSelection(current, selection)
	local notes = setmetatable({ }, { __index = spec.nodeNotes or { } })
	for id, node in pairs(spec.allocNodes) do
		if node.isAttribute and node.dn and node.dn ~= "" then
			local hint = formatAttributeHint(node.dn)
			local original = notes[id] or ""
			if original:sub(-#hint) ~= hint then
				notes[id] = original ~= "" and (original .. "\n" .. hint) or hint
			end
		end
	end
	local exportSpec = setmetatable({ nodeNotes = notes }, { __index = spec })
	local source = {
		treeTab = { specList = { [selection.specIndex] = exportSpec } },
		skillsTab = current.skillsTab, itemsTab = current.itemsTab, buildName = current.buildName,
	}
	local root = BuildExportPoE2.BuildTable(source, metadata, selection)
	local warnings = support.array()
	for _, passive in ipairs(root.passives) do
		if passive.weapon_set == 3 then
			warnings[1] = support.object({
				code = "weapon_set_3_experimental",
				message = formatWeaponSet3Warning(),
			})
			break
		end
	end
	local jsonText, err = require("dkjson").encode(root, { indent = true, level = 0 })
	if not jsonText then
		support.fail("internal", tostring(err or "failed to export .build JSON"))
	end
	local fullPath = BuildExportPoE2.BuildPath(buildName, current.spec and current.spec.treeVersion, "")
	local filename = fullPath:match("([^/\\]+)$") or "pob_build.build"
	return support.object({
		json = jsonText, filename = filename, nodeCount = #root.passives,
		warnings = warnings, buildName = root.name, treeVersion = spec.treeVersion,
	})
end

-- GGG Build Planner 마크업(<rgb(...)>{...}, <b>{...})에서 평문 첫 줄을 추출한다.
local function firstPlainTextLine(raw)
	if type(raw) ~= "string" or raw == "" then
		return nil
	end
	local stripped = raw:gsub("<[^>]+>%s*{", ""):gsub("[{}]", "")
	for line in stripped:gmatch("[^\r\n]+") do
		local trimmed = line:match("^%s*(.-)%s*$")
		if trimmed and trimmed ~= "" then
			return trimmed
		end
	end
	return nil
end

-- Gem additional_text("Level 20, 20% Quality" 등)에서 레벨과 퀄리티를 추출한다.
local function parseGemLevelQuality(text, defaultLevel)
	local level = defaultLevel
	local quality = 0
	if type(text) == "string" and text ~= "" then
		local lv = tonumber(text:match("[Ll]evel%s+(%d+)"))
		if lv and lv >= 1 and lv <= 40 then
			level = lv
		end
		local q = tonumber(text:match("(%d+)%%%s*[Qq]uality"))
		if q and q >= 0 and q <= 30 then
			quality = q
		end
	end
	return level, quality
end

-- PoE 2 인게임 Build Planner(.build JSON)를 헤드리스 PoB2 빌드로 복원한다.
commands["build.import_poe2_build"] = function(params)
	if not support.isPoE2 then
		support.fail("invalid_argument", "PoE 2 Build Planner (.build) import is only available for PoE 2")
	end
	local b = support.required(params, "build", "table")
	local buildName = support.optional(params, "name", "string")
		or (type(b.name) == "string" and b.name ~= "" and b.name)
		or "Imported Build"

	startBuild(buildName, nil)

	local gemsMod = require("pob_ai.gems")
	local itemspec = require("pob_ai.itemspec")
	local spec = build.spec
	local tree = spec.tree

	-- 1) 전직·직업 결정 (ascendancy internalId/id/name 우선, 미지정 시 패시브 노드 전직·시작노드 추론)
	local classId = tree.classNameMap and tree.classNameMap["Sorceress"] or 1
	local ascendClassId = 0
	local matchedAsc = false
	local function resolveAscByText(wantRaw)
		if type(wantRaw) ~= "string" or wantRaw == "" then
			return false
		end
		local want = wantRaw:lower()
		for cid, cls in pairs(tree.classes or { }) do
			if type(cls) == "table" then
				if cls.name and cls.name:lower() == want then
					classId = cid
					ascendClassId = 0
					return true
				end
				for aid, asc in pairs(cls.classes or { }) do
					if aid ~= 0 and (
						(asc.internalId and asc.internalId:lower() == want)
						or (asc.id and asc.id:lower() == want)
						or (asc.name and asc.name:lower() == want)
					) then
						classId = cid
						ascendClassId = aid
						return true
					end
				end
			end
		end
		return false
	end

	matchedAsc = resolveAscByText(b.ascendancy)
	if not matchedAsc and type(b.passives) == "table" then
		-- ascendancy 필드가 없으면 패시브 목록에 포함된 전직명이나 단일 직업 시작 노드로 추정한다.
		local preIndex = { }
		for nid, node in pairs(spec.nodes or { }) do
			if type(nid) == "number" and nid < 65536 and type(node) == "table" and node.stringId then
				local key = tostring(node.stringId):lower()
				local list = preIndex[key]
				if not list then
					list = { }
					preIndex[key] = list
				end
				list[#list + 1] = node
			end
		end
		for _, entry in ipairs(b.passives) do
			local rawKey = type(entry) == "string" and entry or (type(entry) == "table" and entry.id or nil)
			if type(rawKey) == "string" and rawKey ~= "" then
				for _, node in ipairs(preIndex[rawKey:lower()] or { }) do
					if type(node.ascendancyName) == "string" and node.ascendancyName ~= "" then
						if resolveAscByText(node.ascendancyName) then
							matchedAsc = true
							break
						end
					elseif node.type == "ClassStart" and node.name then
						if resolveAscByText(node.name) then
							matchedAsc = true
							break
						end
					end
				end
			end
			if matchedAsc then break end
		end
	end

	-- 2) 먼저 직업·전직을 적용해 시작 노드와 직업별 분기 노드(switchable)를 활성화한 뒤 연결성 기반으로 stringId를 해석한다.
	spec:ImportFromNodeList(nil, classId, ascendClassId, 0, { }, { }, { }, { })

	local stringIdCandidates = { }
	for nid, node in pairs(spec.nodes or { }) do
		if type(nid) == "number" and nid < 65536 and type(node) == "table" and node.stringId then
			local key = tostring(node.stringId):lower()
			local list = stringIdCandidates[key]
			if not list then
				list = { }
				stringIdCandidates[key] = list
			end
			list[#list + 1] = nid
		end
	end

	local selectedNodes = { }
	for nid in pairs(spec.allocNodes or { }) do
		selectedNodes[nid] = true
	end
	local weaponSets = { }
	local nodeNotes = { }
	local pendingAmbiguous = { }
	local wantKeySet = { }
	local skippedPassives = 0

	local function assignNode(nid, wsMode, noteText)
		selectedNodes[nid] = true
		if wsMode and (wsMode == 1 or wsMode == 2 or wsMode == 3) then
			weaponSets[nid] = wsMode
		end
		if noteText then
			nodeNotes[nid] = noteText
		end
	end

	if type(b.passives) == "table" then
		for _, entry in ipairs(b.passives) do
			local rawKey, wsMode, noteText
			if type(entry) == "string" then
				rawKey = entry
			elseif type(entry) == "table" then
				rawKey = entry.id
				wsMode = tonumber(entry.weapon_set)
				if type(entry.additional_text) == "string" and entry.additional_text ~= "" then
					noteText = entry.additional_text
				end
			end

			if type(rawKey) == "number" and spec.nodes[rawKey] then
				if not passives.isStart(spec.nodes[rawKey]) then
					assignNode(rawKey, wsMode, noteText)
				end
			elseif type(rawKey) == "string" and rawKey ~= "" then
				local lkey = rawKey:lower()
				local cands = stringIdCandidates[lkey]
				if not cands then
					local numId = tonumber(rawKey)
					if numId and spec.nodes[numId] then
						if not passives.isStart(spec.nodes[numId]) then
							assignNode(numId, wsMode, noteText)
						end
					else
						skippedPassives = skippedPassives + 1
					end
				elseif #cands == 1 then
					local nid = cands[1]
					if not passives.isStart(spec.nodes[nid]) then
						assignNode(nid, wsMode, noteText)
					end
				else
					-- 동일 stringId를 공유하는 스몰/주얼 노드는 연결성 BFS로 정확한 위치를 찾는다.
					local allStart = true
					for _, cid in ipairs(cands) do
						if not passives.isStart(spec.nodes[cid]) then
							allStart = false
							break
						end
					end
					if not allStart then
						wantKeySet[lkey] = (wantKeySet[lkey] or 0) + 1
						pendingAmbiguous[#pendingAmbiguous + 1] = {
							key = lkey,
							cands = cands,
							wsMode = wsMode,
							noteText = noteText,
						}
					end
				end
			else
				skippedPassives = skippedPassives + 1
			end
		end
	end

	-- 시작 노드와 고유 노드의 프론티어로부터 연결된 중복 stringId 노드(예: 'Spell Damage', 'Attribute')를 단계적으로 해결한다.
	local function isConnectedToSelected(nid)
		local node = spec.nodes[nid]
		if not node or not node.linked then
			return false
		end
		for _, neighbor in ipairs(node.linked) do
			if selectedNodes[neighbor.id] then
				return true
			end
		end
		return false
	end

	local function hasFutureNeighbor(nid)
		local node = spec.nodes[nid]
		if not node or not node.linked then
			return false
		end
		for _, neighbor in ipairs(node.linked) do
			if not selectedNodes[neighbor.id] and neighbor.stringId then
				local nk = tostring(neighbor.stringId):lower()
				if (wantKeySet[nk] or 0) > 0 then
					return true
				end
			end
		end
		return false
	end

	while #pendingAmbiguous > 0 do
		local progressed = false
		local nextPending = { }
		for _, item in ipairs(pendingAmbiguous) do
			local connectedCands = { }
			for _, cid in ipairs(item.cands) do
				local node = spec.nodes[cid]
				if node and not selectedNodes[cid] and not passives.isStart(node) and isConnectedToSelected(cid) then
					connectedCands[#connectedCands + 1] = cid
				end
			end
			local chosen
			if #connectedCands == 1 then
				chosen = connectedCands[1]
			elseif #connectedCands > 1 then
				-- 복수의 후보가 프론티어와 닿아 있을 때는 아직 미할당된 다음 요청 노드로 이어지는 후보를 우선한다.
				for _, cid in ipairs(connectedCands) do
					if hasFutureNeighbor(cid) then
						chosen = cid
						break
					end
				end
				chosen = chosen or connectedCands[1]
			end
			if chosen then
				assignNode(chosen, item.wsMode, item.noteText)
				wantKeySet[item.key] = math.max(0, (wantKeySet[item.key] or 1) - 1)
				progressed = true
			else
				nextPending[#nextPending + 1] = item
			end
		end
		pendingAmbiguous = nextPending
		if not progressed then
			break
		end
	end
	skippedPassives = skippedPassives + #pendingAmbiguous

	local rawNodeIds = { }
	for nid in pairs(selectedNodes) do
		local node = spec.nodes[nid]
		if node and not passives.isStart(node) then
			rawNodeIds[#rawNodeIds + 1] = nid
		end
	end

	spec:ImportFromNodeList(nil, classId, ascendClassId, 0, rawNodeIds, weaponSets, { }, { })
	spec.nodeNotes = spec.nodeNotes or { }
	for nid, noteText in pairs(nodeNotes) do
		if spec.allocNodes[nid] then
			spec.nodeNotes[nid] = noteText
		end
	end
	spec:AddUndoState()

	local allocatedPassives = 0
	for _, node in pairs(spec.allocNodes or { }) do
		if not passives.isStart(node) then
			allocatedPassives = allocatedPassives + 1
		end
	end

	-- 할당된 패시브 수와 기본 엔드게임 기준을 반영해 캐릭터 레벨을 설정한다.
	local targetLevel = math.min(100, math.max(90, allocatedPassives))
	build.characterLevel = targetLevel
	build.characterLevelAutoMode = false
	if build.controls and build.controls.characterLevel then
		build.controls.characterLevel:SetText(targetLevel)
	end
	if build.controls and build.controls.levelScalingButton then
		build.controls.levelScalingButton.label = "Manual"
	end
	build.configTab:BuildModList()

	-- 3) 스킬 및 보조 젬 구성 (gameId / 표시 이름 양쪽 매칭 지원)
	local gemByGameId = { }
	local gemByLowerName = { }
	for _, gd in pairs(data.gems or { }) do
		if type(gd) == "table" and gd.name then
			gemByLowerName[gd.name:lower()] = gd.name
			if type(gd.gameId) == "string" and gd.gameId ~= "" then
				gemByGameId[gd.gameId:lower()] = gd.name
			end
		end
	end

	local function resolveGemEntry(rawGem, defaultLevel)
		local rawId, rawName, extraText
		if type(rawGem) == "string" then
			rawId = rawGem
		elseif type(rawGem) == "table" then
			rawId = type(rawGem.id) == "string" and rawGem.id or nil
			rawName = type(rawGem.name) == "string" and rawGem.name or nil
			extraText = type(rawGem.additional_text) == "string" and rawGem.additional_text or nil
		else
			return nil
		end
		local resolvedName = (rawId and (gemByGameId[rawId:lower()] or gemByLowerName[rawId:lower()]))
			or (rawName and (gemByLowerName[rawName:lower()] or gemByGameId[rawName:lower()]))
			or rawName
			or rawId
		if not resolvedName or resolvedName == "" then
			return nil
		end
		local lv, qual = parseGemLevelQuality(extraText, defaultLevel)
		return { name = resolvedName, level = lv, quality = qual, enabled = true }
	end

	local socketGroups = { }
	local importedSkills = 0
	local skippedSkills = 0
	if type(b.skills) == "table" then
		for _, rawSkill in ipairs(b.skills) do
			local activeSpec = resolveGemEntry(rawSkill, 20)
			if not activeSpec then
				skippedSkills = skippedSkills + 1
			else
				local groupGems = { activeSpec }
				local supList = type(rawSkill) == "table" and (rawSkill.support_skills or rawSkill.support_gems) or nil
				if type(supList) == "table" then
					for _, rawSup in ipairs(supList) do
						local supSpec = resolveGemEntry(rawSup, 1)
						if supSpec then
							groupGems[#groupGems + 1] = supSpec
						end
					end
				end
				local okGroup, groupOrErr = pcall(gemsMod.group, { gems = groupGems, enabled = true }, #socketGroups + 1)
				if okGroup and groupOrErr then
					socketGroups[#socketGroups + 1] = groupOrErr
					importedSkills = importedSkills + 1
				else
					-- 일부 미지원 보조 젬으로 실패한 경우 액티브 젬 단독 그룹으로 폴백 시도한다.
					local okSolo, soloGroup = pcall(gemsMod.group, { gems = { activeSpec }, enabled = true }, #socketGroups + 1)
					if okSolo and soloGroup then
						socketGroups[#socketGroups + 1] = soloGroup
						importedSkills = importedSkills + 1
					else
						skippedSkills = skippedSkills + 1
					end
				end
			end
		end
	end

	if #socketGroups > 0 then
		local skillsTab = build.skillsTab
		wipeTable(skillsTab.socketGroupList)
		for index, sg in ipairs(socketGroups) do
			skillsTab.socketGroupList[index] = sg
		end
		skillsTab:SetDisplayGroup(socketGroups[1])
		build.mainSocketGroup = 1
	end

	-- 4) 장비 슬롯 매핑 (고유 아이템 자동 장착 + 인게임 슬롯 메모 보존)
	local slotByKey = { }
	local slotByInvId = { }
	for pobSlotName, mapping in pairs(data.buildFileInventorySlotMap or { }) do
		local invKey = tostring(mapping.id or ""):lower()
		local sx = tonumber(mapping.slot_x) or 0
		slotByKey[invKey .. ":" .. tostring(sx)] = pobSlotName
		if not slotByInvId[invKey] then
			slotByInvId[invKey] = pobSlotName
		end
	end
	-- PoE 2 1.0 어쌔신 프로스페로의 동전 슬롯(InventorySlots.lua 미수록 대비 폴백)
	for idx = 1, 2 do
		local pobSlotName = "Prospero's Coin " .. tostring(idx)
		if build.itemsTab and build.itemsTab.slots and build.itemsTab.slots[pobSlotName] then
			local invKey = "assassincoin" .. tostring(idx)
			slotByKey[invKey .. ":0"] = slotByKey[invKey .. ":0"] or pobSlotName
			slotByInvId[invKey] = slotByInvId[invKey] or pobSlotName
			slotByInvId[pobSlotName:lower()] = slotByInvId[pobSlotName:lower()] or pobSlotName
		end
	end

	local uniqueTitles = { }
	for _, item in pairs(launch.main.uniqueDB and launch.main.uniqueDB.list or { }) do
		if item.title then
			uniqueTitles[item.title:lower()] = item.title
		end
	end

	local equippedUniques = 0
	local rareSlotNotes = 0
	local itemsTab = build.itemsTab
	local activeSet = itemsTab and itemsTab.activeItemSet
	if type(b.inventory_slots) == "table" and itemsTab then
		for _, slotSpec in ipairs(b.inventory_slots) do
			if type(slotSpec) == "table" then
				local invId = type(slotSpec.inventory_id) == "string" and slotSpec.inventory_id or slotSpec.slot
				local slotX = tonumber(slotSpec.slot_x) or 0
				local pobSlotName = invId and (
					slotByKey[invId:lower() .. ":" .. tostring(slotX)]
					or slotByInvId[invId:lower()]
					or (itemsTab.slots[invId] and invId)
				)
				local slotControl = pobSlotName and itemsTab.slots[pobSlotName]
				local extraText = type(slotSpec.additional_text) == "string" and slotSpec.additional_text or nil
				if slotControl then
					if extraText and extraText ~= "" and activeSet and activeSet[pobSlotName] then
						activeSet[pobSlotName].note = extraText
					end
					local candidateName = (type(slotSpec.unique_name) == "string" and slotSpec.unique_name ~= "" and slotSpec.unique_name)
						or firstPlainTextLine(extraText)
					local matchedTitle = candidateName and uniqueTitles[candidateName:lower()] or nil
					local equipped = false
					if matchedTitle then
						local okItem, item = pcall(itemspec.createForEquip, { unique = matchedTitle })
						if not okItem or not item then
							okItem, item = pcall(itemspec.create, { unique = matchedTitle })
						end
						if okItem and item and itemsTab:IsItemValidForSlot(item, pobSlotName) then
							itemsTab:AddItem(item, true)
							slotControl:SetSelItemId(item.id)
							itemsTab:PopulateSlots()
							if slotControl.selItemId == item.id then
								equipped = true
								equippedUniques = equippedUniques + 1
							else
								itemsTab:DeleteItem(item, true)
								itemsTab:PopulateSlots()
							end
						end
					end
					if not equipped and extraText and extraText ~= "" then
						rareSlotNotes = rareSlotNotes + 1
					end
				end
			end
		end
	end

	-- 5) 빌드 설명 · 출처 링크 · 장비 메모를 PoB 노트 탭에 기록한다.
	local noteLines = { }
	if type(b.author) == "string" and b.author ~= "" then
		noteLines[#noteLines + 1] = "Author: " .. b.author
	end
	if type(b.link) == "string" and b.link ~= "" then
		noteLines[#noteLines + 1] = "Source: " .. b.link
	end
	if type(b.description) == "string" and b.description ~= "" then
		noteLines[#noteLines + 1] = b.description
	end
	if rareSlotNotes > 0 then
		noteLines[#noteLines + 1] = string.format(
			"[.build Import Notice] %d non-unique slot note(s) preserved in item slot notes; in-game .build files do not carry structured rare item mods.",
			rareSlotNotes
		)
	end
	if #noteLines > 0 and build.notesTab and build.notesTab.controls and build.notesTab.controls.edit then
		build.notesTab.controls.edit:SetText(table.concat(noteLines, "\n\n"))
	end

	build.modFlag = true
	support.rebuild()
	return support.object({
		summary = summary(),
		importReport = {
			allocatedPassives = allocatedPassives,
			skippedPassives = skippedPassives,
			importedSkills = importedSkills,
			skippedSkills = skippedSkills,
			equippedUniques = equippedUniques,
			rareSlotNotes = rareSlotNotes,
		},
	})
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

--- 장비의 활성 무기 세트를 선택한다. 계산 세트는 주 스킬의 마스크에서 결정한다.
commands["build.set_weapon_set"] = function(params)
	support.requireBuild()
	local ws = support.integer(support.required(params, "weaponSet", "number"), "weaponSet")
	local maximum = weaponSet3 and weaponSet3.weaponSetCount(build.spec) or 2
	if ws < 1 or ws > maximum then
		if ws == 3 and weaponSet3 then
			support.fail("invalid_argument", "weapon set 3 is locked; allocate Manifold Master first")
		end
		support.fail("invalid_argument", "weaponSet must be between 1 and " .. maximum)
	end
	local activeSet = build.itemsTab and build.itemsTab.activeItemSet
	if not activeSet then
		support.fail("invalid_argument", "active item set is unavailable")
	end
	local selectedBefore = support.itemSelections()
	if weaponSet3 then weaponSet3.setActive(activeSet, ws) else activeSet.useSecondWeaponSet = (ws == 2) end
	build.modFlag = true
	support.rebuild()
	local result = summary()
	result.displaced = support.displacedSlots(selectedBefore)
	return result
end

--- The build's loadouts and the tree specs, skill sets, item sets and config sets they combine.
commands["build.presets"] = function()
	support.requireBuild()
	return presets()
end

--- Switch to a loadout, to single sets, or to a loadout with some of its sets replaced by id. The sets
--- are applied as Build:SetActiveLoadout applies a loadout's (TreeTab:SetActiveSpec,
--- ItemsTab:SetActiveItemSet, SkillsTab:SetActiveSkillSet, ConfigTab:SetActiveConfigSet). `displaced`
--- lists the slots whose item the new sets hold but PoB took out (ItemSlot:Populate, PoB2's
--- ValidateWeaponSlots).
commands["build.select_preset"] = function(params)
	support.requireBuild()
	local treeTab, skillsTab, itemsTab, configTab = build.treeTab, build.skillsTab, build.itemsTab, build.configTab
	local target = activeSets()
	local requested = false
	local loadoutName = support.optional(params, "loadout", "string")
	if loadoutName then
		local loadout = namedLoadout(loadoutName)
		target = {
			specId = loadout.specId,
			skillSetId = loadout.skillSetId,
			itemSetId = loadout.itemSetId,
			configSetId = loadout.configSetId,
		}
		requested = true
	end
	local ids = {
		specId = requestedSetId(params, "treeSpecId", "tree spec", function(id)
			return treeTab.specList[id] ~= nil
		end),
		skillSetId = requestedSetId(params, "skillSetId", "skill set", function(id)
			return skillsTab.skillSets[id] ~= nil
		end),
		itemSetId = requestedSetId(params, "itemSetId", "item set", function(id)
			return itemsTab.itemSets[id] ~= nil
		end),
		configSetId = requestedSetId(params, "configSetId", "config set", function(id)
			return configTab.configSets[id] ~= nil
		end),
	}
	for key, id in pairs(ids) do
		target[key] = id
		requested = true
	end
	if not requested then
		support.fail("invalid_argument", "name a loadout, or a treeSpecId, skillSetId, itemSetId or configSetId")
	end

	local stored = storedSelections(target)
	withoutLoadoutPick(function()
		if target.specId ~= treeTab.activeSpec then
			treeTab:SetActiveSpec(target.specId, true)
		end
		if target.itemSetId ~= itemsTab.activeItemSetId then
			itemsTab:SetActiveItemSet(target.itemSetId, true)
		end
		if target.skillSetId ~= skillsTab.activeSkillSetId then
			skillsTab:SetActiveSkillSet(target.skillSetId, true)
		end
		if target.configSetId ~= configTab.activeConfigSetId then
			configTab:SetActiveConfigSet(target.configSetId, false, true)
		end
		build:SyncLoadouts()
	end)
	-- An automatic character level follows the new tree's points (support.rebuild).
	support.rebuild()
	local result = support.object({ summary = summary(), presets = presets() })
	result.displaced = support.displacedSlots(stored)
	return result
end

-- UTF-8 문자열의 문자 수를 센다(한글 등 멀티바이트 이름 길이 검증용).
local function utf8Len(text)
	local count = 0
	for i = 1, #text do
		local b = text:byte(i)
		if b < 128 or b >= 192 then
			count = count + 1
		end
	end
	return count
end

-- 프리셋·세트 이름 공백 정리 및 유효성 검사(1~60자, 제어문자 금지).
local function cleanPresetName(raw)
	if type(raw) ~= "string" then
		support.fail("invalid_argument", "name must be a nonempty string")
	end
	local trimmed = raw:match("^%s*(.-)%s*$")
	if trimmed == "" or trimmed:find("%c") then
		support.fail("invalid_argument", "preset name must be nonempty and contain no control characters")
	end
	if utf8Len(trimmed) > 60 then
		support.fail("invalid_argument", "preset name must be 60 characters or fewer")
	end
	if trimmed:find("%{[%w,]+%}") then
		support.fail("invalid_argument", "preset name cannot contain PoB special link tokens like {id}")
	end
	return trimmed
end

-- 삭제된 빈 번호가 있어도 기존 세트를 덮어쓰지 않는 가장 작은 미사용 ID를 반환한다.
local function nextFreeSetId(sets)
	local id = 1
	while sets[id] ~= nil do
		id = id + 1
	end
	return id
end

local function findOrderIndex(orderList, targetId)
	for idx, id in ipairs(orderList) do
		if id == targetId then
			return idx
		end
	end
	return nil
end

-- 현재 활성 장비 슬롯·룬 선택을 activeItemSet에 반영해 복제 시 장비 유실을 방지한다.
local function flushActiveItemSet()
	local itemsTab = build.itemsTab
	local curSet = itemsTab and itemsTab.activeItemSet
	if not curSet then
		return
	end
	for slotName, slot in pairs(itemsTab.slots) do
		if not slot.nodeId then
			curSet[slotName] = curSet[slotName] or { }
			curSet[slotName].selItemId = slot.selItemId
			curSet[slotName].active = slot.active
			curSet[slotName].note = slot.note
		end
	end
	if itemsTab.runeSlots then
		for slotName, slot in pairs(itemsTab.runeSlots) do
			local sel = slot.GetSelValue and slot:GetSelValue()
			curSet[slotName] = { runeName = (sel and sel.name) or "None" }
		end
	end
end

-- 현재 활성 트리 스펙에 장착된 주얼 ID를 spec.jewels에 반영해 복제 시 주얼 유실을 방지한다.
local function flushActiveSpecJewels()
	local spec = build.spec
	local itemsTab = build.itemsTab
	if not (spec and itemsTab and itemsTab.slots) then
		return
	end
	for _, slot in pairs(itemsTab.slots) do
		if slot.nodeId then
			spec.jewels[slot.nodeId] = slot.selItemId
		end
	end
end

local function hasDuplicateTreeTitle(title, excludeSpecId)
	for id, spec in ipairs(build.treeTab.specList) do
		if id ~= excludeSpecId and setTitle(spec.title) == title then
			return true
		end
	end
	return false
end

local function hasDuplicateSetTitle(orderList, sets, title, excludeId)
	for _, id in ipairs(orderList) do
		if id ~= excludeId and sets[id] and setTitle(sets[id].title) == title then
			return true
		end
	end
	return false
end

local function createEmptyTreeSpec(title, keepClass)
	local treeTab = build.treeTab
	local currentSpec = treeTab.specList[treeTab.activeSpec]
	local newSpec = new("PassiveSpec"):PassiveSpec(build, latestTreeVersion)
	newSpec.title = title
	if keepClass and currentSpec and currentSpec.curClassId ~= nil then
		newSpec:SelectClass(currentSpec.curClassId)
		if currentSpec.curAscendClassId and currentSpec.curAscendClassId > 0 then
			newSpec:SelectAscendClass(currentSpec.curAscendClassId)
		end
		if currentSpec.curSecondaryAscendClassId and currentSpec.curSecondaryAscendClassId > 0
			and newSpec.SelectSecondaryAscendClass then
			newSpec:SelectSecondaryAscendClass(currentSpec.curSecondaryAscendClassId)
		end
	end
	table.insert(treeTab.specList, newSpec)
	newSpec.id = #treeTab.specList
	treeTab.modFlag = true
	return #treeTab.specList
end

local function duplicateTreeSpec(sourceSpecId, title)
	local treeTab = build.treeTab
	if sourceSpecId == treeTab.activeSpec then
		flushActiveSpecJewels()
	end
	local newSpec = treeTab:CopyTree(sourceSpecId, title)
	newSpec.title = title
	treeTab.modFlag = true
	return #treeTab.specList
end

local function createEmptySkillSet(title)
	local skillsTab = build.skillsTab
	local id = nextFreeSetId(skillsTab.skillSets)
	skillsTab:NewSkillSet(id, title)
	return id
end

local function duplicateSkillSetSafe(sourceId, title)
	local skillsTab = build.skillsTab
	local freeId = nextFreeSetId(skillsTab.skillSets)
	local rawSlot = #skillsTab.skillSets + 1
	local displaced = (rawSlot ~= freeId) and skillsTab.skillSets[rawSlot] or nil
	local newSet = skillsTab:CopySkillSet(sourceId, title)
	if newSet.id ~= freeId then
		-- 상류 CopySkillSet의 #skillSets+1 충돌을 방지하고 빈 ID로 안전하게 배치한다.
		skillsTab.skillSets[newSet.id] = displaced
		newSet.id = freeId
		skillsTab.skillSets[freeId] = newSet
		skillsTab.skillSetOrderList[#skillsTab.skillSetOrderList] = freeId
	end
	skillsTab.modFlag = true
	return freeId
end

local function createEmptyItemSet(title)
	local itemsTab = build.itemsTab
	local id = nextFreeSetId(itemsTab.itemSets)
	itemsTab:NewItemSet(id, title)
	return id
end

local function duplicateItemSetSafe(sourceId, title)
	local itemsTab = build.itemsTab
	if sourceId == itemsTab.activeItemSetId then
		flushActiveItemSet()
	end
	local id = nextFreeSetId(itemsTab.itemSets)
	local newSet = copyTable(itemsTab.itemSets[sourceId])
	newSet.id = id
	newSet.title = title
	itemsTab.itemSets[id] = newSet
	table.insert(itemsTab.itemSetOrderList, id)
	itemsTab.modFlag = true
	return id
end

local function createEmptyConfigSet(title)
	local configTab = build.configTab
	local id = nextFreeSetId(configTab.configSets)
	configTab:NewConfigSet(id, title)
	return id
end

local function duplicateConfigSetSafe(sourceId, title)
	local configTab = build.configTab
	local id = nextFreeSetId(configTab.configSets)
	local newSet = copyTable(configTab.configSets[sourceId])
	newSet.id = id
	newSet.title = title
	configTab.configSets[id] = newSet
	table.insert(configTab.configSetOrderList, id)
	configTab.modFlag = true
	return id
end

-- 트리 스펙을 안전하게 제거하고 activeSpec 인덱스를 보정한다.
local function deleteTreeSpecAt(specId)
	local treeTab = build.treeTab
	if #treeTab.specList <= 1 then
		support.fail("invalid_argument", "cannot delete the last passive tree spec")
	end
	local wasActive = (specId == treeTab.activeSpec)
	table.remove(treeTab.specList, specId)
	for i, spec in ipairs(treeTab.specList) do
		spec.id = i
	end
	treeTab.modFlag = true
	if wasActive then
		local nextSpecId = math.min(specId, #treeTab.specList)
		treeTab:SetActiveSpec(nextSpecId, true)
	elseif specId < treeTab.activeSpec then
		treeTab.activeSpec = treeTab.activeSpec - 1
		if build.itemsTab and build.itemsTab.controls and build.itemsTab.controls.specSelect then
			build.itemsTab.controls.specSelect.selIndex = treeTab.activeSpec
		end
	end
end

local function deleteOrderedSet(orderList, sets, activeId, targetId, deleteFn, setActiveFn, kind)
	if #orderList <= 1 then
		support.fail("invalid_argument", "cannot delete the last " .. kind)
	end
	local idx = findOrderIndex(orderList, targetId)
	if not idx or not sets[targetId] then
		support.fail("invalid_argument", kind .. " " .. tostring(targetId) .. " does not exist")
	end
	local wasActive = (targetId == activeId)
	deleteFn(targetId, idx)
	if wasActive then
		local nextIdx = math.min(idx, #orderList)
		setActiveFn(orderList[nextIdx])
	end
end

--- 통합 프리셋(Loadout) 및 개별 탭 세트(트리·스킬·장비·전투 설정)를 생성·복제·이름 변경·삭제한다.
commands["build.manage_preset"] = function(params)
	support.requireBuild()
	local scope = support.required(params, "scope", "string")
	local action = support.required(params, "action", "string")
	if scope ~= "loadout" and scope ~= "tree" and scope ~= "skill" and scope ~= "item" and scope ~= "config" then
		support.fail("invalid_argument", "scope must be loadout, tree, skill, item or config")
	end
	if action ~= "create" and action ~= "duplicate" and action ~= "rename" and action ~= "delete" then
		support.fail("invalid_argument", "action must be create, duplicate, rename or delete")
	end
	local keepClass = support.optional(params, "keepClass", "boolean", true)
	local activate = support.optional(params, "activate", "boolean", true)
	local name
	if action == "create" or action == "duplicate" or action == "rename" then
		name = cleanPresetName(support.required(params, "name", "string"))
	end

	local treeTab, skillsTab, itemsTab, configTab = build.treeTab, build.skillsTab, build.itemsTab, build.configTab
	withoutLoadoutPick(function()
		build:SyncLoadouts()
	end)

	if scope == "loadout" then
		if action == "create" then
			if hasDuplicateTreeTitle(name)
				or hasDuplicateSetTitle(skillsTab.skillSetOrderList, skillsTab.skillSets, name)
				or hasDuplicateSetTitle(itemsTab.itemSetOrderList, itemsTab.itemSets, name)
				or hasDuplicateSetTitle(configTab.configSetOrderList, configTab.configSets, name) then
				support.fail("invalid_argument", "a preset named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				local specId = createEmptyTreeSpec(name, keepClass)
				local skillId = createEmptySkillSet(name)
				local itemId = createEmptyItemSet(name)
				local configId = createEmptyConfigSet(name)
				if activate then
					treeTab:SetActiveSpec(specId, true)
					itemsTab:SetActiveItemSet(itemId, true)
					skillsTab:SetActiveSkillSet(skillId, true)
					configTab:SetActiveConfigSet(configId, false, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "duplicate" then
			if hasDuplicateTreeTitle(name)
				or hasDuplicateSetTitle(skillsTab.skillSetOrderList, skillsTab.skillSets, name)
				or hasDuplicateSetTitle(itemsTab.itemSetOrderList, itemsTab.itemSets, name)
				or hasDuplicateSetTitle(configTab.configSetOrderList, configTab.configSets, name) then
				support.fail("invalid_argument", "a preset named '" .. name .. "' already exists")
			end
			local source
			local targetLoadout = support.optional(params, "targetLoadout", "string")
			if targetLoadout and targetLoadout ~= "" then
				source = namedLoadout(targetLoadout)
			else
				-- 대상 로드아웃 미지정 시 현재 활성화된 4개 탭 조합을 그대로 복제해 통합 프리셋으로 만든다.
				source = activeSets()
			end
			withoutLoadoutPick(function()
				local specId = duplicateTreeSpec(source.specId, name)
				local skillId = duplicateSkillSetSafe(source.skillSetId, name)
				local itemId = duplicateItemSetSafe(source.itemSetId, name)
				local configId = duplicateConfigSetSafe(source.configSetId, name)
				if activate then
					treeTab:SetActiveSpec(specId, true)
					itemsTab:SetActiveItemSet(itemId, true)
					skillsTab:SetActiveSkillSet(skillId, true)
					configTab:SetActiveConfigSet(configId, false, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "rename" then
			local targetLoadout = support.required(params, "targetLoadout", "string")
			local loadout = namedLoadout(targetLoadout)
			local oldTitle = loadout.name
			if hasDuplicateTreeTitle(name, loadout.specId) then
				support.fail("invalid_argument", "a preset named '" .. name .. "' already exists")
			end
			local onlySpec = (#treeTab.specList == 1)
			local renameSkill = loadout.skillSetId and skillsTab.skillSets[loadout.skillSetId]
				and (setTitle(skillsTab.skillSets[loadout.skillSetId].title) == oldTitle
					or (onlySpec and #skillsTab.skillSetOrderList == 1))
			local renameItem = loadout.itemSetId and itemsTab.itemSets[loadout.itemSetId]
				and (setTitle(itemsTab.itemSets[loadout.itemSetId].title) == oldTitle
					or (onlySpec and #itemsTab.itemSetOrderList == 1))
			local renameConfig = loadout.configSetId and configTab.configSets[loadout.configSetId]
				and (setTitle(configTab.configSets[loadout.configSetId].title) == oldTitle
					or (onlySpec and #configTab.configSetOrderList == 1))
			if (renameSkill and hasDuplicateSetTitle(skillsTab.skillSetOrderList, skillsTab.skillSets, name, loadout.skillSetId))
				or (renameItem and hasDuplicateSetTitle(itemsTab.itemSetOrderList, itemsTab.itemSets, name, loadout.itemSetId))
				or (renameConfig and hasDuplicateSetTitle(configTab.configSetOrderList, configTab.configSets, name, loadout.configSetId)) then
				support.fail("invalid_argument", "a preset named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				treeTab.specList[loadout.specId].title = name
				treeTab.modFlag = true
				if renameSkill then
					skillsTab:RenameSkillSet(loadout.skillSetId, name)
				end
				if renameItem then
					itemsTab:RenameItemSet(loadout.itemSetId, name)
				end
				if renameConfig then
					configTab:RenameConfigSet(loadout.configSetId, name)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "delete" then
			if #treeTab.specList <= 1 then
				support.fail("invalid_argument", "cannot delete the last loadout")
			end
			local targetLoadout = support.required(params, "targetLoadout", "string")
			local loadout = namedLoadout(targetLoadout)
			local oldTitle = loadout.name
			withoutLoadoutPick(function()
				deleteTreeSpecAt(loadout.specId)
				if loadout.itemSetId and #itemsTab.itemSetOrderList > 1
					and itemsTab.itemSets[loadout.itemSetId]
					and setTitle(itemsTab.itemSets[loadout.itemSetId].title) == oldTitle then
					deleteOrderedSet(
						itemsTab.itemSetOrderList, itemsTab.itemSets, itemsTab.activeItemSetId, loadout.itemSetId,
						function(id, idx) itemsTab:DeleteItemSet(id, idx) end,
						function(id) itemsTab:SetActiveItemSet(id, true) end,
						"item set"
					)
				end
				if loadout.skillSetId and #skillsTab.skillSetOrderList > 1
					and skillsTab.skillSets[loadout.skillSetId]
					and setTitle(skillsTab.skillSets[loadout.skillSetId].title) == oldTitle then
					deleteOrderedSet(
						skillsTab.skillSetOrderList, skillsTab.skillSets, skillsTab.activeSkillSetId, loadout.skillSetId,
						function(id, idx) skillsTab:DeleteSkillSet(id, idx) end,
						function(id) skillsTab:SetActiveSkillSet(id, true) end,
						"skill set"
					)
				end
				if loadout.configSetId and #configTab.configSetOrderList > 1
					and configTab.configSets[loadout.configSetId]
					and setTitle(configTab.configSets[loadout.configSetId].title) == oldTitle then
					deleteOrderedSet(
						configTab.configSetOrderList, configTab.configSets, configTab.activeConfigSetId, loadout.configSetId,
						function(id, idx) configTab:DeleteConfigSet(id, idx) end,
						function(id) configTab:SetActiveConfigSet(id, false, true) end,
						"config set"
					)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		end
	elseif scope == "tree" then
		local targetId = requestedSetId(params, "targetId", "tree spec", function(id)
			return treeTab.specList[id] ~= nil
		end)
		if action == "create" then
			if hasDuplicateTreeTitle(name) then
				support.fail("invalid_argument", "a tree spec named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				local specId = createEmptyTreeSpec(name, keepClass)
				if activate then
					treeTab:SetActiveSpec(specId, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "duplicate" then
			if hasDuplicateTreeTitle(name) then
				support.fail("invalid_argument", "a tree spec named '" .. name .. "' already exists")
			end
			local sourceId = targetId or treeTab.activeSpec
			withoutLoadoutPick(function()
				local specId = duplicateTreeSpec(sourceId, name)
				if activate then
					treeTab:SetActiveSpec(specId, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "rename" then
			local id = targetId or treeTab.activeSpec
			if hasDuplicateTreeTitle(name, id) then
				support.fail("invalid_argument", "a tree spec named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				treeTab.specList[id].title = name
				treeTab.modFlag = true
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "delete" then
			local id = targetId or support.fail("invalid_argument", "targetId is required to delete a tree spec")
			withoutLoadoutPick(function()
				deleteTreeSpecAt(id)
				build.modFlag = true
				build:SyncLoadouts()
			end)
		end
	elseif scope == "skill" then
		local targetId = requestedSetId(params, "targetId", "skill set", function(id)
			return skillsTab.skillSets[id] ~= nil
		end)
		if action == "create" then
			if hasDuplicateSetTitle(skillsTab.skillSetOrderList, skillsTab.skillSets, name) then
				support.fail("invalid_argument", "a skill set named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				local id = createEmptySkillSet(name)
				if activate then
					skillsTab:SetActiveSkillSet(id, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "duplicate" then
			if hasDuplicateSetTitle(skillsTab.skillSetOrderList, skillsTab.skillSets, name) then
				support.fail("invalid_argument", "a skill set named '" .. name .. "' already exists")
			end
			local sourceId = targetId or skillsTab.activeSkillSetId
			withoutLoadoutPick(function()
				local id = duplicateSkillSetSafe(sourceId, name)
				if activate then
					skillsTab:SetActiveSkillSet(id, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "rename" then
			local id = targetId or skillsTab.activeSkillSetId
			if hasDuplicateSetTitle(skillsTab.skillSetOrderList, skillsTab.skillSets, name, id) then
				support.fail("invalid_argument", "a skill set named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				skillsTab:RenameSkillSet(id, name)
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "delete" then
			local id = targetId or support.fail("invalid_argument", "targetId is required to delete a skill set")
			withoutLoadoutPick(function()
				deleteOrderedSet(
					skillsTab.skillSetOrderList, skillsTab.skillSets, skillsTab.activeSkillSetId, id,
					function(sid, idx) skillsTab:DeleteSkillSet(sid, idx) end,
					function(sid) skillsTab:SetActiveSkillSet(sid, true) end,
					"skill set"
				)
				build.modFlag = true
				build:SyncLoadouts()
			end)
		end
	elseif scope == "item" then
		local targetId = requestedSetId(params, "targetId", "item set", function(id)
			return itemsTab.itemSets[id] ~= nil
		end)
		if action == "create" then
			if hasDuplicateSetTitle(itemsTab.itemSetOrderList, itemsTab.itemSets, name) then
				support.fail("invalid_argument", "an item set named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				local id = createEmptyItemSet(name)
				if activate then
					itemsTab:SetActiveItemSet(id, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "duplicate" then
			if hasDuplicateSetTitle(itemsTab.itemSetOrderList, itemsTab.itemSets, name) then
				support.fail("invalid_argument", "an item set named '" .. name .. "' already exists")
			end
			local sourceId = targetId or itemsTab.activeItemSetId
			withoutLoadoutPick(function()
				local id = duplicateItemSetSafe(sourceId, name)
				if activate then
					itemsTab:SetActiveItemSet(id, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "rename" then
			local id = targetId or itemsTab.activeItemSetId
			if hasDuplicateSetTitle(itemsTab.itemSetOrderList, itemsTab.itemSets, name, id) then
				support.fail("invalid_argument", "an item set named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				itemsTab:RenameItemSet(id, name)
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "delete" then
			local id = targetId or support.fail("invalid_argument", "targetId is required to delete an item set")
			withoutLoadoutPick(function()
				deleteOrderedSet(
					itemsTab.itemSetOrderList, itemsTab.itemSets, itemsTab.activeItemSetId, id,
					function(iid, idx) itemsTab:DeleteItemSet(iid, idx) end,
					function(iid) itemsTab:SetActiveItemSet(iid, true) end,
					"item set"
				)
				build.modFlag = true
				build:SyncLoadouts()
			end)
		end
	elseif scope == "config" then
		local targetId = requestedSetId(params, "targetId", "config set", function(id)
			return configTab.configSets[id] ~= nil
		end)
		if action == "create" then
			if hasDuplicateSetTitle(configTab.configSetOrderList, configTab.configSets, name) then
				support.fail("invalid_argument", "a config set named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				local id = createEmptyConfigSet(name)
				if activate then
					configTab:SetActiveConfigSet(id, false, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "duplicate" then
			if hasDuplicateSetTitle(configTab.configSetOrderList, configTab.configSets, name) then
				support.fail("invalid_argument", "a config set named '" .. name .. "' already exists")
			end
			local sourceId = targetId or configTab.activeConfigSetId
			withoutLoadoutPick(function()
				local id = duplicateConfigSetSafe(sourceId, name)
				if activate then
					configTab:SetActiveConfigSet(id, false, true)
				end
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "rename" then
			local id = targetId or configTab.activeConfigSetId
			if hasDuplicateSetTitle(configTab.configSetOrderList, configTab.configSets, name, id) then
				support.fail("invalid_argument", "a config set named '" .. name .. "' already exists")
			end
			withoutLoadoutPick(function()
				configTab:RenameConfigSet(id, name)
				build.modFlag = true
				build:SyncLoadouts()
			end)
		elseif action == "delete" then
			local id = targetId or support.fail("invalid_argument", "targetId is required to delete a config set")
			withoutLoadoutPick(function()
				deleteOrderedSet(
					configTab.configSetOrderList, configTab.configSets, configTab.activeConfigSetId, id,
					function(cid, idx) configTab:DeleteConfigSet(cid, idx) end,
					function(cid) configTab:SetActiveConfigSet(cid, false, true) end,
					"config set"
				)
				build.modFlag = true
				build:SyncLoadouts()
			end)
		end
	end

	support.rebuild()
	return support.object({ summary = summary(), presets = presets() })
end

return commands
