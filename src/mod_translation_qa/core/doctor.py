"""Environment and readiness diagnostics (`modqa doctor`) (QA-D02)."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from typing import Any

from mod_translation_qa._version import __version__
from mod_translation_qa.config import QaConfig
from mod_translation_qa.profiles.loader import list_profiles, load_profile


def _check_module(name: str) -> dict[str, Any]:
    try:
        __import__(name)
        return {"status": "ok"}
    except Exception as exc:
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}


def run_doctor(
    *,
    profile_id: str | None = None,
    config: QaConfig | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Inspect analyzers, dictionaries, Java/LT, profiles, SQLite, and disk space."""
    cfg = config or QaConfig.from_env()
    profiles = [p.id for p in list_profiles()]
    profile_status: dict[str, Any] = {"available": sorted(profiles)}
    if profile_id:
        try:
            prof = load_profile(profile_id)
            profile_status["selected"] = {
                "id": prof.meta.id,
                "version": prof.meta.version,
                "xml_encoding": prof.rules.xml_encoding,
                "target_charset": prof.rules.effective_target_charset,
                "dictionary_encoding": prof.rules.dictionary_encoding,
            }
        except Exception as exc:
            profile_status["selected_error"] = str(exc)

    java_path = shutil.which("java")
    disk = shutil.disk_usage(Path.cwd())
    free_mb = round(disk.free / (1024 * 1024), 1)

    sqlite_status: dict[str, Any] = {"status": "skipped"}
    if db_path is not None:
        p = Path(db_path)
        if p.is_file():
            try:
                conn = sqlite3.connect(str(p))
                try:
                    row = conn.execute("PRAGMA integrity_check").fetchone()
                    sqlite_status = {"status": "ok" if row and row[0] == "ok" else "error", "integrity": row[0] if row else ""}
                finally:
                    conn.close()
            except Exception as exc:
                sqlite_status = {"status": "error", "reason": str(exc)}
        else:
            sqlite_status = {"status": "missing"}

    lt_mod = _check_module("language_tool_python")
    morph_mod = _check_module("pymorphy3")
    spell_mod = _check_module("spylls")
    fuzz_mod = _check_module("rapidfuzz")

    analyzers = {
        "technical": {"status": "ok"},
        "terminology": {"status": "ok"},
        "spelling": spell_mod,
        "grammar": lt_mod if java_path else {"status": "unavailable", "reason": "java not on PATH"},
        "morphology": morph_mod,
        "semantic": {"status": "ok"},
        "ai_review": {"status": "enabled" if cfg.ai_enabled else "disabled"},
    }
    offline_ready = True
    ready = (
        analyzers["technical"]["status"] == "ok"
        and analyzers["terminology"]["status"] == "ok"
        and "selected_error" not in profile_status
        and sqlite_status["status"] in {"ok", "skipped", "missing"}
        and free_mb > 100
    )

    return {
        "engine_version": __version__,
        "ready": ready,
        "offline": offline_ready,
        "profiles": profile_status,
        "java_on_path": bool(java_path),
        "optional_deps": {
            "language_tool_python": lt_mod,
            "pymorphy3": morph_mod,
            "spylls": spell_mod,
            "rapidfuzz": fuzz_mod,
        },
        "analyzers": analyzers,
        "sqlite": sqlite_status,
        "free_disk_mb": free_mb,
        "shared_paths": _inspect_shared_paths(),
    }


def _inspect_shared_paths() -> dict[str, Any]:
    import json

    target = Path.home() / ".config" / "bethesda-skills" / "paths.json"
    entries: dict[str, Any] = {}
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                entries = raw
        except (OSError, ValueError):
            entries = {}
    bmt_repo = str(entries.get("bmt_repo") or "").strip()
    modqa_repo = str(entries.get("modqa_repo") or "").strip()
    return {
        "path": str(target),
        "exists": target.is_file(),
        "entries": entries,
        "bmt_repo_exists": bool(bmt_repo and Path(bmt_repo).is_dir()),
        "modqa_repo_exists": bool(modqa_repo and Path(modqa_repo).is_dir()),
    }
