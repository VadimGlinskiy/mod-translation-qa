from __future__ import annotations

import re
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.context.models import PlotFact
from mod_translation_qa.context.records import speaker_of
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordKind, Severity

_ATTRIBUTE_RE = re.compile(
    r"(?i)(?:^|[|;])\s*(?P<key>gender|sex|пол|faction|фракция|role|роль|relationship|отношение)\s*[:=]\s*(?P<value>[^|;\r\n]+)"
)
_MALE_SELF_RE = re.compile(
    r"(?iu)\bя\s+(?:не\s+)?(?:был|стал|родился|готов|должен|уверен|рад|жив|согласен|устал|занят|прав|ранен|вернулся|попросил|говорил)\b"
)
_FEMALE_SELF_RE = re.compile(
    r"(?iu)\bя\s+(?:не\s+)?(?:была|стала|родилась|готова|должна|уверена|рада|жива|согласна|устала|занята|права|ранена|вернулась|попросила|говорила)\b"
)


def _gender(value: str) -> str:
    value = value.strip().casefold()
    if value in {"f", "female", "feminine", "woman", "жен", "женщина", "женский", "ж", "femn"}:
        return "femn"
    if value in {"m", "male", "masculine", "man", "муж", "мужчина", "мужской", "м", "masc"}:
        return "masc"
    if value in {"n", "neuter", "средний", "ср", "neut"}:
        return "neut"
    return ""


def _comment_attributes(comment: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for match in _ATTRIBUTE_RE.finditer(comment or ""):
        key = match.group("key").casefold()
        value = match.group("value").strip().strip("`\"' ")
        if key in {"gender", "sex", "пол"}:
            normalized = _gender(value)
            if normalized:
                result["gender"] = normalized
        elif key in {"faction", "фракция"}:
            result["faction"] = value
        elif key in {"role", "роль"}:
            result["role"] = value
        elif key in {"relationship", "отношение"}:
            result["relationship"] = value
    return result


def _same_name(left: str, right: str) -> bool:
    normalize = lambda value: " ".join(re.findall(r"[\w-]+", value.casefold()))
    return bool(normalize(left)) and normalize(left) == normalize(right)


def _subject_facts(speaker: str | None, facts: list[PlotFact]) -> list[PlotFact]:
    if not speaker:
        return []
    return [fact for fact in facts if fact.attributes and _same_name(fact.subject, speaker)]


class ContextPlotAnalyzer(BaseAnalyzer):
    """Use explicit character metadata and trace every finding to its source."""

    name = "context_plot"

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        kind = record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)
        if kind in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        project = context.project_context
        facts = project.plot_facts if project else []
        speaker = speaker_of(record)
        matching_facts = _subject_facts(speaker, facts)
        comment_attributes = _comment_attributes(record.comment)
        plot_attributes: dict[str, tuple[str, str]] = {}
        for fact in matching_facts:
            for key, value in fact.attributes.items():
                if key not in plot_attributes:
                    plot_attributes[key] = (value, fact.origin)

        sources = [fact.origin for fact in matching_facts if fact.origin]
        comment_evidence = f"COMMENTAIRE:{record.record_id}"
        for key in ("gender", "faction", "role", "relationship"):
            comment_value = comment_attributes.get(key)
            plot_pair = plot_attributes.get(key)
            if not comment_value or not plot_pair:
                continue
            plot_value, plot_origin = plot_pair
            normalized_comment = _gender(comment_value) if key == "gender" else comment_value.casefold()
            normalized_plot = _gender(plot_value) if key == "gender" else plot_value.casefold()
            if normalized_comment and normalized_plot and normalized_comment != normalized_plot:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="metadata_conflict",
                    severity=Severity.WARNING,
                    category=IssueCategory.SEMANTIC,
                    message=(
                        f"Конфликт контекстных данных ({key}): COMMENTAIRE задаёт «{comment_value}», "
                        f"а {plot_origin} — «{plot_value}»"
                    ),
                    original_fragment=record.comment[:240],
                    confidence=0.95,
                    source=plot_origin,
                    evidence=[comment_evidence, plot_origin],
                    context={
                        "kind": "source_conflict",
                        "attribute": key,
                        "comment_value": comment_value,
                        "plot_value": plot_value,
                        "speaker": speaker,
                    },
                )

        expected_gender = comment_attributes.get("gender", "")
        expected_source = "COMMENTAIRE"
        if not expected_gender and "gender" in plot_attributes:
            expected_gender, expected_source = plot_attributes["gender"]
        if not expected_gender and speaker:
            for entry in context.profile.proper_names.names:
                if entry.gender and any(
                    _same_name(speaker, candidate)
                    for candidate in (entry.source, *entry.all_forms())
                ):
                    expected_gender = entry.gender
                    expected_source = f"profile:{context.profile.meta.id}:proper_names.yaml"
                    break
        expected = _gender(expected_gender)
        if not expected:
            return
        male_match = _MALE_SELF_RE.search(record.translation)
        female_match = _FEMALE_SELF_RE.search(record.translation)
        observed = ""
        fragment = ""
        if expected == "femn" and male_match and not female_match:
            observed, fragment = "masc", male_match.group(0)
        elif expected == "masc" and female_match and not male_match:
            observed, fragment = "femn", female_match.group(0)
        if not observed:
            return

        evidence = [expected_source]
        if speaker and comment_evidence not in evidence:
            evidence.append(comment_evidence)
        evidence.extend(origin for origin in sources if origin not in evidence)
        yield make_issue(
            record,
            analyzer=self.name,
            rule_id="speaker_gender_mismatch",
            severity=Severity.WARNING,
            category=IssueCategory.SEMANTIC,
            message=(
                f"Форма первого лица «{fragment}» не совпадает с указанным родом "
                f"говорящего «{speaker or 'не задан'}»"
            ),
            original_fragment=record.original[:240],
            confidence=0.85,
            source=expected_source,
            evidence=evidence,
            context={
                "speaker": speaker,
                "expected_gender": expected,
                "observed_gender": observed,
                "observed_form": fragment,
            },
        )
