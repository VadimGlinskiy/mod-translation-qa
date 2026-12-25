from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from mod_translation_qa.core.models import Issue, IssueCategory, QaRunResult, Severity, sha256_bytes
from mod_translation_qa.core.scoring import qa_status, score_issues, summarize
from mod_translation_qa.integrations.base import BaseIntegration, IntegrationError
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit


def load_work_translations(work_dir: str | Path) -> dict[int, str]:
    """Read the translator's pending out/*.json files without touching its database."""
    work = Path(work_dir)
    out_dir = work / "out"
    if not out_dir.is_dir():
        raise IntegrationError(f"Not a translator work dir (missing out/): {work}")
    merged: dict[int, str] = {}
    for path in sorted(out_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise IntegrationError(f"Invalid translator output {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise IntegrationError(f"Translator output must be an index-to-text JSON object: {path}")
        for key, value in data.items():
            if not isinstance(key, str) or not key.isdecimal() or not isinstance(value, str):
                raise IntegrationError(
                    f"Translator output entries must map numeric indices to text in {path}; got {key!r}"
                )
            merged[int(key)] = value
    dups = work / "dups.json"
    if dups.exists():
        try:
            duplicate_map = json.loads(dups.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise IntegrationError(f"Invalid duplicate map {dups}: {exc}") from exc
        if not isinstance(duplicate_map, dict):
            raise IntegrationError(f"Duplicate map must be a JSON object: {dups}")
        for duplicate, primary in duplicate_map.items():
            if not str(duplicate).isdecimal() or not str(primary).isdecimal():
                raise IntegrationError(f"Duplicate map indices must be numeric in {dups}")
            if int(primary) in merged:
                merged[int(duplicate)] = merged[int(primary)]
    return merged


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _outputs_sha256(work_dir: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted((work_dir / "out").glob("*.json")):
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def load_audit_report(work_dir: str | Path) -> tuple[dict | None, str | None]:
    """Return only a supported audit report bound to the current backup and outputs."""
    work = Path(work_dir)
    report_path = work / "audit_report.json"
    if not report_path.is_file():
        return None, None
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return None, f"Cannot import {report_path.name}: {exc}"
    required = {"schema_version", "producer", "source_xml_sha256", "outputs_sha256", "summary", "issues"}
    if not isinstance(report, dict) or not required <= report.keys():
        return None, f"Cannot import {report_path.name}: report schema is incomplete"
    if report["schema_version"] != "1.0" or report["producer"] != "oblivion-mod-translator":
        return None, f"Cannot import {report_path.name}: unsupported producer or schema version"
    backup = work / "orig_backup.xml"
    if not backup.is_file():
        return None, f"Cannot verify {report_path.name}: orig_backup.xml is missing"
    if report["source_xml_sha256"] != _file_sha256(backup):
        return None, f"Skipped stale {report_path.name}: source XML hash does not match"
    if report["outputs_sha256"] != _outputs_sha256(work):
        return None, f"Skipped stale {report_path.name}: translator outputs have changed"
    if not isinstance(report["summary"], dict) or not isinstance(report["issues"], list):
        return None, f"Cannot import {report_path.name}: invalid summary or issues"
    return report, None


def _manifest_path(work: Path, manifest: dict) -> Path | None:
    raw = manifest.get("mod_xml") or manifest.get("xml_path")
    if not isinstance(raw, str) or not raw.strip():
        return None
    path = Path(raw)
    return path if path.is_absolute() else (work / path).resolve()


@dataclass(frozen=True, slots=True)
class AuditImportResult:
    imported_count: int = 0
    duplicate_count: int = 0
    warning: str | None = None


class EetTranslatorIntegration(BaseIntegration):
    """Shared, non-invasive adapter for EET translator work folders."""

    name = "eet-mod-translator"

    def __init__(self, translator_repo: str | Path | None = None) -> None:
        self.repo = Path(translator_repo) if translator_repo is not None else None

    def available(self) -> bool:
        return self.repo is None or (self.repo / "eet_tool.py").is_file()

    def import_audit_report(
        self, work_dir: str | Path, effective_xml: str | Path, result: QaRunResult
    ) -> AuditImportResult:
        """Import translator-specific audit data when this adapter supports it."""
        return AuditImportResult()

    def materialize_work_xml(
        self, work_dir: str | Path, destination: str | Path
    ) -> tuple[Path, str, Path]:
        """Choose a hash-verified final XML or overlay pending out/*.json on the backup."""
        work = Path(work_dir).resolve()
        out_dir = work / "out"
        if not out_dir.is_dir():
            raise IntegrationError(f"Not an EET translator work directory (missing out/): {work}")

        manifest_path = work / "manifest.json"
        manifest: dict = {}
        if manifest_path.exists():
            try:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise IntegrationError(f"Invalid translator manifest {manifest_path}: {exc}") from exc
            if not isinstance(payload, dict):
                raise IntegrationError(f"Translator manifest must be a JSON object: {manifest_path}")
            manifest = payload

        final_xml = _manifest_path(work, manifest)
        applied_hash = str(manifest.get("applied_xml_sha256") or "").casefold().removeprefix("sha256:")
        if final_xml is not None and final_xml.is_file() and applied_hash:
            if _file_sha256(final_xml).casefold() == applied_hash:
                return final_xml, "verified_final_xml", final_xml

        backup = work / "orig_backup.xml"
        if not backup.is_file():
            raise IntegrationError(
                f"No verified final XML or orig_backup.xml in {work}; cannot safely use translator outputs"
            )
        source_hash = str(manifest.get("source_xml_sha256") or "").casefold().removeprefix("sha256:")
        if source_hash and _file_sha256(backup).casefold() != source_hash:
            raise IntegrationError(f"orig_backup.xml does not match manifest source hash: {backup}")

        effective = Path(destination)
        self.overlay_pending(backup, work, effective)
        context_xml = final_xml if final_xml is not None and final_xml.is_file() else backup
        return effective, "pending_out_json", context_xml

    def overlay_pending(self, source_xml: str | Path, work_dir: str | Path, destination: str | Path) -> Path:
        """Copy the XML and overlay pending translations, so QA can check them before apply."""
        source = Path(source_xml)
        dest = Path(destination)
        merged = load_work_translations(work_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        document = EetParser().open(dest)
        edits: list[TextEdit] = []
        for record in document.iter_records():
            new_text = merged.get(record.ordinal)
            if new_text is None or new_text == record.translation:
                continue
            if record.translation:
                edits.append(
                    TextEdit(
                        record_ordinal=record.ordinal,
                        record_id=record.record_id,
                        fragment_start=0,
                        fragment_end=len(record.translation),
                        before_fragment=record.translation,
                        after_fragment=new_text,
                        before_text=record.translation,
                        after_text=new_text,
                        rule_id="translator_pending",
                        level="review",
                    )
                )
            else:
                edits.append(
                    TextEdit(
                        record_ordinal=record.ordinal,
                        record_id=record.record_id,
                        fragment_start=0,
                        fragment_end=0,
                        before_fragment="",
                        after_fragment=new_text,
                        before_text="",
                        after_text=new_text,
                        rule_id="translator_pending",
                        level="review",
                    )
                )
        if edits:
            EetWriter().apply(
                dest,
                edits,
                expected_file_sha256=sha256_bytes(dest.read_bytes()),
                backup_dir=None,
                journal_dir=None,
                run_id="overlay",
            )
        return dest


class OblivionTranslatorIntegration(EetTranslatorIntegration):
    name = "oblivion-mod-translator"

    def import_audit_report(
        self, work_dir: str | Path, effective_xml: str | Path, result: QaRunResult
    ) -> AuditImportResult:
        audit_report, audit_warning = load_audit_report(work_dir)
        if audit_report is None:
            return AuditImportResult(warning=audit_warning)

        work = Path(work_dir).resolve()
        records = {record.ordinal: record for record in EetParser().open(effective_xml).iter_records()}
        existing_rules = {(issue.record_ordinal, issue.rule_id) for issue in result.issues}
        equivalent_rules = {
            "missing_translation": {"empty_translation"},
            "forbidden_glyph": {"forbidden_glyph"},
            "cp1251_encoding": {"charset_error"},
            "space_before_punctuation": {"space_before_punctuation"},
            "book_html_tags": {"tag_mismatch", "book_dropcap_mismatch"},
        }
        imported_count = 0
        duplicate_count = 0
        for item in audit_report["issues"]:
            if not isinstance(item, dict):
                audit_warning = "Skipped malformed entries in audit_report.json"
                continue
            try:
                ordinal = int(item["record_index"])
                rule_id = str(item["rule_id"])
                severity = Severity(item["severity"])
                if severity not in {Severity.ERROR, Severity.WARNING}:
                    raise ValueError("unsupported severity")
            except (KeyError, TypeError, ValueError):
                audit_warning = "Skipped malformed entries in audit_report.json"
                continue
            aliases = equivalent_rules.get(rule_id, set())
            if any((ordinal, alias) in existing_rules for alias in aliases):
                duplicate_count += 1
                continue
            record = records.get(ordinal)
            result.issues.append(
                Issue(
                    record_id=str(item.get("record_id") or (record.record_id if record else f"AUDIT:{ordinal}")),
                    record_uid=record.record_uid if record else "",
                    record_ordinal=ordinal,
                    analyzer="translator_audit",
                    rule_id=rule_id,
                    severity=severity,
                    category=(
                        IssueCategory.STYLE
                        if rule_id == "dialogue_vy"
                        else IssueCategory.GRAMMAR
                        if rule_id == "player_gender_suspect"
                        else IssueCategory.TECHNICAL
                    ),
                    message=str(item.get("message", "")),
                    original_text=str(item.get("original", "")),
                    translated_text=str(item.get("translation", "")),
                    source="audit_report.json",
                    evidence=["audit_report.json"],
                    file_path=str(work),
                    context={"translator_rule_id": rule_id, "details": item.get("details", {})},
                )
            )
            imported_count += 1

        result.summary = summarize(result.issues, records_checked=result.summary.records_checked)
        result.score = round(score_issues(result.issues), 2)
        result.status = qa_status(result.issues, analyzer_errors=result.analyzer_errors)
        return AuditImportResult(imported_count, duplicate_count, audit_warning)


class MorrowindTranslatorIntegration(EetTranslatorIntegration):
    name = "morrowind-mod-translator"


class SkyrimTranslatorIntegration(EetTranslatorIntegration):
    name = "skyrim-mod-translator"


class Fallout3TranslatorIntegration(EetTranslatorIntegration):
    name = "fallout3-mod-translator"


class NewVegasTranslatorIntegration(EetTranslatorIntegration):
    name = "vegas-mod-translator"


class Fallout4TranslatorIntegration(EetTranslatorIntegration):
    name = "fallout4-mod-translator"


def translator_integration_for_profile(profile_id: str) -> EetTranslatorIntegration:
    """Return the supported EET work-folder adapter for a game profile."""
    adapters = {
        "oblivion": OblivionTranslatorIntegration,
        "morrowind": MorrowindTranslatorIntegration,
        "skyrim": SkyrimTranslatorIntegration,
        "fallout3": Fallout3TranslatorIntegration,
        "vegas": NewVegasTranslatorIntegration,
        "fallout4": Fallout4TranslatorIntegration,
    }
    try:
        adapter_type = adapters[profile_id.casefold()]
    except KeyError as exc:
        raise IntegrationError(
            f"No translator work-folder adapter is configured for profile {profile_id!r}"
        ) from exc
    return adapter_type()
