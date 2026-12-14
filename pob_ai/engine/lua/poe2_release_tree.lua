-- The release graph gains missing fields incrementally. Keep every native
-- value (including an explicit false) and complete only missing node fields.
local M = { }
local version = "1_0"

local function completeNodes(nodes)
	for field, values in pairs(require("pob_ai.data.poe2_1_0")) do
		for id, value in pairs(values) do
			local node = assert(nodes[id], "PoE 2 1.0 " .. field .. " references missing node " .. id)
			if node[field] == nil then node[field] = value end
		end
	end
end

-- PoB2 v0.26.0's 1_0 tree lacks the Kalguuran and Abyss jewel ring sprites.
-- Guard only those draws in drawJewelRadius, keeping native lookups and calculations.
local function loadTreeView(path)
	local file = assert(io.open(path, "rb"))
	local source = file:read("*a")
	file:close()
	source = source:gsub("\r\n", "\n")
	local draw1 = "self:DrawImageRotated(circle1.handle, scrX, scrY, outerSize * 2, outerSize * 2, -0.7, circle1)"
	local draw2 = "self:DrawImageRotated(circle2.handle, scrX, scrY, outerSize * 2, outerSize * 2, 0.7, circle2)"
	local indent = "\n\t\t\t"
	local anchor = draw1 .. indent .. draw2
	local first, last = source:find(anchor, 1, true)
	if not first or source:find(anchor, first + 1, true) then
		error("PoE 2 jewel ring patch anchor mismatch: " .. path, 0)
	end
	local guard = 'if tree.treeVersion ~= "' .. version .. '" or '
	local draws = guard .. "circle1 ~= nil then " .. draw1 .. " end" .. indent
		.. guard .. "circle2 ~= nil then " .. draw2 .. " end"
	return assert(loadstring(source:sub(1, first - 1) .. draws .. source:sub(last + 1), "@" .. path))
end

function M.boot(headless)
	local nativeLoadfile = loadfile
	local treePath = "TreeData/" .. version .. "/tree.lua"
	loadfile = function(path, ...)
		if path == "Classes/PassiveTreeView.lua" and latestTreeVersion == version then
			return loadTreeView(path)
		end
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
