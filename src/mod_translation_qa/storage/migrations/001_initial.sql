PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_key TEXT NOT NULL UNIQUE,
    game TEXT,
    version TEXT,
    path TEXT,
    sha256 TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS terminology (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_key TEXT NOT NULL,
    source TEXT NOT NULL,
    target TEXT NOT NULL,
    variants_json TEXT NOT NULL DEFAULT '[]',
    origin TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(profile_key, source)
);

CREATE TABLE IF NOT EXISTS proper_names (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_key TEXT NOT NULL,
    canonical TEXT NOT NULL,
    forms_json TEXT NOT NULL DEFAULT '{}',
    gender TEXT,
    animacy TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(profile_key, canonical)
);

CREATE TABLE IF NOT EXISTS morphology_forms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lemma TEXT NOT NULL,
    form TEXT NOT NULL,
    grammemes TEXT,
    source TEXT,
    UNIQUE(lemma, form, grammemes)
);

CREATE TABLE IF NOT EXISTS exceptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_key TEXT NOT NULL,
    scope TEXT NOT NULL,
    pattern TEXT NOT NULL,
    note TEXT,
    UNIQUE(profile_key, scope, pattern)
);

CREATE TABLE IF NOT EXISTS qa_runs (
    id TEXT PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    file_path TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 0,
    options_json TEXT NOT NULL DEFAULT '{}',
    summary_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_qa_runs_file ON qa_runs(file_path, started_at);

CREATE TABLE IF NOT EXISTS qa_issues (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES qa_runs(id) ON DELETE CASCADE,
    record_id TEXT NOT NULL,
    record_ordinal INTEGER,
    analyzer TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL,
    category TEXT NOT NULL,
    message TEXT NOT NULL,
    original_fragment TEXT,
    suggestion TEXT,
    confidence REAL,
    autofix_level TEXT,
    source TEXT,
    resolved INTEGER NOT NULL DEFAULT 0,
    context_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_qa_issues_run ON qa_issues(run_id);
CREATE INDEX IF NOT EXISTS idx_qa_issues_record ON qa_issues(record_id);

CREATE TABLE IF NOT EXISTS fix_suggestions (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES qa_runs(id) ON DELETE CASCADE,
    issue_id TEXT REFERENCES qa_issues(id) ON DELETE SET NULL,
    record_id TEXT NOT NULL,
    before_text TEXT,
    after_text TEXT,
    level TEXT,
    status TEXT NOT NULL DEFAULT 'proposed',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fix_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    record_id TEXT NOT NULL,
    rule_id TEXT,
    before_fragment TEXT,
    after_fragment TEXT,
    applied_at TEXT NOT NULL,
    backup_path TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id TEXT,
    decision TEXT NOT NULL,
    note TEXT,
    decided_at TEXT NOT NULL
);
