"""두 게임의 정적 DB를 검색해 가이드 본문에 넣을 수 있는 링크 후보를 돌려준다."""

from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pob_ai.games import GameId

from .guide_client import GuideError, get_public_json
from .toolbox import ToolError
from .tools.common import GAME_PROPERTY, schema

if TYPE_CHECKING:
    from pob_ai.web.i18n_bundle import I18nBundle

_SECTIONS = {
    "item": "items",
    "gem": "gems",
    "socketable": "socketables",
    "passive": "nodes",
}
_LANGUAGES: tuple[Literal["ko", "ja"], ...] = ("ko", "ja")
ENTITIES_SCHEMA = schema(
    {
        "game": GAME_PROPERTY,
        "query": {
            "type": "string",
            "minLength": 1,
            "maxLength": 160,
            "description": "Entity name in English, Korean or Japanese.",
        },
        "kind": {"type": "string", "enum": list(_SECTIONS)},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
    },
    ["query"],
)


@lru_cache(maxsize=1)
def _bundle(directory: Path) -> I18nBundle:
    from pob_ai.web.i18n_bundle import I18nBundle

    return I18nBundle(directory)


def _dictionaries(
    game: GameId, version: str, warnings: list[str]
) -> dict[str, dict[str, Any]]:
    from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundleError

    # 설치된 사전이 부분적으로 누락되거나 손상됐을 때 다른 릴리스와 섞지 않는다.
    installed = (DEFAULT_BUNDLE_DIR / "manifest.json").is_file()
    dictionaries: dict[str, dict[str, Any]] = {}
    for lang in _LANGUAGES:
        try:
            data = (
                json.loads(_bundle(DEFAULT_BUNDLE_DIR).body(game, lang))
                if installed
                else get_public_json(f"/api/i18n/{game}/{lang}")
            )
        except (KeyError, I18nBundleError, GuideError) as exc:
            warnings.append(
                f"{lang} 사전 조회 실패({type(exc).__name__}). 번역 검색이 제한됩니다."
            )
            continue
        # 실시간 한국어 사전은 트리 버전을 제공하지 않는다. 노드의 영문명도 대조한다.
        live_ko = not installed and lang == "ko" and "treeVersion" not in data
        if (
            data.get("game") != game
            or data.get("lang") != lang
            or (not live_ko and data.get("treeVersion") != version)
            or not all(
                isinstance(data.get(key), dict)
                for key in ("items", "gems", "nodeNames", "nodesById")
            )
        ):
            warnings.append(
                f"{lang} 사전의 게임, 트리 버전 또는 형식이 맞지 않아 제외했습니다."
            )
            continue
        dictionaries[lang] = data
    return dictionaries


def _translation(row: dict[str, Any], kind: str, data: dict[str, Any]) -> str | None:
    name = row["name"].strip()
    if kind == "passive":
        node = data["nodesById"].get(str(row["id"]))
        if isinstance(node, dict) and node.get("en") == name:
            return node.get("name")
        return data["nodeNames"].get(name)
    if kind == "gem":
        # PoE 1 보조 젬의 DB 이름에는 사전의 Support 접미사가 생략될 수 있다.
        gems = data["gems"]
        return gems.get(name) or (
            gems.get(f"{name} Support") if row.get("support") else None
        )
    return data["items"].get(name)


def _score(query: str, key: str) -> int:
    if query == key:
        return 100
    if query in key:
        return 70 + 30 * len(query) // len(key)
    if len(query) < 3:
        return 0
    matcher = SequenceMatcher(None, query, key)
    if matcher.real_quick_ratio() < 0.74 or matcher.quick_ratio() < 0.74:
        return 0
    score = int(matcher.ratio() * 100)
    return score if score >= 74 else 0


