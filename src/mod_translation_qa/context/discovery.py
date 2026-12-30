from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from mod_translation_qa.context.markdown import (
    glossary_from_json,
    parse_glossary_markdown,
    parse_manifest,
    parse_plot_summary,
)
from mod_translation_qa.context.models import (
    PRIORITY_ORDER,
    ContextFile,
    ProjectContext,
    ReferencePair,
    SourceConflict,
)
from mod_translation_qa.parsers.text_normalizer import norm_text

_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]{4,}")
_MAX_CONTEXT_BYTES = 20 * 1024 * 1024


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest_binding(manifest: Path, target: Path) -> tuple[str, str | None]:
    data = parse_manifest(manifest)
    target_path = target.resolve()
    expected_hash = next(
        (
            str(data[key]).strip().casefold().removeprefix("sha256:")
            for key in (
                "xml_sha256",
                "mod_xml_sha256",
                "input_sha256",
                "input_xml_sha256",
                "source_sha256",
                "source_xml_sha256",
            )
            if data.get(key)
        ),
        "",
    )
    hash_matches = bool(
        expected_hash
        and target_path.is_file()
        and _sha256(target_path).casefold() == expected_hash
    )
    raw_path = data.get("mod_xml") or data.get("xml_path") or data.get("input_xml") or ""
    if raw_path:
        declared_path = Path(str(raw_path))
        if not declared_path.is_absolute():
            declared_path = manifest.parent / declared_path
        try:
            resolved_declared = declared_path.resolve()
        except OSError:
            resolved_declared = declared_path
        if resolved_declared == target_path:
            if expected_hash and not hash_matches:
                return "manifest:path", f"Manifest {manifest.name} path matches, but its XML SHA-256 does not"
            return "manifest:path", None
        if hash_matches:
            return "manifest:sha256", None
        if declared_path.stem.casefold() == target_path.stem.casefold():
            warning = None
            if expected_hash:
                warning = f"Manifest {manifest.name} has the same XML filename but a different SHA-256"
            return "manifest:filename", warning
        return "mismatch", f"Manifest {manifest.name} belongs to {declared_path.name}, not {target_path.name}"
    if expected_hash:
        if hash_matches:
            return "manifest:sha256", None
        return "mismatch", f"Manifest {manifest.name} XML SHA-256 does not match {target_path.name}"
    return "manifest:unverified", f"Manifest {manifest.name} has no XML path or SHA-256 binding"


def _record_ids(path: Path) -> set[str]:
    from mod_translation_qa.parsers.eet_parser import EetParser

    return {record.record_id for record in EetParser().open(path).iter_records()}


def _backup_binding(backup: Path, target: Path) -> tuple[str, str | None]:
    if target.is_file() and _sha256(backup) == _sha256(target):
        return "backup:sha256", None
    try:
        backup_ids = _record_ids(backup)
        target_ids = _record_ids(target)
    except Exception as exc:
        return "backup:unverified", f"Could not compare {backup.name} with {target.name}: {exc}"
    if not backup_ids or not target_ids:
        return "backup:unverified", f"Could not verify {backup.name}: XML record identities are empty"
    common = len(backup_ids & target_ids)
    overlap = common / max(len(backup_ids), len(target_ids))
    if backup_ids == target_ids or (common >= 3 and overlap >= 0.9):
        return "backup:record-identities", None
    return (
        "backup:mismatch",
        f"{backup.name} record identities do not match {target.name} ({common} shared of {max(len(backup_ids), len(target_ids))})",
    )


def _stem_tokens(name: str) -> set[str]:
    return {t.casefold() for t in _TOKEN_RE.findall(name.replace("_", " "))}


def _matches_mod(text: str, target_stem: str) -> bool:
    """Reject markdown clearly belonging to another mod."""
    first = next((line.strip() for line in text.splitlines() if line.strip().startswith("#")), "")
    if not first or " - " not in first:
        return True
    prefix = first.lstrip("# ").split(" - ", 1)[0]
    mod_tokens = _stem_tokens(prefix)
    if not mod_tokens:
        return True
    target_tokens = _stem_tokens(target_stem)
    return bool(mod_tokens & target_tokens)


def _classify(path: Path) -> str:
    name = path.name.casefold()
    if name == "bdd.sqlite":
        return "bdd_database"
    if name == "tm.sqlite":
        return "tm_database"
    if name == "glossary.json":
        return "project_glossary_json"
    if "canon_glossary" in name:
        return "canon_glossary"
    if "plot_summary" in name or "plot summary" in name:
        return "plot_summary"
    if name == "glossary.md":
        return "master_glossary"
    if "glossary" in name and name.endswith(".md"):
        return "micro_glossary"
    if name == "manifest.json":
        return "translator_manifest"
    if name == "orig_backup.xml":
        return "original_backup"
    if name == "dups.json":
        return "translator_duplicates"
    if name == "status_issues.json":
        return "translator_status_issues"
    if name.endswith("_1c_refs.json"):
        return "one_c_references"
    if name == "audit_report.json":
        return "translator_audit_report"
    if path.parent.name.casefold() == "out" and path.suffix.casefold() == ".json":
        return "translator_output"
    if "rules" in name and name.endswith(".md"):
        return "style_rules"
    if path.suffix.casefold() == ".md":
        return "notes"
    return "other"


