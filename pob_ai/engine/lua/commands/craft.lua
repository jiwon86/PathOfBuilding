-- pob_ai engine bridge commands: craft.*
-- Bases for a slot and the affixes a crafted item can still take.
-- The items themselves are given to items.equip and calc.what_if as { "craft": {...} }.
local support = require("pob_ai.support")
local itemspec = require("pob_ai.itemspec")
local crafting = require("pob_ai.crafting")

local commands = { }

commands["craft.cluster_options"] = function(params)
	support.requireBuild()
	return crafting.clusterOptions(support.required(params, "base", "string"))
end

--- Craftable bases for `slot`, with their allowed rarities, implicits and requirements.
commands["craft.bases"] = function(params)
	support.requireBuild()
	local slot = itemspec.slot(support.required(params, "slot", "string"))
	return support.object({ bases = crafting.bases(slot.slotName) })
end

--- The affixes that `craft` (see crafting.lua) can still take, and how many slots are open.
commands["craft.affixes"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local slotName = support.optional(params, "slot", "string")
	local slot = slotName and itemspec.slot(slotName)
	local item = crafting.create(params.craft)
	if slot and not itemsTab:IsItemValidForSlot(item, slotName) then
		support.fail("invalid_slot", "a " .. tostring(item.type) .. " (" .. item.name .. ") cannot go into the " .. slotName .. " slot")
	end
	local tier = support.optional(params, "eldritchTier", "number")
	if tier and (tier < 1 or tier > 6 or tier % 1 ~= 0) then
		support.fail("invalid_argument", "eldritchTier must be a whole number from 1 to 6")
	end
	local available = crafting.available(item, params.craft, support.optional(params, "bench", "boolean", false), tier)
	available.item = itemspec.describe(item, slot and (slot.slotNum or 1))
	return available
end

-- 같은 접사 단계에서 여러 베이스를 한 번의 왕복으로 읽는다.
commands["craft.affix_pools"] = function(params)
	local pools = support.array()
	for i, craft in ipairs(support.list(params, "crafts")) do
		pools[i] = commands["craft.affixes"]({ craft = craft, bench = params.bench, eldritchTier = params.eldritchTier })
	end
	return pools
end

-- PoE2 아이템(슬롯·베이스·유니크·raw·craft)에 합법적으로 장착 가능한 룬/소울코어와 소켓 상한을 조회한다.
commands["craft.runes"] = function(params)
	local itemsTab = support.requireBuild().itemsTab
	local slotName = support.optional(params, "slot", "string")
	local baseName = support.optional(params, "base", "string")
	local item
	if slotName then
		local slot = itemspec.slot(slotName)
		item = slot.selItemId ~= 0 and itemsTab.items[slot.selItemId] or nil
		if not item then
			return support.object({ sockets = 0, runes = support.array() })
		end
	elseif baseName then
		item = crafting.create({ base = baseName })
	else
		item = itemspec.create(params)
	end
	return support.object(itemspec.validRunes(item))
end

return commands
