"""탐색 도구를 조합할 때 반복되는 입력 형식을 로컬 JSON Schema 참조로 공유한다."""

from collections.abc import Iterator
from typing import Any


def _structure(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _structure(item)
            for key, item in value.items()
            if key not in ("description", "default")
        }
    if isinstance(value, list):
        return [_structure(item) for item in value]
    return value


def _objects(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from _objects(child)


def compound_search_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """기본 탐색 도구가 설명하는 옵션을 같은 제약으로 포함하는 독립 스키마."""
    root = _structure(schema)
    properties = root["properties"]
    if "variants" in properties:
        # 긴 매트릭스에서는 같은 형식의 선택 옵션 이름을 한 번씩만 발행한다.
        patterns = {}
        for example in ("endgame", "keep_gems"):
            shape = properties[example]
            names = [name for name, field in properties.items() if field == shape]
            patterns[r"^(?:" + "|".join(names) + r")(?![\s\S])"] = shape
            for name in names:
                del properties[name]
        root["patternProperties"] = patterns

    # 재사용되는 정의는 처음 쓰인 위치에 두므로 각 도구를 단독으로 검증할 수 있다.
    shared = {
        "gear": "core_items",
        "limits": "require",
        "names": "pinned_slots",
        "config": "combat_config",
        "affixes": "prefixes",
        "strings": "without",
        "weight": "defence_weight",
    }
    for anchor, field in shared.items():
        shape = next(
            (
                node["properties"][field]
                for node in _objects(root)
                if field in node.get("properties", {})
            ),
            None,
        )
        if shape is not None:
            _share(root, anchor, shape)
    _share(root, "name", {"type": "string", "minLength": 1})
    _share(root, "positive", {"type": "integer", "minimum": 1})
    return root


def _share(root: dict[str, Any], anchor: str, shape: dict[str, Any]) -> None:
    matches = [node for node in _objects(root) if node == shape]
    if len(matches) < 2:
        return
    matches[0]["$anchor"] = anchor
    for node in matches[1:]:
        node.clear()
        node["$ref"] = "#" + anchor
