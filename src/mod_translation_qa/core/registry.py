from __future__ import annotations

from mod_translation_qa.analyzers.base import BaseAnalyzer
from mod_translation_qa.analyzers.consistency import ConsistencyAnalyzer
from mod_translation_qa.analyzers.context_plot import ContextPlotAnalyzer
from mod_translation_qa.analyzers.game_rules import GameRulesAnalyzer
from mod_translation_qa.analyzers.grammar import GrammarAnalyzer
from mod_translation_qa.analyzers.morphology import MorphologyAnalyzer
from mod_translation_qa.analyzers.profanity import ProfanityAnalyzer
from mod_translation_qa.analyzers.semantic import SemanticAnalyzer
from mod_translation_qa.analyzers.spelling import SpellingAnalyzer
from mod_translation_qa.analyzers.style import StyleAnalyzer
from mod_translation_qa.analyzers.syntax import SyntaxAnalyzer
from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.analyzers.terminology import TerminologyAnalyzer
from mod_translation_qa.profiles.base import Profile

ANALYZERS: dict[str, type[BaseAnalyzer]] = {
    "technical": TechnicalAnalyzer,
    "game_rules": GameRulesAnalyzer,
    "terminology": TerminologyAnalyzer,
    "morphology": MorphologyAnalyzer,
    "profanity": ProfanityAnalyzer,
    "grammar": GrammarAnalyzer,
    "spelling": SpellingAnalyzer,
    "syntax": SyntaxAnalyzer,
    "style": StyleAnalyzer,
    "semantic": SemanticAnalyzer,
    "consistency": ConsistencyAnalyzer,
    "context_plot": ContextPlotAnalyzer,
}

ANALYZER_ORDER = list(ANALYZERS)
_REQUIRED_ANALYZERS = {"profanity"}


def build_analyzers(profile: Profile, selected: set[str] | None = None) -> dict[str, BaseAnalyzer]:
    result: dict[str, BaseAnalyzer] = {}
    selected_names = None if selected is None else selected | _REQUIRED_ANALYZERS
    for name in ANALYZER_ORDER:
        if selected_names is not None:
            if name not in selected_names:
                continue
            config = profile.analyzers.get(name)
        else:
            config = profile.analyzers.get(name)
            if name not in _REQUIRED_ANALYZERS and (config is None or not config.enabled):
                continue
        result[name] = ANALYZERS[name](config)
    return result
