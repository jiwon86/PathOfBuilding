-- pob_ai engine bridge commands: craft.*
-- What rare items can be made of: bases for a slot and the affixes a crafted item can still take.
-- The items themselves are given to items.equip and calc.what_if as { "craft": {...} }.
local support = require("pob_ai.support")
local itemspec = require("pob_ai.itemspec")
local crafting = require("pob_ai.crafting")

local commands = { }

--- The item bases a rare for `slot` can be made from, with their implicits and requirements.
commands["craft.bases"] = function(params)
	support.requireBuild()
	local slot = itemspec.slot(support.required(params, "slot", "string"))
	return support.object({ bases = crafting.bases(slot.slotName) })
end

--- The affixes that `craft` (see crafting.lua) can still take, and how many slots are open.
commands["craft.affixes"] = function(params)
	support.requireBuild()
	local item = crafting.create(params.craft)
	local available = crafting.available(item)
	available.item = itemspec.describe(item)
	return available
end

return commands
