from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from mod_translation_qa.core.exceptions import ConfigurationError, ProfileNotFoundError
from mod_translation_qa.dictionaries.exceptions import ExceptionsData
from mod_translation_qa.dictionaries.proper_names import ProperNamesData
from mod_translation_qa.dictionaries.terminology import TerminologyData
from mod_translation_qa.profiles.base import AnalyzerConfig, GameRules, Profile, ProfileMeta

PROFILES_DIR = Path(__file__).resolve().parent


def _read_yaml(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except FileNotFoundError as exc:
        raise ConfigurationError(f"Profile file not found: {path}") from exc
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Invalid YAML in {path}: {exc}") from exc


def _load_part(value: Any, base_dir: Path, model):
    if isinstance(value, dict):
        return model.model_validate(value)
    if isinstance(value, str):
        data = _read_yaml(base_dir / value)
        if data is None:
            data = {}
        try:
            return model.model_validate(data)
        except Exception as exc:
            raise ConfigurationError(f"Invalid {model.__name__} in {base_dir / value}: {exc}") from exc
    raise ConfigurationError(f"Expected mapping or file name, got {type(value).__name__}")


def load_profile(profile: str | Path = "morrowind") -> Profile:
    path = Path(profile)
    if path.exists():
        main = path if path.is_file() else path / "profile.yaml"
        base_dir = main.parent
    else:
        base_dir = PROFILES_DIR / str(profile)
        main = base_dir / "profile.yaml"
        if not main.exists():
            raise ProfileNotFoundError(f"Unknown profile {profile!r}; expected {main}")
    data = _read_yaml(main)
    if not isinstance(data, dict):
        raise ConfigurationError(f"Profile {main} must contain a YAML mapping")
    meta_raw = data.get("profile") or {}
    if "id" not in meta_raw:
        meta_raw = {**meta_raw, "id": base_dir.name}
    if "name" not in meta_raw:
        meta_raw = {**meta_raw, "name": meta_raw["id"]}
    meta = ProfileMeta.model_validate(meta_raw)
    analyzers = {
        name: AnalyzerConfig.model_validate(cfg or {}) for name, cfg in (data.get("analyzers") or {}).items()
    }
    dictionaries = data.get("dictionaries") or {}
    rules = _load_part(data.get("rules", "game_rules.yaml"), base_dir, GameRules)
    terminology = _load_part(dictionaries.get("terminology", "terminology.yaml"), base_dir, TerminologyData)
    proper_names = _load_part(dictionaries.get("proper_names", "proper_names.yaml"), base_dir, ProperNamesData)
    exceptions = _load_part(dictionaries.get("exceptions", "exceptions.yaml"), base_dir, ExceptionsData)
    return Profile(
        meta=meta,
        analyzers=analyzers,
        rules=rules,
        terminology=terminology,
        proper_names=proper_names,
        exceptions=exceptions,
        directory=base_dir,
    )


def list_profiles() -> list[ProfileMeta]:
    result: list[ProfileMeta] = []
    for main in sorted(PROFILES_DIR.glob("*/profile.yaml")):
        data = _read_yaml(main) or {}
        meta_raw = data.get("profile") or {}
        meta_raw.setdefault("id", main.parent.name)
        meta_raw.setdefault("name", meta_raw["id"])
        result.append(ProfileMeta.model_validate(meta_raw))
    return result
