"""Language packs retain native option identity, units, and the English fallback."""

from pob_ai.games import GameId
from pob_ai.web.config_i18n import config_translations


def test_pack_uses_native_row_identity_and_resolves_only_complete_known_subjects() -> (
    None
):
    native = [
        {
            "var": "shared",
            "optionId": "2-1",
            "section": "Skill Options",
            "subSection": "Fictional Ward:",
            "label": "# of Fictional Ward Stacks (if not maximum):",
            "tooltip": "Amount of stacks of Fictional Ward applied to the enemy.",
        },
        {
            "var": "shared",
            "optionId": "2-2",
            "section": "Skill Options",
            "subSection": "Fictional Ward:",
            "label": "Is Fictional Ward active?",
            "tooltip": "A novel tooltip that mentions Fictional Ward.",
        },
        {
            "var": "unknown",
            "optionId": "2-3",
            "section": "Skill Options",
            "subSection": "Unknown Experimental Skill:",
            "label": "# of Transcendent Fictional Ward Stacks:",
        },
    ]
    localization = {
        "game": "poe1",
        "gems": {"Fictional Ward Support": "가상 수호 보조"},
    }
    keywords = {
        "game": "poe1",
        "keywords": {
            "FictionalWard": {"termEn": "Fictional Ward", "termKo": "가상 수호"}
        },
    }
    pack = config_translations("poe1", native, localization, keywords)
    assert pack["subSections"] == {"Fictional Ward:": "가상 수호 보조"}
    assert pack["options"] == {
        "2-1": {
            "label": "가상 수호 중첩 수 (최대치가 아닐 때)",
            "labelSource": "template",
            "tooltip": "적에게 적용된 가상 수호의 중첩 수입니다.",
            "tooltipSource": "template",
        },
        "2-2": {"label": "가상 수호 활성", "labelSource": "template"},
    }
    assert pack["sections"]["Skill Options"] == "스킬 옵션"


def test_choices_use_value_keys_and_preserve_signed_official_stats() -> None:
    native = [
        {
            "optionId": "6-1",
            "section": "Quest Rewards",
            "label": "Unknown Experimental Quest",
            "choices": [
                {
                    "value": False,
                    "label": "+25% added armouring\n-5.5% mock attack speed",
                },
                {"value": 2, "label": "Act 8 (-50%)"},
                {"value": "UNKNOWN", "label": "+7% added armouring\nUnknown malus"},
                {"value": "ENGLISH", "label": "Unknown other text"},
            ],
        }
    ]
    localization = {
        "game": "poe2",
        "exactStats": {"Unknown other text": "Unknown other text"},
        "statTemplates": [
            {"en": "+#% added armouring", "ko": "가상 방어도 +#%"},
            {"en": "-#% mock attack speed", "ko": "가상 공격 속도 -#%"},
        ],
    }
    pack = config_translations("poe2", native, localization, None)
    assert pack["options"]["6-1"] == {
        "choices": {
            "false": "가상 방어도 +25%\n가상 공격 속도 -5.5%",
            "2": "8장 (-50%)",
        }
    }


def test_mismatched_game_and_ambiguous_exact_terms_keep_english() -> None:
    native = [{"optionId": "1-1", "label": "Is Fictional Ward active?"}]
    wrong_game = {"game": "poe2", "gems": {"Fictional Ward": "가상 수호"}}
    ambiguous = {
        "game": "poe1",
        "gems": {"Fictional Ward": "가상 수호"},
        "items": {"Fictional Ward": "가상 결계"},
    }
    assert config_translations("poe1", native, wrong_game, None)["options"] == {}
    assert config_translations("poe1", native, ambiguous, None)["options"] == {}


def test_skill_headings_use_current_names_before_known_legacy_titles() -> None:
    native = [
        {"optionId": "2-1", "subSection": "Herald of Agony:"},
        {"optionId": "2-2", "subSection": "Whirlwind Stages:"},
        {"optionId": "2-3", "subSection": "Extended Whirlwind Stages:"},
    ]
    assert config_translations("poe2", native, None, None)["subSections"] == {
        "Herald of Agony:": "고통의 전령",
        "Whirlwind Stages:": "와류 단계",
    }
    localization = {"game": "poe2", "gems": {"Herald of Agony": "고통 전령"}}
    assert (
        config_translations("poe2", native, localization, None)["subSections"][
            "Herald of Agony:"
        ]
        == "고통 전령"
    )


def test_template_retains_each_games_native_exposure_value() -> None:
    texts = []
    cases: tuple[tuple[GameId, int], ...] = (("poe1", 10), ("poe2", 20))
    for game, value in cases:
        native = [
            {
                "optionId": "1-1",
                "label": "Experimental Exposure Override:",
                "tooltip": f"This applies -{value}% Fire Resistance to the enemy.",
            }
        ]
        translations = config_translations(game, native, None, None)["options"]
        texts.append(translations["1-1"]["tooltip"])
    assert "-10%" in texts[0]
    assert "-20%" in texts[1]


def test_fingerprint_tracks_game_native_text_and_dictionary_sources() -> None:
    native = [{"optionId": "1-1", "label": "Fictional Ward:"}]
    sources = {
        "game": "poe1",
        "gems": {"Fictional Ward": "가상 수호"},
        "sources": ["source-a"],
    }
    original = config_translations("poe1", native, sources, None)
    assert original["options"] == {
        "1-1": {"label": "가상 수호", "labelSource": "official"},
    }
    changes = [
        config_translations("poe2", native, {**sources, "game": "poe2"}, None),
        config_translations(
            "poe1", [{**native[0], "label": "Fictional Ward?"}], sources, None
        ),
        config_translations("poe1", native, {**sources, "sources": ["source-b"]}, None),
        config_translations(
            "poe1",
            native,
            {**sources, "gems": {"Fictional Ward": "가상의 보호막"}},
            None,
        ),
    ]
    assert original == config_translations("poe1", native, sources, None)
    assert original == config_translations(
        "poe1", native, {**sources, "updatedAt": 1000}, None
    )
    assert all(change["fingerprint"] != original["fingerprint"] for change in changes)
