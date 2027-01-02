"""Dynamic analyzer metadata catalog and check presets (DESK-08)."""
from __future__ import annotations

from typing import Any

from mod_translation_qa.core.registry import ANALYZER_ORDER
from mod_translation_qa.services.validation import ANALYZER_SCOPES

ANALYZER_META: dict[str, dict[str, str]] = {
    "technical": {
        "title": "Технические проверки",
        "description": "Метки (%PCName, %d), теги HTML/шрифтов, кодировка cp1251, целостность скриптов.",
        "dependency": "",
    },
    "profanity": {
        "title": "Обсценная лексика",
        "description": "Блокирующая проверка русского перевода на явную обсценную лексику.",
        "dependency": "",
    },
    "game_rules": {
        "title": "Правила игры",
        "description": "Специфичные ограничения выбранного игрового профиля.",
        "dependency": "",
    },
    "terminology": {
        "title": "Терминология и лор",
        "description": "Сверка терминов со словарями профиля, глоссарием и опциональным bdd.sqlite.",
        "dependency": "bdd.sqlite (необязательно)",
    },
    "consistency": {
        "title": "Согласованность",
        "description": "Разные переводы одинаковых строк и терминов внутри файла.",
        "dependency": "",
    },
    "semantic": {
        "title": "Семантика",
        "description": "Расхождения чисел, отрицаний, родов и смысловых маркеров.",
        "dependency": "",
    },
    "style": {
        "title": "Стилистика",
        "description": "Современные выражения, канцеляризмы и соответствие тону мира игры.",
        "dependency": "",
    },
    "morphology": {
        "title": "Морфология",
        "description": "Согласование родов, падежей и словоформ русского текста.",
        "dependency": "",
    },
    "syntax": {
        "title": "Синтаксис и пунктуация",
        "description": "Пробелы перед знаками препинания, парность кавычек и скобок.",
        "dependency": "",
    },
    "spelling": {
        "title": "Орфография",
        "description": "Опечатки и неизвестные слова.",
        "dependency": "Hunspell (необязательно)",
    },
    "grammar": {
        "title": "Грамматика",
        "description": "Грамматические проверки через внешний LanguageTool.",
        "dependency": "Java + LanguageTool (необязательно)",
    },
    "context_plot": {
        "title": "Контекст и сюжет",
        "description": "Связи диалогов, говорящих и квестовых реплик (при наличии контекста).",
        "dependency": "Контекст диалогов (необязательно)",
    },
}

CHECK_PRESETS: dict[str, dict[str, Any]] = {
    "quick": {
        "title": "Быстрая",
        "analyzers": ["technical", "profanity", "game_rules"],
    },
    "recommended": {
        "title": "Рекомендуемая",
        "analyzers": ["technical", "profanity", "game_rules", "terminology", "consistency", "semantic", "style", "morphology", "syntax"],
    },
    "full": {
        "title": "Полная",
        "analyzers": list(ANALYZER_ORDER),
    },
    "terminology": {
        "title": "Терминология",
        "analyzers": ["technical", "profanity", "terminology", "consistency"],
    },
    "literary": {
        "title": "Литературная вычитка",
        "analyzers": ["profanity", "style", "semantic", "morphology", "syntax", "spelling", "grammar"],
    },
    "pre_release": {
        "title": "Перед релизом",
        "analyzers": list(ANALYZER_ORDER),
    },
}


def get_analyzers_catalog() -> dict[str, Any]:
    catalog = []
    for name in ANALYZER_ORDER:
        meta = ANALYZER_META.get(name, {"title": name, "description": "", "dependency": ""})
        catalog.append({
            "id": name,
            "title": meta["title"],
            "description": meta["description"],
            "scope": ANALYZER_SCOPES.get(name, "record"),
            "dependency": meta["dependency"],
            "available": True,
        })
    return {
        "analyzers": list(ANALYZER_ORDER),
        "catalog": catalog,
        "presets": CHECK_PRESETS,
    }