class ContextDiscovery:
    def __init__(self, *, max_bytes: int = _MAX_CONTEXT_BYTES) -> None:
        self.max_bytes = max_bytes

    def discover(self, xml_path: str | Path, context_dirs: list[str | Path] | str | Path | None = None) -> ProjectContext:
        target = Path(xml_path).resolve()
        stem = target.stem
        ctx = ProjectContext()
        explicit_mode = bool(context_dirs)
        roots: list[Path] = []
        if context_dirs:
            items = context_dirs if isinstance(context_dirs, (list, tuple)) else [context_dirs]
            for item in items:
                try:
                    roots.append(Path(item).resolve())
                except OSError as exc:
                    ctx.warnings.append(f"Cannot resolve explicit context dir {item}: {exc}")
        else:
            # QA09: Scan target directory first; only add parent directory if it has a verified manifest binding.
            # Preserve read-only translator databases in parent/data/ (bdd.sqlite, tm.sqlite) without leaking parent glossaries.
            roots.append(target.parent)
            parent = target.parent.parent
            try:
                parent_manifest = parent / "manifest.json"
                if parent != target.parent and parent_manifest.is_file():
                    binding, _ = _manifest_binding(parent_manifest, target)
                    if binding in {"manifest:path", "manifest:sha256"}:
                        roots.append(parent)
                elif parent != target.parent:
                    parent_data = parent / "data"
                    is_translator_root = (
                        target.parent.name.casefold() == "work"
                        and parent_data.is_dir()
                        and ((parent_data / "bdd.sqlite").is_file() or (parent_data / "tm.sqlite").is_file())
                    )
                    if is_translator_root:
                        roots.append(parent)
            except OSError as exc:
                ctx.warnings.append(f"Cannot inspect parent context dir {parent}: {exc}")

        seen: set[Path] = set()
        for root in roots:
            try:
                if not root.is_dir():
                    continue
            except OSError as exc:
                ctx.warnings.append(f"Cannot access context dir {root}: {exc}")
                continue
            try:
                manifest = root / "manifest.json"
                if manifest.is_file():
                    binding, warning = _manifest_binding(manifest, target)
                    if binding == "mismatch":
                        ctx.warnings.append(f"Skipped context dir {root.name}: {warning}")
                        continue
            except OSError as exc:
                ctx.warnings.append(f"Cannot inspect manifest in {root}: {exc}")
            self._scan_dir(root, target, stem, ctx, seen, explicit=explicit_mode)
            try:
                data_dir = root / "data"
                if data_dir.is_dir():
                    self._scan_dir(data_dir, target, stem, ctx, seen, explicit=explicit_mode)
            except OSError as exc:
                ctx.warnings.append(f"Cannot access context subdir {root / 'data'}: {exc}")
            for sub_name in ("chunks", "out"):
                subdir = root / sub_name
                try:
                    if subdir.is_dir():
                        self._scan_dir(subdir, target, stem, ctx, seen, explicit=explicit_mode)
                except OSError as exc:
                    ctx.warnings.append(f"Cannot access context subdir {subdir}: {exc}")
            if not explicit_mode:
                try:
                    siblings = list(root.iterdir())
                except OSError as exc:
                    ctx.warnings.append(f"Cannot list context dir {root}: {exc}")
                    siblings = []
                for sibling in siblings:
                    try:
                        if sibling.is_dir() and _stem_tokens(sibling.name) & _stem_tokens(stem):
                            self._scan_dir(sibling, target, stem, ctx, seen, explicit=False)
                    except OSError as exc:
                        ctx.warnings.append(f"Skipped inaccessible sibling {sibling.name}: {exc}")
        self._resolve(ctx)
        return ctx

    def _scan_dir(
        self,
        directory: Path,
        target: Path,
        stem: str,
        ctx: ProjectContext,
        seen: set[Path],
        *,
        explicit: bool,
    ) -> None:
        try:
            children = sorted(directory.iterdir())
        except OSError as exc:
            ctx.warnings.append(f"Cannot list context directory {directory}: {exc}")
            return
        for path in children:
            # QA08: Isolate per-candidate OSError (e.g., WinError 1920 on Windows socket_* reparse points).
            try:
                if path in seen or not path.is_file():
                    continue
                resolved = path.resolve()
            except OSError as exc:
                ctx.warnings.append(f"Skipped inaccessible context entry {path}: {exc}")
                continue
            seen.add(resolved)
            if resolved == target:
                continue
            kind = _classify(path)
            if kind == "other":
                continue
            if kind in {"bdd_database", "tm_database"}:
                try:
                    stat = path.stat()
                    digest = _sha256(path)
                except OSError as exc:
                    ctx.warnings.append(f"Cannot inspect context database {path}: {exc}")
                    continue
                ctx.files.append(
                    ContextFile(
                        path=str(resolved),
                        kind=kind,
                        file_name=path.name,
                        size_bytes=stat.st_size,
                        modified_at=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                        sha256=digest,
                        mod_binding=stem,
                    )
                )
                ctx.reference_pairs.extend(_load_reference_pairs(path, kind, ctx))
                continue
            if kind == "notes" and not explicit and "readme" in path.name.casefold():
                continue
            try:
                data = path.read_bytes()
                if len(data) > self.max_bytes:
                    ctx.warnings.append(f"Context file too large, skipped: {path}")
                    continue
                raw = data.decode("utf-8-sig", errors="replace")
            except OSError as exc:
                ctx.warnings.append(f"Cannot read context file {path}: {exc}")
                continue
            if kind.startswith("glossary") or kind in {"plot_summary", "notes", "style_rules"}:
                if not _matches_mod(raw, stem):
                    ctx.warnings.append(f"Skipped {path.name}: belongs to another mod")
                    continue
            mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            ctx.files.append(
                ContextFile(
                    path=str(resolved),
                    kind=kind,
                    file_name=path.name,
                    size_bytes=len(data),
                    modified_at=mtime,
                    sha256=hashlib.sha256(data).hexdigest(),
                    mod_binding=stem,
                )
            )
            origin = path.name
            if kind == "translator_manifest":
                binding, warning = _manifest_binding(path, target)
                ctx.files[-1].mod_binding = binding
                if warning:
                    ctx.warnings.append(warning)
            elif kind == "original_backup":
                binding, warning = _backup_binding(path, target)
                ctx.files[-1].mod_binding = binding
                if warning:
                    ctx.warnings.append(warning)
            if kind == "canon_glossary":
                ctx.glossary.extend(parse_glossary_markdown(path, origin=origin, priority="canon"))
            elif kind == "master_glossary":
                ctx.glossary.extend(parse_glossary_markdown(path, origin=origin, priority="project"))
            elif kind == "project_glossary_json":
                ctx.glossary.extend(glossary_from_json(path, origin=origin, priority="project"))
            elif kind == "micro_glossary":
                ctx.glossary.extend(parse_glossary_markdown(path, origin=origin, priority="micro"))
            elif kind == "plot_summary":
                terms, facts, style = parse_plot_summary(path, origin=origin)
                ctx.glossary.extend(terms)
                ctx.plot_facts.extend(facts)
                ctx.style_notes.extend(style)
            elif kind == "style_rules":
                ctx.style_notes.extend(
                    line.strip("-* \t")
                    for line in raw.splitlines()
                    if line.strip().startswith(("-", "*")) and len(line.strip()) > 8
                )

    def _resolve(self, ctx: ProjectContext) -> None:
        """Deduplicate glossary by priority; record contradictions explicitly."""
        by_key: dict[tuple[str, tuple[str, ...], tuple[str, ...]], tuple[int, GlossaryEntry]] = {}
        resolved: list[GlossaryEntry] = []
        for entry in sorted(ctx.glossary, key=lambda e: (PRIORITY_ORDER.get(e.priority, 9), e.origin)):
            key = (
                " ".join(entry.source.casefold().split()),
                tuple(sorted(group.casefold() for group in entry.groups)),
                tuple(sorted(champ.casefold() for champ in entry.champs)),
            )
            existing = by_key.get(key)
            if existing is None:
                by_key[key] = (PRIORITY_ORDER.get(entry.priority, 9), entry)
                resolved.append(entry)
                continue
            rank, winner = existing
            if rank == PRIORITY_ORDER.get(entry.priority, 9) and winner.canonical.casefold() != entry.canonical.casefold():
                ctx.conflicts.append(
                    SourceConflict(
                        source=entry.source,
                        value_a=winner.canonical,
                        origin_a=winner.origin,
                        value_b=entry.canonical,
                        origin_b=entry.origin,
                        message=f"Контекстные источники расходятся для «{entry.source}»",
                        priority_a=winner.priority,
                        priority_b=entry.priority,
                    )
                )
        ctx.glossary = resolved


