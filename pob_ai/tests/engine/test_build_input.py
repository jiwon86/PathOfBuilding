import base64
import zlib

import pytest

from pob_ai.engine import build_input
from pob_ai.engine import decode_build


@pytest.mark.parametrize(
    ("root", "target", "tree", "game"),
    [
        ("PathOfBuilding", "3_0", "3_30", "poe1"),
        ("PathOfBuilding2", "0_1", "0_5", "poe2"),
        # PoE2's versions go past 0.x with 1.0; the root still names the game.
        ("PathOfBuilding2", "1_0", "1_0", "poe2"),
    ],
)
def test_detect_game_and_preserve_unicode_xml(
    root: str, target: str, tree: str, game: str
) -> None:
    xml = f'<{root}><Build targetVersion="{target}"/><Tree><Spec treeVersion="{tree}"/></Tree><Notes>번개</Notes></{root}>'
    code = base64.urlsafe_b64encode(zlib.compress(xml.encode())).decode().rstrip("=")
    assert decode_build("\ufeff" + xml) == (game, xml)
    assert decode_build("\n".join([code[:20], code[20:]])) == (game, xml)


def test_bad_or_inconsistent_build_is_rejected_before_starting_an_engine() -> None:
    # PoE1's versions have been 2.6 and 3.x: below 2, a version in a PoE1 document is PoE2's.
    for version in ("0_5", "1_0"):
        xml = f'<PathOfBuilding><Build targetVersion="3_0"/><Tree><Spec treeVersion="{version}"/></Tree></PathOfBuilding>'
        with pytest.raises(ValueError, match="conflicts"):
            decode_build(xml)
    with pytest.raises(ValueError, match="missing its Build"):
        decode_build("<PathOfBuilding/>")
    with pytest.raises(ValueError, match="document type"):
        decode_build(
            "<!DOCTYPE PathOfBuilding><PathOfBuilding><Build/></PathOfBuilding>"
        )
    packed = zlib.compress(b"<PathOfBuilding><Build/></PathOfBuilding>")
    for invalid in (packed[:-1], packed + b"extra"):
        with pytest.raises(ValueError, match="incomplete or trailing"):
            decode_build(base64.urlsafe_b64encode(invalid).decode())


def test_size_limit_applies_to_xml_inside_the_share_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    xml = "<PathOfBuilding><Build/><Notes>" + ("x" * 256) + "</Notes></PathOfBuilding>"
    code = base64.urlsafe_b64encode(zlib.compress(xml.encode())).decode()
    monkeypatch.setattr(build_input, "MAX_BUILD_INPUT_BYTES", 200)
    with pytest.raises(ValueError, match="exceeds"):
        decode_build(code)


def test_raw_xml_limit_counts_utf8_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    xml = "<PathOfBuilding><Build/><Notes>번개</Notes></PathOfBuilding>"
    size = len(xml.encode("utf-8"))
    monkeypatch.setattr(build_input, "MAX_BUILD_INPUT_BYTES", size)
    assert decode_build(xml) == ("poe1", xml)
    monkeypatch.setattr(build_input, "MAX_BUILD_INPUT_BYTES", size - 1)
    with pytest.raises(build_input.BuildInputTooLarge, match="exceeds"):
        decode_build(xml)
