-- pob_ai engine bridge commands: build.*
-- Creating, loading and saving builds, and the character-level facts (class, ascendancy, level).
local support = require("pob_ai.support")
local classes = require("pob_ai.classes")
local passives = require("pob_ai.passives")
local allocation = require("pob_ai.allocation")

local commands = { }

local function summary()
	local spec = build.spec
	return support.object({
		name = build.buildName,
		level = build.characterLevel,
		levelAutoMode = build.characterLevelAutoMode == true,
		className = spec.curClassName,
		ascendClassName = spec.curAscendClassName,
		secondaryAscendClassName = spec.curSecondaryAscendClassName or "None",
		treeVersion = spec.treeVersion,
		points = passives.points(spec),
		mainSocketGroup = build.mainSocketGroup,
		socketGroupCount = #build.skillsTab.socketGroupList,
	})
end

--- Switch the engine to a new build (empty when xmlText is nil) and make sure it really came up.
local function startBuild(name, xmlText)
	support.setBuildActive(false)
	local main = launch.main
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
		reason = "the build targets a pre-3.0 game version and has to be converted in the Path of Building app first"
	else
		reason = "Path of Building rejected the build"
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

--- Classes and ascendancies available on the active build's passive tree.
commands["build.classes"] = function()
	return classes.list(support.requireBuild().spec)
end

-- CalcSetup removes socket groups granted by lost passives or items before looking up the numeric
-- mainSocketGroup. Follow the selected group and active gem if their positions changed.
local function restoreMainSkill(previousGroup, previousEffect)
	for index, group in ipairs(build.skillsTab.socketGroupList) do
		if group == previousGroup then
			local changed = build.mainSocketGroup ~= index
			build.mainSocketGroup = index
			for skillIndex, skill in ipairs(group.displaySkillList or { }) do
				local effect = skill.activeEffect
				if effect.srcInstance == previousEffect.srcInstance and effect.grantedEffect == previousEffect.grantedEffect then
					changed = changed or group.mainActiveSkill ~= skillIndex
					group.mainActiveSkill = skillIndex
					break
				end
			end
			if changed then
				support.rebuild()
			end
			return
		end
	end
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
	support.rebuild()
	if mainGroup then
		restoreMainSkill(mainGroup, mainEffect)
	end
	local result = summary()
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

return commands
