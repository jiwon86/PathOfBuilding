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
        for example in ("endgame", "keep_gems", "workers"):
            shape = properties[example]
            names = [name for name, field in properties.items() if field == shape]
            patterns[r"^(?:" + "|".join(names) + r")(?![\s\S])"] = shape
            for name in names:
                del properties[name]
        root["patternProperties"] = patterns

    # 재사용되는 정의는 처음 쓰인 위치에 두므로 각 도구를 단독으로 검증할 수 있다.
    shared = {
        "g": "core_items",
        "r": "require",
        "n": "pinned_slots",
        "c": "combat_config",
        "a": "prefixes",
        "s": "without",
        "w": "defence_weight",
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
    # 목표는 한 축 이상이 필요하다. 선택적 첫 라운드의 가중치는 빈 맵도 허용한다.
    axes = next(
        (
            node["properties"]["stack_stats"]
            for node in _objects(root)
            if "stack_stats" in node.get("properties", {})
        ),
        None,
    )
    if axes is not None:
        maximize = root["properties"]["goal"]["properties"]["maximize"]
        if maximize == {**axes, "minProperties": 1}:
            axes["$anchor"] = "x"
            maximize.clear()
            maximize.update({"$ref": "#x", "minProperties": 1})
    if "variants" in properties:
        names = properties["pinned_slots"]
        ascendancies = properties["ascendancies"]
        if ascendancies == {
            **{k: v for k, v in names.items() if k != "$anchor"},
            "minItems": 1,
        }:
            properties["ascendancies"] = {"$ref": "#n", "minItems": 1}
    _share(root, "v", {"type": "string", "minLength": 1})
    _share(root, "p", {"type": "integer", "minimum": 1})
    for node in _objects(root):
        if set(node) == {"type", "minimum", "maximum"} and node["type"] == "integer":
            lo, hi = node["minimum"], node["maximum"]
            if hi - lo < 10:
                node.clear()
                node["enum"] = list(range(lo, hi + 1))
    return root


def _share(root: dict[str, Any], anchor: str, shape: dict[str, Any]) -> None:
    matches = [node for node in _objects(root) if node == shape]
    if len(matches) < 2:
        return
    matches[0]["$anchor"] = anchor
    for node in matches[1:]:
        node.clear()
        node["$ref"] = "#" + anchor