def _catalogue(
    game: GameId, kind_filter: str | None
) -> tuple[str, str, dict[str, list[dict[str, Any]]]]:
    from pob_ai.web.db_store import DbStore, DbUnavailableError
    from pob_ai.web.guides_store import TREE_VERSION_RE

    db = DbStore()
    local = db.has_game(game)
    groups: dict[str, Any] = {}
    version = None
    try:
        if kind_filter != "passive":
            index = (
                json.loads(db.get_index_blob(game).raw)
                if local
                else get_public_json(f"/api/db/{game}/index")
            )
            if (
                not isinstance(index, dict)
                or index.get("game") != game
                or not isinstance(index.get("treeVersion"), str)
            ):
                raise ToolError(f"{game} DB 인덱스가 올바르지 않습니다.")
            version = index.get("treeVersion")
            for kind, section in _SECTIONS.items():
                if kind != "passive" and kind_filter in (None, kind):
                    groups[kind] = index.get(section)
        if kind_filter in (None, "passive"):
            if local:
                tree = db.get_tree_layout_data(game, expected_version=version)
                if tree is None:
                    raise ToolError(f"{game} 로컬 트리 레이아웃을 확인할 수 없습니다.")
                version, layout = tree
            else:
                layout = get_public_json(f"/api/games/{game}/tree-layout")
                version = version or layout.get("treeVersion")
            if layout.get("game") != game or layout.get("treeVersion") != version:
                raise ToolError(f"{game} DB와 트리 레이아웃 버전이 일치하지 않습니다.")
            groups["passive"] = layout.get("nodes")
    except (DbUnavailableError, json.JSONDecodeError) as exc:
        raise ToolError(f"{game} 로컬 DB 인덱스를 읽지 못했습니다. {exc}") from exc
    if not isinstance(version, str) or not TREE_VERSION_RE.fullmatch(version):
        raise ToolError(f"{game} 트리 버전을 확인할 수 없습니다.")
    for kind, rows in groups.items():
        if not isinstance(rows, list):
            raise ToolError(f"{game} DB의 {kind} 목록이 올바르지 않습니다.")
    return "local" if local else "public", version, groups


def resolve_guide_entities(arguments: dict[str, Any]) -> dict[str, Any]:
    """현재 게임·트리에서 확인한 대상만 링크하며, 동명 후보는 개별 ID로 구분한다."""
    # 다른 에이전트 도구는 웹 서버 의존성 없이도 불러올 수 있어야 한다.
    try:
        from pob_ai.web.db_store import VALID_DB_ID
        from pob_ai.web.locales.ja import normalize_search
    except ModuleNotFoundError as exc:
        if exc.name not in {"starlette", "httpx", "lupa", "PIL", "zstandard"}:
            raise
        raise ToolError(
            "가이드 DB 검색에는 pob_ai/web/requirements.txt 설치가 필요합니다."
        ) from exc

    def key(text: str) -> str:
        return "".join(c for c in normalize_search(text) if c.isalnum())

    query = arguments["query"].strip()
    wanted = key(query)
    if not wanted:
        raise ToolError("검색할 이름에 문자나 숫자를 포함하세요.")
    game: GameId = arguments.get("game", "poe1")
    source, version, groups = _catalogue(game, arguments.get("kind"))
    warnings: list[str] = []
    dictionaries = _dictionaries(game, version, warnings)
    matches = []
    for kind, rows in groups.items():
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                raise ToolError(f"{game} DB의 {kind} 이름을 확인할 수 없습니다.")
            identifier = row.get("id")
            if kind == "passive":
                if row.get("type") == "OnlyImage":
                    continue
                if type(identifier) is not int or identifier < 0:
                    raise ToolError(f"{game} 패시브 ID가 올바르지 않습니다.")
                target = f"{identifier}@{version}"
            elif isinstance(identifier, str) and VALID_DB_ID.fullmatch(identifier):
                target = identifier
            else:
                raise ToolError(f"{game} DB의 {kind} ID가 올바르지 않습니다.")
            labels = {"name": row["name"].strip()}
            for lang in _LANGUAGES:
                field = "name" + lang.title()
                label = row.get(field)
                if not label and lang in dictionaries:
                    label = _translation(row, kind, dictionaries[lang])
                if isinstance(label, str) and label:
                    labels[field] = label
            score = max(_score(wanted, key(label)) for label in labels.values())
            if score:
                matches.append(
                    {
                        "kind": kind,
                        "id": identifier,
                        **labels,
                        "token": f"[[{kind}:{target}]]",
                        "score": score,
                        **{
                            k: row[k]
                            for k in ("type", "ascendancy", "baseName", "support")
                            if row.get(k) is not None
                        },
                    }
                )
    matches.sort(key=lambda m: (-m["score"], m["name"], m["token"]))
    if not matches:
        status = "not_found"
    elif len(matches) > 1 and matches[0]["score"] == matches[1]["score"]:
        status = "ambiguous"
    else:
        status = "exact" if matches[0]["score"] == 100 else "candidates"
    return {
        "game": game,
        "query": query,
        "treeVersion": version,
        "source": source,
        "status": status,
        "total": len(matches),
        "matches": matches[: arguments.get("limit", 5)],
        "warnings": warnings,
    }
