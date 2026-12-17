-- pob_ai engine bridge commands: db.*
-- 워커 점유 0 정적 도감(DB) 번들 빌드를 위해 PoB 원본 아이템·젬·장착물 데이터를 1회 일괄 추출한다.
local support = require("pob_ai.support")
local itemspec = require("pob_ai.itemspec")
local crafting = require("pob_ai.crafting")
local gems = require("pob_ai.gems")
local gemTooltip = require("pob_ai.gem_tooltip")

local commands = { }
local isPoE2 = support.isPoE2

-- 다중 변형 유니크 중 실체화할 최대 변형 개수(Watcher's Eye 등 조합형 대형 목록은 번들 비대화를 막기 위해 생략).
local MAX_MATERIALIZED_VARIANTS = 24
-- 젬 레벨 테이블에 포함할 최대 레벨 상한(PoE1/2 고레벨 스케일링 커버).
local MAX_LEVEL_TABLE_LEVEL = 30

-- 추출 실패 메시지는 매니페스트에 남기므로 스택 추적이 번들을 키우지 않게 이 길이에서 자른다.
local MAX_ERROR_MESSAGE = 400

-- 지금 PoB는 new("Item"):Item(raw)로 만들고 new()의 추가 인자를 거부한다. PoB2 0.15 이전 태그는 생성자를
-- newClass 인자로 받아 new("Item", raw)로만 만들 수 있다. 지난 패치 스냅샷을 옛 태그에서 추출하도록 둘 다 지원한다.
local function newItem(raw)
	local item = new("Item")
	if type(item.Item) == "function" then
		return item:Item(raw)
	end
	return new("Item", raw)
end

local function hasVariantGroups(item)
	if item.HasVariantGroups then return item:HasVariantGroups() end
	return item.usesVariantGroups
end

-- pcall로 건너뛴 항목을 조용히 버리지 않고 종류·이름·원인을 모아 빌더가 매니페스트에 기록하게 한다.
local function recordError(errors, kind, name, err)
	local message = tostring(err)
	if #message > MAX_ERROR_MESSAGE then
		message = message:sub(1, MAX_ERROR_MESSAGE)
	end
	errors[#errors + 1] = support.object({
		kind = kind,
		name = tostring(name or "?"),
		message = message,
	})
end

local function buildUniqueVariants(item, defaultInfo, errors)
	local variantList = item.variantList
	if not variantList or #variantList <= 1 then
		return nil
	end
	if hasVariantGroups(item) then
		return nil
	end
	local altSlots = itemspec.altVariants(item)
	if altSlots and altSlots > 0 then
		return nil
	end
	if #variantList > MAX_MATERIALIZED_VARIANTS then
		return nil
	end
	local baseRaw = defaultInfo.raw
	if type(baseRaw) ~= "string" or baseRaw == "" then
		return nil
	end
	local variants = support.array()
	for idx, label in ipairs(variantList) do
		if idx == item.variant then
			variants[#variants + 1] = support.object({
				index = idx,
				label = label,
				item = defaultInfo,
			})
		else
			local ok, variantInfo = pcall(function()
				local clone = newItem(baseRaw)
				clone.variant = idx
				clone:BuildAndParseRaw()
				local desc = itemspec.describe(clone, 1)
				itemspec.addEditDetails(clone, desc)
				return desc
			end)
			if ok and variantInfo then
				variants[#variants + 1] = support.object({
					index = idx,
					label = label,
					item = variantInfo,
				})
			elseif not ok then
				recordError(errors, "variant", (item.title or item.name or "?") .. " / " .. tostring(label), variantInfo)
			end
		end
	end
	if #variants <= 1 then
		return nil
	end
	return variants
end

local function buildNormalBaseItem(listedName, base)
	local baseName = crafting.itemBaseName(listedName, base)
	local item = newItem()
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
	item.rarity = "NORMAL"
	if base.implicit then
		local idx = 1
		for line in base.implicit:gmatch("[^\n]+") do
			local modList, extra = modLib.parseMod(line)
			table.insert(item.implicitModLines, {
				line = line,
				extra = extra,
				modList = modList or { },
				modTags = base.implicitModTypes and base.implicitModTypes[idx] or { },
			})
			idx = idx + 1
		end
	end
	local raw = item:BuildRaw()
	item:ParseRaw(raw)
	if not item.base then
		return nil
	end
	local info = itemspec.describe(item, 1)
	info.raw = itemspec.raw(item)
	info.implicits = info.implicits or support.array()
	info.explicits = info.explicits or support.array()
	return info
end

