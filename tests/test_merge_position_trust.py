"""对照官方 merge_position_path_test：坐标信任合并。"""

from __future__ import annotations

from weknora.chat_pipeline.merge import group_and_merge_current_content


def _range_text(seed: str, n: int) -> str:
    return seed * n


def _trusted(id_: str, index: int, start: int, end: int, content: str) -> dict:
    return {
        "id": id_,
        "chunk_index": index,
        "start_at": start,
        "end_at": end,
        "content": content,
        "score": 1.0,
        "knowledge_id": "doc",
        "chunk_type": "text",
    }


def test_trusted_overlap_trims_and_extends_range():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 80) + _range_text("b", 20))
    second = _trusted("c2", 2, 80, 200, _range_text("b", 20) + _range_text("c", 100))
    results = group_and_merge_current_content([first, second])
    assert len(results) == 1
    assert results[0]["content"] == _range_text("a", 80) + _range_text("b", 20) + _range_text(
        "c", 100
    )
    assert results[0]["end_at"] == 200
    assert results[0]["sub_chunk_ids"] == ["c2"]


def test_trusted_overlap_beyond_text_search_window():
    overlap = _range_text("o", 500)
    first = _trusted("c1", 1, 0, 1000, _range_text("a", 500) + overlap)
    second = _trusted("c2", 2, 500, 1500, overlap + _range_text("b", 500))
    results = group_and_merge_current_content([first, second])
    assert len(results) == 1
    assert results[0]["content"] == _range_text("a", 500) + overlap + _range_text("b", 500)
    assert results[0]["end_at"] == 1500


def test_trusted_adjacent_repeated_text_keeps_every_row():
    row = "| cell | cell |\n"
    first_body = _range_text("x", 100) + row * 2
    second_body = row * 3 + _range_text("y", 60)
    first = _trusted("c1", 1, 0, len(first_body), first_body)
    second = _trusted(
        "c2",
        2,
        len(first_body),
        len(first_body) + len(second_body),
        second_body,
    )
    results = group_and_merge_current_content([first, second])
    assert len(results) == 1
    assert results[0]["content"] == first_body + second_body
    assert results[0]["content"].count(row) == 5


def test_trusted_overlap_text_mismatch_falls_back():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 80) + _range_text("b", 20))
    second = _trusted("c2", 2, 80, 200, _range_text("c", 20) + _range_text("d", 100))
    results = group_and_merge_current_content([first, second])
    assert len(results) == 1
    assert _range_text("b", 20) in results[0]["content"]
    assert _range_text("c", 20) in results[0]["content"]
    assert _range_text("d", 100) in results[0]["content"]


def test_trusted_adjacent_joins_seamlessly():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 100))
    second = _trusted("c2", 2, 100, 200, _range_text("b", 100))
    results = group_and_merge_current_content([first, second])
    assert len(results) == 1
    assert results[0]["content"] == _range_text("a", 100) + _range_text("b", 100)
    assert results[0]["end_at"] == 200


def test_trusted_gap_starts_new_group():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 100))
    second = _trusted("c2", 2, 150, 250, _range_text("b", 100))
    results = group_and_merge_current_content([first, second])
    assert len(results) == 2


def test_rewritten_result_does_not_trust_coordinates():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 100))
    rewritten = _trusted("c2", 2, 80, 200, _range_text("a", 20) + _range_text("b", 100))
    rewritten["content_rewritten"] = True
    results = group_and_merge_current_content([first, rewritten])
    assert len(results) == 1
    assert _range_text("a", 100) in results[0]["content"]
    assert _range_text("b", 100) in results[0]["content"]
    assert results[0]["end_at"] == 100


def test_trusted_contained_subsumes():
    outer = _trusted("outer", 1, 0, 200, _range_text("a", 200))
    inner = _trusted("inner", 2, 50, 100, _range_text("a", 50))
    results = group_and_merge_current_content([outer, inner])
    assert len(results) == 1
    assert results[0]["content"] == _range_text("a", 200)
    assert results[0]["sub_chunk_ids"] == ["inner"]


