from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.autofix.journal import FixJournal, append_result
from mod_translation_qa.core.exceptions import EetWriteError
from mod_translation_qa.core.models import sha256_bytes, sha256_text
from mod_translation_qa.parsers.eet_parser import EetParser


@dataclass(slots=True)
class TextEdit:
    record_ordinal: int
    record_id: str
    fragment_start: int
    fragment_end: int
    before_fragment: str
    after_fragment: str
    before_text: str
    after_text: str
    rule_id: str
    level: str


@dataclass(slots=True)
class WriteResult:
    updated: int
    backup_path: Path | None
    journal_path: Path | None
    file_sha256_after: str
    applied_edits: list[TextEdit] = field(default_factory=list)
    journal_error: str | None = None


def _norm_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


_EET_REF_TOKEN_RE = re.compile(r"\[\[EETREF_([0-9a-fA-F]+)\]\]")
_NUMERIC_REF_RE = re.compile(r"^&#(?:[0-9]+|x[0-9a-fA-F]+);$")


def _restore_eet_refs(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        try:
            decoded = bytes.fromhex(match.group(1)).decode("ascii")
        except ValueError:
            return match.group(0)
        return decoded if _NUMERIC_REF_RE.fullmatch(decoded) else match.group(0)

    return _EET_REF_TOKEN_RE.sub(_repl, text)


def _encode_text(text: str, newline: str) -> str:
    normalized = _norm_newlines(text)
    if newline == "\r\n":
        normalized = normalized.replace("\n", "\r\n")
    return _restore_eet_refs(escape(normalized))


class EetWriter:
    def __init__(self, parser: EetParser | None = None) -> None:
        self.parser = parser or EetParser()

    def apply(
        self,
        path: str | Path,
        edits: list[TextEdit],
        *,
        expected_file_sha256: str,
        backup_dir: str | Path | None = None,
        journal_dir: str | Path | None = None,
        run_id: str | None = None,
        metadata: dict | None = None,
    ) -> WriteResult:
        target = Path(path)
        if not edits:
            return WriteResult(0, None, None, sha256_bytes(target.read_bytes()))
        run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        doc = self.parser.open(target)
        if doc.raw_sha256 != expected_file_sha256:
            raise EetWriteError(
                "File changed since QA run; refusing to write. Re-run the check before applying fixes."
            )
        by_record: dict[int, list[TextEdit]] = {}
        for edit in edits:
            by_record.setdefault(edit.record_ordinal, []).append(edit)
        last_requested_ordinal = max(by_record)

        replacements: list[tuple[int, int, str]] = []
        expected_new: dict[int, str] = {}
        processed: set[int] = set()
        applied: list[TextEdit] = []
        for record in doc.iter_records():
            record_edits = by_record.get(record.ordinal)
            if not record_edits:
                if record.ordinal > last_requested_ordinal:
                    break
                continue
            for edit in record_edits:
                if edit.record_id != record.record_id:
                    raise EetWriteError(f"Record id mismatch at ordinal {record.ordinal}: {edit.record_id} != {record.record_id}")
                if edit.before_text != record.translation:
                    raise EetWriteError(f"Translation changed at {record.record_id}; refusing to overwrite")
                if not (0 <= edit.fragment_start <= edit.fragment_end <= len(record.translation)):
                    raise EetWriteError(f"Invalid fragment span at {record.record_id}")
                actual = record.translation[edit.fragment_start : edit.fragment_end]
                if actual != edit.before_fragment:
                    raise EetWriteError(
                        f"Fragment mismatch at {record.record_id}: expected {edit.before_fragment!r}, got {actual!r}"
                    )
            ordered = sorted(record_edits, key=lambda e: e.fragment_start, reverse=True)
            last_start = len(record.translation)
            new_text = record.translation
            for edit in ordered:
                if edit.fragment_end > last_start:
                    raise EetWriteError(f"Overlapping edits at {record.record_id}")
                last_start = edit.fragment_start
                new_text = new_text[: edit.fragment_start] + edit.after_fragment + new_text[edit.fragment_end :]
            if new_text == record.translation:
                processed.add(record.ordinal)
                continue
            expected_new[record.ordinal] = new_text
            processed.add(record.ordinal)
            applied.extend(record_edits)
            if record.trad_content_start is not None and record.trad_content_end is not None:
                start, end = record.trad_content_start, record.trad_content_end
                replacement = _encode_text(new_text, doc.newline)
            else:
                raw_tag = doc.text[record.trad_tag_start : record.trad_tag_end]
                if raw_tag.endswith("/>"):
                    open_tag = raw_tag[:-2].rstrip() + ">"
                else:
                    open_tag = "<TRADUIT>"
                start, end = record.trad_tag_start, record.trad_tag_end
                replacement = open_tag + _encode_text(new_text, doc.newline) + "</TRADUIT>"
            replacements.append((start, end, replacement))

        missing = set(by_record) - processed
        if missing:
            raise EetWriteError(f"Records not found: {sorted(missing)[:10]}")

        parts: list[str] = []
        last = 0
        for start, end, replacement in sorted(replacements):
            if start < last:
                raise EetWriteError("Internal error: overlapping document replacements")
            parts.append(doc.text[last:start])
            parts.append(replacement)
            last = end
        parts.append(doc.text[last:])
        new_text = "".join(parts)
        if new_text == doc.text:
            return WriteResult(0, None, None, doc.raw_sha256)
        try:
            encoded_body = new_text.encode(doc.encoding)
        except UnicodeEncodeError as exc:
            bad_char = new_text[exc.start : exc.end]
            line = new_text.count("\n", 0, exc.start) + 1
            col = exc.start - new_text.rfind("\n", 0, exc.start)
            raise EetWriteError(
                f"Cannot encode character {bad_char!r} (U+{ord(bad_char[0]):04X}) in {doc.encoding} "
                f"at line {line}, column {col}; refusing to write."
            ) from exc
        new_bytes = (b"\xef\xbb\xbf" if doc.bom else b"") + encoded_body

        backup_path = None
        if backup_dir is not None:
            bdir = Path(backup_dir)
            bdir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_path = bdir / f"{target.name}.{stamp}.{run_id[:8]}.bak"
            shutil.copy2(target, backup_path)
            if sha256_bytes(backup_path.read_bytes()) != doc.raw_sha256:
                backup_path.unlink(missing_ok=True)
                raise EetWriteError("Backup hash does not match the checked source; refusing to write")

        tmp = target.with_name(f"{target.name}.{run_id[:8]}.tmp")
        journal_path = None
        journal_error = None
        try:
            tmp.write_bytes(new_bytes)
            self._verify(target, tmp, expected_new, doc.expected_blocks)
            after_sha = sha256_bytes(new_bytes)
            if journal_dir is not None:
                jdir = Path(journal_dir)
                journal_path = jdir / f"{run_id}.jsonl"
                with FixJournal(journal_path) as journal:
                    journal.write(
                        {
                            "type": "run",
                            "run_id": run_id,
                            "file_path": str(target.resolve()),
                            "before_sha256": doc.raw_sha256,
                            "backup_path": str(backup_path.resolve()) if backup_path else None,
                            **(metadata or {}),
                        }
                    )
                    for edit in applied:
                        journal.write(
                            {
                                "type": "fix",
                                "record_id": edit.record_id,
                                "record_ordinal": edit.record_ordinal,
                                "rule_id": edit.rule_id,
                                "level": edit.level,
                                "before_fragment": edit.before_fragment,
                                "after_fragment": edit.after_fragment,
                                "before_text_sha256": sha256_text(edit.before_text),
                                "after_text_sha256": sha256_text(edit.after_text),
                            }
                        )
                    journal.write(
                        {
                            "type": "end",
                            "after_sha256": after_sha,
                            "updated": len(expected_new),
                            "result": "write_prepared",
                        }
                    )
            if not target.exists() or sha256_bytes(target.read_bytes()) != doc.raw_sha256:
                raise EetWriteError("File changed during QA run; refusing to overwrite.")
            os.replace(tmp, target)
        except BaseException as exc:
            if tmp.exists():
                tmp.unlink()
            if isinstance(exc, (EetWriteError, KeyboardInterrupt, SystemExit)):
                raise
            raise EetWriteError(f"Safe write failed: {type(exc).__name__}: {exc}") from exc

        if journal_path is not None:
            try:
                append_result(journal_path, "applied", after_sha256=after_sha, updated=len(expected_new))
            except Exception as exc:
                journal_error = f"could not record applied result: {type(exc).__name__}: {exc}"
        return WriteResult(
            updated=len(expected_new),
            backup_path=backup_path,
            journal_path=journal_path,
            file_sha256_after=after_sha,
            applied_edits=applied,
            journal_error=journal_error,
        )

    def _verify(self, original: Path, written: Path, expected_new: dict[int, str], expected_count: int) -> None:
        old_doc = self.parser.open(original)
        new_doc = self.parser.open(written)
        if new_doc.expected_blocks != expected_count:
            raise EetWriteError(f"Record count changed: {expected_count} -> {new_doc.expected_blocks}")
        sentinel = object()
        for ordinal, (old, new) in enumerate(zip_longest(old_doc.iter_records(), new_doc.iter_records(), fillvalue=sentinel)):
            if old is sentinel or new is sentinel:
                raise EetWriteError(f"Record count mismatch at ordinal {ordinal}")
            if old.identity.as_str() != new.identity.as_str():
                raise EetWriteError(f"Record identity changed at ordinal {ordinal}: {old.record_id} -> {new.record_id}")
            for tag, value in old.fields.items():
                if tag == "TRADUIT":
                    continue
                if new.fields.get(tag) != value:
                    raise EetWriteError(f"Field {tag} mutated at {old.record_id}")
            if ordinal in expected_new:
                if _norm_newlines(new.translation) != _norm_newlines(expected_new[ordinal]):
                    raise EetWriteError(f"TRADUIT verification failed at {old.record_id}")
            elif new.translation != old.translation:
                raise EetWriteError(f"Unexpected TRADUIT change at {old.record_id}")
