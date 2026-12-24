from __future__ import annotations

from mod_translation_qa.analyzers.context_plot import ContextPlotAnalyzer
from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.models import PlotFact, ProjectContext
from mod_translation_qa.core.engine import QAEngine


def test_plot_gender_mismatch_links_to_summary_and_record_metadata(context, make_record) -> None:
    context.project_context = ProjectContext(
        plot_facts=[
            PlotFact(
                subject="Ada",
                fact="Ada is female.",
                origin="PLOT_SUMMARY.md",
                confidence=1.0,
                attributes={"gender": "femn"},
            )
        ]
    )
    record = make_record(
        "I was waiting for you.",
        "Я был готов.",
        comment="NPC: Ada",
    )

    issues = list(ContextPlotAnalyzer().analyze(record, context))

    assert len(issues) == 1
    issue = issues[0]
    assert issue.rule_id == "speaker_gender_mismatch"
    assert issue.autofix_level.value == "none"
    assert issue.context["expected_gender"] == "femn"
    assert issue.context["observed_form"].casefold() == "я был"
    assert issue.evidence == ["PLOT_SUMMARY.md", "COMMENTAIRE:" + record.record_id]


def test_plot_metadata_conflicts_are_reported_with_both_sources(context, make_record) -> None:
    context.project_context = ProjectContext(
        plot_facts=[
            PlotFact(
                subject="Ada",
                fact="Ada is a male member of the Mages Guild.",
                origin="PLOT_SUMMARY.md",
                attributes={"gender": "masc", "faction": "Mages Guild"},
            )
        ]
    )
    record = make_record(
        "Welcome.",
        "Добро пожаловать.",
        comment="NPC: Ada | Gender: female | Faction: Fighters Guild",
    )

    issues = list(ContextPlotAnalyzer().analyze(record, context))

    assert {issue.rule_id for issue in issues} == {"metadata_conflict"}
    assert {issue.context["attribute"] for issue in issues} == {"gender", "faction"}
    assert all("PLOT_SUMMARY.md" in issue.evidence for issue in issues)
    assert all("COMMENTAIRE:" + record.record_id in issue.evidence for issue in issues)


def test_plot_analyzer_does_not_guess_gender_without_a_source(context, make_record) -> None:
    record = make_record("I was ready.", "Я был готов.", comment="NPC: Ada")

    assert list(ContextPlotAnalyzer().analyze(record, context)) == []


def test_pipeline_loads_plot_facts_and_runs_context_plot(tmp_path) -> None:
    source = tmp_path / "plot_test.xml"
    source.write_text(
        "<DocumentElement>\n"
        "  <ESP><GRUP>INFO</GRUP><ID>0001</ID><EDID>plot_test</EDID><CHAMP>NAME</CHAMP>"
        "<ORIGINAL>I was ready.</ORIGINAL><TRADUIT>Я был готов.</TRADUIT><INDEX>-1</INDEX>"
        "<STATUS>50</STATUS><COMMENTAIRE>NPC: Ada</COMMENTAIRE></ESP>\n"
        "</DocumentElement>\n",
        encoding="utf-8",
    )
    (tmp_path / "PLOT_SUMMARY.md").write_text(
        "## Персонажи\n- Ada | gender: female\n",
        encoding="utf-8",
    )

    result = QAEngine("morrowind", QaConfig(language_tool=False, progress_every=0)).check_file(
        source,
        analyzers={"context_plot"},
        progress=False,
    )

    assert result.analyzer_status["context_plot"] == "ok"
    assert [issue.rule_id for issue in result.issues] == ["speaker_gender_mismatch"]
    assert result.issues[0].evidence == ["PLOT_SUMMARY.md", "COMMENTAIRE:INFO:0001:plot_test:NAME:-1"]
