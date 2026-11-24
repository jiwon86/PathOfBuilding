-- 정식 PartyTab이 만드는 텍스트와 가져오기 코드를 같은 계산 상태에서 읽는다.
local support = require("pob_ai.support")
local configspec = require("pob_ai.configspec")
local M = { }

local channels = {
	PartyMemberStats = "PlayerMods", Aura = "Aura", Curse = "Curse",
	["Warcry Skills"] = "Warcry", ["Link Skills"] = "Link", EnemyConditions = "EnemyConditions", EnemyMods = "EnemyMods",
}
local groupTitle = "PoB AI - Luminary companion"
local guardLine = "of Damage from Hits is taken from your Sentinel of Radiance's Life before you"

-- CalcPerform이 계산한 기존 증가·증폭과 태그를 보존하고, 증가분만 원래의 증폭에 앞서 더한다.
function M.linkExport()
	local tab = build.partyTab
	if not tab.enableExportBuffs then return end
	local native = tab:exportBuffs("Link")
	local env = build.calcsTab.mainEnv
	local radius = env.player.modDB:Sum("INC", nil, "LightRadius")
	local rate = 0
	for _, node in pairs(build.spec.allocNodes) do
		if node.ascendancyName == "Luminary" then
			local lines = table.concat(node.sd or { }, " ")
			if lines:find("Light Radius", 1, true) then
				rate = tonumber(lines:match("your Link Skill Buffs on your Mercenary at ([%d%.]+)%%")) or rate
			end
		end
	end
	local effects = support.object()
	local cache = tab.buffExports.Link
	if cache and native ~= "" then
		-- PartyTab은 처음 직렬화한 문자열을 캐시한다. 반복 저장 시 같은 증가분을 두 번 더하지 않는다.
		cache.nativeLinkText = cache.nativeLinkText or native
		local more = { }
		for _, skill in ipairs(env.player.activeSkillList) do
			if skill.skillTypes[SkillType.Link] and not skill.skillFlags.disable then
				more[skill.activeEffect.grantedEffect.name] = skill.skillModList:More(skill.skillCfg, "LinkEffect", "BuffEffect")
			end
		end
		cache.string = ("\n" .. cache.nativeLinkText):gsub("\n([^\n|]+)\n([%-%.%d]+)\n", function(name, base)
			if rate ~= 0 and not more[name] then support.fail("unsupported_link", "no active exporting link skill: " .. name) end
			local effect = tonumber(base)
			if rate ~= 0 then effect = effect + radius * rate / 100 * more[name] end
			effects[name] = effect
			return "\n" .. name .. "\n" .. tostring(effect) .. "\n"
		end):sub(2)
	end
	return { lightRadius = radius, lightRadiusRate = rate, linkEffects = effects }
end

function M.export()
	support.requireBuild()
	local result = M.linkExport()
	if not result then support.fail("party_export_disabled", "enable party export before reading buffs") end
	result.buffs = support.object()
	for name, key in pairs(channels) do
		local value = build.partyTab:exportBuffs(key)
		if value ~= "" then result.buffs[name] = value end
	end
	return result
end

function M.apply(params)
	support.requireBuild()
	local buffs = support.required(params, "buffs", "table")
	local enable = support.optional(params, "export", "boolean", true)
	local personal = support.list(params, "modifiers", true)
	local guardLife = support.optional(params, "guardLife", "number", 0)
	local guardRate = support.optional(params, "guardRate", "number", 0)
	if guardLife < 0 or guardLife ~= math.floor(guardLife) or guardRate < 0 or guardRate >= 100
		or guardRate ~= math.floor(guardRate) or ((guardLife > 0) ~= (guardRate > 0)) then
		support.fail("invalid_argument", "ally life and hit transfer must both be positive whole numbers, or both zero")
	end
	local xml = { attrib = { }, elem = "Party" }
	for name, value in pairs(buffs) do
		if not channels[name] or type(value) ~= "string" then support.fail("invalid_argument", "invalid party channel: " .. tostring(name)) end
		xml[#xml + 1] = { elem = "ImportedBuffs", attrib = { name = name }, value }
	end
	local newTab = new("PartyTab"):PartyTab(build)
	local ok, err = pcall(newTab.Load, newTab, xml)
	if not ok then support.fail("invalid_party", "invalid native PartyTab content: " .. tostring(err)) end
	newTab.enableExportBuffs = enable

	local set = configspec.activeSet()
	local blocks, previouslyManaged = { }, false
	for _, block in ipairs(set.customModsList or { }) do
		if block.title ~= groupTitle then blocks[#blocks + 1] = block
		elseif (block.text or ""):find(guardLine, 1, true) then previouslyManaged = true end
	end
	local lines = { }
	for _, line in ipairs(personal or { }) do
		if type(line) ~= "string" then support.fail("invalid_argument", "party modifier must be text") end
		local _, parsed = configspec.customLine(line)
		if not parsed then support.fail("unsupported_modifier", "cannot apply companion modifier: " .. line) end
		lines[#lines + 1] = line
	end
	if guardLife > 0 then
		-- CalcDefence의 유한한 아군 생명력 풀을 사용한다. 같은 풀을 이미 쓰는 빌드는 덮어쓰지 않는다.
		if not previouslyManaged and (set.input.TotalRadianceSentinelLife or
			(build.calcsTab.mainOutput.RadianceSentinelAllyDamageMitigation or 0) > 0) then
			support.fail("party_pool_in_use", "the native Sentinel of Radiance ally-life pool is already in use")
		end
		lines[#lines + 1] = guardRate .. "% " .. guardLine
	end
	if #lines > 0 then blocks[#blocks + 1] = { title = groupTitle, enabled = true, text = table.concat(lines, "\n") } end
	local oldTab, oldFlag = build.partyTab, build.importTab.controls.enablePartyExportBuffs.state
	local oldBlocks, oldLife = set.customModsList, set.input.TotalRadianceSentinelLife
	build.partyTab, build.savers.Party = newTab, newTab
	build.importTab.controls.enablePartyExportBuffs.state = enable
	set.customModsList = blocks
	if guardLife > 0 or previouslyManaged then set.input.TotalRadianceSentinelLife = guardLife > 0 and guardLife or nil end
	local function rebuild()
		build.configTab:UpdateControls()
		build.configTab:BuildModList()
		build.modFlag = true
		support.rebuild()
	end
	-- 올바른 형태의 파티 텍스트라도 현재 빌드와 함께 계산할 수 없으면 기존 파티 전체를 복구한다.
	local changed, reason = pcall(rebuild)
	if not changed then
		build.partyTab, build.savers.Party = oldTab, oldTab
		build.importTab.controls.enablePartyExportBuffs.state = oldFlag
		set.customModsList, set.input.TotalRadianceSentinelLife = oldBlocks, oldLife
		rebuild()
		error(reason, 0)
	end
	return { export = enable }
end

return M
