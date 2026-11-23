-- pob_ai engine bridge commands: skills.*
-- Socket groups (linked gems) of the active skill set.
local support = require("pob_ai.support")
local gems = require("pob_ai.gems")

local commands = { }

local function describeGroups()
	local groups = support.array()
	for index, socketGroup in ipairs(build.skillsTab.socketGroupList) do
		local gems = support.array()
		for _, gemInstance in ipairs(socketGroup.gemList) do
			local grantedEffect = gemInstance.grantedEffect or (gemInstance.gemData and gemInstance.gemData.grantedEffect)
			gems[#gems + 1] = {
				-- Skills granted by items and passives have no gem; PoB only fills in their nameSpec on load.
				name = (gemInstance.gemData and gemInstance.gemData.name) or (grantedEffect and grantedEffect.name) or gemInstance.nameSpec,
				level = gemInstance.level,
				quality = gemInstance.quality,
				enabled = gemInstance.enabled ~= false,
				count = gemInstance.count or 1,
				support = grantedEffect and grantedEffect.support and true or false,
				error = gemInstance.errMsg and StripEscapes(gemInstance.errMsg) or nil,
			}
		end
		groups[#groups + 1] = {
			index = index,
			label = socketGroup.label,
			slot = socketGroup.slot,
			enabled = socketGroup.enabled ~= false,
			includeInFullDPS = socketGroup.includeInFullDPS == true,
			-- PoB reads a missing index as 1 (CalcSetup) and only writes it down when the build is loaded.
			mainActiveSkill = socketGroup.mainActiveSkill or 1,
			-- Set for groups PoB creates itself from items and passives; those are not editable.
			source = socketGroup.source,
			gems = gems,
		}
	end
	return support.object({ mainSocketGroup = build.mainSocketGroup, groups = groups })
end

local function buildGroup(spec, groupIndex)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", "every socket group must be an object with 'gems'")
	end
	local slot = support.optional(spec, "slot", "string")
	if slot then
		local slotControl = build.itemsTab.slots[slot]
		if not slotControl or slotControl.nodeId then
			support.fail("invalid_argument", "group " .. groupIndex .. ": '" .. slot .. "' is not an equipment slot")
		end
	end
	local socketGroup = {
		label = support.optional(spec, "label", "string", ""),
		slot = slot,
		enabled = support.optional(spec, "enabled", "boolean", true),
		includeInFullDPS = support.optional(spec, "includeInFullDPS", "boolean", false),
		mainActiveSkill = support.integer(support.optional(spec, "mainActiveSkill", "number", 1), "mainActiveSkill"),
		mainActiveSkillCalcs = 1,
		gemList = { },
	}
	local where = "group " .. groupIndex
	for _, gemSpec in ipairs(support.list(spec, "gems")) do
		socketGroup.gemList[#socketGroup.gemList + 1] = gems.instance(gemSpec, where)
	end
	if #socketGroup.gemList == 0 then
		support.fail("invalid_argument", where .. " has no gems")
	end
	build.skillsTab:ProcessSocketGroup(socketGroup)
	gems.requireResolved(socketGroup, where)
	return socketGroup
end

--- The gems of PoB's database, as its gem dropdown offers them. `support` narrows the list to
--- support gems (true) or skill gems (false).
commands["skills.gems"] = function(params)
	local wanted = support.optional(params, "support", "boolean")
	local listed = support.array()
	for _, gem in ipairs(gems.list()) do
		if wanted == nil or gem.support == wanted then
			listed[#listed + 1] = gem
		end
	end
	return support.object({ gems = listed })
end

--- The socket groups of the active skill set, including the ones PoB derives from items.
commands["skills.get"] = function()
	support.requireBuild()
	return describeGroups()
end

--- Replace all socket groups. Each group: {label?, slot?, enabled?, includeInFullDPS?, mainActiveSkill?,
--- gems: [{name, level?, quality?, enabled?, count?}]}. `mainSocketGroup` (1-based) picks the main skill.
commands["skills.set"] = function(params)
	support.requireBuild()
	local groupSpecs = support.list(params, "groups")
	local socketGroups = { }
	for index, groupSpec in ipairs(groupSpecs) do
		socketGroups[index] = buildGroup(groupSpec, index)
	end
	local mainSocketGroup = support.integer(support.optional(params, "mainSocketGroup", "number", 1), "mainSocketGroup")
	if mainSocketGroup < 1 or (#socketGroups > 0 and mainSocketGroup > #socketGroups) then
		support.fail("invalid_argument", "mainSocketGroup must be between 1 and " .. math.max(#socketGroups, 1))
	end

	local skillsTab = build.skillsTab
	-- The list object is shared with the active skill set, so it is refilled rather than replaced.
	wipeTable(skillsTab.socketGroupList)
	for index, socketGroup in ipairs(socketGroups) do
		skillsTab.socketGroupList[index] = socketGroup
	end
	skillsTab:SetDisplayGroup(socketGroups[1])
	build.mainSocketGroup = mainSocketGroup
	build.modFlag = true
	support.rebuild()
	return describeGroups()
end

return commands
