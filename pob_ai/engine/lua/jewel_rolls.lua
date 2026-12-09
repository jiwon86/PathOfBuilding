-- Match fixed imported jewel modifiers to the native catalogue text and roll.
local M = { }

-- Keep the interval grammar in step with itemLib.applyRange in both games.
local INTERVAL = "([%+%-]?)%((%-?%d+%.?%d*)%-(%-?%d+%.?%d*)%)"
local NUMBER = "[%+%-]?%d+%.?%d*"

local function unwrap(text)
	return text:gsub("%s+", " "):match("^ *(.-) *$")
end

local function key(text)
	return unwrap(text):lower()
end

local function validFraction(value)
	return type(value) == "number" and value >= 0 and value <= 1
end

local function nativeRoll(text, fraction)
	local ok, rendered = pcall(itemLib.applyRange, text, fraction)
	if ok and type(rendered) == "string" and not rendered:find(INTERVAL) then
		return rendered
	end
end

local function defaultFraction(descriptor)
	return descriptor.defaultFraction or main.defaultItemAffixQuality
end

--- A native catalogue row, or its text when it has no row-specific default.
function M.compile(template)
	local raw, default = template, nil
	if type(template) == "table" then raw, default = template.line, template.range end
	if type(raw) ~= "string" then return end
	local text = unwrap(raw)
	if text == "" then return end
	local descriptor = { text = text, key = key(text) }
	local first, last, sign, from, to = text:find(INTERVAL)
	if not first then return descriptor end
	if text:find(INTERVAL, last + 1) then return end
	if default ~= nil and not validFraction(default) then return end
	if not nativeRoll(text, 0) or not nativeRoll(text, 1) then return end

	local _, precedingNumbers = text:sub(1, first - 1):gsub(NUMBER, "")
	descriptor.position = precedingNumbers + 1
	descriptor.from = tonumber(from)
	descriptor.to = tonumber(to)
	descriptor.sign = sign
	descriptor.defaultFraction = default
	return descriptor
end

local function numberAt(text, position)
	for value in text:gmatch(NUMBER) do
		position = position - 1
		if position == 0 then return tonumber(value) end
	end
end

local function sameRoll(descriptor, fraction, importedKey)
	local rendered = nativeRoll(descriptor.text, fraction)
	return rendered and key(rendered) == importedKey
end

--- A match is a table. Fixed catalogue rows have no meaningful roll fraction.
function M.match(descriptor, importedLine)
	local text = importedLine.line
	if type(text) ~= "string" then return end
	local importedKey = key(text)
	if not descriptor.position then
		if importedKey == descriptor.key then return { } end
		return
	end

	if importedKey == descriptor.key then
		local fraction = importedLine.range
		if fraction == nil then fraction = defaultFraction(descriptor) end
		if validFraction(fraction) and nativeRoll(descriptor.text, fraction) then
			return { fraction = fraction }
		end
		return
	end
	-- A different explicit interval may describe a legacy roll. Its metadata
	-- does not establish a fraction on the current catalogue interval.
	if importedKey:find(INTERVAL) or type(importedLine.range) == "table" then return end
	local value = numberAt(text, descriptor.position)
	if not value then return end
	local delta = descriptor.to - descriptor.from
	if delta == 0 then
		if sameRoll(descriptor, defaultFraction(descriptor), importedKey) then return { } end
		return
	end

	-- A fixed export already contains the observed number. Its .range can be
	-- PoB's generic default, so only infer from the fixed text in this branch.
	if descriptor.sign == "-" then value = -value end
	local fraction = math.max(0, math.min(1, (value - descriptor.from) / delta))
	-- PoB can write a negative percentage as the positive value of its antonym.
	local reversed = math.max(0, math.min(1, (-value - descriptor.from) / delta))
	local direct = sameRoll(descriptor, fraction, importedKey)
	local opposite = reversed ~= fraction and sameRoll(descriptor, reversed, importedKey)
	if direct and not opposite then return { fraction = fraction } end
	if opposite and not direct then return { fraction = reversed } end
end

--- Format a replacement line with a known fraction or the catalogue default.
function M.render(descriptor, match)
	if not descriptor.position then return descriptor.text end
	local fraction = match and match.fraction
	if fraction == nil then fraction = defaultFraction(descriptor) end
	if validFraction(fraction) then return nativeRoll(descriptor.text, fraction) end
end

return M