-- PoB2의 itemBaseLists에는 고유 전용 베이스가 빠진다. 클립보드 식별용으로만
-- 원본 ID 순서로 수집하며, 동명 변형을 구분하는 마지막 고정 속성까지 보존한다.
local function hiddenBaseIndex()
	local ids = { }
	for id, base in pairs(data.itemBases) do
		if base.hidden then
			ids[#ids + 1] = id
		end
	end
	table.sort(ids)
	local rows = support.array()
	for _, id in ipairs(ids) do
		local base = data.itemBases[id]
		local lines = support.array()
		for line in (base.implicit or ""):gmatch("[^\n]+") do
			-- Item:ParseRaw와 마찬가지로 {unscalable} 등의 내부 태그는 제외한다.
			lines[#lines + 1] = line:gsub("%b{}", "")
		end
		rows[#rows + 1] = support.object({
			baseName = crafting.itemBaseName(id, base),
			itemType = base.type,
			reqLevel = (base.req and base.req.level) or 0,
			summaryLines = lines,
		})
	end
	return rows
end

-- PoE1 ItemsTab:UpdateAffixControl의 미선택 상태. CanHaveMod가 대체 베이스와
-- 장막 전용 태그를 적용한다.
local function specialModPools(item)
	local rare = item.rareLikeUnique
	local pools = support.array()
	local function addPool(id, modType, limit)
		if limit == 0 then return end
		local options = support.array()
		for modId, mod in pairs(item.affixes) do
			if (not modType or mod.type == modType) and not item:CheckIfModIsDelve(mod) and item:CanHaveMod(mod) then
				options[#options + 1] = support.object({
					id = modId,
					label = assert(mod[1], "Missing modifier text: " .. modId),
					lines = support.array({ unpack(mod) }),
					tags = support.array({ unpack(mod.modTags or { }) }),
				})
			end
		end
		assert(#options > 0, "Empty modifier pool: " .. id)
		table.sort(options, function(a, b) return a.id < b.id end)
		pools[#pools + 1] = support.object({
			id = id,
			-- Cane은 장막 옵션 총 3개를 접두·접미 각각 최대 2개로 나눈다.
			slotRange = item.title == "Cane of Kulemak" and "1-2" or tostring(limit),
			options = options,
		})
	end
	if rare.ignoreModType then
		addPool("modifiers", nil, rare.prefixLimit)
	else
		addPool("prefix", "Prefix", rare.prefixLimit)
		addPool("suffix", "Suffix", rare.suffixLimit)
	end
	return pools
end

-- PoE2 Data/Uniques/Special/Generated.lua는 Loreweave의 첫 줄만 raw에 넣는다.
-- Variant 라벨에 추가된 공백만 제거하면 원본 Exclusive 모드 ID가 된다.
local function loreweaveVariantLines(item)
	local lines = support.object()
	for _, label in ipairs(item.variantList) do
		local id = "UniqueLoreweave" .. label:gsub(" ", "")
		local mod = assert(data.itemMods.Exclusive[id], "Missing Loreweave modifier: " .. id)
		if #mod > 1 then
			lines[label] = support.array({ unpack(mod) })
		end
	end
	return next(lines) and lines or nil
end

