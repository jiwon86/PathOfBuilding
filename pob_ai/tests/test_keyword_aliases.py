"""Keyword aliases only use observed links in stat rows and localized definitions."""

from pob_ai.web.keyword_aliases import apply_keyword_aliases, has_stat_keyword_rows


def test_aliases_use_native_stat_links_and_genuine_locale_terms() -> None:
    entries = {
        "Shock": {
            "termEn": "Shock",
            "termKo": "감전",
            "definitionKo": "[Frost-Shield|서리 방패 효과]와 [LoreMap|잊힌 지도]",
        },
        "Frost-Shield": {"termEn": "Frost Shield", "termKo": "서리 방패"},
        "LoreMap": {"termEn": "Lore Map", "termKo": "전승 지도"},
        "UnknownKorean": {"termEn": "Test Keyword", "termKo": "Test Keyword"},
    }
    native_stats = [
        {
            "ids": ["test_linked_effect"],
            "English": [
                {"string": "[Shock|Shocked] or [Shock|SHOCKED] enemies."},
                {"string": "Use [Frost-Shield]. [UnknownKorean]"},
                {"string": "[NotInCatalogue|Unauthorised display]"},
            ],
            "Korean": [
                {"string": "[Shock|감전된] 적 또는 [Shock|Shock]"},
                {"string": "[UnknownKorean|UnknownKorean]"},
            ],
            "trade_stats": [{"string": "[LoreMap|Trade lore]"}],
        }
    ]

    assert has_stat_keyword_rows(native_stats)
    apply_keyword_aliases(entries, [native_stats])

    assert entries["Shock"]["aliasesEn"] == ["Shock", "Shocked"]
    assert entries["Shock"]["aliasesKo"] == ["감전", "감전된"]
    assert entries["Frost-Shield"]["aliasesEn"] == ["Frost Shield", "Frost-Shield"]
    assert entries["Frost-Shield"]["aliasesKo"] == ["서리 방패", "서리 방패 효과"]
    assert entries["Shock"]["autoMatch"] and entries["Frost-Shield"]["autoMatch"]
    assert entries["UnknownKorean"]["aliasesKo"] == []
    assert entries["UnknownKorean"]["autoMatch"]
    assert entries["LoreMap"]["aliasesEn"] == ["Lore Map"]
    assert entries["LoreMap"]["aliasesKo"] == ["전승 지도"]
    assert entries["LoreMap"]["autoMatch"] is False
    assert "NotInCatalogue" not in entries


def test_ambiguous_and_generic_displays_do_not_auto_match() -> None:
    entries = {
        "Hit": {"termEn": "Hit Damage", "termKo": "명중 피해"},
        "General": {"termEn": "Damage", "termKo": "피해"},
        "Empty": {"termEn": "Extra", "termKo": "추가"},
        "CollisionA": {"termEn": "Shared", "termKo": "공통"},
        "CollisionB": {"termEn": "SHARED", "termKo": "반격"},
    }
    payload = [
        {
            "ids": ["generic"],
            "English": [
                {"string": "[Hit|Damage]"},
                {"string": "[General|Rare] [General|Normal] [General|Skill]"},
                {"string": "[Empty|Give {0} extra damage]"},
                {"string": "[CollisionA|Shared] and [CollisionB|Shared]"},
                {"string": "[CollisionB|Two different words]"},
                {"string": "[CollisionB|Canonical mixed with <markup>]"},
            ],
            "Korean": [
                {"string": "[General|마법] [General|범위] [General|총]"},
                {"string": "[CollisionB|공통]"},
            ],
        }
    ]

    apply_keyword_aliases(entries, [payload])

    assert entries["Hit"]["aliasesEn"] == ["Hit Damage"]
    assert entries["Hit"]["autoMatch"]
    for blocked in ("General", "Empty"):
        assert entries[blocked]["aliasesEn"] == []
        assert entries[blocked]["aliasesKo"] == []
        assert entries[blocked]["autoMatch"] is False
    assert entries["CollisionA"]["aliasesEn"] == []
    assert entries["CollisionA"]["aliasesKo"] == ["공통"]
    assert entries["CollisionA"]["autoMatch"]
    assert entries["CollisionB"]["aliasesEn"] == ["Two different words"]
    assert entries["CollisionB"]["aliasesKo"] == ["반격"]
    assert entries["CollisionB"]["autoMatch"]


