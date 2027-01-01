from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

import typer

from mod_translation_qa import __version__
from mod_translation_qa.ai.cache import AiReviewCacheRepository, review_cache_key
from mod_translation_qa.ai.factory import configured_provider
from mod_translation_qa.ai.reviewer import AiReviewer
from mod_translation_qa.ai.workflow import collect_ai_candidate
from mod_translation_qa.agent_api import (
    AgentPatchError,
    agent_issue_id,
    apply_agent_patch,
    issue_payload,
    load_run_snapshot,
    save_run_snapshot,
    snapshot_is_stale,
    summary_payload,
)
from mod_translation_qa.autofix.rollback import rollback_run
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.exceptions import QaError
from mod_translation_qa.core.models import QaStatus
from mod_translation_qa.core.path_guard import guard_output_path
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.profiles.loader import list_profiles, load_profile
from mod_translation_qa.reports.console_report import render_console
from mod_translation_qa.reports.html_report import write_html_report
from mod_translation_qa.reports.json_report import render_json, write_json_report
from mod_translation_qa.storage.database import init_db, open_db
from mod_translation_qa.storage.repositories import QaRepository, default_db_path

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Universal mod translation QA engine.")
ai_app = typer.Typer(no_args_is_help=True, help="Optional, explicitly approved AI review.")
profile_app = typer.Typer(help="Game profiles.")
dictionary_app = typer.Typer(help="Profile dictionaries.")
db_app = typer.Typer(help="SQLite history.")
app.add_typer(profile_app, name="profile")
app.add_typer(dictionary_app, name="dictionary")
app.add_typer(db_app, name="db")
app.add_typer(ai_app, name="ai")
agent_app = typer.Typer(no_args_is_help=True, help="Structured interface for AI agents.")
app.add_typer(agent_app, name="agent")


def _fail(exc: Exception) -> None:
    typer.echo(f"ERROR: {exc}", err=True)
    raise typer.Exit(1)


def _configure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError):
            continue


def _config(
    *,
    hunspell_dict: Optional[Path] = None,
    language_tool: bool = True,
    db: Optional[Path] = None,
) -> QaConfig:
    config = QaConfig.from_env()
    if hunspell_dict is not None:
        config.hunspell_dict = hunspell_dict
    if language_tool and os.environ.get("QA_DISABLE_LANGUAGE_TOOL") != "1":
        config.language_tool = True
    elif not language_tool:
        config.language_tool = False
    if db is not None:
        config.db_path = db
    return config


def _selected(value: str) -> Optional[set[str]]:
    items = {x.strip() for x in value.split(",") if x.strip()}
    return items or None


@app.command()
def version() -> None:
    """Print engine version."""
    typer.echo(f"mod-translation-qa {__version__}")