--- PoB 유니크 및 베이스 장비 전체 스냅샷을 결정적 순서로 추출한다.
commands["db.export_items"] = function()
	support.requireBuild()

	-- 1. 유니크 아이템 전체 수집 및 결정적 정렬
	local uniqueItems = { }
	for _, item in pairs(launch.main.uniqueDB.list) do
		uniqueItems[#uniqueItems + 1] = item
	end
	table.sort(uniqueItems, function(a, b)
		local ta, tb = a.title or a.name or "", b.title or b.name or ""
		if ta ~= tb then return ta < tb end
		local ba, bb = a.baseName or "", b.baseName or ""
		if ba ~= bb then return ba < bb end
		return (a.name or "") < (b.name or "")
	end)

	local errors = support.array()
	local uniques = support.array()
	for _, item in ipairs(uniqueItems) do
		local ok, row = pcall(function()
			local info = itemspec.describe(item, 1)
			itemspec.addEditDetails(item, info)
			local variants = buildUniqueVariants(item, info, errors)
			return support.object({
				kind = "unique",
				title = item.title or item.name,
				name = item.name,
				baseName = item.baseName,
				itemType = item.type,
				league = item.league,
				reqLevel = (item.requirements and item.requirements.level) or 0,
				variantCount = item.variantList and #item.variantList or 1,
				changesPassiveTree = itemspec.changesPassiveTree(item) or nil,
				item = info,
				variants = variants,
			})
		end)
		if ok and row then
			local extract, field
			-- 구버전은 rareLikeUnique 자체가 없고, Dread Captain's Cutlass는 일반 희귀 풀이다.
			if not isPoE2 and item.rareLikeUnique and item.affixes ~= data.itemMods.Explicit then
				extract, field = specialModPools, "specialModPools"
			elseif isPoE2 and item.title == "Loreweave" then
				extract, field = loreweaveVariantLines, "variantLines"
			end
			if extract then
				local success, result = pcall(extract, item)
				if success then
					row[field] = result
				else
					recordError(errors, field, row.title, result)
				end
			end
			uniques[#uniques + 1] = row
		elseif not ok then
			recordError(errors, "unique", item.title or item.name, row)
		end
	end

	-- 2. 베이스 장비 전체 수집(craft.bases 카탈로그 기준, 숨김 베이스 제외)
	local offered = crafting.offered()
	local baseNames = { }
	for listedName, base in pairs(offered) do
		if type(base) == "table" and not base.hidden then
			baseNames[#baseNames + 1] = listedName
		end
	end
	table.sort(baseNames)

	local bases = support.array()
	for _, listedName in ipairs(baseNames) do
		local base = offered[listedName]
		local ok, info = pcall(buildNormalBaseItem, listedName, base)
		if ok and info then
			local baseName = crafting.itemBaseName(listedName, base)
			bases[#bases + 1] = support.object({
				kind = "base",
				listedName = listedName,
				name = baseName,
				baseName = baseName,
				itemType = info.type or base.type,
				reqLevel = (info.requirements and info.requirements.level) or (base.req and base.req.level) or 0,
				item = info,
			})
		elseif not ok then
			recordError(errors, "base", listedName, info)
		end
	end

	return support.object({
		uniques = uniques,
		bases = bases,
		hiddenBases = isPoE2 and hiddenBaseIndex() or nil,
		errors = errors,
	})
end

local function hasQualityStats(gemData)
	local effect = gemData.grantedEffect
	if effect and ((effect.qualityStats and #effect.qualityStats > 0)
		or (effect.altQualityStats and #effect.altQualityStats > 0)) then
		return true
	end
	if gemData.secondaryGrantedEffect and ((gemData.secondaryGrantedEffect.qualityStats
		and #gemData.secondaryGrantedEffect.qualityStats > 0)
		or (gemData.secondaryGrantedEffect.altQualityStats
		and #gemData.secondaryGrantedEffect.altQualityStats > 0)) then
		return true
	end
	for _, extra in ipairs(gemData.additionalGrantedEffects or { }) do
		if (extra.qualityStats and #extra.qualityStats > 0)
			or (extra.altQualityStats and #extra.altQualityStats > 0) then
			return true
		end
	end
	return false
end

local function extractPrimaryStats(tooltip)
	local stats = support.array()
	if not tooltip or not tooltip.statSets or not tooltip.statSets[1] then
		return stats
	end
	for _, entry in ipairs(tooltip.statSets[1].stats or { }) do
		if type(entry.text) == "string" and entry.text ~= "" then
			stats[#stats + 1] = entry.text
		end
	end
	return stats
end

local function buildLevelRow(lvl, tt)
	local req = tt.requirements or { }
	local props = tt.properties or { }
	local firstSet = tt.statSets and tt.statSets[1] or nil
	return support.object({
		level = lvl,
		reqLevel = req.level,
		reqStr = req.str,
		reqDex = req.dex,
		reqInt = req.int,
		cost = props.cost,
		reservation = props.reservation,
		costMultiplier = props.costMultiplier,
		reservationMultiplier = props.reservationMultiplier,
		additionalReservation = props.additionalReservation,
		damageEffectiveness = props.damageEffectiveness,
		attackDamagePct = props.attackDamagePct or (firstSet and firstSet.attackDamagePct) or nil,
		attackSpeedPct = props.attackSpeedPct,
		critChance = props.critChance or (firstSet and firstSet.critChance) or nil,
		cooldown = props.cooldown,
		castTime = props.castTime,
		primaryStats = extractPrimaryStats(tt),
	})
end

--- PoB 스킬·보조 젬과 부여 스킬의 레벨별 수치와 네이티브 툴팁을 추출한다.
commands["db.export_gems"] = function()
	support.requireBuild()

	local list = { }
	for _, gemData in pairs(data.gems) do
		if gems.offered(gemData) and gemData.grantedEffect then
			list[#list + 1] = gemData
		end
	end
	-- PoE 1 전직·아이템 부여 스킬은 data.skills에만 있고 실제 스킬에도 hidden이 붙는다.
	-- 소켓 젬 목록을 변경하지 않고 DB 내보내기에서만 같은 정렬·레벨 처리 경로를 사용한다.
	if not isPoE2 then
		for effectId, effect in pairs(data.skills) do
			if (effect.fromTree or effect.fromItem) and not effect.support and not data.gemForSkill[effect]
				and type(effect.name) == "string" and effect.name:find("%S") and type(effect.levels) == "table" then
				list[#list + 1] = { id = effectId, name = effect.name, grantedEffect = effect, skillOnly = true }
			end
		end
	end
	table.sort(list, function(a, b)
		if a.name ~= b.name then return a.name < b.name end
		local aSup = a.grantedEffect.support and 1 or 0
		local bSup = b.grantedEffect.support and 1 or 0
		if aSup ~= bSup then return aSup < bSup end
		local aGranted = (a.grantedEffect.fromItem or a.grantedEffect.fromTree) and 1 or 0
		local bGranted = (b.grantedEffect.fromItem or b.grantedEffect.fromTree) and 1 or 0
		if aGranted ~= bGranted then return aGranted < bGranted end
		local aTier, bTier = a.Tier or 0, b.Tier or 0
		if aTier ~= bTier then return aTier > bTier end
		return tostring(a.id or "") < tostring(b.id or "")
	end)

	-- 동일 이름·유형의 일반 소켓 젬이 존재할 때만 아이템/트리 부여 중복 항목을 제외한다.
	local regularSeen = { }
	for _, gemData in ipairs(list) do
		local eff = gemData.grantedEffect
		if not (eff.fromItem or eff.fromTree) then
			regularSeen[gemData.name:lower() .. "|" .. (eff.support and "1" or "0")] = true
		end
	end

	local errors = support.array()
	local out = support.array()
	for _, gemData in ipairs(list) do
		local effect = gemData.grantedEffect
		local key = gemData.name:lower() .. "|" .. (effect.support and "1" or "0")
		local isGranted = (effect.fromItem or effect.fromTree) and true or false
		if not (isGranted and regularSeen[key]) then
			local ok, row = pcall(function()
				local validLevels = { }
				for lvl, levelData in pairs(effect.levels or { }) do
					if type(lvl) == "number" and lvl >= 1 and lvl == math.floor(lvl) and lvl <= 40
						and type(levelData) == "table" then
						validLevels[#validLevels + 1] = lvl
					end
				end
				table.sort(validLevels)
				if #validLevels == 0 then return nil end

				local maxTableCap = math.max(gemData.naturalMaxLevel or 20, MAX_LEVEL_TABLE_LEVEL)
				local tableLevels = { }
				for _, lvl in ipairs(validLevels) do
					-- 부여 스킬은 20·30·35처럼 특정 레벨에만 수치가 있어 유효한 행을 모두 보존한다.
					if gemData.skillOnly or lvl <= maxTableCap then
						tableLevels[#tableLevels + 1] = lvl
					end
				end
				if #tableLevels == 0 then tableLevels = { validLevels[1] } end

				local defaultLevel = gemData.naturalMaxLevel
				if not defaultLevel or not effect.levels[defaultLevel] then
					defaultLevel = tableLevels[#tableLevels]
				end

				-- 대표 툴팁 스냅샷 레벨(8개 이하이면 전체, 그 이상은 핵심 구간 + 최대/타락 레벨).
				local snapSet = { }
				if #tableLevels <= 8 then
					for _, lvl in ipairs(tableLevels) do snapSet[lvl] = true end
				else
					for _, cand in ipairs({ 1, 5, 10, 15, 20, 21, defaultLevel }) do
						if cand and effect.levels[cand] then
							snapSet[cand] = true
						end
					end
					if not next(snapSet) then snapSet[defaultLevel] = true end
				end
				local availableLevels = support.array()
				for lvl in pairs(snapSet) do availableLevels[#availableLevels + 1] = lvl end
				table.sort(availableLevels)

				-- DB 내보내기는 빈 빌드 기준이므로 PoE 2 젬링 리저네어 추가 퀄리티 미리보기를 항상 포함한다.
				local dbTooltipOpts = isPoE2 and { includeAltQualityPreview = true } or nil
				local function describeLevel(lvl, quality)
					-- PoB의 부여 스킬 인스턴스에는 gemData가 없어 소켓 젬의 요구 능력치가 붙지 않는다.
					return gemTooltip.describe({
						gemData = not gemData.skillOnly and gemData or nil,
						grantedEffect = effect,
						nameSpec = gemData.name,
						level = lvl,
						quality = quality,
					}, nil, dbTooltipOpts)
				end
				local levelTooltips = support.object()
				local levelTable = support.array()
				for _, lvl in ipairs(tableLevels) do
					local tt = describeLevel(lvl, 0)
					if tt then
						if snapSet[lvl] then
							levelTooltips[tostring(lvl)] = tt
						end
						levelTable[#levelTable + 1] = buildLevelRow(lvl, tt)
					end
				end

				local defaultTooltip = levelTooltips[tostring(defaultLevel)]
				if not defaultTooltip then
					defaultTooltip = describeLevel(defaultLevel, 0)
					if defaultTooltip then
						levelTooltips[tostring(defaultLevel)] = defaultTooltip
						if not snapSet[defaultLevel] then
							availableLevels[#availableLevels + 1] = defaultLevel
							table.sort(availableLevels)
						end
					end
				end
				if not defaultTooltip then return nil end

				-- 품질 효과가 있는 젬은 20% 품질 네이티브 툴팁 스냅샷도 함께 생성한다.
				local availableQualities = support.array({ 0 })
				local qualityTooltips = nil
				if hasQualityStats(gemData) then
					local q20Tooltips = support.object()
					for _, lvl in ipairs(availableLevels) do
						local tt20 = describeLevel(lvl, 20)
						if tt20 then
							q20Tooltips[tostring(lvl)] = tt20
						end
					end
					if next(q20Tooltips) then
						availableQualities = support.array({ 0, 20 })
						qualityTooltips = support.object({
							["0"] = levelTooltips,
							["20"] = q20Tooltips,
						})
					end
				end

				local tags = support.array()
				for tag, enabled in pairs(gemData.tags or { }) do
					if enabled == true then tags[#tags + 1] = tag end
				end
				table.sort(tags)

				local family = gemData.gemFamily or effect.gemFamily
				if type(family) == "string" then family = { family } end

				local firstLevel = effect.levels[tableLevels[1]] or { }
				return support.object({
					name = gemData.name,
					skillOnly = gemData.skillOnly,
					effectId = gemData.skillOnly and gemData.id or nil,
					support = effect.support == true,
					color = gems.socketColor(effect),
					tags = tags,
					tagString = type(gemData.tagString) == "string" and StripEscapes(gemData.tagString) or nil,
					tier = isPoE2 and gemData.Tier or nil,
					reqLevel = firstLevel.levelRequirement or 1,
					maxLevel = gemData.naturalMaxLevel,
					isLineage = effect.isLineage == true or nil,
					exceptional = gems.isExceptional(gemData) or nil,
					vaal = gemData.vaalGem == true or nil,
					gemFamily = type(family) == "table" and support.array({ unpack(family) }) or nil,
					fromItem = effect.fromItem == true or nil,
					fromTree = effect.fromTree == true or nil,
					defaultLevel = defaultLevel,
					defaultQuality = 0,
					availableLevels = availableLevels,
					availableQualities = availableQualities,
					tooltip = defaultTooltip,
					levelTable = levelTable,
					levelTooltips = levelTooltips,
					qualityTooltips = qualityTooltips,
				})
			end)
			if ok and row then
				out[#out + 1] = row
			elseif not ok then
				recordError(errors, "gem", gemData.name, row)
			end
		end
	end

	return support.object({ gems = out, errors = errors })
end

local RUNE_SLOT_RANK = {
	["weapon"] = 1,
	["martial weapon"] = 2,
	["caster"] = 3,
	["bow"] = 4,
	["crossbow"] = 5,
	["wand"] = 6,
	["staff"] = 7,
	["sceptre"] = 8,
	["shield"] = 9,
	["focus"] = 10,
	["quiver"] = 11,
	["armour"] = 12,
	["helmet"] = 13,
	["body armour"] = 14,
	["gloves"] = 15,
	["boots"] = 16,
	["amulet"] = 17,
	["ring"] = 18,
	["belt"] = 19,
}

local function normalizeRuneType(rawType)
	if rawType == "SoulCore" then return "Soul Core" end
	if type(rawType) == "string" and rawType ~= "" then return rawType end
	return "Rune"
end

local function runeKind(rawType)
	if rawType == "SoulCore" or rawType == "Soul Core" then return "soul_core" end
	if rawType == "Idol" then return "idol" end
	return "rune"
end

local function normalizeRuneLimit(rawLimit)
	if type(rawLimit) == "number" then
		return "Limited to: " .. tostring(rawLimit)
	end
	if type(rawLimit) == "string" and rawLimit ~= "" then
		return rawLimit
	end
	return nil
end

--- PoE 2 룬·영혼 핵·우상 또는 PoE 1 주얼(유니크·베이스) 목록과 상세를 추출한다.
commands["db.export_socketables"] = function()
	support.requireBuild()

	local errors = support.array()
	local entries = support.array()
	if isPoE2 and data.itemMods and data.itemMods.Runes then
		local names = { }
		for name, slotMap in pairs(data.itemMods.Runes) do
			if type(name) == "string" and type(slotMap) == "table" and name ~= "None" then
				names[#names + 1] = name
			end
		end
		table.sort(names)

		for _, name in ipairs(names) do
			local slotMap = data.itemMods.Runes[name]
			local slotKeys = { }
			for slotKey, entry in pairs(slotMap) do
				if type(slotKey) == "string" and type(entry) == "table" then
					slotKeys[#slotKeys + 1] = slotKey
				end
			end
			table.sort(slotKeys, function(a, b)
				local ra, rb = RUNE_SLOT_RANK[a] or 999, RUNE_SLOT_RANK[b] or 999
				if ra ~= rb then return ra < rb end
				return a < b
			end)
			if #slotKeys > 0 then
				local runeBySlot = support.object()
				local slotOrder = support.array()
				local primaryType = nil
				local minLevelReq = nil
				local summaryLine = nil
				for _, slotKey in ipairs(slotKeys) do
					local entry = slotMap[slotKey]
					local lines = support.array()
					for _, line in ipairs(entry) do
						if type(line) == "string" and line ~= "" then
							lines[#lines + 1] = line
						end
					end
					-- PoE2 ItemsTab과 동일하게 샤먼 결속(Bonded) 효과도 룬 설명 줄에 포함한다.
					if type(entry.bonded) == "table" then
						for _, line in ipairs(entry.bonded) do
							if type(line) == "string" and line ~= "" then
								lines[#lines + 1] = "Bonded: " .. line
							end
						end
					end
					local normType = normalizeRuneType(entry.type)
					primaryType = primaryType or normType
					local lvlReq = type(entry.levelReq) == "number" and entry.levelReq or 1
					if minLevelReq == nil or lvlReq < minLevelReq then
						minLevelReq = lvlReq
					end
					if not summaryLine and lines[1] then
						summaryLine = lines[1]
					end
					slotOrder[#slotOrder + 1] = slotKey
					runeBySlot[slotKey] = support.object({
						name = name,
						type = normType,
						lines = lines,
						levelReq = lvlReq,
						limit = normalizeRuneLimit(entry.limit),
						isSocketBound = entry.isSocketBound == true,
						canSocketInUniqueItems = entry.canSocketInUniqueItems == true,
						canSocketInJewellery = entry.canSocketInJewellery == true,
					})
				end
				entries[#entries + 1] = support.object({
					kind = runeKind(primaryType),
					name = name,
					reqLevel = minLevelReq or 1,
					slots = slotOrder,
					slotOrder = slotOrder,
					summaryLine = summaryLine,
					runeBySlot = runeBySlot,
				})
			end
		end
	else
		-- PoE 1: 주얼 유니크 및 주얼 베이스를 장착물(주얼) 탭으로 노출한다.
		local uniqueJewels = { }
		for _, item in pairs(launch.main.uniqueDB.list) do
			if item.type == "Jewel" then
				uniqueJewels[#uniqueJewels + 1] = item
			end
		end
		table.sort(uniqueJewels, function(a, b)
			local ta, tb = a.title or a.name or "", b.title or b.name or ""
			if ta ~= tb then return ta < tb end
			return (a.baseName or "") < (b.baseName or "")
		end)
		for _, item in ipairs(uniqueJewels) do
			local ok, info = pcall(function()
				local desc = itemspec.describe(item, 1)
				itemspec.addEditDetails(item, desc)
				return desc
			end)
			if ok and info then
				local firstLine = (info.explicits and info.explicits[1]) or (info.implicits and info.implicits[1]) or nil
				entries[#entries + 1] = support.object({
					kind = "jewel",
					subKind = "unique",
					name = item.title or item.name,
					baseName = item.baseName,
					reqLevel = (info.requirements and info.requirements.level) or 0,
					slots = support.array({ "Jewel Socket" }),
					summaryLine = firstLine,
					item = info,
				})
			elseif not ok then
				recordError(errors, "jewel", item.title or item.name, info)
			end
		end

		local offered = crafting.offered()
		local jewelBases = { }
		for listedName, base in pairs(offered) do
			if type(base) == "table" and not base.hidden and base.type == "Jewel" then
				jewelBases[#jewelBases + 1] = listedName
			end
		end
		table.sort(jewelBases)
		for _, listedName in ipairs(jewelBases) do
			local base = offered[listedName]
			local ok, info = pcall(buildNormalBaseItem, listedName, base)
			if ok and info then
				local baseName = crafting.itemBaseName(listedName, base)
				local firstLine = (info.implicits and info.implicits[1]) or nil
				entries[#entries + 1] = support.object({
					kind = "jewel",
					subKind = "base",
					listedName = listedName,
					name = baseName,
					baseName = baseName,
					reqLevel = (info.requirements and info.requirements.level) or 0,
					slots = support.array({ "Jewel Socket" }),
					summaryLine = firstLine,
					item = info,
				})
			elseif not ok then
				recordError(errors, "jewel base", listedName, info)
			end
		end
	end

	return support.object({ socketables = entries, errors = errors })
end

local AFFIX_SKIP_EQUIP_TYPES = {
	["Jewel"] = true,
	["Flask"] = true,
	["Charm"] = true,
	["Prospero's Coin"] = true,
	["Tincture"] = true,
	["Map"] = true,
	["Graft"] = true,
	["Fishing Rod"] = true,
	["Relic"] = true,
	["Waystone"] = true,
	["Tablet"] = true,
	["Rune"] = true,
	["Soul Core"] = true,
	["Idol"] = true,
	["Socketable"] = true,
	["Transcendent Limb"] = true,
	["Viscera"] = true,
	["None"] = true,
}

local AFFIX_DEFENCE_TAGS = {
	{ tag = "str_dex_int_armour", code = "ar_ev_es" },
	{ tag = "str_dex_armour", code = "ar_ev" },
	{ tag = "str_int_armour", code = "ar_es" },
	{ tag = "dex_int_armour", code = "ev_es" },
	{ tag = "str_armour", code = "ar" },
	{ tag = "dex_armour", code = "ev" },
	{ tag = "int_armour", code = "es" },
	{ tag = "ward_armour", code = "ward" },
	{ tag = "str_dex_shield", code = "ar_ev" },
	{ tag = "str_int_shield", code = "ar_es" },
	{ tag = "dex_int_shield", code = "ev_es" },
	{ tag = "str_shield", code = "ar" },
	{ tag = "dex_shield", code = "ev" },
	{ tag = "int_shield", code = "es" },
}

local AFFIX_JEWEL_SUBTYPES = {
	{ tag = "strjewel", code = "ruby" },
	{ tag = "dexjewel", code = "emerald" },
	{ tag = "intjewel", code = "sapphire" },
}

local function baseDefenceCode(itemType, tags)
	if itemType == "Jewel" then
		for _, entry in ipairs(AFFIX_JEWEL_SUBTYPES) do
			if tags[entry.tag] then
				return entry.code
			end
		end
		return nil
	end
	for _, entry in ipairs(AFFIX_DEFENCE_TAGS) do
		if tags[entry.tag] then
			return entry.code
		end
	end
	return nil
end

local function tagSignature(tags)
	local keys = { }
	for k, v in pairs(tags) do
		if v then
			keys[#keys + 1] = tostring(k)
		end
	end
	table.sort(keys)
	return table.concat(keys, ",")
end

local function evalModWeight(mod, tags)
	local wKey, wVal = mod.weightKey, mod.weightVal
	if type(wKey) ~= "table" or type(wVal) ~= "table" then
		return 0
	end
	for i = 1, #wKey do
		if tags[wKey[i]] then
			local w = tonumber(wVal[i]) or 0
			return w > 0 and w or 0
		end
	end
	return 0
end

local function sortedStringKeys(map)
	local out = { }
	for k in pairs(map) do
		out[#out + 1] = k
	end
	table.sort(out)
	return out
end

--- PoE 1 / PoE 2 장비·주얼·플라스크·부적·모독 어픽스 풀과 베이스 유형별 가중치를 추출한다.
commands["db.export_affixes"] = function()
	support.requireBuild()

	local errors = support.array()
	-- 풀별 대표 베이스 태그 프로파일을 중복 제거해 수집한다.
	local profilesByKind = {
		equipment = { },
		desecrated = { },
		jewel = { },
		flask = { },
		charm = { },
		coin = { },
	}
	local seenProfiles = {
		equipment = { },
		jewel = { },
		flask = { },
		charm = { },
		coin = { },
	}
	local allDefencesByType = { }
	local itemTypeSet = { }

	local function registerProfile(kind, itemType, tags)
		local defence = baseDefenceCode(itemType, tags)
		local sig = itemType .. "|" .. (defence or "") .. "|" .. tagSignature(tags)
		if seenProfiles[kind][sig] then
			return
		end
		seenProfiles[kind][sig] = true
		local profile = {
			itemType = itemType,
			defence = defence,
			tags = tags,
		}
		table.insert(profilesByKind[kind], profile)
		-- PoE 2 ModVeiled에는 장비와 주얼의 모독 옵션이 함께 들어 있다.
		if isPoE2 and (kind == "equipment" or kind == "jewel") then
			table.insert(profilesByKind.desecrated, profile)
		end
		itemTypeSet[itemType] = true
		if defence then
			allDefencesByType[itemType] = allDefencesByType[itemType] or { }
			allDefencesByType[itemType][defence] = true
		end
	end

	for _, base in pairs(data.itemBases or { }) do
		if type(base) == "table" and not base.hidden and type(base.type) == "string" and type(base.tags) == "table" then
			local tags = base.tags
			if base.type == "Jewel" then
				local isDiamond = tags.strjewel and tags.dexjewel and tags.intjewel
				if base.subType ~= "Abyss" and base.subType ~= "Charm" and base.subType ~= "Radius" and not isDiamond then
					registerProfile("jewel", "Jewel", tags)
				end
			elseif base.type == "Flask" or base.flask then
				registerProfile("flask", "Flask", tags)
			elseif base.type == "Charm" or base.charm then
				registerProfile("charm", "Charm", tags)
			elseif base.type == "Prospero's Coin" then
				registerProfile("coin", "Prospero's Coin", tags)
			elseif not AFFIX_SKIP_EQUIP_TYPES[base.type] and next(tags) ~= nil then
				local itemType = base.type
				if itemType == "Staff" and (base.subType == "Warstaff" or tags.warstaff) then
					itemType = isPoE2 and "Quarterstaff" or "Warstaff"
				end
				registerProfile("equipment", itemType, tags)
			end
		end
	end

	local pools
	if isPoE2 then
		pools = {
			{ name = "item", kind = "equipment", source = data.itemMods and data.itemMods.Item },
			{ name = "desecrated", kind = "desecrated", source = data.itemMods and data.itemMods.Desecrated },
			{ name = "jewel", kind = "jewel", source = data.itemMods and data.itemMods.Jewel },
			{ name = "flask", kind = "flask", source = data.itemMods and data.itemMods.Flask },
			{ name = "charm", kind = "charm", source = data.itemMods and data.itemMods.Charm },
			{ name = "coin", kind = "coin", source = data.itemMods and data.itemMods["Prospero's Coin"] },
		}
	else
		pools = {
			{ name = "item", kind = "equipment", source = data.itemMods and data.itemMods.Explicit },
			{ name = "jewel", kind = "jewel", source = data.itemMods and data.itemMods.Jewel },
			{ name = "flask", kind = "flask", source = data.itemMods and data.itemMods.Flask },
		}
	end

	local affixes = support.array()
	for _, pool in ipairs(pools) do
		local source = pool.source
		local profiles = profilesByKind[pool.kind]
		if type(source) == "table" and profiles and #profiles > 0 then
			local modIds = { }
			for modId, mod in pairs(source) do
				if type(modId) == "string" and type(mod) == "table" then
					if mod.type == "Prefix" or mod.type == "Suffix" then
						modIds[#modIds + 1] = modId
					end
				end
			end
			table.sort(modIds)

			for _, modId in ipairs(modIds) do
				local ok, row = pcall(function()
					local mod = source[modId]
					local stats = support.array()
					for _, line in ipairs(mod) do
						if type(line) == "string" and line ~= "" then
							stats[#stats + 1] = line
						end
					end
					if #stats == 0 then
						return nil
					end

					local weights = { }
					local matchedDefences = { }
					local possibleDefences = { }
					local hasAny = false
					for _, prof in ipairs(profiles) do
						local w = evalModWeight(mod, prof.tags)
						if w > 0 then
							hasAny = true
							local prev = weights[prof.itemType]
							if not prev or w > prev then
								weights[prof.itemType] = w
							end
							if prof.defence then
								matchedDefences[prof.defence] = true
							end
						end
					end
					if not hasAny then
						return nil
					end

					-- 매칭된 장비 유형들이 보유한 전체 방어/주얼 세부 유형과 비교해 제한이 있을 때만 기록한다.
					for itemType in pairs(weights) do
						local avail = allDefencesByType[itemType]
						if avail then
							for code in pairs(avail) do
								possibleDefences[code] = true
							end
						end
					end
					local defences = nil
					if next(possibleDefences) ~= nil and next(matchedDefences) ~= nil then
						local restricted = false
						for code in pairs(possibleDefences) do
							if not matchedDefences[code] then
								restricted = true
								break
							end
						end
						if restricted then
							defences = support.array(sortedStringKeys(matchedDefences))
						end
					end

					local tags = support.array()
					if type(mod.modTags) == "table" then
						local seenTag = { }
						for _, tag in ipairs(mod.modTags) do
							if type(tag) == "string" and tag ~= "" and not seenTag[tag] then
								seenTag[tag] = true
								tags[#tags + 1] = tag
							end
						end
					end

					return support.object({
						id = modId,
						pool = pool.name,
						type = mod.type,
						affix = type(mod.affix) == "string" and mod.affix or "",
						group = type(mod.group) == "string" and mod.group ~= "" and mod.group or modId,
						level = tonumber(mod.level) or 1,
						stats = stats,
						tags = tags,
						weights = support.object(weights),
						defences = defences,
					})
				end)
				if ok and row then
					affixes[#affixes + 1] = row
				elseif not ok then
					recordError(errors, "affix", modId, row)
				end
			end
		end
	end

	local itemTypes = support.array()
	for _, itemType in ipairs(sortedStringKeys(itemTypeSet)) do
		local defMap = allDefencesByType[itemType]
		itemTypes[#itemTypes + 1] = support.object({
			type = itemType,
			defences = defMap and support.array(sortedStringKeys(defMap)) or support.array(),
		})
	end

	return support.object({
		itemTypes = itemTypes,
		affixes = affixes,
		errors = errors,
	})
end

return commands
