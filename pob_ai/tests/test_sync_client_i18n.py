"""pob_ai/scripts/sync_client_i18n.py 단위 · 회귀 테스트."""

from __future__ import annotations

import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from typing import Any

import pytest

from pob_ai.scripts import ggpk_runtime
from pob_ai.scripts import sync_client_i18n as sci
from pob_ai.web.localization import LocalizationCatalog, LocalizationUnavailableError
from pob_ai.web.localization_local import LocalDictionaryError


def test_compile_game_dictionary_uses_only_the_requested_client_text() -> None:
    raw = {
        "nodesById": {"42": {"en": "Fire", "name": "火"}},
        "nodeNames": {"Fire": "火"},
        "classes": {"Witch": "ウィッチ"},
        "items": {"Ruby Ring": "ルビーの指輪"},
        "gems": {"Moonbeam": "月光", "Example II": "例 II"},
        "statPairs": [
            ["Gain +{3} Life per {1} Mana", "マナ{1}ごとにライフ+{3}"],
            ["Cannot Ignite\n+{0} to Life", "発火できない\nライフ+{0}"],
            ["Adds {0} to {1} Damage", "{0}のダメージを追加"],
        ],
        "exactPairs": [["Cost\nMana", "コスト\nマナ"]],
        "flavourPairs": [["Shadow", "影"]],
        "keywords": {"Old": {"termKo": "별도 한국어 키워드"}},
    }
    result = sci.compile_game_dictionary(raw, "poe2", "ja")
    assert result["lang"] == "ja" and result["game"] == "poe2"
    for field in ("nodesById", "nodeNames", "classes", "items"):
        assert result[field] == raw[field]
    assert result["gems"]["Moonbeams"] == "月光"
    assert result["gems"]["Example I"] == "例 I"
    assert result["exactStats"]["Cannot Ignite"] == "発火できない"
    assert result["exactStats"]["Cost"] == "コスト"
    assert result["exactStats"]["Shadow"] == "影"
    assert "keywords" not in result
    assert result["statTemplates"] == [
        {"en": "Gain +# Life per # Mana", "text": "マナ{1}ごとにライフ+{0}"},
        {"en": "Cannot Ignite\n+# to Life", "text": "発火できない\nライフ+#"},
        {"en": "+# to Life", "text": "ライフ+#"},
    ]


@pytest.mark.parametrize(
    "section, entries",
    [
        ("nodesById", {"42": {"en": "Fire", "name": "화염"}}),
        ("items", {"Ruby Ring": "루비 반지"}),
        ("statPairs", [["Gain {0} Life", "ライフ{0} 획득"]]),
        ("flavourPairs", [["Shadow", "그림자"]]),
    ],
)
def test_compile_game_dictionary_rejects_korean_leakage(
    section: str, entries: Any
) -> None:
    with pytest.raises(sci.ClientI18nError, match=section):
        sci.compile_game_dictionary({section: entries}, "poe1", "ja")


