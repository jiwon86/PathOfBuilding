from __future__ import annotations

import pytest

from pob_ai.web.keyword_definitions import (
    KeywordSourceError,
    add_korean,
    parse_repoe_keywords,
)


def _card(slug: str, title: str, body: str) -> str:
    return (
        f'<div class="col"><div class="flex-grow-1 ms-2">'
        f'<a href="{slug}" class="strong fontinSmallCaps">{title}</a>'
        f'<div class="fontinRegular">{body}</div></div></div>'
    )


def _link(token: str, label: str) -> str:
    return f'<span class="KeywordPopups" data-hover="{token}">{label}</span>'


def test_korean_links_use_shared_token_identity_instead_of_display_order() -> None:
    rows = parse_repoe_keywords(
        {
            "Chill": {
                "term": "Chill",
                "definition": "A brief reduction in action speed.",
            },
            "Burn": {"term": "Burn", "definition": "Fire damage over time."},
            "Effect": {
                "term": "Two effects",
                "definition": "Applies [Chill|a chill] and [Burn|a burn].\r\n\r\nThe effects can last together.",
            },
            "Missing": {
                "term": "Missing",
                "definition": "An unpaired [Unknown|English] entry with [Unused].",
            },
            "Unused": {"term": "", "definition": ""},
        }
    )
    english = _card(
        "Two_effects",
        "Two effects",
        f"Applies {_link('?s=chill', 'a chill')} and {_link('?s=burn', 'a burn')}.",
    )
    korean = _card(
        "/kr/Two_effects",
        "두 효과",
        f"{_link('?s=burn', '화상을')} 입히고 {_link('?s=chill', '<b>냉각을</b>')} 유발합니다."
        f"<br />\r\n<br />\r\n{_link('?s=missing', '미확인 표시')}와 [Unknown|미등록 표시]도 남습니다.",
    )

    result = add_korean(rows, english, korean)

    assert set(result) == {"Chill", "Burn", "Effect", "Missing"}
    assert result["Effect"]["termKo"] == "두 효과"
    assert result["Effect"]["definitionKo"] == (
        "[Burn|화상을] 입히고 [Chill|냉각을] 유발합니다.\n\n미확인 표시와 미등록 표시도 남습니다."
    )
    assert result["Effect"]["definitionEn"].count("\n") == 2
    assert result["Missing"]["definitionKo"] == ""
    assert result["Missing"]["definitionEn"] == "An unpaired English entry with Unused."
    assert rows["Effect"]["definitionKo"] == ""


def test_locale_specific_token_uses_unique_title_with_english_link_evidence() -> None:
    rows = parse_repoe_keywords(
        {
            "Focus": {"term": "Focus", "definition": "You gain Focus."},
            "Shell": {"term": "Shell", "definition": "This effect increases [Focus]."},
            "Unknown": {"term": "Unknown", "definition": "An unreferenced term."},
        }
    )
    english = (
        _card("Focus", "Focus", "You gain Focus.")
        + _card(
            "Shell",
            "Shell",
            "This effect increases " + _link("https://cdn/us/focus", "Focus") + ".",
        )
        + _card("Unknown", "Unknown", "An unreferenced term.")
    )
    korean = (
        _card("Focus", "집중", "집중을 얻습니다.")
        + _card(
            "Shell",
            "껍질",
            _link("https://cdn/kr/focus", "집중")
            + " 증가. "
            + _link("https://cdn/kr/unknown", "미확인")
            + ".",
        )
        + _card("Unknown", "미확인", "참조되지 않은 용어.")
    )
    assert (
        add_korean(rows, english, korean)["Shell"]["definitionKo"]
        == "[Focus|집중] 증가. 미확인."
    )


def test_bare_reference_uses_displayed_id_when_glossary_title_differs() -> None:
    rows = parse_repoe_keywords(
        {
            "Hit": {"term": "Hit Damage", "definition": "Damage from a hit."},
            "Effect": {"term": "Protect", "definition": "After a [Hit]."},
        }
    )
    english = _card("Protect", "Protect", f"After a {_link('?s=hit', 'Hit')}.")
    korean = _card("Protect", "보호", f"{_link('?s=hit', '명중')} 후.")
    assert (
        add_korean(rows, english, korean)["Effect"]["definitionKo"] == "[Hit|명중] 후."
    )


def test_conflicting_token_and_duplicate_slug_do_not_guess() -> None:
    rows = parse_repoe_keywords(
        {
            "First": {"term": "First", "definition": "First effect."},
            "Second": {"term": "Second", "definition": "Second effect."},
            "Both": {
                "term": "Both",
                "definition": "Apply [First|effect] or [Second|effect].",
            },
            "Duplicate": {"term": "Duplicate", "definition": "An English entry."},
        }
    )
    english = _card("Both", "Both", _link("?s=collision", "effect")) + _card(
        "Duplicate", "Duplicate", "An English entry."
    )
    korean = (
        _card("Both", "두 가지", f"{_link('?s=collision', '효과')} 적용.")
        + _card("Duplicate", "중복", "첫 설명.")
        + _card("Duplicate", "중복", "둘째 설명.")
    )
    result = add_korean(rows, english, korean)
    assert result["Both"]["definitionKo"] == "효과 적용."
    assert result["Duplicate"]["definitionKo"] == ""


def test_duplicate_slug_is_disambiguated_by_distinctive_shared_tokens() -> None:
    rows = parse_repoe_keywords(
        {
            "First": {"term": "First", "definition": "The first effect."},
            "Second": {"term": "Second", "definition": "The second effect."},
            "FirstMode": {"term": "Mode", "definition": "Gain [First]."},
            "SecondMode": {"term": "Mode", "definition": "Gain [Second]."},
        }
    )
    english = _card("Mode", "Mode", f"Gain {_link('?s=first', 'First')}.") + _card(
        "Mode", "Mode", f"Gain {_link('?s=second', 'Second')}."
    )
    korean = _card(
        "Mode", "모드", _link("?s=second", "둘째 효과") + "를 얻습니다."
    ) + _card("Mode", "모드", _link("?s=first", "첫 효과") + "를 얻습니다.")

    result = add_korean(rows, english, korean)

    assert result["FirstMode"]["definitionKo"] == "[First|첫 효과]를 얻습니다."
    assert result["SecondMode"]["definitionKo"] == "[Second|둘째 효과]를 얻습니다."


def test_invalid_or_unrelated_source_is_observable() -> None:
    with pytest.raises(KeywordSourceError, match="RePoE"):
        parse_repoe_keywords({"Fake": {"term": "No definition"}})
    rows = parse_repoe_keywords({"Focus": {"term": "Focus", "definition": "Focus."}})
    with pytest.raises(KeywordSourceError, match="no recognizable"):
        add_korean(rows, "<html>Access denied</html>", "")
    with pytest.raises(KeywordSourceError, match="slugs did not match"):
        add_korean(
            rows, _card("Focus", "Focus", "Focus."), _card("Other", "다른", "설명.")
        )
