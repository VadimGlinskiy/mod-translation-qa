"""Contextual localization consistency checks (QA-C01 .. QA-C04).

Strict safety rules:
- Never guess player gender; only flag speaker gender mismatch when NPC gender is explicitly known.
- Only flag ты/вы switches within the same speaker + addressee + scene context.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from mod_translation_qa.core.models import EetRecord

_TY_RE = re.compile(r"\b(?:ты|тебя|тебе|тобой|твой|твоя|твоё|твоего|твоей|твои)\b", re.IGNORECASE)
_VY_RE = re.compile(r"\b(?:вы|вас|вам|вами|ваш|ваша|ваше|вашего|вашей|ваши)\b", re.IGNORECASE)
_DIGITS_RE = re.compile(r"\d+")
_ENTITY_GROUPS = frozenset({"NPC_", "CREA", "LCTN", "FACT"})


@dataclass(slots=True)
class ContextualFinding:
    rule_id: str
    record_id: str
    message: str
    evidence: list[str] = field(default_factory=list)
    confidence_level: str = "medium"
    blocking: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "record_id": self.record_id,
            "message": self.message,
            "evidence": self.evidence,
            "confidence_level": self.confidence_level,
            "blocking": self.blocking,
        }


def check_dialogue_address_consistency(
    records: list[EetRecord],
) -> list[ContextualFinding]:
    """Flag ты/вы switches within the same (speaker, addressee, scene) tuple (QA-C03)."""
    by_scene: dict[tuple[str, str, str], list[tuple[EetRecord, str]]] = defaultdict(list)
    for rec in records:
        if rec.identity.grup != "INFO" or not rec.translation.strip():
            continue
        speaker = (rec.perso or rec.fields.get("speaker") or "").strip()
        if not speaker:
            continue
        addressee = str(rec.fields.get("addressee") or "player").strip()
        scene = str(rec.fields.get("scene") or rec.fields.get("quest") or "").strip()
        has_ty = bool(_TY_RE.search(rec.translation))
        has_vy = bool(_VY_RE.search(rec.translation))
        if has_ty and has_vy:
            continue
        if has_ty:
            by_scene[(speaker, addressee, scene)].append((rec, "ты"))
        elif has_vy:
            by_scene[(speaker, addressee, scene)].append((rec, "вы"))

    findings: list[ContextualFinding] = []
    for (speaker, addressee, scene), items in sorted(by_scene.items()):
        forms = {form for _, form in items}
        if len(forms) > 1:
            ids = [rec.record_id for rec, _ in items]
            findings.append(
                ContextualFinding(
                    rule_id="dialogue_address_switch",
                    record_id=ids[0],
                    message=(
                        f"Смена обращения ты/вы у говорящего '{speaker}'"
                        + (f" (сцена {scene})" if scene else "")
                    ),
                    evidence=ids[:6],
                    confidence_level="low",
                    blocking=False,
                )
            )
    return findings


def check_named_entity_variants(
    records: list[EetRecord],
) -> list[ContextualFinding]:
    """Group identical ORIGINAL entity names translated differently across NPC/LCTN/FACT (QA-C02)."""
    by_orig: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for rec in records:
        if rec.identity.grup not in _ENTITY_GROUPS or rec.identity.champ != "FULL":
            continue
        orig = " ".join(rec.original.split()).strip()
        trans = " ".join(rec.translation.split()).strip()
        if not orig or not trans:
            continue
        by_orig[orig][trans].append(rec.record_id)

    findings: list[ContextualFinding] = []
    for orig, variants in sorted(by_orig.items()):
        if len(variants) <= 1:
            continue
        all_ids = [rid for rids in variants.values() for rid in rids]
        summary = " / ".join(sorted(variants.keys())[:4])
        findings.append(
            ContextualFinding(
                rule_id="entity_name_variant",
                record_id=all_ids[0],
                message=f"Разные варианты имени '{orig}': {summary}",
                evidence=all_ids[:6],
                confidence_level="medium",
                blocking=False,
            )
        )
    return findings


def check_quest_objective_numbers(
    records: list[EetRecord],
) -> list[ContextualFinding]:
    """Verify quest objective records preserve numbers from their originals (QA-C04)."""
    findings: list[ContextualFinding] = []
    for rec in records:
        if rec.identity.grup != "QUST":
            continue
        orig_nums = set(_DIGITS_RE.findall(rec.original))
        if not orig_nums:
            continue
        trans_nums = set(_DIGITS_RE.findall(rec.translation))
        missing = sorted(orig_nums - trans_nums)
        if missing:
            findings.append(
                ContextualFinding(
                    rule_id="quest_number_mismatch",
                    record_id=rec.record_id,
                    message=f"В цели/записи квеста потеряны числа: {', '.join(missing)}",
                    evidence=[rec.record_id],
                    confidence_level="high",
                    blocking=False,
                )
            )
    return findings


def check_known_speaker_gender(
    records: list[EetRecord],
    *,
    speaker_genders: dict[str, str],
) -> list[ContextualFinding]:
    """Check simple past-tense gender agreement only for explicitly known NPC genders (QA-C01).

    Never guesses player gender or unknown speakers.
    """
    fem_past = re.compile(r"\bя\s+[а-яё]+(?:ла|лась)\b", re.IGNORECASE)
    masc_past = re.compile(r"\bя\s+[а-яё]+(?:л|лся)\b", re.IGNORECASE)
    findings: list[ContextualFinding] = []
    for rec in records:
        if rec.identity.grup != "INFO" or not rec.translation.strip():
            continue
        speaker = (rec.perso or rec.fields.get("speaker") or "").strip()
        gender = speaker_genders.get(speaker, "").casefold()
        if gender not in {"male", "female", "m", "f"}:
            continue
        if gender in {"male", "m"} and fem_past.search(rec.translation):
            findings.append(
                ContextualFinding(
                    rule_id="speaker_gender_mismatch",
                    record_id=rec.record_id,
                    message=f"Возможный женский род от лица мужского NPC '{speaker}'",
                    evidence=[rec.record_id],
                    confidence_level="medium",
                    blocking=False,
                )
            )
        elif gender in {"female", "f"} and masc_past.search(rec.translation) and not fem_past.search(rec.translation):
            findings.append(
                ContextualFinding(
                    rule_id="speaker_gender_mismatch",
                    record_id=rec.record_id,
                    message=f"Возможный мужской род от лица женского NPC '{speaker}'",
                    evidence=[rec.record_id],
                    confidence_level="medium",
                    blocking=False,
                )
            )
    return findings


_ITEM_EFFECT_GROUPS = frozenset({
    "WEAP", "ARMO", "ALCH", "AMMO", "OMOD", "MGEF", "ENCH", "SPEL", "MISC", "KEYM",
})


def check_item_effect_consistency(
    records: list[EetRecord],
) -> list[ContextualFinding]:
    """Compare item names, descriptions, mods, and effects (QA-C05).

    Explicitly marks missing XML cross-links instead of guessing relationships.
    """
    by_orig_name: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    desc_records: list[EetRecord] = []
    linked_count = 0

    for rec in records:
        if rec.identity.grup not in _ITEM_EFFECT_GROUPS:
            continue
        if rec.fields.get("effect_ref") or rec.fields.get("item_ref") or rec.fields.get("merchant_ref"):
            linked_count += 1
        if rec.identity.champ == "FULL":
            orig = " ".join(rec.original.split()).strip()
            trans = " ".join(rec.translation.split()).strip()
            if orig and trans:
                by_orig_name[orig][trans].append(rec.record_id)
        elif rec.identity.champ in {"DESC", "DNAM"} and rec.translation.strip():
            desc_records.append(rec)

    findings: list[ContextualFinding] = []
    for orig, variants in sorted(by_orig_name.items()):
        if len(variants) > 1:
            all_ids = [rid for rids in variants.values() for rid in rids]
            summary = " / ".join(sorted(variants.keys())[:4])
            findings.append(
                ContextualFinding(
                    rule_id="item_name_variant",
                    record_id=all_ids[0],
                    message=f"Разные переводы компонента/предмета '{orig}': {summary}",
                    evidence=all_ids[:6],
                    confidence_level="medium",
                    blocking=False,
                )
            )

    for rec in desc_records:
        orig_nums = set(_DIGITS_RE.findall(rec.original))
        trans_nums = set(_DIGITS_RE.findall(rec.translation))
        missing = sorted(orig_nums - trans_nums)
        if missing:
            findings.append(
                ContextualFinding(
                    rule_id="item_effect_number_mismatch",
                    record_id=rec.record_id,
                    message=f"В описании предмета/эффекта потеряны числа: {', '.join(missing)}",
                    evidence=[rec.record_id],
                    confidence_level="high",
                    blocking=False,
                )
            )

    if desc_records and linked_count == 0:
        findings.append(
            ContextualFinding(
                rule_id="insufficient_item_context",
                record_id=desc_records[0].record_id,
                message="В XML отсутствуют явные связи между предметами, эффектами, модификациями и репликами торговцев",
                evidence=[desc_records[0].record_id],
                confidence_level="low",
                blocking=False,
            )
        )
    return findings
