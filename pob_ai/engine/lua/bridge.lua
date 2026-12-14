-- pob_ai engine bridge: request dispatcher.
--
-- The worker hands every request line to __pob_ai_dispatch and writes the returned line back.
--   request : {"id": any, "command": "group.name", "params": {...}}
--   response: {"id": any, "ok": true, "result": {...}}
--             {"id": any, "ok": false, "error": {"code": string, "message": string, "details"?, "traceback"?}}
local json = require("dkjson")
local support = require("pob_ai.support")

local handlers = { }
for _, group in ipairs({ "engine", "build", "config", "skills", "tree", "items", "craft", "calc", "party", "db" }) do
	for name, handler in pairs(require("pob_ai.commands." .. group)) do
		assert(not handlers[name], "duplicate bridge command " .. name)
		handlers[name] = handler
	end
end

local function describeError(err)
	if type(err) == "table" and err.pobAiError then
		return err
	end
	return { pobAiError = true, code = "internal", message = tostring(err), traceback = debug.traceback("", 2) }
end

local function failure(id, err)
	return { id = id, ok = false, error = { code = err.code, message = err.message, details = err.details, traceback = err.traceback } }
end

local function run(request)
	local handler = handlers[request.command]
	if not handler then
		return failure(request.id, { code = "unknown_command", message = "unknown command '" .. tostring(request.command) .. "'" })
	end
	local params = request.params
	if params == nil or params == json.null then
		params = { }
	elseif type(params) ~= "table" then
		return failure(request.id, { code = "bad_request", message = "'params' must be a JSON object" })
	end
	local privateCache, console
	local ok, result = xpcall(function()
		if (request.command == "items.preview" or request.command == "calc.what_if")
			and support.optional(params, "noInputCache", "boolean", false) then
			-- Both ModParsers capture this table locally. They only write missing lines,
			-- then read them back. Redirect those inserts for this command alone.
			local cache, temporary = modLib.parseModCache, { }
			assert(getmetatable(cache) == nil, "unexpected PoB modifier cache metatable")
			privateCache = setmetatable(cache, { __index = temporary, __newindex = temporary })
			-- Item.lua prints the raw line for malformed variant groups. Keep it out
			-- of the worker's diagnostics without changing the command's error response.
			console = print
			print = function() console("Private comparison diagnostic redacted") end
			if request.command == "calc.what_if" then params.accelerate = false end
		end
		local value = handler(params)
		support.checkEngineError()
		return value
	end, describeError)
	if privateCache then
		print = console
		setmetatable(privateCache, nil)
	end
	if not ok then
		-- A prompt left behind by the failed command must not be blamed on the next one.
		launch.promptMsg = nil
		return failure(request.id, result)
	end
	return { id = request.id, ok = true, result = result == nil and support.object() or result }
end

---@param requestText string one JSON document
---@return string responseText one JSON document without line breaks
function __pob_ai_dispatch(requestText)
	local request, _, decodeError = json.decode(requestText, 1, json.null)
	local response
	if type(request) ~= "table" then
		response = failure(nil, { code = "bad_request", message = "request is not a JSON object: " .. tostring(decodeError) })
	else
		response = run(request)
	end
	local encoded, text = pcall(json.encode, response)
	if not encoded then
		text = json.encode(failure(response.id, { code = "internal", message = "result could not be serialised: " .. tostring(text) }))
	end
	if type(request) == "table" and (
		request.command == "engine.modifier_catalogue"
		or (type(request.command) == "string" and request.command:sub(1, 3) == "db.")
	) then
		-- 직렬화가 끝난 카탈로그·도감 스냅샷 임시 테이블을 즉시 회수해 워커 메모리를 유지한다.
		response = nil
		collectgarbage("collect")
	end
	return text
end