@app.command()
def check(
    file: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=True, help="EET/XML file or project directory"),
    profile: str = typer.Option("morrowind", "--profile", "-p"),
    analyzers: str = typer.Option("", "--analyzers", help="Comma-separated analyzer names"),
    report: str = typer.Option("console", "--report", "-r", help="console|json|html"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    only_translated: bool = typer.Option(True, "--only-translated/--all-records"),
    status: list[str] = typer.Option([], "--status", help="Filter by EET STATUS, repeatable"),
    chunk_pattern: list[str] = typer.Option(
        [],
        "--chunk-pattern",
        help="Glob-шаблон имени XML для группировки, например girls-*.xml",
    ),
    limit: Optional[int] = typer.Option(None, "--limit", min=1),
    save: bool = typer.Option(False, "--save", help="Save the run to SQLite"),
    db: Optional[Path] = typer.Option(None, "--db"),
    bdd: Optional[Path] = typer.Option(None, "--bdd", help="Path to translator bdd.sqlite for lore-term checks"),
    hunspell_dict: Optional[Path] = typer.Option(None, "--hunspell-dict"),
    language_tool: bool = typer.Option(True, "--language-tool/--no-language-tool"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
) -> None:
    """Run QA on an EET/XML file."""
    if report not in {"console", "json", "html"}:
        raise typer.BadParameter("report must be console, json or html")
    effective_output = output if output is not None else (Path("qa_report.html") if report == "html" else None)
    effective_db = db if db is not None else (default_db_path(Path.cwd()) if save else None)
    try:
        guard_output_path(effective_output, [file], label="report --output")
        guard_output_path(effective_db, [file], label="database --db")
    except QaError as exc:
        _fail(exc)
        return
    config = _config(hunspell_dict=hunspell_dict, language_tool=language_tool, db=db)
    config.chunk_patterns = chunk_pattern
    if save and config.db_path is None:
        config.db_path = default_db_path(Path.cwd())
        init_db(config.db_path)
    try:
        engine = QAEngine(profile, config)
        check_fn = engine.check_project if file.is_dir() else engine.check_file
        extra_kwargs: dict = {}
        if bdd is not None and not file.is_dir():
            from mod_translation_qa.context.discovery import ContextDiscovery, _load_reference_pairs
            if not bdd.is_file():
                raise QaError(f"BDD database not found: {bdd}")
            project_context = ContextDiscovery().discover(file)
            project_context.reference_pairs.extend(_load_reference_pairs(bdd, "bdd_database", project_context))
            extra_kwargs["context"] = project_context
        result = check_fn(
            file,
            analyzers=_selected(analyzers),
            only_translated=only_translated,
            statuses=set(status) or None,
            limit=limit,
            progress=not quiet,
            **extra_kwargs,
        )
        if not file.is_dir():
            from mod_translation_qa.services import EditingService
            kept, suppressed = EditingService.filter_suppressed_issues(file, result.issues)
            if suppressed:
                result.issues = kept
                result.summary["total"] = len(kept)
                result.summary["suppressed_by_decisions"] = suppressed
    except (QaError, ValueError) as exc:
        _fail(exc)
        return

    if report == "console":
        text = render_console(result)
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text + "\n", encoding="utf-8")
        else:
            typer.echo(text)
    elif report == "json":
        if output:
            path = write_json_report(result, output)
            typer.echo(f"JSON report: {path}", err=True)
        else:
            typer.echo(render_json(result))
    else:
        if output is None:
            output = Path("qa_report.html")
        path = write_html_report(result, output)
        typer.echo(f"HTML report: {path}", err=True)

    if save:
        db_path = config.db_path or default_db_path(Path.cwd())
        init_db(db_path)
        conn = open_db(db_path)
        try:
            project_name = file.name if file.is_dir() else file.stem
            project_path = file if file.is_dir() else file.parent
            run_id = QaRepository(conn).save_run(
                result,
                project_name=project_name,
                project_path=str(project_path),
            )
        finally:
            conn.close()
        typer.echo(f"Saved run {run_id} to {db_path}", err=True)

    if result.analyzer_errors or result.status == QaStatus.ERROR:
        raise typer.Exit(1)
    if result.status in {QaStatus.FAILED, QaStatus.ISSUES_FOUND}:
        raise typer.Exit(2)


