-- pob_ai engine bridge commands: tree.*
-- The passive tree of the active spec: listing nodes and changing the allocation.
local support = require("pob_ai.support")
local classes = require("pob_ai.classes")
local passives = require("pob_ai.passives")
local allocation = require("pob_ai.allocation")
local click = require("pob_ai.passive_click")
local catalogue = require("pob_ai.catalogue")
local builds = require("pob_ai.commands.build")
local weaponSets = require("pob_ai.poe2_weapon_set3")
local wsPassives = require("pob_ai.weapon_set3_passives")

local commands = { }

-- Native overlay names follow PassiveTreeView's node type, special socket and bloodline rules.
local function frameKey(tree, node, poe2, activeAscendancy)
	if poe2 then
		if node.type == "AscendClassStart" then
			return tree.secondaryAscendNameMap and tree.secondaryAscendNameMap[node.ascendancyName]
				and "AzmeriAscendClassStart" or node.type
		end
		local overlay = node.nodeOverlay
		if overlay then
			-- PoE2 1.0 웹 익스포트(frame.webp)가 임시 PoE1 플레이스홀더로 묶은 특수 주얼 소켓을
			-- 역병 노터블과 충돌하지 않도록 원본 PoE2 소켓 프레임 키로 분리한다.
			if overlay.alloc == "BlightedNotableFrameAllocated" and node.type == "Socket" then
				if node.iname and node.iname:match("^voices_jewel_slot") then
					return "SinisterSocket"
				end
				return "DeliriumSocket"
			end
			if overlay.alloc == "JewelSocketAltActive" and node.containJewelSocket then
				if node.ascendancyName == "Abyssal Lich" or activeAscendancy == "Abyssal Lich" then
					return "AbyssLichSocket"
				end
				return "LichSocket"
			end
			return overlay.alloc
		end
		return node.containJewelSocket and "Socket" or node.type
	end

	local bloodline = tree.bloodlineSpritePrefixes and tree.bloodlineSpritePrefixes[node.ascendancyName]
	if node.type == "ClassStart" then
		return node.startArt and "ClassStart:" .. node.startArt or node.type
	elseif node.type == "AscendClassStart" then
		return bloodline and "AscendClassStart:" .. bloodline or node.type
	elseif node.type == "Socket" then
		local key = node.expansionJewel and "SocketAlt" or "Socket"
		return node.name == "Charm Socket" and "Azmeri" .. key or key
	end
	if node.type == "Notable" or node.type == "Keystone" then
		local conqueror = node.conqueredBy and node.conqueredBy.conqueror
		if conqueror and conqueror.type and conqueror.type:match("^abyss_") then
			return "Abyss" .. (node.ascendancyName and "Ascendancy" or node.type)
		elseif node.isBlightcore and node.type == "Notable" then
			return "BlightNotable"
		elseif node.isBlighted and node.type == "Notable" then
			return "BlightedNotable"
		end
	end
	if node.type == "Normal" or node.type == "Notable" then
		if bloodline then return "Ascend" .. node.type .. ":" .. bloodline end
		if node.ascendancyName then return "Ascend" .. node.type end
	end
	return node.type
end

-- Legacy portraits are standalone PNGs. The headless ImageSize stub reports 1x1.
local function portraitSize(tree, name)
	local sprites = tree.spriteMap[name] or { }
	local sprite = sprites.ascendancy or sprites.ascendancyBackground or sprites.azmeriBackground
	if not sprite then
		for category, rect in pairs(sprites) do
			if category:match("Bloodline$") then sprite = rect; break end
		end
	end
	if sprite then return sprite.width, sprite.height end

	local filename = name .. ".png"
	local image = io.open("TreeData/" .. filename, "rb")
		or io.open("TreeData/" .. tree.treeVersion .. "/" .. filename, "rb")
	if not image then return nil end
	local header = image:read(24)
	image:close()
	if not header or #header ~= 24 or header:sub(1, 8) ~= "\137PNG\r\n\26\n"
		or header:sub(13, 16) ~= "IHDR" then return nil end
	local function uint32(offset)
		local a, b, c, d = header:byte(offset, offset + 3)
		return ((a * 256 + b) * 256 + c) * 256 + d
	end
	return uint32(17), uint32(21)
end

local function ascendancyBackdropLayout(tree, poe2)
	local backdrops = support.array()
	local function label(id)
		local entry = tree.ascendNameMap[id]
		return entry and entry.ascendClass.name or id
	end
	if poe2 then
		-- PassiveTreeView uses the background's center and half-size directly.
		for _, entry in pairs(tree.ascendNameMap) do
			local ascendancy = entry.ascendClass
			local bg = ascendancy.background
			if bg then
				backdrops[#backdrops + 1] = {
					name = ascendancy.name, asset = bg.image,
					x = bg.x * tree.scaleImage, y = bg.y * tree.scaleImage,
					width = bg.width * 2, height = bg.height * 2,
					replace = ascendancy.replace and label(ascendancy.replace),
					replaceBy = ascendancy.replaceBy and label(ascendancy.replaceBy),
				}
			end
		end
	else
		-- PoE1 draws the chosen image at the group center and scales by 1.33 in DrawAsset.
		for _, group in pairs(tree.groups) do
			if group.isAscendancyStart and group.ascendancyName and not group.isProxy then
				local id = group.ascendancyName
				local asset = "Classes" .. id
				local width, height = portraitSize(tree, asset)
				if width and height then
					backdrops[#backdrops + 1] = {
						name = label(id), asset = asset, x = group.x, y = group.y,
						width = width * 2 * 1.33, height = height * 2 * 1.33,
						isSecondary = tree.secondaryAscendNameMap and tree.secondaryAscendNameMap[id] and true or nil,
					}
				end
			end
		end
	end
	table.sort(backdrops, function(a, b) return a.name < b.name end)
	return backdrops
end

