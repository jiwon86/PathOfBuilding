"""Encode native PoB exports and decode them before choosing a game engine."""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from xml.etree import ElementTree

from pob_ai.games import GameId

from ._poe2_items import repair_item_headers

MAX_BUILD_INPUT_BYTES = 16 * 1024 * 1024


class BuildInputTooLarge(ValueError):
    """The supplied input or decoded XML exceeds its byte limit."""


class _BuildTree(ElementTree.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ValueError("PoB build XML cannot contain a document type declaration")


def encode_build(xml: str) -> str:
    """Encode saved PoB XML in the native padded, URL-safe share format."""
    compressed = zlib.compress(xml.encode("utf-8"), zlib.Z_BEST_COMPRESSION)
    return base64.urlsafe_b64encode(compressed).decode("ascii")


def extract_xml(text: str, *, code_only: bool = False) -> str:
    """입력 크기와 압축 형식을 검증해 파싱 전의 XML을 얻는다."""
    size = len(text)
    if size <= MAX_BUILD_INPUT_BYTES and not text.isascii():
        try:
            size = len(text.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise ValueError("PoB build input is not valid UTF-8 text") from exc
    if size > MAX_BUILD_INPUT_BYTES:
        raise BuildInputTooLarge(
            f"PoB build input exceeds {MAX_BUILD_INPUT_BYTES:,} bytes"
        )
    xml = text.strip().removeprefix("\ufeff").strip()
    if not xml:
        raise ValueError("expected PoB XML or a share code")
    if not code_only and xml.startswith("<"):
        return xml
    try:
        encoded = "".join(xml.split()).encode("ascii")
        compressed = base64.b64decode(
            encoded + b"=" * (-len(encoded) % 4), altchars=b"-_", validate=True
        )
        decoder = zlib.decompressobj()
        document = decoder.decompress(compressed, MAX_BUILD_INPUT_BYTES + 1)
    except (binascii.Error, UnicodeEncodeError, zlib.error) as exc:
        raise ValueError("invalid PoB share code") from exc
    if len(document) > MAX_BUILD_INPUT_BYTES:
        raise BuildInputTooLarge(
            f"PoB build XML exceeds {MAX_BUILD_INPUT_BYTES:,} bytes"
        )
    if not decoder.eof or decoder.unused_data:
        raise ValueError("incomplete or trailing data in PoB share code")
    try:
        return document.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("PoB share code does not contain UTF-8 XML") from exc


def _parse_xml(xml: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(
            xml, parser=ElementTree.XMLParser(target=_BuildTree())
        )
    except ElementTree.ParseError as exc:
        raise ValueError("invalid PoB build XML") from exc


def _normalize_items(xml: str, root: ElementTree.Element) -> str:
    if root.tag != "PathOfBuilding2" or not repair_item_headers(root):
        return xml
    return ElementTree.tostring(root, encoding="unicode")


def normalize_poe2_xml(xml: str) -> str:
    """저장된 세션과 엔진 직접 입력에도 외부 아이템 헤더 복구를 적용한다."""
    if not any(key in xml for key in ("Base ID:", "UniqueID:", "Rare Name Word IDs:")):
        return xml
    return _normalize_items(xml, _parse_xml(xml))


def decode_build(text: str) -> tuple[GameId, str]:
    """Return the game and XML of a native build or base64/zlib share code."""
    xml = extract_xml(text)
    root = _parse_xml(xml)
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
    # The root names the game. PoE1's versions have only ever been 2.6 and 3.x, so a version below 2
    # is PoE2's in a PoE1 document; PoE2's own versions are not judged here, as they go past 0.x
    # with 1.0 (Path of Building says whether it knows one when it loads the build).
    versions = [
        build.get("targetVersion"),
        *(s.get("treeVersion") for s in root.findall("Tree/Spec")),
    ]
    if game == "poe1":
        for version in versions:
            major = re.match(r"^(\d+)[._]\d+", version or "")
            if major and int(major[1]) < 2:
                raise ValueError(
                    f"version {version} conflicts with the {root.tag} document"
                )
    return game, _normalize_items(xml, root)