def test_trusted_contained_distinct_keeps_both():
    outer = _trusted("outer", 1, 0, 100, _range_text("a", 100))
    inner = _trusted("inner", 2, 50, 60, _range_text("b", 10))
    results = group_and_merge_current_content([outer, inner])
    assert len(results) == 1
    assert _range_text("a", 100) in results[0]["content"]
    assert _range_text("b", 10) in results[0]["content"]
    assert results[0]["sub_chunk_ids"] == ["inner"]


def test_edited_pair_keeps_both():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 100))
    edited = {
        "id": "c2",
        "knowledge_id": "doc",
        "chunk_type": "text",
        "chunk_index": 2,
        "start_at": 80,
        "end_at": 200,
        "content": "rewritten body",
        "content_revision": 1,
        "score": 1.0,
    }
    results = group_and_merge_current_content([first, edited])
    assert len(results) == 1
    assert "rewritten body" in results[0]["content"]
    assert _range_text("a", 100) in results[0]["content"]


def test_same_length_rewrite_keeps_both():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 100))
    edited = {
        "id": "c2",
        "knowledge_id": "doc",
        "chunk_type": "text",
        "chunk_index": 2,
        "start_at": 80,
        "end_at": 200,
        "content": _range_text("b", 120),
        "content_revision": 1,
        "score": 1.0,
    }
    results = group_and_merge_current_content([first, edited])
    assert len(results) == 1
    assert _range_text("a", 100) in results[0]["content"]
    assert _range_text("b", 120) in results[0]["content"]


def test_invariant_break_keeps_both():
    first = _trusted("c1", 1, 0, 100, _range_text("a", 100))
    stale = {
        "id": "c2",
        "knowledge_id": "doc",
        "chunk_type": "text",
        "chunk_index": 2,
        "start_at": 80,
        "end_at": 200,
        "content": "short",
        "score": 1.0,
    }
    results = group_and_merge_current_content([first, stale])
    assert len(results) == 1
    assert "short" in results[0]["content"]
    assert _range_text("a", 100) in results[0]["content"]


def test_start_inversion_keeps_both():
    first = _trusted("c1", 1, 100, 200, _range_text("a", 100))
    inverted = _trusted("c2", 2, 50, 150, _range_text("b", 100))
    results = group_and_merge_current_content([first, inverted])
    assert len(results) == 1
    assert _range_text("a", 100) in results[0]["content"]
    assert _range_text("b", 100) in results[0]["content"]


def test_edited_non_sequential_separates():
    first = {
        "id": "c1",
        "knowledge_id": "doc",
        "chunk_type": "text",
        "chunk_index": 1,
        "start_at": 0,
        "end_at": 50,
        "content": _range_text("a", 50),
        "content_revision": 1,
        "score": 1.0,
    }
    third = {
        "id": "c3",
        "knowledge_id": "doc",
        "chunk_type": "text",
        "chunk_index": 3,
        "start_at": 200,
        "end_at": 250,
        "content": _range_text("b", 50),
        "content_revision": 1,
        "score": 1.0,
    }
    results = group_and_merge_current_content([first, third])
    assert len(results) == 2


def test_mid_group_drift_keeps_all_bodies():
    c1 = _trusted("c1", 1, 0, 100, _range_text("a", 100))
    c2 = _trusted("c2", 2, 90, 200, _range_text("c", 110))
    c3 = _trusted("c3", 3, 200, 300, _range_text("e", 100))
    results = group_and_merge_current_content([c1, c2, c3])
    assert len(results) == 1
    assert _range_text("a", 100) in results[0]["content"]
    assert _range_text("c", 110) in results[0]["content"]
    assert _range_text("e", 100) in results[0]["content"]
    assert set(results[0]["sub_chunk_ids"]) == {"c2", "c3"}
