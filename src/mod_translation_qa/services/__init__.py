"""Shared transport-agnostic services for ModQA CLI, HTTP serve, and Desktop worker."""
from __future__ import annotations

from mod_translation_qa.services.editing import EditingService
from mod_translation_qa.services.models import (
    SCHEMA_VERSION,
    EditOperation,
    ProjectState,
    RunSnapshotMeta,
    ServiceError,
)
from mod_translation_qa.services.project import ProjectService
from mod_translation_qa.services.safety import (
    PROTECTED_SCRIPT_CHAMPS,
    PROTECTED_SCRIPT_GRUPS,
    build_full_replace_edit,
    is_protected_script_record,
    sha256_file,
    verify_expected_sha,
    verify_expected_translation,
)

__all__ = [
    "EditOperation",
    "EditingService",
    "PROTECTED_SCRIPT_CHAMPS",
    "PROTECTED_SCRIPT_GRUPS",
    "ProjectService",
    "ProjectState",
    "RunSnapshotMeta",
    "SCHEMA_VERSION",
    "ServiceError",
    "build_full_replace_edit",
    "is_protected_script_record",
    "sha256_file",
    "verify_expected_sha",
    "verify_expected_translation",
]
