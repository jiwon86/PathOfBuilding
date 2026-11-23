-- pob_ai engine bridge: rare items, and magic flasks, made from a base and affixes.
--
-- This follows PoB's own "Craft item" dialog (makeItem in ItemsTab:CraftItem) and the affix dropdowns
-- of its item editor (ItemsTab:UpdateAffixControl), so an item made here is one a user could have
-- made by hand in the app. A craft spec is
--   { "base": "<base name>", "name": "<title>"?,
--     "prefixes": [ { "mod": "<mod id>", "range": 0..1 }? ... ], "suffixes": [ ... ] }
-- A flask is made magic, as the dialog makes it: one prefix, one suffix, and no name of its own.
local support = require("pob_ai.support")

local M = { }

-- Affix type to the item field that holds the chosen affixes of that type, prefixes first.
local AFFIX_LISTS = { { type = "Prefix", field = "prefixes" }, { type = "Suffix", field = "suffixes" } }
-- These have no quality (makeItem).
local NO_QUALITY = { Amulet = true, Belt = true, Jewel = true, Quiver = true, Ring = true, Graft = true }

local function isCraftable(base)
	-- Tinctures and charms, magic only like flasks, are not made here.
	return not base.hidden and not base.tincture and not (base.type == "Jewel" and base.subType == "Charm")
end

--- The rarity the dialog gives an item of the base: flasks cannot be rare.
local function rarityOf(base)
	return base.flask and "MAGIC" or "RARE"
end

--- An empty rare (or magic flask) of the base, carrying the base's implicits.
local function blank(baseName, title)
	local base = data.itemBases[baseName]
	if not base or not isCraftable(base) then
		support.fail("invalid_item", "Path of Building has no base named '" .. tostring(baseName) .. "' that a rare can be made from")
	end
	local rarity = rarityOf(base)
	if rarity == "MAGIC" and title then
		support.fail("invalid_argument", baseName .. " is made magic, and a magic item has no name of its own")
	end
	local item = new("Item"):Item()
	item.name = baseName
	item.base = base
	item.baseName = baseName
	item.buffModLines = { }
	item.enchantModLines = { }
	item.classRequirementModLines = { }
	item.scourgeModLines = { }
	item.implicitModLines = { }
	item.explicitModLines = { }
	item.crucibleModLines = { }
	item.quality = not NO_QUALITY[base.type] and 0 or nil
	item.crafted = true
	item.rarity = rarity
	item.title = rarity == "RARE" and (title or "New Item") or nil
	if base.implicit then
		local index = 1
		for line in base.implicit:gmatch("[^\n]+") do
			local modList, extra = modLib.parseMod(line)
			table.insert(item.implicitModLines, { line = line, extra = extra, modList = modList or { }, modTags = base.implicitModTypes and base.implicitModTypes[index] or { } })
			index = index + 1
		end
	end
	item:NormaliseQuality()
	item:BuildAndParseRaw()
	if not item.crafted or not item.affixes then
		support.fail("invalid_item", "Path of Building has no affixes for " .. baseName)
	end
	return item
end

local function limit(item, field)
	return item[field].limit or (item.affixLimit / 2)
end

