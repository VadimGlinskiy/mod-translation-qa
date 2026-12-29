from __future__ import annotations

from mod_translation_qa.core.models import sha256_text
from mod_translation_qa.storage.project_store import (
    match_project_for_renamed_export,
    transfer_valid_decisions,
)


def test_match_project_unique_ambiguous_and_none() -> None:
    keys_a = {f"INFO:{i:08X}" for i in range(10)}
    keys_other_game = set(keys_a)
    keys_dup = set(keys_a)

    # Single match (ignores different game profile)
    res = match_project_for_renamed_export(
        [
            {"project_id": "prj_skyrim", "profile_id": "skyrim", "record_ids": keys_a},
            {"project_id": "prj_fo4", "profile_id": "fallout4", "record_ids": keys_other_game},
        ],
        profile_id="skyrim",
        record_ids=keys_a | {"INFO:00000099"},
    )
    assert res["status"] == "matched"
    assert res["project_id"] == "prj_skyrim"

    # Ambiguous when two projects match the same game and keys
    res_amb = match_project_for_renamed_export(
        [
            {"project_id": "prj_1", "profile_id": "skyrim", "record_ids": keys_a},
            {"project_id": "prj_2", "profile_id": "skyrim", "record_ids": keys_dup},
        ],
        profile_id="skyrim",
        record_ids=keys_a,
    )
    assert res_amb["status"] == "ambiguous"
    assert res_amb["project_id"] is None
    assert len(res_amb["matches"]) == 2

    # No match when profile differs
    res_none = match_project_for_renamed_export(
        [{"project_id": "prj_fo4", "profile_id": "fallout4", "record_ids": keys_a}],
        profile_id="oblivion",
        record_ids=keys_a,
    )
    assert res_none["status"] == "none"


def test_transfer_valid_decisions_skips_stale_and_missing() -> None:
    decisions = [
        {"mod_scope": "mod_v1", "record_uid": "R1", "rule_id": "style", "scope": "record", "translation_sha256": sha256_text("Привет")},
        {"mod_scope": "mod_v1", "record_uid": "R2", "rule_id": "style", "scope": "record", "translation_sha256": sha256_text("Старый")},
        {"mod_scope": "mod_v1", "record_uid": "R_MISSING", "rule_id": "style", "scope": "record", "translation_sha256": sha256_text("X")},
        {"mod_scope": "mod_v1", "record_uid": "ANY", "rule_id": "calque_hint", "scope": "project", "translation_sha256": ""},
    ]
    transferred, skipped = transfer_valid_decisions(
        decisions,
        new_mod_scope="mod_v2",
        valid_record_translations={"R1": "Привет", "R2": "Изменённый"},
    )
    assert skipped == 2
    assert len(transferred) == 2
    assert all(d["mod_scope"] == "mod_v2" for d in transferred)
    assert {d["record_uid"] for d in transferred} == {"R1", "ANY"}
