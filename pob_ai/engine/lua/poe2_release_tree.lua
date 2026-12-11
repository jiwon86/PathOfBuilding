-- PoB2 PR 2699 supplies the release graph but omits three entire node fields.
-- Retire the bridge when the pinned engine supplies them. A published native
-- field always takes precedence, including an explicit false.
local M = { }
local version = "1_0"

local function completeNodes(nodes)
	for field, values in pairs(require("pob_ai.data.poe2_1_0")) do
		local supplied = false
		for _, node in pairs(nodes) do
			if node[field] ~= nil then
				supplied = true
				break
			end
		end
		if not supplied then
			for id, value in pairs(values) do
				nodes[id][field] = value
			end
		end
	end
end

function M.boot(headless)
	local nativeLoadfile = loadfile
	local treePath = "TreeData/" .. version .. "/tree.lua"
	loadfile = function(path, ...)
		local chunk, err = nativeLoadfile(path, ...)
		if not chunk then return chunk, err end
		if path == treePath and latestTreeVersion == version then
			-- The native unique generator loads its own copy of the raw tree.
			return function(...)
				local tree = chunk(...)
				completeNodes(tree.nodes)
				return tree
			end
		elseif path == "Classes/PassiveTree.lua" then
			return function(...)
				chunk(...)
				-- PassiveTree reads the file directly. Supply the data before it
				-- derives recipe displays, modifier lists and socket behaviour.
				local class = common.classes.PassiveTree
				local process = class.ProcessNode
				class.ProcessNode = function(tree, node)
					if latestTreeVersion ~= version then
						class.ProcessNode = process
					elseif tree.treeVersion == version then
						completeNodes(tree.nodes)
						class.ProcessNode = process
					end
					return process(tree, node)
				end
			end
		end
		return chunk
	end
	headless()
	loadfile = nativeLoadfile
end

function M.completeWeapons(tree)
	-- Characters.datc64 gives both new classes a 606 ms attack interval.
	-- PoB represents this as a two-decimal attack rate.
	for name, maximum in pairs({ Duelist = 6, Shadow = 5 }) do
		local id = tree.classNameMap[name]
		if id and data.unarmedWeaponData[id] == nil then
			data.unarmedWeaponData[id] = {
				type = "None", AttackRate = 1.65, PhysicalMin = 2, PhysicalMax = maximum,
				CritChance = data.characterConstants.unarmed_base_critical_strike_chance / 100,
			}
		end
	end
end

return M
