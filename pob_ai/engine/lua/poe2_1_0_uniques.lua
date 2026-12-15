-- 업스트림 PoB2(v0.25.0~v0.26.0)에 누락된 PoE 2 1.0 / 1.0.0b(Conquerors of Wraeclast)
-- 공식 검증 고유 아이템(단검·양손검·한손검·방어구·장신구·플라스크·주얼 등 68종)을
-- 네이티브 `LoadItems` 코루틴 실행 직전에 주입한다.
-- 업스트림에 동일한 `(고유명, 베이스명)` 항목이 추가되면 자동으로 건너뛰어 중복 없이 퇴역한다.
local M = { }

local SUPPLEMENTAL_UNIQUES = {
	amulet = {
		{
			title = "Bonemeld",
			base = "Gold Amulet",
			raw = [[
Bonemeld
Gold Amulet
League: Conquerors of Wraeclast
Requires Level 45
Implicits: 1
(12-20)% increased Rarity of Items found
+(1-2) to Level of all Minion Skills
+(10-15) to all Attributes
+1% Chance to Block per Undead Minion
Minions Revive (30-50)% slower
+50 to Armour per Undead Minion
]],
		},
		{
			title = "Dreadroar",
			base = "Bloodstone Amulet",
			raw = [[
Dreadroar
Bloodstone Amulet
League: Conquerors of Wraeclast
Requires Level 42
Implicits: 2
Grants Skill: Level (1-20) Maul
+(30-40) to maximum Life
Adds (8-13) to (17-22) Physical Damage to Attacks
(30-40)% increased Armour
+(60-80) to maximum Life
(30-40)% increased Stun Buildup
Lose all Rage when you use a Warcry to empower 1 additional Attack per 15 Rage Lost
Recover 1% of maximum Life per maximum Rage over 4 seconds when you Warcry while at maximum Rage
Feral
]],
		},
		{
			title = "Fellflight",
			base = "Stellar Amulet",
			raw = [[
Fellflight
Stellar Amulet
League: Conquerors of Wraeclast
Requires Level 42
Implicits: 2
Grants Skill: Level (1-20) Rend
+(5-7) to all Attributes
Adds (5-8) to (11-15) Fire damage to Attacks
Adds 1 to (17-21) Lightning damage to Attacks
(30-40)% increased Flammability Magnitude
(20-30)% increased chance to Shock
Gain a Power Charge every 3 seconds while Sprinting
Gain 2 Rage per second while Sprinting
Feral
]],
		},
		{
			title = "Hinekora's Will",
			base = "Stellar Amulet",
			raw = [[
Hinekora's Will
Stellar Amulet
League: Conquerors of Wraeclast
Requires Level 44
Implicits: 2
Grants Skill: Level (1-20) Future-Past
+(5-7) to all Attributes
+1 to Level of all Spell Skills
(20-30)% of Damage taken Recouped as Life
(20-30)% of Damage taken Recouped as Mana
Skills have 33% chance to not expend their Cooldowns when used
33% chance for Recouped Life or Mana to have 1000% increased Recoup Speed
]],
		},
		{
			title = "Nighthowl",
			base = "Lunar Amulet",
			raw = [[
Nighthowl
Lunar Amulet
League: Conquerors of Wraeclast
Requires Level 42
Implicits: 2
Grants Skill: Level (1-20) Shred
+(20-30) to maximum Energy Shield
Adds (8-13) to (19-25) Cold damage to Attacks
+(40-60) to maximum Life
+(30-42)% to Cold Resistance
Hits that Freeze targets always inflict Bleeding
Every Rage also Grants 2% increased Freeze Buildup
10% increased Movement Speed while Sprinting
Feral
]],
		},
		{
			title = "Reins of the Lord",
			base = "Scarlet Pendant",
			raw = [[
Reins of the Lord
Scarlet Pendant
League: Conquerors of Wraeclast
Implicits: 1
(15-25)% of Skill Mana Costs Converted to Life Costs
(25-50)% increased Armour
+(175-225) to maximum Life
(20-30)% increased Magnitude of Bleeding you inflict
Losing Life causes you to gain that much Corrupted Blood
(25-100)% reduced additional Life Loss from Corrupted Blood
When Corrupted Blood reaches half your maximum Life, remove it to gain Petrified Blood
]],
		},
		{
			title = "Vile Communion",
			base = "Lapis Amulet",
			raw = [[
Vile Communion
Lapis Amulet
League: Conquerors of Wraeclast
Requires Level 53
Implicits: 1
+(10-15) to Intelligence
+1 to Level of all Chaos Spell Skills
Mana Flasks gain 0.5 charges per Second
When you cast a Spell, set a Mana Flask with greater than 50% of maximum Charges remaining to 50%
That Spell deals 2% more Chaos Damage over Time per Flask Charge removed this way
Consume all Power Charges every 8 seconds to cause Mana Flasks to gain 20 Flask Charges per Power Charge Consumed
]],
		},
	},
	belt = {
		{
			title = "Belmund's Bandolier",
			base = "Loaded Belt",
			raw = [[
Belmund's Bandolier
Loaded Belt
League: Conquerors of Wraeclast
Implicits: 3
Has (1-3) Charm Slot
Grenade Skills have +1 Cooldown Uses
Ammunition Skills load (100-150)% increased number of Bolts
+(15-25) to Strength and Dexterity
+(200-300) to Armour and Evasion Rating
25% chance when you Reload an empty clip for that Crossbow skill to not expend Ammunition for 4 seconds
(50-75)% increased Crossbow Reload speed
]],
		},
		{
			title = "Molten Tenet",
			base = "Plate Belt",
			raw = [[
Molten Tenet
Plate Belt
League: Conquerors of Wraeclast
Implicits: 2
Has (1-3) Charm Slot
+(140-180) to Armour
Gain 10% of Physical Damage as Extra Fire Damage
+(10-20) to Strength
+(25-50)% to Fire Resistance
+(25-50)% of Armour also applies to Fire Damage
Enemies in your Presence Gain 10% of their Physical Damage as Extra Fire Damage
10% of Fire Damage prevented Recouped as Life
]],
		},
		{
			title = "Siegebreaker",
			base = "Ornate Belt",
			raw = [[
Siegebreaker
Ornate Belt
League: Conquerors of Wraeclast
Requires Level 50
Implicits: 3
Grants Skill: Level (1-20) Bunkerbuster
Has (1-3) Charm Slot
(10-15)% reduced Charm Charges used
+(60-100) to maximum Life
+(20-30) to Strength
Minions have (20-30)% increased maximum Life
Minions Regenerate (1-2)% of maximum Life per second
-1.5 seconds to Minion Revival timer when you cast Bunkerbuster
]],
		},
		{
			title = "Solerai's Radiance",
			base = "Plate Belt",
			raw = [[
Solerai's Radiance
Plate Belt
League: Conquerors of Wraeclast
Requires Level 45
Implicits: 3
Grants Skill: Level (1-20) Blazing Glare
Has (1-3) Charm Slot
+(140-180) to Armour
+(30-50)% to Fire Resistance
(10-20)% increased Light Radius
Ignites you inflict on Blinded targets deal Damage (80-100)% faster
Targets Blinded by you cannot inflict Damaging Ailments
]],
		},
	},
	body = {
		{
			title = "Daresso's Defiance",
			base = "Gladiator Armour",
			raw = [[
Daresso's Defiance
Gladiator Armour
League: Conquerors of Wraeclast
Implicits: 1
Generate 1 Glory when Hit by an Enemy
(120-160)% increased Armour and Evasion
+(10-20) to Strength and Dexterity
Gain 1 Daresso's Dance whenever you Consume a Frenzy Charge
Lose 1 Daresso's Dance when you take damage from a Hit
+5% of Armour also applies to Elemental Damage per 5% Chance to Deflect that Hit
]],
		},
		{
			title = "Sorrowshroud",
			base = "Ascetic Garb",
			raw = [[
Sorrowshroud
Ascetic Garb
League: Conquerors of Wraeclast
Requires Level 51
Implicits: 0
(180-240)% increased Evasion and Energy Shield
+(20-30) to Dexterity
(30-50)% increased Critical Hit chance with Ambushing Skills
Shades cannot be damaged by enemies while you have no Equipped Helmet
Shade duration is infinite
]],
		},
		{
			title = "The Biting Gale",
			base = "Full Plate",
			raw = [[
The Biting Gale
Full Plate
League: Conquerors of Wraeclast
Implicits: 0
(70-100)% increased Armour
+(60-80) to maximum Life
+(10-15)% to all Elemental Resistances
Deflect all Hits you take while you have Endurance Charges
-10% to amount of Damage Prevented by Deflection
Lose 1 Endurance Charge when you take Damage from a Deflected Hit
]],
		},
		{
			title = "The Leviathan",
			base = "Chieftain Cuirass",
			raw = [[
The Leviathan
Chieftain Cuirass
League: Conquerors of Wraeclast
Implicits: 0
(150-300)% increased Armour
+30 to Spirit
+(35-50)% to Fire and Cold Resistances
Gain 1 Leviathan Scale every 4 seconds
Gain 3 Leviathan Scales for each Endurance Charge you consume
You have no Lightning Resistance
]],
		},
		{
			title = "The Wanderer",
			base = "Leather Vest",
			raw = [[
The Wanderer
Leather Vest
League: Conquerors of Wraeclast
Implicits: 0
20% increased Experience gain
1% reduced Experience gained per 5 Player levels
Ignore all Movement Penalties from Armour
You cannot increase the Rarity of Items found
+(100-150) to Ailment Threshold
Wayfarer
]],
		},
		{
			title = "Vow of Naoma",
			base = "Wayfarer Jacket",
			raw = [[
Vow of Naoma
Wayfarer Jacket
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Dancing Mirages
(150-200)% increased Evasion and Energy Shield
+(20-30)% to Lightning Resistance
20% less Damage taken if you have not been Hit Recently
100% increased Evasion Rating if you have been Hit Recently
]],
		},
	},
	boots = {
		{
			title = "Duskblight",
			base = "Bold Sabatons",
			raw = [[
Duskblight
Bold Sabatons
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Impurity
(20-25)% increased Movement Speed
(120-150)% increased Armour and Evasion
(20-30)% increased Light Radius
+(40-50)% of Armour also applies to Chaos Damage
(40-50)% of Evasion Rating also grants Chaos Damage reduction
]],
		},
		{
			title = "Kaom's Roots",
			base = "Monument Greaves",
			raw = [[
Kaom's Roots
Monument Greaves
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Mountain's Wake
+(200-350) to maximum Life
Cannot be Knocked Back
Cannot be Light Stunned
Your speed is unaffected by Slows
Gain 1 Crushing Pressure every 0.25 seconds while stationary, up to a maximum of 15
Consume 1 Crushing Pressure to Trigger Mountain's Wake every 0.2 seconds while moving
]],
		},
		{
			title = "Nightwalker",
			base = "Frayed Shoes",
			raw = [[
Nightwalker
Frayed Shoes
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Shadowstep
10% increased Movement Speed
+(20-30) to Evasion Rating
+(15-25) to maximum Energy Shield
(20-30)% increased Damage with Ambushing Skills
10% increased Movement Speed while in Stealth
]],
		},
		{
			title = "Seven-League Step",
			base = "Featherweight Boots",
			raw = [[
Seven-League Step
Featherweight Boots
League: Conquerors of Wraeclast
Implicits: 0
40% increased Movement Speed
]],
		},
		{
			title = "Torchoak Step",
			base = "Reefsteel Greaves",
			raw = [[
Torchoak Step
Reefsteel Greaves
League: Conquerors of Wraeclast
Implicits: 0
(15-20)% increased Movement Speed
(60-80)% increased Armour
+(15-25)% to Fire Resistance
(20-30)% increased Totem Placement speed
Totems gain Fire Thorns damage equal to (80-100)% of their maximum Life
Your Totems Ignite Enemies within a radius of 2 metres as though dealing Base Fire Damage equal to (160-200)% of their maximum Life
]],
		},
	},
	bow = {
		{
			title = "The Flame of Hope",
			base = "Tribal Bow",
			raw = [[
The Flame of Hope
Tribal Bow
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Blazing Vortex
Targets can be affected by +1 of your Poisons at the same time
Adds (152-195) to (449-517) Fire Damage
(13-18)% increased Attack Speed
Ignites inflicted with this Weapon Spread to other
Enemies that stay within 2 metres for 0.5 seconds
Modifiers which make Ignite deal damage faster also affect how quickly it Spreads
Ignites you inflict deal Damage (50-100)% faster
Avatar of Fire
]],
		},
		{
			title = "Windripper",
			base = "Greatbow",
			raw = [[
Windripper
Greatbow
League: Conquerors of Wraeclast
Implicits: 3
Grants Skill: Level (1-20) Perfect Squall
+20% to Maximum Quality
50% reduced Projectile Range
(80-120)% increased Physical Damage
Gain (20-30)% of Damage as Extra Lightning Damage
Gain (20-30)% of Damage as Extra Cold Damage
(12-18)% increased Attack Speed
Hits with this weapon Penetrate infinite Lightning Resistance of Shocked monsters
Hits with this weapon Penetrate infinite Cold Resistance of Chilled monsters
(30-50)% increased Magnitude of Non-Damaging Ailments you inflict
]],
		},
	},
	crossbow = {
		{
			title = "Ancestral Arbalest",
			base = "Piercing Crossbow",
			raw = [[
Ancestral Arbalest
Piercing Crossbow
League: Conquerors of Wraeclast
Implicits: 1
Bolts Pierce 1 additional targets
(75-110)% increased Physical Damage
+(30-50) to Spirit
(25-50)% increased Totem Life
Hits with this weapon have (1-2) to (3-4) Added Physical Damage per 10 Spirit
100% increased Reservation Efficiency of Totem Skills
Place up to your Totem Limit when placing a Ballista Totem
Ancestral Bond
]],
		},
		{
			title = "Penance",
			base = "Conscripted Instrument",
			raw = [[
Penance
Conscripted Instrument
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Graven Stakes
(250-300)% increased Physical Damage
(30-50)% increased Projectile Speed
(20-30)% reduced Attack Speed
You can apply +(10-15) Maximum Impales on targets
Inactive Ammunition Skills Overload a bolt every second
Enemies killed with this Weapon explode, dealing 1% of their maximum Life as Physical Damage per Impale on them to targets within 2 metres
]],
		},
	},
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
	flask = {
		{
			title = "Cradle of Blood",
			base = "Anemic Flask",
			raw = [[
Cradle of Blood
Anemic Flask
League: Conquerors of Wraeclast
No Mana Recovery
Gains (2-5) Charges when you use a skill per 1% of maximum Life in that Skill's Upfront Cost
(200-400)% increased maximum Charges
Requires no charge to use
Consumes all charges when used to grant Bloodwell for (8-12) seconds
]],
		},
	},
	gloves = {
		{
			title = "Caged Mammoth",
			base = "Titan Mitts",
			raw = [[
Caged Mammoth
Titan Mitts
League: Conquerors of Wraeclast
Implicits: 0
(80-110)% increased Armour
Adds 10 to 15 Physical Damage to Attacks
Aftershocks of Slam skills have (10-20)% chance to create Jagged Ground
(20-30)% increased Glory generation
Melee Skills have (25-75)% reduced Detonation Time
10% Surpassing chance for Slam Skills you use yourself to cause an Aftershock
]],
		},
		{
			title = "Dreamer's Benediction",
			base = "Spiral Wraps",
			raw = [[
Dreamer's Benediction
Spiral Wraps
League: Conquerors of Wraeclast
Requires Level 55
Implicits: 1
Grants Skill: Level (1-20) Chayula's Grasp
+(40-70) to Evasion Rating
+(60-100) to maximum Energy Shield
100% increased Attribute Requirements
(10-15)% increased Cast Speed
(40-60)% increased Mana Cost Efficiency of Curses
Curse Skills have (30-50)% increased Skill Effect Duration
]],
		},
		{
			title = "Pledge of Absolution",
			base = "Burnished Gauntlets",
			raw = [[
Pledge of Absolution
Burnished Gauntlets
League: Conquerors of Wraeclast
Implicits: 0
(80-120)% increased Armour and Evasion
(8-14)% increased Attack Speed
Gain Deflection Rating equal to 100% of Missing Armour
(80-100)% increased Armour Break Duration
Break your Armour equal to 1% of Physical Damage you deal with Hits
You have Divine Strikes while your Armour is Fully Broken
Hits against you Break Armour equal to (40-60)% of Physical Damage
]],
		},
		{
			title = "The Celestial Brace",
			base = "Destroyer Mitts",
			raw = [[
The Celestial Brace
Destroyer Mitts
League: Conquerors of Wraeclast
Implicits: 0
(140-200)% increased Armour
Adds (12-16) to (24-30) Physical Damage to Attacks
(10-15)% increased Block chance
Gain Fortified when you Block a Hit while your Shield is Raised
Your Armour cannot be Broken
]],
		},
		{
			title = "The Master's Reach",
			base = "Tethering Bands",
			raw = [[
The Master's Reach
Tethering Bands
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Untether
(200-300)% increased Armour and Energy Shield
+(75-125) to maximum Life
+(15-25) to Intelligence
Reveal Weaknesses against Rare and Unique enemies
Eat a Soul when you Hit an enemy with an Open Weakness
(80-100)% of damage taken from enemies with an Open Weakness Recouped as Life
]],
		},
	},
	helmet = {
		{
			title = "Abyssus",
			base = "Goliath Greathelm",
			raw = [[
Abyssus
Goliath Greathelm
League: Conquerors of Wraeclast
Implicits: 0
(200-300)% increased Armour
(30-40)% increased Critical Hit Chance
+(10-20) to all Attributes
Every Rage also grants 1 to 3 Added Physical Damage to Melee Attacks
Every Rage also grants 1% increased physical Damage Taken
Every Rage also grants 1 Life gained per enemy killed
Extra gore
]],
		},
		{
			title = "Fidelio",
			base = "Shaded Mask",
			raw = [[
Fidelio
Shaded Mask
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Curtain Call
(100-120)% increased Evasion and Energy Shield
+(10-20) to Dexterity and Intelligence
Chance to Deflect Hits is Lucky if Stealth has broken Recently
Surprise enemies in your Presence when you break Stealth
Trigger Curtain Call when your Marks Activate
]],
		},
		{
			title = "The Hallowed Monarch",
			base = "Lavish Crown",
			raw = [[
The Hallowed Monarch
Lavish Crown
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Holyflame Link
(150-200)% increased Armour and Energy Shield
+(10-15) to all Attributes
+(10-15)% to all Elemental Resistances
50% increased Light Radius
On Killing a Rare monster, a random Linked Minion gains its Modifiers for 60 seconds
]],
		},
		{
			title = "The Honoured Dead",
			base = "Closed Helm",
			raw = [[
The Honoured Dead
Closed Helm
League: Conquerors of Wraeclast
Implicits: 0
10% increased Movement Speed
(100-150)% increased Armour and Evasion
+(115-155) to maximum Life
+(11-17)% to Chaos Resistance
Targets you Fully Armour Break count as on Full Life
Critical Hits Break (500-750) Armour
]],
		},
	},
	jewel = {
		{
			title = "Pale Sovereign's Demand",
			base = "Diamond",
			raw = [[
Pale Sovereign's Demand
Diamond
League: Conquerors of Wraeclast
Limited to: 1
Grants a random Lesser Affinity
Grants a random Moderate Affinity
Grants (0-1) random Greater Affinity
]],
		},
	},
	quiver = {
		{
			title = "Spinehail",
			base = "Penetrating Quiver",
			raw = [[
Spinehail
Penetrating Quiver
League: Conquerors of Wraeclast
Implicits: 1
+100% Surpassing chance to Pierce a target
Minions Revive (60-80)% faster
(40-60)% increased Reservation Efficiency of Minion Skills
Bow Attacks Sacrifice a random Reviving Minion to fire (2-3) additional Arrows
Bow Attacks that Sacrifice a Minion are Pinning
Bow Attacks that Sacrifice a Minion Gain (30-40)% of Damage as Extra Physical Damage
]],
		},
		{
			title = "The Thaumic Draw",
			base = "Volant Quiver",
			raw = [[
The Thaumic Draw
Volant Quiver
League: Conquerors of Wraeclast
Implicits: 3
Grants Skill: Level (1-20) Archmage
Grants Skill: Level (1-20) Mana Tempest
(20-30)% increased Arrow Speed
+(150-250) to maximum Mana
(10-16)% increased Attack Speed
Leeches (8-10)% of Physical Damage as Mana
(80-100)% increased Mana Recovery from Flasks
Benefits granted by Archmage also apply to Attacks
Mana Leech recovers based on Lightning Damage as well as Physical Damage
Benefits granted by Mana Tempest also apply to Attacks
]],
		},
	},
	sceptre = {
		{
			title = "Death's Hand",
			base = "Clasped Sceptre",
			raw = [[
Death's Hand
Clasped Sceptre
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Heart of Ice
(30-50)% increased Spirit
Minions have (15-30)% reduced maximum Life
Gain Unholy Might for 10 seconds when your Minions Revive
Your Minions Gain Unholy Might for 10 seconds when they Revive
Minions Revive (15-25)% faster
All Damage dealt by Minions Contributes to Freeze Buildup
]],
		},
		{
			title = "Hand of Weeping Black",
			base = "Rattling Sceptre",
			raw = [[
Hand of Weeping Black
Rattling Sceptre
League: Conquerors of Wraeclast
Requires Level 26
Implicits: 1
Grants Skill: Level (1-20) Skeletal Warrior Minion
Has No Spirit
Allies in your Presence deal (6-10) to (12-17) added Attack Physical Damage
Raise Zombie does not Consume a Corpse or Power Charge
Take Physical Damage equal to 20% of your maximum Life plus maximum Energy Shield when you Raise a Zombie
Raised Zombies are always empowered
Raised Zombies have infinite Duration
]],
		},
		{
			title = "The Sands of Time",
			base = "Chronal Sceptre",
			raw = [[
The Sands of Time
Chronal Sceptre
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Transience
Grants Skill: Level (1-20) Suspend in Time
70% reduced Spirit
(4-6)% increased Cast Speed for each different Non-Instant Spell you've Cast Recently
(3-4)% increased Mana Regeneration Rate per 10 Reserved Spirit
10% increased Spell Damage per 10 Unreserved Spirit
Trigger Suspend in Time on casting a Spell
]],
		},
	},
	shield = {
		{
			title = "Aegis Aurora",
			base = "Deified Crest Shield",
			raw = [[
Aegis Aurora
Deified Crest Shield
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Raise Shield
(200-300)% increased Armour and Energy Shield
+5% to Maximum Cold Resistance
+(15-25)% to all Elemental Resistances
Recover Energy Shield equal to 2% of Armour over 4 seconds when you Block
]],
		},
		{
			title = "Stalwart Ode",
			base = "Laminate Buckler",
			raw = [[
Stalwart Ode
Laminate Buckler
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Parry
+(80-120) to maximum Energy Shield
(80-120)% increased Evasion Rating
+(10-15)% to all Elemental Resistances
Prevent +(5-10)% of Damage from Deflected Hits while you have a Magic Barrier
Gain 1 Magic Barrier when you inflict Parried
]],
		},
	},
	spear = {
		{
			title = "Riptide",
			base = "Seaglass Spear",
			raw = [[
Riptide
Seaglass Spear
League: Conquerors of Wraeclast
Requires Level 65
Implicits: 3
Grants Skill: Spear Throw
Grants Skill: Level (1-20) Tasalio's Charge
Strikes are Ancestrally Boosted, no more than once every 6 seconds
Adds (118-138) to (212-242) Cold Damage
Gain (15-25)% of Damage as Extra Cold Damage against Frozen targets
+(5-7)% to Critical Hit Chance
+(20-30) to Dexterity
(200-300)% increased Freeze Buildup inflicted on Parried targets
]],
		},
	},
	staff = {
		{
			title = "Ako's Answer",
			base = "Barrier Quarterstaff",
			raw = [[
Ako's Answer
Barrier Quarterstaff
League: Conquerors of Wraeclast
Implicits: 1
+(12-18)% to Block chance
(130-180)% increased Physical Damage
50% increased Stun Buildup
+(1-3) to Level of all Melee Skills
Strike skills which create Bells are Ancestrally Boosted
Skills which create Bells have +2 to Limit
Bells you create are Immune to Elemental Ailments
Hits with this weapon do not count towards the number of Hits Bells take to destroy
]],
		},
		{
			title = "Ervig's Cane",
			base = "Druidic Staff",
			raw = [[
Ervig's Cane
Druidic Staff
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Crushing Earth
Grants Skill: Level (1-20) Fungal Terrain
+20 Strength Requirement
(49-61)% more Spell Physical Damage
(70-100)% increased Stun Buildup
(5-10)% increased Cast Speed
(10-20)% increased Area of Effect
Cannot be Light Stunned while Channeling
Enemies you Heavy Stun are permanently Crushed
Enemies you Hinder are Dazed
]],
		},
		{
			title = "Screamcatcher",
			base = "Roaring Staff",
			raw = [[
Screamcatcher
Roaring Staff
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Unleash
Grants Skill: Level (1-20) Eternal Screams
(83-97)% more Spell Damage
+30 to Intelligence
+3 to Level of all Physical Spell Skills
Debuffs you inflict have (20-30)% increased Slow Magnitude
Deal no Elemental Damage
Enemies Pinned by you are Pacified
50% increased Pin Buildup
Trigger Eternal Screams when you Pin a target
]],
		},
		{
			title = "The Watcher in the Dark",
			base = "Rotwood Oar",
			raw = [[
The Watcher in the Dark
Rotwood Oar
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Abyssal Pact
Grants Skill: Level (1-20) Lightless Stalker
+(100-150) to Spirit
+1 to Level of all Minion Skills
(10-20)% reduced Cast Speed
Minions deal (80-120)% increased Damage
Minions explode on death, dealing (8-12)% of their maximum life as Physical Damage to enemies within 2 metres
]],
		},
	},
	sword = {
		{
			title = "Agnar",
			base = "Vampiric Longsword",
			raw = [[
Agnar
Vampiric Longsword
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Fangs of Agnar
Leeches (8-12)% of Physical Damage as Life
Hits with this Weapon have (2-4) to (5-7) Added Cold Damage per Player Level
+(5-8)% to Critical Hit Chance
+(10-20)% to Critical Damage Bonus
Hits with this Weapon Penetrate 50% Cold Resistance against Frozen Enemies
(50-100)% increased Immobilisation Buildup
Life Leech recovers based on your Cold damage as well as Physical damage
]],
		},
		{
			title = "Benevolence",
			base = "Commander Sword",
			raw = [[
Benevolence
Commander Sword
League: Conquerors of Wraeclast
Implicits: 3
Grants Skill: Parry
Grants Skill: Level (1-20) Tear Through Reality
Rallies for (10-12)% of Weapon Damage
+(10-15)% to Critical Hit Chance
Adds (73-157) to (271-367) Chaos damage
(200-300)% increased Magnitude of Ignite inflicted with this weapon
Chaos Incarnate
]],
		},
		{
			title = "Bluetongue",
			base = "Shortsword",
			raw = [[
Bluetongue
Shortsword
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Parry
Adds (6-8) to (10-12) Physical Damage
+10% to Critical Hit Chance
10% increased Attack Speed
Insufficient Mana doesn't prevent your Sword Skills
100% increased Damage while on Low Mana
]],
		},
		{
			title = "Edge of Confluence",
			base = "Arced Blade",
			raw = [[
Edge of Confluence
Arced Blade
League: Conquerors of Wraeclast
Implicits: 0
(80-120)% increased Physical Damage
(10-20)% increased Attack Speed
Hits from your Sand Disks inflict 1 Wind Blades
Hits which inflict Wind Blades on Unique targets inflict +1 Wind Blades
Gain Sand-Ingrained after inflicting a total of 50 Wind Blades
]],
		},
		{
			title = "Elysium",
			base = "Sickle Sword",
			raw = [[
Elysium
Sickle Sword
League: Conquerors of Wraeclast
Implicits: 3
Grants Skill: Parry
Grants Skill: Level (1-20) Siege of Sands
25% increased Melee Strike Range with this weapon
Adds (26-32) to (40-48) Physical Damage
+(200-300) to Accuracy Rating
(10-15)% increased Attack Speed
(20-30)% increased Area of Effect
Gain Sand-Ingrained after using a Skill from Ready Stance
Breaks (100-150) Armour on Hit
]],
		},
		{
			title = "Greentusk",
			base = "Sanctuary Sword",
			raw = [[
Greentusk
Sanctuary Sword
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Parry
Parried Debuff lasts for an additional +1 second
Adds (8-12) to (14-20) Physical Damage
(10-15)% increased Attack Speed
+(10-20) to Dexterity
Engage applies Parried on Hit while in Off-hand
Hits do not remove the Parried Debuff while in your Main Hand
All Hits count as Consuming the Parried Debuff while in your Main Hand
]],
		},
		{
			title = "Hiltless",
			base = "Arced Blade",
			raw = [[
Hiltless
Arced Blade
League: Conquerors of Wraeclast
Implicits: 0
(90-130)% increased Physical Damage
(8-12)% increased Attack Speed
You are Blood-Soaked
Attacks that consume Blood-Soaked deal 3 to 6 Added Physical Damage per 10 Blood Loss on you
Take Physical Damage equal to 8% of your maximum Life when you use an Attack
Physical damage taken this way causes Blood Loss
]],
		},
		{
			title = "Makoto",
			base = "Cursed Blade",
			raw = [[
Makoto
Cursed Blade
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Perfect Draw
(10-20)% increased Parried Debuff Magnitude
(300-350)% increased Physical Damage
(13-23)% increased Attack Speed
Take 100 Chaos Damage per second per Entropic Wasting while not on Low Life
Gain 1 Entropic Wasting every 1 seconds if you haven't Perfectly Timed a Skill Recently
Lose all Entropic Wasting when you Perfectly Time a Skill
Sword Skills Convert 73% of Physical Damage to Chaos Damage
]],
		},
		{
			title = "Oro's Sacrifice",
			base = "Twilight Longsword",
			raw = [[
Oro's Sacrifice
Twilight Longsword
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Infernal Step
Bejewelled
No Physical Damage
Adds (234-268) to (332-410) Fire Damage
(14-22)% increased Attack Speed
Hits with this Weapon always Ignite targets that are on Full Life
Gain 12% of Damage as Extra Fire Damage per Sacrificial Flame
Gain 1 Frenzy Charge every 1 second while at maximum Sacrificial Flame
]],
		},
		{
			title = "Redbeak",
			base = "Shortsword",
			raw = [[
Redbeak
Shortsword
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Parry
Adds (13-16) to (21-24) Physical Damage
+5% to Critical Hit Chance
10% increased Attack Speed
You count as on Low Life if you reached Low Life in the past 20 seconds
100% increased Damage while on Low Life
]],
		},
		{
			title = "Sable Edge",
			base = "Covetous Blade",
			raw = [[
Sable Edge
Covetous Blade
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Feasting Blade
Leeches (15-20)% of Physical Damage as Life
(250-350)% increased Physical Damage
+(2-3) to Level of all Melee Skills
+(20-30) to Strength and Dexterity
Bleeding you inflict deals damage 100% faster
25% increased Attack Speed while Leeching
Life Leech effects are not removed when Unreserved Life is Filled
]],
		},
		{
			title = "Shiversting",
			base = "Bastard Sword",
			raw = [[
Shiversting
Bastard Sword
League: Conquerors of Wraeclast
Implicits: 1
Grants Skill: Level (1-20) Arctic Cyclone
(60-90)% increased Physical Damage
Adds (15-20) to (30-40) Cold Damage
Leeches (8-10)% of Physical Damage as Mana
50% increased Freeze Buildup
Cannot be Frozen
]],
		},
	},
	wand = {
		{
			title = "Ashcaller",
			base = "Searing Wand",
			raw = [[
Ashcaller
Searing Wand
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Burning Effigy
Grants Skill: Level (1-20) Spirit of Ngamahu
Gain 50% of Damage as Extra Fire Damage
(49-59)% more Spell Fire Damage
The next (2-3) Fire Spells you cast after gaining a Fire Infusion are Ancestrally Boosted
Ancestral Boost has (15-25)% increased effect on your skills per summoned Spirit of Ngamahu
+1 to maximum Fire Infusions
]],
		},
		{
			title = "Grasp of Undeath",
			base = "Galvanic Wand",
			raw = [[
Grasp of Undeath
Galvanic Wand
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Mana Drain
Grants Skill: Level (1-20) Raise Husk
+2 to Level of all Spell Skills
15% increased Cast Speed
Minions have 50% reduced maximum Life
Spells you cast remove 100% of your maximum Life from a nearby
Minion to deal (40-60)% more Damage
Trigger Raise Husk if a Minion is killed this way
]],
		},
		{
			title = "Shattered Moon",
			base = "Frigid Wand",
			raw = [[
Shattered Moon
Frigid Wand
League: Conquerors of Wraeclast
Implicits: 2
Grants Skill: Level (1-20) Arohongui's Bloodmoon
Grants Skill: Level (1-20) Bloodmoon Crystals
Trigger Blood Moon Crystals on Hitting a Bleeding and Frozen target
(51-63)% more Spell Cold Damage
(25-50)% chance to inflict Bleeding on Critical Hit with Spells
Cold Damage also Contributes to Bleeding Magnitude
Aggravate Bleeding on targets you Freeze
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

-- 업스트림 PoB2 ItemsTab:IsItemValidForSlot가 베이스 이름에 "Life Flask"/"Mana Flask"가
-- 들어 있는 경우만 허용해 `Anemic Flask`(Cradle of Blood, subType="Mana")가 거부되는 문제를 보강한다.
local function installFlaskSubTypeSlotPatch()
	local ok, tab = pcall(function() return getmetatable(new("ItemsTab")) end)
	if not ok or type(tab) ~= "table" or type(tab.IsItemValidForSlot) ~= "function" then
		return
	end
	if tab.__pobAiFlaskSubTypePatched then
		return
	end
	tab.__pobAiFlaskSubTypePatched = true
	local origIsItemValidForSlot = tab.IsItemValidForSlot
	function tab:IsItemValidForSlot(item, slotName, itemSet, flagState)
		if origIsItemValidForSlot(self, item, slotName, itemSet, flagState) then
			return true
		end
		if type(item) == "table" and item.type == "Flask" and type(item.base) == "table" and type(slotName) == "string" then
			if item.base.subType == "Life" and slotName:match("^Flask 1") then
				return true
			elseif item.base.subType == "Mana" and slotName:match("^Flask 2") then
				return true
			end
		end
		return false
	end
end

function M.install()
	installFlaskSubTypeSlotPatch()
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
