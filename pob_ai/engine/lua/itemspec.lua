-- pob_ai engine bridge: building PoB Item objects from a request and describing them.
--
-- An item spec is one of:
--   { "raw": "<item text as PoB or the game's Ctrl+C produce it>" }
--   { "unique": "<unique title>", "variant": "<variant name>"? }
--   { "craft": { "base": ..., "prefixes": [...], "suffixes": [...] } }   (a rare or a magic flask,
--                                                                      see crafting.lua)
-- Raw and unique specs can omit selected explicit lines with "without": [index, ...].
local support = require("pob_ai.support")
local crafting = require("pob_ai.crafting")
local gems = require("pob_ai.gems")

local M = { }

--- The item slot of the active build with that name.
function M.slot(slotName)
	local slot = build.itemsTab.slots[slotName]
	if not slot then
		support.fail("invalid_argument", "there is no item slot named '" .. tostring(slotName) .. "'")
	end
	return slot
end

--- The database entry for a unique, by title (case-insensitive).
function M.unique(title)
	local item = launch.main.uniqueDB.byTitle[tostring(title):lower()]
	if not item then
		support.fail("invalid_argument", "Path of Building has no unique item named '" .. tostring(title) .. "'")
	end
	return item
end

local function selectedLines(item, modLines)
	local selected = { }
	for _, modLine in ipairs(modLines or { }) do
		if item:CheckModLineVariant(modLine) then
			selected[#selected + 1] = modLine
		end
	end
	return selected
end

local function omitExplicitLines(item, without)
	local selected = selectedLines(item, item.explicitModLines)
	local omitted = { }
	for _, value in ipairs(without) do
		local index = support.integer(value, "explicit modifier index")
		if not selected[index] then
			support.fail("invalid_argument", "explicit modifier index " .. index .. " is out of range", { count = #selected })
		end
		omitted[selected[index]] = true
	end
	if not next(omitted) then
		return
	end
	-- Remove the ModLine objects and reparse the raw text, as ItemsTab's item editor does.
	for index = #item.explicitModLines, 1, -1 do
		if omitted[item.explicitModLines[index]] then
			table.remove(item.explicitModLines, index)
		end
	end
	local groupSelections = item.usesVariantGroups and copyTable(item.variantGroupSelections)
	item:BuildAndParseRaw()
	for group, selection in pairs(groupSelections or { }) do
		if item.variantGroupSelections[group] ~= selection then
			support.fail("invalid_argument", "omitting these modifiers changes the item's selected variant group")
		end
	end
end

local altSuffixes = { "", "2", "3", "4", "5" }

function M.altVariants(item)
	local selected = support.array()
	local slots = 0
	for index, suffix in ipairs(altSuffixes) do
		if not item.usesVariantGroups and item["hasAltVariant" .. suffix] then
			slots = index
			selected[index] = item.variantList[item["variantAlt" .. suffix]]
		end
	end
	return slots, selected
end

local function variantIndex(item, name)
	local variants = item.variantList or { }
	for index = #variants, 1, -1 do
		if variants[index] == name then return index end
	end
	support.fail("invalid_argument", "item '" .. item.name .. "' has no variant '" .. tostring(name) .. "'",
		{ variants = support.array({ unpack(variants) }) })
end

local function makeItem(spec)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", "an item must be given as an object with 'raw', 'unique' or 'craft'")
	end
	local rawText = support.optional(spec, "raw", "string")
	local uniqueTitle = support.optional(spec, "unique", "string")
	local craft = spec.craft ~= support.null and spec.craft or nil
	if (rawText and 1 or 0) + (uniqueTitle and 1 or 0) + (craft and 1 or 0) ~= 1 then
		support.fail("invalid_argument", "give exactly one of 'raw', 'unique' or 'craft' for an item")
	end
	local without = support.list(spec, "without", true)
	local alts = support.list(spec, "alt_variants", true)
	if alts and (getmetatable(alts) or { }).__jsontype ~= "array" then
		support.fail("invalid_argument", "parameter 'alt_variants' must be an array")
	end
	if without and (getmetatable(without) or { }).__jsontype ~= "array" then
		support.fail("invalid_argument", "parameter 'without' must be an array")
	end
	if craft then
		if alts and #alts > 0 then support.fail("invalid_argument", "crafted items have no alternate variant slots") end
		if without then
			support.fail("invalid_argument", "'without' is available for raw and unique items")
		end
		return crafting.create(craft)
	end
	if uniqueTitle then
		rawText = M.unique(uniqueTitle):BuildRaw()
	end
	local item = new("Item"):Item(rawText)
	if not item.base then
		support.fail("invalid_item", "Path of Building does not recognise the base type of this item")
	end
	local variantName = support.optional(spec, "variant", "string")
	local groups = support.optional(spec, "variant_groups", "table")
	if groups then
		if not item.usesVariantGroups then support.fail("invalid_argument", "item has no variant groups") end
		for group, id in pairs(groups) do
			group = tonumber(group)
			if not group or not item:IsVariantGroupOptionEligible(group, id) then
				support.fail("invalid_argument", "unavailable variant group selection")
			end
			item.variantGroupSelections[group] = id
		end
	end
	if variantName then
		item.variant = variantIndex(item, variantName)
	end
	for index, name in ipairs(alts or { }) do
		local suffix = altSuffixes[index]
		if not suffix or item.usesVariantGroups or not item["hasAltVariant" .. suffix] then
			support.fail("invalid_argument", "item '" .. item.name .. "' has no alternate variant slot " .. index)
		end
		if type(name) ~= "string" then support.fail("invalid_argument", "alternate variant names must be strings") end
		item["variantAlt" .. suffix] = variantIndex(item, name)
	end
	if groups or variantName or (alts and #alts > 0) then
		item:BuildAndParseRaw()
	end
	for group, id in pairs(groups or { }) do
		if item.variantGroupSelections[tonumber(group)] ~= id then
			support.fail("invalid_argument", "conflicting variant group selections")
		end
	end
	for _, id in ipairs(support.list(spec, "foulborn", true) or { }) do
		local replacement
		for _, line in ipairs(item.explicitModLines) do
			if line.modId == id and not line.mutated and item:CheckModLineVariant(line) then
				replacement = line.newModId
				break
			end
		end
		if not replacement then support.fail("invalid_argument", "unavailable Foulborn modifier: " .. tostring(id)) end
		item:MutateMod(id, replacement, true)
	end
	local roll = support.optional(spec, "unique_roll", "number")
	if roll then
		if not uniqueTitle or roll < 0 or roll > 1 then support.fail("invalid_argument", "unique roll must be between 0 and 1") end
		for _, line in ipairs(item.explicitModLines) do
			if item:CheckModLineVariant(line) and line.range then line.range = roll end
		end
		item:BuildAndParseRaw()
	end
	if without then
		omitExplicitLines(item, without)
	end
	return item
end

local function anointState(item)
	local names, indices = support.array(), { }
	for i, line in ipairs(item.enchantModLines or { }) do
		local name = line.line:match("^Allocates (.+)$")
		if name and item:CheckModLineVariant(line) then
			names[#names + 1] = name
			indices[#indices + 1] = i
		end
	end
	local limit = item.canHaveFourEnchants and 4 or item.canHaveThreeEnchants and 3 or item.canHaveTwoEnchants and 2 or 1
	local editable = item.base.type == "Amulet" and not (item.base.cannotBeAnointed or item.corrupted or item.mirrored)
	return names, indices, editable and (#names < limit or limit == 1)
end

function M.create(spec)
	local item = makeItem(spec)
	local name = support.optional(spec, "anoint", "string")
	if name then
		local tree = build.spec.tree
		local node = tree.notableMap[name:lower()] or tree.ascendancyMap[name:lower()] or tree.keystoneMap[name:lower()]
		if not node or not node.recipe or #node.recipe == 0 then
			support.fail("invalid_argument", "no anointable notable named '" .. name .. "'")
		end
		local names, indices, editable = anointState(item)
		if not editable then
			support.fail("invalid_item", "cannot anoint this item without losing a protected enchantment")
		end
		for _, existing in ipairs(names) do
			if existing == node.dn then return item end
		end
		-- 다중 성유 목걸이는 빈 자리만 쓰고, 다른 종류의 인챈트는 보존한다.
		local index = not (item.canHaveFourEnchants or item.canHaveThreeEnchants or item.canHaveTwoEnchants) and indices[1]
		item.enchantModLines[index or #item.enchantModLines + 1] = { crafted = true, line = "Allocates " .. node.dn }
		item:BuildAndParseRaw()
	end
	return item
end

--- Whether socketing or removing the item alters the passive tree itself: timeless jewels replace
--- passives and jewels like Intuitive Leap hold up unconnected ones (the rule of ItemsTab's
--- itemChangesPassiveTree). Cluster and Blightcore jewels add passives.
function M.changesPassiveTree(item)
	if not item or item.type ~= "Jewel" then
		return false
	end
	local jewelData = item.jewelData or { }
	if item.clusterJewel or jewelData.conqueredBy or jewelData.blightcoreNotables then
		return true
	end
	return item.jewelRadiusIndex ~= nil and (jewelData.intuitiveLeapLike or jewelData.impossibleEscapeKeystone) and true or false
end

function M.physicalJewel(item)
	if item.type ~= "Jewel" or item.clusterJewel or item.base.subType == "Timeless"
		or item.base.subType == "Abyss" or item.base.subType == "Blightcore" then return end
	local jewel = item.jewelData or { }
	if jewel.conqueredBy or jewel.blightcoreNotables then return end
	if item.jewelRadiusIndex or jewel.jewelIncEffectFromClassStart then return true end
	-- 한정 장착 속성 주얼은 실제 슬롯에 넣어 중복 장착 제한까지 검사한다.
	if item.limit then
		for _, mod in ipairs(item.modList or { }) do
			if mod.type == "INC" and (mod.name == "Str" or mod.name == "Dex" or mod.name == "Int") then return true end
		end
	end
end

function M.mutations(item)
	local mutations, seen = support.array(), { }
	for _, line in ipairs(item.explicitModLines) do
		if line.newModId and not line.mutated and not seen[line.modId] and item:CheckModLineVariant(line) then
			seen[line.modId] = true
			mutations[#mutations + 1] = line.modId
		end
	end
	table.sort(mutations)
	return mutations
end

function M.choices(item)
	local slots, alts = M.altVariants(item)
	local groups = support.object()
	for id in pairs(item.variantGroups or { }) do
		groups[tostring(id)] = support.array(item:GetVariantGroupOptions(id, false))
	end
	return { variants = support.array({ unpack(item.variantList or { }) }), altSlots = slots,
		variant = item.variantList and item.variantList[item.variant] or nil, altVariants = alts,
		groups = groups, physical = M.physicalJewel(item) or false,
		legacy = item.source == "No longer obtainable" or nil }
end

--- The modifier lines of the item's selected variant as the game words them, ranges included.
---@return table implicits
---@return table explicits
function M.modLines(item)
	local function collect(modLines)
		local lines = support.array()
		for index, modLine in ipairs(selectedLines(item, modLines)) do
			lines[index] = modLine.line
		end
		return lines
	end
	return collect(item.implicitModLines), collect(item.explicitModLines)
end

--- Lines of the item that contribute nothing because PoB could not (fully) parse them.
function M.unsupportedLines(item)
	local lines = support.array()
	for _, modLines in ipairs({ item.enchantModLines, item.scourgeModLines, item.implicitModLines, item.explicitModLines, item.crucibleModLines }) do
		for _, modLine in ipairs(modLines or { }) do
			if modLine.extra and item:CheckModLineVariant(modLine) then
				lines[#lines + 1] = modLine.line
			end
		end
	end
	return lines
end

local function flagNames(mask, enum)
	local names = support.array()
	for name, flag in pairs(enum) do
		if flag ~= 0 and bit.band(flag, flag - 1) == 0 and bit.band(mask, flag) ~= 0 then
			names[#names + 1] = name
			mask = bit.band(mask, bit.bnot(flag))
		end
	end
	if mask ~= 0 then
		support.fail("unsupported_modifier", "modifier has an unknown flag mask: " .. mask)
	end
	table.sort(names)
	return names
end

local function primitive(value, path)
	local scalar = support.scalar(value)
	if scalar == nil then
		support.fail("unsupported_modifier", "cannot represent modifier " .. path .. " (" .. type(value) .. ")")
	end
	return scalar
end

local function describeArray(values, path, convert)
	if type(values) ~= "table" then
		support.fail("unsupported_modifier", "modifier " .. path .. " must be an array")
	end
	local result = support.array()
	local size = #values
	for key, value in pairs(values) do
		if type(key) ~= "number" or key % 1 ~= 0 or key < 1 or key > size then
			support.fail("unsupported_modifier", "modifier " .. path .. " must be an array")
		end
		result[key] = convert(value, path .. "[" .. key .. "]")
	end
	for index = 1, size do
		if result[index] == nil then
			support.fail("unsupported_modifier", "modifier " .. path .. " has a missing array element")
		end
	end
	return result
end

local function describeFields(tbl, path, convert)
	local result = support.object()
	for key, value in pairs(tbl) do
		if type(key) ~= "string" then
			support.fail("unsupported_modifier", "modifier " .. path .. " has a non-string field")
		end
		local field = path .. "." .. key
		if key == "skillType" then
			result[key] = gems.typeName(value)
		elseif key == "skillTypeList" then
			result[key] = describeArray(value, field, gems.typeName)
		else
			result[key] = convert(value, field)
		end
	end
	return result
end

local function describeTagField(value, path)
	if type(value) == "table" then
		return describeArray(value, path, primitive)
	end
	return primitive(value, path)
end

local describeModifier

local function describeValue(value, path, ancestors)
	if type(value) ~= "table" then
		return primitive(value, path)
	end
	if ancestors[value] then
		support.fail("unsupported_modifier", "cannot represent circular modifier " .. path)
	end
	ancestors[value] = true
	local function convert(entry, child)
		return describeValue(entry, child, ancestors)
	end
	local result
	-- LIST values may contain full Mod records, such as EnemyModifier.mod or SocketProperty.value.
	if type(value.name) == "string" and type(value.type) == "string"
		and type(value.flags) == "number" and type(value.keywordFlags) == "number" then
		result = describeModifier(value, path, ancestors)
	elseif value[1] ~= nil then
		result = describeArray(value, path, convert)
	else
		result = describeFields(value, path, convert)
	end
	ancestors[value] = nil
	return result
end

describeModifier = function(mod, path, ancestors)
	local tags = support.array()
	for index, tag in ipairs(mod) do
		tags[index] = describeFields(tag, path .. " tag " .. index, describeTagField)
	end
	return support.object({
		name = mod.name,
		type = mod.type,
		value = describeValue(mod.value, path .. " value", ancestors),
		flags = flagNames(mod.flags, ModFlag),
		keywordFlags = flagNames(mod.keywordFlags, KeywordFlag),
		tags = tags,
	})
end

--- PoB's parsed modifiers, grouped by the selected implicit and explicit lines they came from.
function M.modifiers(item)
	local lines = support.array()
	local function collect(kind, modLines)
		for index, modLine in ipairs(selectedLines(item, modLines)) do
			local modifiers = support.array()
			if not modLine.extra and not modLine.disabled then
				for modIndex, mod in ipairs(modLine.modList) do
					modifiers[modIndex] = describeModifier(mod, mod.name, { })
				end
			end
			lines[#lines + 1] = support.object({
				kind = kind,
				index = index,
				line = modLine.line,
				supported = not modLine.extra,
				modifiers = modifiers,
			})
		end
	end
	collect("implicit", item.implicitModLines)
	collect("explicit", item.explicitModLines)
	return lines
end

-- CalcPerform에서 플라스크의 적용 대상이나 상시 적용 여부를 결정하는 모드다.
local flaskApplicationMods = {
	LeftActiveMagicUtilityFlasks = true, RightActiveMagicUtilityFlasks = true,
	FlasksDoNotApplyToPlayer = true, UtilityFlasksDoNotApplyToPlayer = true,
	FlasksApplyToMinion = true, QuickSilverAppliesToAllies = true,
	ParentNonUniqueFlasksAppliedToYou = true,
}

local function flaskApplicationLines(item)
	local lines = support.array()
	for _, group in ipairs({ item.enchantModLines, item.scourgeModLines, item.implicitModLines, item.explicitModLines, item.crucibleModLines }) do
		for _, line in ipairs(group) do
			if not line.extra and not line.disabled and item:CheckModLineVariant(line) then
				for _, mod in ipairs(line.modList) do
					local effect = mod.name == "ExtraLinkEffect" and mod.value.mod or mod
					if flaskApplicationMods[effect.name] and effect.value ~= 0 then
						lines[#lines + 1] = line.line
						break
					end
				end
			end
		end
	end
	return #lines > 0 and lines or nil
end

function M.leftFlaskCount(item)
	if item.type ~= "Belt" then return end
	for _, line in ipairs(item.explicitModLines) do
		if item:CheckModLineVariant(line) and not line.disabled then
			for _, mod in ipairs(line.modList or {}) do
				if mod.name == "LeftActiveMagicUtilityFlasks" then return mod.value end
			end
		end
	end
end

local function preventsChaosBypass(item)
	if item.type ~= "Flask" then return end
	for _, list in ipairs({ item.modList, item.buffModList }) do
		for _, mod in ipairs(list) do
			if mod.name == "ChaosNotBypassEnergyShield" and mod.value then return true end
		end
	end
end

--- 아이템의 현재 변형에서 실제로 적용되는 정보를 반환한다.
function M.describe(item)
	local altSlots, altVariants = M.altVariants(item)
	local requirements = item.requirements or { }
	local anoints, _, editable = anointState(item)
	local granted = support.array()
	for _, skill in ipairs(item.grantedSkills or { }) do
		local effect = data.skills[skill.skillId]
		if effect and not effect.support then
			granted[#granted + 1] = effect.name
		end
	end
	local variants
	local sockets, links, groups = 0, 0, { }
	for _, socket in ipairs(item.sockets or { }) do
		if socket.color == "R" or socket.color == "G" or socket.color == "B" or socket.color == "W" then
			sockets = sockets + 1
			groups[socket.group] = (groups[socket.group] or 0) + 1
			links = math.max(links, groups[socket.group])
		end
	end
	local socketLinks = support.array()
	for _, size in pairsSortByKey(groups) do table.insert(socketLinks, size) end
	if item.variantList then
		variants = support.array()
		for index, name in ipairs(item.variantList) do
			variants[index] = name
		end
	end
	return support.object({
		id = item.id,
		name = item.name,
		title = item.title,
		baseName = item.baseName,
		type = item.type,
		weaponForm = crafting.weaponForm(item.base),
		classRestriction = item.classRestriction,
		anoints = item.type == "Amulet" and anoints or nil,
		anointable = item.type == "Amulet" and editable or nil,
		gemSockets = sockets,
		largestLink = links,
		utilityFlask = item.base.utility_flask or nil,
		socketLinks = socketLinks,
		preventsChaosBypass = preventsChaosBypass(item),
		rarity = item.rarity,
		grantedSkills = #granted > 0 and granted or nil,
		flaskApplicationRules = flaskApplicationLines(item),
		leftFlaskCount = M.leftFlaskCount(item),
		variant = item.variantList and item.variantList[item.variant] or nil,
		variants = variants,
		altVariantSlots = altSlots,
		altVariants = altVariants,
		unsupportedLines = M.unsupportedLines(item),
		-- Set for jewels that alter the tree around their socket; calc.what_if cannot stand in for those.
		changesPassiveTree = M.changesPassiveTree(item) or nil,
		physicalJewel = M.physicalJewel(item),
		requirements = support.object({
			level = requirements.level,
			str = requirements.strMod or requirements.str,
			dex = requirements.dexMod or requirements.dex,
			int = requirements.intMod or requirements.int,
		}),
	})
end

return M