def test_japanese_poe2_names_only_use_verified_client_aliases() -> None:
    raw = {
        "gems": {
            "Companion: {0}": "コンパニオン：{0}",
            "Soul Crystal: {0}": "ソウルクリスタル: {0}",
            "Oisín's Oath": "オシーンの誓い",
            "Mórrigan's Insight": "モリガンの洞察",
            "Árc": "アーク",
            "Àrc": "別のアーク",
        },
        "items": {
            "Mjölner": "ミョルナー",
            "Legacy of Mjölner": "ミョルナーの遺産",
            "Horns of Brynden": "ブリンデンの角笛",
            "The Biting Gale": "凍てつく旋風",
        },
    }
    ja = sci.compile_game_dictionary(raw, "poe2", "ja")
    assert ja["gems"]["Tamed Companion"] == "コンパニオン"
    assert ja["gems"]["Oisin's Oath"] == "オシーンの誓い"
    assert ja["gems"]["Morrigan's Insight"] == "モリガンの洞察"
    assert "Arc" not in ja["gems"]
    assert "Soul Crystal" not in ja["gems"]
    assert ja["items"]["Mjolner"] == "ミョルナー"
    assert ja["items"]["Legacy of Mjolner"] == "ミョルナーの遺産"
    assert "Horns of Bynden" not in ja["items"]
    assert "Kingsguard" not in ja["items"]

    stash = {"en": "Horns of Brynden", "ja": "ブリンデンの角笛", "inStash": True}
    source = dict(raw, clipboard={"uniqueWords": [stash]})
    verified = sci.compile_game_dictionary(source, "poe2", "ja")
    assert verified["items"]["Horns of Bynden"] == stash["ja"]
    direct = dict(
        source, items={**raw["items"], "Mjolner": "直接", "Horns of Bynden": "直接"}
    )
    items = sci.compile_game_dictionary(direct, "poe2", "ja")["items"]
    assert items["Mjolner"] == items["Horns of Bynden"] == "直接"
    for other in (
        sci.compile_game_dictionary(source, "poe1", "ja"),
        sci.compile_game_dictionary(source, "poe2", "ko"),
    ):
        assert other["items"] == raw["items"] and other["gems"] == raw["gems"]


def test_compile_raw_extraction_majority_vote_exact_lines_and_tier_aliases() -> None:
    raw = {
        "nodesById": {
            "101": {"name": "비전 궁술", "en": "Arcane Archery"},
            "invalid": {"name": "무시됨"},
        },
        "nodeNames": {"Arcane Archery": "비전 궁술"},
        "classes": {"Duelist": "듀얼리스트"},
        "gems": {
            "Ambrosia II": "암브로시아 II",
            "Decompose": "부패",
            "Moonbeam": "달의 광선",
            "Poison Pustule": "독성 농포",
            "Toxic Pustule": "맹독성 농포",
        },
        "items": {"Short Bow": "단궁"},
        "exactPairs": [
            [
                "Base\nConsumes Mana Flask",
                "기본\n마나 플라스크 소모",
            ]
        ],
        "flavourPairs": [
            ["Forged in shadow.", "어둠 속에서 벼려졌다."],
        ],
        "statPairs": [
            # 글로벌 우선 다수결 확인: '폭발 반경 {0}미터' 2표 vs '폭발 반경 +{0}미터' 1표
            ["Explosion radius is {0} metres", "폭발 반경 {0}미터"],
            ["Explosion radius is {0} metres", "폭발 반경 {0}미터"],
            ["Explosion radius is {0} metres", "폭발 반경 +{0}미터"],
            # 유효하지 않은 플레이스홀더 개수 불일치 템플릿은 필터링
            ["Deals {0} to {1} Damage", "피해 {0}"],
            # {0} 없는 고정 문구 -> exactStats
            ["Cannot Poison", "중독 불가"],
        ],
        "keywords": {
            "Snare": {
                "termEn": "Snare",
                "termKo": "속박",
                "definitionEn": "Immobilises enemies.",
                "definitionKo": "적을 속박합니다.",
            }
        },
    }

    ko_payload, kw_payload = sci.compile_raw_extraction(raw, "poe2")
    assert ko_payload["nodesById"] == {
        "101": {"name": "비전 궁술", "en": "Arcane Archery"}
    }
    assert ko_payload["gems"]["Ambrosia"] == "암브로시아"
    assert ko_payload["gems"]["Ambrosia I"] == "암브로시아 I"
    assert ko_payload["gems"]["Ambrosia II"] == "암브로시아 II"
    assert ko_payload["gems"]["Moonbeams"] == "달의 광선"
    assert ko_payload["gems"]["Toxic Pustules"] == "독성 농포"
    assert ko_payload["exactStats"]["Cannot Poison"] == "중독 불가"
    assert ko_payload["exactStats"]["Base"] == "기본"
    assert ko_payload["exactStats"]["Forged in shadow."] == "어둠 속에서 벼려졌다."
    tpls = {row["en"]: row["ko"] for row in ko_payload["statTemplates"]}
    assert tpls["Explosion radius is # metres"] == "폭발 반경 #미터"
    assert "Deals # to # Damage" not in tpls
    assert kw_payload is not None and "Snare" in kw_payload["keywords"]

    _, poe1_kw = sci.compile_raw_extraction(raw, "poe1")
    assert poe1_kw is None


