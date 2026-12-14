-- Read-only catalogue of individual modifier lines. Read PoB's existing parses, including
-- unselected unique variants and unallocated masteries, without equipping or allocating them.
local support = require("pob_ai.support")
local classes = require("pob_ai.classes")
local itemspec = require("pob_ai.itemspec")
local passives = require("pob_ai.passives")
local gems = require("pob_ai.gems")
local crafting = require("pob_ai.crafting")

local M = { }

-- Index the named inputs of a modifier. The game line remains authoritative for its full wording.
local inputTypes = {
	Condition = { "condition:", "var" }, ActorCondition = { "condition:", "var" },
	Multiplier = { "count:", "var" }, MultiplierThreshold = { "count:", "var" },
	PerStat = { "stat:", "stat" }, StatThreshold = { "stat:", "stat" },
	PercentStat = { "stat:", "stat" },
	SkillType = { "skillType:", "skillType" }, SkillName = { "skill:", "skillName" },
}

local function effectKey(name)
	local condition = name:match("^Condition:(.+)")
	local count = name:match("^Multiplier:(.+)")
	return condition and "condition:" .. condition or count and "count:" .. count or "stat:" .. name
end

local combatInput = {
	Condition = true, ActorCondition = true, Multiplier = true,
	MultiplierThreshold = true, StatThreshold = true,
}

