from __future__ import annotations

from abc import ABC, abstractmethod

from mod_translation_qa.core.exceptions import QaError


class IntegrationError(QaError):
    """External translator integration failed."""


class BaseIntegration(ABC):
    name: str = "base"

    @abstractmethod
    def available(self) -> bool:
        raise NotImplementedError