def test_trade_bases_survive_poe2_korean_export_and_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    groups = {
        "Waystones": {
            "ko": "경로석",
            "bases": ["Waystone (Tier 15)"],
            "prefixes": ["지옥불의"],
            "suffixes": ["숙적"],
        },
        "Uncut Skill Gems": {
            "ko": "미가공 스킬 젬",
            "bases": ["Uncut Skill Gem (Level 10)"],
            "prefixes": [],
            "suffixes": [],
        },
    }
    raw = {
        "items": {"Waystone (Tier 15)": "경로석 (15등급)"},
        "gems": {"Uncut Skill Gem (Level 10)": "미가공 스킬 젬 (10레벨)"},
    }
    assert "tradeBases" not in sci.compile_raw_extraction(raw, "poe2")[0]
    source = dict(raw, tradeBases=groups)
    assert "tradeBases" not in sci.compile_raw_extraction(source, "poe1")[0]
    ja = {"items": {"Ruby Ring": "ルビーの指輪"}, "tradeBases": groups}
    assert "tradeBases" not in sci.compile_game_dictionary(ja, "poe2", "ja")

    ko, keywords = sci.compile_raw_extraction(source, "poe2")
    export = sci.write_local_exports(tmp_path, "poe2", ko, keywords)
    monkeypatch.setenv("POE2_CLIENT_DIR", str(tmp_path))
    monkeypatch.setenv("POE2_KO_DICTIONARY", export["koPath"])

    def offline(_url: str) -> Any:
        raise ValueError("offline")

    catalog = LocalizationCatalog(tmp_path / "cache", fetch_json=offline)
    assert catalog.get("poe2")["tradeBases"] == groups
    snapshot = catalog.read_cached_snapshot("poe2")
    assert snapshot["data"]["tradeBases"] == groups
    snapshot["data"]["items"].clear()
    (catalog.cache_dir / "poe2_ko.json").write_text(
        json.dumps(snapshot), encoding="utf-8"
    )
    with pytest.raises(LocalizationUnavailableError):
        catalog.read_cached_snapshot("poe2")


def test_trade_bases_reject_malformed_or_ambiguous_classes() -> None:
    row = {
        "ko": "경로석",
        "bases": ["Waystone (Tier 15)"],
        "prefixes": [],
        "suffixes": [],
    }
    for invalid in (
        None,
        {"": row},
        {"Waystones": row, "Relics": row},
        {"Waystones": dict(row, ko="  ")},
        {"Waystones": dict(row, bases=[])},
        {"Waystones": dict(row, bases=["Unknown"])},
        {"Waystones": dict(row, prefixes="지옥불의")},
        {"Waystones": dict(row, suffixes=[None])},
    ):
        raw = {
            "items": {"Waystone (Tier 15)": "경로석 (15등급)"},
            "tradeBases": invalid,
        }
        with pytest.raises(LocalDictionaryError, match="tradeBases"):
            sci.compile_raw_extraction(raw, "poe2")


