-- 장비 화면의 보스전 플라스크 유지율을 해당 계산의 modDB와 슬롯에서 구한다.
local M = { }

function M.automaticCounts(env)
	return env.modDB:Sum("BASE", nil, "LeftActiveMagicUtilityFlasks"), env.modDB:Sum("BASE", nil, "RightActiveMagicUtilityFlasks")
end

local function duration(item, env)
	local base, data, db = item.base.flask, item.flaskData, env.modDB
	local seconds = data.duration * (1 + db:Sum("INC", nil, "FlaskDuration") / 100)
	if not base.life and not base.mana then return seconds end
	local resource
	if base.life and (data.lifeEffectNotRemoved or db:Flag(nil, "LifeFlaskEffectNotRemoved")) then
		resource = "Life"
	elseif base.mana and (data.manaEffectNotRemoved or db:Flag(nil, "ManaFlaskEffectNotRemoved")) then
		resource = "Mana"
	else
		return 0
	end
	local instant = data.instantPerc + db:Sum("BASE", nil, resource .. "FlaskInstantRecovery")
	if instant >= 100 or (instant > 0 and env.player.output[resource .. "RecoveryRateMod"] == 0) then return 0 end
	seconds = seconds / (1 + db:Sum("INC", nil, "FlaskRecoveryRate") / 100)
		/ (1 + db:Sum("INC", nil, "Flask" .. resource .. "RecoveryRate") / 100)
	if resource == "Life" then seconds = seconds / db:More(nil, "FlaskLifeRecoveryRate") end
	return seconds
end

local function uptime(item, env, empty)
	local db, data, base = env.modDB, item.flaskData, item.base.flask
	local seconds = duration(item, env)
	local used = data.chargesUsed * (1 + db:Sum("INC", nil, "FlaskChargesUsed") / 100)
	if seconds <= 0 or used <= 0 then return 0, 0 end
	local chance = db:Sum("BASE", nil, "FlaskChanceNotConsumeCharges")
	if chance >= 100 then return 100, 100 end
	local gain = data.gainMod * (1 + db:Sum("INC", nil, "FlaskChargesGained") / 100)
	local regular = db:Sum("BASE", nil, "FlaskChargesGenerated")
	if base.life then regular = regular + db:Sum("BASE", nil, "LifeFlaskChargesGenerated") end
	if base.mana then regular = regular + db:Sum("BASE", nil, "ManaFlaskChargesGenerated") end
	if not base.life and not base.mana then regular = regular + db:Sum("BASE", nil, "UtilityFlaskChargesGenerated") end
	regular = regular * gain
	local emptyRate = empty * db:Sum("BASE", nil, "FlaskChargesGeneratedPerEmptyFlask") * gain
	for _, mod in ipairs(item.enchantModLines) do
		if mod.line:lower() == "gains no charges during effect" then
			-- 효과가 끝난 뒤에만 다음 사용분을 모은다. 3초·5초 두 주기가 함께 있으면 보장 충전량을 합친다.
			if regular + emptyRate <= 0 then return 0, 0 end
			local lo = 0
			local hi = math.min(regular > 0 and 3 * math.ceil(used / (3 * regular)) or math.huge,
				emptyRate > 0 and 5 * math.ceil(used / (5 * emptyRate)) or math.huge)
			while lo < hi do
				local mid = math.floor((lo + hi) / 2)
				if (mid - mid % 3) * regular + (mid - mid % 5) * emptyRate >= used then
					hi = mid
				else
					lo = mid + 1
				end
			end
			local averageWait = used * (1 - chance / 100) / (regular + emptyRate)
			return 100 * seconds / (seconds + hi), 100 * seconds / (seconds + averageWait)
		end
	end
	-- 네이티브 모드는 초당 충전량이다. 보장분에는 지속시간에 완전히 들어오는 3초·5초 주기만 센다.
	local minimum = ((seconds - seconds % 3) * regular + (seconds - seconds % 5) * emptyRate) / used * 100
	if minimum >= 100 then return 100, 100 end
	local averageUsed = used * (100 - chance) / 100
	local average = (regular + emptyRate) * seconds / averageUsed * 100
	return math.max(0, minimum), math.max(0, math.min(100, average))
end

function M.slots(env)
	local itemsTab = env.build.itemsTab
	local left, right = M.automaticCounts(env)
	local items, magicPositions, empty, magicCount = { }, { }, 0, 0
	-- PoE1은 Flask 1..5, PoE2는 Flask 1..2만 존재하므로 실제 슬롯이 있는 칸만 순회한다.
	local slotCount = 0
	for index = 1, 5 do
		local slot = itemsTab.slots["Flask " .. index]
		if slot then
			slotCount = index
			local item = itemsTab.items[slot.selItemId]
			items[index] = item
			if not item then
				empty = empty + 1
			elseif item.type == "Flask" and item.rarity == "MAGIC" and not (item.baseName:match("Life Flask")
				or item.baseName:match("Mana Flask") or item.baseName:match("Hybrid Flask")) then
				magicCount = magicCount + 1
				magicPositions[index] = magicCount
			end
		end
	end
	local result = { }
	for index = 1, slotCount do
		if itemsTab.slots["Flask " .. index] then
			local item, position = items[index], magicPositions[index]
			local permanent = position ~= nil and (position <= left or position > magicCount - right)
			local minimum, average = 0, 0
			if permanent then
				minimum, average = 100, 100
			elseif item and item.type == "Flask" then
				minimum, average = uptime(item, env, empty)
			end
			result[index] = {
				minUptime = minimum, minUptimeFraction = minimum / 100, avgUptime = average, flaskPermanent = permanent,
				flaskSustained = permanent or (minimum >= 100 and env.flasks[item] == true),
				flaskReplacementSupported = left == 0 and right == 0,
			}
		end
	end
	return result
end

-- 일부 네이티브 효과는 교체 오버라이드를 거치지 않고 실제 슬롯을 읽는다.
-- 해당 케이스 동안만 같은 아이템을 보여 주고, 계산 오류가 나도 원상 복구한다.
function M.withReplacement(override, calculate)
	local tab = build.itemsTab
	local slot = tab.slots[override.repSlotName]
	local original, item = slot.selItemId, override.repItem
	local id, previousId
	if item then
		id, previousId = #tab.items + 1, item.id
		tab.items[id], item.id = item, id
	end
	slot.selItemId = id or 0
	local ok, result = pcall(calculate)
	slot.selItemId = original
	if item then tab.items[id], item.id = nil, previousId end
	if not ok then error(result, 0) end
	return result
end

return M
