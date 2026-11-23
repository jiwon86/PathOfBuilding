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

--- Create a fresh Item for the spec. The result is not part of any build yet.
function M.create(spec)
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
	if without and (getmetatable(without) or { }).__jsontype ~= "array" then
		support.fail("invalid_argument", "parameter 'without' must be an array")
	end
	if craft then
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
	if variantName then
		local variantIndex
		for index, name in ipairs(item.variantList or { }) do
			if name == variantName then
				variantIndex = index
			end
		end
		if not variantIndex then
			support.fail("invalid_argument", "item '" .. item.name .. "' has no variant '" .. variantName .. "'", { variants = item.variantList and support.array({ unpack(item.variantList) }) or support.array() })
		end
		item.variant = variantIndex
		item:BuildAndParseRaw()
	end
	if without then
		omitExplicitLines(item, without)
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

local function skillTypeName(value)
	for name, id in pairs(SkillType) do
		if id == value then
			return name
		end
	end
	support.fail("unsupported_modifier", "modifier has an unknown SkillType: " .. tostring(value))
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
			result[key] = skillTypeName(value)
		elseif key == "skillTypeList" then
			result[key] = describeArray(value, field, skillTypeName)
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

--- JSON description of an item.
function M.describe(item)
	local requirements = item.requirements or { }
	local variants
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
		rarity = item.rarity,
		variant = item.variantList and item.variantList[item.variant] or nil,
		variants = variants,
		unsupportedLines = M.unsupportedLines(item),
		-- Set for jewels that alter the tree around their socket; calc.what_if cannot stand in for those.
		changesPassiveTree = M.changesPassiveTree(item) or nil,
		requirements = support.object({
			level = requirements.level,
			str = requirements.strMod or requirements.str,
			dex = requirements.dexMod or requirements.dex,
			int = requirements.intMod or requirements.int,
		}),
	})
end

return M