def test_stat_titles_own_collisions_with_displays_and_lore() -> None:
    entries = {
        "EnergyShield": {"termEn": "Energy Shield", "termKo": "에너지 보호막"},
        "Recharge": {"termEn": "Recharge", "termKo": "재충전"},
        "LoreShield": {"termEn": "Energy Shield", "termKo": "에너지 보호막"},
    }
    payload = [
        {
            "ids": ["protect"],
            "English": [{"string": "[EnergyShield|Shielding] [Recharge|Shielding]"}],
            "Korean": [{"string": "[EnergyShield] [Recharge|에너지 보호막]"}],
        }
    ]
    apply_keyword_aliases(entries, [payload])

    assert entries["EnergyShield"]["aliasesEn"] == ["Energy Shield"]
    assert entries["EnergyShield"]["aliasesKo"] == ["에너지 보호막"]
    assert entries["EnergyShield"]["autoMatch"]
    assert entries["Recharge"]["aliasesEn"] == ["Recharge"]
    assert entries["Recharge"]["aliasesKo"] == ["재충전"]
    assert not entries["LoreShield"]["autoMatch"]


def test_korean_homonyms_keep_the_possible_stat_ids_for_bilingual_matching() -> None:
    entries = {
        "Freeze": {"termEn": "Freeze", "termKo": "동결"},
        "Frozen": {"termEn": "Frozen", "termKo": "동결"},
        "Lore": {"termEn": "Unrelated", "termKo": "동결"},
    }
    ambiguous = apply_keyword_aliases(
        entries,
        [
            [
                {
                    "ids": ["conditional_freeze"],
                    "English": [
                        {"string": "Can [Freeze] an enemy that is already [Frozen]"}
                    ],
                }
            ]
        ],
    )
    assert ambiguous == {"동결": ["Freeze", "Frozen"]}
    assert entries["Freeze"]["aliasesEn"] == ["Freeze"]
    assert entries["Frozen"]["aliasesEn"] == ["Frozen"]
    assert entries["Freeze"]["aliasesKo"] == entries["Frozen"]["aliasesKo"] == []
    assert entries["Lore"]["autoMatch"] is False


def test_stat_parser_ignores_unrelated_strings_and_accepts_unlinked_stats() -> None:
    unrelated = {"English": [{"string": "[Item|Unsafe alias]"}]}
    no_stats = {"wrapper": [{"ids": ["x"], **unrelated}]}
    invalid_rows = [
        None,
        unrelated,
        {"ids": [], **unrelated},
        {"ids": [None], **unrelated},
        {"ids": ["x"], "English": {"string": "[Item]"}},
        {"ids": ["x"], "English": ["[Item]", {"string": "  "}]},
    ]
    assert not has_stat_keyword_rows(no_stats)
    assert not has_stat_keyword_rows(invalid_rows)
    genuine = [{"ids": ["x"], "English": [{"string": "No links on this stat"}]}]
    assert has_stat_keyword_rows(genuine)

    entries = {"Item": {"termEn": "Specific Item", "termKo": None}}
    apply_keyword_aliases(entries, [no_stats, invalid_rows, genuine])
    assert entries["Item"]["aliasesEn"] == ["Specific Item"]
    assert entries["Item"]["aliasesKo"] == []
    assert entries["Item"]["autoMatch"] is False


