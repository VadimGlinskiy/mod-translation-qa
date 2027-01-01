from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.exceptions import QaError
from mod_translation_qa.core.models import QaRunResult, QaStatus
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit


class PluginQaError(QaError):
    """The binary plugin pair could not be normalized safely for QA."""


def resolve_plugin_core(explicit: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    configured = os.environ.get("BETHESDA_PLUGIN_CORE_EXE", "").strip()
    if configured:
        candidates.append(Path(configured).expanduser())
    skills_dir = Path(__file__).resolve().parents[3].parent
    core_root = skills_dir / "bethesda-plugin-core"
    executable = "bethesda-plugin-core.exe" if os.name == "nt" else "bethesda-plugin-core"
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / executable)
    candidates.extend(
        [
            core_root / "target" / "release" / executable,
            core_root / "target" / "debug" / executable,
        ]
    )
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.is_file():
            return resolved
    raise PluginQaError(
        "bethesda-plugin-core worker was not found. Set BETHESDA_PLUGIN_CORE_EXE "
        "or pass --core with the built executable path."
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_table_config(path: str | Path | None, label: str) -> list[dict[str, str]]:
    if path is None:
        return []
    config_path = Path(path).expanduser().resolve()
    try:
        value = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise PluginQaError(f"cannot read {label} JSON file {config_path}: {exc}") from exc
    if not isinstance(value, list):
        raise PluginQaError(f"{label} JSON must contain an array")
    tables: list[dict[str, str]] = []
    kinds: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise PluginQaError(f"{label}[{index}] must be an object")
        kind = str(item.get("kind") or "").casefold()
        source_path = Path(str(item.get("source_path") or "")).expanduser().resolve()
        if kind not in {"strings", "dlstrings", "ilstrings"} or not source_path.is_file():
            raise PluginQaError(f"{label}[{index}] needs a valid kind and existing source_path")
        if kind in kinds:
            raise PluginQaError(f"{label} contains duplicate table kind {kind}")
        kinds.add(kind)
        tables.append({"kind": kind, "source_path": str(source_path)})
    return tables


def _worker_batch(core: Path, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload = "".join(json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n" for request in requests)
    try:
        completed = subprocess.run(
            [str(core), "worker"],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1800,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PluginQaError(f"cannot run plugin core worker: {exc}") from exc
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if completed.returncode != 0 or len(lines) != len(requests):
        detail = completed.stderr.strip()[-2000:] or completed.stdout.strip()[-2000:]
        raise PluginQaError(f"plugin core worker returned an invalid response batch: {detail}")
    responses: list[dict[str, Any]] = []
    for request, line in zip(requests, lines, strict=True):
        try:
            response = json.loads(line)
        except ValueError as exc:
            raise PluginQaError(f"plugin core returned invalid JSON for {request['request_id']}") from exc
        if response.get("request_id") != request["request_id"]:
            raise PluginQaError("plugin core response request_id did not match")
        if not response.get("ok"):
            error = response.get("error") if isinstance(response.get("error"), dict) else {}
            raise PluginQaError(
                f"plugin core {request['operation']} failed [{error.get('code', 'unknown')}]: "
                f"{error.get('message', 'no error details')}"
            )
        result = response.get("result")
        if not isinstance(result, dict):
            raise PluginQaError(f"plugin core {request['operation']} returned no result object")
        responses.append(result)
    return responses


def _request(request_id: str, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "protocol_version": 1,
        "request_id": request_id,
        "operation": operation,
        "arguments": arguments,
    }


def _identity(record) -> tuple[str, str, str, str, str, int]:
    identity = record.identity
    return (
        identity.grup,
        identity.form_id,
        identity.edid,
        identity.champ,
        identity.index,
        identity.occurrence,
    )


def _merge_projection(source_xml: Path, output_xml: Path, merged_xml: Path) -> int:
    parser = EetParser()
    source_doc = parser.open(source_xml)
    output_doc = parser.open(output_xml)
    source_rows = list(source_doc.iter_records())
    output_rows = list(output_doc.iter_records())
    if len(source_rows) != len(output_rows):
        raise PluginQaError(
            f"source/output projection row count differs: {len(source_rows)} vs {len(output_rows)}"
        )
    edits: list[TextEdit] = []
    for source_row, output_row in zip(source_rows, output_rows, strict=True):
        source_identity = _identity(source_row)
        output_identity = _identity(output_row)
        if source_identity != output_identity:
            raise PluginQaError(
                f"source/output field identity differs at row {source_row.ordinal}: "
                f"{source_row.record_id} vs {output_row.record_id}"
            )
        target_text = output_row.original
        edits.append(
            TextEdit(
                record_ordinal=source_row.ordinal,
                record_id=source_row.record_id,
                fragment_start=0,
                fragment_end=len(source_row.translation),
                before_fragment=source_row.translation,
                after_fragment=target_text,
                before_text=source_row.translation,
                after_text=target_text,
                rule_id="plugin_projection_pair",
                level="none",
            )
        )
    merged_xml.write_bytes(source_xml.read_bytes())
    EetWriter(parser).apply(
        merged_xml,
        edits,
        expected_file_sha256=_sha256(merged_xml),
        run_id="plugin-qa-normalize",
    )
    return len(source_rows)


def check_plugin_pair(
    *,
    source_plugin: str | Path,
    translated_plugin: str | Path,
    game: str,
    encoding: str,
    core_binary: str | Path | None = None,
    expected_package: str | Path | None = None,
    source_tables_json: str | Path | None = None,
    translated_tables_json: str | Path | None = None,
    profile: str | None = None,
    analyzers: set[str] | None = None,
    only_translated: bool = False,
    statuses: set[str] | None = None,
    limit: int | None = None,
    config: QaConfig | None = None,
    progress: bool = True,
) -> QaRunResult:
    source = Path(source_plugin).expanduser().resolve()
    output = Path(translated_plugin).expanduser().resolve()
    if not source.is_file() or not output.is_file():
        raise PluginQaError("source_plugin and translated_plugin must be existing files")
    if source == output:
        raise PluginQaError("source_plugin and translated_plugin must have separate paths")
    package = Path(expected_package).expanduser().resolve() if expected_package is not None else None
    if package is not None and not package.is_file():
        raise PluginQaError("expected_package must be an existing BMT translation projection package")
    source_tables = _load_table_config(source_tables_json, "source_tables")
    output_tables = _load_table_config(translated_tables_json, "translated_tables")
    source_kinds = {item["kind"] for item in source_tables}
    output_kinds = {item["kind"] for item in output_tables}
    if source_kinds != output_kinds:
        raise PluginQaError("source and translated table configurations must contain the same table kinds")
    if encoding not in {"utf8", "windows1251", "windows1252"}:
        raise PluginQaError("encoding must be utf8, windows1251, or windows1252")
    core = resolve_plugin_core(core_binary)
    selected_profile = profile or game

    with tempfile.TemporaryDirectory(prefix="modqa-plugin-") as temporary:
        temp = Path(temporary)
        source_xml = temp / "source.xml"
        output_xml = temp / "translated.xml"
        merged_xml = temp / "qa-projection.xml"
        requests = [
            _request("verify-source", "verify", {"game": game, "input_path": str(source)}),
            _request("verify-output", "verify", {"game": game, "input_path": str(output)}),
            _request(
                "extract-source",
                "extract",
                {
                    "game": game,
                    "input_path": str(source),
                    "package_path": str(temp / "source.package.json"),
                    "xml_path": str(source_xml),
                    "encoding": encoding,
                    **({"localized_tables": source_tables} if source_tables else {}),
                },
            ),
            _request(
                "extract-output",
                "extract",
                {
                    "game": game,
                    "input_path": str(output),
                    "package_path": str(temp / "output.package.json"),
                    "xml_path": str(output_xml),
                    "encoding": encoding,
                    **({"localized_tables": output_tables} if output_tables else {}),
                },
            ),
        ]
        if package is not None:
            output_tables_by_kind = {item["kind"]: item["source_path"] for item in output_tables}
            diff_tables = [
                {
                    "kind": item["kind"],
                    "source_path": item["source_path"],
                    "output_path": output_tables_by_kind[item["kind"]],
                }
                for item in source_tables
            ]
            requests.append(
                _request(
                    "authorized-diff",
                    "diff",
                    {
                        "game": game,
                        "baseline_path": str(source),
                        "output_path": str(output),
                        "package_path": str(package),
                        **({"localized_tables": diff_tables} if diff_tables else {}),
                    },
                )
            )
        responses = _worker_batch(core, requests)
        source_verify, output_verify, source_extract, output_extract = responses[:4]
        authorized_diff = responses[4] if package is not None else None
        if source_verify.get("passed") is not True or output_verify.get("passed") is not True:
            raise PluginQaError("source or translated plugin did not pass core verification")
        if source_extract.get("extraction_complete") is not True or output_extract.get("extraction_complete") is not True:
            raise PluginQaError(
                "plugin QA requires complete extraction. Provide matching localized source and translated tables."
            )
        source_structure = source_verify.get("structure") if isinstance(source_verify.get("structure"), dict) else {}
        output_structure = output_verify.get("structure") if isinstance(output_verify.get("structure"), dict) else {}
        matched_rows = _merge_projection(source_xml, output_xml, merged_xml)
        result = QAEngine(selected_profile, config or QaConfig()).check_file(
            merged_xml,
            analyzers=analyzers,
            only_translated=only_translated,
            statuses=statuses,
            limit=limit,
            progress=progress,
        )
        result.options["plugin_mode"] = {
            "read_only": True,
            "game": game,
            "encoding": encoding,
            "core_version": str((source_verify.get("validator") or {}).get("version") or "unknown"),
            "source_sha256": _sha256(source),
            "translated_sha256": _sha256(output),
            "source_record_count": source_structure.get("record_count"),
            "translated_record_count": output_structure.get("record_count"),
            "source_entry_count": source_extract.get("entry_count"),
            "translated_entry_count": output_extract.get("entry_count"),
            "matched_projection_rows": matched_rows,
            "unmatched_projection_rows": 0,
            "authorized_diff_status": (
                "passed" if authorized_diff and authorized_diff.get("passed") is True
                else "failed" if authorized_diff
                else "not_run_expected_package_missing"
            ),
            "authorized_diff": authorized_diff,
            "external_checker": "not_run",
            "auto_fix_supported": False,
        }
        result.coverage["plugin_integrity"] = {
            "source_parse": "passed",
            "translated_parse": "passed",
            "field_identity_alignment": "passed",
            "exact_authorized_diff": result.options["plugin_mode"]["authorized_diff_status"],
        }
        if authorized_diff is None:
            if result.status in {QaStatus.PASSED, QaStatus.PASSED_WITH_WARNINGS}:
                result.status = QaStatus.REVIEW_REQUIRED
            result.context_warnings.append(
                "Exact binary diff against an authorized BMT package was not run. "
                "Pass --package to distinguish authorized translations from other binary changes."
            )
        elif authorized_diff.get("passed") is not True:
            result.status = QaStatus.FAILED
            result.analyzer_errors.append(
                "The translated plugin differs from the exact output authorized by the BMT package."
            )
        result.file_path = str(output)
        result.files = [str(output)]
        result.file_sha256 = _sha256(output)
        result.document.path = str(output)
        for issue in result.issues:
            issue.file_path = str(output)
        return result
