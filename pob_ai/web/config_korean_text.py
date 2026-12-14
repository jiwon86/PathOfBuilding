"""Korean display text keyed by the English phrases emitted by native PoB."""

LABELS: dict[str, str] = {
    # General
    "Resistance penalty:": "저항 페널티:",
    "Elemental Resistance penalty:": "원소 저항 페널티:",
    "Bandit quest:": "도적 퀘스트:",
    "Major God:": "주요 신:",
    "Minor God:": "보조 신:",
    "Enemy Corpse Life:": "적 시체 생명력:",
    "Time spent stationary": "정지 상태로 보낸 시간",
    "Are you always moving?": "항상 이동 중인가요?",
    "Are you always on Full Life?": "항상 최대 생명력 상태인가요?",
    "Missing unreserved Life % (override):": "점유되지 않은 생명력의 결손 비율(%) 직접 지정:",
    "Are you always on Low Life?": "항상 낮은 생명력 상태인가요?",
    "Are you always on Full Mana?": "항상 최대 마나 상태인가요?",
    "Are you always on Low Mana?": "항상 낮은 마나 상태인가요?",
    "Are you always on Full Energy Shield?": "항상 최대 에너지 보호막 상태인가요?",
    "Are you always on Low Energy Shield?": "항상 에너지 보호막이 낮은 상태인가요?",
    "Do you always have Energy Shield?": "항상 에너지 보호막이 남아 있나요?",
    "Do you have unbroken Ward?": "수호가 파괴되지 않았나요?",
    "Are your Minions always on Full Life?": "소환수가 항상 최대 생명력 상태인가요?",
    "Are your Minions always on Low Life?": "소환수가 항상 낮은 생명력 상태인가요?",
    "Minion is always on Full Energy Shield?": "소환수가 항상 최대 에너지 보호막 상태인가요?",
    "Have your Minions been created Recently?": "최근 소환수가 생성되었나요?",
    "Ailment calculation mode:": "상태 이상 계산 방식:",
    "Random element mode:": "무작위 원소 적용 방식:",
    "Life regen calculation mode:": "생명력 재생 계산 방식:",
    "Resource gain calculation mode:": "자원 획득 계산 방식:",
    "Cooldown calculation mode:": "재사용 대기시간 계산 방식:",
    "EHP calc unlucky:": "유효 생명력 계산에 불운 적용:",
    "Disable EHP gain when hit:": "피격 시 획득하는 자원을 유효 생명력 계산에서 제외:",
    "Disable EHP gain on block/suppress:": "막기 또는 주문 억제 시 획득하는 자원을 유효 생명력 계산에서 제외:",
    "Armour calculation mode:": "방어도 계산 방식:",
    "Exerted/Boosted calc mode:": "전력 공격·증폭 계산 방식:",
    "Boosted calc mode:": "증폭 계산 방식:",
    "Pact calc mode:": "계약 계산 방식:",
    "Disable Emperor's Vigilance Bypass": "황제의 경계의 에너지 보호막 무시 효과 끄기",
    "Don't disable items": "아이템 비활성화 방지",
    "Ignore Jewel Limits": "주얼 장착 한도 무시",
    "# of Empty Red Sockets": "빈 빨간색 홈 수",
    "# of Empty Green Sockets": "빈 초록색 홈 수",
    "# of Empty Blue Sockets": "빈 파란색 홈 수",
    "# of Empty White Sockets": "빈 하얀색 홈 수",
    "Current Mana %:": "현재 마나 비율(%):",
    "Current Energy Shield percentage:": "현재 에너지 보호막 비율(%):",
    "Are you on low Runic Ward?": "룬 수호가 낮은 상태인가요?",
    "Are you missing Runic Ward?": "룬 수호가 최대치보다 적은가요?",
    "Do you have no Runic Ward?": "룬 수호가 없나요?",
    # Map Modifiers and Player Debuffs
    "# of Sextants affecting the area": "지역에 영향을 주는 육분의 수",
    "% increased effect of map mods": "지도 속성 효과 증가율(%)",
    "Map Tier": "지도 등급",
    "Prefix": "접두어",
    "Suffix": "접미어",
    "PvP damage scaling in effect": "PvP 피해 보정 적용",
    "Assassin's Mark:": "암살자의 징표:",
    "Conductivity:": "전도성:",
    "Despair:": "절망:",
    "Elemental Weakness:": "원소 약화:",
    "Enfeeble:": "쇠약:",
    "Flammability:": "인화성:",
    "Frostbite:": "동상:",
    "Poacher's Mark:": "밀렵꾼의 징표:",
    "Projectile Weakness:": "투사체 약화:",
    "Punishment:": "응징:",
    "Temporal Chains:": "시간의 사슬:",
    "Vulnerability:": "취약성:",
    "Warlord's Mark:": "전쟁군주의 징표:",
    # Enemy Stats
    "Enemy Level:": "적 레벨:",
    "Is the enemy Rare or Unique?": "적이 희귀 또는 고유 등급인가요?",
    "Is the enemy Rare?": "적이 희귀 등급인가요?",
    "Is the enemy a Boss?": "적이 보스인가요?",
    "Delirious Effect:": "환영 효과:",
    "Enemy Phys. Damage Reduction:": "적의 물리 피해 감소:",
    "Enemy Lightning Resistance:": "적의 번개 저항:",
    "Enemy Cold Resistance:": "적의 냉기 저항:",
    "Enemy Fire Resistance:": "적의 화염 저항:",
    "Enemy Chaos Resistance:": "적의 카오스 저항:",
    "Enemy Max Resistance is always 75%": "적의 최대 저항을 항상 75%로 고정",
    "Enemy Block Chance:": "적의 막기 확률:",
    "Enemy Base Evasion:": "적의 기본 회피:",
    "Enemy Base Armour:": "적의 기본 방어도:",
    "Boss Skill Preset": "보스 스킬 프리셋",
    "Enemy Skill Roll Range %:": "적 스킬 피해 범위 내 위치(%):",
    "Enemy Damage Type:": "적의 피해 유형:",
    "Enemy attack / cast time in ms:": "적의 공격·시전 시간(밀리초):",
    "Custom PvP Damage multiplier percent:": "사용자 지정 PvP 피해 배율(%):",
    "Enemy critical strike chance:": "적의 치명타 확률:",
    "Enemy critical strike multiplier:": "적의 치명타 피해 배율:",
    "Enemy Skill Physical Damage:": "적 스킬의 물리 피해:",
    "Enemy Skill Physical Overwhelm:": "적 스킬이 압도하는 물리 피해 감소:",
    "Enemy Skill Lightning Damage:": "적 스킬의 번개 피해:",
    "Enemy Skill Lightning Pen:": "적 스킬의 번개 저항 관통:",
    "Enemy Skill Cold Damage:": "적 스킬의 냉기 피해:",
    "Enemy Skill Cold Pen:": "적 스킬의 냉기 저항 관통:",
    "Enemy Skill Fire Damage:": "적 스킬의 화염 피해:",
    "Enemy Skill Fire Pen:": "적 스킬의 화염 저항 관통:",
    "Enemy Skill Chaos Damage:": "적 스킬의 카오스 피해:",
    # Quest Rewards
    "Vorana's Boon": "보라나의 은혜",
    "Uhtred's Boon": "우트레드의 은혜",
    "Medved's Boon": "메드베드의 은혜",
    "Act 1: Clearfell": "1장: 클리어펠",
    "Act 1: Freythorn": "1장: 프레이쏜",
    "Act 1: Ogham Manor": "1장: 오검 저택",
    "Act 2: Valley of the Titans": "2장: 거신의 계곡",
    "Act 2: Spires of Deshar": "2장: 데샤르의 첨탑",
    "Act 3: Azak Bog": "3장: 아자크 습지대",
    "Act 3: Venom Crypts": "3장: 독액 지하실",
    "Act 3: Jiquani's Machinarium": "3장: 지콰니의 기계실",
    "Act 4: Eye of Hinekora": "4장: 히네코라의 눈",
    "Act 4: Halls Of The Dead": "4장: 죽음의 전당",
    "Act 4: Abandoned Prison": "4장: 버려진 감옥",
    "Interlude 2: Khari Crossing": "막간 2: 카리 교차로",
    "Interlude 2: Qimah": "막간 2: 키마",
    "Interlude 3: Kriar Village": "막간 3: 크리아 마을",
    # Skill Options
    "Include in Mana spent Recently?": "최근 소모한 마나에 포함할까요?",
    "Is Banner Planted?": "깃발이 설치되어 있나요?",
    "Banner Valour:": "깃발의 용맹:",
    "Are you Unbound?": "족쇄가 풀린 상태인가요?",
    "Are you in a Bloodstorm?": "피의 폭풍 안에 있나요?",
    "Are you in a Sandstorm?": "모래 폭풍 안에 있나요?",
    "Count Skill Reservation towards eHP?": "스킬 점유를 유효 생명력 계산에 반영할까요?",
    "# of active Brands:": "활성화된 낙인 수:",
    "# of Brands attached to enemy (if not maximum):": "적에게 부착된 낙인 수(최대치가 아닐 때):",
    "Skill is targeting the Branded enemy": "스킬이 낙인이 부착된 적을 대상으로 함",
    "Last 25% of attached duration?": "부착 지속시간의 마지막 25% 구간인가요?",
    "Last 50% of attached duration?": "부착 지속시간의 마지막 50% 구간인가요?",
    "# of Nearby Non-Golem Minions:": "주변의 골렘이 아닌 소환수 수:",
    "Bypass CD?": "재사용 대기시간을 무시할까요?",
    "Damage % (if not maximum):": "피해 비율(%)(최대치가 아닐 때):",
    "Are you Channelling Cyclone?": "회오리바람을 집중 유지 중인가요?",
    "Skeleton Life:": "해골 생명력:",
    "Phys as Fire": "물리 피해의 일부를 추가 화염 피해로 획득",
    "Phys as Lightning": "물리 피해의 일부를 추가 번개 피해로 획득",
    "Regen Life": "생명력 재생",
    "Mana Regeneration Rate": "마나 재생 속도",
    "Chaos Resistance": "카오스 저항",
    "Curse Effect on Self": "자신에게 적용되는 저주 효과",
    "Doom Blast Trigger Source:": "멸망 폭발 발동 원인:",
    "Curse overlaps:": "겹치는 저주 범위 수:",
    "Exposure Type:": "노출 유형:",
    "Is Feeding Frenzy active?": "격분 주입이 활성화되어 있나요?",
    "Projectile Travelled through Flame Wall?": "투사체가 화염 벽을 통과했나요?",
    "Stages:": "단계 수:",
    "Doom on Hex:": "사술에 적용된 멸망:",
    "Overkill damage:": "초과 처치 피해:",
    "Placed duration of Mine / Traps:": "지뢰·덫이 설치된 시간:",
    "Cast on Frostbolt?": "서리 구체에서 시전할까요?",
    "Is Infusion active?": "주입이 활성화되어 있나요?",
    "# of Intensity:": "강렬함 중첩 수:",
    "# of linked Targets:": "연결된 대상 수:",
    "Linked To Minion?": "소환수와 연결되어 있나요?",
    "Missing Unreserved Mana %:": "점유되지 않은 마나의 결손 비율(%):",
    "Damageable Minion Life:": "피해를 받을 수 있는 소환수의 생명력:",
    "Is the enemy near you?": "적이 주변에 있나요?",
    "State:": "상태:",
    "# of Overlapping Spikes:": "겹쳐 적중하는 가시 수:",
    "Pride Aura Effect:": "자부심 오라 효과:",
    "Amount of Rage Sacrificed (if not maximum):": "희생한 격노량(최대치가 아닐 때):",
    "Enable buffs:": "버프 활성화:",
    "Enable curses:": "저주 활성화:",
    "Summoned Spectre in past 8 Seconds?": "지난 8초 동안 망령을 소환했나요?",
    "Blade Vortex blade count:": "칼날 소용돌이의 칼날 수:",
    "Scorching Ray Totem stage count:": "불태우는 광선 토템의 단계 수:",
    "# of Spiders:": "거미 수:",
    "Summoned Zombie in past 8 Seconds?": "지난 8초 동안 좀비를 소환했나요?",
    "# of Shotgunning Projectiles:": "같은 대상에게 적중하는 투사체 수:",
    "# of Enemies affected:": "영향을 받는 적 수:",
    "Stance:": "태세:",
    "Changed Stance recently?": "최근 태세를 바꿨나요?",
    "Steel Shards consumed:": "소모한 강철 조각 수:",
    "Steel Wards:": "강철 수호:",
    "# of Overlapping Beams:": "겹쳐 적중하는 광선 수:",
    "# of Active Arrows:": "활성화된 화살 수:",
    "Enable Anger Aura:": "분노 오라 활성화:",
    "Enable Hatred Aura:": "증오 오라 활성화:",
    "Enable Wrath Aura:": "진노 오라 활성화:",
    "# of Nearby Bleeding Enemies:": "주변의 출혈 상태인 적 수:",
    "% chance for second proj to hit:": "보조 투사체 적중 확률(%):",
    "# of Overlapping Pods:": "겹쳐 효과를 주는 포자 주머니 수:",
    "# of Trauma Stacks:": "외상 중첩 수:",
    "Lowest Resonance Count:": "가장 적은 공명 수:",
    "Warcry Power:": "함성 위세:",
    "Damage mitigated:": "완화된 피해:",
    "Enemy size preset:": "적 크기 프리셋:",
    "Enemy radius:": "적의 반경:",
    "Minion Life override:": "소환수의 생명력 직접 지정:",
    "Total Spectre Life override:": "망령의 총 생명력 직접 지정:",
    "Nearest Totem Life override:": "가장 가까운 토템의 생명력 직접 지정:",
    "Stone Golem Life override:": "돌 골렘의 생명력 직접 지정:",
    "Lightning Infused?": "번개 주입을 받았나요?",
    "Are you Sacrificing?": "희생 중인가요?",
    "Power of Culled Enemy?": "마무리 타격으로 처치한 적의 위세:",
    "# of Brands attached to the enemy:": "적에게 부착된 낙인 수:",
    "Enemy Life % higher than Player?": "적의 생명력 비율이 플레이어보다 높은가요?",
    "Consumed an Ailment?": "상태 이상을 소모했나요?",
    "Consumed Ignite": "점화 소모",
    "Consumed Freeze": "동결 소모",
    "Consumed Shock": "감전 소모",
    "# of Corrupted Blood stacks:": "타락한 피 중첩 수:",
    "Are you in Demon Form?": "악마 형태인가요?",
    "Demonflame Stacks": "악마불꽃 중첩 수",
    "Eye of Winter gained Cold Damage:": "겨울의 눈이 획득한 냉기 피해:",
    "Eye of Winter gained Fire Damage:": "겨울의 눈이 획득한 화염 피해:",
    "Eye of Winter gained Lightning Damage:": "겨울의 눈이 획득한 번개 피해:",
    "Projectile Travelled through?": "투사체가 통과했나요?",
    "Elemental Conflux Element:": "원소 융합의 원소:",
    "# of Incisions consumed recently:": "최근 소모한 절개 수:",
    "Purple Flames collected:": "수집한 보라색 불꽃 수:",
    "Moved 2m during Skill use?": "스킬 사용 중 2m 이동했나요?",
    "Enemy has Parry Debuff": "적에게 흘려보내기 디버프가 적용됨",
    "Lightning Skill used Recently:": "최근 번개 스킬 사용:",
    "Cold Skill used Recently:": "최근 냉기 스킬 사용:",
    "Fire Skill used Recently:": "최근 화염 스킬 사용:",
    "Spear older than 0.5s?": "창을 던진 지 0.5초가 지났나요?",
    "Total Resonance Count:": "총 공명 수:",
    "Is the skill Empowered?": "스킬이 강화되었나요?",
    "Total Totem Life:": "토템의 총 생명력:",
    "Total Companion Life override:": "동료의 총 생명력 직접 지정:",
    "# of Lunar Protection:": "달의 보호 수:",
    "# of Lunar Resistance:": "달의 저항 수:",
    "# of Sunscald Stacks:": "일광화상 중첩 수:",
    "Is Avian's Might active?": "조류의 힘이 활성화되어 있나요?",
    "Is Avian's Flight active?": "조류의 비행이 활성화되어 있나요?",
    "Is Cat's Stealth active?": "고양이의 은신이 활성화되어 있나요?",
    "Is Cat's Agility active?": "고양이의 날렵함이 활성화되어 있나요?",
    "# of Crab Barriers (if not maximum):": "게의 방어막 수(최대치가 아닐 때):",
    "# of Spider's Web Stacks:": "거미줄 중첩 수:",
    "# of Barkskin Stacks:": "껍질피부 중첩 수:",
    "# of Bloodsoaked Banner stacks on enemy": "적에게 적용된 피투성이 깃발 중첩 수",
    "# Carrion Golem = # Chaos Golem:": "부패 골렘 수와 카오스 골렘 수가 같은가요?",
    "# Chaos Golem = # Stone Golem:": "카오스 골렘 수와 돌 골렘 수가 같은가요?",
    "# of Cinderflame stacks on enemy:": "적에게 적용된 잉걸불 중첩 수:",
    "# Stone Golem = # Carrion Golem:": "돌 골렘 수와 부패 골렘 수가 같은가요?",
    "Is Combat Rush active?": "전투 돌격이 활성화되어 있나요?",
    "# of Corrupting Cry stacks on enemy": "적에게 적용된 타락시키는 비명 중첩 수",
    "Is Embrace Madness active?": "광기의 포용이 활성화되어 있나요?",
    "Glorious Madness Stacks": "찬란한 광기 중첩 수",
    "Is Fresh Meat active?": "신선한 고기가 활성화되어 있나요?",
    "Is Disgorge active?": "구토가 활성화되어 있나요?",
    "# of Blooms nearby (if not maximum):": "주변 꽃 수(최대치가 아닐 때):",
    "Is Slipstream active?:": "저압기류가 활성화되어 있나요?",
    "# of Otherworldly Pressure Stacks:": "별세계의 압박 중첩 수:",
    "Is Innervation active?": "신경 자극이 활성화되어 있나요?",
    "# of Overloaded Intensity:": "과부하된 강렬함 중첩 수:",
    "Source rate for Intuitive Link": "직관의 연결 발동원 빈도",
    "Enemy has Malignant Madness?": "적에게 불길한 광기가 적용되었나요?",
    "Enemy hit by Misty Reflection?": "연무의 투영이 적에게 적중했나요?",
    "# of Momentum (if not average):": "기세 중첩 수(평균값이 아닐 때):",
    "Swiftness # of Momentum Removed:": "신속함으로 제거된 기세 중첩 수:",
    "Is Physical Aegis depleted?": "물리 비호가 모두 소진되었나요?",
    "Is the enemy marked with Signal Prey?": "적에게 먹잇감 지정이 적용되었나요?",
    "Enable Summoned Ursa's Rallying Cry:": "소환한 우르사의 집결의 함성 활성화:",
    "Disable Slashing Horror's Enrage:": "베어 가르는 공포의 격분 비활성화:",
    "Sanguimancer Demon not on Low Life:": "피 주술사 악마가 낮은 생명력 상태가 아님:",
    "Are you animating Lingering Blades?": "지속되는 칼날에 생명력을 부여하고 있나요?",
    "# of Snipe stages:": "저격 단계 수:",
    "# of Active Spectral Tigers:": "활성화된 영체 호랑이 수:",
    "# of Active Spectral Wolves:": "활성화된 영체 늑대 수:",
    "Enable Holy Relic's Boon Aura:": "신성한 유물의 은총 오라 활성화:",
    "Reaper Consumed recently?": "최근 수확자가 소환수를 소모했나요?",
    "# of Weeping Black stacks on enemy:": "적에게 적용된 검은 눈물 중첩 수:",
    "Are you Insane?": "광기 상태인가요?",
    "# of Casts currently waiting:": "현재 대기 중인 시전 횟수:",
    "% Wave of Conviction duration expired:": "신념의 파도 지속시간의 경과 비율(%):",
    "# of burning debuffs on enemy:": "적에게 적용된 화상 디버프 수:",
    "Absolution: Count skill damage once": "면죄의 스킬 피해를 한 번만 계산",
    "Dom. Blow: Count skill damage once": "지배의 맹타의 스킬 피해를 한 번만 계산",
    "Holy Strike: Count skill damage once": "신성한 강타의 스킬 피해를 한 번만 계산",
    "Sentinel of Radiance Life override:": "광휘의 파수꾼 생명력 직접 지정:",
    "Total Void Spawn Life override:": "공허 유충의 총 생명력 직접 지정:",
    "Vaal Rejuvenation Totem Life override:": "바알 회복 토템의 생명력 직접 지정:",
    "Conductivity self-only": "전도성 직접 시전만 반영",
    "Despair self-only": "절망 직접 시전만 반영",
    "Elemental Weakness self-only": "원소 약화 직접 시전만 반영",
    "Enfeeble self-only": "쇠약 직접 시전만 반영",
    "Flammability self-only": "인화성 직접 시전만 반영",
    "Frostbite self-only": "동상 직접 시전만 반영",
    "Punishment self-only": "응징 직접 시전만 반영",
    "Temporal Chains self-only": "시간의 사슬 직접 시전만 반영",
    "Vulnerability self-only": "취약성 직접 시전만 반영",
    "# of seconds since Inevitable Crit:": "피할 수 없는 치명타 명중 후 경과 시간(초):",
    "Are you on a Leyline?": "지맥 위에 있나요?",
    "Seconds building Stoicism:": "극기를 쌓은 시간(초):",
    "# of Scavenged Plating Stacks:": "주운 판금 중첩 수:",
    "# of Active Mist Ravens:": "활성화된 연무의 큰까마귀 수:",
    "Twister gained Cold Element:": "돌개바람이 냉기 원소를 획득했나요?",
    "Twister gained Fire Element:": "돌개바람이 화염 원소를 획득했나요?",
    "Twister gained Lightning Element:": "돌개바람이 번개 원소를 획득했나요?",
    "Acolyte's Unravelling:": "수행자의 흐트러짐:",
    "# of Whirlwind Stages:": "와류 단계 수:",
    "Whirlwind gained Cold Element:": "와류가 냉기 원소를 획득했나요?",
    "Whirlwind gained Fire Element:": "와류가 화염 원소를 획득했나요?",
    "Whirlwind gained Lightning Element:": "와류가 번개 원소를 획득했나요?",
    "# of Wind Dancer Stacks:": "바람의 무희 중첩 수:",
    "Total life pool of Sentinel of Radiance": "광휘의 파수꾼의 총 생명력",
    "Total Vaal Rejuvenation Totem Life:": "바알 회복 토템의 총 생명력:",
    # When In Combat
    "Do you use Power Charges?": "권능 충전을 사용하나요?",
    "# of Power Charges (if not maximum):": "권능 충전 수(최대치가 아닐 때):",
    "Do you use Frenzy Charges?": "격분 충전을 사용하나요?",
    "# of Frenzy Charges (if not maximum):": "격분 충전 수(최대치가 아닐 때):",
    "Do you use Endurance Charges?": "인내 충전을 사용하나요?",
    "# of Endurance Charges (if not maximum):": "인내 충전 수(최대치가 아닐 때):",
    "Do you use Siphoning Charges?": "흡수 충전을 사용하나요?",
    "# of Siphoning Charges (if not maximum):": "흡수 충전 수(최대치가 아닐 때):",
    "Do you use Challenger Charges?": "도전자 충전을 사용하나요?",
    "# of Challenger Charges (if not maximum):": "도전자 충전 수(최대치가 아닐 때):",
    "Do you use Blitz Charges?": "전격 충전을 사용하나요?",
    "# of Blitz Charges (if not maximum):": "전격 충전 수(최대치가 아닐 때):",
    "# of Inspiration Charges (if not maximum):": "영감 충전 수(최대치가 아닐 때):",
    "Do you use Ghost Shrouds?": "유령 연막을 사용하나요?",
    "# of Ghost Shrouds (if not maximum):": "유령 연막 수(최대치가 아닐 때):",
    "Do you wait for Max Unleash Seals?": "촉발 봉인이 최대치에 도달할 때까지 기다리나요?",
    "Do you wait for Max Seals?": "봉인이 최대치에 도달할 때까지 기다리나요?",
    "Repeat Mode:": "반복 계산 방식:",
    "Ruthless Support Mode:": "무자비 보조 계산 방식:",
    "Chance To Ignore PDR Mode:": "물리 피해 감소 무시 확률 계산 방식:",
    "# of Blood Charges (if not maximum):": "피 충전 수(최대치가 아닐 때):",
    "# of Spirit Charges:": "정신력 충전 수:",
    "# of Spirit Infusions:": "정신력 주입 수:",
    "Do your Minions use Power Charges?": "소환수가 권능 충전을 사용하나요?",
    "Do your Minions use Frenzy Charges?": "소환수가 격분 충전을 사용하나요?",
    "Do your Minions use Endur. Charges?": "소환수가 인내 충전을 사용하나요?",
    "# of Rampage Kills:": "광란으로 집계한 처치 수:",
    "# of Soul Eater Stacks:": "영혼 포식자 중첩 수:",
    "# of Minion Soul Eater Stacks:": "소환수의 영혼 포식자 중첩 수:",
    "Are you Focused?": "집중 상태인가요?",
    "Do you have Lifetap?": "생명력 전환이 적용되어 있나요?",
    "Do you have Onslaught?": "맹공이 적용되어 있나요?",
    "Do you have Arcane Surge?": "비전 쇄도가 적용되어 있나요?",
    "Do your minions have Onslaught?": "소환수에게 맹공이 적용되어 있나요?",
    "Do you have Unholy Might?": "부정한 힘이 적용되어 있나요?",
    "Do your minions have Unholy Might?": "소환수에게 부정한 힘이 적용되어 있나요?",
    "Do you have Chaotic Might?": "카오스의 힘이 적용되어 있나요?",
    "Do your minions have Chaotic Might?": "소환수에게 카오스의 힘이 적용되어 있나요?",
    "Do you have Phasing?": "차원 능력이 적용되어 있나요?",
    "Are you Fortified?": "방어 상승이 적용되어 있나요?",
    "# of Fortification Stacks (if not maximum):": "방어 상승 중첩 수(최대치가 아닐 때):",
    "Do you have Tailwind?": "순풍이 적용되어 있나요?",
    "Do you have Adrenaline?": "아드레날린이 적용되어 있나요?",
    "Changed Stance in the last 1s?": "지난 1초 동안 태세를 바꿨나요?",
    "Are you Elusive?": "도피가 적용되어 있나요?",
    "Effect of Elusive (if not average):": "도피 효과(평균값이 아닐 때):",
    "Do you have Divinity?": "신성이 적용되어 있나요?",
    "Rage:": "격노:",
    "Are you Leeching?": "흡수 중인가요?",
    "Are you Leeching Life?": "생명력을 흡수 중인가요?",
    "Are you Leeching Energy Shield?": "에너지 보호막을 흡수 중인가요?",
    "Are you Leeching Mana?": "마나를 흡수 중인가요?",
    "Minion is Leeching Energy Shield?": "소환수가 에너지 보호막을 흡수 중인가요?",
    "Do you have a Flask active?": "플라스크가 활성화되어 있나요?",
    "Used an Amethyst Flask recently?": "최근 자수정 플라스크를 사용했나요?",
    "Used a Ruby Flask recently?": "최근 루비 플라스크를 사용했나요?",
    "Used a Sapphire Flask recently?": "최근 사파이어 플라스크를 사용했나요?",
    "Used a Topaz Flask recently?": "최근 토파즈 플라스크를 사용했나요?",
    "Do you have a Tincture active?": "팅크가 활성화되어 있나요?",
    "Mana Burn Stacks:": "마나 화상 중첩 수:",
    "Do you have a Totem summoned?": "소환한 토템이 있나요?",
    "Have you Summoned a Totem Recently?": "최근 토템을 소환했나요?",
    "# of Summoned Totems (if not maximum):": "소환한 토템 수(최대치가 아닐 때):",
    "# of Nearby Allies:": "주변 동료 수:",
    "# of Nearby Corpses:": "주변 시체 수:",
    "# of Summoned Minions (if not maximum):": "소환한 소환수 수(최대치가 아닐 때):",
    "# of non-vaal skill Summoned Minions:": "바알 스킬이 아닌 스킬로 소환한 소환수 수:",
    "# of Permanent Minions (if not maximum):": "영구 소환수 수(최대치가 아닐 때):",
    "Are you on Consecrated Ground?": "신성화 지대 위에 있나요?",
    "Are you on Profane Ground?": "모독 지대 위에 있나요?",
    "Minion on Profane Ground?": "소환수가 모독 지대 위에 있나요?",
    "Are you on Brine Ground?": "염수 지대 위에 있나요?",
    "Minion on Brine Ground?": "소환수가 염수 지대 위에 있나요?",
    "Are you on Caustic Ground?": "부식성 지대 위에 있나요?",
    "Are you on Fungal Ground?": "진균 지대 위에 있나요?",
    "Are you on Burning Ground?": "불타는 지대 위에 있나요?",
    "Are you on Chilled Ground?": "냉각 지대 위에 있나요?",
    "Are you on Shocked Ground?": "감전 지대 위에 있나요?",
    "Are you Blinded?": "실명 상태인가요?",
    "Are you Burning?": "화상 상태인가요?",
    "Are you Ignited?": "점화 상태인가요?",
    "Are you Scorched?": "그을림 상태인가요?",
    "Are you Chilled?": "냉각 상태인가요?",
    "Effect of Chill:": "냉각 효과:",
    "Are you Frozen?": "동결 상태인가요?",
    "Are you Brittle?": "허약 상태인가요?",
    "Are you Shocked?": "감전 상태인가요?",
    "Effect of Shock:": "감전 효과:",
    "Are you Sapped?": "활력 감소 상태인가요?",
    "Are you Bleeding?": "출혈 상태인가요?",
    "Are you Poisoned?": "중독 상태인가요?",
    "Are you Immune to Curses?": "저주 면역인가요?",
    "# of Poison on You:": "자신에게 적용된 중독 중첩 수:",
    "# of Withered Stacks on you:": "자신에게 적용된 위축 중첩 수:",
    "# of nearby Enemies:": "주변 적 수:",
    "# of nearby Rare or Unique Enemies:": "주변 희귀·고유 적 수:",
    "Have you Hit Recently?": "최근 적중시켰나요?",
    "Have you Hit with a Spell Recently?": "최근 주문으로 적중시켰나요?",
    "Have you Crit Recently?": "최근 치명타를 가했나요?",
    "Have your Skills Crit Recently?": "최근 스킬로 치명타를 가했나요?",
    "Have your Herald Skills Crit Recently?": "최근 전령 스킬로 치명타를 가했나요?",
    "Lost a Non-Vaal Guard Skill buff recently?": "최근 바알 스킬이 아닌 방어 스킬의 버프를 잃었나요?",
    "Have you dealt a Non-Crit Recently?": "최근 치명타가 아닌 적중을 가했나요?",
    "Are you Channelling?": "집중 유지 중인가요?",
    "Channeling for # seconds:": "집중 유지 시간(초):",
    "Have you Hit Recently with Your Weapon?": "최근 무기로 적중시켰나요?",
    "Have you Killed Recently?": "최근 적을 처치했나요?",
    "# of Enemies Killed Recently:": "최근 처치한 적 수:",
    "Have you Killed in the last 3 Seconds?": "지난 3초 동안 적을 처치했나요?",
    "Killed a poisoned enemy in the last 2 Seconds?": "지난 2초 동안 중독된 적을 처치했나요?",
    "Killed a taunted enemy recently?": "최근 도발당한 적을 처치했나요?",
    "No summoned Totems in the past 2 seconds?": "지난 2초 동안 소환한 토템이 없나요?",
    "Have your Totems Killed Recently?": "최근 토템이 적을 처치했나요?",
    "Have your Totems Hit Recently?": "최근 토템이 적중시켰나요?",
    "Have your Totems Hit with a Spell Recently?": "최근 토템이 주문으로 적중시켰나요?",
    "Have you used a Brand Skill recently?": "최근 낙인 스킬을 사용했나요?",
    "# of Enemies Killed by Totems Recently:": "최근 토템이 처치한 적 수:",
    "Have your Minions Killed Recently?": "최근 소환수가 적을 처치했나요?",
    "Has a Minion Died Recently?": "최근 소환수가 사망했나요?",
    "# of Enemies Killed by Minions Recently:": "최근 소환수가 처치한 적 수:",
    "Killed enemy affected by your DoT Recently?": "최근 자신의 지속 피해를 받는 적을 처치했나요?",
    "# of Shocked Enemies Killed Recently:": "최근 처치한 감전 상태의 적 수:",
    "# of Non-Shocked Enemies Shocked  Recently:": "최근 감전 상태가 아니었다가 감전시킨 적 수:",
    "Have you Frozen an enemy Recently?": "최근 적을 동결시켰나요?",
    "Have you Chilled an enemy Recently?": "최근 적을 냉각시켰나요?",
    "Have you Shattered an enemy Recently?": "최근 적을 산산조각 냈나요?",
    "Have you Ignited an enemy Recently?": "최근 적을 점화시켰나요?",
    "# of Ignites applied Recently:": "최근 적용한 점화 수:",
    "Have you Shocked an enemy Recently?": "최근 적을 감전시켰나요?",
    "Have you Stunned an enemy Recently?": "최근 적을 기절시켰나요?",
    "Have you been Stunned Recently?": "최근 기절했나요?",
    "Have you Poisoned an enemy Recently?": "최근 적을 중독시켰나요?",
    "# of Poisons applied Recently:": "최근 적용한 중독 수:",
    "# of Life spent Recently:": "최근 소모한 생명력:",
    "# of Mana spent Recently:": "최근 소모한 마나:",
    "Has your Ward broken in the past 2s?": "지난 2초 동안 수호가 파괴되었나요?",
    "Have you been Hit Recently?": "최근 피격되었나요?",
    "# of times you have been Hit Recently:": "최근 피격 횟수:",
    "Have you been Hit by an Attack Recently?": "최근 공격에 피격되었나요?",
    "Have you been Crit Recently?": "최근 치명타에 피격되었나요?",
    "Have you taken Spell Damage Recently?": "최근 주문 피해를 받았나요?",
    "Have you Blocked Recently?": "최근 막기에 성공했나요?",
    "Have you Blocked an Attack Recently?": "최근 공격 막기에 성공했나요?",
    "Have you Blocked a Spell Recently?": "최근 주문 막기에 성공했나요?",
    "Energy Shield Recharge started Recently?": "최근 에너지 보호막 재충전이 시작되었나요?",
    "ES Recharge started past 2 seconds?": "지난 2초 동안 에너지 보호막 재충전이 시작되었나요?",
    "Have you stopped taking DoT recently?": "최근 지속 피해를 더 이상 받지 않게 되었나요?",
    "Have you used a Skill Recently?": "최근 스킬을 사용했나요?",
    "# of Skills Used Recently:": "최근 사용한 스킬 수:",
    "Have you Attacked Recently?": "최근 공격했나요?",
    "Have you Cast a Spell Recently?": "최근 주문을 시전했나요?",
    "# of Non-Instant Spells Cast Recently:": "최근 시전한 즉시 시전이 아닌 주문 수:",
    "# of Recently Applied Ailments:": "최근 적용한 상태 이상 수:",
    "Have you Suppressed Recently?": "최근 주문 피해를 억제했나요?",
    "# of Hits Suppressed Recently:": "최근 억제한 주문 적중 횟수:",
    "Have you used a Fire Skill Recently?": "최근 화염 스킬을 사용했나요?",
    "Have you used a Cold Skill Recently?": "최근 냉기 스킬을 사용했나요?",
    "Have you used a Minion Skill Recently?": "최근 소환수 스킬을 사용했나요?",
    "Have you used a Travel Skill Recently?": "최근 이동기 스킬을 사용했나요?",
    "Have you used a Movement Skill Recently?": "최근 이동 스킬을 사용했나요?",
    "Have you used a Vaal Skill Recently?": "최근 바알 스킬을 사용했나요?",
    "Do you have Soul Gain Prevention?": "영혼 획득이 차단되어 있나요?",
    "Have you used a Warcry Recently?": "최근 함성을 사용했나요?",
    "Used a Warcry in the past 8 seconds?": "지난 8초 동안 함성을 사용했나요?",
    "# of seconds Affected by a Warcry Buff:": "함성 버프의 영향을 받은 시간(초):",
    "Have you Detonated a Mine Recently": "최근 지뢰를 폭발시켰나요?",
    "# of Mines Detonated Recently:": "최근 폭발시킨 지뢰 수:",
    "# of Mines per throw:": "한 번에 던지는 지뢰 수:",
    "Have you Triggered a Trap Recently?": "최근 덫이 발동했나요?",
    "# of Traps Triggered Recently:": "최근 발동한 덫 수:",
    "Have you thrown a Trap or Mine Recently?": "최근 덫 또는 지뢰를 던졌나요?",
    "# of Traps per throw:": "한 번에 던지는 덫 수:",
    "Have you Cursed an enemy Recently?": "최근 적에게 저주를 걸었나요?",
    "Have you cast a Mark Spell Recently?": "최근 징표 주문을 시전했나요?",
    "Spawned a corpse Recently?": "최근 시체를 생성했나요?",
    "Consumed a corpse Recently?": "최근 시체를 소모했나요?",
    "Consumed a corpse in the past 2s?": "지난 2초 동안 시체를 소모했나요?",
    "# of Corpses Consumed Recently:": "최근 소모한 시체 수:",
    "# of Warcries Used Recently:": "최근 사용한 함성 수:",
    "Taunted an enemy Recently?": "최근 적을 도발했나요?",
    "Killed a Rare or Unique enemy Recently?": "최근 희귀 또는 고유 적을 처치했나요?",
    "Impaled an enemy recently?": "최근 적을 꿰뚫었나요?",
    "# of Impales on enemy (if not maximum):": "적에게 적용된 꿰뚫기 중첩 수(최대치가 아닐 때):",
    "Have you caused Bleeding Recently?": "최근 출혈을 유발했나요?",
    "# of Bleeds on enemy (if not maximum):": "적에게 적용된 출혈 중첩 수(최대치가 아닐 때):",
    "Do your hits always stun?": "적중 시 항상 기절시키나요?",
    "PvP Tvalue override (ms):": "PvP 보정 공식의 T값 직접 지정(밀리초):",
    "Are you Sprinting?": "전력 질주 중인가요?",
    "# of Tailwind Stacks:": "순풍 중첩 수:",
    "Minion Rage:": "소환수의 격노:",
    "Combo:": "연계:",
    "Are you out of Life Flask uses?": "생명력 플라스크 사용 횟수를 모두 소진했나요?",
    "Guard:": "가호:",
    "Do you have a Life Flask active?": "생명력 플라스크 효과를 받고 있나요?",
    "Do you have a Mana Flask active?": "마나 플라스크 효과를 받고 있나요?",
    "# of Buried Blades in your Presence:": "자신의 접근 범위 내 매장된 칼날 수:",
    "Is the hit an Opening Blow?": "이번 명중이 최초 일격인가요?",
    "Are you in Stealth?": "은신 상태인가요?",
    "Has Stealth broken Recently?": "최근 은신이 해제됐나요?",
    "Are you Readied?": "준비 태세인가요?",
    "Used a Skill from Ready Stance Recently?": "최근 준비 태세에서 스킬을 사용했나요?",
    "# of Hazards triggered in past 8s:": "지난 8초 동안 발동한 위해 요소 수:",
    "Additional Decay inflicted per second:": "초당 추가 부패 유발량:",
    "Does the enemy always have Decay?": "적이 항상 부패 상태인가요?",
    "Do you have a Charm active?": "호신부가 활성화되어 있나요?",
    "Is a Companion in your Presence?": "자신의 접근 범위에 동료가 있나요?",
    "# of Minions in your Presence:": "자신의 접근 범위에 있는 소환수 수:",
    "Are you on Ignited Ground?": "점화 지대 위에 있나요?",
    "Did you Chill yourself?": "자신을 냉각시켰나요?",
    "Are you surrounded?": "포위 상태인가요?",
    "Have you Melee Hit Recently?": "최근 근접 적중을 가했나요?",
    "Have you Hit with a Proj. Att. Recently?": "최근 투사체 공격으로 적중시켰나요?",
    "Have you Crit in the past 8s?": "지난 8초 동안 치명타를 가했나요?",
    "Killed a Shocked enemy in the last 3 Seconds?": "지난 3초 동안 감전된 적을 처치했나요?",
    "Have you Pinned an enemy Recently?": "최근 적을 고정시켰나요?",
    "# of Life spent in past 8s:": "지난 8초 동안 소모한 생명력:",
    "# of times Stunned Recently:": "최근 기절한 횟수:",
    "Currently Shapeshifted?": "현재 형태 변환 중인가요?",
    "Shapeshifted to animal recently?": "최근 동물로 형태 변환했나요?",
    "Shapeshifted to human recently?": "최근 인간으로 형태 변환했나요?",
    "Infusion consumed recently?": "최근 주입을 소모했나요?",
    "Are you in dodge roll?": "회피 구르기 중인가요?",
    "Have you Active Blocked Recently?": "최근 능동적으로 막았나요?",
    "Have you Parried Recently?": "최근 흘려보내기에 성공했나요?",
    "Have you Dodge Rolled Recently?": "최근 회피 구르기를 했나요?",
    "Have you Triggered a skill Recently?": "최근 스킬을 발동했나요?",
    "Have you used a Mark Recently?": "최근 징표를 사용했나요?",
    "Have you Reloaded Recently?": "최근 재장전했나요?",
    "Do your hits always Stun?": "적중 시 항상 기절시키나요?",
    "Do your hits always Heavy Stun?": "적중 시 항상 강력 기절시키나요?",
    "Reserved Darkness:": "점유된 어둠:",
    "Reserved Nightguard:": "점유된 밤의 수호:",
    "# of Hazards triggered recently:": "최근 발동한 위해 요소 수:",
    "Do you have Sacrificial Zeal?": "희생의 열의가 적용되어 있나요?",
    "Do you have Vaal Arc's Lucky Buff?": "바알 연쇄 번개의 행운 버프가 적용되어 있나요?",
    "Defiance:": "저항:",
    "Do you have Wild Savagery?": "야생의 만행이 적용되어 있나요?",
    "Consumed 12 Steel Shards Recently?": "최근 강철 조각을 12개 소모했나요?",
    "Consumed 8 Steel Shards Recently?": "최근 강철 조각을 8개 소모했나요?",
    "Have you taken a Savage Hit Recently?": "최근 야만적인 타격을 받았나요?",
    "Taken Fire Damage from enemy Hit Recently?": "최근 적의 적중으로 화염 피해를 받았나요?",
    "Do you have Convergence?": "수렴이 적용되어 있나요?",
    "Is Pendulum of Destruction active?": "파괴의 진자가 활성화되어 있나요?",
    "Conflux Buff:": "융합 버프:",
    "Highest damage type Override:": "피해가 가장 높은 유형 직접 지정:",
    "Heartstopper Mode:": "심정지 적용 방식:",
    "Is Bastion of Hope active?": "희망의 보루가 활성화되어 있나요?",
    "Is Magmatic Strikes active?": "마그마성 일격이 활성화되어 있나요?",
    "Are you in Her Embrace?": "그녀의 포옹이 적용되어 있나요?",
    "Is Champion's Intimidate active?": "챔피언의 위협이 활성화되어 있나요?",
    "Stunned while Casting Recently?": "최근 시전 중 기절했나요?",
    "Have you Cast a Spell in the last second?": "지난 1초 동안 주문을 시전했나요?",
    "How many spells cast in the last 8 seconds?": "지난 8초 동안 시전한 주문 수:",
    "Have you cast Dash Recently?": "최근 질주를 시전했나요?",
    "# of Vaal Skills used in the past 8 Seconds:": "지난 8초 동안 사용한 바알 스킬 수:",
    "Sacrifice Minion on Attack": "공격 시 소환수 희생",
    "Has Ravenous consumed a corpse?": "굶주림으로 시체를 소모했나요?",
    "Lost an Endurance Charge in the past 8s?": "지난 8초 동안 인내 충전을 잃었나요?",
    "# of Endurance Charges lost Recently:": "최근 잃은 인내 충전 수:",
    "Blocked a Hit from a Unique enemy in the past 10s?": "지난 10초 동안 고유 적의 적중을 막았나요?",
    "Number of times you've Blocked in the past 10s": "지난 10초 동안 막기에 성공한 횟수",
    "# of Fragile Regrowth Stacks:": "연약한 재성장 중첩 수:",
    "Do you have Iron Reflexes?": "철의 반사 신경이 적용되어 있나요?",
    "Augyre rotating buff:": "오그레의 순환 버프:",
    "Do you have Avatar Of Fire?": "불의 화신이 적용되어 있나요?",
    "Do you have Manastorm's Buff?": "마나폭풍 버프가 적용되어 있나요?",
    "Gamblesprint Movement Speed": "도박질주의 이동 속도",
    "Do you have Everlasting Sacrifice?": "영원히 계속되는 희생이 적용되어 있나요?",
    "Do you have Fanaticism?": "광신주의가 적용되어 있나요?",
    "# of Boss's Faces Broken:": "부서진 보스 얼굴 수:",
    "Do you have Quicksand Hourglass?": "유사 모래시계가 적용되어 있나요?",
    # For Effective DPS
    "# of times Skill has Forked:": "스킬이 갈래를 낸 횟수:",
    "# of times Skill has Chained:": "스킬이 연쇄한 횟수:",
    "# of times Skill has Pierced:": "스킬이 관통한 횟수:",
    "Melee distance to enemy:": "적까지의 근접 거리:",
    "Projectile travel distance:": "투사체 이동 거리:",
    "Distance to enemy:": "적까지의 거리:",
    "Is the enemy at Close Range?": "적이 근거리 안에 있나요?",
    "Enemy in Your Presence Duration": "적이 자신의 접근 범위 안에 있었던 시간",
    "Is the enemy Moving?": "적이 이동 중인가요?",
    "Is the enemy on Full Life?": "적이 최대 생명력 상태인가요?",
    "Is the enemy on Low Life?": "적이 낮은 생명력 상태인가요?",
    "Is the enemy Cursed?": "적에게 저주가 걸려 있나요?",
    "Is the enemy Stunned?": "적이 기절 상태인가요?",
    "Is the enemy Bleeding?": "적이 출혈 상태인가요?",
    "Bleed Stack Potential override:": "출혈 중첩 가능 횟수 직접 지정:",
    "Cap to Single Bleed on enemy?": "적에게 적용되는 출혈을 한 개로 제한할까요?",
    "# of Rupture stacks?": "파열 중첩 수:",
    "Is the enemy Poisoned?": "적이 중독 상태인가요?",
    "# of Poison on enemy:": "적에게 적용된 중독 중첩 수:",
    "Is the enemy non-Poisoned?": "적이 중독되지 않았나요?",
    "#% of Curse Expired on enemy:": "적에게 적용된 저주의 경과 비율(%):",
    "Curse Duration Expired on enemy:": "적에게 적용된 저주의 경과 시간:",
    "# of Withered Stacks:": "위축 중첩 수:",
    "# of Corrosion Stacks:": "부식 중첩 수:",
    "# of Ensnare Stacks:": "올가미 중첩 수:",
    "Is the enemy Maimed?": "적에게 힘줄 절단이 적용되었나요?",
    "Is the enemy Hindered?": "적에게 이동 방해가 적용되었나요?",
    "Is the enemy Blinded?": "적이 실명 상태인가요?",
    "Effect of Blind (if not maximum):": "실명 효과(최대치가 아닐 때):",
    "Is the enemy Taunted?": "적이 도발 상태인가요?",
    "Is the enemy Debilitated?": "적에게 약화가 적용되었나요?",
    "Is the enemy Pacified?": "적에게 평정이 적용되었나요?",
    "Is the enemy Burning?": "적이 화상 상태인가요?",
    "Is the enemy Ignited?": "적이 점화 상태인가요?",
    "Ignite Stack Potential override:": "점화 중첩 가능 횟수 직접 지정:",
    "Is the enemy Scorched?": "적이 그을림 상태인가요?",
    "Effect of Scorched:": "그을림 효과:",
    "Scorch Stacks": "그을림 중첩 수",
    "Is the enemy on Scorched Ground?": "적이 그을린 지대 위에 있나요?",
    "Is the enemy Chilled?": "적이 냉각 상태인가요?",
    "Seconds of chill on enemy?": "적에게 적용된 냉각 시간(초):",
    "Is the enemy Chilled by your Hits?": "자신의 적중으로 적이 냉각되었나요?",
    "Hoarfrost Stacks": "흰서리 중첩 수",
    "Is the enemy Frozen?": "적이 동결 상태인가요?",
    "Seconds of freeze on enemy?": "적에게 적용된 동결 시간(초):",
    "Is the enemy Brittle?": "적이 허약 상태인가요?",
    "Effect of Brittle:": "허약 효과:",
    "Is the enemy on Brittle Ground?": "적이 허약 지대 위에 있나요?",
    "Is the enemy Shocked?": "적이 감전 상태인가요?",
    "Shock Stacks": "감전 중첩 수",
    "Is the enemy on Shocked Ground?": "적이 감전 지대 위에 있나요?",
    "Is the enemy Sapped?": "적에게 활력 감소가 적용되었나요?",
    "Effect of Sap:": "활력 감소 효과:",
    "Is the enemy on Sapped Ground?": "적이 활력 감소 지대 위에 있나요?",
    "# of Freeze / Shock / Ignite on enemy:": "적에게 적용된 동결·감전·점화 수:",
    "Is the enemy Exposed to Fire?": "적에게 화염 노출이 적용되었나요?",
    "Is the enemy Exposed to Cold?": "적에게 냉기 노출이 적용되었나요?",
    "Is the enemy Exposed to Lightning?": "적에게 번개 노출이 적용되었나요?",
    "Is the enemy Intimidated?": "적에게 위협이 적용되었나요?",
    "Is the enemy Crushed?": "적에게 분쇄가 적용되었나요?",
    "Is the enemy near you Linked target?": "적이 자신과 연결된 대상의 주변에 있나요?",
    "Is the enemy Unnerved?": "적에게 낙담이 적용되었나요?",
    "Is the enemy covered in Ash?": "적이 재로 뒤덮였나요?",
    "Is the enemy covered in Frost?": "적이 서리로 뒤덮였나요?",
    "Is the enemy on Consecrated Ground?": "적이 신성화 지대 위에 있나요?",
    "Does the enemy have Energy Shield?": "적에게 에너지 보호막이 있나요?",
    "Is the enemy on Profane Ground?": "적이 모독 지대 위에 있나요?",
    "# of Grasping Vines affecting enemy:": "적에게 적용된 탐욕스러운 덩굴 수:",
    "Is the enemy on Fungal Ground?": "적이 진균 지대 위에 있나요?",
    "Is the enemy on Brine Ground?": "적이 염수 지대 위에 있나요?",
    "Is the enemy in a Chilling area?": "적이 냉각 범위 안에 있나요?",
    "Is the enemy in the Frost Shield area?": "적이 서리 방패 범위 안에 있나요?",
    "Is the enemy Life% higher than yours?": "적의 생명력 비율이 자신보다 높은가요?",
    "Enemy was Hit by Fire Damage?": "적이 화염 피해에 피격되었나요?",
    "Enemy was Hit by Cold Damage?": "적이 냉기 피해에 피격되었나요?",
    "Enemy was Hit by Light. Damage?": "적이 번개 피해에 피격되었나요?",
    "Is the enemy in RF or Scorching Ray:": "적이 정의의 화염 또는 불태우는 광선 범위 안에 있나요?",
    "Ignore Skill Hit Damage?": "스킬의 적중 피해를 무시할까요?",
    "Is the enemy in your Link beams?": "적이 자신의 연결 광선에 닿아 있나요?",
    "Enemy hit you with Fire Damage?": "적으로부터 화염 피해에 피격되었나요?",
    "Enemy hit you with Cold Damage?": "적으로부터 냉기 피해에 피격되었나요?",
    "Enemy hit you with Light. Damage?": "적으로부터 번개 피해에 피격되었나요?",
    "# bolts reloaded past 6 seconds": "지난 6초 동안 재장전한 볼트 수",
    "# bolts reloaded past 8 seconds": "지난 8초 동안 재장전한 볼트 수",
    "# different Ammo Types Shot past 10s": "지난 10초 동안 발사한 탄약의 종류 수",
    "# different Grenade Types Shot past 10s": "지난 10초 동안 발사한 수류탄의 종류 수",
    "# of seconds stationary:": "유탄이 정지 상태를 유지한 시간(초):",
    "Enemy exited Presence Recently?": "최근 적이 접근 범위를 벗어났나요?",
    "Enemy entered Presence Recently?": "최근 적이 접근 범위에 들어왔나요?",
    "Is the Bleed Aggravated?": "출혈이 가중되었나요?",
    "Is enemy Armour Broken?": "적의 방어구가 파괴되었나요?",
    "# of Broken Armour (if not maximum):": "파괴된 방어도(최대치가 아닐 때):",
    "Is the enemy Dazed?": "적이 혼미 상태인가요?",
    "Is the enemy Heavy Stunned?": "적이 강력 기절 상태인가요?",
    "# of Bleeds on enemy (if not average):": "적에게 적용된 출혈 수(평균값이 아닐 때):",
    "# of Incision Stacks:": "절개 중첩 수:",
    "# of Faerie Fire Stacks:": "요정 화염 중첩 수:",
    "# of Poisons on enemy (if not average):": "적에게 적용된 중독 수(평균값이 아닐 때):",
    "Is the enemy Pinned?": "적이 고정 상태인가요?",
    "Is the enemy Immobilised?": "적이 이동 불가 상태인가요?",
    "Enemy affected by Hazard recently?": "최근 적이 위해 요소의 영향을 받았나요?",
    "# of Ignites on enemy (if not average):": "적에게 적용된 점화 수(평균값이 아닐 때):",
    "Chill Stacks": "냉각 중첩 수",
    "Is the enemy on Chilled Ground?": "적이 냉각 지대 위에 있나요?",
    "Effect of Shock (if not maximum):": "감전 효과(최대치가 아닐 때):",
    "Is the enemy Electrocuted?": "적이 전기 처형 상태인가요?",
    "Is the enemy Isolated?": "적이 고립 상태인가요?",
    "Is the enemy Critically Weak": "적에게 치명타 약화가 적용되었나요?",
    "Critical weakness stacks:": "치명타 약화 중첩 수:",
    "Does enemy have Open Weakness?": "적에게 드러난 약점이 있나요?",
    "Enemy Open Weakness Presence?": "드러난 약점이 있는 적이 접근 범위 안에 있나요?",
    "Is the enemy Excommunicated?": "적이 파문당했나요?",
    "Barnacle Stacks": "따개비 중첩 수",
    "Is enemy affected by Hallowing Flame?": "적이 거룩한 불길의 영향을 받나요?",
    "Hallowing Flame stacks": "거룩한 불길 중첩 수",
    "Hallowing Flames removed by an ally recently": "최근 동료가 제거한 거룩한 불길 중첩 수",
    "Inc. magnitude of Hallowing Flame stacks": "거룩한 불길 중첩 강도 증가",
    "# of Mania Stacks": "광기 중첩 수",
    "Have Acceleration Shrine?": "‘가속의 성소’ 버프가 적용되어 있나요?",
    "Have Brutal Shrine?": "‘난폭의 성소’ 버프가 적용되어 있나요?",
    "Have Diamond Shrine?": "‘다이아몬드의 성소’ 버프가 적용되어 있나요?",
    "Have Divine Shrine?": "‘신성한 성소’ 버프가 적용되어 있나요?",
    "Have Echoing Shrine?": "‘메아리의 성소’ 버프가 적용되어 있나요?",
    "Have Gloom Shrine?": "‘순흑의 성소’ 버프가 적용되어 있나요?",
    "Have Greater Freezing Shrine?": "‘상위 동결의 성소’ 버프가 적용되어 있나요?",
    "Have Greater Shocking Shrine?": "‘상위 감전의 성소’ 버프가 적용되어 있나요?",
    "Have Greater Skeletal Shrine?": "‘상위 해골의 성소’ 버프가 적용되어 있나요?",
    "Have Impenetrable Shrine?": "‘중갑의 성소’ 버프가 적용되어 있나요?",
    "Have Massive Shrine?": "‘거대화의 성소’ 버프가 적용되어 있나요?",
    "Have Replenishing Shrine?": "‘회복의 성소’ 버프가 적용되어 있나요?",
    "Have Resistance Shrine?": "‘저항의 성소’ 버프가 적용되어 있나요?",
    "Have Resonating Shrine?": "‘공명의 성소’ 버프가 적용되어 있나요?",
    "Have Lesser Acceleration Shrine?": "‘하위 가속의 성소’ 버프가 적용되어 있나요?",
    "Have Lesser Brutal Shrine?": "‘하위 난폭의 성소’ 버프가 적용되어 있나요?",
    "Have Lesser Impenetrable Shrine?": "‘하위 중갑의 성소’ 버프가 적용되어 있나요?",
    "Have Lesser Massive Shrine?": "‘하위 거대화의 성소’ 버프가 적용되어 있나요?",
    "Have Lesser Replenishing Shrine?": "‘하위 회복의 성소’ 버프가 적용되어 있나요?",
    "Have Lesser Resistance Shrine?": "‘하위 저항의 성소’ 버프가 적용되어 있나요?",
    "Have Blood Shrine of Rats?": "‘쥐의 피 성소’ 버프가 적용되어 있나요?",
    "Have Blood Shrine of Locusts?": "‘메뚜기의 피 성소’ 버프가 적용되어 있나요?",
    "Have Blood Shrine of Toads?": "‘두꺼비의 피 성소’ 버프가 적용되어 있나요?",
    "Have Blood Shrine of Crows?": "‘까마귀의 피 성소’ 버프가 적용되어 있나요?",
    "Have Blood Shrine of Bats?": "‘박쥐의 피 성소’ 버프가 적용되어 있나요?",
    "Meta Skills:": "메타 스킬:",
    "Charm Charges used per second:": "초당 사용한 호신부 충전:",
}