--- The affixes the item carries: { field, index, mod } for every filled affix slot.
local function chosen(item)
	local entries = { }
	for _, kind in ipairs(AFFIX_LISTS) do
		for index = 1, limit(item, kind.field) do
			local affix = item[kind.field][index]
			local mod = affix and item.affixes[affix.modId]
			if mod then
				entries[#entries + 1] = { field = kind.field, index = index, mod = mod, modId = affix.modId }
			end
		end
	end
	return entries
end

--- What the other affixes rule out and bring along for one affix slot (ItemsTab:UpdateAffixControl):
--- a group may appear once, and the tags of the others can open up further mods.
local function context(entries, skip)
	local excludeGroups, extraTags = { }, { }
	for _, entry in ipairs(entries) do
		if entry ~= skip then
			if entry.mod.group then
				excludeGroups[entry.mod.group] = true
			end
			for _, tag in ipairs(entry.mod.tags or { }) do
				extraTags[tag] = true
			end
		end
	end
	return excludeGroups, extraTags
end

local function canRoll(item, mod, extraTags)
	return not item:CheckIfModIsDelve(mod) and item:CanHaveMod(mod, extraTags)
end

--- Build the Item for a craft spec. Affixes the base cannot roll together are refused.
function M.create(spec)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", "'craft' must be an object with a 'base'")
	end
	local item = blank(support.required(spec, "base", "string"), support.optional(spec, "name", "string"))
	for _, kind in ipairs(AFFIX_LISTS) do
		local requested = support.list(spec, kind.field, true) or { }
		if #requested > limit(item, kind.field) then
			support.fail("invalid_item", item.baseName .. " takes at most " .. limit(item, kind.field) .. " " .. kind.field)
		end
		for index, entry in ipairs(requested) do
			if type(entry) ~= "table" then
				support.fail("invalid_argument", "every affix must be an object with a 'mod'")
			end
			local modId = support.required(entry, "mod", "string")
			local mod = item.affixes[modId]
			if not mod or mod.type ~= kind.type then
				support.fail("invalid_item", "'" .. modId .. "' is not a " .. kind.type:lower() .. " of " .. item.baseName)
			end
			local range = support.optional(entry, "range", "number", 0.5)
			if range < 0 or range > 1 then
				support.fail("invalid_argument", "the range of affix '" .. modId .. "' must be between 0 and 1")
			end
			item[kind.field][index] = { modId = modId, range = range }
		end
	end

	local entries = chosen(item)
	for _, entry in ipairs(entries) do
		local excludeGroups, extraTags = context(entries, entry)
		if entry.mod.group and excludeGroups[entry.mod.group] then
			support.fail("invalid_item", "affix '" .. entry.modId .. "' shares its group (" .. entry.mod.group .. ") with another affix of the item")
		end
		if not canRoll(item, entry.mod, extraTags) then
			support.fail("invalid_item", "affix '" .. entry.modId .. "' cannot roll on " .. item.baseName)
		end
	end
	item:Craft()
	return item
end

--- The affixes that can still be added to a crafted item, and how many slots of each type are open.
--- Tiers of one modifier share a `family`; a higher `level` is a higher tier.
function M.available(item)
	local entries = chosen(item)
	local excludeGroups, extraTags = context(entries)
	local open, counts = { }, support.object()
	for _, kind in ipairs(AFFIX_LISTS) do
		local used = 0
		for _, entry in ipairs(entries) do
			if entry.field == kind.field then
				used = used + 1
			end
		end
		open[kind.type] = limit(item, kind.field) - used
		counts[kind.field] = { limit = limit(item, kind.field), used = used }
	end

	local affixes = support.array()
	for modId, mod in pairs(item.affixes) do
		if (open[mod.type] or 0) > 0 and not (mod.group and excludeGroups[mod.group]) and canRoll(item, mod, extraTags) then
			local lines = support.array()
			for index, line in ipairs(mod) do
				lines[index] = line
			end
			affixes[#affixes + 1] = {
				id = modId,
				type = mod.type,
				group = mod.group,
				level = mod.level,
				family = table.concat(mod.statOrder, ","),
				lines = lines,
			}
		end
	end
	table.sort(affixes, function(a, b)
		if a.type ~= b.type then
			return a.type < b.type
		elseif a.family ~= b.family then
			return a.family < b.family
		elseif a.level ~= b.level then
			return a.level < b.level
		end
		return a.id < b.id
	end)
	counts.affixes = affixes
	return counts
end

--- The bases an item for the slot can be made from: rares, and magic flasks for a flask slot.
function M.bases(slotName)
	local bases = support.array()
	for name, base in pairs(data.itemBases) do
		-- IsItemValidForSlot reads no more of an item than this.
		local probe = { type = base.type, base = base, clusterJewel = data.clusterJewels and data.clusterJewels.jewels[name] }
		if isCraftable(base) and build.itemsTab:IsItemValidForSlot(probe, slotName) then
			local implicit = support.array()
			for line in (base.implicit or ""):gmatch("[^\n]+") do
				implicit[#implicit + 1] = line
			end
			bases[#bases + 1] = {
				name = name,
				type = base.type,
				subType = base.subType,
				rarity = rarityOf(base),
				implicit = implicit,
				requirements = support.object({ level = base.req.level, str = base.req.str, dex = base.req.dex, int = base.req.int }),
			}
		end
	end
	table.sort(bases, function(a, b)
		return a.name < b.name
	end)
	return bases
end

return M
