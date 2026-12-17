-- Item:ParseRaw consumes both clipboard and XML text. Validate at the native
-- decision points, after PoB has unescaped lines and resolved the actual base.
local M = { }
local path = "Classes/Item.lua"

local function loadItem()
	local file = assert(io.open(path, "rb"))
	local source = file:read("*a")
	file:close()
	local function replace(anchor, replacement)
		local first, last = source:find(anchor, 1, true)
		if not first or source:find(anchor, first + 1, true) then
			error("PoE 2 item parser anchor mismatch: " .. anchor, 0)
		end
		source = source:sub(1, first - 1) .. replacement .. source:sub(last + 1)
	end

	-- Keep the original line numbers for diagnostics. Only the known input
	-- errors below become invalid_item. Other parser failures propagate.
	local function rejectBefore(anchor, condition, message)
		local guard = ('if %s then require("pob_ai.support").fail("invalid_item", %q) end '):format(condition, message)
		replace(anchor, guard .. anchor)
	end
	rejectBefore("local rarity = self.rawLines[l]:match", "not self.rawLines[l]", "missing item text after Item Class")
	rejectBefore("local modName = fullModName:match", "not fullModName", "incomplete advanced item modifier")
	rejectBefore("local spiritBase = self.base.spirit +", "not self.base.spirit", "item base has no local Spirit")
	rejectBefore("self.charmLimit = self.base.charmLimit +", "not self.base.charmLimit", "item base has no Charm Slots")
	-- The custom-name check compares text, including literal percent signs.
	replace("self.name:match(specName) and self.name:match(specVal)",
		"self.name:find(specName, 1, true) and self.name:find(specVal, 1, true)")
	return assert(loadstring(source, "@" .. path))
end

function M.boot(headless)
	local previous, loaded = loadfile, false
	loadfile = function(name, ...)
		if name == path then
			loaded = true
			return loadItem()
		end
		return previous(name, ...)
	end
	local ok, result = pcall(headless)
	loadfile = previous
	if not ok then error(result, 0) end
	assert(loaded, "PoE 2 did not load " .. path)
	return result
end

return M
