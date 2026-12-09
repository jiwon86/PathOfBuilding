"""Decode a user-supplied PoB build before choosing which game's engine to start."""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from xml.etree import ElementTree

from pob_ai.games import GameId

_MAX_XML = 16 * 1024 * 1024


class _BuildTree(ElementTree.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ValueError("PoB build XML cannot contain a document type declaration")


def decode_build(text: str) -> tuple[GameId, str]:
    """Return the game and XML of a native build or base64/zlib share code."""
    if len(text) > _MAX_XML:
        raise ValueError("PoB build input exceeds 16 MiB")
    xml = text.strip().removeprefix("\ufeff").strip()
    if not xml:
        raise ValueError("expected PoB XML or a share code")
    if xml.startswith("<"):
        if len(xml.encode("utf-8")) > _MAX_XML:
            raise ValueError("PoB build XML exceeds 16 MiB")
    else:
        try:
            encoded = "".join(xml.split()).encode("ascii")
            compressed = base64.b64decode(
                encoded + b"=" * (-len(encoded) % 4), altchars=b"-_", validate=True
            )
            decoder = zlib.decompressobj()
            document = decoder.decompress(compressed, _MAX_XML + 1)
        except (binascii.Error, UnicodeEncodeError, zlib.error) as exc:
            raise ValueError("invalid PoB share code") from exc
        if len(document) > _MAX_XML:
            raise ValueError("PoB build XML exceeds 16 MiB")
        if not decoder.eof or decoder.unused_data:
            raise ValueError("incomplete or trailing data in PoB share code")
        try:
            xml = document.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("PoB share code does not contain UTF-8 XML") from exc

    try:
        root = ElementTree.fromstring(
            xml, parser=ElementTree.XMLParser(target=_BuildTree())
        )
    except ElementTree.ParseError as exc:
        raise ValueError("invalid PoB build XML") from exc
    game: GameId
    if root.tag == "PathOfBuilding":
        game = "poe1"
    elif root.tag == "PathOfBuilding2":
        game = "poe2"
    else:
        raise ValueError("expected a PathOfBuilding or PathOfBuilding2 document")
    build = root.find("Build")
    if build is None:
        raise ValueError("PoB document is missing its Build element")
    versions = [
        build.get("targetVersion"),
        *(s.get("treeVersion") for s in root.findall("Tree/Spec")),
    ]
    for version in versions:
        if version and (major := re.match(r"^(\d+)[._]\d+", version)):
            if (major[1] == "0") != (game == "poe2"):
                raise ValueError(
                    f"version {version} conflicts with the {root.tag} document"
                )
    return game, xml
