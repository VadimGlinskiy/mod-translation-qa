from __future__ import annotations

import re
from collections.abc import Iterable
from threading import Lock
from typing import Any

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.context.facts import parse_plot_summary_lines, resolve_facts
from mod_translation_qa.context.lore_rules import make_lore_discrepancy_issue
from mod_translation_qa.context.models import GlossaryEntry, PlotFact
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
_ENTITY_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+(?:[’'-][A-Za-zА-Яа-яЁё0-9]+)*")
_EntityEntry = tuple[str, list[str], str]
_EntityMatch = tuple[_EntityEntry, str]
_EntityIndex = tuple[dict[tuple[str, ...], list[_EntityMatch]], int]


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


def _entity_entries(context: AnalyzerContext, category: str) -> list[tuple[str, list[str], str]]:
    result: list[tuple[str, list[str], str]] = []
    project = context.project_context
    if project:
        for entry in project.glossary:
            if entry.category != category or not entry.source or not entry.canonical:
                continue
            result.append(
                (
                    entry.source,
                    list(dict.fromkeys([entry.canonical, *entry.allowed_variants])),
                    entry.origin or f"project:{category}_glossary",
                )
            )
    if category == "character":
        for entry in context.profile.proper_names.names:
            if entry.source and entry.canonical:
                result.append(
                    (
                        entry.source,
                        entry.all_forms(),
                        f"profile:{context.profile.meta.id}:proper_names.yaml",
                    )
                )
    return result


class ContextPlotAnalyzer(BaseAnalyzer):
    """Use explicit character metadata and trace every finding to its source."""

    name = "context_plot"
    thread_safe = True

    def __init__(self, config=None) -> None:
        super().__init__(config)
        self._entity_patterns: dict[
            tuple[int, int, str, bool],
            _EntityIndex,
        ] = {}
        self._entity_cache_lock = Lock()
        self._plot_resolution_cache: dict[int, Any] = {}

    def _get_plot_resolution(self, project_context: Any) -> Any:
        key = id(project_context)
        with self._entity_cache_lock:
            if key in self._plot_resolution_cache:
                return self._plot_resolution_cache[key]
            from pathlib import Path

            structured_facts = []
            for cf in project_context.files:
                if cf.kind != "plot_summary":
                    continue
                p = Path(cf.path)
                if not p.is_file():
                    continue
                try:
                    raw_summary = p.read_text(encoding="utf-8-sig", errors="replace")
                except OSError:
                    continue
                sf, _notes = parse_plot_summary_lines(
                    raw_summary,
                    source_kind="mod_material",
                    file_path=cf.file_name,
                    sha256=cf.sha256,
                    trust_level="confirmed",
                )
                structured_facts.extend(sf)
            resolution = resolve_facts(structured_facts) if structured_facts else None
            self._plot_resolution_cache[key] = resolution
            return resolution

    def _entity_matcher(
        self,
        context: AnalyzerContext,
        category: str,
        *,
        translated: bool,
    ) -> _EntityIndex:
        key = (id(context.profile), id(context.project_context), category, translated)
        with self._entity_cache_lock:
            matcher = self._entity_patterns.get(key)
            if matcher is not None:
                return matcher
            matches: dict[tuple[str, ...], list[_EntityMatch]] = {}
            max_words = 1
            for entry in _entity_entries(context, category):
                phrases = entry[1] if translated else [entry[0]]
                for phrase in phrases:
                    tokens = tuple(match.group(0).casefold() for match in _ENTITY_TOKEN_RE.finditer(phrase))
                    if tokens:
                        matches.setdefault(tokens, []).append((entry, phrase))
                        max_words = max(max_words, len(tokens))
            matcher = (matches, max_words)
            self._entity_patterns[key] = matcher
            return matcher

    def _matched_entities(
        self,
        text: str,
        context: AnalyzerContext,
        category: str,
        *,
        translated: bool,
    ) -> list[_EntityMatch]:
        known, max_words = self._entity_matcher(context, category, translated=translated)
        if not known:
            return []
        tokens = [match.group(0).casefold() for match in _ENTITY_TOKEN_RE.finditer(text)]
        found: list[_EntityMatch] = []
        found_sources: set[str] = set()
        for start in range(len(tokens)):
            for end in range(start + 1, min(len(tokens), start + max_words) + 1):
                for entry, phrase in known.get(tuple(tokens[start:end]), []):
                    source_key = entry[0].casefold()
                    if source_key not in found_sources:
                        found_sources.add(source_key)
                        found.append((entry, phrase))
        return found

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        kind = record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)
        if kind in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        project = context.project_context
        for category, rule_id, label in (
            ("character", "name_mismatch", "имя персонажа"),
            ("faction", "faction_mismatch", "название фракции"),
        ):
            expected = self._matched_entities(record.original, context, category, translated=False)
            translated = self._matched_entities(record.translation, context, category, translated=True)
            expected_sources = {entry[0][0].casefold() for entry in expected}
            translated_sources = {entry[0][0].casefold() for entry in translated}
            if len(expected_sources) != 1 or len(translated_sources) != 1 or expected_sources == translated_sources:
                continue
            expected_entry = expected[0][0]
            actual_entry, actual_target = translated[0]
            expected_target = next(
                (
                    form
                    for entry, form in translated
                    if entry[0].casefold() == expected_entry[0].casefold()
                ),
                expected_entry[1][0],
            )
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id=rule_id,
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message=(
                    f"В оригинале указано {label} «{expected_entry[0]}», "
                    f"а в переводе найдено «{actual_target}» вместо «{expected_target}»"
                ),
                original_fragment=expected_entry[0],
                confidence=0.9,
                source=expected_entry[2],
                evidence=sorted({expected_entry[2], actual_entry[2]}),
                context={
                    "kind": category,
                    "expected_source": expected_entry[0],
                    "expected_translation": expected_target,
                    "found_source": actual_entry[0],
                    "found_translation": actual_target,
                },
            )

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

        # QA07: Check explicitly structured gender facts from plot_summary files via facts.py + lore_rules.py
        if not expected_gender and speaker and context.project_context:
            resolution = self._get_plot_resolution(context.project_context)
            if resolution is not None:
                speaker_key = speaker.strip().casefold()
                # Abstain silently when equally reliable sources conflict for this speaker
                has_gender_conflict = any(
                    c.key[0] == "gender" and c.key[1] == speaker_key and c.abstained
                    for c in resolution.conflicts
                )
                if has_gender_conflict:
                    return
                matched = [
                    f for f in resolution.resolved
                    if f.category == "gender" and _same_name(f.subject, speaker)
                ]
                if len(matched) == 1:
                    fact = matched[0]
                    f_gender = _gender(fact.value)
                    m_match = _MALE_SELF_RE.search(record.translation)
                    f_match = _FEMALE_SELF_RE.search(record.translation)
                    bad_frag = ""
                    if f_gender == "femn" and m_match and not f_match:
                        bad_frag = m_match.group(0)
                    elif f_gender == "masc" and f_match and not m_match:
                        bad_frag = f_match.group(0)
                    if bad_frag:
                        lore_issue = make_lore_discrepancy_issue(
                            record,
                            rule_id="gender_change",
                            fact=fact,
                            original_quote=record.original[:160],
                            translated_quote=bad_frag,
                            explanation=f"форма первого лица «{bad_frag}» не совпадает с полом «{fact.value}» персонажа {speaker}",
                            severity=Severity.WARNING,
                            confidence=0.8,
                            resolution=resolution,
                            ambiguous_candidates=1,
                        )
                        if lore_issue is not None:
                            yield lore_issue
                    return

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
