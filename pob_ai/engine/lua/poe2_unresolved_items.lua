-- ItemsTab:Load skips items whose base is unknown. A newer rune base cannot
-- be simulated as the ordinary base, but its original XML must survive edits.
local M = { }

local function hasRuneBase(node)
	for _, raw in ipairs(node) do
		if type(raw) == "string" then
			for line in raw:gmatch("[^\r\n]+") do
				if line:match("^%s*%-%-%-") then break end
				for word in line:gmatch("%S+%s") do
					if itemLib.getRuneforgedPrefix(word) then return true end
				end
			end
		end
	end
end

local function rememberSlot(set, slot, missing)
	local entry = set and set[slot.attrib.name]
	local id = tonumber(slot.attrib.itemId)
	if type(entry) == "table" and missing[id] then
		-- Inactive sets can still refer to the discarded item. PoB may reuse
		-- its id on the very next edit, so keep the association separately.
		entry.selItemId = 0
		entry.unresolvedRuneItem = id
	end
end

local function rememberMissing(tab, xml)
	local missing = { }
	for _, node in ipairs(xml) do
		if node.elem == "Item" then
			local id = tonumber(node.attrib.id)
			if id and id > 0 and not tab.items[id] and hasRuneBase(node) then
				missing[id] = node
			end
		end
	end
	if not next(missing) then return end
	tab.unresolvedRuneItems = missing
	for _, node in ipairs(xml) do
		if node.elem == "ItemSet" then
			local set = tab.itemSets[tonumber(node.attrib.id)]
			for _, slot in ipairs(node) do
				if slot.elem == "Slot" then rememberSlot(set, slot, missing) end
			end
		elseif node.elem == "Slot" then
			rememberSlot(tab.activeItemSet, node, missing)
		end
	end
end

local function saveMissing(tab, xml)
	local ids, free = { }, 1
	for id, original in pairs(tab.unresolvedRuneItems) do
		local node = original
		if tab.items[id] then
			while tab.items[free] or tab.unresolvedRuneItems[free] do free = free + 1 end
			node = copyTable(original, true)
			node.attrib = copyTable(original.attrib)
			node.attrib.id = tostring(free)
			free = free + 1
		end
		ids[id] = node.attrib.id
		table.insert(xml, node)
	end
	for _, node in ipairs(xml) do
		if node.elem == "ItemSet" then
			local set = tab.itemSets[tonumber(node.attrib.id)]
			for _, slot in ipairs(node) do
				if slot.elem == "Slot" and slot.attrib.itemId == "0" then
					local entry = set[slot.attrib.name]
					if entry.unresolvedRuneItem then slot.attrib.itemId = ids[entry.unresolvedRuneItem] end
				end
			end
		end
	end
end

function M.install()
	local tab = getmetatable(new("ItemsTab"))
	local load, save = tab.Load, tab.Save
	function tab:Load(xml, ...)
		load(self, xml, ...)
		rememberMissing(self, xml)
	end
	function tab:Save(xml)
		save(self, xml)
		if self.unresolvedRuneItems then saveMissing(self, xml) end
	end
end

return M
