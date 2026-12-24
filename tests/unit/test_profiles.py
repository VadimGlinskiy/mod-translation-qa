from __future__ import annotations

import pytest

from mod_translation_qa.core.exceptions import ConfigurationError
from mod_translation_qa.profiles.loader import list_profiles, load_profile


def _write_profile(tmp_path, body: str) -> None:
    (tmp_path / "profile.yaml").write_text(body, encoding="utf-8")


def _minimal_profile(rules: str = "{}", dictionaries: str = "") -> str:
    dictionary_section = dictionaries or """\
  terminology:
    terms: []
  proper_names:
    names: []
  exceptions:
    entries: []
"""
    return f"""\
profile:
  id: test-game
  name: Test Game
analyzers:
  technical:
    enabled: true
dictionaries:
{dictionary_section}rules: {rules}
"""


def test_loads_bundled_morrowind_profile_and_lists_it() -> None:
    profile = load_profile("morrowind")

    assert profile.meta.id == "morrowind"
    assert profile.rules.charset == "cp1251"
    assert profile.rules.placeholder_patterns
    assert any(item.id == "morrowind" for item in list_profiles())


def test_rejects_unknown_top_level_profile_key(tmp_path) -> None:
    _write_profile(tmp_path, _minimal_profile() + "unexpected: true\n")

    with pytest.raises(ConfigurationError, match="Unknown key.*unexpected"):
        load_profile(tmp_path)


def test_rejects_unknown_nested_game_rule_key(tmp_path) -> None:
    _write_profile(tmp_path, _minimal_profile(rules="{charset: utf-8, char_set: utf8}"))

    with pytest.raises(ConfigurationError, match="char_set"):
        load_profile(tmp_path)


def test_rejects_unknown_analyzer_name(tmp_path) -> None:
    body = _minimal_profile().replace(
        "  technical:\n    enabled: true",
        "  technical:\n    enabled: true\n  grammer:\n    enabled: true",
    )
    _write_profile(tmp_path, body)

    with pytest.raises(ConfigurationError, match="grammer"):
        load_profile(tmp_path)


def test_rejects_unknown_analyzer_option_key(tmp_path) -> None:
    body = _minimal_profile().replace("enabled: true", "enabled: true\n    enabeld: false")
    _write_profile(tmp_path, body)

    with pytest.raises(ConfigurationError, match="enabeld"):
        load_profile(tmp_path)


def test_rejects_malformed_placeholder_regex(tmp_path) -> None:
    _write_profile(tmp_path, _minimal_profile(rules="{placeholder_patterns: ['[broken']}"))

    with pytest.raises(ConfigurationError, match="placeholder regex"):
        load_profile(tmp_path)


@pytest.mark.parametrize(
    "dictionary_yaml",
    [
        """\
  terminology:
    terms:
      - source: key
        target: ключ
        exclude_patterns: ['[broken']
  proper_names:
    names: []
  exceptions:
    entries: []
""",
        """\
  terminology:
    terms: []
  proper_names:
    names: []
  exceptions:
    entries:
      - pattern: '[broken'
""",
    ],
)
def test_rejects_malformed_dictionary_regex(tmp_path, dictionary_yaml) -> None:
    _write_profile(tmp_path, _minimal_profile(dictionaries=dictionary_yaml))

    with pytest.raises(ConfigurationError, match="regex"):
        load_profile(tmp_path)


def test_rejects_unknown_dictionary_reference_key(tmp_path) -> None:
    dictionaries = """\
  terminolgy:
    terms:
      - source: key
        target: ключ
        targt: ошибка
  proper_names:
    names: []
  exceptions:
    entries: []
"""
    _write_profile(tmp_path, _minimal_profile(dictionaries=dictionaries))

    with pytest.raises(ConfigurationError, match="terminolgy"):
        load_profile(tmp_path)


def test_rejects_unknown_terminology_entry_key(tmp_path) -> None:
    dictionaries = """\
  terminology:
    terms:
      - source: key
        target: ключ
        targt: ошибка
  proper_names:
    names: []
  exceptions:
    entries: []
"""
    _write_profile(tmp_path, _minimal_profile(dictionaries=dictionaries))

    with pytest.raises(ConfigurationError, match="targt"):
        load_profile(tmp_path)


def test_rejects_invalid_yaml(tmp_path) -> None:
    _write_profile(tmp_path, "profile: [unfinished\n")

    with pytest.raises(ConfigurationError, match="Invalid YAML"):
        load_profile(tmp_path)
