-- pob_ai engine bridge: normal, magic and rare items made from a base and affixes.
--
-- This follows PoB's own "Craft item" dialog (makeItem in ItemsTab:CraftItem) and the affix dropdowns
-- of its item editor (ItemsTab:UpdateAffixControl), so an item made here is one a user could have
-- made by hand in the app. A craft spec is
--   { "base": "<base name as craft.bases lists it>", "rarity": "NORMAL"|"MAGIC"|"RARE"?, "name": "<rare title>"?,
--     "prefixes": [ { "mod": "<mod id>", "range": 0..1 }? ... ], "suffixes": [ ... ] }
-- Omitting rarity selects the highest rarity the base supports, as in the dialog.
local support = require("pob_ai.support")
local configspec = require("pob_ai.configspec")
local passives = require("pob_ai.passives")

local M = { }

function M.weaponForm(base)
	if base.type == "Shield" then return "shield" end
	if base.type == "Quiver" then return "quiver" end
	if not base.weapon then return nil end
	if base.type == "Bow" then return "bow" end
	if base.type == "Wand" then return "wand" end
	return data.weaponTypeInfo[base.type].oneHand and "one-hand" or "two-hand"
end

--- How many rune sockets Artificer's Orbs give a Path of Exile 2 item of the base in the game:
--- two on body armour and two-handed items, one on any other item that takes rune sockets, nil on
--- the rest and in Path of Exile 1. PoB2's editor allows two more (`socketLimit`), which only
--- corruption adds.
function M.runeSockets(base)
	if not (support.isPoE2 and base.socketLimit and base.socketLimit > 0) then return nil end
	return (base.type == "Body Armour" or base.tags.twohand) and 2 or 1
end

-- Affix type to the item field that holds the chosen affixes of that type, prefixes first.
local AFFIX_LISTS = { { type = "Prefix", field = "prefixes" }, { type = "Suffix", field = "suffixes" } }
-- These have no quality (makeItem).
local NO_QUALITY = { Amulet = true, Belt = true, Jewel = true, Quiver = true, Ring = true, Graft = true, ["Prospero's Coin"] = true }

local function isCraftable(base)
	-- Tinctures and charms, magic only like flasks, are not made here.
	return not base.hidden and not base.tincture and not (base.type == "Jewel" and base.subType == "Charm")
end

-- ItemsTab:CraftItem's makeItem caps the selected rarity for these bases.
local NORMAL_ONLY = support.array({ "NORMAL" })
local UP_TO_MAGIC = support.array({ "NORMAL", "MAGIC" })
local UP_TO_RARE = support.array({ "NORMAL", "MAGIC", "RARE" })
local function allowedRarities(base)
	if base.type == "Viscera" or base.type == "Transcendent Limb" then return NORMAL_ONLY end
	if base.flask or base.charm or base.type == "Charm" or base.type == "Prospero's Coin" then return UP_TO_MAGIC end
	return UP_TO_RARE
end

-- The bases the craft dialog offers (Data.lua itemBaseLists), by the name it lists each under, which a
-- craft spec's base takes. PoB1 keys its bases by that name, as "Two-Stone Ring (Fire/Lightning)". PoB2
-- keys them by GGG's base type id and keeps the display name on the base; where bases a user can pick
-- share a display name, the dialog lists each with what sets it apart, as
-- "Two-Stone Ring (+(12-16)% to Fire and Cold Resistances)", and an item made of one records its id
-- ("Base Type Id", Item:BuildRaw), so the base survives a save.
local catalogues = setmetatable({ }, { __mode = "k" })
local function catalogue()
	local listed = catalogues[data.itemBases]
	if listed then return listed end
	listed = { byName = { }, nameOf = { } }
	for _, entries in pairs(data.itemBaseLists) do
		for _, entry in ipairs(entries) do
			local name = data.itemBasesByName and entry.label or entry.name
			listed.byName[name] = entry.base
			listed.nameOf[entry.base] = name
		end
	end
	catalogues[data.itemBases] = listed
	return listed
end

--- The base name an item made of the base carries: PoB2 keeps it on the base, PoB1 keys the base by it.
local function itemBaseName(name, base)
	return base.name or name
end

--- Every base the craft dialog offers, by the name it lists the base under (read only).
function M.offered()
	return catalogue().byName
end
M.itemBaseName = itemBaseName

