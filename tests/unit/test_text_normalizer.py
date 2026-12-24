from __future__ import annotations

from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders, protected_ranges


def test_masking_preserves_length_and_line_breaks() -> None:
    text = "До <b>слова</b> {0} %PCName\nпосле [PAGEBREAK]."

    masked = mask_tags_and_placeholders(text)

    assert len(masked) == len(text)
    assert masked.count("\n") == text.count("\n")
    assert masked[3:6] == "   "
    assert masked[text.index("{0}") : text.index("{0}") + 3] == "   "
    assert masked[text.index("%PCName") : text.index("%PCName") + len("%PCName")] == " " * len("%PCName")
    assert masked.endswith("после            .")


def test_profile_placeholder_patterns_are_masked_and_protected() -> None:
    text = "Имя @Игрок@ сохранено."
    pattern = r"@[^@]+@"
    start = text.index("@Игрок@")
    end = start + len("@Игрок@")

    masked = mask_tags_and_placeholders(text, [pattern])

    assert masked[start:end] == " " * (end - start)
    assert (start, end) in protected_ranges(text, [pattern])


def test_common_service_variables_and_game_ids_are_protected() -> None:
    text = "{{player}} @NPCName@ %PCName% ${target} $actor NPC_001 Fallout3 0xDEADBEEF"

    masked = mask_tags_and_placeholders(text)
    ranges = protected_ranges(text)

    assert masked == " " * len(text)
    assert len(ranges) == 8
