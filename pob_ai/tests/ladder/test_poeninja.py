"""poe.ninja as a source of characters: page addresses, and the one download the project makes."""

from __future__ import annotations

import pytest

from pob_ai.ladder import CharacterRef, LadderError, PoeNinja, parse_character_url

from .. import real_characters
from ..ladder_site import ACCOUNT, LEAGUE, NOT_A_CODE, LadderSite

NAME = real_characters.RIGHTEOUS_FIRE


def test_page_addresses_are_read_and_written() -> None:
    character = parse_character_url(
        "https://poe.ninja/poe1/builds/covens/character/Some-1234/Arrow_Rain"
        "#i=0&search=class%3DDeadeye"
    )
    assert character == CharacterRef("covens", "Some-1234", "Arrow_Rain")
    assert (
        character.url
        == "https://poe.ninja/poe1/builds/covens/character/Some-1234/Arrow_Rain"
    )
    # Names are not all ASCII, and addresses come with spaces around them and a slash at the end.
    encoded = (
        "  https://www.poe.ninja/poe1/builds/covenshc/character/"
        "%EA%B9%80-2411/%E7%92%83%E6%98%9F/ "
    )
    other = parse_character_url(encoded)
    assert other == CharacterRef("covenshc", "김-2411", "璃星")
    assert parse_character_url(other.url) == other


@pytest.mark.parametrize(
    "address",
    [
        "https://poe.ninja/poe1/builds/covens",
        "https://poe.ninja/poe1/builds/covens?class=Deadeye",
        "https://poe.ninja/poe1/builds/covens/character/OnlyAnAccount",
        "https://poe.ninja/poe2/builds/dawn/character/Some-1234/Name",
        "https://example.com/poe1/builds/covens/character/Some-1234/Name",
        "Some-1234/Name",
        "",
    ],
)
def test_what_is_not_a_character_page_is_refused(address: str) -> None:
    with pytest.raises(LadderError) as raised:
        parse_character_url(address)
    assert "is not the address of a character page" in str(raised.value)


def test_build_code_comes_by_the_link_for_path_of_building(
    ladder_site: LadderSite,
) -> None:
    ninja = PoeNinja(site=ladder_site.url, interval=0)
    code = ninja.build_code(CharacterRef(LEAGUE, ACCOUNT, NAME))
    assert code == real_characters.code(NAME)

    request = ladder_site.requests[-1]
    assert request.path == "/poe1/pob/raw/overview/code"
    assert request.query == {
        "account": [ACCOUNT],
        "name": [NAME],
        "overview": [LEAGUE],
        "type": ["exp"],
    }
    # It says what it is, and does not pass for a browser or for Path of Building.
    assert request.user_agent.startswith("pob-ai")
    assert "Mozilla" not in request.user_agent


def test_requests_keep_their_distance(ladder_site: LadderSite) -> None:
    ninja = PoeNinja(site=ladder_site.url, interval=0.4)
    character = CharacterRef(LEAGUE, ACCOUNT, NAME)
    ninja.build_code(character)
    ninja.build_code(character)
    first, second = ladder_site.requests[-2:]
    # The second is not sent before the interval after the first was answered; the clock of
    # this machine ticks every 16 ms.
    assert second.at - first.at >= 0.4 - 0.02


def test_failures_say_what_happened(ladder_site: LadderSite) -> None:
    ninja = PoeNinja(site=ladder_site.url, interval=0)
    with pytest.raises(LadderError) as raised:
        ninja.build_code(CharacterRef(LEAGUE, ACCOUNT, "NoSuchCharacter"))
    assert "answered 404" in str(raised.value)
    assert "character/Tester-0001/NoSuchCharacter" in str(raised.value)

    with pytest.raises(LadderError) as raised:
        ninja.build_code(CharacterRef(LEAGUE, ACCOUNT, NOT_A_CODE))
    assert "did not answer with a build code" in str(raised.value)

    nowhere = PoeNinja(site="http://127.0.0.1:9", interval=0, timeout=3)
    with pytest.raises(LadderError) as raised:
        nowhere.build_code(CharacterRef(LEAGUE, ACCOUNT, NAME))
    assert "could not be reached" in str(raised.value)
