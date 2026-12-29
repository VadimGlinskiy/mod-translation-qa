"""Parity tests for optional Rust/PyO3 native accelerator (`modqa_core`)."""
from __future__ import annotations

from mod_translation_qa.core import native


def test_native_core_is_loaded_and_matches_behavior() -> None:
    assert native.NATIVE_AVAILABLE is True

    text = '  <font face="$HandwrittenFont">\n  Привет,   мир!\tПривет Вайтран </font>  '
    assert native.norm_whitespace(text) == '<font face="$HandwrittenFont"> Привет, мир! Привет Вайтран </font>'
    assert native.extract_html_tags(text) == ['<font face="$HandwrittenFont">', '</font>']
    assert native.fast_search_count(text, "Привет", True) == 2
    assert native.fast_search_count(text, "привет", False) == 2
    assert native.fast_search_count(text, "", True) == 0

    toks = native.count_word_tokens("Привет, мир! Привет Вайтран.")
    assert toks["привет"] == 2
    assert toks["вайтран"] == 1