def test_non_build_league_and_monster_keywords_do_not_auto_match_or_hijack_titles() -> (
    None
):
    entries = {
        "ContainsBreach": {"termEn": "Breach", "termKo": "균열"},
        "ContainsMapBoss": {"termEn": "Empowerment", "termKo": "강화"},
        "ContainsDelirium": {"termEn": "Delirium", "termKo": "환영"},
        "ContainsRitual": {"termEn": "Ritual", "termKo": "의식"},
        "ContainsAbyss": {"termEn": "Abyss", "termKo": "심연"},
        "Biome": {"termEn": "Biome", "termKo": "환경"},
        "MapBoss": {"termEn": "Map Boss", "termKo": "지도 보스"},
        "MonsterModifiers": {"termEn": "Monster Modifiers", "termKo": "몬스터 속성"},
        "EdictDeclaration": {
            "termEn": "[DNT-UNUSED] Edict Declaration",
            "termKo": "",
            "definitionEn": "DNT-UNUSED test",
        },
        "Empowered": {"termEn": "Empowered Skills", "termKo": "강화된 스킬"},
        "MoltenFissure": {"termEn": "Molten Fissures", "termKo": "용암 균열"},
        "BrokenStance": {"termEn": "Broken Stance", "termKo": "무너진 태세"},
        "RivenArmour": {"termEn": "Riven Armour", "termKo": "갈라진 방어구"},
        "SunderedArmour": {"termEn": "Sundered Armour", "termKo": "산산조각 난 방어구"},
        "ThornyGround": {"termEn": "Thorny Ground", "termKo": "가시 지대"},
        "PrimedStun": {
            "termEn": "Primed for Stun",
            "termKo": "기절 준비 완료",
            "definitionKo": "[PrimedStun|기절 준비가 된] 적을 기절시킵니다.",
        },
    }
    payload = [
        {
            "ids": ["atlas_and_combat"],
            "English": [
                {
                    "string": "[ContainsBreach|Breach] [ContainsMapBoss|Empowerment] "
                    "[ContainsDelirium|Delirium] [ContainsRitual|Ritual] "
                    "[ContainsAbyss|Abyss] [Biome|Water] [MapBoss] "
                    "[MonsterModifiers|Modifiers] [EdictDeclaration] [Empowered]"
                }
            ],
            "Korean": [
                {
                    "string": "[ContainsBreach|균열] [ContainsMapBoss|강화] "
                    "[ContainsDelirium|환영] [ContainsRitual|의식] "
                    "[ContainsAbyss|심연] [MapBoss|보스] [Empowered|강화]"
                }
            ],
        }
    ]

    apply_keyword_aliases(entries, [payload])

    for excluded in (
        "ContainsBreach",
        "ContainsMapBoss",
        "ContainsDelirium",
        "ContainsRitual",
        "ContainsAbyss",
        "Biome",
        "MapBoss",
        "MonsterModifiers",
        "EdictDeclaration",
    ):
        assert entries[excluded]["autoMatch"] is False

    assert entries["Empowered"]["autoMatch"]
    assert "강화" in entries["Empowered"]["aliasesKo"]

    for skill_mech in (
        "MoltenFissure",
        "BrokenStance",
        "RivenArmour",
        "SunderedArmour",
        "ThornyGround",
        "PrimedStun",
    ):
        assert entries[skill_mech]["autoMatch"] is True
    assert "Molten Fissure" in entries["MoltenFissure"]["aliasesEn"]
    assert "용암 균열" in entries["MoltenFissure"]["aliasesKo"]
    assert "기절 준비가 된" in entries["PrimedStun"]["aliasesKo"]


