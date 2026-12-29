CREATE TABLE IF NOT EXISTS desktop_projects (
    project_id TEXT PRIMARY KEY,
    xml_path TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    last_sha256 TEXT NOT NULL DEFAULT '',
    analyzers_json TEXT NOT NULL DEFAULT '[]',
    context_sources_json TEXT NOT NULL DEFAULT '[]',
    settings_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS edit_operations (
    op_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    batch_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL CHECK (kind IN ('single', 'bulk', 'undo', 'redo')),
    author TEXT NOT NULL DEFAULT 'user',
    edits_json TEXT NOT NULL,
    before_file_sha256 TEXT NOT NULL,
    after_file_sha256 TEXT NOT NULL DEFAULT '',
    backup_path TEXT NOT NULL DEFAULT '',
    journal_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('prepared', 'applied', 'undone', 'rolled_back', 'conflict')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES desktop_projects(project_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_edit_operations_project_created
    ON edit_operations(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS project_ui_state (
    project_id TEXT PRIMARY KEY,
    drafts_json TEXT NOT NULL DEFAULT '{}',
    deferred_json TEXT NOT NULL DEFAULT '[]',
    filters_json TEXT NOT NULL DEFAULT '{}',
    view_mode TEXT NOT NULL DEFAULT 'list',
    last_record_id TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES desktop_projects(project_id) ON DELETE CASCADE
);
