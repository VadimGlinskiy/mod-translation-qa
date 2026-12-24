from __future__ import annotations

from mod_translation_qa.context.records import RecordNeighbors


def test_neighbors_use_quest_and_speaker_when_xml_records_are_interleaved(make_record) -> None:
    first = make_record(
        "First.",
        "Первая реплика.",
        edid="topic_a",
        form_id="0001",
        index="1",
        comment="NPC: Алиса | Quest: Q1",
        ordinal=0,
    )
    unrelated = make_record(
        "Other.",
        "Другая реплика.",
        edid="topic_b",
        form_id="0002",
        index="1",
        comment="NPC: Борис | Quest: Q2",
        ordinal=1,
    )
    target = make_record(
        "Second.",
        "Вторая реплика.",
        edid="topic_c",
        form_id="0003",
        index="2",
        comment="NPC: Алиса | Quest: Q1",
        ordinal=2,
    )
    neighbors = RecordNeighbors()
    neighbors.index([first, unrelated, target])

    context = neighbors.enrich_issue_context(target, {})

    assert context["previous"]["record_id"] == first.record_id
    assert context["next"] is None
    assert context["same_group"] is True
    assert context["context_order_reliable"] is True
    assert neighbors.next_of(first)["record_id"] == target.record_id


def test_neighbor_index_orders_dialogue_by_index_not_xml_position(make_record) -> None:
    second = make_record(
        "Second.",
        "Вторая.",
        edid="topic_a",
        form_id="0002",
        index="2",
        comment="NPC: Алиса | Quest: Q1",
        ordinal=0,
    )
    first = make_record(
        "First.",
        "Первая.",
        edid="topic_b",
        form_id="0001",
        index="1",
        comment="NPC: Алиса | Quest: Q1",
        ordinal=1,
    )
    third = make_record(
        "Third.",
        "Третья.",
        edid="topic_c",
        form_id="0003",
        index="3",
        comment="NPC: Алиса | Quest: Q1",
        ordinal=2,
    )
    neighbors = RecordNeighbors()
    neighbors.index([second, first, third])

    assert neighbors.enrich_issue_context(second, {})["previous"]["record_id"] == first.record_id
    assert neighbors.next_of(first)["record_id"] == second.record_id
    assert neighbors.enrich_issue_context(third, {})["previous"]["record_id"] == second.record_id


def test_neighbors_fall_back_to_file_order_without_dialogue_metadata(make_record) -> None:
    first = make_record("A", "Первая.", edid="first", form_id="0001", ordinal=0)
    second = make_record("B", "Вторая.", edid="second", form_id="0002", ordinal=1)
    neighbors = RecordNeighbors()
    neighbors.index([first, second])

    context = neighbors.enrich_issue_context(second, {})

    assert context["previous"]["record_id"] == first.record_id
    assert context["same_group"] is False
    assert context["context_order_reliable"] is False


def test_neighbors_can_group_by_record_id_and_field_without_edid(make_record) -> None:
    first = make_record(
        "First.",
        "Первая.",
        edid="",
        form_id="0001",
        champ="NAM1",
        index="1",
        ordinal=0,
    )
    target = make_record(
        "Second.",
        "Вторая.",
        edid="",
        form_id="0001",
        champ="NAM1",
        index="2",
        ordinal=1,
    )
    neighbors = RecordNeighbors()
    neighbors.index([target, first])

    context = neighbors.enrich_issue_context(target, {})

    assert context["previous"]["record_id"] == first.record_id
    assert context["same_group"] is True
    assert context["context_order_reliable"] is True


def test_metadata_neighbor_overrides_conflicting_xml_order(make_record) -> None:
    later = make_record("Later", "Позже", edid="same", index="2", ordinal=0)
    earlier = make_record("Earlier", "Раньше", edid="same", index="1", ordinal=1)
    neighbors = RecordNeighbors()
    neighbors.index([later, earlier])

    context = neighbors.enrich_issue_context(earlier, {})

    assert context["previous"] is None
    assert context["next"]["record_id"] == later.record_id
    assert context["same_group"] is True
    assert context["context_order_reliable"] is True
