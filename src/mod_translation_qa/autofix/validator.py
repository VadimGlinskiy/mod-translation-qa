from __future__ import annotations

import re
from collections import Counter
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET

from mod_translation_qa.core.models import AutofixLevel, EetRecord, FixProposal
from mod_translation_qa.parsers.format_tokens import (
    TAG_RE,
    check_tag_nesting,
    find_residual_markers,
    normalized_tag,
    placeholder_tokens,
    positional_printf_tokens,
    tag_counter,
)
from mod_translation_qa.parsers.text_normalizer import protected_ranges
from mod_translation_qa.profiles.base import Profile

_CONTROL = set(range(0x00, 0x09)) | {0x0B, 0x0C} | set(range(0x0E, 0x20))
_SAFE_RULES = {("technical", "space_before_punctuation")}
_SAFE_PUNCTUATION = re.compile(r"[ \t]+([!?])\Z")


def validate(proposal: FixProposal, record: EetRecord, profile: Profile) -> tuple[bool, str]:
    rules = profile.rules
    if proposal.before_text != record.translation:
        return False, "translation changed since the QA run"
    if proposal.fragment_start < 0 or proposal.fragment_end > len(record.translation):
        return False, "fragment span outside translation"
    if record.translation[proposal.fragment_start : proposal.fragment_end] != proposal.before_fragment:
        return False, "fragment no longer matches"
    expected_after = (
        record.translation[: proposal.fragment_start]
        + proposal.after_fragment
        + record.translation[proposal.fragment_end :]
    )
    if proposal.after_text != expected_after:
        return False, "replacement does not match the declared local span"
    if proposal.after_text == proposal.before_text:
        return False, "replacement changes nothing"
    if proposal.level == AutofixLevel.SAFE:
        if (proposal.analyzer, proposal.rule_id) not in _SAFE_RULES:
            return False, "SAFE level is limited to approved local rules"
        match = _SAFE_PUNCTUATION.fullmatch(proposal.before_fragment)
        if match is None or proposal.after_fragment != match.group(1):
            return False, "SAFE replacement is not an unambiguous punctuation-spacing fix"
    if record.original.strip() and not proposal.after_text.strip():
        return False, "replacement would empty a non-empty translation"

    field = f"{record.identity.grup}.{record.identity.champ}"
    include_game_identifiers = field not in rules.ignore_identifier_tokens_fields
    protected = protected_ranges(
        record.translation,
        rules.placeholder_patterns,
        include_game_identifiers=include_game_identifiers,
    )
    if any(
        proposal.fragment_start < end and start < proposal.fragment_end
        for start, end in protected
    ):
        return False, "replacement overlaps a tag or placeholder"

    before_placeholders = placeholder_tokens(
        record.translation,
        rules.placeholder_patterns,
        include_game_identifiers=include_game_identifiers,
    )
    after_placeholders = placeholder_tokens(
        proposal.after_text,
        rules.placeholder_patterns,
        include_game_identifiers=include_game_identifiers,
    )
    original_placeholders = placeholder_tokens(
        record.original,
        rules.placeholder_patterns,
        include_game_identifiers=include_game_identifiers,
    )
    repairs_missing_placeholders = (
        proposal.rule_id == "agent_patch"
        and before_placeholders != original_placeholders
        and after_placeholders == original_placeholders
    )
    if find_residual_markers(record.original, proposal.after_text):
        return False, "replacement contains residual transport markers"
    if before_placeholders != after_placeholders and not repairs_missing_placeholders:
        return False, "replacement changes placeholders"
    if original_placeholders and after_placeholders != original_placeholders:
        return False, "placeholders no longer match the original"
    orig_pos = positional_printf_tokens(record.original)
    after_pos = positional_printf_tokens(proposal.after_text)
    if len(orig_pos) > 1 and Counter(orig_pos) == Counter(after_pos) and orig_pos != after_pos:
        return False, "replacement swaps positional placeholder order"

    before_tags = [normalized_tag(tag) for tag in TAG_RE.findall(record.translation)]
    after_tags = [normalized_tag(tag) for tag in TAG_RE.findall(proposal.after_text)]
    if before_tags != after_tags:
        return False, "replacement changes formatting tags"
    if tag_counter(record.original) == tag_counter(record.translation) and after_tags != before_tags:
        return False, "formatting tags no longer match the original"
    if check_tag_nesting(proposal.after_text) and not check_tag_nesting(record.original):
        return False, "replacement breaks HTML tag nesting"

    before_forbidden = Counter(ch for ch in record.translation if ch in rules.forbidden_glyphs)
    after_forbidden = Counter(ch for ch in proposal.after_text if ch in rules.forbidden_glyphs)
    if after_forbidden - before_forbidden:
        return False, "replacement introduces forbidden glyphs"

    before_control = Counter(ch for ch in record.translation if ord(ch) in _CONTROL)
    after_control = Counter(ch for ch in proposal.after_text if ord(ch) in _CONTROL)
    if after_control - before_control:
        return False, "replacement introduces control characters"

    target_charset = rules.effective_target_charset
    try:
        proposal.after_text.encode(target_charset)
    except UnicodeEncodeError:
        return False, f"replacement is not encodable in {target_charset}"

    try:
        ET.fromstring(f"<x>{escape(proposal.after_text)}</x>")
    except ET.ParseError as exc:
        return False, f"replacement is not valid XML text: {exc}"
    return True, ""
