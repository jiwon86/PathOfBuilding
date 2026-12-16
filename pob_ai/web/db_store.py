"""워커 점유 0 정적 도감(DB) 스냅샷 로더 및 ETag/gzip 응답 저장소."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
import gzip
from hashlib import sha256
from itertools import pairwise
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Literal
import zlib

from pob_ai.games import PROFILES, GameId

from .db_diff import (
    CATEGORIES,
    DIRECTIONS,
    SnapshotMismatchError,
    build_patch_payload,
    diff_snapshots,
)
from .i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle, I18nBundleError

DbCategory = Literal["items", "gems", "socketables"]

DEFAULT_DB_BUNDLE_DIR = Path(__file__).resolve().parent / "data" / "db"
LOCAL_DB_BUNDLE_DIR = Path(__file__).resolve().parents[1] / "out" / "db"

SCHEMA_VERSION = 1
TREE_LAYOUT_SCHEMA_VERSION = 2
VALID_DB_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}$")
_VALID_CATEGORIES: frozenset[str] = frozenset({"items", "gems", "socketables"})
_MAX_DETAIL_BLOB_CACHE = 512
_MAX_DIFF_BLOB_CACHE = 16
_MAX_BUNDLE_BYTES = 64 * 1024 * 1024
_DETAILS_QUERY = "SELECT etag, gzipped FROM details WHERE category = ? AND id = ?"


class DbUnavailableError(RuntimeError):
    """도감 정적 번들이 없거나 손상되어 응답할 수 없을 때 발생한다."""


class _MissingDbFile(DbUnavailableError):
    """파일 부재와 파일 손상을 구분한다."""


class InvalidDbIdError(ValueError):
    """요청한 도감 ID가 허용된 식별자 규칙을 위반했을 때 발생한다."""


@dataclass(frozen=True)
class DbBaseClass:
    name: str
    ascendancies: tuple[str, ...]


@dataclass(frozen=True)
class DbAscendancy:
    name: str
    base_name: str | None  # 혈통은 특정 기본 직업에 속하지 않는다.
    notables: tuple[dict[str, Any], ...]


def to_class_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def _class_index(layout: dict[str, Any]) -> dict[str, DbBaseClass | DbAscendancy]:
    roster = layout.get("characterClasses", {})
    replacements = {
        row["name"]: row["replace"]
        for row in layout.get("ascendancies", [])
        if row.get("replace")
    }
    groups: dict[str, list[dict[str, Any]]] = {}
    for node in layout["nodes"]:
        if node.get("type") in ("Notable", "AscendancyNotable") and node.get(
            "ascendancy"
        ):
            groups.setdefault(node["ascendancy"], []).append(node)

    result: dict[str, DbBaseClass | DbAscendancy] = {}

    def add(entry: DbBaseClass | DbAscendancy) -> None:
        slug = to_class_slug(entry.name)
        if not slug or slug in result:
            raise DbUnavailableError(
                f"클래스 DB 주소가 비었거나 중복됩니다. {entry.name}"
            )
        result[slug] = entry

    def add_ascendancy(row: dict[str, Any], base_name: str | None) -> None:
        name = row["name"]
        # Warden의 원본 그룹은 Raider, Abyssal Lich는 Lich의 위치를 공유한다.
        group = replacements.get(name) or row.get("internalName") or name
        notables = []
        for node in groups.get(group, ()):
            option = node.get("switchableOptions", {}).get(name)
            if option:
                # 번역에는 교체 노드 ID를 쓰되 공유 트리와 원본 위치 ID는 유지한다.
                node = {**node, **option, "id": node["id"], "variantId": option["id"]}
            notables.append(node)
        add(DbAscendancy(name, base_name, tuple(notables)))

    for base in roster.get("classes", []):
        rows = base["ascendancies"]
        if rows:
            add(
                DbBaseClass(base["name"], tuple(to_class_slug(r["name"]) for r in rows))
            )
            for row in rows:
                add_ascendancy(row, base["name"])
    for row in roster.get("secondaryAscendancies", []):
        add_ascendancy(row, None)
    return result


@cache
def _installed_class_names() -> dict[GameId, dict[str, str]]:
    """번들 주입이 없는 로컬 서버는 작은 이름표만 메모리에 남긴다."""
    if not DEFAULT_BUNDLE_DIR.is_dir():
        return {}
    bundle = I18nBundle(DEFAULT_BUNDLE_DIR)
    return {game: bundle.class_names(game) for game in PROFILES}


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


def read_verified_gzip(path: Path, meta: Any, *, what: str) -> tuple[bytes, bytes]:
    """gzip 파일을 읽어 풀고, 매니페스트 항목의 원문 크기·sha256과 다르면 DbUnavailableError를 낸다.

    번들 파일과 버전 스냅샷 파일이 같은 무결성 규칙(원문 기준 bytes·sha256)을 쓴다.
    """
    if not path.is_file():
        raise _MissingDbFile(f"{what} 파일이 없습니다: {path.name}")
    try:
        compressed = path.read_bytes()
        raw = gzip.decompress(compressed)
    except (OSError, EOFError, ValueError, zlib.error) as exc:
        raise DbUnavailableError(f"{what} 파일을 읽지 못했습니다: {path.name}") from exc
    if len(raw) > _MAX_BUNDLE_BYTES:
        raise DbUnavailableError(f"{what} 파일 크기 제한을 초과했습니다: {path.name}")
    if isinstance(meta, dict):
        expected_bytes = meta.get("bytes")
        expected_sha = meta.get("sha256")
        if (isinstance(expected_bytes, int) and len(raw) != expected_bytes) or (
            isinstance(expected_sha, str) and sha256(raw).hexdigest() != expected_sha
        ):
            raise DbUnavailableError(
                f"{what} 파일 무결성 검증에 실패했습니다: {path.name}"
            )
    return raw, compressed


def build_snapshot_comparisons(
    metas: Sequence[dict[str, Any]],
    load_snapshot: Callable[[dict[str, Any]], dict[str, Any]],
    *,
    adjacent_entries: Mapping[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """게임 버전별 마지막 기록을 비교한다. 단일 버전이면 기록별로 비교한다."""
    if len(metas) < 2:
        return {"snapshotChangeSummaries": {}, "defaultComparison": None}
    ordered = sorted(metas, key=lambda m: m.get("capturedAt") or 0)
    versions = [meta["treeVersion"].replace("_", ".") for meta in ordered]
    latest = {version: i for i, version in enumerate(versions)}
    indices = sorted(latest.values()) if len(latest) > 1 else list(range(len(ordered)))
    summaries: dict[str, dict[str, Any]] = {}
    default = None
    previous = None
    for i, j in pairwise(indices):
        from_id, to_id = ordered[i]["snapshotId"], ordered[j]["snapshotId"]
        default = {"fromSnapshotId": from_id, "toSnapshotId": to_id}
        category_counts = dict.fromkeys(CATEGORIES, 0)
        summary = summaries[to_id] = {
            "fromSnapshotId": from_id,
            "fromGameVersion": versions[i],
            "toGameVersion": versions[j],
            "total": 0,
            "byCategory": category_counts,
            "byDirection": dict.fromkeys(DIRECTIONS, 0),
        }
        if adjacent_entries is not None and j == i + 1:
            # 번들 빌드에서 이미 계산한 인접 쌍은 아래에서 항목별 이력을 세면 된다.
            previous = None
            continue
        # 중간에 되돌린 변경은 제외해야 하므로 두 대표 스냅샷을 직접 비교한다.
        if previous is None:
            previous = load_snapshot(ordered[i])
        current = load_snapshot(ordered[j])
        diff = diff_snapshots(previous, current)
        previous = current
        for entry in diff["entries"]:
            category_counts[entry["category"]] += 1
        summary["total"] = len(diff["entries"])
        summary["byDirection"] = diff["counts"]

    if adjacent_entries is not None:
        for (category, _), history in adjacent_entries.items():
            for change in history:
                target = summaries.get(change["toSnapshotId"])
                if target and target["fromSnapshotId"] == change["fromSnapshotId"]:
                    target["total"] += 1
                    target["byCategory"][category] += 1
                    target["byDirection"][change["direction"]] += 1
    return {"snapshotChangeSummaries": summaries, "defaultComparison": default}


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

    def __init__(
        self, bundle_dir: Path | None = None, *, i18n_bundle: I18nBundle | None = None
    ) -> None:
        self._dir = resolve_db_bundle_dir(bundle_dir)
        self._i18n_bundle = i18n_bundle
        self._class_indexes: dict[GameId, dict[str, DbBaseClass | DbAscendancy]] = {}
        self._lock = threading.RLock()
        self._manifests: dict[GameId, dict[str, Any]] = {}
        self._index_blobs: dict[GameId, EncodedDbBlob] = {}
        self._skills_lookup_blobs: dict[GameId, EncodedDbBlob] = {}
        self._index_row_cache: dict[
            GameId, tuple[str, dict[tuple[str, str], dict[str, Any]]]
        ] = {}
        # 상세 JSON을 ID별 UTF-8 직렬화 바이트 사전으로 보관해 Python 객체 메모리 점유를 최소화한다.
        # details.sqlite가 없는 구버전 번들에서만 쓴다.
        self._detail_tables: dict[tuple[GameId, DbCategory], dict[str, bytes]] = {}
        self._detail_blobs: OrderedDict[
            tuple[GameId, DbCategory, str], EncodedDbBlob
        ] = OrderedDict()
        self._tree_layout_blobs: dict[GameId, tuple[str, EncodedDbBlob]] = {}
        self._view_passive_nodes: dict[
            GameId, tuple[str, str, dict[str, str | None]]
        ] = {}
        # 같은 파일을 동시에 처음 읽는 요청이 각자 파싱하지 않도록 키마다 한 번만 읽는다.
        self._load_locks: dict[tuple[str, ...], threading.Lock] = {}
        self._details_dbs: dict[
            GameId, tuple[sqlite3.Connection, threading.Lock] | None
        ] = {}
        self._history_blobs: dict[GameId, EncodedDbBlob] = {}
        self._affixes_blobs: dict[GameId, EncodedDbBlob] = {}
        self._diff_names: dict[GameId, dict[str, dict[str, str]]] = {}
        self._diff_blobs: OrderedDict[tuple[GameId, str, str], EncodedDbBlob] = (
            OrderedDict()
        )
        # 스냅샷 비교는 한 번에 하나만 계산해 임의의 버전 쌍 요청이 CPU·메모리를 나눠 쓰지 않게 한다.
        self._diff_lock = threading.Lock()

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
            raise DbUnavailableError(f"{game} DB 번들이 준비되지 않았습니다 ({path})")
        try:
            data = json.loads(path.read_bytes())
        except (OSError, ValueError, RecursionError) as exc:
            raise DbUnavailableError(f"{game} DB 매니페스트를 읽지 못했습니다") from exc
        if (
            not isinstance(data, dict)
            or data.get("schemaVersion") != SCHEMA_VERSION
            or data.get("game") != game
        ):
            raise DbUnavailableError(f"{game} DB 매니페스트 형식이 올바르지 않습니다")
        with self._lock:
            self._manifests[game] = data
            return data

    def _read_gzip_file(
        self, game: GameId, file_key: str, filename: str
    ) -> tuple[bytes, bytes]:
        manifest = self.manifest(game)
        files = manifest.get("files")
        meta = files.get(file_key) if isinstance(files, dict) else None
        return read_verified_gzip(
            self._game_dir(game) / filename, meta, what=f"{game} DB"
        )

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

    def get_skills_lookup_blob(self, game: GameId) -> EncodedDbBlob:
        """패시브·아이템의 Grants Skill 칩 표기 및 호버 상세 조회용 경량 스킬 사전 블롭을 반환한다."""
        with self._lock:
            cached = self._skills_lookup_blobs.get(game)
            if cached is not None:
                return cached
        with self._key_lock("skillsLookup", game):
            with self._lock:
                cached = self._skills_lookup_blobs.get(game)
                if cached is not None:
                    return cached
            index_blob = self.get_index_blob(game)
            try:
                parsed = json.loads(index_blob.raw)
            except (ValueError, RecursionError) as exc:
                raise DbUnavailableError(
                    f"{game} DB 인덱스 JSON을 파싱하지 못했습니다"
                ) from exc
            gems = parsed.get("gems") if isinstance(parsed, dict) else None
            skills: dict[str, dict[str, Any]] = {}
            alias_entries: list[tuple[str, dict[str, Any]]] = []
            if isinstance(gems, list):
                # 동일 이름 충돌 시 비보조·일반 소켓 젬이 먼저 등록되도록 정렬한다.
                ordered_gems = sorted(
                    (g for g in gems if isinstance(g, dict)),
                    key=lambda g: (
                        1 if g.get("support") else 0,
                        1 if (g.get("fromItem") or g.get("fromTree")) else 0,
                    ),
                )
                for gem in ordered_gems:
                    name = gem.get("name")
                    gid = gem.get("id")
                    if not isinstance(name, str) or not isinstance(gid, str):
                        continue
                    key = name.strip().lower()
                    if not key:
                        continue
                    is_support = bool(gem.get("support"))
                    is_granted = bool(gem.get("fromItem") or gem.get("fromTree"))
                    entry: dict[str, Any] = {
                        "id": gid,
                        "name": name,
                        "iconUrl": gem.get("iconUrl"),
                        "color": gem.get("color"),
                    }
                    name_ko = gem.get("nameKo")
                    if isinstance(name_ko, str) and name_ko.strip():
                        entry["nameKo"] = name_ko.strip()
                    name_ja = gem.get("nameJa")
                    if isinstance(name_ja, str) and name_ja.strip():
                        entry["nameJa"] = name_ja.strip()
                    if is_support:
                        entry["support"] = True
                    if is_granted:
                        entry["granted"] = True
                    if key not in skills:
                        skills[key] = entry
                    raw_aliases = gem.get("lookupAliases")
                    if isinstance(raw_aliases, list):
                        for alias in raw_aliases:
                            if not isinstance(alias, str):
                                continue
                            alias_key = alias.strip().lower()
                            if alias_key:
                                alias_entries.append((alias_key, entry))
            # 별칭은 주 스킬명 등록이 끝난 뒤 빈 키에만 채워 정식 스킬명을 덮어쓰지 않는다.
            for alias_key, entry in alias_entries:
                if alias_key not in skills:
                    skills[alias_key] = entry
            payload = {
                "schemaVersion": SCHEMA_VERSION,
                "game": game,
                "skills": skills,
            }
            blob = _encode_blob(_json_bytes(payload))
            with self._lock:
                self._skills_lookup_blobs[game] = blob
                return blob

    def _key_lock(self, *key: str) -> threading.Lock:
        with self._lock:
            return self._load_locks.setdefault(key, threading.Lock())

    def _load_detail_table(
        self, game: GameId, category: DbCategory
    ) -> dict[str, bytes]:
        key = (game, category)
        with self._lock:
            cached = self._detail_tables.get(key)
            if cached is not None:
                return cached
        with self._key_lock("detailTable", game, category):
            with self._lock:
                cached = self._detail_tables.get(key)
                if cached is not None:
                    return cached
            raw, _ = self._read_gzip_file(game, category, f"{category}.json.gz")
            try:
                parsed = json.loads(raw)
            except (ValueError, RecursionError) as exc:
                raise DbUnavailableError(
                    f"{game} {category} DB JSON을 파싱하지 못했습니다"
                ) from exc
            if not isinstance(parsed, dict):
                raise DbUnavailableError(
                    f"{game} {category} DB 형식이 올바르지 않습니다"
                )
            # ID별 완성 JSON 바이트만 보관해 요청 시 재직렬화 비용과 힙 객체 수를 동시에 줄인다.
            table: dict[str, bytes] = {}
            for item_id, payload in parsed.items():
                if isinstance(item_id, str) and VALID_DB_ID.fullmatch(item_id):
                    table[item_id] = _json_bytes(payload)
            del parsed
            with self._lock:
                self._detail_tables[key] = table
                return table

    def _open_details_db(self, game: GameId, meta: Any) -> sqlite3.Connection:
        if not isinstance(meta, dict) or not isinstance(meta.get("file"), str):
            raise DbUnavailableError(
                f"{game} DB details.sqlite 정보가 올바르지 않습니다"
            )
        path = self._game_dir(game) / meta["file"]
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise DbUnavailableError(
                f"{game} DB 파일을 읽지 못했습니다: {path.name}"
            ) from exc
        if len(data) != meta.get("bytes") or sha256(data).hexdigest() != meta.get(
            "sha256"
        ):
            raise DbUnavailableError(
                f"{game} DB 파일 무결성 검증에 실패했습니다: {path.name}"
            )
        del data
        try:
            connection = sqlite3.connect(
                f"{path.resolve().as_uri()}?mode=ro&immutable=1",
                uri=True,
                check_same_thread=False,
            )
            connection.execute("SELECT 1 FROM details LIMIT 1").fetchall()
        except sqlite3.Error as exc:
            raise DbUnavailableError(
                f"{game} DB details.sqlite를 열지 못했습니다"
            ) from exc
        return connection

    def _details_db(
        self, game: GameId
    ) -> tuple[sqlite3.Connection, threading.Lock] | None:
        """ID별 상세 SQLite(읽기 전용). 매니페스트에 없으면 구버전 번들이라 None."""
        with self._lock:
            if game in self._details_dbs:
                return self._details_dbs[game]
        files = self.manifest(game).get("files")
        meta = files.get("detailsSqlite") if isinstance(files, dict) else None
        with self._key_lock("detailsSqlite", game):
            with self._lock:
                if game in self._details_dbs:
                    return self._details_dbs[game]
            opened = (
                None
                if meta is None
                else (self._open_details_db(game, meta), threading.Lock())
            )
            with self._lock:
                self._details_dbs[game] = opened
                return opened

    def get_detail_blob(
        self, game: GameId, category: DbCategory, item_id: str
    ) -> EncodedDbBlob | None:
        """단건 상세 JSON의 ETag·gzip 바이트를 반환한다. 없는 ID는 None."""
        if category not in _VALID_CATEGORIES:
            raise ValueError(f"유효하지 않은 DB 카테고리입니다: {category!r}")
        if not isinstance(item_id, str) or VALID_DB_ID.fullmatch(item_id) is None:
            raise InvalidDbIdError(f"올바르지 않은 DB ID 형식입니다: {item_id!r}")
        cache_key = (game, category, item_id)
        with self._lock:
            hit = self._detail_blobs.get(cache_key)
            if hit is not None:
                self._detail_blobs.move_to_end(cache_key)
                return hit
        details_db = self._details_db(game)
        if details_db is not None:
            connection, connection_lock = details_db
            try:
                with connection_lock:
                    row = connection.execute(
                        _DETAILS_QUERY, (category, item_id)
                    ).fetchone()
                if row is None:
                    return None
                etag, gzipped = str(row[0]), bytes(row[1])
                blob = EncodedDbBlob(
                    etag=etag, raw=gzip.decompress(gzipped), gzipped=gzipped
                )
            except (sqlite3.Error, OSError, EOFError) as exc:
                raise DbUnavailableError(
                    f"{game} {category} DB 상세를 읽지 못했습니다: {item_id}"
                ) from exc
        else:
            raw = self._load_detail_table(game, category).get(item_id)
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
        expected_schema: int | None = None,
    ) -> tuple[str, EncodedDbBlob] | None:
        """설치된 트리 버전·스탬프·레이아웃 스키마와 일치할 때만 사전 빌드된 정적 트리 레이아웃을 반환한다."""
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
        if expected_schema is not None and manifest.get("treeLayoutSchema") != expected_schema:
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
        expected_schema: int | None = None,
    ) -> tuple[str, dict[str, Any]] | None:
        """사전 빌드된 정적 트리 레이아웃을 파이썬 dict로 반환한다."""
        found = self.get_tree_layout_blob(
            game,
            expected_version=expected_version,
            expected_stamp=expected_stamp,
            expected_schema=expected_schema,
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

    def snapshot_metas(self, game: GameId) -> list[dict[str, Any]]:
        """번들에 들어 있는 버전 스냅샷 메타데이터(캡처 순서). 이력이 없는 번들은 빈 목록."""
        history = self.manifest(game).get("history")
        if history is None:
            return []
        snapshots = history.get("snapshots") if isinstance(history, dict) else None
        if not isinstance(snapshots, list) or not all(
            isinstance(meta, dict) for meta in snapshots
        ):
            raise DbUnavailableError(
                f"{game} DB 매니페스트의 이력 형식이 올바르지 않습니다"
            )
        return list(snapshots)

    def get_history_blob(self, game: GameId) -> EncodedDbBlob:
        """스냅샷 목록과 최근 패치 비교(history.json.gz)의 압축 바이트와 ETag를 반환한다."""
        with self._lock:
            cached = self._history_blobs.get(game)
            if cached is not None:
                return cached
        with self._key_lock("history", game):
            with self._lock:
                cached = self._history_blobs.get(game)
                if cached is not None:
                    return cached
            blob = self._load_history_blob(game)
            with self._lock:
                self._history_blobs[game] = blob
            return blob

    def _load_history_blob(self, game: GameId) -> EncodedDbBlob:
        raw, compressed = self._read_gzip_file(game, "history", "history.json.gz")
        try:
            history = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise DbUnavailableError(f"{game} DB 이력을 파싱하지 못했습니다") from exc
        if not isinstance(history, dict):
            raise DbUnavailableError(f"{game} DB 이력 형식이 올바르지 않습니다")
        if "snapshotChangeSummaries" in history:
            return _encode_blob(raw, gzipped=compressed)

        # 구형 번들에서만 한 번 계산한다. 스냅샷 없는 요약 전용 번들은 원본을 유지한다.
        metas = history.get("snapshots", [])
        if not isinstance(metas, list) or not all(isinstance(m, dict) for m in metas):
            raise DbUnavailableError(f"{game} DB 스냅샷 목록 형식이 올바르지 않습니다")
        if len(metas) >= 2 and any(not meta.get("file") for meta in metas):
            return _encode_blob(raw, gzipped=compressed)
        if len(metas) >= 2 and any(
            not isinstance(m.get("snapshotId"), str)
            or not isinstance(m.get("treeVersion"), str)
            or not isinstance(m.get("capturedAt", 0), int)
            for m in metas
        ):
            raise DbUnavailableError(f"{game} DB 스냅샷 메타데이터가 올바르지 않습니다")
        try:
            with self._diff_lock:
                comparison = build_snapshot_comparisons(
                    metas, lambda meta: self._read_snapshot(game, meta)
                )
        except _MissingDbFile as exc:
            logging.getLogger(__name__).warning(
                "%s DB 이력의 버전별 집계 생략: %s", game, exc
            )
            return _encode_blob(raw, gzipped=compressed)
        except SnapshotMismatchError as exc:
            raise DbUnavailableError(str(exc)) from exc
        history.update(comparison)
        return _encode_blob(_json_bytes(history))

    def get_affixes_blob(self, game: GameId) -> EncodedDbBlob:
        """어픽스·크래프팅 풀(affixes.json.gz)의 압축 바이트와 ETag를 반환한다."""
        with self._lock:
            cached = self._affixes_blobs.get(game)
            if cached is not None:
                return cached
        raw, compressed = self._read_gzip_file(game, "affixes", "affixes.json.gz")
        blob = _encode_blob(raw, gzipped=compressed)
        with self._lock:
            self._affixes_blobs[game] = blob
            return blob

    def _read_snapshot(self, game: GameId, meta: dict[str, Any]) -> dict[str, Any]:
        snapshot_id = meta.get("snapshotId")
        if (
            not isinstance(snapshot_id, str)
            or VALID_DB_ID.fullmatch(snapshot_id) is None
            or meta.get("file") != f"{snapshot_id}.json.gz"
            or not isinstance(meta.get("sha256"), str)
        ):
            raise DbUnavailableError(f"{game} 스냅샷 메타데이터가 올바르지 않습니다")
        raw, _ = read_verified_gzip(
            self._game_dir(game) / "history" / f"{snapshot_id}.json.gz",
            meta,
            what=f"{game} 스냅샷",
        )
        try:
            content = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise DbUnavailableError(
                f"{game} 스냅샷 {snapshot_id}을 파싱하지 못했습니다"
            ) from exc
        if not isinstance(content, dict) or content.get("game") != game:
            raise DbUnavailableError(
                f"{game} 스냅샷 {snapshot_id} 형식이 올바르지 않습니다"
            )
        return content

    def _index_rows(self, game: GameId) -> dict[tuple[str, str], dict[str, Any]]:
        blob = self.get_index_blob(game)
        with self._lock:
            cached = self._index_row_cache.get(game)
            if cached is not None and cached[0] == blob.etag:
                return cached[1]
        with self._key_lock("indexRows", game):
            with self._lock:
                cached = self._index_row_cache.get(game)
                if cached is not None and cached[0] == blob.etag:
                    return cached[1]
            try:
                index = json.loads(blob.raw)
            except (ValueError, RecursionError) as exc:
                raise DbUnavailableError(
                    f"{game} DB 인덱스를 파싱하지 못했습니다"
                ) from exc
            if not isinstance(index, dict) or index.get("game") != game:
                raise DbUnavailableError(f"{game} DB 인덱스 형식이 올바르지 않습니다")
            rows = {}
            for category in _VALID_CATEGORIES:
                entries = index.get(category, [])
                if not isinstance(entries, list):
                    raise DbUnavailableError(
                        f"{game} {category} DB 인덱스 형식이 올바르지 않습니다"
                    )
                for row in entries:
                    if isinstance(row, dict) and isinstance(row.get("id"), str):
                        rows[(category, row["id"])] = row
            with self._lock:
                self._index_row_cache[game] = (blob.etag, rows)
            return rows

    def class_index(self, game: GameId) -> Mapping[str, DbBaseClass | DbAscendancy]:
        """정적 번들의 직업·전직·혈통만 조회 및 검색 색인에 공개한다."""
        with self._key_lock("classes", game):
            if game not in self._class_indexes:
                tree = self.get_tree_layout_data(game)
                if tree is None:
                    return {}
                version, layout = tree
                if layout.get("game") != game or layout.get("treeVersion") != version:
                    raise DbUnavailableError(
                        f"{game} 클래스 트리 버전이 일치하지 않습니다"
                    )
                try:
                    self._class_indexes[game] = _class_index(layout)
                except (KeyError, TypeError, AttributeError) as exc:
                    raise DbUnavailableError(
                        f"{game} 클래스 트리 형식이 올바르지 않습니다"
                    ) from exc
            return self._class_indexes[game]

    def _passive_view_nodes(
        self, game: GameId
    ) -> tuple[str, dict[str, str | None]] | None:
        layout = self.get_tree_layout_blob(game)
        if layout is None:
            return None
        tree_version, blob = layout
        with self._lock:
            cached = self._view_passive_nodes.get(game)
            if cached is not None and cached[:2] == (tree_version, blob.etag):
                return tree_version, cached[2]
        with self._key_lock("viewPassiveNodes", game):
            with self._lock:
                cached = self._view_passive_nodes.get(game)
                if cached is not None and cached[:2] == (tree_version, blob.etag):
                    return tree_version, cached[2]
            try:
                data = json.loads(blob.raw)
            except (ValueError, RecursionError):
                return None
            if (
                not isinstance(data, dict)
                or data.get("game") != game
                or data.get("treeVersion") != tree_version
                or not isinstance(data.get("nodes"), list)
            ):
                return None
            # DB 상세 주소는 표시에 쓰이는 variantId 대신 트리 노드의 id를 쓴다.
            nodes = {}
            for node in data["nodes"]:
                if not isinstance(node, dict) or type(node.get("id")) is not int:
                    continue
                name = node.get("name")
                nodes[str(node["id"])] = (
                    name if isinstance(name, str) and name else None
                )
            with self._lock:
                self._view_passive_nodes[game] = (tree_version, blob.etag, nodes)
            return tree_version, nodes

    def _passive_view_target(
        self, game: GameId, item_id: str
    ) -> tuple[dict[str, str | None], str] | None:
        version, separator, node_id = item_id.partition(":")
        if not separator:
            node_id = version
        if not re.fullmatch(r"[0-9]+", node_id):
            return None
        layout = self._passive_view_nodes(game)
        if layout is None:
            return None
        tree_version, nodes = layout
        if separator and tree_version != version:
            return None
        return nodes, node_id

    def validate_view_target(self, game: GameId, section: str, item_id: str) -> bool:
        """현재 정적 DB 번들에 있는 공개 조회 대상만 인정한다."""
        if game not in ("poe1", "poe2") or not isinstance(item_id, str):
            return False
        try:
            if section in _VALID_CATEGORIES:
                return bool(VALID_DB_ID.fullmatch(item_id)) and (
                    section,
                    item_id,
                ) in self._index_rows(game)
            if section == "classes":
                return bool(
                    VALID_DB_ID.fullmatch(item_id)
                ) and item_id in self.class_index(game)
            if section == "passives":
                target = self._passive_view_target(game, item_id)
                return target is not None and target[1] in target[0]
            if section == "history":
                pair = item_id.split("..")
                if (
                    len(pair) != 2
                    or pair[0] == pair[1]
                    or not all(VALID_DB_ID.fullmatch(part) for part in pair)
                ):
                    return False
                snapshots = {
                    snapshot_id
                    for meta in self.snapshot_metas(game)
                    if isinstance(snapshot_id := meta.get("snapshotId"), str)
                }
                return snapshots.issuperset(pair)
        except DbUnavailableError:
            return False
        return False

    def resolve_view_label(
        self, game: GameId, section: str, item_id: str
    ) -> tuple[str, str | None] | None:
        """인기 조회에 표시할 이름은 현재 공개 DB 번들에서 읽는다."""
        if game not in ("poe1", "poe2") or not isinstance(item_id, str):
            return None
        try:
            if section in _VALID_CATEGORIES and VALID_DB_ID.fullmatch(item_id):
                row = self._index_rows(game).get((section, item_id))
                if (
                    row is not None
                    and isinstance(name := row.get("name"), str)
                    and name
                ):
                    name_ko = row.get("nameKo")
                    return name, name_ko if isinstance(
                        name_ko, str
                    ) and name_ko else None
            if section == "classes" and VALID_DB_ID.fullmatch(item_id):
                entry = self.class_index(game).get(item_id)
                if entry is None:
                    return None
                try:
                    names = (
                        self._i18n_bundle.class_names(game)
                        if self._i18n_bundle is not None
                        else _installed_class_names().get(game, {})
                    )
                except I18nBundleError as exc:
                    logging.getLogger(__name__).warning(
                        "클래스 한국어 이름표를 읽지 못했습니다. %s", exc
                    )
                    return entry.name, None
                return entry.name, names.get(entry.name)
            if section == "passives":
                target = self._passive_view_target(game, item_id)
                if target is not None and (name := target[0].get(target[1])):
                    try:
                        name_ko = (
                            self._diff_names_ko(game).get("passives", {}).get(name)
                        )
                    except DbUnavailableError:
                        # 이전 번들에는 선택적 패시브 번역 표가 없을 수 있다.
                        name_ko = None
                    return name, name_ko if isinstance(
                        name_ko, str
                    ) and name_ko else None
        except DbUnavailableError:
            return None
        return None

    def _diff_names_ko(self, game: GameId) -> dict[str, dict[str, str]]:
        """인덱스 행이 없는 비교 항목(패시브, 사라진 항목)의 한국어 이름표(diff-names-ko.json.gz).

        빌드할 때 latestDiff에 쓴 것과 같은 표다. 이 표가 없는 번들은 이 기능 이전에 빌드된 것이므로
        이름을 비운 채 응답하지 않고 다시 빌드하라고 실패한다.
        """
        with self._lock:
            cached = self._diff_names.get(game)
            if cached is not None:
                return cached
        files = self.manifest(game).get("files")
        if not isinstance(files, dict) or not isinstance(
            files.get("diffNamesKo"), dict
        ):
            raise DbUnavailableError(
                f"{game} DB 번들에 패치 비교용 한국어 이름표가 없습니다. 번들을 다시 빌드하세요"
            )
        raw, _ = self._read_gzip_file(game, "diffNamesKo", "diff-names-ko.json.gz")
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise DbUnavailableError(
                f"{game} 패치 비교용 한국어 이름표를 파싱하지 못했습니다"
            ) from exc
        categories = data.get("categories") if isinstance(data, dict) else None
        if (
            not isinstance(categories, dict)
            or data.get("game") != game
            or not all(isinstance(table, dict) for table in categories.values())
        ):
            raise DbUnavailableError(
                f"{game} 패치 비교용 한국어 이름표 형식이 올바르지 않습니다"
            )
        names = {str(category): dict(table) for category, table in categories.items()}
        with self._lock:
            self._diff_names[game] = names
            return names

    def _cached_diff(self, key: tuple[GameId, str, str]) -> EncodedDbBlob | None:
        with self._lock:
            hit = self._diff_blobs.get(key)
            if hit is not None:
                self._diff_blobs.move_to_end(key)
            return hit

    def get_diff_blob(
        self, game: GameId, from_id: str, to_id: str
    ) -> EncodedDbBlob | None:
        """두 버전 스냅샷의 항목별 변경(DbPatchDiffPayload). 없는 스냅샷 ID면 None."""
        for snapshot_id in (from_id, to_id):
            if (
                not isinstance(snapshot_id, str)
                or VALID_DB_ID.fullmatch(snapshot_id) is None
            ):
                raise InvalidDbIdError(
                    f"올바르지 않은 스냅샷 ID 형식입니다: {snapshot_id!r}"
                )
        if from_id == to_id:
            raise InvalidDbIdError("비교할 두 스냅샷 ID가 같습니다")
        key = (game, from_id, to_id)
        hit = self._cached_diff(key)
        if hit is not None:
            return hit
        metas = {meta.get("snapshotId"): meta for meta in self.snapshot_metas(game)}
        from_meta, to_meta = metas.get(from_id), metas.get(to_id)
        if from_meta is None or to_meta is None:
            return None
        with self._diff_lock:
            hit = self._cached_diff(key)
            if hit is not None:
                return hit
            before = self._read_snapshot(game, from_meta)
            after = self._read_snapshot(game, to_meta)
            try:
                diff = diff_snapshots(before, after)
            except SnapshotMismatchError as exc:
                raise DbUnavailableError(str(exc)) from exc
            del before, after
            payload = build_patch_payload(
                game,
                from_meta=from_meta,
                to_meta=to_meta,
                diff=diff,
                index_rows=self._index_rows(game),
                names_ko=self._diff_names_ko(game),
            )
            blob = _encode_blob(_json_bytes(payload))
            with self._lock:
                self._diff_blobs[key] = blob
                while len(self._diff_blobs) > _MAX_DIFF_BLOB_CACHE:
                    self._diff_blobs.popitem(last=False)
            return blob
