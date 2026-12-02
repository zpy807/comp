"""对照官方 Merge：历史注入与 partial overlap 去重。"""

from __future__ import annotations

from weknora.chat_pipeline.merge import (
    filter_history_results,
    inject_history_results,
    remove_partial_overlaps,
)
from weknora.chat_pipeline.types import ChatManage


def test_filter_history_keeps_reference_covering_query():
    long_chunk = (
        "refund policy: customers may request a refund within seven days of delivery. "
        + "unrelated operational detail about warehouses and shipping partners. " * 30
    )
    chat = ChatManage(
        knowledge_base_ids=["kb"],
        rewrite_query="refund within seven days delivery",
        history=[
            {
                "query": "q",
                "answer": "a",
                "knowledge_references": [
                    {"id": "ref-1", "content": long_chunk, "score": 0.8},
                    {
                        "id": "ref-2",
                        "content": "completely different topic text. " * 30,
                        "score": 0.9,
                    },
                ],
            }
        ],
    )
    got = filter_history_results(chat, [])
    assert len(got) == 1
    assert got[0]["id"] == "ref-1"
    assert got[0]["match_type"] == 3


def test_inject_history_dedupes_against_current():
    shared = {"id": "c1", "content": "overlap text refund seven days", "score": 0.5}
    chat = ChatManage(
        knowledge_base_ids=["kb"],
        rewrite_query="refund seven days",
        history=[
            {
                "query": "q",
                "answer": "a",
                "knowledge_references": [
                    {"id": "c1", "content": "history body refund seven days", "score": 0.9},
                    {"id": "c2", "content": "other refund seven days policy", "score": 0.7},
                ],
            }
        ],
    )
    current = [dict(shared)]
    merged = inject_history_results(chat, current)
    ids = [r["id"] for r in merged]
    assert ids.count("c1") == 1
    assert "c2" in ids


def test_remove_partial_overlaps_token_subset_keeps_higher_score():
    got = remove_partial_overlaps(
        [
            {"id": "short", "content": "renewal window two months borrowing", "score": 0.4},
            {
                "id": "long",
                "content": "the borrowing window is two months and permits one renewal",
                "score": 0.9,
            },
        ]
    )
    assert [r["id"] for r in got] == ["long"]


def test_remove_partial_overlaps_substring_containment():
    got = remove_partial_overlaps(
        [
            {"id": "two-months", "content": "borrowing lasts two months", "score": 0.8},
            {
                "id": "with-renewal",
                "content": "borrowing lasts two months and permits one one-month renewal",
                "score": 0.8,
            },
        ]
    )
    assert [r["id"] for r in got] == ["with-renewal"]


def test_remove_partial_overlaps_size_guard():
    near = remove_partial_overlaps(
        [
            {
                "id": "a",
                "content": "alpha beta gamma delta epsilon zeta eta theta",
                "score": 0.9,
            },
            {
                "id": "b",
                "content": "alpha beta gamma delta epsilon zeta eta theta iota",
                "score": 0.5,
            },
        ]
    )
    assert len(near) == 1 and near[0]["id"] == "a"

    page = ("alpha beta gamma delta epsilon zeta eta theta kappa lambda mu nu xi omicron pi rho " * 20)
    page += " ".join(f"filler{chr(ord('a') + i)}" for i in range(20))
    mixed = remove_partial_overlaps(
        [
            {
                "id": "chunk",
                "content": "alpha beta gamma delta epsilon zeta eta theta sigma",
                "score": 0.4,
            },
            {
                "id": "page",
                "content": page
                + " "
                + " ".join(f"word{i}" for i in range(1, 21)),
                "score": 0.9,
            },
        ]
    )
    assert len(mixed) == 2