-- pob_ai engine bridge commands: engine.*
local support = require("pob_ai.support")

local function count(tbl)
	local n = 0
	for _ in pairs(tbl) do
		n = n + 1
	end
	return n
end

local commands = { }

commands["engine.modifier_catalogue"] = require("pob_ai.catalogue").read

--- Versions and data volumes of the running engine.
commands["engine.info"] = function()
	local main = launch.main
	local game = tostring(liveTargetVersion or ""):match("^0_") and "poe2" or "poe1"
	return support.object({
		game = game,
		pobVersion = launch.versionNumber,
		devMode = launch.devMode == true,
		latestTreeVersion = latestTreeVersion,
		liveTargetVersion = liveTargetVersion,
		counts = support.object({
			uniques = count(main.uniqueDB.list),
			gems = count(data.gems),
			itemBases = count(data.itemBases),
			passiveNodes = count(main.tree[latestTreeVersion].nodes),
		}),
	})
end

return commands
