-- PoB2가 수정치로 읽지 못하는 PoE 2 1.0 전직 패시브 줄을 업스트림 소스를 고치지 않고 계산에 넣는다.
-- 네이티브 파서가 줄을 완전히 읽으면(업스트림이 지원을 넣으면) 그 결과를 그대로 쓰고 여기서는 아무것도 더하지 않는다.
-- 여기 없는 줄은 PoB가 읽지 못한 그대로 남아 unsupportedLines로 보고된다.
-- Runic Meridians(캐릭터 문신 룬 칸)와 Idolatry(장비 속 Idol·증강물 수)는 PoB2가 이미 계산하므로 다루지 않는다.
local M = { }

-- Way of the Stonefist가 주는 플래그. 장갑 슬롯 아이템의 속성 요구치만 빠지고 다른 요구치는 그대로다.
M.gloveRequirementFlag = "IgnoreGlovesAttributeRequirements"

local parserPath = "Modules/ModParser.lua"

-- 네이티브 파서가 못 읽을 때만 쓰는 줄의 수정치. 키는 앞뒤 공백을 뺀 소문자 줄 전체다.
local function suppliedLines()
	return {
		-- Manifold Master(50042). v0.25의 ModCache에는 두 줄이 미지원으로 저장돼 있다.
		["martial weapons have 20% reduced attribute requirements"] = {
			modLib.createMod("GlobalWeaponAttributeRequirements", "INC", -20),
		},
		["select 1 free weapon mastery for each weapon set"] = {
			modLib.createMod("FreeWeaponMasteryPerSet", "FLAG", true),
		},
		-- Expert Planning(58418) 첫 줄. PoB2는 "skills with cooldowns"를 SkillType.Cooldown으로 읽고
		-- (ModParser의 CooldownChanceNotConsume), 추가 쿨다운 사용 횟수는 CalcOffence가 StoredUses에 더한다.
		["non-instant skills with cooldowns have +1 cooldown use"] = {
			modLib.createMod("AdditionalCooldownUses", "BASE", 1,
				{ type = "SkillType", skillType = SkillType.Cooldown },
				{ type = "SkillType", skillType = SkillType.Instant, neg = true }),
		},
		-- Way of the Stonefist(39595) 마지막 줄. 장갑을 Fists of Stone으로 바꾸는 앞의 두 줄은
		-- 바뀐 수정치의 표가 없어 읽지 않는다.
		["ignore attribute requirements to equip gloves"] = {
			modLib.createMod(M.gloveRequirementFlag, "FLAG", true),
		},
	}
end

local function lineKey(line)
	return (line:lower():gsub("^%s+", ""):gsub("%s+$", ""))
end

--- ModParser가 돌려주는 파서를 감싼다. 네이티브가 줄을 완전히 읽으면 그 결과가 그대로 나간다.
--- 네이티브가 일부만 읽은 줄(extra)은 그 일부 대신 이 패치의 수정치 전체로 바꾼다.
function M.wrapParser(parse)
	local supplied
	return function(line, isComb)
		local list, extra = parse(line, isComb)
		if (list and not extra) or type(line) ~= "string" then
			return list, extra
		end
		supplied = supplied or suppliedLines()
		local own = supplied[lineKey(line)]
		if own then
			return copyTable(own), nil
		end
		return list, extra
	end
end

--- 부팅하는 동안 ModParser를 불러오는 loadfile을 감싸, 트리를 처리하기 전에 파서가 감싸지게 한다.
--- 무기 세트 III 패치가 같은 파일을 바꾸므로 먼저 바깥 loadfile을 불러 그 청크를 감싼다.
function M.boot(headless)
	local previous = loadfile
	local wrapped = false
	loadfile = function(path, ...)
		local chunk, err = previous(path, ...)
		local key = type(path) == "string" and path:gsub("\\", "/"):gsub("^%./", "")
		if chunk and key == parserPath then
			return function(...)
				local parse, cache = chunk(...)
				wrapped = true
				return M.wrapParser(parse), cache
			end
		end
		return chunk, err
	end
	local ok, result = pcall(headless)
	loadfile = previous
	if not ok then error(result, 0) end
	if not wrapped then
		error("PoE 2 1.0 전직 패치: 부팅 중 " .. parserPath .. "을 불러오지 않았습니다", 0)
	end
	return result
end

local function pack(...)
	return { n = select("#", ...), ... }
end

--- 장갑 슬롯 아이템의 요구치를 이번 계산의 요구치 표에서 뺀다. CalcSetup은 env.requirementsTable을
--- 계산마다 새로 이어 붙이므로, 가속 계산이 다시 쓰는 requirementsTableItems는 건드리지 않는다.
local function dropGloveRequirements(env)
	if type(env) ~= "table" or not env.requirementsTable or not env.modDB:Flag(nil, M.gloveRequirementFlag) then
		return
	end
	local kept = { }
	for _, requirement in ipairs(env.requirementsTable) do
		if requirement.source ~= "Item" or requirement.sourceSlot ~= "Gloves" then
			kept[#kept + 1] = requirement
		end
	end
	env.requirementsTable = kept
end

--- 부팅이 끝난 뒤 계산 환경을 만드는 calcs.initEnv를 감싼다. Calcs는 이 모듈 표를 require로 공유하므로
--- 이후 모든 빌드의 계산과 CalcSetup 안의 재귀 호출이 같은 함수를 거친다.
function M.install()
	local calcs = package.loaded["Modules.CalcBase"]
	if type(calcs) ~= "table" or type(calcs.initEnv) ~= "function" then
		error("PoE 2 1.0 전직 패치: 계산 모듈 Modules.CalcBase를 찾지 못했습니다", 0)
	end
	local initEnv = calcs.initEnv
	calcs.initEnv = function(...)
		local results = pack(initEnv(...))
		dropGloveRequirements(results[1])
		return unpack(results, 1, results.n)
	end
end

return M
