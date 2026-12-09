"""Korean descriptions for native PoB Skill Options tooltips."""

SKILL_TOOLTIPS: dict[str, str] = {
    "The amount of valour consumed for the placed banner": "설치한 깃발에 소모한 기백의 양입니다.",
    (
        "Cruelty is a buff provided by Cruelty Support which grants\nup to 40% "
        "more damage over time to the skills it supports."
    ): "잔혹 보조가 부여하는 잔혹 버프입니다.\n이 보조가 적용된 스킬의 지속 피해를 최대 40% 증폭합니다.",
    (
        "Feeding Frenzy grants:\n\t10% more Minion Damage\n\t10% increased Minion "
        "Movement Speed\n\t10% increased Minion Attack and Cast Speed"
    ): (
        "격분 주입이 부여하는 효과\n\t소환수 피해 10% 증폭\n\t소환수 이동 속도 10% 증가\n\t소환수 공격 및 시전 속도 10% "
        "증가"
    ),
    (
        "Herald of Ash's base Burning damage is equal to 25% of Overkill damage."
    ): "재의 전령의 기본 화상 피해는 초과 처치 피해의 25%입니다.",
    (
        "Molten Shell reflects damage to the enemy,\nbased on the amount of "
        "damage it has mitigated."
    ): "용암 방패가 완화한 피해량에 따라 적에게 피해를 반사합니다.",
    "The Parry debuff grants:\n\tEnemies take 50% more Attack Damage": "흘려보내기 약화 효과\n\t적이 받는 공격 피해 50% 증폭",
    "Enable any buff skills that your spectres have.": "망령이 보유한 버프 스킬을 활성화합니다.",
    "Enable any curse skills that your spectres have.": "망령이 보유한 저주 스킬을 활성화합니다.",
    (
        "Seconds since last reset. Stoicism I: 1%/s (full 20s). Stoicism II: "
        "2%/s (full 10s)."
    ): (
        "마지막 초기화 후 경과한 시간입니다. 극기 I은 초당 1%씩 쌓여 20초에 최대치에 도달합니다. 극기 II는 초당 2%씩 "
        "쌓여 10초에 최대치에 도달합니다."
    ),
    (
        "Override to the percent chance for the secondary projectiles to hit, "
        "default of 60% or 80% with helm enchant. (20% per secondary "
        "projectile)"
    ): (
        "후속 투사체의 명중 확률을 지정합니다. 기본값은 60%이며, 투구 인챈트가 있으면 80%입니다. 후속 투사체 하나당 "
        "20%입니다."
    ),
    "Sets the amount of resonance on the lowest element.": "공명이 가장 낮은 원소의 공명량을 설정합니다.",
    (
        "Power determines how strong your Warcry buffs will be, and is based "
        "on the total strength of nearby enemies.\nPower is assumed to be 20 if "
        "your target is a Boss, but you can override it here if necessary.\n"
        "\tEach Normal enemy grants 1 Power\n\tEach Magic enemy grants 2 Power\n"
        "\tEach Rare enemy grants 10 Power\n\tEach Unique enemy grants 20 Power"
    ): (
        "위세는 전쟁 함성 버프의 강도를 결정하며, 주변 적의 위세를 합산해 구합니다.\n대상이 보스라면 위세를 20으로 간주합니다. "
        "필요한 경우 여기서 직접 지정할 수 있습니다.\n\t일반 적 한 마리당 위세 1\n\t마법 적 한 마리당 위세 2\n\t희귀 적 한 "
        "마리당 위세 10\n\t고유 적 한 마리당 위세 20"
    ),
    "Skills can be temporarily Empowered by certain buff skills.": "특정 버프 스킬이 스킬을 일시적으로 강화할 수 있습니다.",
    (
        "When enabled, the mana spent by Arcane Cloak used at full mana \nwill "
        "be added to the value provided in # of Mana spent Recently."
    ): "이 옵션을 켜면 최대 마나 상태에서 비전의 망토를 사용해 소모한 마나를 ‘최근 소모한 마나’ 입력값에 더합니다.",
    "Gained when you take Elemental Damage, up to 8 stacks.": "원소 피해를 받을 때 획득하며, 최대 8중첩입니다.",
    "Gained when you take Physical Damage, up to 8 stacks.": "물리 피해를 받을 때 획득하며, 최대 8중첩입니다.",
    (
        "Each Sunscald increases the effect of Fire Exposure on affected "
        "enemies by 15%, up to 5 stacks."
    ): "일광화상 중첩 하나당 해당 적에게 적용된 화염 노출 효과가 15% 증가합니다. 최대 5중첩입니다.",
    (
        "Counts Conductivity as self-cast for Balance of Terror without "
        "applying it to enemies."
    ): "공포의 균형 계산에서 전도성을 직접 시전한 것으로 간주합니다. 적에게 전도성을 적용하지 않습니다.",
    (
        "Counts Despair as self-cast for Balance of Terror without applying it "
        "to enemies."
    ): "공포의 균형 계산에서 절망을 직접 시전한 것으로 간주합니다. 적에게 절망을 적용하지 않습니다.",
    (
        "Counts Elemental Weakness as self-cast for Balance of Terror without "
        "applying it to enemies."
    ): "공포의 균형 계산에서 원소 약화를 직접 시전한 것으로 간주합니다. 적에게 원소 약화를 적용하지 않습니다.",
    (
        "Counts Enfeeble as self-cast for Balance of Terror without applying "
        "it to enemies."
    ): "공포의 균형 계산에서 쇠약을 직접 시전한 것으로 간주합니다. 적에게 쇠약을 적용하지 않습니다.",
    (
        "Counts Flammability as self-cast for Balance of Terror without "
        "applying it to enemies."
    ): "공포의 균형 계산에서 인화성을 직접 시전한 것으로 간주합니다. 적에게 인화성을 적용하지 않습니다.",
    (
        "Counts Frostbite as self-cast for Balance of Terror without applying "
        "it to enemies."
    ): "공포의 균형 계산에서 동상을 직접 시전한 것으로 간주합니다. 적에게 동상을 적용하지 않습니다.",
    (
        "Counts Punishment as self-cast for Balance of Terror without applying "
        "it to enemies."
    ): "공포의 균형 계산에서 응징을 직접 시전한 것으로 간주합니다. 적에게 응징을 적용하지 않습니다.",
    (
        "Counts Temporal Chains as self-cast for Balance of Terror without "
        "applying it to enemies."
    ): "공포의 균형 계산에서 시간의 사슬을 직접 시전한 것으로 간주합니다. 적에게 시간의 사슬을 적용하지 않습니다.",
    (
        "Counts Vulnerability as self-cast for Balance of Terror without "
        "applying it to enemies."
    ): "공포의 균형 계산에서 취약성을 직접 시전한 것으로 간주합니다. 적에게 취약성을 적용하지 않습니다.",
    (
        "Use this option to disable the skill reservation factoring into eHP "
        "calculations"
    ): "이 옵션을 켜면 해당 스킬의 점유를 유효 생명력 계산에서 제외합니다.",
    (
        "Does the Enemy have a higher percentage of Life remaining than the player"
    ): "적의 남은 생명력 비율이 플레이어보다 높은지 지정합니다.",
    (
        "Combat Rush grants 20% more Attack Speed to Travel Skills not "
        "Supported by Close Combat."
    ): "전투 돌격은 근접 전투 보조가 적용되지 않은 이동 전용 스킬의 공격 속도를 20% 증폭합니다.",
    "Sets the maximum life of the target minion for Communion.": "교감의 대상이 되는 소환수의 최대 생명력을 설정합니다.",
    "Sets the maximum Life of the Skeleton that is being targeted.": "대상 해골의 최대 생명력을 설정합니다.",
    (
        "Players need a minimum of 2 Life to enter Demon Form, so you cannot "
        "use it with Chaos Inoculation"
    ): "플레이어의 생명력이 최소 2여야 악마 형상으로 변신할 수 있습니다. 카오스 면역을 사용하면 변신할 수 없습니다.",
    (
        "Grants your Sentinel Minion as Aura that grants\n\t+23% to Chaos Resistance"
    ): "파수꾼 소환수에게 다음 효과의 오라를 부여합니다.\n\t카오스 저항 +23%",
    (
        "Grants your Sentinel Minion as Aura that grants\n\t30% increased Mana "
        "Regeneration Rate"
    ): "파수꾼 소환수에게 다음 효과의 오라를 부여합니다.\n\t마나 재생 속도 30% 증가",
    (
        "Grants your Sentinel Minion as Aura that grants\n\t50% reduced Effect "
        "of Curses on you"
    ): "파수꾼 소환수에게 다음 효과의 오라를 부여합니다.\n\t자신에게 적용되는 저주 효과 50% 감소",
    (
        "Grants your Sentinel Minion as Aura that grants\n\tGain 15% of Physical "
        "Damage as Extra Fire Damage"
    ): "파수꾼 소환수에게 다음 효과의 오라를 부여합니다.\n\t물리 피해의 15%를 추가 화염 피해로 획득",
    (
        "Grants your Sentinel Minion as Aura that grants\n\tGain 15% of Physical "
        "Damage as Extra Lightning Damage"
    ): "파수꾼 소환수에게 다음 효과의 오라를 부여합니다.\n\t물리 피해의 15%를 추가 번개 피해로 획득",
    (
        "Grants your Sentinel Minion as Aura that grants\n\tRegenerate 1.5% of "
        "Life per second"
    ): "파수꾼 소환수에게 다음 효과의 오라를 부여합니다.\n\t생명력의 1.5%를 초당 재생",
    (
        "A debuff that applies:\n\tDeal 10% less Damage\n\t10% reduced Action Speed"
    ): "약화 효과가 적용되면 다음과 같은 효과를 받습니다.\n\t주는 피해 10% 감폭\n\t행동 속도 10% 감소",
    (
        "Sacrifice 5% Energy Shield when you cast a Spell to give that Spell "
        "30% more Damage."
    ): "주문을 시전할 때 에너지 보호막의 5%를 희생해 그 주문의 피해를 30% 증폭합니다.",
    (
        "Glorious Madness Stacks grants:\n\tEroding Touch: 6% inc Damage Taken "
        "per stack\n\tParalysing Touch: 6% reduced Action Speed per stack\n"
        "\tDiluting Touch: 9% reduced Flask charges gained and 9% reduced Flask "
        "Effect per stack\n\tWasting Touch: 9% reduced Life and Energy Shield "
        "recovery rate per stack"
    ): (
        "찬란한 광기가 중첩당 부여하는 효과\n\t침식의 손길은 받는 피해 6% 증가\n\t마비의 손길은 행동 속도 6% 감소\n\t희석의 "
        "손길은 플라스크 충전 획득량 9% 감소 및 플라스크 효과 9% 감소\n\t쇠약의 손길은 생명력 및 에너지 보호막 회복 속도 9% "
        "감소"
    ),
    "Eye of Winter has passed over Cold Ground Effect or Orb.": "겨울의 눈이 냉기 지면 효과나 냉기 보주를 통과한 상태로 계산합니다.",
    "Eye of Winter has passed over Fire Ground Effect or Orb.": "겨울의 눈이 화염 지면 효과나 화염 보주를 통과한 상태로 계산합니다.",
    "Eye of Winter has passed over Lightning Ground Effect or Orb.": "겨울의 눈이 번개 지면 효과나 번개 보주를 통과한 상태로 계산합니다.",
    (
        "Greater Harbinger of Time Slipstream buff grants:\n10% increased "
        "Action Speed\nBuff affects the player and allies\nBuff has a base "
        "duration of 8s with a 10s Cooldown"
    ): (
        "상위 시간의 선구자의 저압기류 버프\n행동 속도 10% 증가\n플레이어와 동료에게 적용\n기본 지속시간 8초, 재사용 대기시간 "
        "10초"
    ),
    (
        "Harbinger of Time Slipstream buff grants:\n10% increased Action Speed\n"
        "Buff affects the player, allies and enemies in a small radius\nBuff "
        "has a base duration of 8s with a 20s Cooldown"
    ): (
        "시간의 선구자의 저압기류 버프\n행동 속도 10% 증가\n좁은 반경 안의 플레이어, 동료 및 적에게 적용\n기본 지속시간 8초, "
        "재사용 대기시간 20초"
    ),
    "Also implies you've crit recently if the value is 3s or below": "입력값이 3초 이하이면 최근 치명타 명중도 발생한 것으로 간주합니다.",
    "Number of Purple Flames of Chayula collected (max 10).": "수집한 보라색 차율라의 화염 수를 설정합니다. 최대 10개입니다.",
    (
        "Ignores values outside the 0-100 range, defaults to 100% if not "
        "specified. \nA more realistic value would be to match your Arcane "
        "Cloak spend %."
    ): (
        "0~100 범위를 벗어난 값은 무시하며, 값을 입력하지 않으면 100%를 적용합니다.\n비전의 망토로 실제 소모하는 마나 "
        "비율을 입력하면 더 현실적으로 계산할 수 있습니다."
    ),
    (
        "Misty Reflection debuff lasts 4 seconds and makes enemies have:\n\t30% "
        "increased Damage Taken\n\tDeal 30% less Damage"
    ): (
        "연무의 투영 약화 효과는 4초간 지속되며, 적에게 다음 효과를 적용합니다.\n\t받는 피해 30% 증가\n\t주는 피해 30% 감폭"
    ),
    (
        "Configure the radius of an enemy hitbox to calculate some area "
        "overlapping (shotgunning) effects."
    ): "일부 범위 효과가 겹쳐 여러 번 명중하는 경우를 계산할 때 사용할 적의 피격 판정 반경을 설정합니다.",
    (
        "Configure the radius of an enemy hitbox which is used in calculating "
        "some area multi-hitting (shotgunning) effects.\n\nSmall sets the radius "
        "to 2.\n\tMost monsters and the players' character are this size.\nMedium "
        "sets the radius to 3.\n\tThis is the size of most humanoid bosses (i.e. "
        "The Maven; The Shaper; Izaro)\nLarge sets the radius to 5.\n\tThis is "
        "the size of some larger bosses (i.e. King Kaom; Vaal Oversoul)\nHuge "
        "sets the radius to 11.\n\tThis is the size of some of the largest "
        "bosses (i.e. Nucleus of the Maven; Tsoagoth, The Brine King)"
    ): (
        "범위가 겹쳐 적에게 여러 번 명중하는 효과를 계산할 때 사용하는 적의 피격 판정 반경을 설정합니다.\n\n소형의 반경은 "
        "2입니다.\n\t대부분의 몬스터와 플레이어 캐릭터가 이 크기입니다.\n중형의 반경은 3입니다.\n\t대부분의 인간형 보스가 이 "
        "크기입니다. 예를 들어 메이븐, 쉐이퍼, 이자로가 있습니다.\n대형의 반경은 5입니다.\n\t카옴 왕이나 바알 초월체처럼 몸집이 "
        "큰 일부 보스가 이 크기입니다.\n초대형의 반경은 11입니다.\n\t메이븐의 핵이나 염수왕 토소아고스처럼 가장 큰 일부 보스가 이 "
        "크기입니다."
    ),
    (
        "Overrides the automatically calculated Life of the minion supported "
        "by Companionship."
    ): "반려 의식 보조가 적용된 소환수의 자동 계산된 생명력을 직접 지정합니다.",
    (
        "Overrides the automatically calculated Life of your Sentinel of "
        "Radiance that can be taken before yours."
    ): "플레이어의 생명력보다 먼저 소모될 수 있는 광휘의 파수꾼 생명력을 직접 지정합니다. 기본값은 자동으로 계산됩니다.",
    (
        "Overrides the automatically calculated Life of your Stone Golem of "
        "Safeguarding that can be taken before yours."
    ): "플레이어의 생명력보다 먼저 소모될 수 있는 방비의 돌 골렘 생명력을 직접 지정합니다. 기본값은 자동으로 계산됩니다.",
    (
        "Overrides the automatically calculated Life of your Vaal Rejuvenation "
        "Totem that can be taken before yours."
    ): "플레이어의 생명력보다 먼저 소모될 수 있는 바알 회복 토템 생명력을 직접 지정합니다. 기본값은 자동으로 계산됩니다.",
    (
        "Overrides the automatically calculated Life of your nearest Totem "
        "(excluding Vaal Rejuvenation Totem) that can be taken before yours "
        "(used by Totem Mastery)."
    ): (
        "플레이어의 생명력보다 먼저 소모될 수 있는 가장 가까운 토템의 생명력을 직접 지정합니다. 바알 회복 토템은 제외합니다. "
        "기본값은 자동으로 계산되며, 토템 숙련에서 사용하는 수치입니다."
    ),
    (
        "Overrides the automatically calculated total Life of your Spectres "
        "that can be taken before yours (used by Jinxed Juju)."
    ): (
        "플레이어의 생명력보다 먼저 소모될 수 있는 전체 망령의 생명력을 직접 지정합니다. 기본값은 자동으로 계산되며, 징크스 "
        "액막이에서 사용하는 수치입니다."
    ),
    (
        "Overrides the automatically calculated total Life of your Void Spawns "
        "that can be taken before yours."
    ): (
        "플레이어의 생명력보다 먼저 소모될 수 있는 전체 공허 유충의 생명력을 직접 지정합니다. 기본값은 자동으로 계산됩니다."
    ),
    (
        "Overrides the automatically calculated total Life of your damageable "
        "Companions\nthat can be taken before yours (e.g. Starkonja's Head, "
        "Loyalty)"
    ): (
        "플레이어의 생명력보다 먼저 소모될 수 있는, 피해를 받을 수 있는 모든 반려수의 생명력을 직접 지정합니다. 기본값은 자동으로 "
        "계산됩니다. 스타콘자의 머리와 충성심이 이 수치를 사용하는 예입니다."
    ),
    (
        "Overrides the automatically calculated total Life of your damageable "
        "Spectres that can be taken before yours"
    ): (
        "플레이어의 생명력보다 먼저 소모될 수 있는, 피해를 받을 수 있는 모든 망령의 생명력을 직접 지정합니다. 기본값은 자동으로 "
        "계산됩니다."
    ),
    (
        "The total life of your Totems (excluding Vaal Rejuvenation Totem) "
        "that can be taken before yours (used by totem mastery)"
    ): (
        "플레이어의 생명력보다 먼저 소모될 수 있는 모든 토템의 생명력입니다. 바알 회복 토템은 제외합니다. 토템 숙련에서 "
        "사용합니다."
    ),
    (
        "The total life of your Vaal Rejuvenation Totems that can be taken before yours"
    ): "플레이어의 생명력보다 먼저 소모될 수 있는 모든 바알 회복 토템의 생명력입니다.",
    (
        "Affects the DPS of Perforate in Blood Stance.\nMaximum is limited by "
        "the number of Spikes of Perforate."
    ): "핏빛 태세의 천공 DPS에 영향을 줍니다.\n입력할 수 있는 최대치는 천공의 가시 수입니다.",
    (
        "Sets the blade count for Blade Vortex skills used by spectres.\n"
        "Default is 1; maximum is 5."
    ): "망령이 사용하는 칼날 소용돌이의 칼날 수를 설정합니다.\n기본값은 1개이며, 최대 5개입니다.",
    (
        "Sets the number of active Spiders.\nThe base maximum number of Spiders is 20."
    ): "활성 거미 수를 설정합니다.\n기본 최대 거미 수는 20마리입니다.",
    (
        "Enables additional damage given to Lingering Blades\nThe exact weapon "
        "is unknown but should be similar to Glass Shank"
    ): (
        "지속되는 칼날에 부여되는 추가 피해를 적용합니다.\n정확한 무기는 알려지지 않았지만 유리 단도와 비슷한 것으로 추정됩니다."
    ),
    (
        "Maximum is limited by the number of Projectiles., default of 1, if "
        "Arrow nova then default of maximum projectiles"
    ): "투사체 수가 상한입니다. 기본값은 1이며, 화살 산개 보조를 사용하면 투사체 최대 수가 기본값이 됩니다.",
    "Sets the number of enemies affected by Siphoning Trap.": "착취 덫의 효과를 받는 적의 수를 설정합니다.",
    "Sets the number of stages reached before releasing Snipe.": "저격을 발사하기 전에 도달한 단계를 설정합니다.",
    (
        "Sets the number of active Spectral Tigers.\nThe base maximum number of "
        "Spectral Tigers is 5."
    ): "활성 영체 호랑이 수를 설정합니다.\n기본 최대 영체 호랑이 수는 5마리입니다.",
    (
        "Sets the number of active Spectral Wolves.\nThe base maximum number of "
        "Spectral Wolves is 10."
    ): "활성 영체 늑대 수를 설정합니다.\n기본 최대 영체 늑대 수는 10마리입니다.",
    (
        "Sets the number of active Spectral Wolves.\nThe maximum number of "
        "Spectral Wolves is 10."
    ): "활성 영체 늑대 수를 설정합니다.\n최대 영체 늑대 수는 10마리입니다.",
    (
        "Sets the number of active Spiraling Conspiracy.\nThe maximum number of "
        "Spiraling Conspiracy is 30."
    ): "활성 고조되는 음모 수를 설정합니다.\n고조되는 음모는 최대 30개까지 활성화할 수 있습니다.",
    (
        "Steel Wards are gained from using Shattering Steel of Ammunition with "
        "at least 2 Steel Shards.\nYou can have up to 6 Steel Wards, and each "
        "grants +8% chance to Block Projectile Attack Damage."
    ): (
        "강철 조각이 2개 이상일 때 탄약의 강철 파편을 사용하면 강철 수호를 획득합니다.\n강철 수호는 최대 6개까지 보유할 수 "
        "있으며, 하나당 투사체 공격 피해를 막을 확률 +8%를 부여합니다."
    ),
    "Enable any buff skills that your Companions have.": "반려수가 보유한 버프 스킬을 활성화합니다.",
    "Enable any curse skills that your Companions have.": "반려수가 보유한 저주 스킬을 활성화합니다.",
    "Maximum is limited by the number of Projectiles.": "투사체 수가 상한입니다.",
    "Sets the total Resonance Count.": "총 공명량을 설정합니다.",
    (
        "Twister has passed over Cold Ground or consumed a Cold Whirlwind."
    ): "돌개바람이 냉기 지면을 통과했거나 냉기 와류를 소모한 상태로 계산합니다.",
    (
        "Twister has passed over Fire Ground or consumed a Fire Whirlwind."
    ): "돌개바람이 화염 지면을 통과했거나 화염 와류를 소모한 상태로 계산합니다.",
    (
        "Twister has passed over Lightning Ground or consumed a Lightning Whirlwind."
    ): "돌개바람이 번개 지면을 통과했거나 번개 와류를 소모한 상태로 계산합니다.",
    (
        "While affected by Unravelling, your Chaos Damage randomly either also "
        "contributes to Freeze buildup,\nIgnite chance and magnitude, or Shock "
        "chance - changing which it contributes to every two seconds. "
    ): (
        "흐트러짐의 영향을 받는 동안 카오스 피해도 동결 축적량, 점화 확률 및 강도, 감전 확률 중 한 가지에 반영됩니다.\n반영되는 "
        "항목은 무작위로 정해지며 두 초마다 바뀝니다."
    ),
    "Sets the amount of unholy resonance on the lowest element.": "불경한 공명이 가장 낮은 원소의 불경한 공명량을 설정합니다.",
    (
        "Offerings created by culling enemies gain 1% increased effect per "
        "Power.\nUnique enemies always have 20 Power."
    ): "적을 마무리 타격으로 처치해 생성한 공물은 위세당 효과가 1% 증가합니다.\n고유 적의 위세는 항상 20입니다.",
    (
        "Vaal Molten Shell reflects damage to the enemy,\nbased on the amount "
        "of damage it has mitigated in the last second."
    ): "바알 용암 방패는 직전 한 초 동안 완화한 피해량에 따라 적에게 피해를 반사합니다.",
    "Whirlwind has passed over Cold Ground.": "와류가 냉기 지면을 통과한 상태로 계산합니다.",
    "Whirlwind has passed over Fire Ground.": "와류가 화염 지면을 통과한 상태로 계산합니다.",
    "Whirlwind has passed over Lightning Ground.": "와류가 번개 지면을 통과한 상태로 계산합니다.",
    (
        "Bonfires fire an additional projectile at a target for each burning "
        "debuff on it after the first."
    ): (
        "모닥불은 대상의 첫 화상 약화 효과를 제외한 화상 약화 효과 하나마다 그 대상에게 투사체를 하나씩 추가로 발사합니다."
    ),
    (
        "Your Absolution Skill Damage will not be scaled with Count setting.\n"
        "By default it multiplies both minion count and skill hit count which "
        "leads to incorrect\nTotal DPS calculation since Absolution cannot "
        "inherently shotgun.\nDo not enable if you use Spell Totem support, "
        "Spell Cascade support or similar supports"
    ): (
        "면죄 스킬의 피해에 개수 설정을 적용하지 않습니다.\n기본적으로 이 설정을 소환수 수와 스킬 명중 횟수에 모두 곱합니다. "
        "면죄는 한 번 사용해 같은 대상을 여러 번 명중시킬 수 없어 이 방식으로는 총 DPS가 잘못 계산됩니다.\n주문 토템 보조, "
        "연속 주문 보조 또는 유사한 보조를 사용하면 이 옵션을 켜지 마세요."
    ),
    (
        "Your Dominating Blow Skill Damage will not be scaled with Count "
        "setting.\nBy default it multiplies both minion count and skill hit "
        "count which leads to incorrect\nTotal DPS calculation since Dominating "
        "Blow cannot inherently shotgun.\nDo not enable if you use Spell Totem "
        "support, Spell Cascade support or similar supports"
    ): (
        "지배의 맹타 스킬의 피해에 개수 설정을 적용하지 않습니다.\n기본적으로 이 설정을 소환수 수와 스킬 명중 횟수에 모두 "
        "곱합니다. 지배의 맹타는 한 번 사용해 같은 대상을 여러 번 명중시킬 수 없어 이 방식으로는 총 DPS가 잘못 계산됩니다.\n"
        "주문 토템 보조, 연속 주문 보조 또는 유사한 보조를 사용하면 이 옵션을 켜지 마세요."
    ),
    (
        "Your Holy Strike Skill Damage will not be scaled with Count setting.\n"
        "By default it multiplies both minion count and skill hit count which "
        "leads to incorrect\nTotal DPS calculation since Holy Strike cannot "
        "inherently shotgun."
    ): (
        "신성한 타격 스킬의 피해에 개수 설정을 적용하지 않습니다.\n기본적으로 이 설정을 소환수 수와 스킬 명중 횟수에 모두 "
        "곱합니다. 신성한 타격은 한 번 사용해 같은 대상을 여러 번 명중시킬 수 없어 이 방식으로는 총 DPS가 잘못 계산됩니다.\n"
        "주문 토템 보조, 연속 주문 보조 또는 유사한 보조를 사용하면 이 옵션을 켜지 마세요."
    ),
}