@app.command("check-plugin")
def check_plugin(
    source_plugin: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False),
    translated_plugin: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False),
    game: str = typer.Option(..., "--game", help="morrowind|oblivion|fallout3|vegas|skyrim|fallout4"),
    encoding: str = typer.Option(..., "--encoding", help="utf8|windows1251|windows1252"),
    core: Optional[Path] = typer.Option(None, "--core", help="Path to bethesda-plugin-core executable"),
    expected_package: Optional[Path] = typer.Option(None, "--package", help="BMT package used to authorize the output binary"),
    source_tables_json: Optional[Path] = typer.Option(None, "--source-tables-json"),
    translated_tables_json: Optional[Path] = typer.Option(None, "--translated-tables-json"),
    profile: Optional[str] = typer.Option(None, "--profile", "-p"),
    analyzers: str = typer.Option("", "--analyzers", help="Comma-separated analyzer names"),
    report: str = typer.Option("console", "--report", "-r", help="console|json|html"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    only_translated: bool = typer.Option(False, "--only-translated/--all-records"),
    limit: Optional[int] = typer.Option(None, "--limit", min=1),
    hunspell_dict: Optional[Path] = typer.Option(None, "--hunspell-dict"),
    language_tool: bool = typer.Option(True, "--language-tool/--no-language-tool"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
) -> None:
    """Verify two plugins, normalize their matching fields, and run existing EET QA read-only."""
    if report not in {"console", "json", "html"}:
        raise typer.BadParameter("report must be console, json or html")
    effective_output = output if output is not None else (Path("qa_report.html") if report == "html" else None)
    try:
        guard_output_path(effective_output, [source_plugin, translated_plugin], label="report --output")
        from mod_translation_qa.integrations.plugin_core import check_plugin_pair

        result = check_plugin_pair(
            source_plugin=source_plugin,
            translated_plugin=translated_plugin,
            game=game,
            encoding=encoding,
            core_binary=core,
            expected_package=expected_package,
            source_tables_json=source_tables_json,
            translated_tables_json=translated_tables_json,
            profile=profile,
            analyzers=_selected(analyzers),
            only_translated=only_translated,
            config=_config(hunspell_dict=hunspell_dict, language_tool=language_tool),
            progress=not quiet,
        )
    except (QaError, ValueError) as exc:
        _fail(exc)
        return

    if report == "console":
        rendered = render_console(result)
        if effective_output:
            effective_output.parent.mkdir(parents=True, exist_ok=True)
            effective_output.write_text(rendered + "\n", encoding="utf-8")
        else:
            typer.echo(rendered)
    elif report == "json":
        if effective_output:
            path = write_json_report(result, effective_output)
            typer.echo(f"JSON report: {path}", err=True)
        else:
            typer.echo(render_json(result))
    else:
        assert effective_output is not None
        path = write_html_report(result, effective_output)
        typer.echo(f"HTML report: {path}", err=True)
    if result.analyzer_errors or result.status == QaStatus.ERROR:
        raise typer.Exit(1)
    if result.status in {QaStatus.FAILED, QaStatus.ISSUES_FOUND}:
        raise typer.Exit(2)


@app.command()
def fix(
    file: Path = typer.Argument(..., exists=True, dir_okay=False),
    profile: str = typer.Option("morrowind", "--profile", "-p"),
    mode: str = typer.Option("safe", "--mode", "-m", help="safe|review|ai"),
    safe: bool = typer.Option(False, "--safe", help="Shortcut for --mode safe"),
    interactive: bool = typer.Option(False, "--interactive", "-i"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview only"),
    export_patch: Optional[Path] = typer.Option(
        None, "--export-patch", help="Export translator-compatible fixes outside translator work/out"
    ),
    yes: bool = typer.Option(False, "--yes", "-y"),
    db: Optional[Path] = typer.Option(None, "--db"),
    bdd: Optional[Path] = typer.Option(None, "--bdd", help="Path to translator bdd.sqlite for lore-term checks"),
    hunspell_dict: Optional[Path] = typer.Option(None, "--hunspell-dict"),
    language_tool: bool = typer.Option(True, "--language-tool/--no-language-tool"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
) -> None:
    """Preview or apply fixes. SAFE is the default; REVIEW needs --interactive/--yes."""
    if safe:
        mode = "safe"
    if mode not in {"safe", "review", "ai", "all"}:
        _fail(QaError("unknown AutoFix mode; use safe, review, ai, or all"))
        return
    if interactive and mode == "safe":
        mode = "review"
    if interactive and not sys.stdin.isatty():
        _fail(QaError("interactive mode requires a terminal"))
        return
    if mode != "safe" and not dry_run and not interactive and not yes:
        _fail(QaError("review/ai fixes need --interactive or --yes (or use --dry-run)"))
        return
    try:
        guard_output_path(export_patch, [file], label="--export-patch")
        guard_output_path(db, [file], label="database --db")
    except QaError as exc:
        _fail(exc)
        return
    config = _config(hunspell_dict=hunspell_dict, language_tool=language_tool, db=db)
    try:
        engine = QAEngine(profile, config)
        result = engine.apply_fixes(
            file,
            mode=mode,
            dry_run=dry_run,
            interactive=interactive,
            yes=yes,
            progress=not quiet,
            export_patch_path=export_patch,
        )
    except QaError as exc:
        _fail(exc)
        return
    typer.echo(
        f"status={result.status} applied={result.applied} skipped={result.skipped} conflicts={result.conflicts}"
    )
    for proposal in result.proposals[:20]:
        typer.echo(
            f"  {proposal.record_id} [{proposal.level.value}] {proposal.before_fragment!r} -> {proposal.after_fragment!r}"
        )
    if len(result.proposals) > 20:
        typer.echo(f"  ... and {len(result.proposals) - 20} more")
    for message in result.messages[:10]:
        typer.echo(f"  ! {message}")
    if result.backup_path:
        typer.echo(f"backup: {result.backup_path}")
    if result.journal_path:
        typer.echo(f"journal: {result.journal_path}")
    if result.status == "rolled_back":
        raise typer.Exit(2)


@app.command()
def diff(
    file: Path = typer.Argument(..., exists=True, dir_okay=False),
    profile: str = typer.Option("morrowind", "--profile", "-p"),
    analyzers: str = typer.Option("", "--analyzers"),
    limit: Optional[int] = typer.Option(None, "--limit", min=1),
    hunspell_dict: Optional[Path] = typer.Option(None, "--hunspell-dict"),
    language_tool: bool = typer.Option(True, "--language-tool/--no-language-tool"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
) -> None:
    """Show issues and proposed replacements without writing anything."""
    config = _config(hunspell_dict=hunspell_dict, language_tool=language_tool)
    try:
        result = QAEngine(profile, config).check_file(
            file, analyzers=_selected(analyzers), limit=limit, progress=not quiet
        )
    except QaError as exc:
        _fail(exc)
        return
    typer.echo(render_console(result))


@app.command()
def rollback(
    run_id: str = typer.Argument(...),
    journal_dir: Optional[Path] = typer.Option(None, "--journal-dir"),
    force: bool = typer.Option(False, "--force"),
) -> None:
    """Restore a file from a previous fix run."""
    directory = journal_dir or Path.cwd() / ".qa_journal"
    try:
        result = rollback_run(run_id, directory, force=force)
    except QaError as exc:
        _fail(exc)
        return
    typer.echo(f"{result}")


@profile_app.command("list")
def profile_list() -> None:
    """List bundled game profiles."""
    for meta in list_profiles():
        typer.echo(f"{meta.id:12} {meta.version:8} {meta.name}")


@dictionary_app.command("validate")
def dictionary_validate(
    profile: str = typer.Option("morrowind", "--profile", "-p"),
) -> None:
    """Validate profile YAML, dictionary regexes, and style catalog (QA-E01)."""
    from mod_translation_qa.dictionaries.style_catalog import load_style_catalog

    try:
        loaded = load_profile(profile)
        manager = DictionaryManager(loaded)
        style_catalog = load_style_catalog()
    except (QaError, ValueError) as exc:
        _fail(exc)
        return
    typer.echo(
        f"OK {loaded.meta.id} {loaded.version}: "
        f"{len(loaded.terminology.terms)} terms, {len(loaded.proper_names.names)} names, "
        f"{len(loaded.exceptions.allowed_words)} allowed words, "
        f"{len(manager._exception_regexes)} exception patterns, "
        f"{len(style_catalog.entries)} style catalog entries"
    )


@db_app.command("init")
def db_init(db: Optional[Path] = typer.Option(None, "--db")) -> None:
    """Create the SQLite database and run migrations."""
    path = init_db(db or default_db_path(Path.cwd()))
    typer.echo(f"initialized {path}")


@db_app.command("history")
def db_history(
    limit: int = typer.Option(20, "--limit", min=1),
    db: Optional[Path] = typer.Option(None, "--db"),
) -> None:
    """Show recent QA runs."""
    path = db or default_db_path(Path.cwd())
    if not path.exists():
        _fail(QaError(f"database not found: {path}; run `modqa db init` first"))
        return
    conn = open_db(path)
    try:
        rows = QaRepository(conn).recent_runs(limit)
    finally:
        conn.close()
    for row in rows:
        typer.echo(
            f"{row.started_at[:19]}  {row.status.value:22} score={row.score:6.1f}  "
            f"{Path(row.file_paths[0]).name}  run={row.run_id}"
        )


@db_app.command("show")
def db_show(
    run_id: str = typer.Argument(...),
    limit: int = typer.Option(50, "--limit", min=1),
    db: Optional[Path] = typer.Option(None, "--db"),
) -> None:
    """Show issues of a saved run."""
    path = db or default_db_path(Path.cwd())
    if not path.exists():
        _fail(QaError(f"database not found: {path}; run `modqa db init` first"))
        return
    conn = open_db(path)
    try:
        rows = QaRepository(conn).issues_for_run(run_id)[:limit]
    finally:
        conn.close()
    for row in rows:
        typer.echo(
            f"[{row['severity']}] {row['record_id']} {row['analyzer']}/{row['rule_id']}: {row['message']}"
        )


def _agent_error(message: str, *, status: str = "error", exit_code: int = 1) -> None:
    typer.echo(
        json.dumps(
            {"schema_version": "1.0", "kind": "qa_agent_error", "status": status, "message": message},
            ensure_ascii=False,
        ),
        err=True,
    )
    raise typer.Exit(exit_code)


@agent_app.command("summary")
def agent_summary(
    file: Path = typer.Argument(
        ..., exists=True, file_okay=True, dir_okay=True, help="EET/XML file or project directory"
    ),
    profile: str = typer.Option("morrowind", "--profile", "-p"),
    analyzers: str = typer.Option("", "--analyzers", help="Comma-separated analyzer names"),
    limit: int = typer.Option(50, "--limit", min=1, max=500),
    offset: int = typer.Option(0, "--offset", min=0, help="Issue page offset (Q07)"),
    run_id: Optional[str] = typer.Option(None, "--run-id", help="Read a previously saved run without re-running analyzers (Q06)"),
    cache_dir: Optional[Path] = typer.Option(None, "--cache-dir", help="Directory for saved agent run snapshots"),
    language_tool: bool = typer.Option(True, "--language-tool/--no-language-tool"),
    quiet: bool = typer.Option(True, "--quiet/--progress"),
) -> None:
    """Return a compact JSON summary with stable IDs for selected issues."""
    try:
        if run_id:
            result = load_run_snapshot(run_id, cache_dir=cache_dir)
        else:
            result = QAEngine(
                profile,
                _config(language_tool=language_tool),
            ).check_project(
                file,
                analyzers=_selected(analyzers),
                progress=not quiet,
            )
            save_run_snapshot(result, cache_dir=cache_dir)
    except (QaError, AgentPatchError, ValueError) as exc:
        _agent_error(str(exc))
        return
    payload = summary_payload(result, limit=limit, offset=offset)
    if run_id and file.is_file() and snapshot_is_stale(result, file):
        payload["historical"] = True
        payload["stale_warning"] = "Target XML changed since this saved run; re-run `agent summary` without --run-id before patching."
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@agent_app.command("issue")
def agent_issue(
    file: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False, help="EET/XML file"),
    issue_id: str = typer.Option(..., "--issue-id", "--id", help="Stable ID from `agent summary`"),
    with_context: bool = typer.Option(False, "--with-context", help="Include record and neighbor context"),
    profile: str = typer.Option("morrowind", "--profile", "-p"),
    analyzers: str = typer.Option("", "--analyzers", help="Comma-separated analyzer names"),
    run_id: Optional[str] = typer.Option(None, "--run-id", help="Read issue from a saved run without re-running analyzers (Q06)"),
    cache_dir: Optional[Path] = typer.Option(None, "--cache-dir", help="Directory for saved agent run snapshots"),
    max_context_chars: int = typer.Option(8_000, "--max-context-chars", min=128, max=100_000),
    language_tool: bool = typer.Option(True, "--language-tool/--no-language-tool"),
) -> None:
    """Return one issue and, on request, bounded record context and a patch template."""
    try:
        engine = QAEngine(profile, _config(language_tool=language_tool))
        if run_id:
            result = load_run_snapshot(run_id, cache_dir=cache_dir)
        else:
            result = engine.check_file(file, analyzers=_selected(analyzers), progress=False)
    except (QaError, AgentPatchError, ValueError) as exc:
        _agent_error(str(exc))
        return
    issue = next(
        (item for item in result.issues if agent_issue_id(item, result.file_sha256) == issue_id),
        None,
    )
    if issue is None:
        _agent_error("issue ID is stale or does not belong to this XML; run `agent summary` again", status="not_found", exit_code=2)
        return
    is_stale = bool(run_id and snapshot_is_stale(result, file))
    context = None
    if with_context:
        if is_stale:
            # QA04: Never fetch live record text from a changed/different XML for a historical run snapshot!
            context = None
        else:
            try:
                context = engine.get_record_context(
                    file,
                    issue.record_id,
                    record_ordinal=issue.record_ordinal,
                )
            except (QaError, KeyError, ValueError) as exc:
                _agent_error(str(exc))
                return
    out = issue_payload(
        issue,
        file_sha256=result.file_sha256,
        file_path=file,
        record_context=context,
        max_context_chars=max_context_chars,
    )
    if is_stale:
        out["historical"] = True
        out["patch_template"] = None
        out["stale_warning"] = "Target XML changed since this saved run; live context and patch template are disabled."
    typer.echo(json.dumps(out, ensure_ascii=False, indent=2))


@agent_app.command("compare")
def agent_compare(
    old_run: str = typer.Option(..., "--old-run", help="Previous saved run_id"),
    new_run: str = typer.Option(..., "--new-run", help="Current saved run_id"),
    cache_dir: Optional[Path] = typer.Option(None, "--cache-dir", help="Directory for saved agent run snapshots"),
    output_json: bool = typer.Option(True, "--json/--no-json", help="Emit JSON report"),
) -> None:
    """Compare two saved QA run snapshots without re-running analyzers or LLM (QA17)."""
    from mod_translation_qa.core.run_diff import compare_run_results

    try:
        prev = load_run_snapshot(old_run, cache_dir=cache_dir)
        curr = load_run_snapshot(new_run, cache_dir=cache_dir)
    except (QaError, AgentPatchError, ValueError) as exc:
        _agent_error(f"Cannot load run snapshot: {exc}", status="not_found", exit_code=2)
        return
    report = compare_run_results(prev, curr)
    if output_json:
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        c = report["counts"]
        typer.echo(
            f"Compare {prev.run_id} -> {curr.run_id}: "
            f"new={c['new']} remaining={c['remaining']} resolved={c['resolved']} unverified={c['unverified']}"
        )


@agent_app.command("apply-patch")
def agent_apply_patch(
    file: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False, help="EET/XML file"),
    patch: Path = typer.Option(..., "--patch", exists=True, file_okay=True, dir_okay=False),
    profile: str = typer.Option("morrowind", "--profile", "-p"),
    recheck: bool = typer.Option(False, "--recheck", help="Required: validate before writing and recheck after"),
) -> None:
    """Validate an agent patch, apply it with backup, and recheck changed records."""
    if not recheck:
        _agent_error("--recheck is required for agent patches", status="rejected", exit_code=2)
        return
    try:
        result = apply_agent_patch(QAEngine(profile, _config(language_tool=False)), file, patch)
    except (AgentPatchError, QaError, OSError, ValueError) as exc:
        _agent_error(str(exc), status="rejected", exit_code=2)
        return
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("status") != "applied":
        raise typer.Exit(2)


@ai_app.command("review")
def ai_review(
    file: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False, help="One EET/XML file"),
    record_id: str = typer.Option(..., "--record-id"),
    ordinal: Optional[int] = typer.Option(None, "--ordinal", min=0),
    issue_id: list[str] = typer.Option([], "--issue-id", help="Explicit issue ID(s) to send to AI (QA05)"),
    analyzer: list[str] = typer.Option([], "--analyzer", help="Filter issues by analyzer (QA05)"),
    rule_id: list[str] = typer.Option([], "--rule-id", help="Filter issues by rule_id (QA05)"),
    context_window: int = typer.Option(4096, "--context-window", min=512, help="Local token budget window (QA06)"),
    profile: str = typer.Option("morrowind", "--profile", "-p"),
    db: Optional[Path] = typer.Option(None, "--db", help="SQLite database used for the answer cache"),
) -> None:
    """Review one locally flagged record after showing the exact request and asking for consent."""
    from mod_translation_qa.ai.budget import plan_token_window, select_issues_for_ai

    config = _config(language_tool=False, db=db)
    try:
        provider, local_endpoint = configured_provider(config)
        candidate = collect_ai_candidate(
            file,
            profile,
            record_id,
            record_ordinal=ordinal,
            max_file_bytes=config.max_file_bytes,
            max_field_chars=config.max_field_chars,
        )
        # QA05: Explicit selection by issue_id / analyzer / rule_id; empty selection sends ZERO requests.
        selected_issues = select_issues_for_ai(
            candidate.issues,
            issue_ids=set(issue_id) if issue_id else None,
            analyzers=set(analyzer) if analyzer else None,
            rule_ids=set(rule_id) if rule_id else None,
        )
        if not selected_issues:
            typer.echo(json.dumps({"status": "skipped", "reason": "no_issues_selected", "requests_sent": 0}, ensure_ascii=False))
            return

        reviewer = AiReviewer(provider)
        system_prompt, user_prompt = reviewer.request(
            candidate.record,
            selected_issues,
            load_profile(profile),
            candidate.project_context,
            max_record_chars=config.ai_max_record_chars,
            max_prompt_chars=config.ai_max_prompt_chars,
        )
        # QA06: Enforce token budget before asking consent or sending request.
        # QA13: Count the prepared system_prompt and user_prompt ONCE (no double-counting original/translation).
        plan = plan_token_window(
            instructions=system_prompt,
            schema_text="",
            original="",
            translation="",
            evidence_items=[user_prompt],
            window_tokens=context_window,
        )
        if not plan.fits:
            typer.echo(
                json.dumps(
                    {
                        "status": "unchecked_fragment",
                        "reason": plan.reason,
                        "used_tokens": plan.used_tokens,
                        "window_tokens": plan.window_tokens,
                        "requests_sent": 0,
                    },
                    ensure_ascii=False,
                )
            )
            raise typer.Exit(2)
    except typer.Exit:
        raise
    except Exception as exc:
        _agent_error(str(exc), status="unavailable", exit_code=2)
        return

    database_path = config.db_path or default_db_path(candidate.file_path.parent)
    try:
        init_db(database_path)
        connection = open_db(database_path)
    except Exception as exc:
        _agent_error(f"cannot open AI answer cache: {type(exc).__name__}: {exc}", status="error")
        return
    cache_key = review_cache_key(
        system_prompt,
        user_prompt,
        provider="openai-compatible",
        model=config.ai_model,
        base_url=config.ai_base_url,
        selected_issue_ids=[
            f"{i.record_uid or i.record_id}:{i.analyzer}:{i.rule_id}:{i.original_fragment}"
            for i in selected_issues
        ],
        params={"context_window": context_window},
    )
    try:
        cache = AiReviewCacheRepository(connection, limit=config.ai_cache_limit)
        cached = cache.get(cache_key)
        candidate_summary = [
            {"id": issue.issue_id, "analyzer": issue.analyzer, "rule_id": issue.rule_id, "severity": issue.severity.value}
            for issue in selected_issues
        ]
        evidence = [
            {"source": issue.source, "references": issue.evidence}
            for issue in selected_issues
        ]
        context_files = [
            {"name": item.file_name, "kind": item.kind, "sha256": item.sha256}
            for item in candidate.project_context.files[:20]
        ]
        if cached is not None:
            typer.echo(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "kind": "qa_ai_review",
                        "status": "cached",
                        "provider": "openai-compatible",
                        "model": config.ai_model,
                        "record_id": candidate.record.record_id,
                        "candidate_findings": candidate_summary,
                        "evidence": evidence,
                        "context_files": context_files,
                        "review": cached.model_dump(mode="json"),
                        "applied": False,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return

        recipient = "локальный endpoint" if local_endpoint else "внешний endpoint"
        typer.echo(f"Получатель: {recipient} {config.ai_base_url}", err=True)
        typer.echo(
            "В теле запроса нет полного XML-файла, пути к нему или соседних записей.",
            err=True,
        )
        if local_endpoint:
            typer.echo("Заголовок авторизации к локальному endpoint не добавляется.", err=True)
        else:
            typer.echo(
                f"Ключ из {config.ai_api_key_env} будет передан отдельно в заголовке Authorization.",
                err=True,
            )
        typer.echo("Точное системное сообщение:", err=True)
        typer.echo(system_prompt, err=True)
        typer.echo("Точное содержимое запроса:", err=True)
        typer.echo(user_prompt, err=True)
        try:
            approved = typer.confirm("Отправить этот запрос и получить рекомендацию?", default=False)
        except (typer.Abort, EOFError):
            approved = False
        typer.echo("", err=True)
        if not approved:
            typer.echo(
                json.dumps(
                    {"schema_version": "1.0", "kind": "qa_ai_review", "status": "cancelled", "sent": False},
                    ensure_ascii=False,
                )
            )
            return
        # QA12: Send the EXACT previewed and budget-checked request without rebuilding it.
        review = reviewer.review_prepared(
            candidate.record,
            system_prompt,
            user_prompt,
        )
        cache_warning = None
        try:
            cache.save(cache_key, review, provider="openai-compatible", model=config.ai_model)
        except Exception as exc:
            cache_warning = f"{type(exc).__name__}: AI answer was not cached"
    except Exception as exc:
        _agent_error(f"AI review failed: {type(exc).__name__}: {exc}", status="error", exit_code=2)
        return
    finally:
        connection.close()

    typer.echo(
        json.dumps(
            {
                "schema_version": "1.0",
                "kind": "qa_ai_review",
                "status": "reviewed",
                "provider": "openai-compatible",
                "model": config.ai_model,
                "record_id": candidate.record.record_id,
                "candidate_findings": candidate_summary,
                "evidence": evidence,
                "context_files": context_files,
                "review": review.model_dump(mode="json"),
                "applied": False,
                "cache_warning": cache_warning,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


@app.command("worker")
def worker_command(
    stdio: bool = typer.Option(True, "--stdio", help="Serve JSON Lines protocol over stdin/stdout without network ports"),
) -> None:
    """Run persistent JSON Lines worker for ModQA Desktop (Rust + Tauri 2)."""
    if not stdio:
        raise typer.BadParameter("Only --stdio mode is supported")
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                continue
    from mod_translation_qa.worker import WorkerServer

    server = WorkerServer()
    raise typer.Exit(code=server.serve_forever())


@app.command("bdd-import")
def bdd_import_command(
    source: Path = typer.Argument(..., help="Source file (.xml, .tsv, or .csv) with translation pairs"),
    output: Path = typer.Argument(..., help="Target bdd.sqlite path to create or append to"),
) -> None:
    """Convert EET XML, TSV, or CSV pairs into a ModQA-compatible bdd.sqlite database."""
    from mod_translation_qa.services.bdd_import import import_to_bdd

    try:
        count = import_to_bdd(source, output)
    except (FileNotFoundError, ValueError) as exc:
        typer.echo(f"Ошибка: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Импортировано пар в {output}: {count}")


@app.command("doctor")
def doctor_command(
    profile: str | None = typer.Option(None, "--profile", "-p", help="Game profile id to inspect"),
    db_path: Path | None = typer.Option(None, "--db", help="Optional QA SQLite database path"),
) -> None:
    """Inspect analyzers, dictionaries, Java/LanguageTool, profiles, and offline readiness."""
    from mod_translation_qa.core.doctor import run_doctor

    report = run_doctor(profile_id=profile, db_path=db_path)
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
    if not report.get("ready"):
        raise typer.Exit(code=1)


def main() -> None:
    _configure_utf8_console()
    app()


if __name__ == "__main__":
    main()
