from __future__ import annotations

from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.core.models import Issue, IssueCategory, Severity
from mod_translation_qa.profiles.loader import load_profile
from mod_translation_qa.storage.cache import analyzer_set_hash, glossary_hash, record_cache_hash
from mod_translation_qa.storage.database import init_db, open_db
from mod_translation_qa.storage.repositories import QaRepository, RecordCacheRepository


def test_record_cache_hash_includes_text_and_all_version_inputs(make_record) -> None:
    record = make_record("Original line.", "Переведённая строка.")
    profile = load_profile("morrowind")
    analyzers = {"technical": TechnicalAnalyzer()}
    glossary = glossary_hash(profile, None)
    analyzer_digest = analyzer_set_hash(analyzers)

    def digest(item=record, *, engine="0.1.0", profile_version="1.0.0", glossary_digest=glossary):
        return record_cache_hash(
            item,
            engine_version=engine,
            profile_id=profile.meta.id,
            profile_version=profile_version,
            glossary_digest=glossary_digest,
            analyzer_digest=analyzer_digest,
        )

    baseline = digest()
    changed_original = make_record("Changed original.", record.translation)
    changed_translation = make_record(record.original, "Другой перевод.")

    assert len(baseline) == 64
    assert digest(changed_original) != baseline
    assert digest(changed_translation) != baseline
    assert digest(engine="0.2.0") != baseline
    assert digest(profile_version="2.0.0") != baseline
    assert digest(glossary_digest="changed-glossary") != baseline


def test_record_cache_round_trips_issues_and_misses_on_version_change(tmp_path, make_record) -> None:
    path = tmp_path / "qa.sqlite"
    init_db(path)
    connection = open_db(path)
    project_id = QaRepository(connection).ensure_project("test", str(tmp_path))
    connection.commit()
    cache = RecordCacheRepository(connection)
    record = make_record("Original line.", "Переведённая строка.")
    issue = Issue(
        record_id=record.record_id,
        record_uid=record.record_uid,
        analyzer="technical",
        rule_id="empty_translation",
        severity=Severity.WARNING,
        category=IssueCategory.TECHNICAL,
        message="Пустой перевод",
    )
    key = {
        "project_id": project_id,
        "file_path": str(tmp_path / "mod.xml"),
        "record_uid": record.record_uid,
        "record_id": record.record_id,
        "content_hash": "a" * 64,
        "engine_version": "0.1.0",
        "profile_id": "morrowind",
        "profile_version": "1.0.0",
        "glossary_hash": "b" * 64,
        "analyzer_set_hash": "c" * 64,
    }

    assert cache.get_issues(**key) is None
    cache.save_issues(**key, issues=[issue])
    cached = cache.get_issues(**key)

    assert cached is not None
    assert len(cached) == 1
    assert cached[0].issue_id == issue.issue_id
    assert cache.get_issues(**{**key, "profile_version": "2.0.0"}) is None
    assert cache.get_issues(**{**key, "content_hash": "d" * 64}) is None
    connection.close()
