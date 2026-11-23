-- pob_ai engine bridge: helpers shared by the command modules.
local json = require("dkjson")

local support = { }

--- Marker dkjson uses for JSON null. Requests are decoded with it so that an explicit null survives.
support.null = json.null

---------------------------------------------------------------------------------------------------
-- Errors
---------------------------------------------------------------------------------------------------

--- Abort the current command with a structured error. Never returns.
---@param code string machine-readable category, e.g. "invalid_argument"
---@param message string
---@param details table? JSON-serialisable extra information
function support.fail(code, message, details)
	error({ pobAiError = true, code = code, message = message, details = details }, 0)
end

--- Human-readable version of an engine prompt: colour escapes and key hints removed.
function support.cleanText(text)
	local lines = { }
	for line in StripEscapes(tostring(text)):gmatch("[^\n]+") do
		if not line:match("^Press ") and not line:match("^Error:%s*$") then
			lines[#lines + 1] = line
		end
	end
	return table.concat(lines, "\n")
end

--- The engine catches its own errors and parks them in a prompt that a user would dismiss.
--- Turn a pending prompt into a command failure so it cannot go unnoticed.
function support.checkEngineError()
	local message = launch.promptMsg
	if message then
		launch.promptMsg = nil
		support.fail("engine_error", support.cleanText(message))
	end
end

---------------------------------------------------------------------------------------------------
-- JSON shaping
---------------------------------------------------------------------------------------------------

local objectMeta = { __jsontype = "object" }
local arrayMeta = { __jsontype = "array" }

--- Mark a table so that it serialises as a JSON object even when empty.
function support.object(tbl)
	return setmetatable(tbl or { }, objectMeta)
end

--- Mark a table so that it serialises as a JSON array even when empty.
function support.array(tbl)
	return setmetatable(tbl or { }, arrayMeta)
end

--- JSON has no representation for non-finite numbers; they travel as "inf", "-inf" and "nan".
function support.number(value)
	if value ~= value then
		return "nan"
	elseif value == math.huge then
		return "inf"
	elseif value == -math.huge then
		return "-inf"
	end
	return value
end

--- Numbers, booleans and strings pass through; everything else is dropped.
function support.scalar(value)
	local kind = type(value)
	if kind == "number" then
		return support.number(value)
	elseif kind == "boolean" or kind == "string" then
		return value
	end
	return nil
end

---------------------------------------------------------------------------------------------------
-- Parameters
---------------------------------------------------------------------------------------------------

local function present(value)
	return value ~= nil and value ~= json.null
end

--- Read a mandatory parameter of the given Lua type.
function support.required(params, name, expectedType)
	local value = params[name]
	if not present(value) then
		support.fail("invalid_argument", "missing parameter '" .. name .. "'")
	end
	if type(value) ~= expectedType then
		support.fail("invalid_argument", "parameter '" .. name .. "' must be a " .. expectedType .. ", got " .. type(value))
	end
	return value
end

--- Read an optional parameter of the given Lua type; absent or null yields `default`.
function support.optional(params, name, expectedType, default)
	local value = params[name]
	if not present(value) then
		return default
	end
	if type(value) ~= expectedType then
		support.fail("invalid_argument", "parameter '" .. name .. "' must be a " .. expectedType .. ", got " .. type(value))
	end
	return value
end

--- Read a parameter that must be a JSON array (possibly empty).
function support.list(params, name, isOptional)
	local value = params[name]
	if not present(value) then
		if isOptional then
			return nil
		end
		support.fail("invalid_argument", "missing parameter '" .. name .. "'")
	end
	if type(value) ~= "table" then
		support.fail("invalid_argument", "parameter '" .. name .. "' must be an array")
	end
	return value
end

--- Convert a JSON number into an integer id, rejecting anything else.
function support.integer(value, what)
	if type(value) ~= "number" or value ~= math.floor(value) then
		support.fail("invalid_argument", what .. " must be an integer, got " .. tostring(value))
	end
	return value
end

---------------------------------------------------------------------------------------------------
-- Build state
---------------------------------------------------------------------------------------------------

local buildActive = false

--- Record whether the engine currently holds a usable build.
function support.setBuildActive(active)
	buildActive = active
end

--- Return the engine's build module, failing if no build has been created or loaded.
function support.requireBuild()
	if not buildActive then
		support.fail("no_build", "no build is loaded; call build.new, build.load_xml or build.import_code first")
	end
	return build
end

--- Advance the engine by one frame and surface any error it caught while doing so.
function support.runFrame()
	runCallback("OnFrame")
	support.checkEngineError()
end

--- Recalculate the active build after a change, as the UI does on its next frame.
function support.rebuild()
	local level = build.characterLevel
	build.buildFlag = true
	support.runFrame()
	-- With automatic level PoB derives the level from the allocated points while it refreshes its
	-- sidebar, i.e. after the calculation it has just finished, and only picks the new level up on a
	-- later recalculation. Do that recalculation now so the numbers always belong to the level shown.
	if build.characterLevel ~= level then
		build.buildFlag = true
		support.runFrame()
	end
end

return support
