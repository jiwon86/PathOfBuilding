-- PoB2's Item:ParseRaw resolves both XML items and pasted items through
-- itemBasesByName. Like Superior, Exceptional decorates the base name.
-- Quality, sockets and modifiers still come entirely from the item's lines.
local M = { }

function M.install()
	local bases = data.itemBasesByName
	assert(not getmetatable(bases), "unexpected PoB2 item base name lookup")
	-- Real names take priority. Keep aliases out of the magic-item substring
	-- search and let PoB choose among all candidates (including hidden bases).
	setmetatable(bases, {
		__index = function(names, name)
			local base = type(name) == "string" and name:match("^Exceptional (.+)$")
			if not base then return end
			local candidates = rawget(names, base)
			if candidates then return candidates end
			-- ParseRaw strips Superior only at the start of the original base line.
			local plain = base:match("^Superior (.+)$")
			if plain then return rawget(names, plain) end
		end,
	})

	-- For normal/magic names ParseRaw may instead find a shorter base inside
	-- the name. A rune prefix directly before that match is part of the base,
	-- never a magic affix. Report the same missing base as for a rare item.
	local item = getmetatable(new("Item"):Item())
	local parseRaw = item.ParseRaw
	function item:ParseRaw(...)
		parseRaw(self, ...)
		if self.base and self.namePrefix ~= "" and (self.rarity == "NORMAL" or self.rarity == "MAGIC") then
			local prefix = (" " .. self.namePrefix):match("^.* (%S+ )$")
			if prefix and itemLib.getRuneforgedPrefix(prefix) then
				self.base, self.baseName = nil, nil
			end
		end
	end
end

return M
