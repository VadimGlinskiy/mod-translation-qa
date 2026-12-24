from __future__ import annotations

from mod_translation_qa.core.models import EetRecord, Issue
from mod_translation_qa.profiles.base import Profile

_SYSTEM = """Ты независимый редактор русской локализации игровых модификаций.
Проверь перевод относительно оригинала. Не переписывай текст без причины.
Верни ТОЛЬКО JSON по схеме:
{"record_id": "...", "verdict": "ok|suspect|error", "confidence": 0.0,
 "summary": "...", "issues": [{"rule_id": "...", "severity": "error|warning|info",
 "fragment": "...", "suggestion": "...", "explanation": "...", "confidence": 0.0}]}
Не утверждай термин, если его нет в глоссарии. Не предлагай исправление, если оно неоднозначно.
"""


def build_review_prompt(record: EetRecord, issues: list[Issue], profile: Profile) -> str:
    lines = [
        _SYSTEM,
        f"\nPROFILE: {profile.meta.id} {profile.version}",
        f"RECORD: {record.record_id}",
        f"GRUP.CHAMP: {record.identity.grup}.{record.identity.champ}",
        f"EDID: {record.identity.edid}",
        f"COMMENT: {record.comment}",
        f"STATUS: {record.status}",
        "\nORIGINAL:\n" + record.original,
        "\nTRANSLATION:\n" + record.translation,
    ]
    if issues:
        lines.append("\nLOCAL QA FINDINGS:")
        for issue in issues[:50]:
            lines.append(
                f"- [{issue.severity.value}] {issue.analyzer}/{issue.rule_id}: {issue.message}"
                + (f" | suggestion: {issue.suggestion}" if issue.suggestion else "")
            )
    terms = profile.terminology.terms[:80]
    if terms:
        lines.append("\nGLOSSARY (approved):")
        for term in terms:
            lines.append(f"- {term.source} => {term.target}")
    return "\n".join(lines)
