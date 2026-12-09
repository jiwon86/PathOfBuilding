-- Read and edit the ordered custom modifier groups of a single native config set.
local support = require("pob_ai.support")
local configspec = require("pob_ai.configspec")

local M = { }

function M.text(configSet)
	local texts = { }
	for _, block in ipairs(configSet.customModsList or { }) do
		if block.enabled ~= false and block.text and block.text ~= "" then
			texts[#texts + 1] = block.text
		end
	end
	return table.concat(texts, "\n")
end

function M.list(configSet)
	local result = support.array()
	for i, block in ipairs(configSet.customModsList or { }) do
		result[i] = { index = i - 1, title = block.title or "Default", enabled = block.enabled ~= false, text = block.text or "" }
	end
	return result
end

local function checkXmlText(text)
	if text:find("[%z\1-\8\11\12\14-\31]") then
		support.fail("invalid_argument", "Custom modifier groups cannot contain XML control characters")
	end
end

local function checkLines(text, blockIndex, errors)
	local lineNumber = 0
	local normalized = text:gsub("\r\n", "\n"):gsub("\r", "\n")
	for line in (normalized .. "\n"):gmatch("(.-)\n") do
		lineNumber = lineNumber + 1
		local stripped, parsed = configspec.customLine(line)
		if stripped ~= "" and not parsed then
			errors[#errors + 1] = { blockIndex = blockIndex, lineNumber = lineNumber, text = line }
		end
	end
end

--- The flat-text API replaces the active text. Keep inactive groups and their contents.
local function replaceText(configSet, text)
	if text == M.text(configSet) then
		return configSet.customModsList
	end
	local result, enabled = { }, { }
	for i, old in ipairs(configSet.customModsList or { }) do
		result[i] = { title = old.title, enabled = old.enabled ~= false, text = old.text }
		if result[i].enabled then enabled[#enabled + 1] = i end
	end
	if #enabled == 1 then
		result[enabled[1]].text = text
	else
		-- A flat string cannot locate edits within several named groups. Keep their
		-- originals available, and let the replacement provide the new active text.
		for _, i in ipairs(enabled) do result[i].enabled = false end
		result[#result + 1] = { title = "Default", enabled = true, text = text }
	end
	return result
end

--- Validate the entire request before touching the build. The block index for the web API is zero-based.
function M.prepare(params, configSet)
	local text = support.optional(params, "customMods", "string")
	local supplied = support.list(params, "customModsBlocks", true)
	local errors = support.array()
	if not supplied then
		if text == nil then return nil, errors end
		checkXmlText(text)
		checkLines(text, nil, errors)
		return replaceText(configSet, text), errors
	end
	if text ~= nil then
		support.fail("invalid_argument", "Pass either customMods or customModsBlocks")
	end
	if getmetatable(supplied).__jsontype ~= "array" then
		support.fail("invalid_argument", "customModsBlocks must be an array of modifier groups")
	end
	local blocks = { }
	for i, row in ipairs(supplied) do
		if type(row) ~= "table" or row == support.null then
			support.fail("invalid_argument", "Each custom modifier group must be an object")
		end
		local block = {
			title = support.required(row, "title", "string"),
			enabled = support.required(row, "enabled", "boolean"),
			text = support.required(row, "text", "string"),
		}
		checkXmlText(block.title)
		checkXmlText(block.text)
		if block.enabled then checkLines(block.text, i - 1, errors) end
		blocks[i] = block
	end
	if #blocks == 0 then
		blocks[1] = { title = "Default", enabled = true, text = "" }
	end
	return blocks, errors
end

return M
