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

local jewelChoices = require("pob_ai.jewel_choices")

local M = { }

local function hasVariantGroups(item)
	if item.HasVariantGroups then return item:HasVariantGroups() end
	return item.usesVariantGroups
end

local function hasLegacyAltSlots(item)
	if item.UsesVersionedOrGroupedVariants then return not item:UsesVersionedOrGroupedVariants() end
	return not item.usesVariantGroups
end

--- PoB serialises its alternative base-name map with pairs(). Keep the same text in a
--- deterministic order so a reload cannot turn an unchanged unique into an equipment change.
function M.raw(item)
	local raw = item:BuildRaw()
	local firstBase = item.baseLines and next(item.baseLines)
	if not firstBase or not next(item.baseLines, firstBase) then return raw end
	local lines, positions, alternatives = { }, { }, { }
	for line in (raw .. "\n"):gmatch("(.-)\n") do
		lines[#lines + 1] = line
		if line:sub(1, 1) == "{" and item.baseLines[line:match("([^}]+)$") or ""] then
			positions[#positions + 1] = #lines
			alternatives[#alternatives + 1] = line
		end
	end
	table.sort(alternatives)
	for i, pos in ipairs(positions) do lines[pos] = alternatives[i] end
	return table.concat(lines, "\n")
end

--- The item slot of the active build with that name.
function M.slot(slotName, requireAvailable)
	local slot = build.itemsTab.slots[slotName]
	if not slot then
		support.fail("invalid_argument", "there is no item slot named '" .. tostring(slotName) .. "'")
	end
	if requireAvailable ~= false and slot.weaponSet == 3
		and not require("pob_ai.poe2_weapon_set3").isUnlocked(build.spec) then
		support.fail("invalid_argument", "weapon set 3 is locked; allocate Manifold Master to use '" .. slotName .. "'")
	end
	return slot
end

-- PoB2 uniqueDB에는 byTitle 인덱스가 없을 수 있어 최초 조회 시 list에서 지연 인덱스를 구축한다.
local uniqueTitleIndex = nil
function M.uniqueIndex()
	local db = launch.main.uniqueDB
	if db.byTitle then
		return db.byTitle
	end
	if not uniqueTitleIndex then
		uniqueTitleIndex = { }
		for _, item in pairs(db.list) do
			if item.title then
				local key = item.title:lower()
				if not uniqueTitleIndex[key] then
					uniqueTitleIndex[key] = item
				end
			end
		end
	end
	return uniqueTitleIndex
end

--- A title can identify several distinct jewel bases, e.g. Grand Spectrum.
function M.unique(title, baseName)
	local key = tostring(title):lower()
	local item = M.uniqueIndex()[key]
	if not item then
		support.fail("invalid_argument", "Path of Building has no unique item named '" .. tostring(title) .. "'")
	end
	if not baseName or item.baseName == baseName then return item end
	for _, candidate in pairs(launch.main.uniqueDB.list) do
		if candidate.title and candidate.title:lower() == key and candidate.baseName == baseName then
			return candidate
		end
	end
	support.fail("invalid_argument", "Path of Building has no '" .. title .. "' on base '" .. baseName .. "'")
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
	local groupSelections = hasVariantGroups(item) and copyTable(item.variantGroupSelections)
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
		if hasLegacyAltSlots(item) and item["hasAltVariant" .. suffix] then
			slots = index
			selected[index] = item.variantList[item["variantAlt" .. suffix]]
		end
	end
	return slots, selected
end

local function importedJewelChoices(item)
	if item.type ~= "Jewel" or not item.title or (item.variantList and #item.variantList > 0) then return end
	if item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC" then return end
	local catalogue = launch.main.uniqueDB.list[item.name]
	if catalogue and catalogue.variantList and not hasVariantGroups(catalogue) then
		return jewelChoices.read(item, catalogue, M.altVariants(catalogue))
	end
end

local function variantIndex(item, name)
	local variants = item.variantList or { }
	for index = #variants, 1, -1 do
		if variants[index] == name then return index end
	end
	support.fail("invalid_argument", "item '" .. item.name .. "' has no variant '" .. tostring(name) .. "'",
		{ variants = support.array({ unpack(variants) }) })
end

local ROLL_RANGE_PATTERN = "([%+%-]?)%((%-?%d+%.?%d*)%-(%-?%d+%.?%d*)%)"
local ROLL_NUMBER_PATTERN = "[%+%-]?%d+%.?%d*"
local ROLL_SECTIONS = {
	{ name = "enchant", field = "enchantModLines" },
	{ name = "implicit", field = "implicitModLines" },
	{ name = "explicit", field = "explicitModLines" },
}

local function roundRange(value)
	return math.floor(value * 1000000 + 0.5) / 1000000
end

local function normalizeRollText(text)
	return tostring(text or ""):gsub("\n", " "):gsub("%s+", " "):match("^ *(.-) *$")
end

local function rollKey(text)
	return normalizeRollText(text):lower()
end

local function modLineScalar(modLine)
	if modLine.displayValueScalar then
		return (modLine.valueScalar or 1) * modLine.displayValueScalar
	end
	return modLine.valueScalar
end

local function safeApplyRange(line, fraction, scalar, corruptedRange)
	local clean = normalizeRollText(line)
	local ok, rendered = pcall(itemLib.applyRange, clean, fraction, scalar, corruptedRange)
	if ok and type(rendered) == "string" then
		return rendered
	end
	return clean
end

local function countDecimals(numStr)
	local dot = numStr:find("%.")
	return dot and (#numStr - dot) or 0
end

local function extractRanges(templateLine)
	local clean = normalizeRollText(templateLine)
	local ranges = support.array()
	local hasVariable = false
	for sign, minStr, maxStr in clean:gmatch(ROLL_RANGE_PATTERN) do
		local minNum = tonumber(minStr)
		local maxNum = tonumber(maxStr)
		if minNum and maxNum then
			if math.abs(maxNum - minNum) > 1e-9 then
				hasVariable = true
			end
			ranges[#ranges + 1] = {
				min = minNum,
				max = maxNum,
				sign = sign ~= "" and sign or nil,
				decimals = math.max(countDecimals(minStr), countDecimals(maxStr)),
			}
		end
	end
	return ranges, hasVariable
end

local function numberAtPosition(text, position)
	for value in text:gmatch(ROLL_NUMBER_PATTERN) do
		position = position - 1
		if position == 0 then
			return tonumber(value)
		end
	end
end

local function findCatalogueUnique(item)
	if not item or (item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC") or not item.title then
		return nil
	end
	local key = tostring(item.title):lower()
	local list = launch and launch.main and launch.main.uniqueDB and launch.main.uniqueDB.list
	if list and item.baseName then
		for _, candidate in pairs(list) do
			if candidate.title and candidate.title:lower() == key and candidate.baseName == item.baseName then
				return candidate
			end
		end
	end
	return M.uniqueIndex()[key]
end

local function matchCatalogueTemplate(catalogueItem, field, modLine, consumed)
	if not catalogueItem then
		return nil
	end
	local catLines = catalogueItem[field] or { }
	local curKey = rollKey(modLine.line)
	local scalar = modLineScalar(modLine)
	local corruptedRange = modLine.corruptedRange
	local function tryMatch(catLine)
		local catText = normalizeRollText(catLine.line)
		local first, _, sign, fromStr, toStr = catText:find(ROLL_RANGE_PATTERN)
		if not first then
			return nil
		end
		local _, precedingNumbers = catText:sub(1, first - 1):gsub(ROLL_NUMBER_PATTERN, "")
		local position = precedingNumbers + 1
		local observed = numberAtPosition(normalizeRollText(modLine.line), position)
		if not observed then
			return nil
		end
		local fromNum, toNum = tonumber(fromStr), tonumber(toStr)
		if not fromNum or not toNum then
			return nil
		end
		local delta = toNum - fromNum
		local candidates = { }
		if math.abs(delta) <= 1e-9 then
			candidates[1] = 0.5
		else
			local rawVal = sign == "-" and -observed or observed
			candidates[#candidates + 1] = (rawVal - fromNum) / delta
			candidates[#candidates + 1] = (-rawVal - fromNum) / delta
			local totalScalar = (scalar or 1) * (corruptedRange or 1)
			if math.abs(totalScalar - 1) > 1e-6 then
				local unscaled = rawVal / totalScalar
				candidates[#candidates + 1] = (unscaled - fromNum) / delta
				candidates[#candidates + 1] = (-unscaled - fromNum) / delta
			end
		end
		for _, frac in ipairs(candidates) do
			if frac >= -1e-4 and frac <= 1 + 1e-4 then
				local clamped = math.max(0, math.min(1, roundRange(frac)))
				local rendered = safeApplyRange(catText, clamped, scalar, corruptedRange)
				if rollKey(rendered) == curKey then
					return catText, clamped
				end
			end
		end
	end

	for pass = 1, 2 do
		for idx, catLine in ipairs(catLines) do
			if not consumed[idx] and not catLine.disabled then
				local eligible = pass == 2 or catalogueItem:CheckModLineVariant(catLine)
				if eligible then
					local tpl, frac = tryMatch(catLine)
					if tpl then
						consumed[idx] = true
						return tpl, frac
					end
				end
			end
		end
	end
	return nil
end

local function describeRollLines(item)
	if not item or (item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC") then
		return nil
	end
	local rollLines = support.array()
	local catalogueItem
	local catalogueLoaded = false
	local function getCatalogue()
		if not catalogueLoaded then
			catalogueItem = findCatalogueUnique(item)
			catalogueLoaded = true
		end
		return catalogueItem
	end

	for _, sec in ipairs(ROLL_SECTIONS) do
		local consumed = { }
		local sel = selectedLines(item, item[sec.field])
		for idx, modLine in ipairs(sel) do
			if not modLine.disabled then
				local templateLine, fraction, fromCatalogue
				local directText = normalizeRollText(modLine.line)
				if directText:find(ROLL_RANGE_PATTERN) then
					templateLine = directText
					fraction = type(modLine.range) == "number" and modLine.range or (main.defaultItemAffixQuality or 0.5)
					fromCatalogue = false
				else
					local cat = getCatalogue()
					if cat then
						local tpl, frac = matchCatalogueTemplate(cat, sec.field, modLine, consumed)
						if tpl then
							templateLine = tpl
							fraction = frac
							fromCatalogue = true
						end
					end
				end

				if templateLine then
					local ranges, hasVariable = extractRanges(templateLine)
					if hasVariable and #ranges > 0 then
						local clamped = math.max(0, math.min(1, roundRange(fraction)))
						local scalar = modLineScalar(modLine)
						local corruptedRange = modLine.corruptedRange
						local entry = support.object({
							section = sec.name,
							index = idx,
							line = templateLine,
							appliedLine = safeApplyRange(templateLine, clamped, scalar, corruptedRange),
							minLine = safeApplyRange(templateLine, 0, scalar, corruptedRange),
							maxLine = safeApplyRange(templateLine, 1, scalar, corruptedRange),
							range = clamped,
							ranges = ranges,
						})
						if fromCatalogue then
							entry.fromCatalogue = true
						end
						rollLines[#rollLines + 1] = entry
					end
				end
			end
		end
	end
	return #rollLines > 0 and rollLines or nil
end

local function applyModRolls(item, modRolls)
	local sectionField = {
		enchant = "enchantModLines",
		implicit = "implicitModLines",
		explicit = "explicitModLines",
	}
	local cacheSelected = { }
	local catalogueItem
	local catalogueLoaded = false
	local function getCatalogue()
		if not catalogueLoaded then
			catalogueItem = findCatalogueUnique(item)
			catalogueLoaded = true
		end
		return catalogueItem
	end
	local consumedBySection = { enchant = { }, implicit = { }, explicit = { } }

	for _, entry in ipairs(modRolls) do
		if type(entry) ~= "table" then
			support.fail("invalid_argument", "each mod_rolls entry must be an object")
		end
		local section = support.required(entry, "section", "string")
		local field = sectionField[section]
		if not field then
			support.fail("invalid_argument", "unsupported mod_rolls section: " .. tostring(section))
		end
		local index = support.integer(support.required(entry, "index", "number"), "mod_rolls index")
		local range = support.required(entry, "range", "number")
		if range ~= range or range < 0 or range > 1 then
			support.fail("invalid_argument", "mod_rolls range must be between 0 and 1")
		end
		if not cacheSelected[section] then
			cacheSelected[section] = selectedLines(item, item[field])
		end
		local target = cacheSelected[section][index]
		if not target then
			support.fail("invalid_argument", section .. " modifier index " .. index .. " is out of range")
		end
		local clamped = roundRange(range)
		local targetText = normalizeRollText(target.line)
		if targetText:find(ROLL_RANGE_PATTERN) then
			target.range = clamped
		else
			local cat = getCatalogue()
			local tpl = cat and matchCatalogueTemplate(cat, field, target, consumedBySection[section]) or nil
			if not tpl then
				support.fail("invalid_argument", section .. " modifier index " .. index .. " does not have a variable roll")
			end
			target.line = tpl
			target.range = clamped
		end
	end
	item:BuildAndParseRaw()
end

local function makeItem(spec)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", "an item must be given as an object with 'raw', 'unique' or 'craft'")
	end
	local rawText = support.optional(spec, "raw", "string")
	local uniqueTitle = support.optional(spec, "unique", "string")
	local uniqueBase = support.optional(spec, "unique_base", "string")
	if uniqueBase and not uniqueTitle then support.fail("invalid_argument", "unique_base requires a unique title") end
	local craft = spec.craft ~= support.null and spec.craft or nil
	if (rawText and 1 or 0) + (uniqueTitle and 1 or 0) + (craft and 1 or 0) ~= 1 then
		support.fail("invalid_argument", "give exactly one of 'raw', 'unique' or 'craft' for an item")
	end
	local without = support.list(spec, "without", true)
	local alts = support.list(spec, "alt_variants", true)
	local modRolls = support.list(spec, "mod_rolls", true)
	local variantName = support.optional(spec, "variant", "string")
	local groups = support.optional(spec, "variant_groups", "table")
	if groups and (getmetatable(groups) or { }).__jsontype ~= "object" then
		support.fail("invalid_argument", "parameter 'variant_groups' must be an object of group IDs to option IDs")
	end
	if alts and (getmetatable(alts) or { }).__jsontype ~= "array" then
		support.fail("invalid_argument", "parameter 'alt_variants' must be an array")
	end
	if without and (getmetatable(without) or { }).__jsontype ~= "array" then
		support.fail("invalid_argument", "parameter 'without' must be an array")
	end
	if modRolls and (getmetatable(modRolls) or { }).__jsontype ~= "array" then
		support.fail("invalid_argument", "parameter 'mod_rolls' must be an array")
	end
	if craft then
		if variantName or (groups and next(groups)) then support.fail("invalid_argument", "crafted items have no variant selections") end
		if alts and #alts > 0 then support.fail("invalid_argument", "crafted items have no alternate variant slots") end
		if without then
			support.fail("invalid_argument", "'without' is available for raw and unique items")
		end
		if modRolls and #modRolls > 0 then
			support.fail("invalid_argument", "'mod_rolls' is available for unique items")
		end
		return crafting.create(craft)
	end
	if uniqueTitle then
		rawText = M.unique(uniqueTitle, uniqueBase):BuildRaw()
	end
	local item = new("Item"):Item(rawText)
	if not item.base then
		support.fail("invalid_item", "Path of Building does not recognise the base type of this item")
	end
	if groups and next(groups) then
		if not hasVariantGroups(item) then support.fail("invalid_argument", "item has no variant groups") end
		for group, id in pairs(groups) do
			if not group:match("^[1-9]%d*$") or type(id) ~= "number" or not item:IsVariantGroupOptionEligible(tonumber(group), id) then
				support.fail("invalid_argument", "unavailable variant group selection")
			end
			item.variantGroupSelections[tonumber(group)] = id
		end
	end
	if variantName or (alts and #alts > 0) then
		local imported = importedJewelChoices(item)
		if imported then
			jewelChoices.apply(imported, variantName, alts)
		else
			if variantName then item.variant = variantIndex(item, variantName) end
			for index, name in ipairs(alts or { }) do
				local suffix = altSuffixes[index]
				if not suffix or not hasLegacyAltSlots(item) or not item["hasAltVariant" .. suffix] then
					support.fail("invalid_argument", "item '" .. item.name .. "' has no alternate variant slot " .. index)
				end
				if type(name) ~= "string" then support.fail("invalid_argument", "alternate variant names must be strings") end
				item["variantAlt" .. suffix] = variantIndex(item, name)
			end
		end
	end
	if (groups and next(groups)) or variantName or (alts and #alts > 0) then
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
	if modRolls and #modRolls > 0 then
		if item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC" then
			support.fail("invalid_argument", "parameter 'mod_rolls' is only supported for unique items")
		end
		applyModRolls(item, modRolls)
	end
	if without then
		omitExplicitLines(item, without)
	end
	return item
end

local function anointNode(name)
	local tree = build.spec.tree
	local key = name:lower()
	local node = tree.notableMap[key] or tree.ascendancyMap[key] or tree.keystoneMap[key]
	if node and node.recipe and #node.recipe > 0 then return node end
end

local function usesInstilledEnchants()
	return support.isPoE2
end

local function anointState(item)
	local names, indices, legacy = support.array(), { }, { }
	for i, line in ipairs(item.enchantModLines or { }) do
		local name = line.line:match("^Allocates (.+)$")
		if name and item:CheckModLineVariant(line) then
			names[#names + 1] = name
			indices[#indices + 1] = i
		end
	end
	if item.type == "Amulet" and usesInstilledEnchants() then
		-- Earlier bridge exports used PoE1's crafted tag. PoE2 parsed those instills as implicits.
		for i, line in ipairs(item.implicitModLines or { }) do
			local name = line.crafted and line.line:match("^Allocates (.+)$")
			if name and anointNode(name) and item:CheckModLineVariant(line) then
				names[#names + 1] = name
				legacy[#legacy + 1] = i
			end
		end
	end
	local limit = item.canHaveFourEnchants and 4 or item.canHaveThreeEnchants and 3 or item.canHaveTwoEnchants and 2 or 1
	local editable = item.base.type == "Amulet" and not (item.base.cannotBeAnointed or item.corrupted or item.mirrored)
	return names, indices, editable and (#names < limit or limit == 1), legacy, limit
end

-- PoE2 아이템의 PoB 편집기 룬 소켓 상한(이미 뚫린 소켓 수와 base.socketLimit 편집기 상한 중 큰 값)을 반환한다.
-- 주의: 일반 Artificer's Orb 기본 소켓 수(예: 갑옷 2칸)보다 base.socketLimit(예: 4칸)이 클 수 있다.
function M.maxRuneSockets(item)
	if not (data.itemMods and data.itemMods.Runes) then
		return 0
	end
	local current = item.itemSocketCount or 0
	local baseLimit = item.base and item.base.socketLimit or 0
	return math.max(current, baseLimit)
end

-- PoB2 네이티브 ItemsTab:GetValidRunesForItem을 그대로 사용해 합법 룬/소울코어 목록을 반환한다.
function M.validRunes(item)
	local sockets = M.maxRuneSockets(item)
	local rows = support.array()
	if not (data.itemMods and data.itemMods.Runes and build.itemsTab and build.itemsTab.GetValidRunesForItem) then
		return { sockets = 0, runes = rows }
	end
	if sockets == 0 then
		return { sockets = 0, runes = rows }
	end
	for _, rune in ipairs(build.itemsTab:GetValidRunesForItem(item)) do
		if rune.name and rune.name ~= "None" then
			local lines = support.array()
			for _, line in ipairs(rune.lines or { }) do
				lines[#lines + 1] = line
			end
			rows[#rows + 1] = {
				name = rune.name,
				type = rune.type,
				levelReq = rune.req or 1,
				lines = lines,
				limit = rune.limit,
				isSocketBound = rune.isSocketBound and true or false,
				canSocketInUniqueItems = rune.canSocketInUniqueItems and true or false,
				canSocketInJewellery = rune.canSocketInJewellery and true or false,
			}
		end
	end
	table.sort(rows, function(a, b) return a.name < b.name end)
	return { sockets = sockets, runes = rows }
end

--- The rune sockets of a Path of Exile 2 item that can have them, as PoB2's item editor shows them
--- (`canHaveAugmentSockets` in ItemsTab): how many it has, what each holds ("None" when empty)
--- and how many the editor allows. Nil for every other item.
local function runeState(item)
	if not (data.itemMods and data.itemMods.Runes) then return nil end
	local count = item.itemSocketCount or 0
	local baseLimit = item.base and item.base.socketLimit or 0
	if count == 0 and baseLimit == 0 and item.socketedAugmentTypeOverride == nil then
		return nil
	end
	local runes = support.array()
	for index = 1, count do
		runes[index] = item.runes and item.runes[index] or "None"
	end
	return { sockets = count, runes = runes, max = M.maxRuneSockets(item) }
end

--- Socket the named runes, the way PoB2's item editor sets them (socket count, then a rune per
--- socket, `UpdateRunes`). With `socketCount` the item has exactly that many sockets: the runes
--- given fill the first ones and the rest stay empty, and without runes the item keeps those it
--- has in the sockets that remain. Without a count it keeps at least its sockets and gains one per
--- rune beyond them.
local function applyRunes(item, runeNames, socketCount)
	if not (data.itemMods and data.itemMods.Runes and build.itemsTab and build.itemsTab.GetValidRunesForItem) then
		support.fail("invalid_argument", "runes are only supported in Path of Exile 2")
	end
	local maxSockets = M.maxRuneSockets(item)
	if socketCount ~= nil then
		socketCount = support.integer(socketCount, "runeSockets")
		if socketCount < 0 or socketCount > maxSockets then
			support.fail("invalid_argument", "item '" .. item.name .. "' takes 0 to " .. maxSockets .. " rune sockets, got " .. socketCount)
		end
		if runeNames and #runeNames > socketCount then
			support.fail("invalid_argument", "item '" .. item.name .. "' is given " .. #runeNames .. " runes for " .. socketCount .. " rune sockets")
		end
	elseif #runeNames > maxSockets then
		support.fail("invalid_argument", "item '" .. item.name .. "' supports at most " .. maxSockets .. " rune sockets, got " .. #runeNames)
	end
	local chosen = { }
	if runeNames then
		local valid = { }
		for _, rune in ipairs(build.itemsTab:GetValidRunesForItem(item)) do
			if rune.name and rune.name ~= "None" then
				valid[rune.name:lower()] = rune
			end
		end
		for index, rawName in ipairs(runeNames) do
			if type(rawName) ~= "string" then
				support.fail("invalid_argument", "rune entry " .. index .. " must be a string")
			end
			if rawName == "" or rawName:lower() == "none" then
				chosen[index] = "None"
			else
				local entry = valid[rawName:lower()]
				if not entry then
					support.fail("invalid_argument", "rune '" .. rawName .. "' cannot be socketed into " .. item.name)
				end
				chosen[index] = entry.name
			end
		end
	else
		-- The item's own runes were legal where it came from; they are kept, not judged again.
		for index = 1, math.min(socketCount, item.itemSocketCount or 0) do
			chosen[index] = item.runes and item.runes[index] or "None"
		end
	end
	local count = socketCount or math.max(item.itemSocketCount or 0, #chosen)
	for index = #chosen + 1, count do
		chosen[index] = "None"
	end
	item.itemSocketCount = count
	item.sockets = { }
	for i = 1, count do
		item.sockets[i] = { group = i }
	end
	item.runes = chosen
	item:UpdateRunes()
	item:BuildAndParseRaw()
end

function M.create(spec)
	local item = makeItem(spec)
	local name = support.optional(spec, "anoint", "string")
	if name then
		local node = anointNode(name)
		if not node then
			support.fail("invalid_argument", "no anointable notable named '" .. name .. "'")
		end
		local names, indices, editable, legacy, limit = anointState(item)
		if not editable then
			support.fail("invalid_item", "cannot anoint this item without losing a protected enchantment")
		end
		for _, existing in ipairs(names) do
			if existing == node.dn then return item end
		end
		-- 다중 성유 목걸이는 빈 자리만 쓰고, 다른 종류의 인챈트는 보존한다.
		local legacyStart = #item.enchantModLines + 1
		for i = #legacy, 1, -1 do
			local line = table.remove(item.implicitModLines, legacy[i])
			if limit > 1 then
				line.crafted, line.enchant = nil, true
				table.insert(item.enchantModLines, legacyStart, line)
			end
		end
		local index = limit == 1 and indices[1] or #item.enchantModLines + 1
		local tag = usesInstilledEnchants() and "enchant" or "crafted"
		item.enchantModLines[index] = { [tag] = true, line = "Allocates " .. node.dn }
		item:BuildAndParseRaw()
	end
	local runes = support.list(spec, "runes", true)
	local runeSockets = support.optional(spec, "runeSockets", "number")
	if runes or runeSockets ~= nil then
		applyRunes(item, runes, runeSockets)
	end
	return item
end

function M.requiresVariant(item)
	return item.variantList and jewelChoices.isTestVariant(item.variantList[item.variant])
end

--- Both a proposed equip and an actual equip require an explicit choice for a diagnostic default.
function M.createForEquip(spec)
	local item = M.create(spec)
	if type(spec.unique) == "string" and not support.optional(spec, "variant", "string")
		and M.requiresVariant(item) then
		support.fail("invalid_argument", "Choose an explicit variant for " .. item.title .. "; its catalogue default is a test variant", { requiresVariant = true })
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

local function groupOptions(item)
	local groups = support.object()
	for id in pairs(item.variantGroups or { }) do
		groups[tostring(id)] = support.array(item:GetVariantGroupOptions(id, false))
	end
	return groups
end

function M.choices(item)
	local slots, alts = M.altVariants(item)
	-- 그룹 옵션 ID는 원본 위치를 가리키므로 진단용 변형도 목록에 두고 별도 표시한다.
	local testVariants
	for _, name in ipairs(item.variantList or { }) do
		if jewelChoices.isTestVariant(name) then
			testVariants = testVariants or support.array()
			testVariants[#testVariants + 1] = name
		end
	end
	return { variants = support.array({ unpack(item.variantList or { }) }), altSlots = slots,
		testVariants = testVariants,
		variant = item.variantList and item.variantList[item.variant] or nil, altVariants = alts,
		groups = groupOptions(item), physical = M.physicalJewel(item) or false,
		legacy = item.source == "No longer obtainable" or nil }
end

--- Picker data belongs to one requested item. Group option IDs index its native variants, starting at one.
function M.addEditDetails(item, description)
	description.raw = M.raw(item)
	if item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC" then return end
	description.choices = { groups = groupOptions(item) }
	description.variantGroups = support.object()
	for id in pairs(item.variantGroups or { }) do
		description.variantGroups[tostring(id)] = item.variantGroupSelections[id]
	end
	description.variants = description.variants or support.array()
	description.enchantModifiers = description.enchantModifiers or support.array()
	local imported = importedJewelChoices(item)
	if imported then
		description.variants, description.variant = imported.names, imported.rows[1].name
		description.altVariantSlots = #imported.rows - 1
		for i = 2, #imported.rows do description.altVariants[i - 1] = imported.rows[i].name end
	end
end

local function modifierTexts(item, modLines)
	local lines = support.array()
	for index, modLine in ipairs(selectedLines(item, modLines)) do
		lines[index] = modLine.line
	end
	return lines
end

--- The modifier lines of the item's selected variant as the game words them, ranges included.
---@return table implicits
---@return table explicits
function M.modLines(item)
	return modifierTexts(item, item.implicitModLines), modifierTexts(item, item.explicitModLines)
end

-- PoB2에서는 scourge/crucibleModLines가 nil이고 runeModLines가 존재하므로 필드명 목록으로 안전 순회한다.
-- buffModLines는 베이스가 정한 참(PoE2)·플라스크 버프 줄이다. 파싱되지 않은 버프 줄도 계산에서 빠지므로 함께 보고한다.
local MOD_LINE_FIELDS = { "runeModLines", "enchantModLines", "scourgeModLines", "implicitModLines", "explicitModLines", "crucibleModLines", "buffModLines" }

--- Lines of the item that contribute nothing because PoB could not (fully) parse them.
function M.unsupportedLines(item)
	local lines = support.array()
	for _, field in ipairs(MOD_LINE_FIELDS) do
		for _, modLine in ipairs(item[field] or { }) do
			-- PoB2 데이터에서 버프 문구가 빈 문자열인 베이스(Cleansing Charm)는 보고할 줄 자체가 없다.
			if modLine.extra and modLine.line:match("%S") and item:CheckModLineVariant(modLine) then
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
	for _, field in ipairs(MOD_LINE_FIELDS) do
		for _, line in ipairs(item[field] or { }) do
			if not line.extra and not line.disabled and item:CheckModLineVariant(line) then
				for _, mod in ipairs(line.modList or { }) do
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

local function armourValue(item, stat)
	local value
	if item.GetArmourDataValue then
		value = item:GetArmourDataValue(stat, build.characterLevel)
	else
		value = item.armourData[stat]
	end
	return value and value > 0 and value or nil
end

local function tooltipProperties(item, slotNum)
	-- ItemsTab:AddItemTooltip uses the calculated values for the current slot and character level.
	local base = item.base
	local properties
	if base.weapon then
		local weapon = item.weaponData[slotNum]
		properties = {
			physicalMin = weapon.PhysicalMin, physicalMax = weapon.PhysicalMax,
			fireMin = weapon.FireMin, fireMax = weapon.FireMax,
			coldMin = weapon.ColdMin, coldMax = weapon.ColdMax,
			lightningMin = weapon.LightningMin, lightningMax = weapon.LightningMax,
			chaosMin = weapon.ChaosMin, chaosMax = weapon.ChaosMax,
			critChance = weapon.CritChance, attackRate = weapon.AttackRate,
			-- The native tooltip displays melee range in metres and hides ranged weapons' sentinel.
			weaponRange = weapon.range and weapon.range < 120 and weapon.range / 10 or nil,
			reloadTime = weapon.ReloadTime,
		}
	elseif base.armour then
		properties = {
			armour = armourValue(item, "Armour"),
			evasion = armourValue(item, "Evasion"),
			energyShield = armourValue(item, "EnergyShield"),
			ward = armourValue(item, "Ward"),
			blockChance = item.armourData.BlockChance,
		}
	elseif base.flask or base.charm then
		local consumable = base.flask and item.flaskData or item.charmData
		properties = {
			lifeTotal = consumable.lifeTotal, manaTotal = consumable.manaTotal,
			duration = consumable.duration,
			chargesUsed = consumable.chargesUsed, chargesMax = consumable.chargesMax,
		}
	end
	if not properties then return end
	for key, value in pairs(properties) do
		if value ~= value or math.abs(value) == math.huge then
			properties[key] = nil
		end
	end
	return next(properties) and support.object(properties) or nil
end

local function tooltipInfluences(item)
	local influences = support.array()
	if itemLib.influenceInfo then
		for _, influence in ipairs(itemLib.influenceInfo.all) do
			if item[influence.key] then
				influences[#influences + 1] = influence.display
			end
		end
	end
	return #influences > 0 and influences or nil
end

--- 아이템의 현재 변형에서 실제로 적용되는 정보를 반환한다.
function M.describe(item, slotNum)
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
	local tooltipSockets = slotNum and support.array()
	for _, socket in ipairs(item.sockets or { }) do
		if tooltipSockets and socket.color and socket.color:match("^[RGBWA]$") then
			tooltipSockets[#tooltipSockets + 1] = { color = socket.color, group = socket.group }
		end
		if socket.color == "R" or socket.color == "G" or socket.color == "B" or socket.color == "W" then
			sockets = sockets + 1
			groups[socket.group] = (groups[socket.group] or 0) + 1
			links = math.max(links, groups[socket.group])
		end
	end
	local socketLinks = support.array()
	for _, size in pairsSortByKey(groups) do table.insert(socketLinks, size) end
	local augments = runeState(item)
	if item.variantList then
		variants = support.array()
		for index, name in ipairs(item.variantList) do
			variants[index] = name
		end
	end
	local description = support.object({
		id = item.id,
		name = item.name,
		title = item.title,
		baseName = item.baseName,
		craftBase = crafting.listedName(item.base) or support.null,
		type = item.type,
		weaponForm = crafting.weaponForm(item.base),
		classRestriction = item.classRestriction,
		anoints = item.type == "Amulet" and anoints or nil,
		anointable = item.type == "Amulet" and editable or nil,
		gemSockets = sockets,
		largestLink = links,
		runeSockets = augments and augments.sockets or nil,
		runes = augments and augments.runes or nil,
		maxRuneSockets = augments and augments.max or nil,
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
	if slotNum then
		description.implicits, description.explicits = M.modLines(item)
		if item.runeModLines and #item.runeModLines > 0 then
			description.runeModifiers = modifierTexts(item, item.runeModLines)
		end
		if item.enchantModLines and #item.enchantModLines > 0 then
			description.enchantModifiers = modifierTexts(item, item.enchantModLines)
		end
		description.quality = item.quality
		description.itemLevel = item.itemLevel
		description.corrupted = item.corrupted
		description.mirrored = item.mirrored
		description.synthesised = item.synthesised
		description.influences = tooltipInfluences(item)
		description.sockets = #tooltipSockets > 0 and tooltipSockets or nil
		description.properties = tooltipProperties(item, slotNum)
		description.rollLines = describeRollLines(item)
	end
	return description
end

return M
