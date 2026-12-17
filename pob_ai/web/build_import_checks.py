"""빌드 가져오기 XML에서 Path of Building이 조용히 버릴 손상을 PoB에 넘기기 전에 찾아 거절한다."""

from __future__ import annotations

from xml.etree import ElementTree

from .pobbin import WebInputError

FLATTENED_ITEMS_CODE = "build_item_text_flattened"


def count_flattened_items(xml_text: str) -> tuple[int, int]:
    """(줄바꿈이 사라진 아이템 수, 전체 아이템 수)를 센다.

    decode_build를 통과한 XML(문서 형식 선언 없음)을 받는다. PoB 아이템 텍스트는
    선택적인 "Item Class:" 줄과 "Rarity:" 줄 다음에 이름과 베이스가 온다.
    이 헤더와 본문이 한 줄로 합쳐지면 PoB가 베이스 줄을 찾지 못해 아이템을 버린다.
    """
    items = ElementTree.fromstring(xml_text).find("Items")
    if items is None:
        return 0, 0
    entries = items.findall("Item")
    flattened = 0
    for item in entries:
        text = (item.text or "").strip()
        if (
            text.startswith(("Rarity:", "Item Class:"))
            and "\n" not in text
            and "\r" not in text
        ):
            flattened += 1
    return flattened, len(entries)


def ensure_item_lines_intact(xml_text: str) -> None:
    """아이템 줄바꿈이 사라진 XML은 아이템을 잃은 채 열지 않고 400으로 거절한다."""
    flattened, total = count_flattened_items(xml_text)
    if flattened:
        raise WebInputError(
            f"빌드 XML의 아이템 {total}개 중 {flattened}개에서 줄바꿈이 사라져 "
            "Path of Building이 읽을 수 없습니다. 한 줄 입력칸에 XML을 붙여넣으면 줄바꿈이 "
            "공백으로 바뀝니다. PoB 공유 코드를 붙여넣거나 XML 파일을 첨부해 주세요.",
            code=FLATTENED_ITEMS_CODE,
        )