local function describeMod(mod, effects, parents, inherited, calc, dormantParent)
	local inputs = support.array({ unpack(inherited) })
	local conditional = false
	for _, tag in ipairs(mod) do
		conditional = conditional or combatInput[tag.type]
		local fields = inputTypes[tag.type]
		if fields then
			local field = fields[2]
			local names = tag[field .. "List"] or { tag[field] }
			if tag.type == "SkillType" then
				local translated = { }
				for _, id in ipairs(names) do
					translated[#translated + 1] = gems.typeName(id)
				end
				names = translated
			end
			for _, name in ipairs(names) do
				inputs[#inputs + 1] = {
					key = fields[1] .. name, via = tag.type, actor = tag.actor,
					negated = tag.neg, div = tag.div, percent = tag.percent, threshold = tag.threshold,
					upper = tag.upper, list = tag[field .. "List"] and names or nil,
				}
			end
		end
	end
	local dormant = dormantParent
	if calc and conditional and not dormant then
		local value = calc.db:EvalMod(mod, calc.cfg)
		dormant = not value or value == 0
	end
	local value = mod.value
	local nested = type(value) == "table" and (value.mod or value.value)
	local children = type(nested) == "table" and (nested.name and { nested } or nested) or { }
	local hasChildren = false
	for _, child in ipairs(children) do
		if type(child) == "table" and type(child.name) == "string" and child.type then
			local path = { unpack(parents) }
			path[#path + 1] = mod.name
			describeMod(child, effects, path, inputs, calc, dormant)
			hasChildren = true
		end
	end
	if not hasChildren then
		local scopes = support.array()
		for _, flag in ipairs({ "Attack", "Spell", "Melee", "Projectile", "Area" }) do
			if bit.band(mod.flags or 0, ModFlag[flag]) ~= 0
				or ((flag == "Attack" or flag == "Spell") and bit.band(mod.keywordFlags or 0, KeywordFlag[flag]) ~= 0)
				or (flag == "Attack" and bit.band(mod.flags or 0, ModFlag.Weapon) ~= 0) then scopes[#scopes + 1] = flag end
		end
		effects[#effects + 1] = {
			stat = effectKey(mod.name), type = mod.type, inputs = inputs,
			skillFlags = #scopes > 0 and scopes or nil,
			value = type(value) == "number" and value or nil,
			reservesLife = mod.name == "ExtraSupport" and type(value) == "table"
				and data.skills[value.skillId] and gems.reservesLife(data.skills[value.skillId]) or nil,
			within = #parents > 0 and parents or nil,
			dormant = dormant or nil,
		}
	end
end

local function evidence(line, parsed, mods, calc)
	local effects = support.array()
	if parsed == "parsed" then
		for _, mod in ipairs(mods) do
			describeMod(mod, effects, { }, { }, calc)
		end
	end
	return { line = line, parse = parsed, effects = effects }
end

local function selectionNames(allowed, labels)
	if allowed then
		local found = support.array()
		local unknown
		for id in pairsSortByKey(allowed) do
			if not labels or labels[id] then
				found[#found + 1] = labels and labels[id] or id
			else
				-- A database line can mention a selector that PoB never defined.
				unknown = unknown or support.array()
				unknown[#unknown + 1] = id
			end
		end
		return found, unknown
	end
end

local function rollEndpoints(line, mod)
	for _, effect in ipairs(line.effects) do
		if effect.type == "BASE" and not effect.within and (effect.stat:match("Resist$") or effect.stat:match("DamageTakenAs%a+$")) and mod.line:find("%(") then
			-- 아이템 편집기의 범위 적용과 같은 파서를 써서 부호가 바뀌는 옵션도 그대로 전달한다.
			for roll = 0, 1 do
				local ranged = itemLib.applyRange(mod.line, roll, mod.valueScalar, mod.corruptedRange)
				local parsed, extra = modLib.parseMod(ranged)
				if not extra then
					for _, value in ipairs(parsed or { }) do
						if effectKey(value.name) == effect.stat and value.type == "BASE" and type(value.value) == "number" then
							effect["roll" .. roll] = value.value
						end
					end
				end
			end
		end
	end
end

local function uniqueLines(item, keystones, tree)
	local lines = support.array()
	local function collect(modLines, kind)
		local selectedIndex = 0
		for _, mod in ipairs(modLines or { }) do
			local status = mod.disabled and "disabled" or (mod.extra or not mod.modList) and "unmodelled" or "parsed"
			local line = evidence(mod.line, status, mod.modList)
			-- CalcSetup이 반대편 반지의 장비를 복제하는 효과는 ModParser의 수치 줄이 아니다.
			if not mod.disabled and item.type == "Ring" and mod.line:lower() == "reflects opposite ring" then
				line.parse = "parsed"
				line.effects = support.array({ { stat = "stat:ReflectOppositeRing", type = "FLAG", inputs = support.array() } })
			end
			if kind == "explicit" and status == "parsed" then rollEndpoints(line, mod) end
			line.modifierKind = kind
			line.selected = item:CheckModLineVariant(mod) and true or false
			if line.selected and kind == "explicit" then
				selectedIndex = selectedIndex + 1
				line.explicitIndex = selectedIndex
			end
			line.variants, line.unknownVariantIds = selectionNames(mod.variantList, item.variantList or { })
			line.versions, line.unknownVersionIds = selectionNames(mod.versionList, item.versionList or { })
			line.variantGroups = selectionNames(mod.variantGroupList)
			if mod.variantGroupList and mod.variantList then
				line.variantSelections = support.array()
				for group in pairsSortByKey(mod.variantGroupList) do
					for id in pairsSortByKey(mod.variantList) do
						if item:IsVariantGroupOptionEligible(group, id) then
							table.insert(line.variantSelections, { group = group, id = id, name = item.variantList[id],
								selected = item.variantGroupSelections[group] == id })
						end
					end
				end
			end
			lines[#lines + 1] = line
			-- 주얼 옵션이 실제로 변환하는 키스톤의 파싱 결과를 같은 선택 조건으로 연결한다.
			for _, parsed in ipairs(mod.modList or { }) do
				-- PoB의 반경 변환은 수치 모드 대신 JewelFunc 콜백이다. 파싱된 변환 줄의
				-- 방향만 기록한다. 실제 전환량은 해당 소켓에 장착한 계산에서 확인한다.
				if status == "parsed" and parsed.name == "JewelFunc" and item.jewelRadiusIndex then
					local from, to = mod.line:match("^(%a+) from Passives in Radius is Transformed to (%a+)$")
					local attrs = { Strength = "Str", Intelligence = "Int", Dexterity = "Dex" }
					if attrs[from] and attrs[to] then
						line.effects[#line.effects + 1] = { stat = "stat:" .. attrs[to], type = "BASE",
							inputs = support.array({ { key = "stat:" .. attrs[from], via = "RadiusConversion" } }) }
					end
				end
				local val = parsed.name == "JewelData" and parsed.value
				local owner = val and val.key == "conqueredBy" and val.value.conqueror
				local node = owner and keystones[owner.type .. "_keystone_" .. owner.id]
				-- 장착만으로 발동하는 키스톤은 PoB의 mergeKeystones와 같은 사전에서 찾는다.
				local itemNode = status == "parsed" and parsed.name == "Keystone" and #parsed == 0
					and type(parsed.value) == "string" and tree.keystoneMap[parsed.value]
				node = node or itemNode
				if node then
					for i, text in ipairs(node.sd) do
						local mods = node.mods[i]
						if mods and mods.list and not mods.extra then
							local grant = evidence(text, "parsed", mods.list)
							if itemNode then grant.itemKeystone = node.dn else grant.grantedKeystone = node.dn end
							grant.selected, grant.variants, grant.versions = line.selected, line.variants, line.versions
							grant.variantGroups, grant.variantSelections = line.variantGroups, line.variantSelections
							lines[#lines + 1] = grant
						end
					end
				end
			end
		end
	end
	collect(item.implicitModLines, "implicit")
	collect(item.explicitModLines, "explicit")
	return lines
end

function M.passiveLines(node, calc)
	local lines = support.array()
	for index, text in ipairs(passives.modifierLines(node)) do
		local parsed = node.mods and node.mods[index]
		if parsed and parsed.combined then
			if #lines > 0 then lines[#lines].line = lines[#lines].line .. " " .. text end
		elseif text:match("%S") then
			local supported = parsed and parsed.list and not parsed.extra
			lines[#lines + 1] = evidence(text, supported and "parsed" or "unmodelled", supported and parsed.list, calc)
		end
	end
	return lines
end

function M.read()
	local tree = launch.main.tree[latestTreeVersion]
	local sources = support.array()
	local keystones = { }
	for _, node in pairs(tree.legion.nodes) do
		if node.type == "Keystone" then keystones[node.id] = node end
	end
	for _, item in pairsSortByKey(launch.main.uniqueDB.list) do
		local altSlots, altVariants = itemspec.altVariants(item)
		sources[#sources + 1] = {
			kind = "unique", name = item.title, itemType = item.type, weaponForm = crafting.weaponForm(item.base),
			altVariantSlots = altSlots > 0 and altSlots or nil, altVariants = altSlots > 0 and altVariants or nil,
			catalogueBase = item.baseName, lines = uniqueLines(item, keystones, tree),
		}
	end
	local labels = { }
	local names = classes.list({ tree = tree })
	for _, class in ipairs(names.classes) do
		for _, asc in ipairs(class.ascendancies) do
			labels[asc.internalName] = asc.name
		end
	end
	for _, asc in ipairs(names.secondaryAscendancies) do
		labels[asc.internalName] = asc.name
	end
	local masteries = { }
	for id, node in pairsSortByKey(tree.nodes) do
		if node.type == "Mastery" then
			for _, option in ipairs(node.masteryEffects or { }) do
				local key = node.dn .. ":" .. option.effect
				if not masteries[key] then
					masteries[key] = {
						kind = "mastery", name = node.dn, effectId = option.effect,
							nodeIds = support.array(), lines = M.passiveLines(tree.masteryEffects[option.effect]),
					}
					sources[#sources + 1] = masteries[key]
				end
				table.insert(masteries[key].nodeIds, id)
			end
		elseif not passives.isStart(node) and node.sd and #node.sd > 0 then
			local lines = M.passiveLines(node)
			if #lines > 0 then
				sources[#sources + 1] = {
					kind = node.ascendancyName and "ascendancy" or "passive", name = node.dn,
					ascendancy = labels[node.ascendancyName], nodeId = id, nodeType = node.type, lines = lines,
				}
			end
		end
	end
	-- 보조 젬도 PoB가 실제 레벨에서 만든 모드의 소비·공급 관계로 조사한다.
	local supportScaling = { }
	for _, gem in pairs(data.gems) do
		local effect = gem.grantedEffect
		if effect.support and gems.offered(gem) and not effect.unsupported then
			local mods, scaled = new("ModList"):ModList(), support.array()
			-- PoB2 mergeStatSet는 env.useAltGemQualityStats를 참조하므로 nil 대신 빈 테이블을 넘긴다.
			build.calcsTab.calcs.mergeSkillInstanceMods({ }, mods, { grantedEffect = effect, level = gem.naturalMaxLevel, quality = 0 })
			for _, mod in ipairs(mods) do
				for _, tag in ipairs(mod) do
					if tag.type == "PerStat" or tag.type == "PercentStat" then
						describeMod(mod, scaled, { }, { })
						break
					end
				end
			end
			if #scaled > 0 then supportScaling[gem.name] = scaled end
		end
	end
	return { sources = sources, supportScaling = support.object(supportScaling), treeVersion = latestTreeVersion, pobVersion = launch.versionNumber }
end

return M
