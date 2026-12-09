"""Starlette 기반 웹 PoB와 빌드 추천 REST/SSE 서버."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from pob_ai.diagnose import diagnose
from pob_ai.engine import Engine, EngineCommandError, EngineError
from pob_ai.games import GameId, GameSelection
from pob_ai.improve import RECOMMEND_DIRECTIONS
from pob_ai.ladder.economy import PriceTable
from pob_ai.ladder.errors import LadderError

from .combat_presets import combat_preset
from .config_i18n import config_translations
from .config_korean_tooltip_templates import korean_config_tooltip
from .item_assets import (
    InvalidItemAssetPath,
    ItemAssetNotFound,
    ItemAssets,
    ItemAssetUnavailable,
)
from .jobs import RecommendJobManager
from .keywords import KeywordCatalog, KeywordsUnavailableError
from .localization import LocalizationCatalog, LocalizationUnavailableError
from .localization_mt import (
    TranslationBusyError,
    TranslationError,
    TranslationInputError,
    translate_texts,
)
from .pobbin import WebInputError, decode_pob_input, fetch_pobbin_code
from .sessions import WebSession, WebSessionManager, _clean_json, has_poe2_checkout
from .sin_advisor import advise, read_question
from .sin_character_catalog import CharacterLexicon
from .tree_delta import node_delta

DEFAULT_UI_DIST = Path(__file__).resolve().parent / "ui" / "dist"
_LOG = logging.getLogger(__name__)
_MAX_TRANSLATION_BODY_BYTES = 24 * 1024
_MAX_ADVISOR_BODY_BYTES = 16 * 1024


def _error_response(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def _engine_error_response(exc: EngineCommandError, status_code: int = 400) -> JSONResponse:
    body: dict[str, Any] = {"error": exc.message, "code": exc.code}
    if exc.details is not None:
        body["details"] = exc.details
    return JSONResponse(body, status_code=status_code)


def _parse_game(raw: Any, *, allow_auto: bool = False) -> GameSelection:
    val = str(raw or ("auto" if allow_auto else "poe1")).lower()
    allowed = ("auto", "poe1", "poe2") if allow_auto else ("poe1", "poe2")
    if val not in allowed:
        raise WebInputError(f"유효하지 않은 game 값입니다: {raw!r}")
    return val  # type: ignore[return-value]


def _parse_price_table(
    body: dict[str, Any], *, game: GameId
) -> PriceTable | None:
    """요청 본문의 `pricesData` 또는 `pricesPath`를 PriceTable로 검증·로드한다."""
    prices_data = body.get("pricesData")
    prices_path = body.get("pricesPath")
    if prices_data is not None:
        if not isinstance(prices_data, dict):
            raise WebInputError("pricesData는 시세 스냅샷 JSON 객체여야 합니다")
        if "league" not in prices_data or "categories" not in prices_data:
            raise WebInputError("시세 스냅샷 JSON에 league와 categories 필드가 필요합니다")
        snap_game = prices_data.get("game", game)
        if snap_game != game:
            raise WebInputError(
                f"시세 스냅샷 게임({snap_game})과 빌드 게임({game})이 일치하지 않습니다"
            )
        return PriceTable(
            prices_data["league"], prices_data["categories"], game=snap_game
        )
    if prices_path:
        table = PriceTable.load(str(prices_path))
        if table.game != game:
            raise WebInputError(
                f"시세 스냅샷 게임({table.game})과 빌드 게임({game})이 일치하지 않습니다"
            )
        return table
    return None


def create_app(
    *,
    ui_dist_dir: Path | None = None,
    max_sessions: int = 3,
    engine_factory: Callable[[GameId], Engine] | None = None,
    recommender: Callable[..., dict[str, Any]] | None = None,
    localization: LocalizationCatalog | None = None,
    item_assets: ItemAssets | None = None,
    keywords: KeywordCatalog | None = None,
) -> Starlette:
    """웹 PoB ASGI 애플리케이션을 생성한다."""
    artwork = item_assets if item_assets is not None else ItemAssets()
    sessions = WebSessionManager(
        max_sessions=max_sessions, engine_factory=engine_factory, item_assets=artwork
    )
    jobs = RecommendJobManager(
        engine_factory=engine_factory,
        recommender=recommender,
        before_spawn=lambda: sessions.release_worker_slot(reserve=1),
    )
    localization = localization if localization is not None else LocalizationCatalog()
    keywords = keywords if keywords is not None else KeywordCatalog()
    dist = ui_dist_dir or DEFAULT_UI_DIST

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        try:
            yield
        finally:
            sessions.close_all()

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "ok": True,
                "games": {"poe1": True, "poe2": has_poe2_checkout()},
            }
        )

    async def game_dictionary(
        request: Request, catalog: KeywordCatalog | LocalizationCatalog
    ) -> JSONResponse:
        game = request.path_params["game"]
        if game not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        refresh = request.query_params.get("refresh", "0")
        if refresh not in ("0", "1"):
            return _error_response("refresh는 0 또는 1이어야 합니다")
        try:
            dictionary = await asyncio.to_thread(
                catalog.get, game, refresh=refresh == "1"
            )
        except (KeywordsUnavailableError, LocalizationUnavailableError) as exc:
            return _error_response(str(exc), 502)
        return JSONResponse(dictionary, headers={"Cache-Control": "no-store"})

    async def korean_dictionary_ep(request: Request) -> JSONResponse:
        return await game_dictionary(request, localization)

    async def keywords_ep(request: Request) -> JSONResponse:
        return await game_dictionary(request, keywords)

    async def config_i18n_ep(request: Request) -> JSONResponse:
        game = request.path_params["game"]
        if game not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        refresh = request.query_params.get("refresh", "0")
        if refresh not in ("0", "1"):
            return _error_response("refresh는 0 또는 1이어야 합니다")

        # Authored configuration text is available offline. The two dictionaries
        # enrich it with game terms; report any source that could not be loaded.
        def terms(catalog: LocalizationCatalog | KeywordCatalog) -> dict[str, Any]:
            try:
                return catalog.get(game, refresh=refresh == "1")
            except (LocalizationUnavailableError, KeywordsUnavailableError) as exc:
                return {"game": game, "unavailableSources": [str(exc)]}

        try:
            options, names, mechanics = await asyncio.gather(
                asyncio.to_thread(sessions.get_config_options, game),
                asyncio.to_thread(terms, localization),
                asyncio.to_thread(terms, keywords),
            )
            pack = await asyncio.to_thread(
                config_translations, game, options, names, mechanics
            )
        except EngineError as exc:
            return _error_response(str(exc), 400)
        unavailable = [
            *names.get("unavailableSources", ()),
            *mechanics.get("unavailableSources", ()),
        ]
        return JSONResponse(
            {**pack, "unavailableSources": list(dict.fromkeys(unavailable))},
            headers={"Cache-Control": "no-cache", "ETag": f'"{pack["fingerprint"]}"'},
        )

    async def translate_ep(request: Request) -> JSONResponse:
        media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if media_type != "application/json":
            return _error_response("번역 요청은 application/json이어야 합니다", 415)
        received = bytearray()
        try:
            async for chunk in request.stream():
                if len(received) + len(chunk) > _MAX_TRANSLATION_BODY_BYTES:
                    return _error_response("번역 요청 본문이 너무 큽니다", 413)
                received.extend(chunk)
            body = json.loads(received)
        except (ValueError, RecursionError, ClientDisconnect):
            return _error_response("번역 요청 본문은 JSON 객체여야 합니다")
        if not isinstance(body, dict):
            return _error_response("번역 요청 본문은 JSON 객체여야 합니다")
        if body.get("game") not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        texts = body.get("texts")
        if not isinstance(texts, list):
            return _error_response("texts는 번역할 문장의 배열이어야 합니다")
        try:
            translations = await asyncio.to_thread(
                translate_texts, texts, cache_path=localization.translation_cache
            )
        except TranslationInputError as exc:
            return _error_response(str(exc))
        except TranslationBusyError as exc:
            return _error_response(str(exc), 503)
        except TranslationError as exc:
            return _error_response(str(exc), 502)
        return JSONResponse(
            {"translations": translations, "source": "mt-google"},
            headers={"Cache-Control": "no-store"},
        )

    async def list_sessions_ep(_request: Request) -> JSONResponse:
        rows = await asyncio.to_thread(sessions.list_sessions)
        return JSONResponse({"sessions": rows})

    async def get_catalogue_ep(request: Request) -> JSONResponse:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            data = await asyncio.to_thread(sessions.get_catalogue, game)  # type: ignore[arg-type]
            return JSONResponse(_clean_json(data))
        except (WebInputError, EngineError) as exc:
            return _error_response(str(exc), 400)

    async def get_game_tree_layout_ep(request: Request) -> JSONResponse:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            layout = await asyncio.to_thread(sessions.get_base_tree_layout, game)  # type: ignore[arg-type]
            return JSONResponse(_clean_json(layout))
        except (WebInputError, EngineError) as exc:
            return _error_response(str(exc), 400)

    async def get_tree_asset_manifest_ep(request: Request) -> JSONResponse:
        try:
            from .tree_assets import (
                TreeAssetError,
                TreeAssetVersionChanged,
                get_tree_asset_manifest,
            )

            game = _parse_game(request.path_params["game"], allow_auto=False)
            tree_version = request.path_params["tree_version"]
            manifest = await asyncio.to_thread(
                get_tree_asset_manifest, game, tree_version  # type: ignore[arg-type]
            )
            return JSONResponse(
                _clean_json(manifest),
                headers={"Cache-Control": "no-cache"},
            )
        except WebInputError as exc:
            return _error_response(str(exc), 400)
        except FileNotFoundError as exc:
            return _error_response(str(exc), 404)
        except TreeAssetVersionChanged as exc:
            return _error_response(str(exc), 409)
        except TreeAssetError as exc:
            return _error_response(str(exc), 500)

    async def get_tree_asset_sheet_ep(request: Request) -> Response:
        try:
            from .tree_assets import (
                TreeAssetError,
                TreeAssetVersionChanged,
                get_tree_asset_sheet,
            )

            game = _parse_game(request.path_params["game"], allow_auto=False)
            tree_version = request.path_params["tree_version"]
            name = request.path_params["name"]
            token = request.query_params.get("v")
            sheet_path = await asyncio.to_thread(
                get_tree_asset_sheet,
                game,  # type: ignore[arg-type]
                tree_version,
                name,
                version_token=token,
            )
            media_type = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".webp": "image/webp",
            }[sheet_path.suffix.lower()]
            return FileResponse(
                sheet_path,
                media_type=media_type,
                headers={
                    "Cache-Control": "public, max-age=86400, immutable"
                    if token
                    else "no-cache"
                },
            )
        except WebInputError as exc:
            return _error_response(str(exc), 400)
        except FileNotFoundError as exc:
            return _error_response(str(exc), 404)
        except TreeAssetVersionChanged as exc:
            return _error_response(str(exc), 409)
        except TreeAssetError as exc:
            return _error_response(str(exc), 500)

    async def import_session_ep(request: Request) -> JSONResponse:
        try:
            content_type = request.headers.get("content-type", "")
            raw_text: str | None = None
            url: str | None = None
            game_hint: GameSelection = "auto"
            build_name = "Imported Build"

            if "multipart/form-data" in content_type:
                form = await request.form()
                game_hint = _parse_game(form.get("game", "auto"), allow_auto=True)
                name_field = form.get("name")
                if isinstance(name_field, str) and name_field.strip():
                    build_name = name_field.strip()
                upload = form.get("file")
                if isinstance(upload, UploadFile):
                    blob = await upload.read()
                    raw_text = blob.decode("utf-8", errors="replace")
                    if build_name == "Imported Build" and upload.filename:
                        build_name = Path(upload.filename).stem
                elif isinstance(form.get("code"), str):
                    raw_text = str(form.get("code"))
                elif isinstance(form.get("xml"), str):
                    raw_text = str(form.get("xml"))
                elif isinstance(form.get("url"), str):
                    url = str(form.get("url"))
            else:
                body = await request.json()
                game_hint = _parse_game(body.get("game", "auto"), allow_auto=True)
                if body.get("name"):
                    build_name = str(body["name"]).strip() or build_name
                raw_text = body.get("xml") or body.get("code")
                url = body.get("url")

            if url and not raw_text:
                raw_text = await fetch_pobbin_code(url)
            if not raw_text:
                raise WebInputError("PoB 공유코드, XML, 파일 또는 pobb.in URL 중 하나를 입력하세요")

            detected_game, xml_text = decode_pob_input(raw_text, game=game_hint)
            session = await asyncio.to_thread(
                sessions.create_from_xml, xml_text, game=detected_game, name=build_name
            )
            state = await asyncio.to_thread(sessions.snapshot_state, session)
            return JSONResponse(state, status_code=201)
        except (WebInputError, EngineError, KeyError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def new_session_ep(request: Request) -> JSONResponse:
        try:
            body = await request.json() if (await request.body()) else {}
            game = _parse_game(body.get("game", "poe1"), allow_auto=False)
            default_class = "Sorceress" if game == "poe2" else "Scion"
            raw_main = body.get("mainSkill")
            session = await asyncio.to_thread(
                sessions.create_new,
                game=game,  # type: ignore[arg-type]
                class_name=str(body.get("className") or default_class),
                ascendancy=str(body.get("ascendancy", "None")),
                level=int(body.get("level", 90)),
                main_skill=dict(raw_main) if isinstance(raw_main, dict) else None,
                other_skills=list(body.get("otherSkills") or []),
                bloodline=body.get("bloodline"),
                name=str(body.get("name") or f"New {game.upper()} Build"),
            )
            state = await asyncio.to_thread(sessions.snapshot_state, session)
            return JSONResponse(state, status_code=201)
        except (WebInputError, EngineError, KeyError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def get_session_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            state = await asyncio.to_thread(sessions.snapshot_state, session)
            return JSONResponse(state)
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineError as exc:
            return _error_response(str(exc), 400)

    async def delete_session_ep(request: Request) -> JSONResponse:
        closed = await asyncio.to_thread(
            sessions.close_session, request.path_params["sid"]
        )
        if not closed:
            return _error_response("세션을 찾을 수 없습니다", 404)
        return JSONResponse({"deleted": True})

    async def export_session_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    code = engine.export_code().strip()
                    xml = engine.save_xml()
                    summary = engine.summary()
                    safe_name = (
                        "".join(
                            ch if ch.isalnum() or ch in ("-", "_") else "_"
                            for ch in str(summary.get("name", session.name))
                        ).strip("_")
                        or "pob_build"
                    )
                    return {
                        "game": session.game,
                        "code": code,
                        "xml": xml,
                        "filename": f"{safe_name}.xml",
                    }

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineError as exc:
            return _error_response(str(exc), 400)

    async def get_session_tree_layout_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            inc_dyn = request.query_params.get("include_dynamic", "false").lower() == "true"
            layout = await asyncio.to_thread(
                sessions.get_session_tree_layout, session, include_dynamic=inc_dyn
            )
            return JSONResponse(_clean_json(layout))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineError as exc:
            return _error_response(str(exc), 400)

    async def patch_character_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()
            if not isinstance(body, dict):
                raise WebInputError("캐릭터 변경 요청 본문은 JSON 객체여야 합니다")
            name = None
            if "name" in body:
                raw_name = body["name"]
                if not isinstance(raw_name, str) or not raw_name.strip() or any(
                    ord(char) < 32 or ord(char) == 127 for char in raw_name
                ):
                    raise WebInputError("빌드명은 비어 있지 않은 한 줄의 문자열이어야 합니다")
                name = raw_name.strip()

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as e:
                    if "className" in body or "ascendancy" in body or "bloodline" in body:
                        cur = e.summary()
                        next_class = str(body.get("className", cur["className"]))
                        if "ascendancy" in body:
                            next_asc = str(body["ascendancy"] or "None")
                        elif next_class != cur["className"]:
                            # 직업이 바뀌고 전직 미지정 시 이전 직업 전직이 남지 않도록 초기화
                            next_asc = "None"
                        else:
                            next_asc = str(cur.get("ascendClassName") or "None")
                        if "bloodline" in body:
                            next_bloodline = body["bloodline"] or "None"
                        elif e.profile.has_bloodline:
                            next_bloodline = cur.get("secondaryAscendClassName")
                        else:
                            next_bloodline = None
                        e.set_class(next_class, next_asc, next_bloodline)
                    if "level" in body:
                        e.set_level(int(body["level"]))
                    if "activeWeaponSet" in body:
                        e.set_weapon_set(int(body["activeWeaponSet"]))
                    if name is not None:
                        sessions.rename(session, name)
                    return sessions.snapshot_state(session)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def node_delta_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
        except KeyError as exc:
            return _error_response(str(exc), 404)
        try:
            query = request.query_params
            node_id = int(query.get("nodeId", ""))
            attribute = query.get("attribute")
            if attribute not in (
                None,
                "Str",
                "Dex",
                "Int",
                "Strength",
                "Dexterity",
                "Intelligence",
            ):
                raise WebInputError("attribute는 Str, Dex, Int 중 하나여야 합니다")
            raw_mode = query.get("weaponSet")
            if raw_mode not in (None, "0", "1", "2"):
                raise WebInputError("weaponSet은 0, 1, 2 중 하나여야 합니다")
            raw_effect = query.get("masteryEffect")
            mastery_effect = int(raw_effect) if raw_effect is not None else None

            result = await asyncio.to_thread(
                node_delta,
                sessions,
                session,
                node_id,
                attribute=attribute,
                weapon_set=int(raw_mode) if raw_mode is not None else None,
                mastery_effect=mastery_effect,
            )
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def allocate_node_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    engine.allocate(
                        int(body["nodeId"]),
                        mastery_effect=body.get("masteryEffect"),
                        attribute=body.get("attribute"),
                        attribute_index=(
                            int(body["attributeIndex"])
                            if body.get("attributeIndex") is not None
                            else None
                        ),
                        weapon_set=(
                            int(body["weaponSet"])
                            if body.get("weaponSet") is not None
                            else None
                        ),
                    )
                    return sessions.snapshot_state(session)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def deallocate_node_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    engine.deallocate(int(body["nodeId"]))
                    return sessions.snapshot_state(session)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def update_skills_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    if "groups" in body:
                        engine.set_skills(body["groups"])
                    if "mainSocketGroup" in body:
                        engine.select_skill_group(int(body["mainSocketGroup"]))
                    return sessions.snapshot_state(session)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def gem_tooltip_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            query = request.query_params
            name = query.get("name", "").strip()
            if not name:
                raise WebInputError("젬 이름이 필요합니다")
            level_text, quality_text = query.get("level"), query.get("quality")
            level = int(level_text) if level_text is not None else None
            quality = int(quality_text) if quality_text is not None else None
            kind = query.get("support")
            if kind not in (None, "0", "1"):
                raise WebInputError("support는 0 또는 1이어야 합니다")

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    tooltip = engine.gem_tooltip(
                        name,
                        level=level,
                        quality=quality,
                        support=kind == "1" if kind is not None else None,
                    )
                return _clean_json(
                    {
                        "tooltip": tooltip,
                        "iconUrl": artwork.gem_icon_url(session.game, tooltip),
                    }
                )

            return JSONResponse(
                await asyncio.to_thread(_do), headers={"Cache-Control": "no-store"}
            )
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def compatible_supports_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            group = request.path_params["group"]
            replacement = request.query_params.get("replaceIndex")
            replace_index = int(replacement) if replacement is not None else None

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    result = engine.compatible_supports(group, replace_index=replace_index)
                for row in result["supports"]:
                    row["iconUrl"] = artwork.gem_icon_url(session.game, row)
                return _clean_json(result)

            return JSONResponse(
                await asyncio.to_thread(_do), headers={"Cache-Control": "no-store"}
            )
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def patch_gem_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()
            if not isinstance(body, dict) or not {"group", "index"} <= body.keys():
                raise WebInputError("젬 편집 요청에는 group과 index가 필요합니다")

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    engine.patch_gem(
                        body["group"], body["index"],
                        body.get("name", ...),
                        level=body.get("level"),
                        quality=body.get("quality"),
                        enabled=body.get("enabled"),
                        count=body.get("count"),
                        skill_part=body.get("skillPart"),
                    )
                    return sessions.snapshot_state(session)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def get_slot_detail_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            slot = request.path_params["slot"]

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    detail = engine.get_item(slot)
                    rune_info = (
                        engine.runes(slot=slot)
                        if engine.profile.has_runes
                        else {"sockets": 0, "runes": []}
                    )
                if "item" in detail:
                    sessions.add_item_icons(session.game, (detail["item"],))
                return _clean_json({"slot": detail, "availableRunes": rune_info})

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineError as exc:
            return _error_response(str(exc), 400)

    async def get_slot_bases_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            slot = request.path_params["slot"]

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    bases = engine.item_bases(slot)
                    uniques = engine.uniques(slot=slot)
                sessions.add_item_icons(session.game, (*bases, *uniques))
                return _clean_json({"bases": bases, "uniques": uniques})

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineError as exc:
            return _error_response(str(exc), 400)

    async def get_unique_item_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])

            def read() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    item = engine.unique(
                        request.path_params["title"],
                        base_name=request.query_params.get("baseName"),
                    )
                sessions.add_item_icons(session.game, (item,))
                return {"item": _clean_json(item)}

            return JSONResponse(await asyncio.to_thread(read))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineCommandError as exc:
            return _engine_error_response(
                exc, 404 if exc.code == "invalid_argument" else 400
            )
        except EngineError as exc:
            return _error_response(str(exc), 400)

    async def get_item_image_ep(request: Request) -> Response:
        game = request.path_params["game"]
        if game not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        try:
            file = await asyncio.to_thread(
                artwork.get_image, game, request.path_params["rel_path"]
            )
        except InvalidItemAssetPath as exc:
            return _error_response(str(exc), 400)
        except ItemAssetNotFound as exc:
            return _error_response(str(exc), 404)
        except ItemAssetUnavailable as exc:
            return _error_response(str(exc), 502)
        return FileResponse(
            file,
            media_type="image/webp",
            headers={
                "Cache-Control": "public, max-age=604800",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def state_after_item_change(
        session: WebSession, change: dict[str, Any]
    ) -> dict[str, Any]:
        state = sessions.snapshot_state(session)
        state["itemChange"] = {
            "slot": change["name"],
            "allocated": change["allocatedNodeIds"],
            "deallocated": change["deallocated"],
            "displaced": change["displaced"],
        }
        return state

    async def equip_item_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()
            if not isinstance(body, dict) or not isinstance(body.get("slot"), str):
                raise WebInputError("장착할 슬롯의 이름이 필요합니다")
            slot = body["slot"]

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    raw = body.get("raw")
                    anoint = body.get("anoint")
                    if anoint is not None and all(
                        body.get(key) is None for key in ("raw", "unique", "craft")
                    ):
                        if (
                            slot != "Amulet"
                            or not isinstance(anoint, str)
                            or not anoint.strip()
                        ):
                            raise WebInputError(
                                "현재 목걸이에 적용할 성유 노드 이름이 필요합니다"
                            )
                        item = engine.get_item(slot).get("item")
                        if not item or not item["anointable"]:
                            raise WebInputError("성유를 적용할 수 있는 목걸이를 장착하세요")
                        raw = item["raw"]
                    change = engine.equip(
                        slot,
                        raw=raw,
                        unique=body.get("unique"),
                        unique_base=body.get("baseName"),
                        variant=body.get("variant"),
                        alt_variants=body.get("altVariants"),
                        variant_groups=body.get("variantGroups"),
                        craft=body.get("craft"),
                        anoint=anoint,
                        runes=body.get("runes"),
                        flask_active=body.get("flaskActive"),
                    )
                    return state_after_item_change(session, change)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineCommandError as exc:
            return _engine_error_response(exc)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def unequip_item_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    change = engine.unequip(str(body["slot"]))
                    return state_after_item_change(session, change)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def set_flask_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    engine.set_flask_active(
                        str(body["slot"]), bool(body["active"])
                    )
                    return sessions.snapshot_state(session)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def update_config_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()
            if not isinstance(body, dict):
                raise WebInputError("전투 설정 요청 본문은 JSON 객체여야 합니다")
            values = body.get("values")
            if values is not None and not isinstance(values, dict):
                raise WebInputError("values는 전투 설정 옵션의 JSON 객체여야 합니다")
            preset = body.get("preset")
            if preset is not None and not isinstance(preset, str):
                raise WebInputError("preset은 전투 설정 프리셋 이름이어야 합니다")

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    patch = combat_preset(engine, preset) if preset is not None else {}
                    engine.set_config(
                        {**patch, **(values or {})},
                        custom_mods=body.get("customMods"),
                        custom_mods_blocks=body.get("customModsBlocks"),
                        line_numbers=True,
                    )
                    return sessions.snapshot_state(session)

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineCommandError as exc:
            return _engine_error_response(exc)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def validate_custom_mods_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json()
            if not isinstance(body, dict):
                raise WebInputError("커스텀 모드 검증 본문은 JSON 객체여야 합니다")

            def validate() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    return engine.validate_custom_mods(
                        custom_mods=body.get("customMods"),
                        custom_mods_blocks=body.get("customModsBlocks"),
                    )

            result = await asyncio.to_thread(validate)
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineCommandError as exc:
            return _engine_error_response(exc)
        except (EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def config_tooltip_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])

            def tooltip() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    return engine.config_tooltip(request.path_params["option_id"])

            result = await asyncio.to_thread(tooltip)
            if isinstance(result.get("tooltip"), str):
                result["tooltipKo"] = korean_config_tooltip(result["tooltip"])
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except EngineCommandError as exc:
            return _engine_error_response(exc, 404 if exc.code == "invalid_argument" else 400)
        except EngineError as exc:
            return _error_response(str(exc), 400)

    async def diagnose_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    return _clean_json(diagnose(engine))

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (EngineCommandError, EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def sin_ask_ep(request: Request) -> JSONResponse:
        received = bytearray()
        try:
            async for chunk in request.stream():
                if len(received) + len(chunk) > _MAX_ADVISOR_BODY_BYTES:
                    return _error_response("질문 요청 본문이 너무 큽니다", 413)
                received.extend(chunk)
            body = json.loads(received)
        except (ValueError, RecursionError, ClientDisconnect):
            return _error_response("질문 요청은 JSON 객체여야 합니다")
        try:
            prompt, lang, focus = read_question(body)
        except WebInputError as exc:
            return _error_response(str(exc))
        try:
            session = sessions.get(request.path_params["sid"])
        except KeyError as exc:
            return _error_response(str(exc), 404)

        def answer() -> dict[str, Any]:
            with sessions.use_engine(session) as engine:

                def character_lexicon() -> CharacterLexicon:
                    other_game: GameId = "poe2" if session.game == "poe1" else "poe1"
                    classes = {session.game: engine.classes()}
                    other_classes = sessions.cached_character_classes(other_game)
                    if other_classes is not None:
                        classes[other_game] = other_classes
                    names: dict[GameId, dict[str, str]] = {}
                    for game in (session.game, other_game):
                        try:
                            names[game] = localization.cached_class_names(game)
                        except LocalizationUnavailableError:
                            _LOG.warning("Cached Korean character names unavailable for %s", game)
                    return CharacterLexicon(classes, names)

                result = advise(
                    engine,
                    prompt,
                    lang,
                    focus,
                    character_lexicon=character_lexicon,
                    load_keywords=lambda: keywords.get("poe2"),
                )
            for card in result["recommendations"]:
                if card["kind"] == "support":
                    card["iconUrl"] = artwork.gem_icon_url(
                        session.game, {"name": card["title"], "support": True}
                    )
            return _clean_json(result)

        try:
            result = await asyncio.to_thread(answer)
        except KeywordsUnavailableError as exc:
            return _error_response(str(exc), 502)
        except EngineError as exc:
            return _error_response(str(exc), 400)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    async def start_recommend_ep(request: Request) -> JSONResponse:
        try:
            session = sessions.get(request.path_params["sid"])
            body = await request.json() if (await request.body()) else {}
            if not isinstance(body, dict):
                raise WebInputError("추천 요청 본문은 JSON 객체여야 합니다")
            mode = body.get("mode", "single")
            if mode not in ("single", "variants"):
                raise WebInputError("mode는 single 또는 variants여야 합니다")
            direction = body.get("direction", "balanced")
            if direction not in RECOMMEND_DIRECTIONS:
                raise WebInputError(
                    f"direction은 {', '.join(RECOMMEND_DIRECTIONS)} 중 하나여야 합니다"
                )
            max_divines = body.get("maxDivines")
            max_item_divines = body.get("maxItemDivines")
            prices = _parse_price_table(body, game=session.game)
            if (max_divines is not None or max_item_divines is not None) and prices is None:
                raise WebInputError(
                    "디바인 예산 제한(maxDivines / maxItemDivines)은 시세 스냅샷 JSON을 함께 지정해야 합니다"
                )

            def _capture_xml() -> tuple[str, str]:
                with session.lock:
                    if session.engine is not None:
                        xml = session.engine.save_xml()
                        name = str(session.engine.summary().get("name", session.name))
                        session.xml = xml
                        return xml, name
                    return session.xml, session.name

            xml_text, build_name = await asyncio.to_thread(_capture_xml)
            job = jobs.start(
                session_id=session.session_id,
                game=session.game,
                xml_text=xml_text,
                build_name=build_name,
                mode=mode,
                direction=direction,
                prices=prices,
                max_divines=max_divines,
                max_item_divines=max_item_divines,
            )
            return JSONResponse(job.snapshot(), status_code=202)
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (WebInputError, LadderError, EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def get_job_ep(request: Request) -> JSONResponse:
        try:
            job = jobs.get(request.path_params["job_id"])
            return JSONResponse(job.snapshot())
        except KeyError as exc:
            return _error_response(str(exc), 404)

    async def stream_job_ep(request: Request) -> Response:
        try:
            job = jobs.get(request.path_params["job_id"])
        except KeyError as exc:
            return _error_response(str(exc), 404)

        async def event_generator() -> AsyncIterator[str]:
            backlog, queue, done = job.subscribe()
            for ev in backlog:
                payload = json.dumps(_clean_json(ev.data), ensure_ascii=False)
                yield f"id: {ev.seq}\nevent: {ev.event}\ndata: {payload}\n\n"
            if done:
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev_next = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if ev_next is None:
                    break
                payload = json.dumps(_clean_json(ev_next.data), ensure_ascii=False)
                yield f"id: {ev_next.seq}\nevent: {ev_next.event}\ndata: {payload}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def download_variant_xml_ep(request: Request) -> Response:
        """완료된 추천안의 PoB XML을 새 세션 생성 없이 즉시 다운로드한다."""
        try:
            job = jobs.get(request.path_params["job_id"])
            if job.status != "finished" or not job.result:
                return _error_response("완료된 추천 작업에서만 XML을 다운로드할 수 있습니다", 409)
            variant_id = request.path_params["variant_id"]
            match = next(
                (
                    v
                    for v in job.result.get("variants", ())
                    if v.get("id") == variant_id
                ),
                None,
            )
            if match is None:
                return _error_response(f"추천 버전을 찾을 수 없습니다: {variant_id}", 404)
            _, xml_text = decode_pob_input(match["code"], game=job.game)
            safe_vid = "".join(ch for ch in variant_id if ch.isalnum() or ch in ("-", "_")) or "variant"
            filename = f"pob_{job.game}_{safe_vid}.xml"
            return Response(
                content=xml_text.encode("utf-8"),
                media_type="application/xml; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                },
            )
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (WebInputError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def open_variant_ep(request: Request) -> JSONResponse:
        try:
            job = jobs.get(request.path_params["job_id"])
            if job.status != "finished" or not job.result:
                return _error_response("완료된 추천 작업에서만 버전을 열 수 있습니다", 409)
            body = await request.json()
            variant_id = str(body["variantId"])
            match = next(
                (
                    v
                    for v in job.result.get("variants", ())
                    if v.get("id") == variant_id
                ),
                None,
            )
            if match is None:
                return _error_response(f"추천 버전을 찾을 수 없습니다: {variant_id}", 404)
            detected_game, xml_text = decode_pob_input(match["code"], game=job.game)
            label = str(body.get("name") or f"{variant_id.upper()} 추천안")
            session = await asyncio.to_thread(
                sessions.create_from_xml, xml_text, game=detected_game, name=label
            )
            state = await asyncio.to_thread(sessions.snapshot_state, session)
            return JSONResponse(state, status_code=201)
        except KeyError as exc:
            return _error_response(str(exc), 404)
        except (WebInputError, EngineError, ValueError) as exc:
            return _error_response(str(exc), 400)

    routes: list[Any] = [
        Route("/api/health", health, methods=["GET"]),
        Route("/api/sessions", list_sessions_ep, methods=["GET"]),
        Route("/api/sessions/import", import_session_ep, methods=["POST"]),
        Route("/api/sessions/new", new_session_ep, methods=["POST"]),
        Route("/api/sessions/{sid}", get_session_ep, methods=["GET"]),
        Route("/api/sessions/{sid}", delete_session_ep, methods=["DELETE"]),
        Route("/api/sessions/{sid}/export", export_session_ep, methods=["GET"]),
        Route(
            "/api/sessions/{sid}/tree-layout",
            get_session_tree_layout_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/character", patch_character_ep, methods=["PATCH"]),
        Route("/api/sessions/{sid}/tree/node-delta", node_delta_ep, methods=["GET"]),
        Route(
            "/api/sessions/{sid}/tree/allocate", allocate_node_ep, methods=["POST"]
        ),
        Route(
            "/api/sessions/{sid}/tree/deallocate",
            deallocate_node_ep,
            methods=["POST"],
        ),
        Route("/api/sessions/{sid}/skills", update_skills_ep, methods=["PUT"]),
        Route(
            "/api/sessions/{sid}/skills/gem-tooltip", gem_tooltip_ep, methods=["GET"]
        ),
        Route(
            "/api/sessions/{sid}/skills/{group:int}/supports",
            compatible_supports_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/skills/gem", patch_gem_ep, methods=["PATCH"]),
        Route(
            "/api/sessions/{sid}/items/equip", equip_item_ep, methods=["POST"]
        ),
        Route(
            "/api/sessions/{sid}/items/unequip", unequip_item_ep, methods=["POST"]
        ),
        Route("/api/sessions/{sid}/items/flask", set_flask_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/items/unique/{title}", get_unique_item_ep, methods=["GET"]),
        Route(
            "/api/sessions/{sid}/items/{slot:path}/bases",
            get_slot_bases_ep,
            methods=["GET"],
        ),
        Route(
            "/api/sessions/{sid}/items/{slot:path}",
            get_slot_detail_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/config", update_config_ep, methods=["PUT"]),
        Route(
            "/api/sessions/{sid}/config/validate-custom-mods",
            validate_custom_mods_ep,
            methods=["POST"],
        ),
        Route(
            "/api/sessions/{sid}/config/tooltip/{option_id}",
            config_tooltip_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/diagnose", diagnose_ep, methods=["GET"]),
        Route("/api/sessions/{sid}/sin/ask", sin_ask_ep, methods=["POST"]),
        Route(
            "/api/sessions/{sid}/recommend", start_recommend_ep, methods=["POST"]
        ),
        Route("/api/games/{game}/catalogue", get_catalogue_ep, methods=["GET"]),
        Route("/api/games/{game}/config-i18n", config_i18n_ep, methods=["GET"]),
        Route("/api/games/{game}/keywords", keywords_ep, methods=["GET"]),
        Route("/api/i18n/{game}/ko", korean_dictionary_ep, methods=["GET"]),
        Route("/api/i18n/translate", translate_ep, methods=["POST"]),
        Route(
            "/api/item-assets/{game}/image/{rel_path:path}",
            get_item_image_ep,
            methods=["GET"],
        ),
        Route(
            "/api/games/{game}/tree-layout",
            get_game_tree_layout_ep,
            methods=["GET"],
        ),
        Route(
            "/api/tree-assets/{game}/{tree_version}/manifest",
            get_tree_asset_manifest_ep,
            methods=["GET"],
        ),
        Route(
            "/api/tree-assets/{game}/{tree_version}/sheet/{name}",
            get_tree_asset_sheet_ep,
            methods=["GET"],
        ),
        Route("/api/jobs/{job_id}", get_job_ep, methods=["GET"]),
        Route("/api/jobs/{job_id}/stream", stream_job_ep, methods=["GET"]),
        Route(
            "/api/jobs/{job_id}/variants/{variant_id}/xml",
            download_variant_xml_ep,
            methods=["GET"],
        ),
        Route(
            "/api/jobs/{job_id}/open-variant", open_variant_ep, methods=["POST"]
        ),
    ]

    if dist.is_dir() and (dist / "index.html").is_file():
        assets_dir = dist / "assets"
        if assets_dir.is_dir():
            routes.append(
                Mount("/assets", app=StaticFiles(directory=str(assets_dir)), name="assets")
            )

        async def spa_index(_request: Request) -> FileResponse:
            return FileResponse(dist / "index.html")

        routes.append(Route("/", spa_index, methods=["GET"]))
        routes.append(Route("/{path:path}", spa_index, methods=["GET"]))

    middleware = [
        Middleware(
            CORSMiddleware,
            allow_origins=[
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:8765",
                "http://127.0.0.1:8765",
            ],
            allow_methods=["*"],
            allow_headers=["*"],
        )
    ]

    return Starlette(routes=routes, middleware=middleware, lifespan=lifespan)
