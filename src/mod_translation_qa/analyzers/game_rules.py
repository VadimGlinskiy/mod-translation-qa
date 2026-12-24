from __future__ import annotations

import re
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordKind, Severity

_FORMAL = re.compile(r"\b(вы|вас|вам|вами|ваш\w*)\b", re.IGNORECASE)


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class GameRulesAnalyzer(BaseAnalyzer):
    name = "game_rules"

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        kind = _kind(record, context)
        if kind in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        text = record.translation
        if not text.strip():
            return
        rules = context.profile.rules
        field = f"{record.identity.grup}.{record.identity.champ}"
        if field in rules.player_address_fields:
            for match in _FORMAL.finditer(text):
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="formal_player_address",
                    severity=Severity.WARNING,
                    category=IssueCategory.GAME_RULES,
                    message=(
                        f"Обращение к игроку «{match.group(0)}»: в Morrowind обычно "
                        f"используется «{rules.informal_address}», «{rules.formal_address}» только для множественного числа"
                    ),
                    original_fragment=match.group(0),
                    fragment_start=match.start(),
                    fragment_end=match.end(),
                    confidence=0.55,
                    source="profile",
                )
        if record.status.strip() == "80":
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="status_80_needs_review",
                severity=Severity.INFO,
                category=IssueCategory.GAME_RULES,
                message="STATUS=80: нечёткий перевод требует ручной проверки",
                confidence=0.9,
                source="eet",
            )
