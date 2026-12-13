-- pob_ai engine bridge: helpers shared by the command modules.
local json = require("dkjson")

local support = { }

--- Marker dkjson uses for JSON null. Requests are decoded with it so that an explicit null survives.
support.null = json.null

--- The game of the checkout, "poe1" or "poe2", as the host hands it over (see boot.lua). Modules ask
--- this, never PoB's version strings: PoE2's versions leave 0.x behind with 1.0.
support.game = __pob_ai_checkout and __pob_ai_checkout.game
if support.game ~= "poe1" and support.game ~= "poe2" then
	error("the host did not name the game of the checkout (poe1 or poe2)", 0)
end
support.isPoE2 = support.game == "poe2"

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

--- What every item slot holds, to tell after a change which slots it emptied.
function support.itemSelections()
	local selected = { }
	for name, slot in pairs(build.itemsTab.slots) do
		selected[name] = slot.selItemId
	end
	return selected
end

--- The slots other than `except` that held an item before a change and no longer hold it: PoB takes
--- out what no longer fits (ItemsTab:PopulateSlots, and PoB2's ValidateWeaponSlots when the passive
--- tree stops granting a weapon keystone).
function support.displacedSlots(before, except)
	local displaced = support.array()
	for name, previousId in pairs(before) do
		local slot = build.itemsTab.slots[name]
		if name ~= except and previousId ~= 0 and (not slot or slot.selItemId ~= previousId) then
			displaced[#displaced + 1] = name
		end
	end
	table.sort(displaced)
	return displaced
end

-- PoB가 장비 내장 보조를 처리할 때 공유 스킬 정의에 fromItem을 쓴다.
-- 다음 계산은 원래 정의로 시작해야 이전 장비가 장착 젬의 적용 여부를 바꾸지 않는다.
local socketedSupports
function support.resetItemSupportFlags()
	if not socketedSupports then
		socketedSupports = { }
		for _, effect in pairs(data.skills) do
			if effect.support and not effect.fromItem then
				socketedSupports[#socketedSupports + 1] = effect
			end
		end
	end
	for _, effect in ipairs(socketedSupports) do
		effect.fromItem = nil
	end
end

-- PoE2 헤드리스는 GUI SkillsTab:Draw가 돌지 않아 GlobalGemAssignments.GemGroupCount가
-- 로드 직후(CalcSetup이 fromItem/fromTree를 붙이기 전) 값으로 고정될 수 있다.
-- 계산 전·후에 카운트를 동기화하고, 부여 스킬 판별 결과로 카운트가 바뀌었으면 경고까지 1회 재계산한다.
local function syncPoE2GemCountAssignments()
	if support.isPoE2 and build and build.skillsTab and build.skillsTab.UpdateGlobalGemCountAssignments then
		build.skillsTab:UpdateGlobalGemCountAssignments()
	end
end

--- Advance the engine by one frame and surface any error it caught while doing so.
function support.runFrame()
	if build and build.calcsTab and build.calcsTab.mainEnv then
		syncPoE2GemCountAssignments()
	end
	support.resetItemSupportFlags()
	runCallback("OnFrame")
	support.checkEngineError()
	if support.isPoE2 and build and build.calcsTab and build.calcsTab.mainOutput then
		-- OnFrame 직후의 GemGroupCount가 방금 CalcPerform이 참조한 값이다.
		-- Build:Init/CalcSetup이 fromItem·fromTree를 부여한 뒤 다시 집계한 값과 다르면 경고까지 1회 재계산한다.
		local preSyncCount = type(GlobalGemAssignments) == "table" and GlobalGemAssignments["GemGroupCount"] or nil
		syncPoE2GemCountAssignments()
		local postSyncCount = type(GlobalGemAssignments) == "table" and GlobalGemAssignments["GemGroupCount"] or nil
		if postSyncCount ~= preSyncCount then
			build.buildFlag = true
			support.resetItemSupportFlags()
			runCallback("OnFrame")
			support.checkEngineError()
		end
	end
end

--- 부여 스킬 그룹의 추가·제거로 순번이 바뀌어도 실제로 선택했던 그룹과 스킬을 추적한다.
local function reselect(group, previousEffect)
	if not group then
		return false
	end
	for index, current in ipairs(build.skillsTab.socketGroupList) do
		if group == current then
			local changed = build.mainSocketGroup ~= index
			build.mainSocketGroup = index
			for skillIndex, skill in ipairs(group.displaySkillList or { }) do
				local effect = skill.activeEffect
				if previousEffect and effect.srcInstance == previousEffect.srcInstance and effect.grantedEffect == previousEffect.grantedEffect then
					if (group.mainActiveSkill or 1) ~= skillIndex then
						group.mainActiveSkill = skillIndex
						changed = true
					end
					break
				end
			end
			return changed
		end
	end
	-- 같은 슬롯의 장비를 교체하면 같은 부여 스킬도 새 그룹과 젬 인스턴스를 받는다.
	if group.sourceItem and previousEffect then
		for index, current in ipairs(build.skillsTab.socketGroupList) do
			if current.sourceItem and current.slot == group.slot then
				for skillIndex, skill in ipairs(current.displaySkillList or { }) do
					if skill.activeEffect.grantedEffect == previousEffect.grantedEffect then
						build.mainSocketGroup, current.mainActiveSkill = index, skillIndex
						current.includeInFullDPS = group.includeInFullDPS
						return true
					end
				end
			end
		end
	end
	return false
end

--- 편집 전후의 소켓 그룹과 자동 레벨을 맞춘 뒤 계산을 마친다.
function support.rebuild(previousGroup, previousEffect)
	previousGroup = previousGroup or build.skillsTab.socketGroupList[build.mainSocketGroup]
	previousEffect = previousEffect or build.calcsTab.mainEnv.player.mainSkill.activeEffect
	local level = build.characterLevel
	build.buildFlag = true
	support.runFrame()
	-- With automatic level PoB derives the level from the allocated points while it refreshes its
	-- sidebar, i.e. after the calculation it has just finished, and only picks the new level up on a
	-- later recalculation. Do that recalculation now so the numbers always belong to the level shown.
	if reselect(previousGroup, previousEffect) or build.characterLevel ~= level then
		build.buildFlag = true
		support.runFrame()
	end
end

return support
