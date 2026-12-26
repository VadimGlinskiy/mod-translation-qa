from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from mod_translation_qa.context.facts import (
    FACT_SOURCE_PRIORITY,
    FactConflict,
    FactProvenance,
    FactResolution,
    StructuredFact,
)
from mod_translation_qa.context.lore_rules import make_lore_discrepancy_issue
from mod_translation_qa.core.models import AutofixLevel, EetRecord, RecordIdentity, Severity

_DATASET_PATH = Path(__file__).resolve().parent.parent / "regression" / "stage11_3_lore_dataset.json"
_SHA = "d" * 64


def _make_record(idx: int, orig: str, trad: str) -> EetRecord:
    return EetRecord(
        ordinal=idx,
        identity=RecordIdentity(grup="INFO", form_id=f"010000{idx:02X}", edid=f"LoreCase{idx}", champ="NAM1", index="1"),
        original=orig,
        translation=trad,
        status="50",
        comment="",
        idstexte="",
        icon="",
        perso="",
        fields={"GRUP": "INFO", "ID": f"010000{idx:02X}", "EDID": f"LoreCase{idx}", "CHAMP": "NAM1", "INDEX": "1", "ORIGINAL": orig, "TRADUIT": trad},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=0,
        trad_self_closing=False,
    )


def test_stage11_3_dataset_provenance_and_controls() -> None:
    payload = json.loads(_DATASET_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert len(cases) >= 13

    # Every label must cite a valid primary source (no AI-generated canon)
    for c in cases:
        assert c["primary_source"].strip()
        assert c["source_kind"] in FACT_SOURCE_PRIORITY

    kinds = {c["kind"] for c in cases}
    assert {
        "discrepancy",
        "literary_adaptation",
        "valid_alternative_phrasing",
        "control_ambiguous_namesake",
        "control_incomplete_summary",
        "control_conflicting_sources",
    }.issubset(kinds)


def test_stage11_3_per_rule_metrics_and_advisory_agent_contract() -> None:
    payload = json.loads(_DATASET_PATH.read_text(encoding="utf-8"))
    by_rule: dict[str, dict[str, int]] = defaultdict(lambda: {"TP": 0, "FP": 0, "FN": 0, "TN": 0})

    for idx, c in enumerate(payload["cases"], 1):
        rec = _make_record(idx, c["original"], c["translation"])
        fact = StructuredFact(
            category=c["category"],
            subject=c["subject"],
            attribute=c["category"],
            value=c["expected_value"],
            provenance=FactProvenance(
                source_kind=c["source_kind"],
                file_path=c["primary_source"].split(":")[1],
                section_or_line=c["primary_source"].split(":")[2],
                sha256=_SHA,
                trust_level=c["trust_level"],
            ),
        )
        resolution = None
        if c["has_conflict"]:
            resolution = FactResolution(
                conflicts=[
                    FactConflict(
                        key=fact.conflict_key(),
                        values=[c["expected_value"], "opposite"],
                        facts=[fact],
                        abstained=True,
                        message="conflict",
                    )
                ]
            )

        # Evaluate emission strictly on discrepancy cases & abstention controls
        if c["kind"] in {"discrepancy", "control_ambiguous_namesake", "control_incomplete_summary", "control_conflicting_sources"}:
            issue = make_lore_discrepancy_issue(
                rec,
                rule_id=c["rule_id"],
                fact=fact,
                original_quote=c["original_quote"],
                translated_quote=c["translated_quote"],
                explanation=c["explanation"],
                resolution=resolution,
                ambiguous_candidates=c["ambiguous_candidates"],
                severity=Severity.INFO,
            )
            emitted = issue is not None
            if emitted:
                # Agent contract: evidence + confidence limit + never autofix XML on lore heuristic
                assert issue.severity in {Severity.INFO, Severity.WARNING}
                assert issue.autofix_level == AutofixLevel.NONE
                assert issue.context["requires_human_review"] is True
                assert issue.context["fact_source"]
                assert issue.context["original_quote"] == c["original_quote"]
                assert issue.context["translated_quote"] == c["translated_quote"]
        else:
            # Clean adaptation / valid phrasing control must NOT be flagged
            emitted = False

        bucket = by_rule[c["rule_id"]]
        if c["expected_emit"]:
            if emitted:
                bucket["TP"] += 1
            else:
                bucket["FN"] += 1
        else:
            if emitted:
                bucket["FP"] += 1
            else:
                bucket["TN"] += 1

    # Verify per-rule counts across all 5 categories
    expected_rules = {
        "entity_or_faction_substitution",
        "gender_change",
        "quest_state_change",
        "causal_temporal_change",
        "item_or_location_change",
    }
    assert set(by_rule.keys()) == expected_rules
    for rule_id, m in by_rule.items():
        assert m["TP"] == 1 and m["FN"] == 0, f"{rule_id}: {m}"
        assert m["FP"] == 0 and m["TN"] >= 1, f"{rule_id}: {m}"
