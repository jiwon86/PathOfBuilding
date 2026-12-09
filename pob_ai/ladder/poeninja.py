"""poe.ninja as a source of real characters.

Every character page of poe.ninja's build section carries a link for Path of Building
(``pob://poeninja/overview/code?account=...``). Path of Building turns such a link into a download
of the character's build code (``src/Modules/BuildSiteTools.lua``), and that download is all this
module asks poe.ninja for: one character at a time, by the address of its page.

Which characters there are is not asked. poe.ninja's build search answers browsers only, so its
pages are for a person, or a model with a browser, to pick characters from.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from pob_ai.games import GameId

from .errors import LadderError

#: Seconds between two requests, so that a handful of characters is no burden on the site.
REQUEST_INTERVAL = 2.0
SITE = "https://poe.ninja"
_HOSTS = ("poe.ninja", "www.poe.ninja")
_PAGE = re.compile(
    r"^/(?P<game>poe[12])/builds/(?P<league>[^/]+)/character/(?P<account>[^/]+)/(?P<name>[^/]+)/?$"
)
_USER_AGENT = "pob-ai (Path of Building fork; imports single characters)"
# A build code is URL-safe base64.
_CODE = re.compile(r"^[A-Za-z0-9_-]+=*$")


def _quoted(part: str) -> str:
    return urllib.parse.quote(part, safe="")


@dataclass(frozen=True)
class CharacterRef:
    """A character as poe.ninja addresses it: the league of its ladder, the account and the name."""

    league: str
    account: str
    name: str
    game: GameId = "poe1"

    @property
    def url(self) -> str:
        """The address of the character's page."""
        return (
            f"{SITE}/{self.game}/builds/{_quoted(self.league)}/character/"
            f"{_quoted(self.account)}/{_quoted(self.name)}"
        )


def parse_character_url(url: str) -> CharacterRef:
    """The character a page address of poe.ninja's build section is about."""
    parts = urllib.parse.urlsplit(url.strip())
    match = _PAGE.match(parts.path) if parts.hostname in _HOSTS else None
    if match is None:
        raise LadderError(
            f"'{url}' is not the address of a character page; those look like "
            f"{SITE}/poe1/builds/<league>/character/<account>/<name>"
        )
    return CharacterRef(
        urllib.parse.unquote(match["league"]),
        urllib.parse.unquote(match["account"]),
        urllib.parse.unquote(match["name"]),
        "poe2" if match["game"] == "poe2" else "poe1",
    )


class PoeNinja:
    """Downloads the build codes of characters, one request every ``interval`` seconds at most."""

    def __init__(
        self,
        site: str = SITE,
        interval: float = REQUEST_INTERVAL,
        timeout: float = 30.0,
    ) -> None:
        self._site = site.rstrip("/")
        self._interval = interval
        self._timeout = timeout
        self._last_request: float | None = None

    def build_code(self, character: CharacterRef) -> str:
        """The character's build code, as the link for Path of Building on its page gives it."""
        if character.game == "poe2":
            raise LadderError(
                "poe.ninja's PoE2 character API is private. Import an exported build "
                "with 'python -m pob_ai.ladder --game poe2 import <page-url> <code-file>'."
            )
        query = urllib.parse.urlencode(
            {
                "account": character.account,
                "name": character.name,
                "overview": character.league,
                "type": "exp",
            }
        )
        request = urllib.request.Request(
            f"{self._site}/poe1/pob/raw/overview/code?{query}",
            headers={"User-Agent": _USER_AGENT},
        )
        self._wait_for_the_interval()
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            raise LadderError(
                f"poe.ninja answered {error.code} for {character.url}; the character may have "
                "left the ladder snapshot, or the address is not exact"
            ) from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise LadderError(f"poe.ninja could not be reached: {error}") from error
        finally:
            # The interval runs from the end of one request to the start of the next.
            self._last_request = time.monotonic()
        code = body.decode("ascii", errors="replace").strip()
        if not _CODE.match(code):
            raise LadderError(
                f"poe.ninja did not answer with a build code for {character.url}; "
                f"the answer begins {code[:60]!r}"
            )
        return code

    def _wait_for_the_interval(self) -> None:
        if self._last_request is None:
            return
        remaining = self._interval - (time.monotonic() - self._last_request)
        if remaining > 0:
            time.sleep(remaining)