def resolve_bdd_sqlite(path: Path) -> Path:
    """Ensure a BDD `.xml.gz` archive is unpacked into a cached sibling `bdd.sqlite`."""
    import gzip
    import os
    import xml.etree.ElementTree as ET

    if not path.name.casefold().endswith(".xml.gz"):
        return path
    target = path.with_name("bdd.sqlite")
    if target.is_file() and target.stat().st_size > 0 and target.stat().st_mtime >= path.stat().st_mtime:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"bdd.sqlite.{os.getpid()}.tmp")
    try:
        conn = sqlite3.connect(str(tmp))
        try:
            conn.execute(
                """
                CREATE TABLE bdd (
                    grup TEXT,
                    champ TEXT,
                    edid TEXT,
                    orig TEXT,
                    orig_norm TEXT,
                    orig_lower TEXT,
                    trad TEXT
                )
                """
            )
            batch: list[tuple[str, str, str, str, str, str, str]] = []
            with gzip.open(path, "rb") as fh:
                for _event, elem in ET.iterparse(fh, events=("end",)):
                    if elem.tag != "BDD":
                        continue
                    grup = (elem.findtext("GRUP") or "").strip()
                    champ = (elem.findtext("CHAMP") or "").strip()
                    edid = (elem.findtext("EDID") or "").strip()
                    orig = elem.findtext("ORIGINAL") or ""
                    trad = elem.findtext("TRADUIT") or ""
                    if orig and trad:
                        onorm = norm_text(orig)
                        batch.append((grup, champ, edid, orig, onorm, onorm.casefold(), trad))
                        if len(batch) >= 5000:
                            conn.executemany("INSERT INTO bdd VALUES (?, ?, ?, ?, ?, ?, ?)", batch)
                            batch.clear()
                    elem.clear()
            if batch:
                conn.executemany("INSERT INTO bdd VALUES (?, ?, ?, ?, ?, ?, ?)", batch)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bdd_orig_lower ON bdd(orig_lower)")
            conn.commit()
        finally:
            conn.close()
        os.replace(tmp, target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return target


def _load_reference_pairs(path: Path, kind: str, ctx: ProjectContext) -> list[ReferencePair]:
    if kind == "bdd_database" and path.name.casefold().endswith(".xml.gz"):
        try:
            path = resolve_bdd_sqlite(path)
        except Exception as exc:
            ctx.warnings.append(f"Не удалось распаковать {path.name}: {exc}")
            return []
    table = "bdd" if kind == "bdd_database" else "tm"
    source_kind = "bdd" if kind == "bdd_database" else "tm"
    if path.stat().st_size == 0:
        ctx.warnings.append(f"Пустая база {path.name}: пропущена")
        return []
    uri = "file:" + quote(path.resolve().as_posix(), safe="/:") + "?mode=ro"
    connection = None
    grouped: dict[tuple[str, str, str], tuple[str, dict[str, tuple[str, int]]]] = {}
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=1.0)
        connection.execute("PRAGMA query_only = ON")
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if table not in tables:
            ctx.warnings.append(f"В {path.name} нет таблицы {table}; база пропущена")
            return []
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        required = {"grup", "champ", "orig_norm", "trad"}
        if not required.issubset(columns):
            missing = ", ".join(sorted(required - columns))
            ctx.warnings.append(f"В {path.name} отсутствуют поля {missing}; база пропущена")
            return []
        if table == "bdd" and "orig" in columns:
            query = "SELECT grup, champ, orig_norm, orig, trad FROM bdd"
        else:
            query = f"SELECT grup, champ, orig_norm, orig_norm, trad FROM {table}"
        for grup, champ, orig_norm, original, translation in connection.execute(query):
            source = norm_text(orig_norm or original or "")
            target = norm_text(translation or "")
            if not source or not target:
                continue
            key = (str(grup or ""), str(champ or ""), source.casefold())
            stored_source, values = grouped.setdefault(key, (source, {}))
            translation_key = target.casefold()
            previous = values.get(translation_key)
            values[translation_key] = (target, (previous[1] + 1) if previous else 1)
    except sqlite3.Error as exc:
        ctx.warnings.append(f"Не удалось прочитать {path.name} только для чтения: {exc}")
        return []
    finally:
        if connection is not None:
            connection.close()
    result: list[ReferencePair] = []
    priority = "bdd" if source_kind == "bdd" else "tm"
    for (grup, champ, _source_key), (source, translations) in grouped.items():
        confirmed = len(translations) == 1
        for translation, count in translations.values():
            result.append(
                ReferencePair(
                    group=grup,
                    champ=champ,
                    original=source,
                    translation=translation,
                    source_kind=source_kind,
                    origin=path.name,
                    priority=priority,
                    count=count,
                    confirmed=confirmed,
                )
            )
    return result