CHOICES: dict[str, str] = {
    "None": "없음",
    "Nothing": "없음",
    "No": "아니요",
    "Default": "기본값",
    "Base": "기본값",
    "Average": "평균",
    "Minimum": "최소",
    "Maximum": "최대",
    "Initial effect": "초기 효과",
    "Maximum effect": "최대 효과",
    "Max Effect": "최대 효과",
    "Max Hit": "최대 적중 피해",
    "Crits Only": "치명타만",
    "Burst": "급속 재생 최대치",
    "Unlucky": "불운",
    "Very Unlucky": "매우 불운",
    "Physical": "물리",
    "Fire": "화염",
    "Cold": "냉기",
    "Lightning": "번개",
    "Chaos": "카오스",
    "Untyped": "유형 없음",
    "Melee": "근접",
    "Projectile": "투사체",
    "Spell": "주문",
    "Projectile Spell": "투사체 주문",
    "Hit": "적중",
    "Damage Over Time": "지속 피해",
    "Damage over Time": "지속 피해",
    "Area of Effect": "효과 범위",
    "Elemental Damage": "원소 피해",
    "Chilling": "냉각",
    "Shocking": "감전",
    "Igniting": "점화",
    "Chill + Shock + Ignite": "냉각 + 감전 + 점화",
    "Incubating": "배양 중",
    "Infecting": "감염 중",
    "Small": "소형",
    "Medium": "중형",
    "Large": "대형",
    "Huge": "초대형",
    "Final only": "마지막 반복만",
    "Final (all hits use final)": "마지막 반복의 피해를 모든 적중에 적용",
    "Blood Stance": "피 태세",
    "Sand Stance": "모래 태세",
    "Curse Expiration": "저주 만료",
    "Curse Replacement": "저주 교체",
    "Vixen's Curse": "빅센의 저주",
    "Hexblast Replacement": "사술 폭발로 교체",
    "Elemental Overload": "원소 과부하",
    "Resolute Technique": "확고한 기술",
    "Red": "빨간색",
    "Yellow": "노란색",
    "White": "흰색",
    "Kill all": "모두 처치",
    "Help Oak": "오크 돕기",
    "Help Kraityn": "크레이틴 돕기",
    "Help Alira": "알리라 돕기",
    "Soul of the Brine King": "염수왕의 영혼",
    "Soul of Lunaris": "루나리스의 영혼",
    "Soul of Solaris": "솔라리스의 영혼",
    "Soul of Arakaali": "아라칼리의 영혼",
    "Soul of Gruthkul": "그루스컬의 영혼",
    "Soul of Yugul": "유굴의 영혼",
    "Soul of Abberath": "아버라스의 영혼",
    "Soul of Tukohama": "투코하마의 영혼",
    "Soul of Garukhan": "가루칸의 영혼",
    "Soul of Ralakesh": "랄라케쉬의 영혼",
    "Soul of Ryslatha": "리슬라사의 영혼",
    "Soul of Shakari": "샤카리의 영혼",
    "Act 1 (0%)": "1장(0%)",
    "Act 2 (-10%)": "2장(-10%)",
    "Act 3 (-20%)": "3장(-20%)",
    "Act 4 (-30%)": "4장(-30%)",
    "Act 5 (-30%)": "5장(-30%)",
    "Act 5 (-40%)": "5장(-40%)",
    "Act 6 (-50%)": "6장(-50%)",
    "Act 10 (-60%)": "10장(-60%)",
    "Endgame (-60%)": "엔드게임(-60%)",
    "Standard Boss": "일반 보스",
    "Guardian/Pinnacle Boss": "수호자/최종 보스",
    "Uber Pinnacle Boss": "우버 최종 보스",
    "20% Delirious": "환영 20%",
    "40% Delirious": "환영 40%",
    "60% Delirious": "환영 60%",
    "80% Delirious": "환영 80%",
    "100% Delirious": "환영 100%",
    "Atziri Flameblast": "앗지리의 화염 폭발",
    "Shaper Ball": "쉐이퍼의 구체",
    "Shaper Slam": "쉐이퍼의 강타",
    "Shaper Beam": "쉐이퍼의 광선",
    "Sirus Meteor": "사이러스의 운석",
    "Cortex Ground Degen": "코텍스의 지면 지속 피해",
    "Exarch Ball": "작열의 총주교의 구체",
    "Eater Beam": "세계 포식자의 광선",
    "Maven Fireball": "메이븐의 화염구",
    "Maven Memory Game": "메이븐의 기억 게임",
    "Unravelling Frost": "풀려나는 서리",
    "Unravelling Flame": "풀려나는 화염",
    "Unravelling Bolt": "풀려나는 번개",
    "30% increased Charm Charges Gained\n\t+1 Charm Slot": "호신부 충전량 30% 증가\n\t호신부 슬롯 +1개",
    "30% increased Charm Effect Duration\n\t+1 Charm Slot": "호신부 효과 지속시간 30% 증가\n\t호신부 슬롯 +1개",
    "25% increased Stun Threshold": "기절 한계치 25% 증가",
    "30% increased Elemental Ailment Threshold": "원소 상태 이상 한계치 30% 증가",
    "25% increased Mana Regeneration Rate": "마나 재생 속도 25% 증가",
    "30% increased Global Armour, Evasion and Energy Shield": "일반 방어도, 회피, 에너지 보호막 30% 증가",
    (
        "+15% of Armour also applies to Elemental Damage\n"
        "\tGain Deflection Rating equal to 12% of Evasion Rating\n"
        "\t12% faster start of Energy Shield Recharge"
    ): (
        "방어도의 15%가 원소 피해에도 적용\n"
        "\t회피의 12%와 동일한 튕겨내기 평점 획득\n"
        "\t에너지 보호막 재충전 시작 속도 12% 가속"
    ),
    "+5 to Dexterity": "민첩 +5",
    "+5 to Intelligence": "지능 +5",
    "+5 to Strength": "힘 +5",
    "+5% to Lightning Resistance": "번개 저항 +5%",
    "+5% to Cold Resistance": "냉기 저항 +5%",
    "+5% to Fire Resistance": "화염 저항 +5%",
    "30% increased Life Recovery from Flasks": "플라스크로 얻는 생명력 회복량 30% 증가",
    "30% increased Mana Recovery from Flasks": "플라스크로 얻는 마나 회복량 30% 증가",
    "+5% to all Elemental Resistances": "모든 원소 저항 +5%",
    "3% increased Movement Speed": "이동 속도 3% 증가",
    "15% increased Global Armour, Evasion and Energy Shield": "일반 방어도, 회피, 에너지 보호막 15% 증가",
    "20% increased Presence Area Of Effect": "접근 효과 범위 20% 증가",
    "12% increased Cooldown Recovery Rate": "재사용 대기시간 회복 속도 12% 증가",
    "+5 to all Attributes": "모든 능력치 +5",
    (
        "5% increased Experience Gain\n\t-5% to all Elemental Resistances"
        "\n\t3% reduced Movement Speed\n\t15% reduced Global Armour, Evasion and Energy Shield"
        "\n\t20% reduced Presence Area Of Effect\n\t12% reduced Cooldown Recovery Rate"
        "\n\t5% reduced Attributes"
    ): (
        "경험치 획득량 5% 증가\n\t모든 원소 저항 -5%"
        "\n\t이동 속도 3% 감소\n\t일반 방어도, 회피, 에너지 보호막 15% 감소"
        "\n\t접근 효과 범위 20% 감소\n\t재사용 대기시간 회복 속도 12% 감소"
        "\n\t능력치 5% 감소"
    ),
    "Enemy Phys D R                                Physical Damage reductionArmoured": "적의 물리 피해 감소",
    "Enemy is Hexproof?                                Hexproof": "적이 사술 방지 상태",
    "Less Curse effect                                of Curses on enemyHexwarded": "적에게 적용되는 저주 효과 감폭",
    "Enemy Resist                                has Elemental / ChaosResistant": "적의 원소·카오스 저항",
    "Enemy Cannot Be Slowed                                 Monsters Taunted Action Speed modified below base valueUnstoppable": "적의 행동 속도가 기본값 미만으로 내려가지 않음",
    "avoid Poison and Bleed:                                Enemy Impervious": "적이 중독 및 출혈 회피",
    "Enemy Inc Damage                                has increased DamageSavage": "적의 피해 증가",
    "Enemy Phys As Fire                                 Monsters deal to extra Physical DamageBurning": "적이 물리 피해의 일부를 추가 화염 피해로 획득",
    "Enemy Phys As Cold                                 Monsters deal to extra Physical DamageFreezing": "적이 물리 피해의 일부를 추가 냉기 피해로 획득",
    "Enemy Phys As Lightning                                 Monsters deal to extra Physical DamageShocking": "적이 물리 피해의 일부를 추가 번개 피해로 획득",
    "Enemy Phys As Chaos                                 Monsters deal to extra Physical Damage Inflict Withered for seconds on Hit Profane": "적이 물리 피해의 일부를 추가 카오스 피해로 획득하고 적중 시 위축 유발",
    "Enemy Inc Speed                                 to increased Monster Movement Attack CastFleet": "적의 이동·공격·시전 속도 증가",
    "Enemy Impale                                 Monsters have chance to with Attacks Impaling": "적의 공격이 일정 확률로 꿰뚫기 유발",
    "Hits always Ignites                                 All Monster Damage from Conflagrating": "적의 적중이 항상 점화 유발",
    "Elemental Ailments on Hit                                 Monsters have chance to cause Empowered": "적이 적중 시 일정 확률로 원소 상태 이상 유발",
    "Boss Inc Damage / Speed                                 Unique deals increased has Attack and CastOverlord's": "고유 보스의 피해 및 공격·시전 속도 증가",
    "Cannot Leech                                Life / Manaof Congealment": "플레이어가 생명력·마나를 흡수할 수 없음",
    "reduced Flask Charges                                Gainsof Drought": "플레이어의 플라스크 충전량 감소",
    "-X% maximum Res                                Resistancesof Exposure": "플레이어의 최대 저항 감소",
    "Less Area of Effect:                                of Impotence": "플레이어의 효과 범위 감폭",
    "avoid Elemental Ailments:                                Enemyof Impotence": "적이 원소 상태 이상 회피",
    "Enemy has inc. Accuracy: / Players have to amount of Suppressed Spell Damage Prevented                                of Miring": "적의 명중률 증가 및 플레이어의 주문 피해 억제 시 방지하는 피해량 감소",
    "Reduced Block Chance / less Armour:                                of Rust": "플레이어의 막기 확률 감소 및 방어도 감폭",
    "Less Recovery Rate of Life and Energy Shield:                                of Smothering": "플레이어의 생명력·에너지 보호막 회복 속도 감폭",
    "Cannot Regen                                Life, Mana or ESof Stasis": "플레이어가 생명력·마나·에너지 보호막을 재생할 수 없음",
    "Enemy takes red. Extra Crit Damage:                                of Toughness": "적이 받는 치명타 추가 피해 감소",
    "Less Cooldown Recovery                                 Players have Rateof Fatigue": "플레이어의 재사용 대기시간 회복 속도 감폭",
    "Reduced Aura Effect                                 Players have Non-Curse Auras from Skillsof Doubt": "플레이어의 저주가 아닌 스킬 오라 효과 감소",
    "Less Accuracy                                 Players have Ratingof Imprecision": "플레이어의 명중률 감폭",
    "Poison On Hit                                 Monsters of Venom": "적이 적중 시 중독 유발",
    "Enemy Critical Strike                                 Monsters have to increased Chance Monster Multiplierof Deadliness": "적의 치명타 확률 및 치명타 피해 배율 증가",
}

