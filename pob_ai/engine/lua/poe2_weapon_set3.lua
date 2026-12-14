-- 업스트림 소스는 건드리지 않고 PoE 2 워커에서만 무기 세트 III를 활성화한다.
local M = { }
local masteryIds = { [8478] = true, [13437] = true, [18262] = true, [18378] = true,
	[32805] = true, [46444] = true, [49122] = true }

function M.isMastery(node)
	local id = type(node) == "table" and (node.id or node.skill) or node
	return masteryIds[id] == true
end

function M.isUnlocked(spec, allocNodes)
	local nodes = allocNodes or (spec and spec.allocNodes)
	local node = nodes and nodes[50042]
	return type(node) == "table" and (node.dn or node.name) == "Manifold Master"
		and (not spec or not node.ascendancyName or spec.curAscendClassBaseName == node.ascendancyName)
end

function M.weaponSetCount(spec)
	return M.isUnlocked(spec) and 3 or 2
end

function M.fromXML(attrib)
	local saved = attrib.weaponSet or attrib.activeWeaponSet
	if saved then
		local set = tonumber(saved)
		if set ~= 1 and set ~= 2 and set ~= 3 then error("Invalid weapon set in item set XML") end
		return set
	end
	return attrib.useThirdWeaponSet == "true" and 3 or attrib.useSecondWeaponSet == "true" and 2 or 1
end

function M.getActive(itemSet)
	if not itemSet then return 1 end
	local selected = itemSet.weaponSet or itemSet.activeWeaponSet
	if selected == 1 or selected == 2 or selected == 3 then return selected end
	if itemSet.useThirdWeaponSet then return 3 end
	return itemSet.useSecondWeaponSet and 2 or 1
end

function M.setActive(itemSet, set)
	if itemSet.weaponSet ~= nil then
		itemSet.weaponSet = set
		return
	end
	itemSet.activeWeaponSet = set
	itemSet.useSecondWeaponSet = set == 2
	if itemSet.useThirdWeaponSet ~= nil then itemSet.useThirdWeaponSet = set == 3 end
end

function M.logicalSlot(slotName)
	if type(slotName) ~= "string" then return slotName end
	local name = slotName:gsub("^(Weapon [12]) Set 3", "%1")
	name = name:gsub("^(Weapon [12]) Swap 2", "%1")
	return (name:gsub("^(Weapon [12]) Swap", "%1"))
end

function M.weaponSlot(baseName, set)
	local name = M.logicalSlot(baseName)
	if type(name) ~= "string" or set == 1 then return name end
	local suffix = set == 3 and " Set 3" or set == 2 and " Swap" or ""
	return (name:gsub("^Weapon [12]", "%0" .. suffix, 1))
end

local function readSource(path)
	local file = assert(io.open(path, "rb"))
	local source = file:read("*a")
	file:close()
	return (source:gsub("\r\n", "\n"))
end

-- 슬롯 이름 하나만으로는 저장·스킬·계산의 네이티브 지원을 판단할 수 없다.
local function hasNativeSupport(read)
	local items = read("Classes/ItemsTab.lua")
	local skills = read("Classes/SkillsTab.lua")
	local spec = read("Classes/PassiveSpec.lua")
	local calc = read("Modules/CalcSetup.lua")
	return items:find('"Weapon 1 Set 3"', 1, true) and items:find('"Weapon 2 Set 3"', 1, true)
		and items:find("activeWeaponSet", 1, true) and items:find("ReconcileWeaponSet3", 1, true)
		and skills:find("GetSocketGroupWeaponSets", 1, true) and skills:find("set3", 1, true)
		and spec:find("weaponSet3Used", 1, true)
		and calc:find("weaponSetEnvs", 1, true) and calc:find("weaponSetCount", 1, true)
end

function M.boot(headless)
	local original, transformed = { }, { }
	local function read(path)
		if not original[path] then original[path] = readSource(path) end
		return original[path]
	end
	if hasNativeSupport(read) then
		M.native = true
		return headless()
	end
	local function patch(path, before, after)
		local source = transformed[path] or read(path)
		local first, last = source:find(before, 1, true)
		if not first or source:find(before, first + 1, true) then
			error("PoE 2 무기 세트 III 패치 앵커 불일치: " .. path .. " / " .. before:match("[^\n]+"), 0)
		end
		transformed[path] = source:sub(1, first - 1) .. after .. source:sub(last + 1)
	end
	-- v0.25부터 PoB가 세 슬롯과 계산 환경을 직접 만든다. 구형 핀의 구현과 중첩하지 않는다.
	local nativeSets = read("Classes/ItemsTab.lua"):find("function ItemsTabClass:GetWeaponSetCount(modDB)", 1, true)
		and read("Classes/PassiveSpec.lua"):find("weaponSet3Used", 1, true)
		and read("Modules/CalcSetup.lua"):find("env.weaponSetEnvs", 1, true)
	if nativeSets then
		require("pob_ai.poe2_native_sets")(patch, read)
	else
		require("pob_ai.poe2_weapon_set3_items")(patch)
	end
	require("pob_ai.poe2_weapon_set3_tree")(patch, nativeSets)
	require("pob_ai.poe2_weapon_set3_skills")(patch, nativeSets)
	require("pob_ai.poe2_weapon_set3_calc")(patch, nativeSets)

	-- LoadModule과 require가 서로 다른 로더를 쓰므로 같은 패치 청크를 두 경로에 등록한다.
	local chunks, loaded = { }, { }
	for path, source in pairs(transformed) do
		local chunk = assert(loadstring(source, "@" .. path))
		chunks[path] = function(...)
			loaded[path] = true
			return chunk(...)
		end
	end
	local nativeLoadfile = loadfile
	local nativePreload = { }
	for path, chunk in pairs(chunks) do
		if path:match("^Modules/") then
			local name = path:sub(1, -5):gsub("/", ".")
			nativePreload[name] = package.preload[name] or false
			package.preload[name] = chunk
		end
	end
	loadfile = function(path, ...)
		local key = type(path) == "string" and path:gsub("\\", "/"):gsub("^%./", "")
		if chunks[key] then return chunks[key] end
		return nativeLoadfile(path, ...)
	end
	local ok, result = pcall(headless)
	loadfile = nativeLoadfile
	for name, loader in pairs(nativePreload) do package.preload[name] = loader or nil end
	if not ok then error(result, 0) end
	for path in pairs(chunks) do
		if not loaded[path] then
			error("PoE 2 무기 세트 III 패치가 로드되지 않았습니다: " .. path, 0)
		end
	end
	return result
end

return M
