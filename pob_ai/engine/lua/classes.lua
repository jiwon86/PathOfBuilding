-- pob_ai engine bridge: character class and ascendancy lookup for a passive spec.
local support = require("pob_ai.support")

local M = { }

local function sortedIds(tbl, skipZero)
	local ids = { }
	for id in pairs(tbl) do
		if not (skipZero and id == 0) then
			ids[#ids + 1] = id
		end
	end
	table.sort(ids)
	return ids
end

--- Every class of the spec's tree with its ascendancies, plus the secondary (bloodline) ascendancies.
function M.list(spec)
	local tree = spec.tree
	local classes = support.array()
	for _, classId in ipairs(sortedIds(tree.classes)) do
		local class = tree.classes[classId]
		local ascendancies = support.array()
		for _, ascendClassId in ipairs(sortedIds(class.classes, true)) do
			local ascendClass = class.classes[ascendClassId]
			-- `name` is what the game shows; `internalName` is what passive nodes carry as their ascendancy.
			ascendancies[#ascendancies + 1] = { name = ascendClass.name, internalName = ascendClass.id }
		end
		classes[#classes + 1] = { name = class.name, ascendancies = ascendancies }
	end
	local secondary = support.array()
	if tree.alternate_ascendancies then
		for _, ascendClassId in ipairs(sortedIds(tree.alternate_ascendancies)) do
			local ascendClass = tree.alternate_ascendancies[ascendClassId]
			secondary[#secondary + 1] = { name = ascendClass.name, internalName = ascendClass.id }
		end
	end
	return support.object({ classes = classes, secondaryAscendancies = secondary })
end

local function nameList(entries)
	local names = { }
	for _, entry in ipairs(entries) do
		names[#names + 1] = entry.name
	end
	return table.concat(names, ", ")
end

--- Resolve display (or internal) names to the ids PassiveSpec works with.
---@return integer classId
---@return integer ascendClassId 0 when no ascendancy is requested
function M.resolve(spec, className, ascendClassName)
	local tree = spec.tree
	local classId = tree.classNameMap[className]
	if classId == nil then
		support.fail("invalid_argument", "unknown class '" .. tostring(className) .. "'; valid classes: " .. nameList(M.list(spec).classes))
	end
	if ascendClassName == nil or ascendClassName == "None" then
		return classId, 0
	end
	for ascendClassId, ascendClass in pairs(tree.classes[classId].classes) do
		if ascendClassId ~= 0 and (ascendClass.name == ascendClassName or ascendClass.id == ascendClassName) then
			return classId, ascendClassId
		end
	end
	local valid = { }
	for _, ascendClassId in ipairs(sortedIds(tree.classes[classId].classes, true)) do
		valid[#valid + 1] = tree.classes[classId].classes[ascendClassId].name
	end
	support.fail("invalid_argument", "unknown ascendancy '" .. tostring(ascendClassName) .. "' for " .. className .. "; valid: " .. table.concat(valid, ", "))
end

--- Resolve a secondary (bloodline) ascendancy name; nil or "None" yields 0.
function M.resolveSecondary(spec, name)
	if name == nil or name == "None" then
		return 0
	end
	for ascendClassId, ascendClass in pairs(spec.tree.alternate_ascendancies or { }) do
		if ascendClass.name == name or ascendClass.id == name then
			return ascendClassId
		end
	end
	support.fail("invalid_argument", "unknown secondary ascendancy '" .. tostring(name) .. "' for tree " .. spec.treeVersion)
end

return M
