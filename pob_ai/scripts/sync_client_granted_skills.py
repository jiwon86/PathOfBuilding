"""PoE 2 1.0 DB에서 빠진 부여 스킬과 기존 스킬의 표시명 별칭을 추출한다.

python -m pob_ai.scripts.sync_client_granted_skills [--archive ...] [--out ...]
"""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path

from pob_ai.scripts.ggpk_runtime import (
    DEFAULT_RUNTIME_DIR,
    GgpkRuntimeError,
    discover_client_archive,
    json_bytes,
    read_json,
    write_json,
)
from pob_ai.scripts.sync_client_gems import (
    CLIENT_VERSION,
    NEW_GEMS_PATH,
    RELEASE_SNAPSHOT,
    _extract_client,
    _grant_names,
    _load_release_snapshot,
    _new_gem_detail,
    _PlayerDescriptions,
    _release_name,
)
from pob_ai.web.build_db_bundle import slugify

PACK_PATH = NEW_GEMS_PATH.with_name("client_granted_skills_1_0.json.gz")
# 패치 번호가 없는 DAT에는 검토한 1.0 원본의 지문을 사용한다.
TABLES_SHA256 = "e4a3083f8f8bc09c5b65fa085ad216e855e4b0e7a6d22891ce45952a92d1dfcf"
CSD_SHA256 = "01e0c7c17c3443cb67de1089aeb8a56fb11bdc8d262956afe8589ec174d750ee"
TREE_GRANTS = {
    "CommandWaterDjinnGroundBurstPlayer": 10561,
    "CommandWaterDjinnESRechargePlayer": 43426,
    "CommandWaterDjinnOasisPlayer": 45602,
    "CommandFireDjinnMassFusillade": 14131,
    "CommandFireDjinnMeteorPlayer": 25683,
    "CommandFireDjinnFireRunesPlayer": 64591,
    "CommandSandDjinnExplosiveTeleportPlayer": 23265,
    "CommandSandDjinnHandSlamPlayer": 25653,
    "QueensProcessionReservationPlayer": 38813,
}
ITEM_GRANTS = (
    "AbyssalPactPlayer",
    "DarkPactPlayer",
    "AbyssalLivingBomb",
    "GraveCommandPlayer",
    "DarkTempestPlayer",
)
ALIAS_EFFECTS = ("CrossbowRequiemAmmoPlayer", "SummonSkeletalWarriorsPlayer")
EFFECTS = (*TREE_GRANTS, *ITEM_GRANTS, *ALIAS_EFFECTS)


def _verify_sources(files: dict, expected: str) -> str:
    digest = sha256(json_bytes(files, sort_keys=True)).hexdigest()
    if digest != expected:
        raise GgpkRuntimeError(f"검토한 PoE 2 1.0 원본과 지문이 다릅니다: {digest}")
    return digest


def _grant_source(
    gem: dict, effect_id: str, evidence: dict, grants: list, passives: dict
) -> dict:
    if effect_id in TREE_GRANTS:
        graph_id = TREE_GRANTS[effect_id]
        node = passives[str(graph_id)]
        matches = [
            row
            for row in grants
            if row["skillGemRow"] == gem["nativeRow"]
            and row["graphId"] == graph_id
            and row["ascendancy"] == node["fields"]["ascendancy"]
        ]
        if len(matches) != 1 or _release_name(gem["name"]) not in _grant_names(node):
            raise GgpkRuntimeError(f"트리 스킬 부여 근거 불일치: {effect_id}")
        return {"grants": matches}
    if not (evidence["bases"] or evidence["mods"]):
        raise GgpkRuntimeError(f"아이템 스킬 부여 근거 누락: {effect_id}")
    return {
        "itemInherentSkills": evidence["bases"],
        "modGrantedSkills": evidence["mods"],
    }


