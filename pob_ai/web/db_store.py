"""워커 점유 0 정적 도감(DB) 스냅샷 로더 및 ETag/gzip 응답 저장소."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Literal

from pob_ai.games import GameId

DbCategory = Literal["items", "gems", "socketables"]

DEFAULT_DB_BUNDLE_DIR = Path(__file__).resolve().parent / "data" / "db"
LOCAL_DB_BUNDLE_DIR = Path(__file__).resolve().parents[1] / "out" / "db"

SCHEMA_VERSION = 1
VALID_DB_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}$")
_VALID_CATEGORIES: frozenset[str] = frozenset({"items", "gems", "socketables"})
_MAX_DETAIL_BLOB_CACHE = 512
_MAX_BUNDLE_BYTES = 64 * 1024 * 1024


class DbUnavailableError(RuntimeError):
    """도감 정적 번들이 없거나 손상되어 응답할 수 없을 때 발생한다."""


class InvalidDbIdError(ValueError):
    """요청한 도감 ID가 허용된 식별자 규칙을 위반했을 때 발생한다."""


@dataclass(frozen=True)
class EncodedDbBlob:
    """ETag와 평문·gzip 바이트를 함께 보관하는 불변 HTTP 응답 캐시 항목."""

    etag: str
    raw: bytes
    gzipped: bytes


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _encode_blob(raw: bytes, *, gzipped: bytes | None = None) -> EncodedDbBlob:
    etag = sha256(raw).hexdigest()[:24]
    compressed = gzipped if gzipped is not None else gzip.compress(raw, compresslevel=5)
    return EncodedDbBlob(etag=etag, raw=raw, gzipped=compressed)


def _has_manifest(directory: Path) -> bool:
    return any(
        (directory / game / "manifest.json").is_file() for game in ("poe2", "poe1")
    )


def resolve_db_bundle_dir(bundle_dir: Path | None = None) -> Path:
    """명시 인자 -> 환경 변수 -> 패키지 내장 경로 -> 로컬 출력 경로 순으로 번들 위치를 찾는다."""
    if bundle_dir is not None:
        return bundle_dir
    env_dir = os.environ.get("POB_DB_BUNDLE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    if _has_manifest(DEFAULT_DB_BUNDLE_DIR):
        return DEFAULT_DB_BUNDLE_DIR
    if _has_manifest(LOCAL_DB_BUNDLE_DIR):
        return LOCAL_DB_BUNDLE_DIR
    return DEFAULT_DB_BUNDLE_DIR


class DbStore:
    """사전 빌드된 정적 도감 번들을 읽기 전용으로 서빙한다(Lua 워커 호출 없음)."""

    def __init__(self, bundle_dir: Path | None = None) -> None:
        self._dir = resolve_db_bundle_dir(bundle_dir)
        self._lock = threading.RLock()
        self._manifests: dict[GameId, dict[str, Any]] = {}
        self._index_blobs: dict[GameId, EncodedDbBlob] = {}
        # 상세 JSON을 ID별 UTF-8 직렬화 바이트 사전으로 보관해 Python 객체 메모리 점유를 최소화한다.
        self._detail_tables: dict[tuple[GameId, DbCategory], dict[str, bytes]] = {}
        self._detail_blobs: OrderedDict[
            tuple[GameId, DbCategory, str], EncodedDbBlob
        ] = OrderedDict()
        self._tree_layout_blobs: dict[GameId, tuple[str, EncodedDbBlob]] = {}

    @property
    def bundle_dir(self) -> Path:
        return self._dir

    def _game_dir(self, game: GameId) -> Path:
        if game not in ("poe1", "poe2"):
            raise ValueError(f"유효하지 않은 game 값입니다: {game!r}")
        return self._dir / game

    def has_game(self, game: GameId) -> bool:
        return (self._game_dir(game) / "manifest.json").is_file()

    def manifest(self, game: GameId) -> dict[str, Any]:
        with self._lock:
            cached = self._manifests.get(game)
            if cached is not None:
                return cached
        path = self._game_dir(game) / "manifest.json"
        if not path.is_file():
            raise DbUnavailableError(
                f"{game} 도감 번들이 준비되지 않았습니다 ({path})"
            )
        try:
            data = json.loads(path.read_bytes())
        except (OSError, ValueError, RecursionError) as exc:
            raise DbUnavailableError(f"{game} 도감 매니페스트를 읽지 못했습니다") from exc
        if (
            not isinstance(data, dict)
            or data.get("schemaVersion") != SCHEMA_VERSION
            or data.get("game") != game
        ):
            raise DbUnavailableError(f"{game} 도감 매니페스트 형식이 올바르지 않습니다")
        with self._lock:
            self._manifests[game] = data
            return data

    def _read_gzip_file(self, game: GameId, file_key: str, filename: str) -> tuple[bytes, bytes]:
        manifest = self.manifest(game)
        files = manifest.get("files")
        meta = files.get(file_key) if isinstance(files, dict) else None
        path = self._game_dir(game) / filename
        if not path.is_file():
            raise DbUnavailableError(f"{game} 도감 파일이 없습니다: {filename}")
        try:
            compressed = path.read_bytes()
            raw = gzip.decompress(compressed)
        except (OSError, EOFError, ValueError) as exc:
            raise DbUnavailableError(f"{game} 도감 파일을 읽지 못했습니다: {filename}") from exc
        if len(raw) > _MAX_BUNDLE_BYTES:
            raise DbUnavailableError(f"{game} 도감 파일 크기 제한을 초과했습니다: {filename}")
        if isinstance(meta, dict):
            expected_bytes = meta.get("bytes")
            expected_sha = meta.get("sha256")
            if (
                isinstance(expected_bytes, int) and len(raw) != expected_bytes
            ) or (
                isinstance(expected_sha, str) and sha256(raw).hexdigest() != expected_sha
            ):
                raise DbUnavailableError(f"{game} 도감 파일 무결성 검증에 실패했습니다: {filename}")
        return raw, compressed

    def get_index_blob(self, game: GameId) -> EncodedDbBlob:
        """도감 검색 인덱스 JSON의 사전 압축 바이트와 ETag를 반환한다."""
        with self._lock:
            cached = self._index_blobs.get(game)
            if cached is not None:
                return cached
        raw, compressed = self._read_gzip_file(game, "index", "index.json.gz")
        blob = _encode_blob(raw, gzipped=compressed)
        with self._lock:
            self._index_blobs[game] = blob
            return blob

    def _load_detail_table(
        self, game: GameId, category: DbCategory
    ) -> dict[str, bytes]:
        if category not in _VALID_CATEGORIES:
            raise ValueError(f"유효하지 않은 도감 카테고리입니다: {category!r}")
        key = (game, category)
        with self._lock:
            cached = self._detail_tables.get(key)
            if cached is not None:
                return cached
        raw, _ = self._read_gzip_file(game, category, f"{category}.json.gz")
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise DbUnavailableError(
                f"{game} {category} 도감 JSON을 파싱하지 못했습니다"
            ) from exc
        if not isinstance(parsed, dict):
            raise DbUnavailableError(
                f"{game} {category} 도감 형식이 올바르지 않습니다"
            )
        # ID별 완성 JSON 바이트만 보관해 요청 시 재직렬화 비용과 힙 객체 수를 동시에 줄인다.
        table: dict[str, bytes] = {}
        for item_id, payload in parsed.items():
            if isinstance(item_id, str) and VALID_DB_ID.fullmatch(item_id):
                table[item_id] = _json_bytes(payload)
        with self._lock:
            self._detail_tables[key] = table
            return table

    def get_detail_blob(
        self, game: GameId, category: DbCategory, item_id: str
    ) -> EncodedDbBlob | None:
        """단건 상세 JSON의 ETag·gzip 바이트를 반환한다. 없는 ID는 None."""
        if not isinstance(item_id, str) or VALID_DB_ID.fullmatch(item_id) is None:
            raise InvalidDbIdError(f"올바르지 않은 도감 ID 형식입니다: {item_id!r}")
        cache_key = (game, category, item_id)
        with self._lock:
            hit = self._detail_blobs.get(cache_key)
            if hit is not None:
                self._detail_blobs.move_to_end(cache_key)
                return hit
        table = self._load_detail_table(game, category)
        raw = table.get(item_id)
        if raw is None:
            return None
        blob = _encode_blob(raw)
        with self._lock:
            self._detail_blobs[cache_key] = blob
            self._detail_blobs.move_to_end(cache_key)
            while len(self._detail_blobs) > _MAX_DETAIL_BLOB_CACHE:
                self._detail_blobs.popitem(last=False)
            return blob

    def get_tree_layout_blob(
        self,
        game: GameId,
        *,
        expected_version: str | None = None,
        expected_stamp: tuple[str | None, ...] | None = None,
    ) -> tuple[str, EncodedDbBlob] | None:
        """설치된 트리 버전·스탬프와 일치할 때만 사전 빌드된 정적 트리 레이아웃을 반환한다."""
        if not self.has_game(game):
            return None
        try:
            manifest = self.manifest(game)
        except DbUnavailableError:
            return None
        tree_version = manifest.get("treeVersion")
        tree_stamp = manifest.get("treeStamp")
        if not isinstance(tree_version, str) or not tree_version:
            return None
        if expected_version is not None and tree_version != expected_version:
            return None
        if expected_stamp is not None:
            if not isinstance(tree_stamp, list) or tuple(tree_stamp) != expected_stamp:
                return None
        with self._lock:
            cached = self._tree_layout_blobs.get(game)
            if cached is not None and cached[0] == tree_version:
                return cached
        try:
            raw, compressed = self._read_gzip_file(
                game, "treeLayout", "tree-layout.json.gz"
            )
        except DbUnavailableError:
            return None
        blob = _encode_blob(raw, gzipped=compressed)
        with self._lock:
            self._tree_layout_blobs[game] = (tree_version, blob)
            return tree_version, blob

    def get_tree_layout_data(
        self,
        game: GameId,
        *,
        expected_version: str | None = None,
        expected_stamp: tuple[str | None, ...] | None = None,
    ) -> tuple[str, dict[str, Any]] | None:
        """사전 빌드된 정적 트리 레이아웃을 파이썬 dict로 반환한다."""
        found = self.get_tree_layout_blob(
            game, expected_version=expected_version, expected_stamp=expected_stamp
        )
        if found is None:
            return None
        tree_version, blob = found
        try:
            data = json.loads(blob.raw)
        except (ValueError, RecursionError):
            return None
        if not isinstance(data, dict):
            return None
        return tree_version, data
