-- pob_ai engine bridge commands: config.*
-- The Configuration tab: the scenario a build is evaluated in (enemy, conditions, charges, custom mods).
local support = require("pob_ai.support")
local configspec = require("pob_ai.configspec")
local configView = require("pob_ai.config_view")
local customMods = require("pob_ai.custom_mods")
local stats = require("pob_ai.stats")

local commands = { }

local function currentConfig(includeView)
	local configSet = configspec.activeSet()
	local values, placeholders, changed = support.object(), support.object(), support.object()
	for _, option in ipairs(configspec.options()) do
		local var = option.varData.var
		local value = support.scalar(configSet.input[var])
		if value ~= nil then
			values[var] = value
			-- A new build already holds the defaults of many options; `changed` leaves those out.
			if not configspec.isDefault(option.varData, value) then
				changed[var] = value
			end
		end
		-- Placeholders are the values PoB fills in itself (e.g. boss stats) while the field is empty.
		local placeholder = support.scalar(configSet.placeholder[var])
		if placeholder ~= nil then
			placeholders[var] = placeholder
		end
	end
	local result = includeView and configView.activeView() or support.object()
	result.values, result.changed, result.placeholders = values, changed, placeholders
	result.customMods = customMods.text(configSet)
	if includeView then
		result.customModsBlocks = customMods.list(configSet)
		result.conditionChecks = commands["config.condition_checks"]().checks
	end
	return result
end

--- Every option of PoB's Configuration tab.
commands["config.options"] = function(params)
	local withVisibility = support.optional(params, "visibility", "boolean", false)
	return support.object({ options = configView.options(withVisibility) })
end

--- Current values of the active config set.
commands["config.get"] = function(params)
	support.requireBuild()
	return currentConfig(support.optional(params, "includeView", "boolean", false))
end

commands["config.tooltip"] = function(params)
	support.requireBuild()
	return configView.tooltip(support.required(params, "optionId", "string"))
end

