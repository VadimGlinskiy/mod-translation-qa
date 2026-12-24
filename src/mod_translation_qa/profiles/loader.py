from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from mod_translation_qa.core.exceptions import ConfigurationError, ProfileNotFoundError
from mod_translation_qa.core.registry import ANALYZERS
from mod_translation_qa.dictionaries.exceptions import ExceptionsData
from mod_translation_qa.dictionaries.proper_names import ProperNamesData
from mod_translation_qa.dictionaries.terminology import TerminologyData
from mod_translation_qa.profiles.base import AnalyzerConfig, GameRules, Profile, ProfileMeta

PROFILES_DIR = Path(__file__).resolve().parent
_PROFILE_KEYS = {"profile", "analyzers", "dictionaries", "rules"}
_DICTIONARY_KEYS = {"terminology", "proper_names", "exceptions"}


def _read_yaml(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except FileNotFoundError as exc:
        raise ConfigurationError(f"Profile file not found: {path}") from exc
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Invalid YAML in {path}: {exc}") from exc
    except UnicodeError as exc:
        raise ConfigurationError(f"Profile file is not valid UTF-8: {path}") from exc


def _validate_model(value: Any, model, where: str):
    try:
        return model.model_validate(value)
    except Exception as exc:
        raise ConfigurationError(f"Invalid {model.__name__} in {where}: {exc}") from exc


def _check_keys(value: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(str(key) for key in value if key not in allowed)
    if unknown:
        raise ConfigurationError(f"Unknown key(s) in {where}: {', '.join(unknown)}")


def _profile_meta(data: dict[str, Any], base_dir: Path, main: Path) -> ProfileMeta:
    meta_raw = data.get("profile") or {}
    if not isinstance(meta_raw, dict):
        raise ConfigurationError(f"Profile metadata in {main} must be a YAML mapping")
    if "id" not in meta_raw:
        meta_raw = {**meta_raw, "id": base_dir.name}
    if "name" not in meta_raw:
        meta_raw = {**meta_raw, "name": meta_raw["id"]}
    return _validate_model(meta_raw, ProfileMeta, str(main))


def _load_part(value: Any, base_dir: Path, model):
    if isinstance(value, dict):
        return _validate_model(value, model, str(base_dir / "profile.yaml"))
    if isinstance(value, str):
        part_path = base_dir / value
        data = _read_yaml(part_path)
        if data is None:
            data = {}
        return _validate_model(data, model, str(part_path))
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
    _check_keys(data, _PROFILE_KEYS, str(main))
    meta = _profile_meta(data, base_dir, main)
    analyzers_raw = data.get("analyzers") or {}
    if not isinstance(analyzers_raw, dict):
        raise ConfigurationError(f"Analyzer configuration in {main} must be a YAML mapping")
    _check_keys(analyzers_raw, set(ANALYZERS), f"analyzers in {main}")
    analyzers = {
        name: _validate_model(cfg or {}, AnalyzerConfig, f"analyzers.{name} in {main}")
        for name, cfg in analyzers_raw.items()
    }
    dictionaries = data.get("dictionaries") or {}
    if not isinstance(dictionaries, dict):
        raise ConfigurationError(f"Dictionary references in {main} must be a YAML mapping")
    _check_keys(dictionaries, _DICTIONARY_KEYS, f"dictionaries in {main}")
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
        if not isinstance(data, dict):
            raise ConfigurationError(f"Profile {main} must contain a YAML mapping")
        _check_keys(data, _PROFILE_KEYS, str(main))
        result.append(_profile_meta(data, main.parent, main))
    return result
