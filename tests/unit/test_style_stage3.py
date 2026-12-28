from __future__ import annotations

from mod_translation_qa.analyzers.style_patterns import (
    check_npc_speech_register,
    find_repeated_openers,
)
from mod_translation_qa.core.models import EetRecord, RecordIdentity


def _info(ordinal: int, original: str, translation: str, perso: str = "") -> EetRecord:
    return EetRecord(
        ordinal=ordinal,
        identity=RecordIdentity(grup="INFO", form_id=f"0000{ordinal:04X}", edid=f"D_{ordinal}", champ="NAM1"),
        original=original,
        translation=translation,
        status="1",
        comment="",
        idstexte="",
        icon="",
        perso=perso,
        fields={},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=len(translation),
        trad_self_closing=False,
    )


def test_qa_e08_duplicate_originals_do_not_trigger_repeated_opener() -> None:
    dups = [_info(i, "Same line here", "На самом деле, всё хорошо.") for i in range(10)]
    assert find_repeated_openers(dups, min_count=4) == []

    distinct = [
        _info(i, f"Unique line {i}", "На самом деле, всё хорошо.") for i in range(5)
    ]
    hits = find_repeated_openers(distinct, min_count=4)
    assert len(hits) == 1
    assert hits[0].count == 5
    assert hits[0].denominator == 5
    assert hits[0].blocking is False


def test_qa_e09_npc_register_shift_requires_same_confirmed_speaker() -> None:
    recs = [
        _info(1, "Formal line", "В целях безопасности мы ждём.", perso="NPC_Guard"),
        _info(2, "Slang line", "Это полный кринж.", perso="NPC_Guard"),
        _info(3, "Other formal", "В целях порядка.", perso="NPC_A"),
        _info(4, "Other slang", "Это прикольно.", perso="NPC_B"),
    ]
    hits = check_npc_speech_register(recs)
    assert len(hits) == 1
    assert hits[0].label == "NPC_Guard"
    assert hits[0].blocking is False