def make_granted_skills(client: dict) -> dict:
    catalogue = client["playerCatalogue"]
    granted = client["grantedSkills"]
    tables = {
        meta["path"]: meta["sha256"]
        for group in (
            client["tables"],
            catalogue["localization"],
            *granted["localization"].values(),
        )
        for meta in group.values()
    }
    digest = _verify_sources(tables, TABLES_SHA256)
    snapshot, base = _load_release_snapshot(
        read_json(PACK_PATH.with_name("manifest.json")), RELEASE_SNAPSHOT
    )
    existing = set(base["gems"]) | {
        row["id"] for row in read_json(NEW_GEMS_PATH)["gems"]
    }
    descriptions = _PlayerDescriptions(catalogue)
    rows, sources, aliases, alias_sources = [], {}, {}, {}
    remaining = set(EFFECTS)
    for gem, evidence in zip(client["gems"], granted["entries"], strict=True):
        primary = [e for e in gem["effects"] if e["role"] == "primary"]
        if (
            len(primary) != 1
            or gem["isSupport"] is not False
            or gem["internalMarker"]
            or evidence["skillGemRow"] != gem["nativeRow"]
            or len(evidence["displays"]) != 1
        ):
            raise GgpkRuntimeError(
                f"부여 스킬의 기본 효과 또는 표시 스킬이 모호합니다: {gem['gameId']}"
            )
        effect = primary[0]
        effect_id = effect["effectId"]
        display = evidence["displays"][0]
        if effect_id not in remaining or not display["icon"]:
            raise GgpkRuntimeError(f"누락 또는 중복된 부여 스킬 정보: {effect_id}")
        remaining.remove(effect_id)
        key = slugify(gem["name"])
        proof = {
            "gameId": gem["gameId"],
            "skillGemRow": gem["nativeRow"],
            "effectId": effect_id,
            "activeSkillId": effect["activeSkillId"],
            "iconEffectId": display["effectId"],
            "displaySkillId": display["activeSkillId"],
            "icon": display["icon"],
            **_grant_source(
                gem, effect_id, evidence, catalogue["grants"], base["passives"]
            ),
        }
        if effect_id in ALIAS_EFFECTS:
            alias = display["en"]["name"]
            if (
                base["gems"].get(key, {}).get("name") != gem["name"]
                or not alias
                or slugify(alias) in existing
            ):
                raise GgpkRuntimeError(f"기존 부여 스킬 별칭 불일치: {effect_id}")
            aliases[key] = [alias]
            alias_sources[key] = proof
            continue
        extra = catalogue["entries"][gem["nativeRow"]]
        variant = extra["variants"][effect["variantIndex"]]
        if (
            key in existing
            or key in sources
            or variant["effectId"] != effect_id
            or display["en"]["name"] != gem["name"]
            or display["ko"]["name"] != extra["nameKo"]
            or not all(
                display[lang]["name"] and display[lang]["description"]
                for lang in ("en", "ko", "ja")
            )
        ):
            raise GgpkRuntimeError(f"부여 스킬 이름 또는 설명 불일치: {effect_id}")
        sources[key] = proof
        # 명령의 소모량과 시전 시간은 플레이어 효과를 유지하고 설명만 고유 스킬에서 가져온다.
        detail = _new_gem_detail(
            gem,
            effect,
            extra,
            {**variant, "description": display["en"]["description"]},
            proof,
            descriptions,
            catalogue["statSetLabels"],
        )
        for tip in detail["levelTooltips"].values():
            tip.update(
                isGem=False,
                gemType="Granted Skill",
                tagString=detail["tagString"],
                nameKo=display["ko"]["name"],
                nameJa=display["ja"]["name"],
                descriptionKo=display["ko"]["description"],
                descriptionJa=display["ja"]["description"],
            )
        rows.append(
            {
                "id": key,
                **detail,
                "nameJa": display["ja"]["name"],
                "effectId": effect_id,
                "iconEffectId": display["effectId"],
                "fromItem": effect_id in ITEM_GRANTS,
            }
        )
    if remaining or descriptions.missing_scopes:
        raise GgpkRuntimeError(
            f"부여 스킬 또는 CSD 누락: {sorted(remaining)}, {sorted(descriptions.missing_scopes)}"
        )
    csd = {p: descriptions.files[p]["sha256"] for p in sorted(descriptions.scopes)}
    return {
        "schemaVersion": 1,
        "game": "poe2",
        "treeVersion": "1_0",
        "targetGameVersion": CLIENT_VERSION,
        "counts": {
            "total": len(rows),
            "fromTree": len(TREE_GRANTS),
            "fromItem": len(ITEM_GRANTS),
        },
        "gems": sorted(rows, key=lambda row: row["id"]),
        "lookupAliases": aliases,
        "provenance": {
            "archive": client["archive"],
            "datSchemaVersion": client["datSchemaVersion"],
            "nativeTables": tables,
            "nativeTablesSha256": digest,
            "statDescriptionFiles": csd,
            "statDescriptionFilesSha256": _verify_sources(csd, CSD_SHA256),
            "comparisonSnapshots": {RELEASE_SNAPSHOT: snapshot["sha256"]},
            "gemSources": sources,
            "aliasSources": alias_sources,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument("--out", type=Path, default=PACK_PATH)
    args = parser.parse_args(argv)
    output = args.out.resolve()
    if output.suffixes[-2:] != [".json", ".gz"] or (
        output.parent == PACK_PATH.parent.resolve() and output != PACK_PATH.resolve()
    ):
        parser.error("별도 .json.gz 경로 또는 기본 부여 스킬 파일을 지정하세요.")
    try:
        archive = discover_client_archive("poe2", args.archive)
        if not archive:
            raise GgpkRuntimeError("PoE 2 클라이언트 아카이브를 찾을 수 없습니다.")
        client, _ = _extract_client(
            archive, args.runtime_dir, setup=True, granted_skills=EFFECTS
        )
        pack = make_granted_skills(client)
        size = write_json(output, pack)
        print(f"{output} ({pack['counts']['total']}개, {size} bytes)")
        return 0
    except GgpkRuntimeError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