def test_update_unique_flavour_bundle_preserves_other_game_and_matches_variants(
    tmp_path: Path,
) -> None:
    bundle_path = tmp_path / "unique_flavour.json.gz"
    initial = {
        "poe1": {
            "Abberath's Horn": {
                "en": ["Goat King"],
                "ko": ["염소왕"],
            }
        },
        "poe2": {
            "Mist Whisper": {"en": ["For lonely travelers."]},
            "Smart Quote": {"en": ["\u201cLook\u2019s sharp.\u201d"]},
            "NoMatch": {"en": ["Removed unique flavour"]},
        },
    }
    bundle_path.write_bytes(
        gzip.compress(json.dumps(initial, ensure_ascii=False).encode("utf-8"), mtime=0)
    )

    lua_path = tmp_path / "FlavourText.lua"
    lua_path.write_text(
        '-- auto\nreturn {\n\t{\n\t\t["id"] = "U1",\n\t\t["name"] = "Northpaw",\n\t\t["text"] = {\n\t\t\t"Fight like a wolf.",\n\t\t},\n\t},\n}\n',
        encoding="utf-8",
    )
    pairs = [
        ["For lonely travellers.", "외로운 여행자들을 위하여."],
        ['"Look\'s sharp."', '"날카로워 보이는군."'],
        ["Fight like a wolf.", "늑대처럼 싸워라."],
    ]

    stats = sci.update_unique_flavour_bundle(bundle_path, "poe2", pairs, lua_path)
    assert stats["filledExisting"] == 2
    assert stats["addedNew"] == 1
    assert stats["addedWithKo"] == 1
    assert stats["afterWithKo"] == 3
    assert stats["missingKoCount"] == 1

    updated = json.loads(gzip.decompress(bundle_path.read_bytes()).decode("utf-8"))
    # poe1은 1바이트도 변형되지 않는다
    assert updated["poe1"] == initial["poe1"]
    assert updated["poe2"]["Mist Whisper"]["ko"] == ["외로운 여행자들을 위하여."]
    assert updated["poe2"]["Smart Quote"]["ko"] == ['"날카로워 보이는군."']
    assert updated["poe2"]["Northpaw"]["ko"] == ["늑대처럼 싸워라."]
    assert "ko" not in updated["poe2"]["NoMatch"]


def test_audit_and_prune_mt_cache_handles_official_rules_and_modes(
    tmp_path: Path,
) -> None:
    mt_path = tmp_path / "mt_cache_ko.json"
    entries_en = {
        "Grants Skill: Level (1-20) Decompose": "부여 스킬: 레벨(1-20) 분해",
        "Explosion radius is 1.8 metres": "폭발 반경은 1.8미터",
        "Allocates Arcane Archery": "비전 궁술 할당(임시)",
        "His enemy was for endurance forged.": "임시 플레이버",
        "Unmapped custom line": "아직 공식 번역 없음",
    }
    initial_mt = {
        sha256(k.encode("utf-8")).hexdigest(): v for k, v in entries_en.items()
    }
    unknown_hash = "f" * 64
    initial_mt[unknown_hash] = "알 수 없는 해시"
    mt_path.write_text(json.dumps(initial_mt, ensure_ascii=False), encoding="utf-8")

    game_dicts: dict[Any, Any] = {
        "poe2": {
            "exactStats": {},
            "nodeNames": {"Arcane Archery": "비전 궁술"},
            "gems": {"Decompose": "부패"},
            "items": {},
            "statTemplates": [
                {"en": "Explosion radius is # metres", "ko": "폭발 반경 #미터"}
            ],
        }
    }
    flavour_bundle = {
        "poe2": {
            "Ab Aeterno": {
                "en": ["His enemy was for endurance forged."],
                "ko": ["그의 적은 인내력 있게 만들어졌다."],
            }
        }
    }

    audit_res = sci.audit_and_prune_mt_cache(
        mt_path,
        game_dicts,
        flavour_bundle,
        mode="audit",
        extra_candidates=entries_en.keys(),
    )
    assert audit_res["beforeCount"] == 6
    assert len(audit_res["replaced"]) == 4
    assert len(audit_res["untranslatedKnown"]) == 1
    assert audit_res["unidentifiedCount"] == 1
    assert len(json.loads(mt_path.read_text(encoding="utf-8"))) == 6

    prune_res = sci.audit_and_prune_mt_cache(
        mt_path,
        game_dicts,
        flavour_bundle,
        mode="prune",
        extra_candidates=entries_en.keys(),
    )
    assert prune_res["removedCount"] == 4
    assert prune_res["afterCount"] == 2
    remaining = json.loads(mt_path.read_text(encoding="utf-8"))
    assert sha256(b"Unmapped custom line").hexdigest() in remaining
    assert unknown_hash in remaining

    clear_res = sci.audit_and_prune_mt_cache(
        mt_path, game_dicts, flavour_bundle, mode="clear"
    )
    assert clear_res["afterCount"] == 0
    assert json.loads(mt_path.read_text(encoding="utf-8")) == {}