-- PassiveTreeView draws a class or ascendancy portrait at the same class background
-- center and uses DrawAsset's doubled dimensions regardless of the selected asset.
local function centerPortraitLayout(tree)
	local portraits = support.object()
	for _, class in pairs(tree.classes) do
		local bg = class.background
		if bg then
			local ascendancies = support.object()
			for _, ascendancy in pairs(class.classes) do
				if ascendancy.background then
					ascendancies[ascendancy.name] = ascendancy.background.image
				end
			end
			local cx = bg.x * tree.scaleImage
			local cy = bg.y * tree.scaleImage
			local startNode = class.startNodeId and tree.nodes[class.startNodeId] or nil
			local startAngle = startNode and (math.pi / 2 + math.atan2(startNode.y - cy, startNode.x - cx)) or nil
			portraits[class.name] = {
				x = cx, y = cy,
				width = bg.width * 2, height = bg.height * 2,
				defaultAsset = bg.image, ascendancyAssets = ascendancies,
				bgAsset = bg.bg and "BGTree" or nil,
				bgWidth = bg.bg and bg.bg.width * 2 or nil,
				bgHeight = bg.bg and bg.bg.height * 2 or nil,
				activeAsset = bg.active and "BGTreeActive" or nil,
				activeWidth = bg.active and bg.active.width * 2 or nil,
				activeHeight = bg.active and bg.active.height * 2 or nil,
				startAngle = startAngle,
			}
		end
	end
	return portraits
end

-- PoE1 직업별 원형 섹터 배경 문양 (PassiveTreeView.lua:560-578 원본 좌표와 동일)
local POE1_CLASS_BACKDROPS = {
	[1] = { asset = "BackgroundStr", x = -2750, y = 1600 },
	[2] = { asset = "BackgroundDex", x = 2550, y = 1600 },
	[3] = { asset = "BackgroundInt", x = -250, y = -2200 },
	[4] = { asset = "BackgroundStrDex", x = -150, y = 2350 },
	[5] = { asset = "BackgroundStrInt", x = -2100, y = -1500 },
	[6] = { asset = "BackgroundDexInt", x = 2350, y = -1950 },
}

local function classBackdropLayout(tree)
	local backdrops = support.object()
	for classId, class in pairs(tree.classes) do
		local spec = POE1_CLASS_BACKDROPS[classId]
		if spec and class.name then
			backdrops[class.name] = { asset = spec.asset, x = spec.x, y = spec.y }
		end
	end
	return backdrops
end

-- 패시브 클러스터 원형 그룹 배경 문양 (PoE1 PSGroupBackground1~3 / 클러스터 주얼 Alt / PoE2 group.background)
local function groupBackdropLayout(spec, poe2, dynamic)
	local groups = support.array()
	local tree = spec.tree
	if poe2 then
		for _, group in pairs(tree.groups) do
			if not group.isProxy and group.background and group.background.image then
				local bg = group.background
				local gx = bg.offsetX and (group.x + bg.offsetX) or (group.x * tree.scaleImage)
				local gy = bg.offsetY and (group.y + bg.offsetY) or (group.y * tree.scaleImage)
				groups[#groups + 1] = {
					x = gx, y = gy, asset = bg.image,
					isHalf = bg.isHalfImage ~= nil or nil,
				}
			end
		end
	else
		local function appendGroup(group, isExpansion)
			if not group or group.isProxy or group.ascendancyName or not group.oo then return end
			if group.oo[3] then
				groups[#groups + 1] = {
					x = group.x, y = group.y,
					asset = isExpansion and "GroupBackgroundLargeHalfAlt" or "PSGroupBackground3",
					isHalf = true,
				}
			elseif group.oo[2] then
				groups[#groups + 1] = {
					x = group.x, y = group.y,
					asset = isExpansion and "GroupBackgroundMediumAlt" or "PSGroupBackground2",
				}
			elseif group.oo[1] then
				groups[#groups + 1] = {
					x = group.x, y = group.y,
					asset = isExpansion and "GroupBackgroundSmallAlt" or "PSGroupBackground1",
				}
			end
		end
		for _, group in pairs(tree.groups) do
			appendGroup(group, false)
		end
		if dynamic and spec.subGraphs then
			for _, subGraph in pairs(spec.subGraphs) do
				appendGroup(subGraph.group, true)
			end
		end
	end
	table.sort(groups, function(a, b)
		if a.x ~= b.x then return a.x < b.x end
		if a.y ~= b.y then return a.y < b.y end
		return a.asset < b.asset
	end)
	return groups
end

-- BuildArc's first vertex is the orbit center in tree space, including for split arcs.
-- Put each circle on the lower endpoint so the two directions share one description.
local function addOrbitCenters(tree, byId)
	for _, link in ipairs(tree.connectors) do
		if link.type and link.type:match("^Orbit%d+$") then
			local a, b = math.min(link.nodeId1, link.nodeId2), math.max(link.nodeId1, link.nodeId2)
			if byId[a] and byId[b] then
				local vert = link.vert.Normal
				local node = byId[a]
				node.arcs = node.arcs or support.object()
				node.arcs[tostring(b)] = { orbitX = vert[1], orbitY = vert[2] }
			end
		end
	end
end

local function groupCenters(tree)
	local centers = support.object()
	for id, group in pairs(tree.groups) do
		if not group.isProxy then
			centers[tostring(id)] = { x = group.x * tree.scaleImage, y = group.y * tree.scaleImage }
		end
	end
	return centers
end

