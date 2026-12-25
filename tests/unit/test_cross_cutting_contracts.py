from __future__ import annotations

from dataclasses import asdict

from mod_translation_qa.core.registry import build_analyzers


def test_all_enabled_analyzers_leave_source_record_unchanged(context, make_record) -> None:
    record = make_record("The gate is open.", "Ворота открыты.")
    original = (
        record.original,
        record.translation,
        record.status,
        record.comment,
        dict(record.fields),
        asdict(record.identity),
        record.kind,
    )

    for analyzer in build_analyzers(context.profile).values():
        list(analyzer.analyze(record, context))

    assert (
        record.original,
        record.translation,
        record.status,
        record.comment,
        record.fields,
        asdict(record.identity),
        record.kind,
    ) == original
