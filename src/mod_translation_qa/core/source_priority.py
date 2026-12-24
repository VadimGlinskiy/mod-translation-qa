from __future__ import annotations

from typing import Literal

SourcePriority = Literal[
    "user",
    "canon",
    "project",
    "micro",
    "plot",
    "profile",
    "bdd",
    "tm",
    "ai",
    "heuristic",
]

PRIORITY_ORDER: dict[str, int] = {
    "user": 0,
    "canon": 1,
    "project": 2,
    "micro": 3,
    "plot": 4,
    "profile": 5,
    "bdd": 6,
    "tm": 7,
    "ai": 8,
    "heuristic": 9,
}
