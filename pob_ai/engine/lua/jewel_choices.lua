-- An imported jewel can contain the rolled lines without PoB's catalogue selectors.
local support = require("pob_ai.support")
local rolls = require("pob_ai.jewel_rolls")
local M = { }

-- PoB가 여러 중심의 효과를 동시에 확인하기 위해 제공하는 진단용 선택지다.
function M.isTestVariant(name)
	return name and name:match("%(QoL Test Variant%)$") ~= nil
end

-- A fixed line identifies its variant only when every option changes a single line
-- in the same modifier section. Work in native variant order for stable selectors.
local function singleLineOptions(catalogue)
	local templates, sourceField = { }, nil
	for _, field in ipairs({ "implicitModLines", "explicitModLines", "enchantModLines", "scourgeModLines", "crucibleModLines", "runeModLines" }) do
		for _, line in ipairs(catalogue[field] or { }) do
			for id in pairs(line.variantList or { }) do
				local name = catalogue.variantList[id]
				if name and not M.isTestVariant(name) then
					if (sourceField and sourceField ~= field) or (templates[name] and templates[name].line ~= line.line) then return end
					sourceField, templates[name] = field, line
				end
			end
		end
	end
	local names, options = support.array(), { }
	for _, name in ipairs(catalogue.variantList) do
		if not M.isTestVariant(name) and not options[name] then
			if not templates[name] then return end
			options[name] = rolls.compile(templates[name])
			if not options[name] then return end
			names[#names + 1] = name
		end
	end
	return sourceField, names, options
end

function M.read(item, catalogue, maxAlts)
	local field, names, options = singleLineOptions(catalogue)
	if not field then return end
	local rows = { }
	for _, line in ipairs(item[field] or { }) do
		local row
		for _, name in ipairs(names) do
			local match = rolls.match(options[name], line)
			if match then
				if row then return end -- Multiple native options explain the same imported line.
				row = { name = name, line = line, roll = match }
			end
		end
		if row then rows[#rows + 1] = row end
	end
	if #rows > 0 and #rows <= maxAlts + 1 then
		return { names = names, options = options, rows = rows }
	end
end

function M.apply(choices, primary, alts)
	if alts and #alts >= #choices.rows then
		support.fail("invalid_argument", "too many alternate selections for this imported jewel")
	end
	local used = { }
	for i, row in ipairs(choices.rows) do
		local name = i == 1 and primary or alts and alts[i - 1]
		if name == nil then name = row.name end
		if type(name) ~= "string" or not choices.options[name] or used[name] then
			support.fail("invalid_argument", "unavailable or repeated variant for this imported jewel")
		end
		used[name] = true
		if name ~= row.name then
			local replacement = rolls.render(choices.options[name], row.roll)
			if not replacement then support.fail("invalid_argument", "cannot render the native roll for '" .. name .. "'") end
			row.line.line = replacement
			row.line.range = nil
		end
	end
end

return M