def test_run_ggpk_extract_retries_once_on_schema_mismatch_and_fails_loud(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "Content.ggpk"
    archive.write_bytes(b"ggpk")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    schema_v1 = runtime / "schema.min.json"
    schema_v2 = runtime / "schema_refreshed.min.json"
    schema_v1.write_text('{"tables":[]}', encoding="utf-8")
    schema_v2.write_text('{"tables":[]}', encoding="utf-8")
    raw_out = tmp_path / "raw_poe2.json"

    monkeypatch.setattr(sci.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(sci, "ensure_extractor_runtime", lambda r: r)

    refresh_calls: list[bool] = []

    def fake_schema(
        runtime_dir: Path,
        *,
        refresh: bool = False,
        schema_override: Path | None = None,
        max_age_hours: float = 24.0,
    ) -> tuple[Path, bool]:
        refresh_calls.append(refresh)
        return (schema_v2, True) if refresh else (schema_v1, False)

    monkeypatch.setattr(sci, "ensure_schema_file", fake_schema)

    attempt_cmds: list[list[str]] = []

    def fake_run_retry_ok(
        cmd: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        attempt_cmds.append(cmd)
        if len(attempt_cmds) == 1:
            return subprocess.CompletedProcess(
                cmd, 2, "", "SCHEMA_MISMATCH:PassiveSkills:409:413"
            )
        raw_out.write_text('{"meta":{"game":"poe2"}}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, '{"ok":true}\n', "")

    monkeypatch.setattr(sci.subprocess, "run", fake_run_retry_ok)
    res = sci.run_ggpk_extract("poe2", archive, runtime, raw_out)
    assert res["ok"] is True
    assert refresh_calls == [False, True]
    assert len(attempt_cmds) == 2

    # 재시도 후에도 exit=2이면 즉시 Fail-Loud 실패한다
    attempt_cmds.clear()
    refresh_calls.clear()

    def fake_run_always_mismatch(
        cmd: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        attempt_cmds.append(cmd)
        return subprocess.CompletedProcess(
            cmd, 2, "", "SCHEMA_MISMATCH:PassiveSkills:409:413"
        )

    monkeypatch.setattr(sci.subprocess, "run", fake_run_always_mismatch)
    with pytest.raises(sci.ClientI18nError, match="SCHEMA_MISMATCH:PassiveSkills"):
        sci.run_ggpk_extract("poe2", archive, runtime, raw_out)
    assert len(attempt_cmds) == 2


def test_run_ggpk_extract_allows_trailing_extension_after_schema_refresh_unless_strict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "Content.ggpk"
    archive.write_bytes(b"ggpk")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    schema_v1 = runtime / "schema.min.json"
    schema_v2 = runtime / "schema_refreshed.min.json"
    schema_v1.write_text('{"tables":[]}', encoding="utf-8")
    schema_v2.write_text('{"tables":[]}', encoding="utf-8")
    raw_out = tmp_path / "raw_poe2.json"

    monkeypatch.setattr(sci.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(sci, "ensure_extractor_runtime", lambda r: r)

    refresh_calls: list[bool] = []

    def fake_schema(
        runtime_dir: Path,
        *,
        refresh: bool = False,
        schema_override: Path | None = None,
        max_age_hours: float = 24.0,
    ) -> tuple[Path, bool]:
        refresh_calls.append(refresh)
        return (schema_v2, True) if refresh else (schema_v1, False)

    monkeypatch.setattr(sci, "ensure_schema_file", fake_schema)

    attempt_cmds: list[list[str]] = []

    def fake_run_trailing(
        cmd: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        attempt_cmds.append(cmd)
        if "--allow-trailing-columns" not in cmd:
            return subprocess.CompletedProcess(
                cmd, 2, "", "SCHEMA_TRAILING_EXTENSION:BaseItemTypes:360:365"
            )
        raw_out.write_text('{"meta":{"game":"poe2"}}', encoding="utf-8")
        return subprocess.CompletedProcess(
            cmd, 0, '{"ok":true,"warnings":["후행 컬럼 확장 감지"]}\n', ""
        )

    monkeypatch.setattr(sci.subprocess, "run", fake_run_trailing)
    res = sci.run_ggpk_extract("poe2", archive, runtime, raw_out)
    assert res["ok"] is True
    assert refresh_calls == [False, True]
    assert len(attempt_cmds) == 3
    assert "--allow-trailing-columns" not in attempt_cmds[1]
    assert "--allow-trailing-columns" in attempt_cmds[2]

    # strict_schema=True면 후행 컬럼 확장을 허용하지 않고 Fail-Loud 실패한다
    attempt_cmds.clear()
    refresh_calls.clear()
    with pytest.raises(
        sci.ClientI18nError, match="SCHEMA_TRAILING_EXTENSION:BaseItemTypes"
    ):
        sci.run_ggpk_extract("poe2", archive, runtime, raw_out, strict_schema=True)
    assert len(attempt_cmds) == 2


def test_shared_archive_discovery_accepts_steam_paths_and_keeps_install_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = tmp_path / "Path of Exile 2"
    bundles = install / "Bundles2"
    bundles.mkdir(parents=True)
    index = bundles / "_.index.bin"
    index.write_bytes(b"bundle index")
    export_dir = install / "pob-ai-i18n"
    export_dir.mkdir()
    dictionary = export_dir / "ko.json"
    dictionary.write_bytes(b"{}")
    monkeypatch.setenv("POE2_CLIENT_DIR", str(install))
    monkeypatch.delenv("POE2_KO_DICTIONARY", raising=False)

    inputs = ggpk_runtime.discover_client_inputs("poe2")
    assert inputs.archive == index
    assert inputs.export == dictionary
    assert ggpk_runtime.resolve_client_root(inputs) == install
    assert ggpk_runtime.discover_client_archive("poe2", bundles) == index
    assert ggpk_runtime.discover_client_archive("poe2", index) == index

    standalone = install / "Content.ggpk"
    standalone.write_bytes(b"GGPK")
    assert ggpk_runtime.discover_client_archive("poe2", install) == standalone
    monkeypatch.setenv("POE2_CLIENT_DIR", str(bundles))
    assert ggpk_runtime.discover_client_archive("poe2") == index

    with pytest.raises(ggpk_runtime.GgpkRuntimeError, match="아카이브가 없습니다"):
        ggpk_runtime.discover_client_archive("poe2", tmp_path / "missing")


def test_shared_schema_override_does_not_bootstrap_or_change_cached_runtime(
    tmp_path: Path,
) -> None:
    override = tmp_path / "override.min.json"
    override.write_text('{"tables":[]}', encoding="utf-8")
    missing_runtime = tmp_path / "runtime"
    assert ggpk_runtime.ensure_schema_file(
        missing_runtime, schema_override=override
    ) == (override, False)
    assert not missing_runtime.exists()

    override.write_text('{"tables":null}', encoding="utf-8")
    with pytest.raises(ggpk_runtime.GgpkRuntimeError, match="스키마|schema.min.json"):
        ggpk_runtime.ensure_schema_file(missing_runtime, schema_override=override)
    assert not missing_runtime.exists()


def test_shared_json_write_keeps_canonical_bytes_and_digest_through_gzip(
    tmp_path: Path,
) -> None:
    document = {"젬": ["시전 속도", 4.2]}
    raw_path = tmp_path / "plain.json"
    gzip_path = tmp_path / "compressed.json.gz"
    for path in (raw_path, gzip_path):
        count = ggpk_runtime.write_json(path, document)
        original = path.read_bytes()
        assert len(original) == count
        assert ggpk_runtime.write_json(path, document) == count
        assert path.read_bytes() == original

    raw = raw_path.read_bytes()
    assert gzip.decompress(gzip_path.read_bytes()) == raw
    assert ggpk_runtime.read_json_with_digest(gzip_path) == (
        document,
        sha256(raw).hexdigest(),
    )
    assert not list(tmp_path.glob(".*.tmp"))


def test_compile_raw_extraction_preserves_client_string_grants_and_poe2_passive_aliases() -> (
    None
):
    raw = {
        "nodesById": {"5252": {"name": "번개 타격", "en": "Lightning Strikes"}},
        "nodeNames": {"Lightning Strikes": "번개 타격"},
        "classes": {"Master at Arms": "마스터 앳 암즈"},
        "gems": {},
        "items": {},
        "exactPairs": [],
        "statPairs": [
            ["Grants {0} Passive Skill Point", "패시브 스킬 포인트 {0}포인트 제공"],
            [
                "{0} Passive Skill Points become Weapon Set Skill Points",
                "패시브 스킬 포인트 {0}포인트가 무기 세트 패시브 스킬 포인트가 됨",
            ],
            [
                "Conduit of the Stormy Seas also Triggers Brinerot Arc when you use a Strike within its radius",
                "폭풍이 치는 바다의 도관 반경 내에서 플레이어가 타격 사용 시 부패한 염수단 연쇄 번개도 발동",
            ],
            [
                "Your Melee Totems can be Overgrown\n\nSkills used by Overgrown Totems have:\n•Fissures Branch an additional time",
                "플레이어의 근접 토템이 과성장할 수 있음\n\n과성장한 토템이 사용하는 스킬에 다음 효과 적용:\n•균열이 1회 추가로 파생",
            ],
            [
                "Molten Eruptions have a {0}% chance to grant Redblade-Forged on Hit",
                "녹아내린 분출이 적에게 명중하면 {0}% 확률로 적검단 용광로 중첩 1개 획득",
            ],
        ],
        "flavourPairs": [],
        "keywords": {},
    }

    ko_payload, _ = sci.compile_raw_extraction(raw, "poe2")
    templates = {row["en"]: row["ko"] for row in ko_payload["statTemplates"]}
    exact = ko_payload["exactStats"]

    assert (
        templates["Grants # Passive Skill Point"] == "패시브 스킬 포인트 #포인트 제공"
    )
    assert (
        templates["# Passive Skill Points become Weapon Set Skill Points"]
        == "패시브 스킬 포인트 #포인트가 무기 세트 패시브 스킬 포인트가 됨"
    )
    assert (
        exact[
            "Conduit of the Stormy Seas also Triggers Brinerot Arc when you use a Strike within the its radius"
        ]
        == "폭풍이 치는 바다의 도관 반경 내에서 플레이어가 타격 사용 시 부패한 염수단 연쇄 번개도 발동"
    )
    assert exact["Fissures Branch an additional time"] == "균열이 1회 추가로 파생"
    assert (
        exact["Molten Eruptions grant Redblade-Forged on Hit"]
        == "녹아내린 분출이 적에게 명중하면 적검단 용광로 중첩 1개 획득"
    )
