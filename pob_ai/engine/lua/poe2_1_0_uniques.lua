-- 업스트림 PoB2(v0.25.0~v0.26.0)의 `Data/Uniques/dagger.lua`가 비어 있어 누락된
-- PoE 2 1.0(Conquerors of Wraeclast) 고유 단검 4종을 네이티브 `LoadItems` 코루틴 실행 직전에 주입한다.
-- 업스트림에 동일한 `(고유명, 베이스명)` 항목이 추가되면 자동으로 건너뛰어 중복 없이 퇴역한다.
local M = { }

local SUPPLEMENTAL_UNIQUES = {
	dagger = {
		{
			title = "Winter's Bite",
			base = "Glass Shank",
			raw = [[
Winter's Bite
Glass Shank
League: Conquerors of Wraeclast
Implicits: 0
No Physical Damage
Adds (8-10) to (15-18) Cold Damage
Hits with this Weapon Impale Frozen Enemies 5 times
Treat Cold Damage as though it was Physical for determining Impale Magnitude
Freezes targets with Opening Blows
(40-50)% less Freeze Duration on Enemies
]],
		},
		{
			title = "Seske's Spoon",
			base = "Crone Knife",
			raw = [[
Seske's Spoon
Crone Knife
League: Conquerors of Wraeclast
Implicits: 0
Adds (6-9) to (11-16) Physical Damage
+8% to Critical Hit Chance
100% increased Critical Hit chance with Ambushing Skills
Hits Daze enemies that are on full life
Recover (22-33) Mana when you Kill an Enemy with a Critical Hit
]],
		},
		{
			title = "Viper's Pledge",
			base = "Bloodletting Dagger",
			raw = [[
Viper's Pledge
Bloodletting Dagger
League: Conquerors of Wraeclast
Implicits: 3
Grants Skill: Level (1-20) Blood Sacrifice
Ambushing Hits with this Weapon inflict Corrupted Blood on
Hit equal to (21-37)% of Damage dealt
(120-140)% increased Physical Damage
(30-60)% increased Presence Area of Effect
+(3-6)% to Critical Hit Chance
Regenerate 0.33 Life per second per 10 Corrupted Blood removed by your Hits Recently
50% chance to inflict Bleeding on Hit
Projectiles from Dagger Skills can Chain from any number of Bleeding targets
]],
		},
		{
			title = "Belmund's Bane",
			base = "Winged Dagger",
			raw = [[
Belmund's Bane
Winged Dagger
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Batwing Brume
Projectile Attacks Chain an additional time
(200-300)% increased Physical Damage
+(5-7.5)% to Critical Hit Chance
Hits with this Weapon Impale 5 times
Extracting Impales causes you to recover 1% of Extracted damage as life over 4 seconds
Targets you have Extracted Impale from cannot ever recover life
]],
		},
	},
}

local function trim(text)
	return (text:gsub("^%s+", ""):gsub("%s+$", ""))
end

-- 고유 원문의 앞 두 유효 줄(고유명, 베이스명)을 대소문자 무시 키로 정규화한다.
local function rawSignature(raw)
	if type(raw) ~= "string" then
		return nil
	end
	local first, second
	for line in raw:gmatch("[^\r\n]+") do
		local clean = trim(line)
		if clean ~= "" and not clean:match("^Rarity:") and not clean:match("^Item Class:") then
			if not first then
				first = clean
			else
				second = clean
				break
			end
		end
	end
	if not first or not second then
		return nil
	end
	return first:lower() .. "\0" .. second:lower()
end

function M.install()
	if type(data) ~= "table" or type(data.uniques) ~= "table" then
		return 0
	end
	local existing = { }
	for _, list in pairs(data.uniques) do
		if type(list) == "table" then
			for _, raw in ipairs(list) do
				local key = rawSignature(raw)
				if key then
					existing[key] = true
				end
			end
		end
	end
	local uniqueList = launch and launch.main and launch.main.uniqueDB and launch.main.uniqueDB.list or nil
	if type(uniqueList) == "table" then
		for _, item in pairs(uniqueList) do
			if type(item) == "table" and item.title and item.baseName then
				existing[item.title:lower() .. "\0" .. item.baseName:lower()] = true
			end
		end
	end

	local added = 0
	for bucket, entries in pairs(SUPPLEMENTAL_UNIQUES) do
		local list = data.uniques[bucket]
		if type(list) ~= "table" then
			list = { }
			data.uniques[bucket] = list
		end
		for _, entry in ipairs(entries) do
			local key = entry.title:lower() .. "\0" .. entry.base:lower()
			-- 업스트림에 이미 같은 고유명·베이스가 있거나, 베이스 자체가 없으면 주입을 건너뛴다.
			local hasBase = type(data.itemBasesByName) == "table" and data.itemBasesByName[entry.base] ~= nil
			if hasBase and not existing[key] then
				table.insert(list, entry.raw)
				-- HeadlessWrapper가 첫 OnFrame에서 LoadItems 코루틴을 이미 진행했을 수 있으므로
				-- 네이티브 loadItemDBs와 동일한 경로로 uniqueDB.list에도 직접 적재한다.
				if type(uniqueList) == "table" then
					local newItem = new("Item"):Item(entry.raw, "UNIQUE", true)
					if newItem and newItem.base then
						if itemLib and type(itemLib.addRuneforgingBaseVariants) == "function" then
							itemLib.addRuneforgingBaseVariants(newItem)
						end
						uniqueList[newItem.name] = newItem
					end
				end
				existing[key] = true
				added = added + 1
			end
		end
	end
	return added
end

return M
