-- pob_ai engine bridge: host prelude.
--
-- Runs once in a fresh LuaJIT state whose working directory is the Path of Building `src/` folder.
-- It prepares what a headless worker needs, boots the unmodified engine through HeadlessWrapper.lua
-- and then installs the JSON dispatcher (see bridge.lua).
--
-- Set by the Python host before this chunk runs:
--   __pob_ai_sources  : table<string, string>   Lua source of every bridge module, keyed by module name
--   __pob_ai_checkout : { game = "poe1"|"poe2" } the game of the checkout, which the host reads from the
--                       root element the checkout saves builds under (support.game hands it to modules)

-- Bridge modules are handed over as source text so that they load the same way wherever the package
-- lives (the engine itself only ever uses paths relative to src/).
for moduleName, source in pairs(__pob_ai_sources) do
	package.preload[moduleName] = function()
		local chunk, loadError = loadstring(source, "@" .. moduleName:gsub("%.", "/") .. ".lua")
		if not chunk then
			error(loadError, 0)
		end
		return chunk(moduleName)
	end
end
__pob_ai_sources = nil

-- The engine reports progress through print(). The worker's stdout carries the protocol, so console
-- output goes to stderr, where the client keeps the most recent lines for diagnostics.
local stderr = io.stderr
function print(...)
	local parts = { }
	for index = 1, select("#", ...) do
		parts[index] = tostring((select(index, ...)))
	end
	stderr:write(table.concat(parts, "\t"), "\n")
end
io.stdout = stderr
io.output(stderr)

-- The standalone interpreters define `arg`; Modules/Main.lua reads arg[1] during start-up.
arg = { }

-- Same module search paths the repository's own test runner uses (.busted).
package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;" .. package.path
if jit.os == "Windows" then
	package.cpath = "../runtime/?.dll;" .. package.cpath
elseif not loadstring("local value = 0; value += 1") then
	-- Linux distributions can ship older LuaJIT 2.1 builds with the same library SONAME.
	error("Path of Building requires LuaJIT 2.1 with the LuaJIT 3 syntax backports (for example 2.1.1784580905)", 0)
end

-- With a working Inflate the timeless jewel loader would also write an uncompressed `.bin` copy of each
-- table into src/Data/TimelessJewelData. Several workers doing that at once could leave a torn file for
-- the desktop app to pick up, so workers always take the loader's own "do not cache" path.
package.preload["Modules.DataJewelFileLoader"] = function()
	local loadJewelFile = assert(loadfile("Modules/DataJewelFileLoader.lua"))()
	return function(jewelTypeName)
		return loadJewelFile(jewelTypeName, false)
	end
end

-- HeadlessWrapper waits for Enter when start-up fails. A worker has nobody to press it, so the wait is
-- skipped and the failure is raised below instead.
local readFromStdin = io.read
io.read = function()
	return nil
end
local function startHeadless()
	dofile("HeadlessWrapper.lua")
end
if __pob_ai_checkout.game == "poe2" then
	-- 1.0 전직 패치는 가장 안쪽에서 ModParser를 감싸므로, 무기 세트 III 패치가 바꾼 파서 위에 얹힌다.
	require("pob_ai.poe2_weapon_set3").boot(function()
		require("pob_ai.poe2_release_tree").boot(function()
			require("pob_ai.poe2_item_parser").boot(function()
				require("pob_ai.poe2_1_0_ascendancies").boot(startHeadless)
			end)
		end)
	end)
else
	startHeadless()
end
io.read = readFromStdin

local function startupError()
	if type(launch) ~= "table" or type(launch.main) ~= "table" then
		return "Path of Building did not create its main object"
	end
	if launch.promptMsg then
		return StripEscapes(launch.promptMsg)
	end
	if type(build) ~= "table" then
		return "Path of Building did not expose its build module"
	end
end
local failure = startupError()
if failure then
	error("Path of Building failed to start: " .. failure, 0)
end

-- In a repository checkout the engine runs in dev mode and saves the outgoing build to
-- `<buildPath>/~~temp~~.xml` on every build switch. This is PoB's own setting for turning that off.
launch.main.disableDevAutoSave = true

if __pob_ai_checkout.game == "poe2" and latestTreeVersion == "1_0" then
	require("pob_ai.poe2_release_tree").completeWeapons(launch.main.tree[latestTreeVersion])
end
if __pob_ai_checkout.game == "poe2" then
	-- Way of the Stonefist의 장갑 요구치 무시를 계산 환경에 넣는다(poe2_1_0_ascendancies.lua).
	require("pob_ai.poe2_1_0_ascendancies").install()
	require("pob_ai.poe2_quest_boons").install()
	require("pob_ai.poe2_exceptional_items").install()
	require("pob_ai.poe2_unresolved_items").install()
	require("pob_ai.gems").normalizeEngravableGems()
	require("pob_ai.poe2_1_0_uniques").install()
end

-- The stock headless stubs for Inflate/Deflate return an empty string, which would silently break
-- build codes and timeless jewels. Replace them with real zlib.
require("pob_ai.zlib").install()

-- The unique and rare item databases load in a coroutine driven by frames.
local frames = 0
while launch.main.onFrameFuncs["LoadItems"] do
	runCallback("OnFrame")
	frames = frames + 1
	if frames > 100000 then
		error("Path of Building item databases did not finish loading", 0)
	end
end
if launch.promptMsg then
	error("Path of Building failed while loading item databases: " .. StripEscapes(launch.promptMsg), 0)
end

require("pob_ai.bridge")
