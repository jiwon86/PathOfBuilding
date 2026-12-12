-- PoB2's ConfigTab and the bridge share the same option list. Extend it before
-- the first build so native controls, config sets and XML all use these keys.
local M = { }

local function boon(var, label, tooltip)
	return {
		var = var,
		label = label,
		type = "check",
		defaultState = false,
		tooltip = tooltip,
		-- Follow Modules/ConfigOptions.questModsRewards for each stat line.
		apply = function(_, modList)
			for line in tooltip:gmatch("[^\n]+") do
				local mods, extra = modLib.parseMod(line)
				assert(mods and not extra, "PoB2 cannot parse " .. label .. " reward: " .. line)
				for _, mod in ipairs(mods) do
					modList:AddMod(modLib.setSource(mod, "Quest:" .. label))
				end
			end
		end,
	}
end

function M.install()
	local options = require("Modules.ConfigOptions")
	local last
	for index, option in ipairs(options) do
		if last and option.section then break end
		if last or option.section == "Quest Rewards" then last = index end
	end
	assert(last, "PoB2 has no Quest Rewards configuration section")
	table.insert(options, last + 1, boon("questPoe2VoranasBoon", "Vorana's Boon", "+5% to all Elemental Resistances"))
	table.insert(options, last + 2, boon("questPoe2UhtredsBoon", "Uhtred's Boon", "+10 to Spirit"))
	table.insert(options, last + 3, boon("questPoe2MedvedsBoon", "Medved's Boon", "5% increased maximum Life\n5% increased maximum Mana"))
end

return M
