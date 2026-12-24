from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CASES = ("nomn", "gent", "datv", "accs", "ablt", "loct")


class ProperNameEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical: str
    source: str = ""
    gender: Literal["masc", "femn", "neut", ""] = ""
    animacy: Literal["anim", "inan", ""] = ""
    indeclinable: bool = False
    forms: dict[str, str] = Field(default_factory=dict)
    allowed_variants: list[str] = Field(default_factory=list)
    note: str = ""

    @model_validator(mode="after")
    def _fill_nominative(self) -> "ProperNameEntry":
        if self.forms and "nomn" not in self.forms:
            self.forms["nomn"] = self.canonical
        if self.indeclinable and self.forms:
            self.forms = {key: self.canonical for key in self.forms}
        unknown = set(self.forms) - set(CASES)
        if unknown:
            raise ValueError(f"unknown case keys for {self.canonical}: {sorted(unknown)}")
        return self

    def all_forms(self) -> list[str]:
        values = {self.canonical, *self.forms.values(), *self.allowed_variants}
        return [v for v in values if v]


class ProperNamesData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    names: list[ProperNameEntry] = Field(default_factory=list)