TOOLTIPS: dict[str, str] = {
    (
        "Guard absorbs damage from Hits before your Energy Shield and Life.\n"
        "Enter the amount of your current Guard buff."
    ): "가호가 에너지 보호막과 생명력보다 먼저 명중 피해를 흡수합니다.\n현재 가호 버프 수치를 입력하세요.",
    (
        "This is automatically enabled if you have a Life flask active,\n"
        "but you can use this option to force it if necessary."
    ): "생명력 플라스크 효과를 받으면 자동으로 켜집니다.\n필요하면 이 옵션으로 직접 켤 수 있습니다.",
    (
        "This is automatically enabled if you have a Mana flask active,\n"
        "but you can use this option to force it if necessary."
    ): "마나 플라스크 효과를 받으면 자동으로 켜집니다.\n필요하면 이 옵션으로 직접 켤 수 있습니다.",
    (
        "Decay inflicted on the enemy per second by sources Path of Building does not calculate,\n"
        "such as Herald of Chayula or allies.\n"
        "This is added to the Decay inflicted by your skills when working out how long the enemy has Decay."
    ): (
        "차율라의 전령이나 동료 등 Path of Building이 계산하지 않는 원인이 적에게 초당 유발하는 부패의 양입니다.\n"
        "적의 부패 지속시간을 계산할 때 자신의 스킬이 유발하는 부패에 더합니다."
    ),
    (
        "Skills that remove Decay deal their extra damage all of the time, instead of only as long as\n"
        "the Decay you inflict lasts.\n"
        "Use this for burst damage against an enemy that is already fully Decayed."
    ): (
        "부패를 제거하는 스킬의 추가 피해가 부패 지속시간과 관계없이 항상 적용됩니다.\n"
        "이미 부패가 최대치에 도달한 적에게 가하는 순간 피해를 계산할 때 사용하세요."
    ),
    "+5% to all Elemental Resistances": "모든 원소 저항 +5%",
    "+10 to Spirit": "정신력 +10",
    "5% increased maximum Life\n5% increased maximum Mana": "최대 생명력 5% 증가\n최대 마나 5% 증가",
    (
        "Sets the maximum life of the target corpse for Detonate Dead and similar skills.\n"
        "For reference, a level 70 monster has 6937 base life, and a level 80 monster has 12787."
    ): (
        "시체 폭발과 유사한 스킬이 대상으로 삼는 시체의 최대 생명력을 설정합니다.\n"
        "참고로 70레벨 몬스터의 기본 생명력은 6937, 80레벨 몬스터는 12787입니다."
    ),
    (
        "Sets the maximum life of the target corpse for Detonate Dead and similar skills.\n"
        "For reference, a level 70 monster has 11148 base life, and a level 80 monster has 31065."
    ): (
        "시체 폭발과 유사한 스킬이 대상으로 삼는 시체의 최대 생명력을 설정합니다.\n"
        "참고로 70레벨 몬스터의 기본 생명력은 11148, 80레벨 몬스터는 31065입니다."
    ),
    "Applies mods that use `while stationary` and `per / every second while stationary`": "‘정지 상태일 때’ 및 ‘정지 상태로 보낸 1초마다’ 적용되는 속성을 반영합니다.",
    (
        "For recovery scaling per missing unreserved Life.\n"
        "Blank assumes full unreserved Life, or Petrified Blood's non-flask recovery limit:\n"
        "50% maximum Life (55% with the Low Life mastery), accounting for reservation.\n"
        "An explicit value, including 0, overrides this assumption.\n"
        "Does not change other Full/Low Life settings."
    ): (
        "점유되지 않은 생명력의 결손량에 따라 달라지는 회복을 계산합니다.\n"
        "비워 두면 점유되지 않은 생명력이 가득 찼다고 가정합니다. 석화된 피가 적용되어 있으면 플라스크 외 회복 한도를 사용합니다.\n"
        "이 한도는 점유량을 반영한 최대 생명력의 50%입니다(낮은 생명력 숙련이 있으면 55%).\n"
        "0을 포함해 값을 직접 입력하면 이 가정을 덮어씁니다.\n"
        "다른 최대·낮은 생명력 설정은 바뀌지 않습니다."
    ),
    (
        "You will automatically be considered to be on Low Mana if you have at least 50% mana reserved,\n"
        "but you can use this option to force it if necessary."
    ): (
        "마나가 50% 이상 점유되면 자동으로 낮은 마나 상태로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 강제로 해당 상태를 적용할 수 있습니다."
    ),
    (
        "You will automatically be considered to be on Low Energy Shield if you have at least 50% ES reserved,\n"
        "but you can use this option to force it if necessary."
    ): (
        "에너지 보호막이 50% 이상 점유되면 자동으로 낮은 에너지 보호막 상태로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 강제로 해당 상태를 적용할 수 있습니다."
    ),
    (
        "You will automatically be considered to have unbroken Ward if you have Olroth's Resolve active or\n"
        "an Iron Flask with enough Flask Charges gained on Ward Break."
    ): (
        "올로스의 결의가 활성화되어 있거나 철 플라스크가 수호 파괴 시 충분한 충전을 얻으면 자동으로 수호가 파괴되지 않은 상태로 간주합니다."
    ),
    (
        "Used in calculations for Silks of Veneration and The Mutable Star.\n"
        "Overflowed Energy Shield is allowed, up to 150%."
    ): (
        "숭배의 비단과 변화하는 별의 계산에 사용됩니다.\n"
        "에너지 보호막 넘침은 최대 150%까지 허용됩니다."
    ),
    "You are on Low Runic Ward if you have 35% of your maximum Runic Ward or less.": "현재 룬 수호가 최대 룬 수호의 35% 이하이면 낮은 룬 수호 상태로 간주합니다.",
    (
        "Controls how the base damage for applying Ailments is calculated:\n"
        "\tAverage: damage is based on the average application, including both crits and non-crits\n"
        "\tCrits Only: damage is based solely on Ailments inflicted with crits"
    ): (
        "상태 이상을 적용하는 기본 피해의 계산 방식을 결정합니다.\n"
        "\t평균: 치명타 여부에 관계없이 모든 상태 이상 적용의 평균 피해를 사용합니다.\n"
        "\t치명타만: 치명타로 유발한 상태 이상의 피해만 사용합니다."
    ),
    (
        "Controls how the cooldown for skills is calculated:\n"
        "\tBase: The cooldown is calculated with normal behavior.\n"
        "\tAverage: The cooldown is adjusted to reflect the average time between uses, factoring in effects such as a chance to not consume a cooldown."
    ): (
        "스킬의 재사용 대기시간 계산 방식을 결정합니다.\n"
        "\t기본값: 일반적인 방식으로 재사용 대기시간을 계산합니다.\n"
        "\t평균: 재사용 대기시간이 소모되지 않을 확률 등을 고려하여 평균 사용 간격을 반영합니다."
    ),
    (
        "Controls how modifiers which choose a random element will function.\n"
        "\tAverage: Modifiers will grant one third of their value to Fire, Cold, and Lightning simultaneously\n"
        "\tFire / Cold / Lightning: Modifiers will grant their full value as the specified element\n"
        "If a modifier chooses between just two elements, the full value can only be given as those two elements."
    ): (
        "원소가 무작위로 선택되는 속성의 적용 방식을 결정합니다.\n"
        "\t평균: 화염, 냉기, 번개에 각 속성값의 3분의 1씩 동시에 적용합니다.\n"
        "\t화염/냉기/번개: 선택한 원소 하나에 속성값 전부를 적용합니다.\n"
        "속성이 두 원소 중에서만 고르는 경우, 해당 두 원소에만 속성값 전부를 적용할 수 있습니다."
    ),
    (
        "Controls how life regeneration is calculated:\n"
        "\tMinimum: does not include burst regen\n"
        "\tAverage: includes burst regen, averaged based on uptime\n"
        "\tBurst: includes full burst regen"
    ): (
        "생명력 재생 계산 방식을 결정합니다.\n"
        "\t최소: 급속 재생을 제외합니다.\n"
        "\t평균: 급속 재생이 활성화되는 시간 비율을 반영합니다.\n"
        "\t급속 재생 최대치: 급속 재생을 전부 반영합니다."
    ),
    (
        "Controls how Life regeneration is calculated:\n"
        "\tMinimum: does not include burst regen\n"
        "\tAverage: includes burst regen, averaged based on uptime\n"
        "\tBurst: includes full burst regen"
    ): (
        "생명력 재생 계산 방식을 결정합니다.\n"
        "\t최소: 급속 재생을 제외합니다.\n"
        "\t평균: 급속 재생이 활성화되는 시간 비율을 반영합니다.\n"
        "\t급속 재생 최대치: 급속 재생을 전부 반영합니다."
    ),
    (
        "Controls how resource on hit/kill is calculated:\n"
        "\tMinimum: does not include chances\n"
        "\tAverage: includes chance gains, averaged based on uptime\n"
        "\tMaximum: treats all chances as certain"
    ): (
        "적중·처치 시 자원 획득의 계산 방식을 결정합니다.\n"
        "\t최소: 확률적으로 획득하는 자원을 제외합니다.\n"
        "\t평균: 확률적으로 획득하는 자원을 활성 시간 비율에 따라 평균으로 반영합니다.\n"
        "\t최대: 확률적으로 획득하는 자원을 항상 얻는다고 간주합니다."
    ),
    (
        "Sets the EHP calc to pretend its unlucky and reduce the effects of random events such as\n"
        "\tBlock/Spell Block Chance\n"
        "\tDodge/Spell Dodge Chance\n"
        "\tSpell Suppression Chance\n"
        "\tAvoidance Chance"
    ): (
        "유효 생명력을 불운한 상황으로 계산하여 다음과 같은 확률형 방어 효과를 줄입니다.\n"
        "\t공격·주문 피해 막기 확률\n"
        "\t공격·주문 피해 완벽회피 확률\n"
        "\t주문 피해 억제 확률\n"
        "\t회피 확률"
    ),
    "Sets the EHP calc to not apply gain on block, suppress or Defiance of Destiny effects": "유효 생명력 계산에서 막기와 억제 시 획득 효과 및 운명의 저항 효과를 제외합니다.",
    "Sets the EHP calc to not apply gain on block and suppress effects": "유효 생명력 계산에서 막기와 억제 시 획득 효과를 제외합니다.",
    (
        "Controls how Defending with Double Armour is calculated:\n"
        "\tMinimum: never Defend with Double Armour\n"
        "\tAverage: Damage Reduction from Defending with Double Armour is proportional to chance\n"
        "\tMaximum: always Defend with Double Armour\n"
        "This setting has no effect if you have 100% chance to Defend with Double Armour."
    ): (
        "방어도 두 배로 방어하는 경우의 계산 방식을 결정합니다.\n"
        "\t최소: 방어도를 두 배로 적용하지 않습니다.\n"
        "\t평균: 방어도를 두 배로 적용할 확률에 비례하여 피해 감소를 반영합니다.\n"
        "\t최대: 항상 방어도를 두 배로 적용합니다.\n"
        "방어도를 두 배로 적용할 확률이 100%면 이 설정은 계산에 영향을 주지 않습니다."
    ),
    (
        "Controls how exerted attacks from Warcries are calculated:\n"
        "Average: Averages out Warcry usage with cast time, attack speed and warcry cooldown.\n"
        "Max Hit: Shows maximum hit for lining up all warcries."
    ): (
        "함성으로 전력 공격을 계산하는 방식을 결정합니다.\n"
        "평균: 시전 시간, 공격 속도, 함성의 재사용 대기시간을 고려하여 평균을 계산합니다.\n"
        "최대 적중 피해: 모든 함성의 효과를 한 번에 적용했을 때의 최대 적중 피해를 표시합니다."
    ),
    (
        "Controls how ancestrally boosted attacks are calculated:\n"
        "Average: Averages out Boost usage with cast time, attack speed and cooldown.\n"
        "Max Hit: Shows maximum hit for lining up all sources of ancestral boost."
    ): (
        "선대의 힘으로 증폭된 공격을 계산하는 방식을 결정합니다.\n"
        "평균: 시전 시간, 공격 속도, 재사용 대기시간을 고려해 평균을 계산합니다.\n"
        "최대 적중 피해: 선대의 증폭 효과를 모두 한 번에 적용했을 때의 최대 적중 피해를 표시합니다."
    ),
    (
        "Controls how Empowered spells from Pacts are calculated:\n"
        "Average: Averages the effect based on Pact uptime.\n"
        "Max Hit: Applies the full effect to one Empowered spell."
    ): (
        "계약으로 강화된 주문을 계산하는 방식을 결정합니다.\n"
        "평균: 계약이 활성화되는 시간 비율을 고려해 평균 효과를 계산합니다.\n"
        "최대 적중 피해: 강화된 주문 한 번에 효과를 전부 적용합니다."
    ),
    "Ignore the effects of things which disable items, like Bringer of Rain": "비의 인도자처럼 다른 아이템을 비활성화하는 효과를 무시합니다.",
    "Ignore the limits on jewels": "주얼의 장착 한도를 무시합니다.",
    (
        "This overrides the default enemy level used to estimate your hit and evade chance.\n"
        "\n"
        "The default level for normal enemies and standard bosses is 83.\n"
        "Their default level is capped by your character level.\n"
        "\n"
        "The default level for pinnacle bosses is 84, and the default level for uber pinnacle bosses is 85.\n"
        "Their default level is not capped by your character level."
    ): (
        "명중 및 회피 확률 추정에 사용하는 기본 적 레벨을 덮어씁니다.\n"
        "\n"
        "일반 적과 일반 보스의 기본 레벨은 83입니다.\n"
        "이들의 기본 레벨은 캐릭터 레벨을 넘지 않습니다.\n"
        "\n"
        "최종 보스의 기본 레벨은 84, 우버 최종 보스의 기본 레벨은 85입니다.\n"
        "이들의 기본 레벨에는 캐릭터 레벨 제한이 적용되지 않습니다."
    ),
    (
        "This overrides the default enemy level used to estimate your hit, evade chance, and damage reduction.\n"
        "\n"
        "The maximum level for normal enemies and all bosses is 85.\n"
        "\n"
        "The default level of normal enemies and bosses scales with player level unless manually set.\n"
        "\n"
        "The default and minimum level for pinnacle bosses and uber pinnacle bosses is 82."
    ): (
        "명중과 회피 확률 및 피해 감소를 추정하는 데 사용하는 기본 적 레벨을 덮어씁니다.\n"
        "\n"
        "일반 적과 모든 보스의 최대 레벨은 85입니다.\n"
        "\n"
        "직접 설정하지 않으면 일반 적과 보스의 기본 레벨은 플레이어 레벨에 따라 달라집니다.\n"
        "\n"
        "최종 보스 및 우버 최종 보스의 기본·최소 레벨은 82입니다."
    ),
    (
        "The enemy will automatically be considered to be Unique if they are a Boss,\n"
        "but you can use this option to force it if necessary."
    ): (
        "적이 보스이면 자동으로 고유 등급으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "The enemy will automatically be considered to be Unique if they are a Boss.\n"
        "Used to set base Culling Strike Threshold."
    ): (
        "적이 보스이면 자동으로 고유 등급으로 간주합니다.\n"
        "마무리 타격의 기본 한계치를 설정하는 데 사용됩니다."
    ),
    (
        "Delirium scales enemy 'less Damage Taken' as well as enemy 'increased Damage dealt'\n"
        "At 100% effect:\n"
        "Enemies Deal 30% Increased Damage\n"
        "Enemies take 80% Less Damage"
    ): (
        "환영은 적이 받는 피해에 감폭을, 적이 주는 피해에 증가를 적용합니다.\n"
        "효과가 100%일 때:\n"
        "적이 주는 피해 30% 증가\n"
        "적이 받는 피해 80% 감폭"
    ),
    (
        "Enemy Maximum resistance is increased by the resistance configurations \n"
        "This locks it at the default value"
    ): (
        "저항 설정에 따라 적의 최대 저항이 증가합니다.\n"
        "이 옵션은 적의 최대 저항을 기본값으로 고정합니다."
    ),
    (
        "The percentage of the roll range the enemy hits for \n"
        " eg at 100% the enemy deals its maximum damage"
    ): (
        "적이 적중시킬 때 피해 범위의 어느 지점에 해당하는지 백분율로 지정합니다.\n"
        "예를 들어 100%에서는 적이 최대 피해를 줍니다."
    ),
    (
        "Controls which types of damage the EHP calculation uses:\n"
        "\tAverage: uses the Average of all typed damage types (except Damage Over Time and Untyped)\n"
        "\n"
        "If a specific damage type is selected, that will be the only type used."
    ): (
        "유효 생명력 계산에 사용할 피해 유형을 결정합니다.\n"
        "\t평균: 지속 피해와 유형 없는 피해를 제외한 피해 유형의 평균을 사용합니다.\n"
        "\n"
        "특정 유형을 선택하면 해당 피해 유형만 사용합니다."
    ),
    "This multiplies the damage of a given skill in pvp, for instance any with damage multiplier specific to pvp (from skill or support or item like sire of shards)": "PvP에서 해당 스킬의 피해에 배율을 적용합니다. 예를 들어 스킬, 보조 젬, 또는 산산조각의 지팡이처럼 PvP 전용 피해 배율을 부여하는 아이템에 적용할 수 있습니다.",
    (
        "This overrides the default damage amount used to estimate your damage reduction from armour.\n"
        "The default is 1.5 times the enemy's base damage, which is the same value\n"
        "used in-game to calculate the estimate shown on the character sheet."
    ): (
        "방어도로 감소시키는 피해량을 추정하는 데 사용하는 기본 피해량을 덮어씁니다.\n"
        "기본값은 적의 기본 피해의 1.5배입니다. 게임 내 캐릭터 창에 표시되는 추정치에도 같은 값이 사용됩니다."
    ),
    (
        "Bosses' damage is monster damage scaled to an average damage of their attacks\n"
        "This is divided by 4.40 to represent 4 damage types + some (40% as much) chaos\n"
        "Fill in the exact damage numbers if more precision is needed\n"
        "\n"
        "Bosses' armour and evasion multiplier are calculated using the average of the boss type\n"
        "\n"
        "Standard Boss adds the following modifiers:\n"
        "\t+40% to enemy Elemental Resistances\n"
        "\t+25% to enemy Chaos Resistance\n"
        "\t90% of monster Damage of each type\n"
        "\t400% of monster Damage total\n"
        "\n"
        "Guardian / Pinnacle Boss adds the following modifiers:\n"
        "\t+50% to enemy Elemental Resistances\n"
        "\t+30% to enemy Chaos Resistance\n"
        "\t150% of monster Armour\n"
        "\t124% of monster Evasion\n"
        "\t181% of monster Damage of each type\n"
        "\t800% of monster Damage total\n"
        "\t3% penetration\n"
        "\n"
        "Uber Pinnacle Boss adds the following modifiers:\n"
        "\t+50% to enemy Elemental Resistances\n"
        "\t+30% to enemy Chaos Resistance\n"
        "\t125% of monster Armour\n"
        "\t116% of monster Evasion\n"
        "\t70% less to enemy Damage taken\n"
        "\t235% of monster Damage of each type\n"
        "\t1000% of monster Damage total\n"
        "\t8% penetration"
    ): (
        "보스 피해는 몬스터 피해를 해당 보스의 평균 공격 피해에 맞춰 보정한 값입니다.\n"
        "이 값을 4.40으로 나눠 피해 유형 4가지와 각 유형의 40%에 해당하는 카오스 피해를 반영합니다.\n"
        "더 정밀한 계산이 필요하면 정확한 피해량을 입력하세요.\n"
        "\n"
        "보스의 방어도와 회피 배율은 해당 보스 유형의 평균을 사용합니다.\n"
        "\n"
        "일반 보스에 다음 속성이 추가됩니다:\n"
        "\t적의 원소 저항 +40%\n"
        "\t적의 카오스 저항 +25%\n"
        "\t유형별 피해는 몬스터 피해의 90%\n"
        "\t총 피해는 몬스터 피해의 400%\n"
        "\n"
        "수호자/최종 보스에 다음 속성이 추가됩니다:\n"
        "\t적의 원소 저항 +50%\n"
        "\t적의 카오스 저항 +30%\n"
        "\t몬스터 방어도의 150%\n"
        "\t몬스터 회피의 124%\n"
        "\t유형별 피해는 몬스터 피해의 181%\n"
        "\t총 피해는 몬스터 피해의 800%\n"
        "\t저항 관통 3%\n"
        "\n"
        "우버 최종 보스에 다음 속성이 추가됩니다:\n"
        "\t적의 원소 저항 +50%\n"
        "\t적의 카오스 저항 +30%\n"
        "\t몬스터 방어도의 125%\n"
        "\t몬스터 회피의 116%\n"
        "\t적이 받는 피해 70% 감폭\n"
        "\t유형별 피해는 몬스터 피해의 235%\n"
        "\t총 피해는 몬스터 피해의 1000%\n"
        "\t저항 관통 8%"
    ),
    (
        "Bosses' damage is monster damage scaled to an average damage of their attacks\n"
        "This is divided by 4.40 to represent 4 damage types + some (40% as much) chaos\n"
        "Fill in the exact damage numbers if more precision is needed\n"
        "\n"
        "Bosses' armour and evasion multiplier are calculated using the average of the boss type\n"
        "\n"
        "Standard Boss adds the following modifiers:\n"
        "\t+30% to enemy Elemental Resistances\n"
        "\t90% of monster Damage of each type\n"
        "\t400% of monster Damage total\n"
        "\n"
        "Guardian / Pinnacle Boss adds the following modifiers:\n"
        "\t+50% to enemy Elemental Resistances\n"
        "\t150% of monster Armour\n"
        "\t124% of monster Evasion\n"
        "\t181% of monster Damage of each type\n"
        "\t800% of monster Damage total\n"
        "\t3% penetration\n"
        "\n"
        "Uber Pinnacle Boss adds the following modifiers:\n"
        "\t+50% to enemy Elemental Resistances\n"
        "\t125% of monster Armour\n"
        "\t116% of monster Evasion\n"
        "\t70% less to enemy Damage taken\n"
        "\t235% of monster Damage of each type\n"
        "\t1000% of monster Damage total\n"
        "\t8% penetration"
    ): (
        "보스 피해는 몬스터 피해를 해당 보스의 평균 공격 피해에 맞춰 보정한 값입니다.\n"
        "이 값을 4.40으로 나눠 피해 유형 4가지와 각 유형의 40%에 해당하는 카오스 피해를 반영합니다.\n"
        "더 정밀한 계산이 필요하면 정확한 피해량을 입력하세요.\n"
        "\n"
        "보스의 방어도와 회피 배율은 해당 보스 유형의 평균을 사용합니다.\n"
        "\n"
        "일반 보스에 다음 속성이 추가됩니다:\n"
        "\t적의 원소 저항 +30%\n"
        "\t유형별 피해는 몬스터 피해의 90%\n"
        "\t총 피해는 몬스터 피해의 400%\n"
        "\n"
        "수호자/최종 보스에 다음 속성이 추가됩니다:\n"
        "\t적의 원소 저항 +50%\n"
        "\t몬스터 방어도의 150%\n"
        "\t몬스터 회피의 124%\n"
        "\t유형별 피해는 몬스터 피해의 181%\n"
        "\t총 피해는 몬스터 피해의 800%\n"
        "\t저항 관통 3%\n"
        "\n"
        "우버 최종 보스에 다음 속성이 추가됩니다:\n"
        "\t적의 원소 저항 +50%\n"
        "\t몬스터 방어도의 125%\n"
        "\t몬스터 회피의 116%\n"
        "\t적이 받는 피해 70% 감폭\n"
        "\t유형별 피해는 몬스터 피해의 235%\n"
        "\t총 피해는 몬스터 피해의 1000%\n"
        "\t저항 관통 8%"
    ),
    "'Hall of Grandmasters'": "‘대가의 전당’",
    ("Beira\n+10% to Cold Resistance"): ("썩은 무리의 베이라\n냉기 저항 +10%"),
    ("King In The Mists\n+30 to Spirit"): ("안개 속의 왕\n정신력 +30"),
    ("Candlemass\n+20 to maximum Life"): ("살아 있는 의식 캔들매스\n최대 생명력 +20"),
    ("Sisters of Garukhan Shrine\n+10% to Lightning Resistance"): (
        "가루칸의 자매 성소\n번개 저항 +10%"
    ),
    ("Ignagduk\n+30 to Spirit"): ("습지대 마녀 이그나그두크\n정신력 +30"),
    ("Blackjaw\n+10% to Fire Resistance"): ("잔류하는 검은턱\n화염 저항 +10%"),
    ("Silent Hall\n5% increased Maximum Mana"): ("침묵의 전당\n최대 마나 5% 증가"),
    ("Molten Shrine\n5% increased maximum Life"): ("용암 성소\n최대 생명력 5% 증가"),
    ("Lythara\n+40 to Spirit"): ("방황하는 창 라이타라\n정신력 +40"),
    (
        "Medallion\n"
        "One of the following:\n"
        "30% increased Charm Charges Gained\n"
        "\t+1 Charm Slot\n"
        "30% increased Charm Effect Duration\n"
        "\t+1 Charm Slot"
    ): (
        "메달리온\n"
        "다음 중 하나:\n"
        "호신부 충전량 30% 증가\n"
        "\t호신부 슬롯 +1개\n"
        "호신부 효과 지속시간 30% 증가\n"
        "\t호신부 슬롯 +1개"
    ),
    (
        "Venom Draught\n"
        "One of the following:\n"
        "25% increased Stun Threshold\n"
        "30% increased Elemental Ailment Threshold\n"
        "25% increased Mana Regeneration Rate"
    ): (
        "독액 영약\n"
        "다음 중 하나:\n"
        "기절 한계치 25% 증가\n"
        "원소 상태 이상 한계치 30% 증가\n"
        "마나 재생 속도 25% 증가"
    ),
    (
        "Tribal Medicine\n"
        "One of the following:\n"
        "30% increased Global Armour, Evasion and Energy Shield\n"
        "+15% of Armour also applies to Elemental Damage\n"
        "\tGain Deflection Rating equal to 12% of Evasion Rating\n"
        "\t12% faster start of Energy Shield Recharge"
    ): (
        "부족의 약\n"
        "다음 중 하나:\n"
        "일반 방어도, 회피, 에너지 보호막 30% 증가\n"
        "방어도의 15%가 원소 피해에도 적용\n"
        "\t회피의 12%와 동일한 튕겨내기 평점 획득\n"
        "\t에너지 보호막 재충전 시작 속도 12% 가속"
    ),
    (
        "Tawhoa's Test\n"
        "One of the following:\n"
        "+5 to Dexterity\n"
        "+5% to Lightning Resistance"
    ): ("타호아의 시험\n다음 중 하나:\n민첩 +5\n번개 저항 +5%"),
    (
        "Tasalio's Test\n"
        "One of the following:\n"
        "+5 to Intelligence\n"
        "+5% to Cold Resistance"
    ): ("타살리오의 시험\n다음 중 하나:\n지능 +5\n냉기 저항 +5%"),
    ("Ngamahu's Test\nOne of the following:\n+5 to Strength\n+5% to Fire Resistance"): (
        "나마후의 시험\n다음 중 하나:\n힘 +5\n화염 저항 +5%"
    ),
    (
        "Goddess of Justice\n"
        "One of the following:\n"
        "30% increased Life Recovery from Flasks\n"
        "30% increased Mana Recovery from Flasks"
    ): (
        "정의의 여신\n"
        "다음 중 하나:\n"
        "플라스크로 얻는 생명력 회복량 30% 증가\n"
        "플라스크로 얻는 마나 회복량 30% 증가"
    ),
    (
        "Seven Pillars\n"
        "One of the following:\n"
        "+5% to all Elemental Resistances\n"
        "3% increased Movement Speed\n"
        "15% increased Global Armour, Evasion and Energy Shield\n"
        "20% increased Presence Area Of Effect\n"
        "12% increased Cooldown Recovery Rate\n"
        "+5 to all Attributes\n"
        "5% increased Experience Gain\n"
        "\t-5% to all Elemental Resistances\n"
        "\t3% reduced Movement Speed\n"
        "\t15% reduced Global Armour, Evasion and Energy Shield\n"
        "\t20% reduced Presence Area Of Effect\n"
        "\t12% reduced Cooldown Recovery Rate\n"
        "\t5% reduced Attributes"
    ): (
        "일곱 기둥\n"
        "다음 중 하나:\n"
        "모든 원소 저항 +5%\n"
        "이동 속도 3% 증가\n"
        "일반 방어도, 회피, 에너지 보호막 15% 증가\n"
        "접근 효과 범위 20% 증가\n"
        "재사용 대기시간 회복 속도 12% 증가\n"
        "모든 능력치 +5\n"
        "경험치 획득량 5% 증가\n"
        "\t모든 원소 저항 -5%\n"
        "\t이동 속도 3% 감소\n"
        "\t일반 방어도, 회피, 에너지 보호막 15% 감소\n"
        "\t접근 효과 범위 20% 감소\n"
        "\t재사용 대기시간 회복 속도 12% 감소\n"
        "\t능력치 5% 감소"
    ),
    (
        "This option allows you to override the default calculation for the number of Empty Red Sockets.\n"
        "The default calculation assumes enabled gems in skill socket groups fill the item in socket order disregarding gem colour.\n"
        "Leave blank for default calculation."
    ): (
        "빈 빨간색 홈 수의 기본 계산을 덮어쓸 수 있습니다.\n"
        "기본 계산에서는 스킬 홈 그룹의 활성화된 젬이 젬 색과 관계없이 아이템의 홈을 순서대로 채운다고 가정합니다.\n"
        "기본 계산을 사용하려면 비워 두세요."
    ),
    (
        "This option allows you to override the default calculation for the number of Empty Green Sockets.\n"
        "The default calculation assumes enabled gems in skill socket groups fill the item in socket order disregarding gem colour.\n"
        "Leave blank for default calculation."
    ): (
        "빈 초록색 홈 수의 기본 계산을 덮어쓸 수 있습니다.\n"
        "기본 계산에서는 스킬 홈 그룹의 활성화된 젬이 젬 색과 관계없이 아이템의 홈을 순서대로 채운다고 가정합니다.\n"
        "기본 계산을 사용하려면 비워 두세요."
    ),
    (
        "This option allows you to override the default calculation for the number of Empty Blue Sockets.\n"
        "The default calculation assumes enabled gems in skill socket groups fill the item in socket order disregarding gem colour.\n"
        "Leave blank for default calculation."
    ): (
        "빈 파란색 홈 수의 기본 계산을 덮어쓸 수 있습니다.\n"
        "기본 계산에서는 스킬 홈 그룹의 활성화된 젬이 젬 색과 관계없이 아이템의 홈을 순서대로 채운다고 가정합니다.\n"
        "기본 계산을 사용하려면 비워 두세요."
    ),
    (
        "This option allows you to override the default calculation for the number of Empty White Sockets.\n"
        "The default calculation assumes enabled gems in skill socket groups fill the item in socket order disregarding gem colour.\n"
        "Leave blank for default calculation."
    ): (
        "빈 하얀색 홈 수의 기본 계산을 덮어쓸 수 있습니다.\n"
        "기본 계산에서는 스킬 홈 그룹의 활성화된 젬이 젬 색과 관계없이 아이템의 홈을 순서대로 채운다고 가정합니다.\n"
        "기본 계산을 사용하려면 비워 두세요."
    ),
    "Sets the level of Assassin's Mark to apply to the player.": "플레이어에게 적용할 암살자의 징표의 레벨을 설정합니다.",
    "Sets the level of Conductivity to apply to the player.": "플레이어에게 적용할 전도성의 레벨을 설정합니다.",
    "Sets the level of Despair to apply to the player.": "플레이어에게 적용할 절망의 레벨을 설정합니다.",
    (
        "Sets the level of Elemental Weakness to apply to the player.\n"
        "In mid tier maps, 'of Elemental Weakness' applies level 10.\n"
        "In high tier maps, 'of Elemental Weakness' applies level 15."
    ): (
        "플레이어에게 적용할 원소 약화의 레벨을 설정합니다.\n"
        "중간 등급 지도에서 ‘원소 약화’ 속성은 10레벨을 적용합니다.\n"
        "높은 등급 지도에서는 15레벨을 적용합니다."
    ),
    (
        "Sets the level of Enfeeble to apply to the player.\n"
        "In mid tier maps, 'of Enfeeblement' applies level 10.\n"
        "In high tier maps, 'of Enfeeblement' applies level 15."
    ): (
        "플레이어에게 적용할 쇠약의 레벨을 설정합니다.\n"
        "중간 등급 지도에서 ‘쇠약’ 속성은 10레벨을 적용합니다.\n"
        "높은 등급 지도에서는 15레벨을 적용합니다."
    ),
    "Sets the level of Flammability to apply to the player.": "플레이어에게 적용할 인화성의 레벨을 설정합니다.",
    "Sets the level of Frostbite to apply to the player.": "플레이어에게 적용할 동상의 레벨을 설정합니다.",
    "Sets the level of Poacher's Mark to apply to the player.": "플레이어에게 적용할 밀렵꾼의 징표의 레벨을 설정합니다.",
    "Sets the level of Projectile Weakness to apply to the player.": "플레이어에게 적용할 투사체 약화의 레벨을 설정합니다.",
    "Sets the level of Punishment to apply to the player.": "플레이어에게 적용할 응징의 레벨을 설정합니다.",
    (
        "Sets the level of Temporal Chains to apply to the player.\n"
        "In mid tier maps, 'of Temporal Chains' applies level 10.\n"
        "In high tier maps, 'of Temporal Chains' applies level 15."
    ): (
        "플레이어에게 적용할 시간의 사슬의 레벨을 설정합니다.\n"
        "중간 등급 지도에서 ‘시간의 사슬’ 속성은 10레벨을 적용합니다.\n"
        "높은 등급 지도에서는 15레벨을 적용합니다."
    ),
    (
        "Sets the level of Vulnerability to apply to the player.\n"
        "In mid tier maps, 'of Vulnerability' applies level 10.\n"
        "In high tier maps, 'of Vulnerability' applies level 15."
    ): (
        "플레이어에게 적용할 취약성의 레벨을 설정합니다.\n"
        "중간 등급 지도에서 ‘취약성’ 속성은 10레벨을 적용합니다.\n"
        "높은 등급 지도에서는 15레벨을 적용합니다."
    ),
    "Sets the level of Warlord's Mark to apply to the player.": "플레이어에게 적용할 전쟁군주의 징표의 레벨을 설정합니다.",
    "10 units equals 1 metre": "거리 10 단위는 1m입니다.",
    (
        "10 units equals 1 metre\n"
        "Player and Minion Attacks incur an Accuracy penalty based on distance from the origin of the damage to the target,\n"
        "with no penalty for targets within 2 metres and up to 90% less Accuracy for targets further than 12 metres away-"
    ): (
        "거리 10 단위는 1m입니다.\n"
        "플레이어와 소환수의 공격은 피해가 발생한 지점에서 대상까지의 거리에 따라 명중률 페널티를 받습니다.\n"
        "2m 이내의 대상에게는 페널티가 없으며, 12m보다 멀리 있는 대상에게는 명중률이 최대 90% 감폭됩니다."
    ),
    "Number of seconds the enemy has been in your presence.": "적이 자신의 접근 범위 안에 머문 시간(초)입니다.",
    (
        "The enemy will automatically be considered to be Cursed if you have at least one curse enabled,\n"
        "but you can use this option to force it if necessary."
    ): (
        "저주가 하나 이상 활성화되어 있으면 적이 자동으로 저주받은 상태로 간주됩니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "Allows you to manually set the Stack Potential value for a skill.\n"
        "Stack Potential equates to the number of times you are able to inflict a Bleed on an enemy before the duration of your first Bleed expires"
    ): (
        "스킬의 중첩 잠재력을 직접 설정합니다.\n"
        "중첩 잠재력은 처음 유발한 출혈이 만료되기 전에 같은 적에게 출혈을 유발할 수 있는 횟수입니다."
    ),
    "This is for Blood Sap Tincture, but will limit you to only applying a single Bleed on the enemy": "핏물 팅크를 계산하는 옵션이며, 적에게 출혈을 한 번만 적용하도록 제한합니다.",
    "Rupture applies more bleed damage and faster bleeds for 3 seconds, up to 4 stacks": "파열은 3초 동안 출혈 피해를 증폭하고 출혈을 가속합니다. 최대 4개까지 중첩됩니다.",
    "Rupture applies more bleed damage and faster bleeds for 3 seconds, up to 3 stacks": "파열은 3초 동안 출혈 피해를 증폭하고 출혈을 가속합니다. 최대 3개까지 중첩됩니다.",
    (
        "This is for low tolerance, but will limit you to only applying poison a single time\n"
        "(Note that you can still apply multiple stacks via 'inflict additional poison' mods)"
    ): (
        "낮은 인내력을 계산하는 옵션이며, 중독을 한 번만 적용하도록 제한합니다.\n"
        "‘추가 중독 유발’ 속성으로 한 번에 여러 중첩을 적용할 수 있습니다."
    ),
    "Withered applies 6% increased Chaos Damage Taken to the enemy, up to 15 stacks.": "위축 중첩 하나당 적이 받는 카오스 피해가 6% 증가합니다. 최대 15개까지 중첩됩니다.",
    "Withered applies 5% increased Chaos Damage Taken to the enemy, up to 10 stacks.": "위축 중첩 하나당 적이 받는 카오스 피해가 5% 증가합니다. 최대 10개까지 중첩됩니다.",
    (
        "Each stack of Corrosion applies -5000 to total Armour and -1000 to total Evasion Rating to the enemy.\n"
        "Corrosion lasts 4 seconds and refreshes the duration of existing Corrosion stacks\n"
        "Corrosion has no stack limit"
    ): (
        "부식 중첩 하나당 적의 총 방어도 -5000, 총 회피 -1000을 적용합니다.\n"
        "부식은 4초 동안 지속되며 새 부식이 적용되면 기존 중첩의 지속시간이 갱신됩니다.\n"
        "부식의 중첩 한도는 없습니다."
    ),
    (
        "While ensnared, enemies take increased Projectile Damage from Attack Hits\n"
        "Ensnared enemies always count as moving, and have less movement speed while trying to break the snare."
    ): (
        "올가미에 걸린 적은 공격 적중에서 받는 투사체 피해가 증가합니다.\n"
        "올가미에 걸린 적은 항상 이동 중으로 간주하며, 올가미를 끊으려 할 때 이동 속도가 감폭됩니다."
    ),
    "Excommunicated Enemies cannot deal Chaos Damage.": "파문당한 적은 카오스 피해를 줄 수 없습니다.",
    (
        "In addition to allowing 'against Blinded Enemies' modifiers to apply,\n"
        " Blind applies the following effects.\n"
        " -20% Accuracy \n"
        " -20% Evasion"
    ): (
        "‘실명 상태인 적’에 적용되는 속성이 활성화됩니다.\n"
        "실명은 다음 효과를 적용합니다.\n"
        "명중률 -20%\n"
        "회피 -20%"
    ),
    (
        "In addition to allowing 'against Blinded Enemies' modifiers to apply,\n"
        " Blind applies the following effects.\n"
        " -20% Less Accuracy \n"
        " -20% Less Evasion"
    ): (
        "‘실명 상태인 적’에 적용되는 속성이 활성화됩니다.\n"
        "실명은 다음 효과를 적용합니다.\n"
        "명중률 20% 감폭\n"
        "회피 20% 감폭"
    ),
    "If you have a guaranteed source of Blind, the strongest one will apply.": "실명을 확정적으로 적용하는 수단이 있으면 그중 가장 강한 효과가 적용됩니다.",
    "Debilitated enemies deal 10% less damage.": "약화된 적이 주는 피해가 10% 감폭됩니다.",
    "Enemies are Pacified after 60% of Pacify's duration has expired": "평정 지속시간의 60%가 지나면 적이 평정 상태가 됩니다.",
    "This also implies that the enemy is Burning.": "적이 화상 상태인 것으로도 간주합니다.",
    (
        "Allows you to manually set the Stack Potential value for a skill.\n"
        "Stack Potential equates to the number of times you are able to inflict an Ignite on an enemy before the duration of your first Ignite expires"
    ): (
        "스킬의 중첩 잠재력을 직접 설정합니다.\n"
        "중첩 잠재력은 처음 유발한 점화가 만료되기 전에 같은 적에게 점화를 유발할 수 있는 횟수입니다."
    ),
    (
        "Scorched enemies have lowered elemental resistances, up to -30%.\n"
        "This option will also allow you to input the effect of Scorched."
    ): (
        "그을린 적의 원소 저항이 최대 30% 감소합니다.\n"
        "이 옵션을 사용하면 그을림 효과를 직접 입력할 수 있습니다."
    ),
    "This effect will only be applied while you can inflict Scorched.": "그을림을 유발할 수 있을 때만 이 효과가 적용됩니다.",
    "Amount of stacks of Scorch applied to the enemy.": "적에게 적용한 그을림 중첩 수입니다.",
    "This also implies that the enemy is Scorched.": "적이 그을림 상태인 것으로도 간주합니다.",
    "Amount of stacks of Hoarfrost applied to the enemy.": "적에게 적용한 흰서리 중첩 수입니다.",
    (
        "Amount of stacks of Barnacle applied to the enemy.\n"
        "\n"
        "(Enemies affected by Barnacles Convert 5% of Physical Damage to Cold and have 5% increased duration of Chill and Freeze on them.\n"
        "Each instance of Barnacles lasts 30 seconds and can be inflicted up to 10 times)"
    ): (
        "적에게 적용한 따개비 중첩 수입니다.\n"
        "\n"
        "따개비에 걸린 적은 물리 피해의 5%를 냉기 피해로 전환하고, 해당 적에게 적용된 냉각과 동결의 지속시간이 5% 증가합니다.\n"
        "따개비 하나는 30초 동안 지속되며 최대 10회까지 적용할 수 있습니다."
    ),
    (
        "Hits against Brittle enemies have up to +6% Critical Strike Chance.\n"
        "This option will also allow you to input the effect of Brittle."
    ): (
        "허약 상태인 적에 대한 적중의 치명타 확률에 최대 +6%가 적용됩니다.\n"
        "이 옵션을 사용하면 허약 효과를 직접 입력할 수 있습니다."
    ),
    "This effect will only be applied while you can inflict Brittle.": "허약을 유발할 수 있을 때만 이 효과가 적용됩니다.",
    "This also implies that the enemy is Brittle.": "적이 허약 상태인 것으로도 간주합니다.",
    (
        "In addition to allowing any 'against Shocked Enemies' modifiers to apply,\n"
        "this will allow you to input the effect of the Shock applied to the enemy."
    ): (
        "‘감전된 적’에 적용되는 속성이 활성화됩니다.\n"
        "이 옵션을 사용하면 적에게 적용된 감전 효과를 직접 입력할 수 있습니다."
    ),
    (
        "If you have a guaranteed source of Shock,\n"
        "the strongest one will apply instead unless this option would apply a stronger Shock."
    ): (
        "감전을 확정적으로 적용하는 수단이 있으면 그중 가장 강한 효과가 적용됩니다. 이 옵션에서 더 강한 효과를 입력하면 입력값을 사용합니다."
    ),
    "Amount of stacks of Shock applied to the enemy.": "적에게 적용한 감전 중첩 수입니다.",
    "This also implies that the enemy is Shocked.": "적이 감전 상태인 것으로도 간주합니다.",
    "Sapped enemies deal less damage, up to 20%.": "활력 감소 상태인 적이 주는 피해가 최대 20% 감폭됩니다.",
    (
        "If you have a guaranteed source of Sap,\n"
        "the strongest one will apply instead unless this option would apply a stronger Sap."
    ): (
        "활력 감소를 확정적으로 적용하는 수단이 있으면 그중 가장 강한 효과가 적용됩니다. 이 옵션에서 더 강한 효과를 입력하면 입력값을 사용합니다."
    ),
    "This also implies that the enemy is Sapped.": "적에게 활력 감소가 적용된 것으로도 간주합니다.",
    "This applies -10% Fire Resistance to the enemy.": "적의 화염 저항에 -10%를 적용합니다.",
    "This applies -10% Cold Resistance to the enemy.": "적의 냉기 저항에 -10%를 적용합니다.",
    "This applies -10% Lightning Resistance to the enemy.": "적의 번개 저항에 -10%를 적용합니다.",
    "This applies -20% Fire Resistance to the enemy.": "적의 화염 저항에 -20%를 적용합니다.",
    "This applies -20% Cold Resistance to the enemy.": "적의 냉기 저항에 -20%를 적용합니다.",
    "This applies -20% Lightning Resistance to the enemy.": "적의 번개 저항에 -20%를 적용합니다.",
    "Intimidated enemies take 10% increased Attack Damage.": "위협받은 적이 받는 공격 피해가 10% 증가합니다.",
    "Crushed enemies have 15% reduced Physical Damage Reduction.": "분쇄된 적의 물리 피해 감소가 15% 감소합니다.",
    "Amount of Hallowing Flame stacks applied to the enemy.": "적에게 적용한 거룩한 불길 중첩 수입니다.",
    "Amount of Hallowing Flame stacks removed from enemies by allies recently.": "최근 동료가 적에게서 제거한 거룩한 불길 중첩 수입니다.",
    "The magnitude of Hallowing Flame stacks applied to the enemy": "적에게 적용한 거룩한 불길 중첩의 강도입니다.",
    "Unnerved enemies take 10% increased Spell Damage.": "낙담한 적이 받는 주문 피해가 10% 증가합니다.",
    (
        "Covered in Ash applies the following to the enemy:\n"
        "\t20% increased Fire Damage taken\n"
        "\t20% less Movement Speed"
    ): (
        "재로 뒤덮인 적에게 다음 효과를 적용합니다.\n"
        "\t받는 화염 피해 20% 증가\n"
        "\t이동 속도 20% 감폭"
    ),
    (
        "Covered in Frost applies the following to the enemy:\n"
        "\t20% increased Cold Damage taken\n"
        "\t50% less Critical Strike Chance"
    ): (
        "서리로 뒤덮인 적에게 다음 효과를 적용합니다.\n"
        "\t받는 냉기 피해 20% 증가\n"
        "\t치명타 확률 50% 감폭"
    ),
    (
        "Enemies on Profane Ground receive the following modifiers:\n"
        "\t10% increased Effect of Curses\n"
        "\t100% increased chance to be Critically Hit"
    ): (
        "모독 지대 위의 적에게 다음 속성이 적용됩니다.\n"
        "\t적에게 적용되는 저주 효과 10% 증가\n"
        "\t적이 치명타에 피격될 확률 100% 증가"
    ),
    "Enemies on your Fungal Ground have -10% to all Resistances": "자신의 진균 지대 위에 있는 적의 모든 저항에 -10%가 적용됩니다.",
    "Enemies on your Fungal Ground have -10% to all Resistances.": "자신의 진균 지대 위에 있는 적의 모든 저항에 -10%가 적용됩니다.",
    (
        "Enemies on your Brine Ground have \n"
        "30% increased effect of Lightning and Cold Ailments on them and \n"
        "have 25% reduced Armour and Evasion Rating."
    ): (
        "자신의 염수 지대 위에 있는 적에게 적용되는 번개 및 냉기 상태 이상 효과가 30% 증가하고, 적의 방어도 및 회피가 25% 감소합니다."
    ),
    "This option prevents EE from being reset by the hit damage of your main skill.": "주력 스킬의 적중 피해가 원소 균형을 초기화하지 않도록 합니다.",
    "This option sets whether an enemy is between you and your linked target.": "적이 자신과 연결 대상 사이에 있는지 설정합니다.",
    "This option sets whether or not the enemy has hit you with Fire Damage in the last 4 seconds.": "지난 4초 동안 적의 화염 피해에 피격되었는지 설정합니다.",
    "This option sets whether or not the enemy has hit you with Cold Damage in the last 4 seconds.": "지난 4초 동안 적의 냉기 피해에 피격되었는지 설정합니다.",
    "This option sets whether or not the enemy has hit you with Lightning Damage in the last 4 seconds.": "지난 4초 동안 적의 번개 피해에 피격되었는지 설정합니다.",
    (
        "Mania Stacks apply:\n"
        "\t4% inc Damage Taken per stack\n"
        "\t2% reduced Action Speed per stack\n"
        "\t10% reduced Life and Energy Shield Recovery Rate per stack"
    ): (
        "광기 중첩 하나당 다음 효과가 적용됩니다.\n"
        "\t받는 피해 4% 증가\n"
        "\t행동 속도 2% 감소\n"
        "\t생명력 및 에너지 보호막 회복 속도 10% 감소"
    ),
    (
        "Override number of bolts reloaded in the past 6 seconds.\n"
        "Used to calculate damage bonus from Fresh Clip I support.\n"
        "Assumes calculated average if no value is specified."
    ): (
        "지난 6초 동안 재장전한 볼트 수를 직접 지정합니다.\n"
        "새 탄창 I 보조의 피해 보너스를 계산하는 데 사용합니다.\n"
        "값을 지정하지 않으면 계산된 평균을 사용합니다."
    ),
    (
        "Override number of bolts reloaded in the past 8 seconds.\n"
        "Used to calculate damage bonus from Fresh Clip II support.\n"
        "Assumes calculated average if no value is specified."
    ): (
        "지난 8초 동안 재장전한 볼트 수를 직접 지정합니다.\n"
        "새 탄창 II 보조의 피해 보너스를 계산하는 데 사용합니다.\n"
        "값을 지정하지 않으면 계산된 평균을 사용합니다."
    ),
    "Number of different Ammunition types used in tha past 10s": "지난 10초 동안 발사한 탄약의 종류 수입니다.",
    "Number of different Grenade types used in tha past 10s": "지난 10초 동안 발사한 수류탄의 종류 수입니다.",
    "The number of seconds grenades have been stationary, which is used to determine the damage bonus from Adhesive Grenades.": "유탄이 정지 상태를 유지한 시간에 따라 접착 유탄의 피해 보너스를 계산합니다.",
    "Enemy has exited your Presence recently": "최근 적이 자신의 접근 범위를 벗어났습니다.",
    "Enemy has entered your Presence recently": "최근 적이 자신의 접근 범위에 들어왔습니다.",
    "Bleeding deals an extra 100% damage while the target is moving, or if the Bleeding is Aggravated": "대상이 이동 중이거나 출혈이 가중되었으면 출혈이 100%의 추가 피해를 줍니다.",
    (
        "Some Skills, Items, Support Gems and other effects can Break Armour, which lowers a target's Armour by a specified amount.\n"
        "If this brings the target's Armour value to 0, their Armour is Fully Broken for 12 seconds."
    ): (
        "일부 스킬, 아이템, 보조 젬 및 그 외 효과는 방어구를 파괴해 대상의 방어도를 정해진 양만큼 낮춥니다.\n"
        "대상의 방어도가 0이 되면 12초 동안 방어구가 완전히 파괴됩니다."
    ),
    (
        "Use this field to set a custom Armour Break value.\n"
        "If left empty or set to 0, Fully Broken Armour will be assumed.\n"
        "Armour cannot be broken below 0 unless stated otherwise.\n"
        "If so, Armour can be broken up to the inverse of its original value."
    ): (
        "방어구 파괴량을 직접 설정합니다.\n"
        "비워 두거나 0으로 설정하면 방어구가 완전히 파괴된 것으로 간주합니다.\n"
        "별도의 설명이 없으면 방어도는 0 미만으로 파괴되지 않습니다.\n"
        "0 미만으로 파괴할 수 있는 경우, 원래 방어도의 음수값까지 낮출 수 있습니다."
    ),
    "Dazed enemies take 50% more stun buildup for 8 seconds.": "혼미 상태인 적에게 8초 동안 기절 축적이 50% 증폭됩니다.",
    "This also implies that the enemy is stunned.": "적이 기절 상태인 것으로도 간주합니다.",
    "Incision applies 10% chance to Bleed the enemy, up to 10 stacks.": "절개 중첩 하나당 적에게 출혈을 유발할 확률이 10% 부여됩니다. 최대 10개까지 중첩됩니다.",
    (
        "Each Faerie Fire Debuff causes Hits against the affected target to Gain 2% of damage as Extra Damage of a random Element.\n"
        "The Debuff lasts 8 seconds, and up to 10 can be applied to each target."
    ): (
        "요정 화염 디버프 하나당 대상에 대한 적중이 피해의 2%를 무작위 원소의 추가 피해로 획득합니다.\n"
        "디버프는 8초 동안 지속되며 대상 하나당 최대 10개까지 적용할 수 있습니다."
    ),
    (
        "In addition to allowing 'against Maimed Enemies' modifiers to apply,\n"
        " Maim applies the following effects.\n"
        " -30% Reduced Movement Speed \n"
        " -15% Reduced Evasion"
    ): (
        "‘힘줄 절단 상태인 적’에 적용되는 속성이 활성화됩니다.\n"
        "힘줄 절단은 다음 효과를 적용합니다.\n"
        "이동 속도 30% 감소\n"
        "회피 15% 감소"
    ),
    (
        "Pinned enemies cannot move and cannot evade 4 seconds.\n"
        " They are also Light Stunned when they become pinned."
    ): (
        "고정된 적은 4초 동안 이동하거나 회피할 수 없습니다.\n"
        "고정이 처음 적용될 때 약한 기절도 적용됩니다."
    ),
    "A target is immobilised if it cannot move, for example due to being Frozen, Pinned, Heavy Stunned, or Electrocuted.": "동결, 고정, 강력 기절, 전기 처형 등으로 움직일 수 없는 대상은 이동 불가 상태입니다.",
    "Amount of stacks of Chill applied to the enemy.": "적에게 적용한 냉각 중첩 수입니다.",
    "This also implies that the enemy is Chilled.": "적이 냉각 상태인 것으로도 간주합니다.",
    "A target is Isolated if none of its allies are within 6m of it.": "대상의 6m 이내에 동료가 없으면 해당 대상은 고립 상태입니다.",
    "Intimidate is a Debuff that inflicts 10% increased damage taken and 10% reduced damage dealt.": "위협 디버프는 적이 받는 피해를 10% 증가시키고, 주는 피해를 10% 감소시킵니다.",
    (
        "Hits against Critically Weak enemies have up to +10% Critical Strike Chance.\n"
        "This option will also allow you to input the effect of Critical Weakness."
    ): (
        "치명타 약화 상태인 적에 대한 적중의 치명타 확률에 최대 +10%가 적용됩니다.\n"
        "이 옵션을 사용하면 치명타 약화 효과를 직접 입력할 수 있습니다."
    ),
    "Each stack of critical weakness applies +0.5% to critical strike chance against the affected target": "치명타 약화 중첩 하나당 해당 대상에 대한 치명타 확률에 +0.5%가 적용됩니다.",
    "Base maximum Gale Force is 10.": "강풍의 힘의 기본 최대치는 10입니다.",
    (
        "Controls how the hit/ailment effect of Ruthless Support is calculated:\n"
        "\tAverage: damage is based on the average application\n"
        "\tMax Effect: damage is based on maximum effect"
    ): (
        "무자비 보조의 적중 및 상태 이상 효과 계산 방식을 결정합니다.\n"
        "\t평균: 평균 적용 효과로 피해를 계산합니다.\n"
        "\t최대 효과: 최대 효과로 피해를 계산합니다."
    ),
    (
        "Controls how the chance on hit to ignore enemy physical damage reduction is calculated:\n"
        "\tMinimum: never ignores unless chance is at least 100%\n"
        "\tAverage: damage is based on the average application\n"
        "\tMax Effect: always ignores if you have any chance"
    ): (
        "적중 시 적의 물리 피해 감소를 무시할 확률의 계산 방식을 결정합니다.\n"
        "\t최소: 무시할 확률이 100% 이상일 때만 무시합니다.\n"
        "\t평균: 평균 적용 효과로 피해를 계산합니다.\n"
        "\t최대 효과: 무시할 확률이 조금이라도 있으면 항상 무시합니다."
    ),
    (
        "Each stack of Spirit Infusion grants:\n"
        "15% faster start of Energy Shield Recharge, \n"
        "Channelling Spells deal 5% more Damage and \n"
        "Channelling Spells have 10% more Cost\n"
        "Maximum 10 stacks"
    ): (
        "정신력 주입 중첩 하나당 다음 효과가 적용됩니다.\n"
        "에너지 보호막 재충전 시작 속도 15% 가속\n"
        "집중 유지 주문의 피해 5% 증폭\n"
        "집중 유지 주문의 비용 10% 증폭\n"
        "최대 10개까지 중첩"
    ),
    (
        "Rampage grants the following, up to 1000 stacks:\n"
        "\t1% increased Movement Speed per 20 Rampage\n"
        "\t2% increased Damage per 20 Rampage\n"
        "You lose Rampage if you do not get a Kill within 5 seconds."
    ): (
        "광란은 최대 1000개까지 중첩되며, 20개당 이동 속도 1% 증가와 피해 2% 증가를 부여합니다.\n"
        "5초 동안 적을 처치하지 않으면 광란을 잃습니다."
    ),
    (
        "Soul Eater grants the following, up to a base of 45 stacks:\n"
        "\t5% increased Attack Speed\n"
        "\t5% increased Cast Speed\n"
        "\t1% increased character size per stack."
    ): (
        "영혼 포식자는 기본 최대 45개까지 중첩되며, 중첩 하나당 다음 효과를 부여합니다.\n"
        "\t공격 속도 5% 증가\n"
        "\t시전 속도 5% 증가\n"
        "\t캐릭터 크기 1% 증가"
    ),
    (
        "In addition to allowing any 'while you have Onslaught' modifiers to apply,\n"
        "this will enable the Onslaught buff itself. (Grants 20% increased Attack, Cast, and Movement Speed)"
    ): (
        "‘맹공 상태일 때’ 적용되는 속성과 맹공 버프를 활성화합니다.\n"
        "맹공은 공격, 시전, 이동 속도를 20% 증가시킵니다."
    ),
    (
        "In addition to allowing any 'while you have Arcane Surge' modifiers to apply,\n"
        "this will enable the Arcane Surge buff itself. (Grants 20% increased cast speed and 30% increased Mana Regeneration rate)"
    ): (
        "‘비전 쇄도 상태일 때’ 적용되는 속성과 비전 쇄도 버프를 활성화합니다.\n"
        "비전 쇄도는 시전 속도를 20%, 마나 재생 속도를 30% 증가시킵니다."
    ),
    (
        "In addition to allowing any 'while you have Arcane Surge' modifiers to apply,\n"
        "this will enable the Arcane Surge buff itself. (Grants 15% increased Cast Speed and 20% more Mana Regeneration rate)"
    ): (
        "‘비전 쇄도 상태일 때’ 적용되는 속성과 비전 쇄도 버프를 활성화합니다.\n"
        "비전 쇄도는 시전 속도를 15% 증가시키고 마나 재생 속도를 20% 증폭합니다."
    ),
    (
        "In addition to allowing any 'while your minions have Onslaught' modifiers to apply,\n"
        "this will enable the Onslaught buff itself. (Grants 20% increased Attack, Cast, and Movement Speed)"
    ): (
        "‘소환수가 맹공 상태일 때’ 적용되는 속성과 소환수의 맹공 버프를 활성화합니다.\n"
        "맹공은 공격, 시전, 이동 속도를 20% 증가시킵니다."
    ),
    (
        "This will enable the Unholy Might buff.\n"
        "(Grants 100% of Physical Damage converted to Chaos Damage)\n"
        "(25% chance to apply Wither on Hit)"
    ): (
        "부정한 힘 버프를 활성화합니다.\n"
        "물리 피해의 100%를 카오스 피해로 전환하고, 적중 시 25%의 확률로 위축을 유발합니다."
    ),
    (
        "This will enable the Unholy Might buff on your minions.\n"
        "(Grants 100% of Physical Damage converted to Chaos Damage)\n"
        "(25% chance to apply Wither on Hit)"
    ): (
        "소환수의 부정한 힘 버프를 활성화합니다.\n"
        "물리 피해의 100%를 카오스 피해로 전환하고, 적중 시 25%의 확률로 위축을 유발합니다."
    ),
    (
        "This will enable the Unholy Might buff.\n"
        "(Grants 30% of All Damage as extra Chaos Damage)"
    ): (
        "부정한 힘 버프를 활성화합니다.\n"
        "모든 피해의 30%를 추가 카오스 피해로 획득합니다."
    ),
    (
        "This will enable the Unholy Might buff on your minions.\n"
        "\n"
        "(Grants 30% of All Damage as extra Chaos Damage)"
    ): (
        "소환수의 부정한 힘 버프를 활성화합니다.\n"
        "모든 피해의 30%를 추가 카오스 피해로 획득합니다."
    ),
    (
        "This will enable the Chaotic Might buff.\n"
        "(Grants 30% of Physical Damage as Extra Chaos Damage)"
    ): (
        "카오스의 힘 버프를 활성화합니다.\n"
        "물리 피해의 30%를 추가 카오스 피해로 획득합니다."
    ),
    (
        "This will enable the Sacrificial Zeal buff.\n"
        "(Grants 25% of the skill's mana cost as Physical Damage and causes you to take physical damage over time equal to a percentage of the skill's mana cost.)"
    ): (
        "희생의 열의 버프를 활성화합니다.\n"
        "스킬 마나 비용의 25%를 물리 피해로 획득하며, 스킬 마나 비용의 일정 비율만큼 물리 지속 피해를 받습니다."
    ),
    (
        "This will enable the Chaotic Might buff on your minions.\n"
        "(Grants 30% of Physical Damage as Extra Chaos Damage)"
    ): (
        "소환수의 카오스의 힘 버프를 활성화합니다.\n"
        "물리 피해의 30%를 추가 카오스 피해로 획득합니다."
    ),
    (
        "You have 1% less damage taken from hits per stack of fortification:\n"
        "Has a default cap of 20 stacks."
    ): (
        "방어 상승 중첩 하나당 받는 적중 피해가 1% 감폭됩니다.\n"
        "기본 최대치는 20중첩입니다."
    ),
    (
        "In addition to allowing any 'while you have Tailwind' modifiers to apply,\n"
        "this will enable the Tailwind buff itself. (Grants 8% increased Action Speed)"
    ): (
        "‘순풍 상태일 때’ 적용되는 속성과 순풍 버프를 활성화합니다.\n"
        "순풍은 행동 속도를 8% 증가시킵니다."
    ),
    (
        "Tailwind grants the following, up to a base of 10 stacks:\n"
        "\t1% increased movement speed\n"
        "\t3% increased Skill Speed\n"
        "\t15% increased Evasion Rating"
    ): (
        "순풍은 기본 최대 10개까지 중첩되며, 중첩마다 다음 효과를 부여합니다.\n"
        "\t이동 속도 1% 증가\n"
        "\t스킬 속도 3% 증가\n"
        "\t회피 15% 증가"
    ),
    (
        "This will enable the Adrenaline buff, which grants:\n"
        "\t100% increased Damage\n"
        "\t25% increased Attack, Cast and Movement Speed\n"
        "\t10% additional Physical Damage Reduction"
    ): (
        "아드레날린 버프를 활성화합니다.\n"
        "\t피해 100% 증가\n"
        "\t공격, 시전, 이동 속도 25% 증가\n"
        "\t물리 피해 감소 10% 추가"
    ),
    "'Changing Stance' occurs by activating a Stance skill while it's toggled on": "이미 활성화된 태세 스킬을 다시 활성화할 때 ‘태세 변경’으로 간주합니다.",
    (
        "This will enable the Alchemist's Genius buff:\n"
        "20% increased Flask Charges gained\n"
        "10% increased effect of Flasks"
    ): (
        "연금술의 천재 버프를 활성화합니다.\n"
        "플라스크 충전량 20% 증가\n"
        "플라스크 효과 10% 증가"
    ),
    "Causes Damage with Arc Hits to be rolled twice, and the maximum roll used.": "연쇄 번개 적중 피해를 두 번 굴려 높은 값을 사용합니다.",
    (
        "In addition to allowing any 'while Elusive' modifiers to apply,\n"
        "this will enable the Elusive buff itself:\n"
        "\t15% Chance to Avoid all Damage from Hits\n"
        "\t30% increased Movement Speed\n"
        "The effect of Elusive decays over time."
    ): (
        "‘도피 상태일 때’ 적용되는 속성과 도피 버프를 활성화합니다.\n"
        "\t15%의 확률로 적중으로 받는 모든 피해 회피\n"
        "\t이동 속도 30% 증가\n"
        "도피 효과는 시간이 지남에 따라 약해집니다."
    ),
    (
        "If you have a guaranteed source of Elusive, the strongest one will apply. \n"
        "You can change this to see various buff values"
    ): (
        "도피를 확정적으로 얻는 수단이 있으면 가장 강한 효과가 적용됩니다.\n"
        "여기에 값을 입력해 다른 버프 수치를 확인할 수 있습니다."
    ),
    (
        "This will enable the Divinity buff, which grants:\n"
        "\t75% more Elemental Damage\n"
        "\t25% less Elemental Damage taken"
    ): ("신성 버프를 활성화합니다.\n\t원소 피해 75% 증폭\n\t받는 원소 피해 25% 감폭"),
    (
        "This will enable the Divinity buff, which grants:\n"
        "\t50% more Elemental Damage\n"
        "\t20% less Elemental Damage taken"
    ): ("신성 버프를 활성화합니다.\n\t원소 피해 50% 증폭\n\t받는 원소 피해 20% 감폭"),
    (
        "Base Maximum Rage is 30, and inherently grants 1% More Attack Damage per 1 Rage\n"
        "You lose 10 Rage every second if you have not been Hit or gained Rage in the last 2 seconds."
    ): (
        "격노의 기본 최대치는 30이며 격노 1당 공격 피해가 1% 증폭됩니다.\n"
        "지난 2초 동안 피격되거나 격노를 얻지 않았으면 1초마다 격노를 10 잃습니다."
    ),
    (
        "Base Maximum Rage is 30, and inherently grants 1% More Attack Damage per 1 Rage\n"
        "You lose 5 Rage every second if you have not been Hit or gained Rage in the last 4 seconds."
    ): (
        "격노의 기본 최대치는 30이며 격노 1당 공격 피해가 1% 증폭됩니다.\n"
        "지난 4초 동안 피격되거나 격노를 얻지 않았으면 1초마다 격노를 5 잃습니다."
    ),
    ("Sets the Minion's current Rage.\nRage is capped at Minion's Maximum Rage."): (
        "소환수의 현재 격노를 설정합니다.\n소환수의 최대 격노를 초과할 수 없습니다."
    ),
    (
        "Some skills and effects require a certain Combo count to use.\n"
        "Combo is built by successfully Striking Enemies."
    ): (
        "일부 스킬과 효과를 사용하려면 일정량의 연계가 필요합니다.\n"
        "적을 타격하면 연계가 쌓입니다."
    ),
    (
        "From Oshabi's Bloodline, grants:\n"
        "\t100% increased Physical Damage\n"
        "\t10% increased Action Speed\n"
        "\tHits ignore Enemy Physical Damage Reduction\n"
        "\tCannot be Stunned"
    ): (
        "오샤비의 혈통에서 다음 효과를 얻습니다.\n"
        "\t물리 피해 100% 증가\n"
        "\t행동 속도 10% 증가\n"
        "\t적중 시 적의 물리 피해 감소 무시\n"
        "\t기절할 수 없음"
    ),
    (
        "You will automatically be considered to be Leeching if you have 'Life Leech effects are not removed at Full Life',\n"
        "but you can use this option to force it if necessary."
    ): (
        "‘최대 생명력 상태에서 생명력 흡수 효과가 제거되지 않음’ 효과가 적용되면 자동으로 흡수 중인 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "This is automatically enabled if you have a flask active,\n"
        "but you can use this option to force it if necessary."
    ): (
        "활성화된 플라스크가 있으면 자동으로 적용됩니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "This is automatically enabled if you have a tincture active,\n"
        "but you can use this option to force it if necessary."
    ): (
        "활성화된 팅크가 있으면 자동으로 적용됩니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "This is automatically enabled if you have a charm active,\n"
        "but you can use this option to force it if necessary."
    ): (
        "활성화된 호신부가 있으면 자동으로 적용됩니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "Mana Burn Applies a 1% of mana degen per stack\n"
        "This also applies Weeping Wounds if the Keystone is Allocated"
    ): (
        "마나 화상 중첩 하나당 마나를 1%씩 잃습니다.\n"
        "피 흘리는 상처 핵심노드를 할당했다면 해당 효과도 적용됩니다."
    ),
    (
        "You will automatically be considered to have a Totem if your main skill is a Totem,\n"
        "but you can use this option to force it if necessary."
    ): (
        "주력 스킬이 토템이면 자동으로 토템을 소환한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "You will automatically be considered to have Summoned a Totem Recently if your main skill is a Totem,\n"
        "but you can use this option to force it if necessary."
    ): (
        "주력 스킬이 토템이면 자동으로 최근에 토템을 소환한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "This also implies that you have a Totem summoned.\n"
        "This will affect all 'per Summoned Totem' modifiers, even for non-Totem skills."
    ): (
        "토템을 소환한 상태로도 간주합니다.\n"
        "토템 스킬이 아니어도 ‘소환된 토템 하나당’ 적용되는 모든 속성에 영향을 줍니다."
    ),
    "Use this to override the count if you do not have all your minions summoned": "소환수를 모두 소환하지 않은 경우 소환수의 수를 직접 지정합니다.",
    "Use this to override the count if you do not have all your permanent minions summoned": "영구 소환수를 모두 소환하지 않은 경우 영구 소환수의 수를 직접 지정합니다.",
    (
        "In addition to allowing any 'while on Consecrated Ground' modifiers to apply,\n"
        "Consecrated Ground grants 5% Life Regeneration to players and allies."
    ): (
        "‘신성화 지대 위에 있는 동안’ 적용되는 속성을 활성화합니다.\n"
        "신성화 지대는 플레이어와 동료에게 생명력 5% 재생을 부여합니다."
    ),
    "Allies on your Brine Ground gain 10% of Physical Damage as extra Cold Damage and as extra Lightning Damage": "자신의 염수 지대 위에 있는 동료는 물리 피해의 10%를 각각 추가 냉기 피해와 추가 번개 피해로 획득합니다.",
    "Allies on your Fungal Ground gain +25% Chaos Resistance.": "자신의 진균 지대 위에 있는 동료의 카오스 저항에 +25%가 적용됩니다.",
    "This also implies that you are Burning.": "자신이 화상 상태인 것으로도 간주합니다.",
    "This also implies that you are Chilled.": "자신이 냉각 상태인 것으로도 간주합니다.",
    "This also implies that you are Shocked.": "자신이 감전 상태인 것으로도 간주합니다.",
    "This also implies that you are Ignited.": "자신이 점화 상태인 것으로도 간주합니다.",
    "This also implies that you are Poisoned.": "자신이 중독 상태인 것으로도 간주합니다.",
    "Withered applies 6% increased Chaos Damage Taken to the self, up to 15 stacks.": "위축 중첩 하나당 자신이 받는 카오스 피해가 6% 증가합니다. 최대 15개까지 중첩됩니다.",
    "Withered applies 5% increased Chaos Damage Taken to the self, up to 10 stacks.": "위축 중첩 하나당 자신이 받는 카오스 피해가 5% 증가합니다. 최대 10개까지 중첩됩니다.",
    "You are surrounded if there are at least 5 Enemies within 3 metres of you": "자신의 3m 이내에 적이 5마리 이상 있으면 포위 상태입니다.",
    (
        "You will automatically be considered to have Hit Recently if your main skill Hits and is self-cast,\n"
        "but you can use this option to force it if necessary."
    ): (
        "주력 스킬을 직접 시전하고 적중을 가하는 스킬이면 자동으로 최근 적중을 가한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    "This also implies that you have Hit Recently.": "자신이 최근 적중을 가한 것으로도 간주합니다.",
    "This also implies that your Skills have Crit Recently.": "자신의 스킬이 최근 치명타를 가한 것으로도 간주합니다.",
    (
        "You will automatically be considered to be Channeling if your main skill is a channelled skill,\n"
        "but you can use this option to force it if necessary."
    ): (
        "주력 스킬이 집중 유지 스킬이면 자동으로 집중 유지 중인 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    "This also implies that you are channelling": "자신이 집중 유지 중인 것으로도 간주합니다.",
    "This also implies that you have Killed Recently.": "자신이 최근 적을 처치한 것으로도 간주합니다.",
    "This also implies that you have killed and taunted recently.": "자신이 최근 적을 처치하고 도발한 것으로도 간주합니다.",
    "This also implies that you Totems have Hit Recently.": "자신의 토템이 최근 적중을 가한 것으로도 간주합니다.",
    "This also implies that your Totems have Killed Recently.": "자신의 토템이 최근 적을 처치한 것으로도 간주합니다.",
    "This also implies that your Minions have Killed Recently.": "자신의 소환수가 최근 적을 처치한 것으로도 간주합니다.",
    "This also implies that you have been Hit Recently.": "자신이 최근 피격된 것으로도 간주합니다.",
    "Recently refers to the past 4 seconds.": "‘최근’은 지난 4초를 뜻합니다.",
    "This also implies that you have Blocked Recently.": "자신이 최근 막기에 성공한 것으로도 간주합니다.",
    "Determines whether modifiers that depend on the highest damage type apply.": "가장 높은 피해를 주는 피해 유형에 따라 적용되는 속성을 결정합니다.",
    "This option is specific to Oni-Goroshi.": "오니고로시에만 적용되는 설정입니다.",
    (
        "This also implies that you have used a Skill Recently.\n"
        "You will automatically be considered to have Attacked Recently if your main skill is an attack,\n"
        "but you can use this option to force it if necessary."
    ): (
        "최근 스킬을 사용한 것으로도 간주합니다.\n"
        "주력 스킬이 공격이면 자동으로 최근 공격한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "This also implies that you have used a Skill Recently.\n"
        "You will automatically be considered to have Cast a Spell Recently if your main skill is a spell,\n"
        "but you can use this option to force it if necessary."
    ): (
        "최근 스킬을 사용한 것으로도 간주합니다.\n"
        "주력 스킬이 주문이면 자동으로 최근 주문을 시전한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    "Only the number of different spells you cast count": "자신이 시전한 서로 다른 주문의 수만 계산합니다.",
    "Number of recently applied ailments": "최근 적용한 상태 이상의 수입니다.",
    "Only non-instant spells you cast count": "자신이 시전한 주문 중 즉시 시전이 아닌 주문만 계산합니다.",
    "This also implies that you have Suppressed Recently.": "자신이 최근 주문 피해를 억제한 것으로도 간주합니다.",
    "This also implies that you have used a Skill Recently.": "자신이 최근 스킬을 사용한 것으로도 간주합니다.",
    (
        "This also implies that you have used a Skill Recently.\n"
        "You will automatically be considered to have used a Minion skill Recently if your main skill is a Minion skill,\n"
        "but you can use this option to force it if necessary."
    ): (
        "최근 스킬을 사용한 것으로도 간주합니다.\n"
        "주력 스킬이 소환수 스킬이면 자동으로 최근 소환수 스킬을 사용한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    "This also implies that you have used a Skill Recently..": "자신이 최근 스킬을 사용한 것으로도 간주합니다.",
    (
        "This also implies that you have used a Skill Recently.\n"
        "You will automatically be considered to have used a Movement skill Recently if your main skill is a movement skill,\n"
        "but you can use this option to force it if necessary."
    ): (
        "최근 스킬을 사용한 것으로도 간주합니다.\n"
        "주력 스킬이 이동 스킬이면 자동으로 최근 이동 스킬을 사용한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    (
        "This also implies that you have used a Skill Recently.\n"
        "You will automatically be considered to have used a Vaal skill Recently if your main skill is a Vaal skill,\n"
        "but you can use this option to force it if necessary."
    ): (
        "최근 스킬을 사용한 것으로도 간주합니다.\n"
        "주력 스킬이 바알 스킬이면 자동으로 최근 바알 스킬을 사용한 것으로 간주합니다.\n"
        "필요하면 이 옵션을 켜서 조건을 강제로 적용할 수 있습니다."
    ),
    "Each Attack is sacrificing a damage minion to grant you extra projectiles.": "공격할 때마다 피해를 입힐 수 있는 소환수를 희생해 추가 투사체를 얻습니다.",
    "This will override the number of Mines per throw": "한 번에 던지는 지뢰 수를 직접 지정합니다.",
    "This will override the number of Traps per throw": "한 번에 던지는 덫 수를 직접 지정합니다.",
    "This also implies you have 'Consumed a corpse Recently'": "자신이 최근 시체를 소모한 것으로도 간주합니다.",
    (
        "Corpse must be the same type as the monster you're fighting.\n"
        "This also implies you have 'Consumed a corpse Recently'"
    ): (
        "시체는 전투 중인 몬스터와 같은 종류여야 합니다.\n"
        "자신이 최근 시체를 소모한 것으로도 간주합니다."
    ),
    "This also implies you have 'Used a Warcry Recently', 'Used a Warcry in the past 8 seconds', and 'Used a Skill Recently'": "최근 함성을 사용했고 지난 8초 동안 함성을 사용했으며 최근 스킬을 사용한 것으로도 간주합니다.",
    (
        "Sets current number of Bleeds on the enemy if using the Crimson Dance keystone.\n"
        "This also implies that the enemy is Bleeding."
    ): (
        "진홍색 춤 핵심노드를 사용하는 경우 적에게 적용된 출혈 수를 설정합니다.\n"
        "적이 출혈 상태인 것으로도 간주합니다."
    ),
    "This option is specific to Arborix.": "아보릭스에만 적용되는 설정입니다.",
    "This option is specific to Augyre.": "오그레에만 적용되는 설정입니다.",
    "This option is specific to Vulconus.": "불카누스에만 적용되는 설정입니다.",
    (
        "This option enables Manastorm's Lightning Damage Buff.\n"
        "(When you cast a Spell, Sacrifice all Mana to gain Added Maximum Lightning Damage\n"
        "equal to 50% of Sacrificed Mana for 4 seconds)"
    ): (
        "마나폭풍의 번개 피해 버프를 활성화합니다.\n"
        "주문 시전 시 마나를 전부 희생하고, 4초 동안 희생한 마나의 50%와 동일한 최대 번개 피해를 얻습니다."
    ),
    "This option sets the Movement Speed from Gamblesprint boots.": "도박질주 장화로 얻는 이동 속도를 설정합니다.",
    "This option enables the Everlasting Sacrifice buff that grants +5% to all maximum resists.": "영원히 계속되는 희생 버프를 활성화합니다. 모든 최대 저항에 +5%가 적용됩니다.",
    "This will enable the Fanaticism buff itself. (Grants 75% more cast speed, reduced skill cost, and increased area of effect)": "광신주의 버프를 활성화합니다. 시전 속도가 75% 증폭되고, 스킬 비용이 감소하며 효과 범위가 증가합니다.",
    "This enables the conditional culling strike from the mace mastery.": "철퇴 숙련의 조건부 마무리 타격을 활성화합니다.",
    "Tvalue in milliseconds. This overrides the Tvalue of a given skill, for instance any with fixed Tvalues, or modified Tvalues": "PvP 계산에서 스킬의 T값을 밀리초 단위로 덮어씁니다. 고정 또는 변경된 T값이 있는 스킬에도 적용됩니다.",
    "Boss's Face Broken refers to unique bosses defeated in the campaign that have a skull marker on the World Screen. Rare monster encounters with the skull marker do not count.": "부서진 보스 얼굴은 월드 화면에 해골 표식이 있는 캠페인 고유 보스를 처치하면 집계됩니다. 해골 표식이 있어도 희귀 몬스터는 집계되지 않습니다.",
    "this will enable the Quicksand Hourglass buff itself.": "유사 모래시계 버프를 활성화합니다.",
    (
        "This will enable the Acceleration Shrine buff.\n"
        "\t50% increased Action Speed\n"
        "\t80% increased Projectile Speed"
    ): (
        "‘가속의 성소’ 버프를 활성화합니다.\n"
        "\t행동 속도 50% 증가\n"
        "\t투사체 속도 80% 증가"
    ),
    (
        "This will enable the Brutal Shrine buff.\n"
        "\t50% increased Damage\n"
        "\tKnocks Enemies Back on Hit\n"
        "\t30% increased Stun Duration on Enemies"
    ): (
        "‘난폭의 성소’ 버프를 활성화합니다.\n"
        "\t피해 50% 증가\n"
        "\t적중 시 적을 밀어냄\n"
        "\t적에게 적용되는 기절 지속시간 30% 증가"
    ),
    ("This will enable the Diamond Shrine buff.\n\tAll hits are Critical Strikes"): (
        "‘다이아몬드의 성소’ 버프를 활성화합니다.\n\t모든 적중이 치명타"
    ),
    ("This will enable the Divine Shrine buff.\n\tCannot be Damaged"): (
        "‘신성한 성소’ 버프를 활성화합니다.\n\t피해를 받을 수 없음"
    ),
    (
        "This will enable the Echoing Shrine buff.\n"
        "\t100% more Attack Speed\n"
        "\t100% more Cast Speed\n"
        "\tSkills Repeat an additional Time"
    ): (
        "‘메아리의 성소’ 버프를 활성화합니다.\n"
        "\t공격 속도 100% 증폭\n"
        "\t시전 속도 100% 증폭\n"
        "\t스킬이 1회 추가 반복"
    ),
    (
        "This will enable the Gloom Shrine buff.\n"
        "\tGain 10% of Non-Chaos Damage as extra Chaos Damage\n"
        "\tEnemies you Kill have a 40% chance to Explode, dealing a quarter of their maximum Life as Chaos Damage"
    ): (
        "‘순흑의 성소’ 버프를 활성화합니다.\n"
        "\t카오스 피해 이외 피해의 10%를 추가 카오스 피해로 획득\n"
        "\t처치한 적이 40%의 확률로 폭발하여 최대 생명력의 4분의 1을 카오스 피해로 줌"
    ),
    (
        "This will enable the Greater Freezing Shrine buff.\n"
        "\tGain 30% of Physical Damage as Extra Cold Damage\n"
        "\tIce Novas happen around you"
    ): (
        "‘상위 동결의 성소’ 버프를 활성화합니다.\n"
        "\t물리 피해의 30%를 추가 냉기 피해로 획득\n"
        "\t자신 주위에 얼음 폭발 발생"
    ),
    (
        "This will enable the Greater Shocking Shrine buff.\n"
        "\tGain 30% of Physical Damage as Extra Lightning Damage\n"
        "\tShock Novas happen around you"
    ): (
        "‘상위 감전의 성소’ 버프를 활성화합니다.\n"
        "\t물리 피해의 30%를 추가 번개 피해로 획득\n"
        "\t자신 주위에 충격 폭발 발생"
    ),
    (
        "This will enable the Greater Skeletal Shrine buff.\n"
        "\tGain 30% of Physical Damage as Extra Chaos Damage\n"
        "\tSkeletons are summoned to you"
    ): (
        "‘상위 해골의 성소’ 버프를 활성화합니다.\n"
        "\t물리 피해의 30%를 추가 카오스 피해로 획득\n"
        "\t자신에게 해골 소환"
    ),
    (
        "This will enable the Impenetrable Shrine buff.\n"
        "\t100% increased Armour\n"
        "\t100% increased Evasion Rating\n"
        "\t100% increased maximum Energy Shield"
    ): (
        "‘중갑의 성소’ 버프를 활성화합니다.\n"
        "\t방어도 100% 증가\n"
        "\t회피 100% 증가\n"
        "\t최대 에너지 보호막 100% 증가"
    ),
    (
        "This will enable the Massive Shrine buff.\n"
        "\t30% increased Character Size\n"
        "\t40% increased Area of Effect\n"
        "\t40% increased maximum Life"
    ): (
        "‘거대화의 성소’ 버프를 활성화합니다.\n"
        "\t캐릭터 크기 30% 증가\n"
        "\t효과 범위 40% 증가\n"
        "\t최대 생명력 40% 증가"
    ),
    (
        "This will enable the Replenishing Shrine buff.\n"
        "\t200% increased Mana Regeneration Rate\n"
        "\t6.7% of Life Regenerated per second"
    ): (
        "‘회복의 성소’ 버프를 활성화합니다.\n"
        "\t마나 재생 속도 200% 증가\n"
        "\t1초마다 생명력의 6.7% 재생"
    ),
    (
        "This will enable the Resistance Shrine buff.\n"
        "\t+50% to all Elemental Resistances\n"
        "\t+10% to all maximum Resistances"
    ): (
        "‘저항의 성소’ 버프를 활성화합니다.\n"
        "\t모든 원소 저항 +50%\n"
        "\t모든 최대 저항 +10%"
    ),
    (
        "This will enable the Resonating Shrine buff.\n"
        "\t20% chance to gain a Power, Frenzy or Endurance Charge on Hit\n"
        "\t60% chance to gain a Power, Frenzy or Endurance Charge on Kill\n"
        "\t+1 to Maximum Power Charges\n"
        "\t+1 to Maximum Frenzy Charges\n"
        "\t+1 to Maximum Endurance Charges"
    ): (
        "‘공명의 성소’ 버프를 활성화합니다.\n"
        "\t적중 시 20%의 확률로 권능, 격분 또는 인내 충전 획득\n"
        "\t처치 시 60%의 확률로 권능, 격분 또는 인내 충전 획득\n"
        "\t최대 권능 충전 +1\n"
        "\t최대 격분 충전 +1\n"
        "\t최대 인내 충전 +1"
    ),
    (
        "This will enable the Lesser Acceleration Shrine buff.\n"
        "\t10% increased Action Speed\n"
        "\t30% increased Projectile Speed"
    ): (
        "‘하위 가속의 성소’ 버프를 활성화합니다.\n"
        "\t행동 속도 10% 증가\n"
        "\t투사체 속도 30% 증가"
    ),
    (
        "This will enable the Lesser Brutal Shrine buff.\n"
        "\t20% increased Damage\n"
        "\tKnocks Enemies Back on Hit\n"
        "\t20% increased Stun Duration on Enemies"
    ): (
        "‘하위 난폭의 성소’ 버프를 활성화합니다.\n"
        "\t피해 20% 증가\n"
        "\t적중 시 적을 밀어냄\n"
        "\t적에게 적용되는 기절 지속시간 20% 증가"
    ),
    (
        "This will enable the Lesser Impenetrable Shrine buff.\n"
        "\t50% increased Armour\n"
        "\t50% increased Evasion Rating\n"
        "\t50% increased maximum Energy Shield"
    ): (
        "‘하위 중갑의 성소’ 버프를 활성화합니다.\n"
        "\t방어도 50% 증가\n"
        "\t회피 50% 증가\n"
        "\t최대 에너지 보호막 50% 증가"
    ),
    (
        "This will enable the Lesser Massive Shrine buff.\n"
        "\t10% increased Character Size\n"
        "\t20% increased Area of Effect\n"
        "\t20% increased maximum Life"
    ): (
        "‘하위 거대화의 성소’ 버프를 활성화합니다.\n"
        "\t캐릭터 크기 10% 증가\n"
        "\t효과 범위 20% 증가\n"
        "\t최대 생명력 20% 증가"
    ),
    (
        "This will enable the Lesser Replenishing Shrine buff.\n"
        "\t100% increased Mana Regeneration Rate\n"
        "\t3.3% of Life Regenerated per second"
    ): (
        "‘하위 회복의 성소’ 버프를 활성화합니다.\n"
        "\t마나 재생 속도 100% 증가\n"
        "\t1초마다 생명력의 3.3% 재생"
    ),
    (
        "This will enable the Lesser Resistance Shrine buff.\n"
        "\t+25% to all Elemental Resistances\n"
        "\t+2% to all maximum Resistances"
    ): (
        "‘하위 저항의 성소’ 버프를 활성화합니다.\n"
        "\t모든 원소 저항 +25%\n"
        "\t모든 최대 저항 +2%"
    ),
    (
        "This will enable the Blood Shrine of Rats buff.\n"
        "\tGain 30% of Elemental Damage as Extra Chaos Damage"
    ): (
        "‘쥐의 피 성소’ 버프를 활성화합니다.\n"
        "\t원소 피해의 30%를 추가 카오스 피해로 획득"
    ),
    (
        "This will enable the Blood Shrine of Locusts buff.\n"
        "\t+30% to Damage over Time Multiplier"
    ): ("‘메뚜기의 피 성소’ 버프를 활성화합니다.\n\t지속 피해 배율 +30%"),
    (
        "This will enable the Blood Shrine of Toads buff.\n"
        "\tExplosive Toad has an additional 25% chance to Trigger when you kill an Enemy"
    ): (
        "‘두꺼비의 피 성소’ 버프를 활성화합니다.\n"
        "\t적을 처치할 때 폭발성 두꺼비가 발동할 확률 25% 추가"
    ),
    (
        "This will enable the Blood Shrine of Crows buff.\n"
        "\t+50% to Chaos Resistance\n"
        "\t10% of Elemental Damage taken as Chaos Damage\n"
        "\t10% of Physical Damage taken as Chaos Damage"
    ): (
        "‘까마귀의 피 성소’ 버프를 활성화합니다.\n"
        "\t카오스 저항 +50%\n"
        "\t받는 원소 피해의 10%를 카오스 피해로 받음\n"
        "\t받는 물리 피해의 10%를 카오스 피해로 받음"
    ),
    (
        "This will enable the Blood Shrine of Bats buff.\n"
        "\tCurse Enemies with Enfeeble on Hit\n"
        "\tYou can apply an additional Curse"
    ): (
        "‘박쥐의 피 성소’ 버프를 활성화합니다.\n"
        "\t적중 시 적에게 쇠약 저주 적용\n"
        "\t저주 1개 추가 적용 가능"
    ),
    (
        "Meta Skills gain Energy in proportion to the Power of the enemies involved.\n"
        "Power is assumed to be 20, the Power of a Unique enemy, but you can override it here.\n"
        "\tEach enemy's Power is its base Power multiplied by a rarity coefficient\n"
        "\tBase Power is usually between 0.5 and 3, depending on how strong the monster is\n"
        "\tThe rarity coefficient is 1, 2 or 5 for Normal, Magic or Rare enemies\n"
        "\tUnique enemies always have 20 Power\n"
        "\n"
        "The total Power of a full pack is usually also around 15 to 20, but only if you hit every monster in it."
    ): (
        "메타 스킬은 관여한 적의 위세에 비례해 에너지를 획득합니다.\n"
        "기본값은 고유 적의 위세인 20으로 가정하지만, 여기에서 직접 변경할 수 있습니다.\n"
        "\t각 적의 위세는 기본 위세에 희귀도 계수를 곱한 값입니다\n"
        "\t기본 위세는 몬스터의 강함에 따라 보통 0.5~3 사이입니다\n"
        "\t희귀도 계수는 일반 1, 마법 2, 희귀 5입니다\n"
        "\t고유 적은 항상 위세가 20입니다\n"
        "\n"
        "무리 전체의 총 위세도 보통 15~20 정도지만, 무리의 모든 몬스터를 명중시켰을 때만 해당합니다."
    ),
    "Withered applies 5% increased Damage over Time taken per stack to you, up to 10 stacks.": (
        "위축 중첩 하나당 자신이 받는 지속 피해가 5% 증가합니다. 최대 10개까지 중첩됩니다."
    ),
    "Withered applies 5% increased Damage over Time taken per stack to the enemy, up to 10 stacks.": (
        "위축 중첩 하나당 적이 받는 지속 피해가 5% 증가합니다. 최대 10개까지 중첩됩니다."
    ),
    "Hits against Critically Weak enemies gain up to +10% to Total Critical Hit Chance. Critical Weakness lasts 8 seconds by default.": (
        "치명타 약화 상태의 적에 대한 명중은 총 치명타 명중 확률이 최대 +10% 증가합니다. 치명타 약화의 기본 지속시간은 8초입니다."
    ),
    "Each stack adds +1% to Total Critical Hit Chance against the enemy, up to 10 stacks.": (
        "중첩 하나당 해당 적에 대한 총 치명타 명중 확률이 +1% 증가하며, 최대 10개까지 중첩됩니다."
    ),
}