--- Fixed tree coordinates belong to the tree version. Spec nodes also include equipped clusters
--- and the display text of transformed nodes, so the dynamic layout belongs to this build.
commands["tree.layout"] = function(params)
	local spec = support.requireBuild().spec
	local poe2 = support.isPoE2
	local dynamic = support.optional(params, "includeDynamic", "boolean", false)
	local source = dynamic and spec.nodes or spec.tree.nodes
	local nodes, byId = support.array(), { }
	for _, node in pairs(source) do
		if node.x and node.y and not node.isProxy and not (node.group and node.group.isProxy)
			and (not dynamic or not node.variantRequirement or spec:IsNodeVariantVisible(node)) then
			local override = dynamic and node.type == "Mastery" and spec.hashOverrides and spec.hashOverrides[node.id]
			local baseNode = dynamic and spec.tree.nodes[node.id] or node
			local art = override or node
			local entry = {
				id = node.id, x = node.x, y = node.y, type = node.type, name = node.dn,
				stats = support.array({ unpack(node.sd or { }) }), linked = support.array(),
				group = tonumber(node.g) or support.null, orbit = node.o or support.null,
				-- 동적 트리에서 대체 전직(Abyssal Lich 등)이 노드 일부의 ascendancyName만 바꿔도 원본 전직 그래프 연결이 끊어지지 않도록 기본 ascendancyName을 유지한다.
				ascendancy = (baseNode and baseNode.ascendancyName) or node.ascendancyName or support.null,
				icon = art.icon and art.icon ~= "" and art.icon or nil,
				activeIcon = override and art.icon or art.activeIcon,
				inactiveIcon = override and art.icon or art.inactiveIcon,
				activeEffectImage = art.activeEffectImage,
				isAscendancyStart = node.type == "AscendClassStart",
				isAttribute = node.isAttribute and true or nil,
				containsJewelSocket = node.containJewelSocket or nil,
				-- 포인트 소모 없는 무료 노드 및 반경 미적용 불길한 주얼 소켓·다중 선택 노드 메타데이터 노출
				isFreeAllocate = (node.isFreeAllocate or (baseNode and baseNode.isFreeAllocate)) and true or nil,
				isMultipleChoice = (node.isMultipleChoice or (baseNode and baseNode.isMultipleChoice)) and true or nil,
				isMultipleChoiceOption = (node.isMultipleChoiceOption or (baseNode and baseNode.isMultipleChoiceOption)) and true or nil,
				sinister = (node.sinister or (baseNode and baseNode.sinister)) and true or nil,
				frameKey = frameKey(spec.tree, node, poe2, dynamic and spec.curAscendClassName or nil),
			}
			-- PoE2 오라클("The Unseen Path") 등 선행 해금 제약(unlockConstraint) 메타데이터 노출
			local unlock = node.unlockConstraint or (baseNode and baseNode.unlockConstraint)
			if type(unlock) == "table" and type(unlock.nodes) == "table" and #unlock.nodes > 0 then
				local reqNodes = support.array()
				for _, reqId in ipairs(unlock.nodes) do
					if type(reqId) == "number" then
						reqNodes[#reqNodes + 1] = reqId
					end
				end
				if #reqNodes > 0 then
					entry.unlockConstraint = {
						ascendancy = type(unlock.ascendancy) == "string" and unlock.ascendancy or nil,
						nodes = reqNodes,
					}
				end
			end
			-- 성유(PoE1)·액체 감정(PoE2) 목걸이 할당 레시피 메타데이터 노출
			local recipe = node.recipe or (baseNode and baseNode.recipe)
			if type(recipe) == "table" and #recipe > 0 then
				entry.recipe = support.array({ unpack(recipe) })
			end
			-- 키스톤·전직 노터블 서사 텍스트(flavourText) 노출 (PoE1 테이블·PoE2 문자열 모두 줄 배열로 정규화)
			local rawFlavour = node.flavourText or (baseNode and baseNode.flavourText)
			if type(rawFlavour) == "string" and rawFlavour:match("%S") then
				local flines = support.array()
				for line in (rawFlavour:gsub("\r\n", "\n"):gsub("\r", "\n") .. "\n"):gmatch("(.-)\n") do
					local trimmed = line:match("^%s*(.-)%s*$")
					if trimmed ~= "" then
						flines[#flines + 1] = trimmed
					end
				end
				if #flines > 0 then
					entry.flavourText = flines
				end
			elseif type(rawFlavour) == "table" and #rawFlavour > 0 then
				local flines = support.array()
				for _, line in ipairs(rawFlavour) do
					if type(line) == "string" then
						for sub in (line:gsub("\r\n", "\n"):gsub("\r", "\n") .. "\n"):gmatch("(.-)\n") do
							local trimmed = sub:match("^%s*(.-)%s*$")
							if trimmed ~= "" then
								flines[#flines + 1] = trimmed
							end
						end
					end
				end
				if #flines > 0 then
					entry.flavourText = flines
				end
			end
			passives.describeVariant(spec, node, entry, dynamic)
			if not poe2 and node.type == "Mastery" and type(node.masteryEffects) == "table" and #node.masteryEffects > 0 then
				-- PoE1 숙련 노드의 선택 가능한 효과 목록을 정적·동적 레이아웃에 노출해 웹 선택 UI에서 직접 선택할 수 있게 한다.
				local mOpts = support.array()
				for _, option in ipairs(node.masteryEffects) do
					local eff = spec.tree.masteryEffects and spec.tree.masteryEffects[option.effect]
					if eff then
						local lines = support.array()
						for _, ln in ipairs(eff.sd or { }) do
							if type(ln) == "string" and ln:match("%S") then
								lines[#lines + 1] = ln
							end
						end
						mOpts[#mOpts + 1] = { id = option.effect, stats = lines }
					end
				end
				if #mOpts > 0 then
					entry.masteryEffects = mOpts
				end
			end
			if node.isAttribute and node.options then
				local opts = support.array()
				for optIdx, opt in ipairs(node.options) do
					if not dynamic or click.attributeUnlocked(spec, node, opt) then
						opts[#opts + 1] = {
							index = optIdx,
							name = opt.dn or opt.name,
							icon = opt.icon,
							stats = support.array({ unpack(opt.sd or opt.stats or { }) }),
							unlockedBy = opt.unlockedBy and support.array({ unpack(opt.unlockedBy) }) or nil,
						}
					end
				end
				entry.attributeOptions = opts
			end
			-- PoE2 직업·전직별 분기 시작/어센던시 노드(isSwitchable) 메타데이터 노출 (PassiveSpec.lua:1547 기준)
			if not dynamic and node.isSwitchable and type(node.options) == "table" then
				local swOpts = support.object()
				local hasSwOpt = false
				for optKey, opt in pairs(node.options) do
					if type(optKey) == "string" and type(opt) == "table" then
						swOpts[optKey] = {
							id = type(opt.id) == "number" and opt.id or nil,
							name = opt.dn or opt.name or node.dn,
							icon = opt.icon and opt.icon ~= "" and opt.icon or nil,
							stats = support.array({ unpack(opt.sd or opt.stats or { }) }),
						}
						hasSwOpt = true
					end
				end
				if hasSwOpt then
					entry.switchableOptions = swOpts
				end
			elseif dynamic and baseNode and baseNode.isSwitchable and type(baseNode.options) == "table" and not node.conqueredBy then
				local chosen = (spec.curClassName and baseNode.options[spec.curClassName])
					or (spec.curAscendClassName and baseNode.options[spec.curAscendClassName])
				if chosen and type(chosen.id) == "number" then
					entry.variantId = chosen.id
				end
			end
			if not poe2 and entry.icon and (node.type == "Normal" or node.type == "Notable" or node.type == "Keystone") then
				entry.iconKey = node.type:lower() .. ":" .. entry.icon
			end
			-- PoE2 오라클(The Unseen Path) 등 조건부 히든 노드의 해금 제약 메타데이터를 프론트 렌더링 필터용으로 노출한다.
			if node.unlockConstraint and type(node.unlockConstraint.nodes) == "table" and #node.unlockConstraint.nodes > 0 then
				local reqNodes = support.array()
				for _, reqId in ipairs(node.unlockConstraint.nodes) do
					if type(reqId) == "number" then
						reqNodes[#reqNodes + 1] = reqId
					end
				end
				if #reqNodes > 0 then
					entry.unlockConstraintNodes = reqNodes
					if type(node.unlockConstraint.ascendancy) == "string" and node.unlockConstraint.ascendancy ~= "" then
						entry.unlockConstraintAscendancy = node.unlockConstraint.ascendancy
					end
				end
			end
			byId[node.id] = entry
			nodes[#nodes + 1] = entry
		end
	end
	for _, node in pairs(source) do
		local entry = byId[node.id]
		if entry then
			local links = dynamic and node.linked or node.linkedId
			for _, other in ipairs(links or { }) do
				local id = type(other) == "table" and other.id or other
				if byId[id] then entry.linked[#entry.linked + 1] = id end
			end
			table.sort(entry.linked)
			-- 연결선 없이 레시피(성유/주입)만으로 부여되는 히든 성유 전용 노드 판별 (entry.ascendancy는 support.null일 수 있으므로 원본 ascendancyName 검사)
			local baseNode = spec.tree.nodes[node.id]
			local recipe = node.recipe or (baseNode and baseNode.recipe)
			local ascName = node.ascendancyName or (baseNode and baseNode.ascendancyName)
			if #entry.linked == 0 and type(recipe) == "table" and #recipe > 0
				and not ascName and node.type ~= "ClassStart"
				and node.type ~= "AscendClassStart" and node.type ~= "Mastery"
				and node.type ~= "OnlyImage" then
				entry.isAnointOnly = true
			end
		end
	end
	if poe2 then addOrbitCenters(spec.tree, byId) end
	table.sort(nodes, function(a, b) return a.id < b.id end)
	local game = poe2 and "poe2" or "poe1"
	return support.object({
		game = game, treeVersion = spec.treeVersion, nodes = nodes,
		characterClasses = classes.list(spec),
		ascendancies = ascendancyBackdropLayout(spec.tree, poe2),
		centerPortraits = poe2 and centerPortraitLayout(spec.tree) or nil,
		groupCenters = poe2 and groupCenters(spec.tree) or nil,
		groups = groupBackdropLayout(spec, poe2, dynamic),
		classBackdrops = (not poe2) and classBackdropLayout(spec.tree) or nil,
	})
end

commands["tree.cluster_nodes"] = function(params)
	local spec = support.requireBuild().spec
	local socket = passives.node(spec, support.required(params, "socket", "number"))
	if not socket.expansionJewel then support.fail("invalid_argument", "expected a cluster socket node") end
	local nodes = support.array()
	for _, graph in pairs(spec.subGraphs) do
		if graph.parentSocket.id == socket.id then
			for _, node in ipairs(graph.nodes) do
				if node.type == "Socket" or node.type == "Notable" or node.type == "Normal" or node.type == "Keystone" then
					nodes[#nodes + 1] = passives.describe(spec, node, true)
				end
			end
			break
		end
	end
	table.sort(nodes, function(a, b) return a.id < b.id end)
	return { nodes = nodes }
end

commands["tree.anoints"] = function()
	local spec = support.requireBuild().spec
	local nodes = support.array()
	for _, node in pairs(spec.tree.nodes) do
		if node.recipe and #node.recipe >= 1 then
			local lines = passives.unsupportedLines(node)
			nodes[#nodes + 1] = { id = node.id, name = node.dn, allocated = spec.allocNodes[node.id] ~= nil,
				unsupported = #lines > 0 or not (spec.tree.notableMap[node.dn:lower()] or spec.tree.ascendancyMap[node.dn:lower()]),
				hidden = node.isBlighted == true }
		end
	end
	table.sort(nodes, function(a, b) return a.id < b.id end)
	return { nodes = nodes }
end

local function result(spec, extra)
	local value = extra or { }
	value.points = passives.points(spec)
	if spec.allocMode ~= nil then
		local modes, dormant = support.object(), support.object()
		for nodeId, node in pairs(spec.allocNodes) do
			if node.allocMode and node.allocMode > 0 then modes[tostring(nodeId)] = node.allocMode end
		end
		for nodeId, choice in pairs(spec.weaponSetDormant or { }) do
			local key = tostring(nodeId)
			dormant[key] = choice.mode
			if choice.mode > 0 then modes[key] = choice.mode end
		end
		value.weaponSets, value.dormantWeaponSets = modes, dormant
	end
	return support.object(value)
end

--- JSON object keys are strings; mastery selections are keyed by node id. Every selection has to belong
--- to a mastery that is part of the requested tree.
local function masterySelections(spec, raw, requestedIds)
	local selections = { }
	if raw == nil or raw == support.null then
		return selections
	end
	if type(raw) ~= "table" then
		support.fail("invalid_argument", "'masteryEffects' must be an object of mastery node id to effect id")
	end
	local requested = { }
	for _, nodeId in ipairs(requestedIds) do
		requested[nodeId] = true
	end
	for nodeKey, effectId in pairs(raw) do
		local nodeId = tonumber(nodeKey)
		if not nodeId then
			support.fail("invalid_argument", "mastery node id '" .. tostring(nodeKey) .. "' is not a number")
		end
		local node = passives.node(spec, nodeId)
		if node.type ~= "Mastery" then
			support.fail("invalid_argument", "node " .. nodeId .. " (" .. tostring(node.dn) .. ") is not a mastery")
		end
		if not requested[nodeId] then
			support.fail("invalid_argument", "'masteryEffects' selects an effect for mastery " .. nodeId .. " (" .. tostring(node.dn) .. "), which is not in 'nodes'")
		end
		passives.masteryEffect(spec, node, effectId)
		for otherId, otherEffect in pairs(selections) do
			if otherEffect == effectId then
				support.fail("invalid_argument", "mastery effect " .. effectId .. " is selected on both node " .. otherId .. " and node " .. nodeId)
			end
		end
		selections[nodeId] = effectId
	end
	return selections
end

--- List passive nodes with their current state. Optional filters:
---   allocated: boolean, types: ["Normal"|"Notable"|"Keystone"|"Mastery"|"Socket"|...],
---   maxPathDist: only nodes reachable with at most that many points (allocated nodes count as 0)
---   paths: boolean; nodes that can be allocated also list the `path` of nodes that takes
commands["tree.nodes"] = function(params)
	local spec = support.requireBuild().spec
	local allocated = support.optional(params, "allocated", "boolean")
	local maxPathDist = support.optional(params, "maxPathDist", "number")
	local paths = support.optional(params, "paths", "boolean", false)
	local ascendancy = support.optional(params, "ascendancy", "string")
	local refundMetadata = support.optional(params, "refundMetadata", "boolean", false)
	local calc, clusterSockets
	if refundMetadata then
		local actor = build.calcsTab.mainEnv.player
		local skill = actor.mainSkill
		calc = { db = skill and skill.skillModList or actor.modDB, cfg = skill and skill.skillCfg }
		clusterSockets = { }
		for _, graph in pairs(spec.subGraphs or { }) do
			for _, node in ipairs(graph.nodes) do
				clusterSockets[node.id] = graph.parentSocket.id
			end
		end
	end
	local typeSet
	local types = support.list(params, "types", true)
	if types then
		typeSet = { }
		for _, nodeType in ipairs(types) do
			typeSet[nodeType] = true
		end
	end

	local nodes = support.array()
	for _, node in pairs(spec.nodes) do
		local include = (allocated == nil or (node.alloc == true) == allocated) and (not typeSet or typeSet[node.type])
			and (not ascendancy or node.ascendancyName == ascendancy)
		if include and maxPathDist then
			include = (passives.pathDist(node) or math.huge) <= maxPathDist
		end
		if include then
			local info = passives.describe(spec, node, paths)
			if refundMetadata and info.allocated then
				info.modifiers = catalogue.passiveLines(node, calc)
				info.clusterSocket = clusterSockets[node.id]
			end
			nodes[#nodes + 1] = info
		end
	end
	table.sort(nodes, function(a, b)
		return a.id < b.id
	end)
	return result(spec, { treeVersion = spec.treeVersion, nodes = nodes })
end

--- Why PoB did not allocate the requested nodes. Has to run while the refused tree is still applied.
local function describeDropped(spec, missing, selections)
	local dropped = support.array()
	for _, nodeId in ipairs(missing) do
		local node = spec.nodes[nodeId]
		local reason = "not connected to the class start"
		if not node then
			reason = "no allocated cluster jewel provides this passive"
		elseif node.type == "Mastery" and not selections[nodeId] then
			reason = "mastery without a selected effect"
		elseif node.ascendancyName and node.ascendancyName ~= spec.curAscendClassBaseName
			and not (spec.curSecondaryAscendClass and node.ascendancyName == spec.curSecondaryAscendClass.id) then
			reason = "belongs to another ascendancy"
		end
		dropped[#dropped + 1] = { id = nodeId, name = node and node.dn or nil, reason = reason }
	end
	return dropped
end

--- Put a captured allocation back after a refused change. A tree that does not come back as it was
--- would leave the build in an unknown state, so that is checked too.
local function restore(spec, previous)
	allocation.apply(spec, previous)
	local missing, unrequested = allocation.difference(spec, previous.nodeIds)
	support.rebuild()
	if #missing > 0 or #unrequested > 0 then
		support.fail("internal", "the previous passive tree could not be restored", { missing = support.array(missing), unrequested = support.array(unrequested) })
	end
end

--- Replace the whole allocation. `nodes` lists every passive to allocate, including the ones cluster
--- jewels add (start nodes are implied and may not be listed), `masteryEffects` maps mastery node ids
--- to effect ids, `className`/`ascendClassName` optionally change the class. A tree is either applied
--- exactly or not at all: when PoB cannot allocate a requested node the previous tree is kept and the
--- error names the nodes.
commands["tree.set"] = function(params)
	local spec = support.requireBuild().spec
	local requested = allocation.requestedNodeIds(spec, support.list(params, "nodes"))
	local selections = masterySelections(spec, params.masteryEffects, requested)

	local previous = allocation.capture(spec)
	for _, nodeId in ipairs(requested) do
		if wsPassives.isMastery(spec, spec.nodes[nodeId]) and not previous.weaponSets[nodeId]
			and not (spec.weaponSetDormant and spec.weaponSetDormant[nodeId]) then
			support.fail("invalid_argument", "allocate weapon mastery " .. nodeId .. " using an explicit weapon set")
		end
	end
	local selectedBefore = support.itemSelections()
	local classId, ascendClassId = previous.classId, previous.ascendClassId
	local className = support.optional(params, "className", "string")
	local ascendClassName = support.optional(params, "ascendClassName", "string")
	if className then
		classId, ascendClassId = classes.resolve(spec, className, ascendClassName)
	elseif ascendClassName then
		classId, ascendClassId = classes.resolve(spec, spec.curClassName, ascendClassName)
	end

	allocation.apply(spec, {
		classId = classId,
		ascendClassId = ascendClassId,
		secondaryAscendClassId = previous.secondaryAscendClassId,
		nodeIds = requested,
		weaponSets = previous.weaponSets,
		masterySelections = selections,
	})
	local missing, unrequested = allocation.difference(spec, requested)
	if #missing > 0 then
		local dropped = describeDropped(spec, missing, selections)
		restore(spec, previous)
		support.fail("invalid_tree", #dropped .. " requested node(s) cannot be allocated; the previous tree was kept", { dropped = dropped })
	end
	if #unrequested > 0 then
		restore(spec, previous)
		support.fail("internal", "Path of Building allocated " .. #unrequested .. " passive(s) that were not requested; the previous tree was kept", { unrequested = support.array(unrequested) })
	end

	build.modFlag = true
	support.rebuild()
	return result(spec, { displaced = support.displacedSlots(selectedBefore) })
end

-- AllocNode/DeallocNode still rebuild native paths on every click. Only defer
-- the full calculation for plain scalar passives, whose effects can be read at
-- the end. A full frame can change item slots, granted nodes, skills or level.
local function needsFrame(spec, node)
	if build.characterLevelAutoMode or (node.type ~= "Normal" and node.type ~= "Notable")
		or node.ascendancyName or node.containJewelSocket or node.expansionJewel
		or node.isGrantedPassive or node.isFreeAllocate or node.isMultipleChoice or node.isMultipleChoiceOption
		or node.conqueredBy or node.unlockConstraint or (spec.jewels[node.id] or 0) ~= 0
		or not node.modList or (node.grantedSkills and next(node.grantedSkills)) then return true end
	for _, mod in ipairs(node.modList) do
		-- PoB marks each neighbour of a class start for conditional item stats (Pure Talent).
		local startCondition = mod.type == "FLAG" and mod.name:match("^Condition:ConnectedTo%a+Start$")
		local scalar = type(mod.value) == "number" and (mod.type == "BASE" or mod.type == "INC" or mod.type == "MORE")
		if not (scalar or startCondition) or mod.name == "ExtraPoints" or mod.name == "PassivePointsToWeaponSetPoints" then
			return true
		end
	end
	return false
end

--- Allocate one node the way a click in PoB's tree does: together with the shortest path to it, or
--- alone when a jewel such as Intuitive Leap covers it. A mastery needs `masteryEffect`; calling this for
--- an allocated mastery changes its effect. PoE2 attribute nodes accept `attribute`/`attributeIndex` and
--- PoE2 패시브는 공용 0과 해금된 무기 세트 1~3에 할당할 수 있다.
local function allocate(spec, params, batching)
	local node = passives.node(spec, support.required(params, "nodeId", "number"))
	local effectId = support.optional(params, "masteryEffect", "number")
	local variantId = support.optional(params, "variantEffect", "number")
	local rawAttrIndex = support.optional(params, "attributeIndex", "number")
	local rawAttrName = support.optional(params, "attribute", "string")
	local rawWeaponSet = support.optional(params, "weaponSet", "number")
	if passives.isStart(node) then
		support.fail("invalid_argument", "node " .. node.id .. " is a start node; use build.set_class")
	end
	if spec.weaponSetDormant and spec.weaponSetDormant[node.id] then
		support.fail("invalid_argument", "remove the inactive weapon-set allocation before allocating node " .. node.id)
	end

	if variantId then passives.variantOption(spec, node, variantId) end
	local attrIdx = click.attributeIndex(spec, node, rawAttrIndex, rawAttrName)
	if batching and rawAttrIndex and rawAttrName and click.attributeIndex(spec, node, nil, rawAttrName) ~= attrIdx then
		support.fail("invalid_argument", "attribute and attributeIndex select different attributes")
	end
	local pathAttr = support.optional(params, "pathAttributeIndex", "number")
	if pathAttr ~= nil and (not spec.SwitchAttributeNode or pathAttr < 1 or pathAttr ~= math.floor(pathAttr)) then
		support.fail("invalid_argument", "pathAttributeIndex must be a positive PoE2 attribute index")
	end
	local weaponSet = click.weaponSet(spec, node, rawWeaponSet)
	local path = not node.alloc and click.path(spec, node, weaponSet)
	if path then pathAttr = click.pathAttribute(spec, path, attrIdx or pathAttr) end
	local refresh = batching and (needsFrame(spec, node) or (node.alloc and weaponSet ~= nil and weaponSet ~= (node.allocMode or 0)))
	if batching and not refresh and path then
		for _, part in ipairs(path) do
			if not part.alloc and needsFrame(spec, part) then refresh = true; break end
		end
	end

	local prevAllocMode = spec.allocMode
	if weaponSet ~= nil and spec.allocMode ~= nil then
		spec.allocMode = weaponSet
	end

	local function finishAllocMode()
		if prevAllocMode ~= nil then
			spec.allocMode = prevAllocMode
		end
	end

	local pathIds = { }
	local modifyingExisting = false
	if not node.alloc then
		for index = #path, 1, -1 do pathIds[#pathIds + 1] = path[index].id end
	elseif node.type == "Mastery" then
		modifyingExisting = true
	elseif variantId or attrIdx ~= nil or (weaponSet ~= nil and (node.allocMode or 0) ~= weaponSet) then
		modifyingExisting = true
	else
		finishAllocMode()
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") is already allocated")
	end

	if node.type == "Mastery" then
		if not effectId then
			finishAllocMode()
			support.fail("invalid_argument", "node " .. node.id .. " is a mastery; give 'masteryEffect'")
		end
		local effect = passives.masteryEffect(spec, node, effectId)
		passives.requireMasteryEffectFree(spec, node, effectId)
		-- Same steps as TreeTab:SaveMasteryPopup.
		node.sd = effect.sd
		node.allMasteryOptions = false
		node.reminderText = { "Tip: Right click to select a different effect" }
		spec.tree:ProcessStats(node)
		spec.masterySelections[node.id] = effect.id
		if not node.alloc then
			spec:AllocNode(node)
		end
	else
		if effectId then
			finishAllocMode()
			support.fail("invalid_argument", "node " .. node.id .. " is not a mastery and takes no 'masteryEffect'")
		end
		-- TreeTab:ModifyVariantPopup switches first, then rebuilds the active
		-- branch, refunding dependents whose variantRequirement no longer holds.
		if variantId and not spec:SwitchVariantNode(node.id, variantId) then
			finishAllocMode()
			support.fail("invalid_argument", "could not select variant effect " .. variantId .. " for node " .. node.id)
		end
		if not modifyingExisting then
			if pathAttr ~= nil then spec.attributeIndex = pathAttr end
			spec:AllocNode(node)
			if attrIdx ~= nil and node.isAttribute then
				spec:SwitchAttributeNode(node.id, attrIdx)
				spec:BuildAllDependsAndPaths()
			end
		else
			-- 이미 할당된 노드의 무기 세트(0/1/2) 전환 및 스탯(힘/민/지) 변경
			if weaponSet ~= nil and spec.allocMode ~= nil and (node.allocMode or 0) ~= weaponSet then
				local previous = allocation.capture(spec)
				local updated = allocation.capture(spec)
				if weaponSet == 0 then
					-- 무기 세트 노드를 공용 일반 노드로 승격 시 루트까지 연결된 무기 세트 선행 경로도 함께 승격
					local rootPath = spec.GetAllocationPath and spec:GetAllocationPath(node, node.allocMode or 0, true, node)
					if rootPath then
						for _, pNode in ipairs(rootPath) do
							updated.weaponSets[pNode.id] = nil
						end
					end
					updated.weaponSets[node.id] = nil
				else
					-- 이미 할당된 공용/타세트 분기를 무기 세트 I·II로 전환할 때는 실제로 할당된 하위 의존 노드만 일괄 전환
					local deps = (node.depends and #node.depends > 0) and node.depends or { node }
					for _, dep in ipairs(deps) do
						if dep.alloc then
							if click.weaponSetForbidden(dep) then
								finishAllocMode()
								support.fail("invalid_argument", "node " .. dep.id .. " (" .. tostring(dep.dn) .. ") cannot be allocated to a weapon set")
							end
							if dep.allocMode and dep.allocMode ~= 0 and dep.allocMode ~= weaponSet then
								finishAllocMode()
								support.fail("invalid_tree", "cannot switch node " .. node.id .. " (" .. tostring(node.dn) .. ") to weapon set " .. weaponSet .. " because dependent node " .. dep.id .. " (" .. tostring(dep.dn) .. ") belongs to weapon set " .. dep.allocMode)
							end
							updated.weaponSets[dep.id] = weaponSet
						end
					end
					updated.weaponSets[node.id] = weaponSet
				end
				allocation.apply(spec, updated)
				local missing, unrequested = allocation.difference(spec, previous.nodeIds)
				if #missing > 0 or #unrequested > 0 then
					restore(spec, previous)
					finishAllocMode()
					support.fail("invalid_tree", "cannot switch node " .. node.id .. " (" .. tostring(node.dn) .. ") to weapon set " .. weaponSet .. " without disconnecting dependent passives")
				end
				node = spec.nodes[node.id] or node
			end
			if attrIdx ~= nil and node.isAttribute then
				spec:SwitchAttributeNode(node.id, attrIdx)
				spec.attributeIndex = attrIdx
				spec:BuildAllDependsAndPaths()
			elseif variantId or weaponSet == nil then
				spec:BuildAllDependsAndPaths()
			end
		end
	end
	finishAllocMode()
	build.modFlag = true
	return pathIds, refresh
end

--- Deallocate a node and everything that is only connected to the tree through it.
local function deallocate(spec, params, batching)
	local node = passives.node(spec, support.required(params, "nodeId", "number"))
	if passives.isStart(node) then
		support.fail("invalid_argument", "node " .. node.id .. " is a start node and cannot be deallocated")
	end
	if not node.alloc then
		if wsPassives.removeParked(spec, node) then
			spec:BuildAllDependsAndPaths()
			build.modFlag = true
			return nil, batching
		end
		support.fail("invalid_argument", "node " .. node.id .. " (" .. tostring(node.dn) .. ") is not allocated")
	end
	local refresh = batching and needsFrame(spec, node)
	if batching and not refresh then
		for _, dep in ipairs(node.depends) do
			if dep.alloc and needsFrame(spec, dep) then refresh = true; break end
		end
	end
	spec:DeallocNode(node)
	build.modFlag = true
	return nil, refresh
end

commands["tree.allocate"] = function(params)
	local spec = support.requireBuild().spec
	local before, selected = allocation.allocatedSet(spec), support.itemSelections()
	local pathIds = allocate(spec, params, false)
	support.rebuild()
	local added, removed = allocation.changesSince(spec, before, pathIds)
	return result(spec, { allocated = added, deallocated = removed, displaced = support.displacedSlots(selected) })
end

commands["tree.deallocate"] = function(params)
	local spec = support.requireBuild().spec
	local before, selected = allocation.allocatedSet(spec), support.itemSelections()
	deallocate(spec, params, false)
	support.rebuild()
	local _, removed = allocation.changesSince(spec, before)
	return result(spec, { deallocated = removed, displaced = support.displacedSlots(selected) })
end

local function batchDetails(index, op)
	return { opIndex = index - 1, action = type(op) == "table" and type(op.action) == "string" and op.action or nil,
		nodeId = type(op) == "table" and type(op.nodeId) == "number" and op.nodeId or nil }
end

local batchOptions = { attribute = true, attributeIndex = {1}, masteryEffect = {0}, variantEffect = {0}, weaponSet = {0, 3} }

-- The IDs double as the membership set for changesSince. Verify the choices and gear
-- on reload too: PoB's native loader can accept a build after dropping invalid entries.
local function batchNodes(spec)
	local nodes = { }
	for id, node in pairs(spec.allocNodes) do
		local override = spec.hashOverrides[id]
		nodes[id] = { name = node.dn, mode = node.allocMode or 0, effect = spec.masterySelections[id],
			variant = override and override.variantEffectId }
	end
	for id, choice in pairs(spec.weaponSetDormant or { }) do
		nodes[id] = { name = spec.nodes[id] and spec.nodes[id].dn, mode = choice.mode, effect = choice.effect, dormant = true }
	end
	return nodes
end

local function checkRestoredBatch(spec, before, selected, activeWeaponSet)
	local added, removed = allocation.changesSince(spec, before)
	if #added > 0 or #removed > 0 or #support.displacedSlots(selected) > 0 then
		error("the restored build has different allocated nodes or equipment")
	end
	for id, old in pairs(before) do
		local node = spec.nodes[id]
		local dormant = spec.weaponSetDormant and spec.weaponSetDormant[id]
		local effect = dormant and dormant.effect or spec.masterySelections[id]
		local override = spec.hashOverrides[id]
		if (node and node.dn) ~= old.name or (dormant ~= nil) ~= (old.dormant == true)
			or (node and wsPassives.modeFor(spec, node, true) or dormant and dormant.mode) ~= old.mode
			or effect ~= old.effect or (override and override.variantEffectId) ~= old.variant then
			error("the restored passive choice differs")
		end
	end
	if activeWeaponSet and activeWeaponSet ~= weaponSets.getActive(build.itemsTab.activeItemSet) then
		error("the restored active weapon set differs")
	end
	for slot, id in pairs(support.itemSelections()) do
		if id ~= 0 and id ~= selected[slot] then error("the restored item slot differs") end
	end
end

commands["tree.batch"] = function(params)
	local ops = support.list(params, "ops")
	if #ops < 1 or #ops > 120 then support.fail("invalid_argument", "tree.batch requires 1 to 120 operations") end
	for key in pairs(ops) do
		if type(key) ~= "number" or key < 1 or key > #ops or key ~= math.floor(key) then
			support.fail("invalid_argument", "ops must be an array")
		end
	end
	for i, op in ipairs(ops) do
		local details = batchDetails(i, op)
		if type(op) ~= "table" or (op.action ~= "allocate" and op.action ~= "deallocate") or
			type(op.nodeId) ~= "number" or op.nodeId < 0 or op.nodeId ~= math.floor(op.nodeId) then
			support.fail("invalid_argument", "each operation requires an action and integer nodeId", details)
		end
		for key, val in pairs(op) do
			if key ~= "nodeId" and key ~= "action" then
				local range = batchOptions[key]
				if op.action ~= "allocate" or not range then
					support.fail("invalid_argument", "unexpected tree operation parameter: " .. tostring(key), details)
				elseif key == "attribute" then
					if type(val) ~= "string" then support.fail("invalid_argument", "attribute must be a name", details) end
				elseif type(val) ~= "number" or val ~= math.floor(val) or val < range[1] or (range[2] and val > range[2]) then
					support.fail("invalid_argument", "invalid " .. key, details)
				end
			end
		end
	end

	local spec = support.requireBuild().spec
	local xml, name = builds["build.save_xml"]().xml, build.buildName
	local attr, mode = spec.attributeIndex, spec.allocMode
	local before, selected = batchNodes(spec), support.itemSelections()
	local activeWeaponSet = support.isPoE2 and weaponSets.getActive(build.itemsTab.activeItemSet) or nil
	local index = 1
	local ok, value = pcall(function()
		for i, op in ipairs(ops) do
			index = i
			local apply = op.action == "allocate" and allocate or deallocate
			local _, refresh = apply(spec, op, true)
			if refresh or i == #ops then support.rebuild() end
			support.checkEngineError()
		end
		local added, removed = allocation.changesSince(spec, before)
		local delta = result(spec, { allocated = added, deallocated = removed, displaced = support.displacedSlots(selected) })
		support.checkEngineError()
		return delta
	end)
	if ok then return value end
	local details = batchDetails(index, ops[index])
	-- The allocation alone omits attribute overrides and slots PoB can displace.
	-- Use the build's own serializer and loader. XML does not save the travel brush.
	local restored = pcall(function()
		launch.promptMsg = nil
		builds["build.load_xml"]({ xml = xml, name = name })
		build.spec.attributeIndex, build.spec.allocMode = attr, mode
		support.checkEngineError()
		if build.buildName ~= name then error("the restored build name differs") end
		checkRestoredBatch(build.spec, before, selected, activeWeaponSet)
	end)
	if not restored then
		support.setBuildActive(false)
		support.fail("tree_batch_rollback_failed", "could not restore the build after a refused tree batch", details)
	end
	if type(value) == "table" and value.pobAiError then
		for k, v in pairs(value.details or { }) do if details[k] == nil then details[k] = v end end
		support.fail(value.code, value.message, details)
	end
	support.fail("internal", tostring(value), details)
end

return commands