def test_overbroad_context_dependent_aliases_are_filtered() -> None:
    entries = {
        "DamageTypes": {"termEn": "Damage Types", "termKo": "피해 유형"},
        "Gain": {
            "termEn": "Damage Gained as extra X",
            "termKo": "추가 X로 획득한 피해",
        },
        "ItemRarity": {"termEn": "Item Rarity", "termKo": "아이템 희귀도"},
        "MarkActivate": {"termEn": "Activating Marks", "termKo": "징표 활성화"},
        "IceCrystals": {"termEn": "Ice Crystals", "termKo": "얼음 결정"},
        "MartialWeapon": {"termEn": "Martial Weapons", "termKo": "무도 무기"},
        "Spell": {"termEn": "Spells", "termKo": "주문"},
        "ThornsRetaliation": {
            "termEn": "Retaliate with Thorns",
            "termKo": "가시로 보복",
        },
        "NatureArchon": {"termEn": "Nature's Archon", "termKo": "자연의 집정관"},
        "ElementalArchon": {"termEn": "Elemental Archon", "termKo": "원소 집정관"},
        "Stun": {"termEn": "Stun", "termKo": "기절"},
        "Fork": {"termEn": "Fork", "termKo": "갈래"},
        "ForksCrit": {
            "termEn": "Bifurcated Critical Hits",
            "termKo": "두 갈래로 나뉜 치명타 명중",
        },
        "MinionDeath": {
            "termEn": "Minion Death and Killing Minions",
            "termKo": "소환수 사망 및 처치",
        },
        "ArmourBreak": {"termEn": "Armour Break", "termKo": "방어구 파괴"},
        "MaximumTotal": {"termEn": "Maximum", "termKo": "최대치"},
    }
    payload = [
        {
            "ids": ["overbroad"],
            "English": [
                {
                    "string": "[DamageTypes|Type] [Gain|Gained] [MarkActivate|Activate] "
                    "[IceCrystals|Crystal] [MartialWeapon|Weapons] [ForksCrit|Twice] "
                    "[MinionDeath|Killed] [ArmourBreak|Broken] [MaximumTotal|a maximum of 75]"
                }
            ],
            "Korean": [
                {
                    "string": "[DamageTypes|모든] [DamageTypes|모든 피해] [Gain|획득] "
                    "[ItemRarity|아이템] [MarkActivate|활성화] [IceCrystals|얼음] "
                    "[MartialWeapon|무기] [Spell|시전] [ThornsRetaliation|보복] "
                    "[NatureArchon|식물 스킬] [ElementalArchon|원소 주문] "
                    "[Stun|기절 준비 완료] [Fork|갈라지는]"
                }
            ],
        }
    ]

    apply_keyword_aliases(entries, [payload])

    assert entries["DamageTypes"]["aliasesKo"] == ["피해 유형"]
    assert entries["DamageTypes"]["aliasesEn"] == ["Damage Types"]
    assert "획득" not in entries["Gain"]["aliasesKo"]
    assert "Gained" not in entries["Gain"]["aliasesEn"]
    assert "아이템" not in entries["ItemRarity"]["aliasesKo"]
    assert "활성화" not in entries["MarkActivate"]["aliasesKo"]
    assert "Activate" not in entries["MarkActivate"]["aliasesEn"]
    assert "얼음" not in entries["IceCrystals"]["aliasesKo"]
    assert "Crystal" not in entries["IceCrystals"]["aliasesEn"]
    assert "무기" not in entries["MartialWeapon"]["aliasesKo"]
    assert "Weapons" not in entries["MartialWeapon"]["aliasesEn"]
    assert "시전" not in entries["Spell"]["aliasesKo"]
    assert "보복" not in entries["ThornsRetaliation"]["aliasesKo"]
    assert "식물 스킬" not in entries["NatureArchon"]["aliasesKo"]
    assert "원소 주문" not in entries["ElementalArchon"]["aliasesKo"]
    assert "기절 준비 완료" not in entries["Stun"]["aliasesKo"]
    assert "갈라지는" not in entries["Fork"]["aliasesKo"]
    assert "Twice" not in entries["ForksCrit"]["aliasesEn"]
    assert "Killed" not in entries["MinionDeath"]["aliasesEn"]
    assert "Broken" not in entries["ArmourBreak"]["aliasesEn"]
    assert "a maximum of 75" not in entries["MaximumTotal"]["aliasesEn"]
