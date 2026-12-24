from __future__ import annotations

from mod_translation_qa.context.markdown import parse_plot_summary


def test_plot_summary_extracts_explicit_character_metadata(tmp_path) -> None:
    summary = tmp_path / "PLOT_SUMMARY.md"
    summary.write_text(
        "## Персонажи\n"
        "- Ada | gender: female | faction: Mages Guild | role: healer\n",
        encoding="utf-8",
    )

    _glossary, facts, _style = parse_plot_summary(summary, origin=summary.name)

    assert len(facts) == 1
    assert facts[0].subject == "Ada"
    assert facts[0].attributes == {"gender": "femn", "faction": "Mages Guild", "role": "healer"}
    assert facts[0].origin == "PLOT_SUMMARY.md"


def test_plot_summary_keeps_unstructured_story_prose_as_a_traceable_fact(tmp_path) -> None:
    summary = tmp_path / "PLOT_SUMMARY.md"
    summary.write_text("## Завязка\nГероиня встречает капитана ордена.\n", encoding="utf-8")

    _glossary, facts, _style = parse_plot_summary(summary, origin=summary.name)

    assert len(facts) == 1
    assert facts[0].fact == "Героиня встречает капитана ордена."
    assert facts[0].attributes == {}