--- The name craft.bases lists the base under, or nil for a base not made here.
function M.listedName(base)
	local name = base and catalogue().nameOf[base]
	return name and isCraftable(base) and name or nil
end

--- Refuses a name the craft dialog does not list. A display name that several PoB2 bases share is
--- refused with the names the dialog lists them under, rather than made into one of them.
local function refuseBase(name)
	local listed = { }
	for _, base in ipairs(data.itemBasesByName and data.itemBasesByName[name] or { }) do
		local label = M.listedName(base)
		if label then listed[#listed + 1] = label end
	end
	if #listed > 1 then
		table.sort(listed)
		support.fail("invalid_item", "'" .. name .. "' is the name of " .. #listed .. " bases; give the one to make as craft.bases lists it: " .. table.concat(listed, "; "))
	end
	support.fail("invalid_item", "Path of Building has no craftable base named '" .. tostring(name) .. "'")
end

-- The craft dialog emits the same starting item for every unnamed craft of a base and rarity.
-- Retain the text only. Parse a fresh native Item for every candidate.
local blankText = { NORMAL = { }, MAGIC = { }, RARE = { } }
--- An empty item of the base listed as `name`, carrying the base's implicits.
local function blank(name, title, rarity)
	local base = catalogue().byName[name]
	if not base or not isCraftable(base) then
		refuseBase(name)
	end
	local baseName = itemBaseName(name, base)
	local allowed = allowedRarities(base)
	rarity = rarity or allowed[#allowed]
	if not blankText[rarity] then
		support.fail("invalid_argument", "rarity must be NORMAL, MAGIC or RARE")
	end
	if not isValueInArray(allowed, rarity) then
		support.fail("invalid_item", name .. " cannot be made " .. rarity)
	end
	if title then
		if rarity ~= "RARE" then
			support.fail("invalid_argument", "only a rare item can have a name of its own")
		end
		if not title:match("%S") or title:match("%c") then
			support.fail("invalid_argument", "name must be nonblank and contain no control characters")
		end
	end
	local item = new("Item"):Item()
	if not title and blankText[rarity][name] then
		item:ParseRaw(blankText[rarity][name])
		return item
	end
	item.name = baseName
	item.base = base
	item.baseName = baseName
	item.buffModLines = { }
	item.runeModLines = { }
	item.enchantModLines = { }
	item.classRequirementModLines = { }
	item.scourgeModLines = { }
	item.implicitModLines = { }
	item.explicitModLines = { }
	item.crucibleModLines = { }
	item.quality = not NO_QUALITY[base.type] and 0 or nil
	item.crafted = rarity ~= "NORMAL"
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
	local raw = item:BuildRaw()
	item:ParseRaw(raw)
	if rarity ~= "NORMAL" and (not item.crafted or not item.affixes) then
		support.fail("invalid_item", "Path of Building has no affixes for " .. name)
	end
	if not title then blankText[rarity][name] = raw end
	return item
end

local function limit(item, field)
	-- Normal items can still have implicit changes to a side's limit (e.g. Helical Ring).
	if item.rarity == "NORMAL" then return 0 end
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

local function isDelveMod(item, mod)
	return item.CheckIfModIsDelve ~= nil and item:CheckIfModIsDelve(mod)
end

local function modAllowed(item, mod, extraTags)
	if item.CanHaveMod then
		return item:CanHaveMod(mod, extraTags)
	end
	return item:GetModSpawnWeight(mod, extraTags) > 0
end

local function canRoll(item, mod, extraTags)
	if item.clusterJewel and item.clusterJewelSkill then
		extraTags[item.clusterJewel.skills[item.clusterJewelSkill].tag] = true
	end
	return not isDelveMod(item, mod) and modAllowed(item, mod, extraTags)
end

local unavailable = { affliction_strength = true, affliction_dexterity = true, affliction_intelligence = true }

local function setCluster(item, spec)
	if type(spec) ~= "table" or not item.clusterJewel then
		support.fail("invalid_item", "cluster requires a cluster jewel base and enchant")
	end
	local base = item.clusterJewel
	local id = support.required(spec, "skill", "string")
	local nodes = support.integer(support.optional(spec, "nodes", "number", base.minNodes), "cluster node count")
	local skill = base.skills[id]
	if not skill or unavailable[id] or nodes < base.minNodes or nodes > base.maxNodes then
		support.fail("invalid_item", "invalid enchant or passive count for " .. item.baseName)
	end
	item.clusterJewelSkill, item.clusterJewelNodeCount = id, nodes
	item.enchantModLines = { { crafted = true, line = "Adds " .. nodes .. " Passive Skills" } }
	local sockets = base.size == "Large" and "2 Added Passive Skills are Jewel Sockets" or base.size == "Medium" and "1 Added Passive Skill is a Jewel Socket"
	if sockets then table.insert(item.enchantModLines, { crafted = true, line = sockets }) end
	for _, line in ipairs(skill.enchant) do
		table.insert(item.enchantModLines, { crafted = true, line = line })
	end
	item:BuildAndParseRaw()
end

local function previewable(lines)
	for _, line in ipairs(lines) do
		local _, parsed = configspec.customLine(line)
		if not parsed then return false end
	end
	return #lines > 0
end

function M.clusterOptions(baseName)
	local item = blank(baseName)
	local base = item.clusterJewel
	if not base then support.fail("invalid_item", baseName .. " is not a cluster jewel") end
	local skills = support.array()
	local tree = build.spec.tree
	for id, skill in pairs(base.skills) do
		if not unavailable[id] then
			local notables = support.array()
			local small = support.array()
			local tags = { [skill.tag] = true }
			for modId, mod in pairs(item.affixes) do
				local name = mod[1] and mod[1]:match("^1 Added Passive Skill is (.+)$")
				local node = name and tree.clusterNodeMap[name]
				if node and modAllowed(item, mod, tags) and not isDelveMod(item, mod) then
					notables[#notables + 1] = { id = modId, name = name, type = mod.type, group = mod.group,
						level = mod.level, stats = support.array({ unpack(node.sd) }),
						unsupported = #passives.unsupportedLines(node) > 0, previewable = previewable(node.sd) }
				elseif not name and mod[1] and mod[1]:match("^Added Small Passive Skills")
					and modAllowed(item, mod, tags) and not isDelveMod(item, mod) then
					local stats, effect = support.array(), nil
					for _, line in ipairs(mod) do
						local rolled = itemLib.applyRange(line, 1)
						local stat = rolled:match("^Added Small Passive Skills also grant: (.+)$")
						if stat then stats[#stats + 1] = stat end
						effect = effect or tonumber(rolled:match("^Added Small Passive Skills have (%d+)%% increased Effect$"))
					end
					if effect or #stats == #mod then
						small[#small + 1] = { id = modId, type = mod.type, group = mod.group, level = mod.level,
							stats = stats, effect = effect, previewable = effect ~= nil or previewable(stats) }
					end
				end
			end
			table.sort(notables, function(a, b) return a.id < b.id end)
			table.sort(small, function(a, b) return a.id < b.id end)
			skills[#skills + 1] = { id = id, name = skill.name, stats = support.array({ unpack(skill.stats) }),
				previewable = previewable(skill.stats), notables = notables, smallAffixes = small }
		end
	end
	table.sort(skills, function(a, b) return a.id < b.id end)
	return { base = baseName, size = base.size, minNodes = base.minNodes, maxNodes = base.maxNodes, skills = skills }
end

local eldritchBases = { Helmet = true, ["Body Armour"] = true, Gloves = true, Boots = true }
local eldritchKinds = { exarch = "cleansing", eater = "tangle" }
local modelled = { }

local function supported(mod)
	if modelled[mod] == nil then
		modelled[mod] = true
		for _, line in ipairs(mod) do
			local parsed, extra = modLib.parseMod(itemLib.applyRange(line, 0.5))
			if not parsed or extra then modelled[mod] = false; break end
		end
	end
	return modelled[mod]
end

local function addLines(lines, mod, entry, flag)
	local roll = support.optional(entry, "range", "number", 0.5)
	if roll < 0 or roll > 1 then support.fail("invalid_argument", "mod range must be between 0 and 1") end
	for _, line in ipairs(mod) do
		lines[#lines + 1] = { line = itemLib.applyRange(line, roll), modTags = mod.modTags, [flag] = true }
	end
end

local function levelAllows(item, mod)
	return not item.itemLevel or mod.level <= item.itemLevel
end

local function benchFits(item, mod, spec, exclude)
	if not mod or item.rarity ~= "RARE" or not levelAllows(item, mod) or not mod.types[item.type] or exclude[mod.group] then return false end
	local field = mod.type == "Prefix" and "prefixes" or "suffixes"
	return #(spec[field] or { }) < limit(item, field) and supported(mod)
end

local function eldritchFits(item, mod, kind)
	return mod and mod.type:lower() == kind and item.rarity == "RARE" and levelAllows(item, mod) and eldritchBases[item.type]
		and not (item.corrupted or item.mirrored) and item:GetModSpawnWeight(mod) > 0 and supported(mod)
end

local function flaskEnchants(item)
	if item.rarity == "MAGIC" and item.type == "Flask" and item.base.tags.utility_flask then
		return item.enchantments
	end
end

local function enhancements(item, spec, entries)
	local changed = false
	if spec.enchant then
		local orb = support.required(spec.enchant, "orb", "string")
		local mod = support.required(spec.enchant, "mod", "string")
		local enchants = flaskEnchants(item)
		local lines
		for _, candidate in ipairs(enchants and enchants[orb] or { }) do
			if candidate == mod then
				-- PoB의 '/'는 한 인챈트에 속한 효과와 대가를 나눈다.
				lines = { }
				for line in candidate:gmatch("[^/]+") do table.insert(lines, line) end
				break
			end
		end
		if not lines then support.fail("invalid_item", "unavailable flask enchant " .. mod .. " on " .. item.baseName) end
		addLines(item.enchantModLines, lines, spec.enchant, "crafted")
		changed = true
	end
	if spec.bench then
		local id = support.required(spec.bench, "mod", "string")
		local mod = data.masterMods and data.masterMods[tonumber(id)]
		if not benchFits(item, mod, spec, context(entries)) then
			support.fail("invalid_item", "unavailable bench craft " .. id .. " on " .. item.baseName)
		end
		addLines(item.explicitModLines, mod, spec.bench, "crafted")
		item.requirements.level = math.max(item.requirements.level or 0, math.floor(mod.level * 0.8))
		changed = true
	end
	if spec.exarch or spec.eater then
		-- 첫 엘드리치 암묵은 베이스 암묵을 대체한다. 두 영향력은 서로 유지한다.
		wipeTable(item.implicitModLines)
		for _, kind in ipairs({ "exarch", "eater" }) do
			local entry = spec[kind]
			if entry then
				local id = support.required(entry, "mod", "string")
				local mod = data.itemMods.Eldritch and data.itemMods.Eldritch[id]
				if not eldritchFits(item, mod, kind) then
					support.fail("invalid_item", "unavailable " .. kind .. " implicit " .. id .. " on " .. item.baseName)
				end
				addLines(item.implicitModLines, mod, entry, kind)
				item[eldritchKinds[kind]] = true
			end
		end
		changed = true
	end
	if changed then item:BuildAndParseRaw() end
end

--- Build the Item for a craft spec. Affixes the base cannot roll together are refused.
function M.create(spec)
	if type(spec) ~= "table" then
		support.fail("invalid_argument", "'craft' must be an object with a 'base'")
	end
	local item = blank(support.required(spec, "base", "string"), support.optional(spec, "name", "string"),
		support.optional(spec, "rarity", "string"))
	if spec.cluster then setCluster(item, spec.cluster) end
	local itemLevel = support.optional(spec, "itemLevel", "number")
	if itemLevel then
		if itemLevel % 1 ~= 0 or itemLevel < 1 or itemLevel > 100 then
			support.fail("invalid_argument", "itemLevel must be a whole number from 1 to 100")
		end
		item.itemLevel = itemLevel
	end
	for _, key in ipairs({ "bench", "exarch", "eater", "enchant" }) do
		if spec[key] ~= nil and type(spec[key]) ~= "table" then
			support.fail("invalid_argument", key .. " must be a modifier object")
		end
	end
	for _, kind in ipairs(AFFIX_LISTS) do
		local requested = support.list(spec, kind.field, true) or { }
		if (getmetatable(requested) or { }).__jsontype == "object" then
			support.fail("invalid_argument", kind.field .. " must be an array")
		end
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
			if not levelAllows(item, mod) then
				support.fail("invalid_item", modId .. " exceeds itemLevel")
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
	if item.rarity == "NORMAL" then
		if itemLevel then item:BuildAndParseRaw() end
	else
		item:Craft()
	end
	enhancements(item, spec, entries)
	return item
end

-- The base's native modifier database fixes order and descriptions. Eligibility still
-- depends on the actual item, open affixes and tags at each crafting step.
local catalogues = { }
local function affixCatalogue(database)
	if catalogues[database] then return catalogues[database] end
	local list = { }
	for id, mod in pairs(database) do
		if mod.type == "Prefix" or mod.type == "Suffix" then
			list[#list + 1] = { id = id, type = mod.type, group = mod.group, level = mod.level,
				family = table.concat(mod.statOrder, ","), lines = support.array({ unpack(mod) }) }
		end
	end
	table.sort(list, function(a, b)
		if a.type ~= b.type then return a.type < b.type end
		if a.family ~= b.family then return a.family < b.family end
		if a.level ~= b.level then return a.level < b.level end
		return a.id < b.id
	end)
	catalogues[database] = list
	return list
end

--- The affixes that can still be added to a crafted item, and how many slots of each type are open.
--- Tiers of one modifier share a `family`; a higher `level` is a higher tier.
function M.available(item, spec, bench, eldritchTier)
	local entries = chosen(item)
	local excludeGroups, extraTags = context(entries)
	local benchMod = spec.bench and data.masterMods[tonumber(spec.bench.mod)]
	if benchMod then excludeGroups[benchMod.group] = true end
	local open, counts = { }, support.object()
	for _, kind in ipairs(AFFIX_LISTS) do
		local used = benchMod and benchMod.type == kind.type and 1 or 0
		for _, entry in ipairs(entries) do
			if entry.field == kind.field then
				used = used + 1
			end
		end
		open[kind.type] = limit(item, kind.field) - used
		counts[kind.field] = { limit = limit(item, kind.field), used = used }
	end

	local affixes = support.array()
	if open.Prefix > 0 or open.Suffix > 0 then
		for _, entry in ipairs(affixCatalogue(item.affixes)) do
			local mod = item.affixes[entry.id]
			if open[mod.type] > 0 and levelAllows(item, mod) and not (mod.group and excludeGroups[mod.group]) and canRoll(item, mod, extraTags) then
				affixes[#affixes + 1] = entry
			end
		end
	end
	counts.affixes = affixes
	if not spec.enchant then counts.enchants = flaskEnchants(item) end
	if bench or eldritchTier then
		local extra = support.array()
		local function add(id, mod, kind)
			extra[#extra + 1] = { id = id, kind = kind, type = mod.type, level = mod.level,
				family = table.concat(mod.statOrder, ","), group = mod.group, lines = support.array({ unpack(mod) }) }
		end
		if bench and not spec.bench and item.rarity == "RARE" and data.masterMods then
			for index, mod in ipairs(data.masterMods) do
				if benchFits(item, mod, spec, excludeGroups) then add(tostring(index), mod, "bench") end
			end
		end
		if eldritchTier and eldritchBases[item.type] and data.itemMods.Eldritch then
			local tierTag = "no_tier_" .. eldritchTier .. "_eldritch_implicit"
			for id, mod in pairs(data.itemMods.Eldritch) do
				local kind = mod.type:lower()
				if not spec[kind] and mod.weightKey[1] == tierTag and eldritchFits(item, mod, kind) then
					add(id, mod, kind)
				end
			end
		end
		table.sort(extra, function(a, b) return a.id < b.id end)
		counts.enhancements = extra
	end
	return counts
end

--- The bases that fit this slot, with the default and allowed rarities for each.
function M.bases(slotName)
	local bases = support.array()
	for name, base in pairs(catalogue().byName) do
		local baseName = itemBaseName(name, base)
		-- IsItemValidForSlot reads no more of an item than this (PoB2 flask slot checks baseName).
		local probe = { type = base.type, base = base, baseName = baseName, clusterJewel = data.clusterJewels and data.clusterJewels.jewels[baseName] }
		if isCraftable(base) and build.itemsTab:IsItemValidForSlot(probe, slotName) then
			local allowed = allowedRarities(base)
			local implicit = support.array()
			local scalesAffixes
			for line in (base.implicit or ""):gmatch("[^\n]+") do
				implicit[#implicit + 1] = line
				local lower = line:lower()
				if lower:match("prefix modifiers? allowed") or lower:match("suffix modifiers? allowed")
					or lower:match("modifier magnitudes") then scalesAffixes = true end
			end
			bases[#bases + 1] = {
				name = name,
				baseName = baseName,
				type = base.type,
				weaponForm = M.weaponForm(base),
				runeSockets = M.runeSockets(base),
				subType = base.subType,
				rarity = allowed[#allowed],
				allowedRarities = allowed,
				implicit = implicit,
				scalesAffixes = scalesAffixes,
				utilityFlask = base.tags and base.tags.utility_flask or nil,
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