commands["config.validate_custom_mods"] = function(params)
	support.requireBuild()
	local blocks, lines = customMods.prepare(params, configspec.activeSet())
	if not blocks then
		support.fail("invalid_argument", "Pass customMods or customModsBlocks to validate")
	end
	return support.object({ valid = #lines == 0, lines = lines })
end

-- These checkboxes have no ifCond. Their native apply functions set these flags.
local explicitConditions = {
	conditionInfusionConsumedRecently = "InfusionConsumedRecently",
	infusedChannellingInfusion = "InfusionActive",
}
local conditionCheckboxes

local function scenarioCheckboxes()
	if conditionCheckboxes then return conditionCheckboxes end
	conditionCheckboxes = { }
	local counts = { }
	for _, option in ipairs(configspec.options()) do
		local var = option.varData.var
		counts[var] = (counts[var] or 0) + 1
	end
	for _, option in ipairs(configspec.options()) do
		local def = option.varData
		local conditions = def.ifCond or explicitConditions[def.var]
		if counts[def.var] == 1 and def.type == "check" and def.apply and not def.legacy and conditions and type(def.label) == "string" then
			local label = StripEscapes(def.label)
			local name = (def.var .. " " .. label):lower()
			local recentOrInfusion = name:find("recently", 1, true) or name:find("infusion", 1, true)
				or name:find("in the past", 1, true) or name:find("in the last", 1, true)
			local surrounded = def.var == "conditionSurrounded" and def.ifCond == "Surrounded"
			-- The case proves a numerical difference, not a prerequisite it cannot see.
			local otherGate
			for key in pairs(def) do
				if type(key) == "string" and key:match("^if[A-Z]") and key ~= "ifCond" and key ~= "ifOption" and key ~= "ifSkill" then
					otherGate = true
					break
				end
			end
			if (recentOrInfusion or surrounded) and not otherGate then
				conditionCheckboxes[#conditionCheckboxes + 1] = {
					var = def.var,
					label = label,
					conditions = type(conditions) == "table" and conditions or { conditions },
					ifOption = def.ifOption,
					ifSkill = def.ifSkill,
				}
			end
		end
	end
	return conditionCheckboxes
end

local function anyMatch(values, matches)
	if type(values) ~= "table" then return matches(values) end
	for _, value in ipairs(values) do
		if matches(value) then return true end
	end
	return false
end

local function surroundedContext(env)
	local sources = support.array()
	local names = { }
	for _, mod in ipairs(env.conditionsUsed.Surrounded) do
		local source = mod.source
		if source then
			local kind, id = source:match("^([^:]+):(.+)$")
			local name
			if kind == "Item" then
				local item = build.itemsTab.items[tonumber(id:match("^%d+"))]
				name = item and (item.title or item.name)
			elseif kind == "Tree" then
				local nodeId = tonumber(id)
				local node = build.spec.nodes[nodeId] or build.spec.switchableNodes[nodeId] or build.spec.tree.nodes[nodeId]
				name = node and node.dn
			elseif kind == "Skill" then
				local skill = build.data.skills[id]
				name = skill and skill.name
			elseif kind == "Custom" then
				name = "Custom modifiers"
			end
			if name then names[StripEscapes(name)] = true end
		end
	end
	for name in pairs(names) do sources[#sources + 1] = name end
	table.sort(sources)
	local db = env.player.modDB
	-- Use CalcPerform's clamped count and distance, and the radius native PoB calculated.
	return {
		minimum_enemies = stats.surroundedMinimum(env.player),
		radius_metres = support.scalar(env.player.output.SurroundedRadiusMetres),
		enemy_distance_metres = math.max(db:Sum("BASE", nil, "Multiplier:enemyDistance"), 0) / 10,
		sources = sources,
	}
end

--- Unchecked scenario entries that the native player calculation has a reason to read.
commands["config.condition_checks"] = function()
	support.requireBuild()
	local env = build.calcsTab.mainEnv
	local skill = env.player.mainSkill
	local db = skill.skillModList or env.player.modDB
	local input = configspec.activeSet().input
	local checks = support.array()
	local applied
	for _, check in ipairs(scenarioCheckboxes()) do
		if not input[check.var] and anyMatch(check.ifOption, function(var) return not var or input[var] end) then
			if check.ifSkill and not applied then
				applied = { }
				for _, effect in ipairs(skill.effectList or { }) do
					applied[effect.grantedEffect.name] = true
				end
			end
			if not check.ifSkill or anyMatch(check.ifSkill, function(name) return applied[name] end) then
				local needed = support.array()
				local appliedInfusion = check.var == "infusedChannellingInfusion" and check.ifSkill == "Infused Channelling"
				for _, name in ipairs(check.conditions) do
					-- Infused Channelling's applied effect reads InfusionActive through
					-- GlobalEffect.modCond instead of the conditionsUsed modifier tags.
					if (env.conditionsUsed[name] or appliedInfusion) and not db:GetCondition(name, skill.skillCfg) then
						needed[#needed + 1] = name
					end
				end
				if #needed > 0 then
					local entry = { var = check.var, label = check.label, conditions = needed }
					if check.var == "conditionSurrounded" then
						entry.surrounded = surroundedContext(env)
					end
					checks[#checks + 1] = entry
				end
			end
		end
	end
	return support.object({ checks = checks })
end

--- Change config values. `values` maps option names to a value, or to null to restore the default.
--- `customMods` replaces the custom modifier text. Nothing is applied unless everything is valid.
commands["config.set"] = function(params)
	support.requireBuild()
	local changes = configspec.changes(params.values, "values")
	local configTab = build.configTab
	local configSet = configspec.activeSet()
	local blocks, rejected = customMods.prepare(params, configSet)
	local detailed = support.optional(params, "lineNumbers", "boolean", false)
	if #rejected > 0 then
		-- Preserve the original engine client's flat-text error contract.
		if not params.customModsBlocks and not detailed then
			for i, line in ipairs(rejected) do
				rejected[i] = StripEscapes(line.text):match("^%s*(.-)%s*$")
			end
		end
		support.fail("unsupported_modifier", "Path of Building cannot parse " .. #rejected .. " custom modifier line(s)", { lines = rejected })
	end
	for _, change in ipairs(changes) do
		configSet.input[change.var] = change.value
	end
	if blocks then
		configSet.customModsList = blocks
		configSet.input.customMods = nil
	end
	configTab:UpdateControls()
	configTab:BuildModList()
	build.modFlag = true
	support.rebuild()
	return currentConfig()
end

return commands
