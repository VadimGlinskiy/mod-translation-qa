ALTER TABLE qa_runs ADD COLUMN profile_version TEXT NOT NULL DEFAULT '';
ALTER TABLE qa_runs ADD COLUMN duration_seconds REAL NOT NULL DEFAULT 0;
ALTER TABLE qa_runs ADD COLUMN analyzer_status_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE qa_runs ADD COLUMN skipped_analyzers_json TEXT NOT NULL DEFAULT '[]';

ALTER TABLE qa_issues ADD COLUMN record_uid TEXT NOT NULL DEFAULT '';
ALTER TABLE qa_issues ADD COLUMN original_text TEXT NOT NULL DEFAULT '';
ALTER TABLE qa_issues ADD COLUMN translated_text TEXT NOT NULL DEFAULT '';
ALTER TABLE qa_issues ADD COLUMN chunk TEXT NOT NULL DEFAULT '';
ALTER TABLE qa_issues ADD COLUMN evidence_json TEXT NOT NULL DEFAULT '[]';

CREATE TABLE IF NOT EXISTS record_cache (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    file_path TEXT NOT NULL,
    record_uid TEXT NOT NULL,
    record_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    profile_version TEXT NOT NULL,
    glossary_hash TEXT NOT NULL,
    analyzer_set_hash TEXT NOT NULL,
    issues_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, file_path, record_uid)
);

CREATE INDEX IF NOT EXISTS idx_record_cache_file
    ON record_cache(project_id, file_path);
