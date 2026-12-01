"""评估 1:1 端口专项测试：指标数学 + 数据集 + HTTP 任务流。"""

from __future__ import annotations

import math
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from weknora.api.v1_routes import mount_weknora_v1
from weknora.evaluation.dataset import load_dataset
from weknora.evaluation.metric.bleu import BLEU1Gram, BLEU2Gram, BLEU4Gram, BLEUMetric
from weknora.evaluation.metric.map_metric import MAPMetric
from weknora.evaluation.metric.mrr import MRRMetric
from weknora.evaluation.metric.ndcg import NDCGMetric
from weknora.evaluation.metric.precision import PrecisionMetric
from weknora.evaluation.metric.recall import RecallMetric
from weknora.evaluation.metric.rouge import RougeMetric
from weknora.evaluation.service import EvaluationService, reset_evaluation_store
from weknora.evaluation.types import MetricInput
from weknora.store.db import make_weknora_session_factory
from weknora.types.models import API_KEY_CAPABILITIES


def _approx(a: float, b: float, abs_tol: float = 1e-9) -> None:
    assert math.isclose(a, b, abs_tol=abs_tol, rel_tol=0.0), f"{a} != {b}"


def _mi(gt, ids, gen="", gen_gt="") -> MetricInput:
    return MetricInput(
        retrieval_gt=gt,
        retrieval_ids=ids,
        generated_texts=gen,
        generated_gt=gen_gt,
    )


# —— 1. 指标单测（对照 Go metric/*_test.go）——


def test_precision_cases():
    p = PrecisionMetric()
    _approx(p.compute(_mi([[1, 3, 5]], [1, 3, 5])), 1.0)
    _approx(p.compute(_mi([[1, 2, 3]], [1, 4, 2])), 0.6666666666666666)
    _approx(p.compute(_mi([[1, 2, 3]], [4, 5, 6])), 0.0)
    _approx(p.compute(_mi([[1, 2, 3]], [])), 0.0)
    _approx(p.compute(_mi([[1, 2], [3, 4]], [1, 3, 5])), 0.3333333333333333)


def test_recall_cases():
    r = RecallMetric()
    _approx(r.compute(_mi([[1, 2, 3]], [1, 2, 3, 4])), 1.0)
    _approx(r.compute(_mi([[1, 2, 3], [4, 5]], [1, 4, 6])), 0.41666666666666663)
    _approx(r.compute(_mi([[1, 2, 3]], [4, 5, 6])), 0.0)
    _approx(r.compute(_mi([[1, 2], [3, 4], [5, 6]], [1, 3, 7])), 0.3333333333333333)


def test_ndcg_cases():
    _approx(NDCGMetric(3).compute(_mi([[1, 2, 3]], [1])), 0.46927872602275644)
    _approx(NDCGMetric(3).compute(_mi([[1, 2, 3]], [1, 2])), 0.7653606369886217)
    _approx(NDCGMetric(1).compute(_mi([[1, 2, 3]], [1])), 1.0)
    _approx(NDCGMetric(3).compute(_mi([[1, 2]], [1, 2])), 1.0)
    _approx(NDCGMetric(2).compute(_mi([[1]], [9, 8, 1])), 0.0)
    _approx(NDCGMetric(3).compute(_mi([[1]], [9, 1])), 0.6309297535714574)
    _approx(NDCGMetric(3).compute(_mi([[1, 1], [1]], [1, 9, 8])), 1.0)
    _approx(NDCGMetric(3).compute(_mi([[1, 2, 3]], [])), 0.0)
    _approx(NDCGMetric(0).compute(_mi([[1]], [1])), 0.0)


def test_mrr_cases():
    m = MRRMetric()
    _approx(m.compute(_mi([[1, 2, 3]], [1, 4, 5])), 1.0)
    _approx(m.compute(_mi([[1, 2, 3]], [4, 1, 5])), 0.5)
    _approx(m.compute(_mi([[1, 2, 3]], [4, 5, 6])), 0.0)
    _approx(m.compute(_mi([[1, 2], [3, 4]], [1, 3, 2, 4])), 0.75)
    _approx(m.compute(_mi([], [1])), 0.0)


def test_map_cases():
    m = MAPMetric()
    _approx(m.compute(_mi([[1, 2, 3]], [1, 2, 3])), 1.0)
    _approx(m.compute(_mi([[1, 2, 3]], [4, 5, 6])), 0.0)
    _approx(m.compute(_mi([[1, 2, 3]], [2, 5, 1, 3])), 0.8055555555555555)
    _approx(m.compute(_mi([[1, 2, 3, 4]], [1])), 0.25)
    _approx(m.compute(_mi([[1, 2, 3]], [99, 1, 2])), 7.0 / 18.0)
    _approx(m.compute(_mi([[1, 2]], [1, 1, 2])), 5.0 / 6.0)
    _approx(m.compute(_mi([[1]], [1, 1])), 1.0)
    _approx(m.compute(_mi([[1, 1, 2]], [1])), 0.5)
    _approx(m.compute(_mi([[]], [1])), 0.0)
    _approx(m.compute(_mi([[1, 2, 3]], [])), 0.0)
    _approx(m.compute(_mi([[1, 2], [3, 4]], [1, 3])), 0.375)
    _approx(m.compute(_mi([[1, 2], [3, 4]], [1, 3, 2, 4])), 0.6666666666666666)


def test_bleu_cases():
    def score(cand, ref, smooth, weights):
        return BLEUMetric(smooth, weights).compute(
            MetricInput(generated_texts=cand, generated_gt=ref)
        )

    # 零 bigram 精度 → 直接 0（未开平滑）
    _approx(score("a b c d", "a d c b", False, BLEU2Gram), 0.0)
    _approx(score("a", "a", False, BLEU4Gram), 0.0)
    _approx(score("a", "a", False, BLEU1Gram), 1.0)
    _approx(score("a b c", "a b d", False, BLEU2Gram), 0.5773502691896257)
    _approx(score("a b c d", "a b c d", False, BLEU4Gram), 1.0)
    _approx(score("x y z", "a b c", False, BLEU4Gram), 0.0)
    _approx(score("", "a", False, BLEU1Gram), 0.0)
    _approx(score("a b c d", "a d c b", True, BLEU2Gram), 0.5)
    _approx(score("a", "a", True, BLEU4Gram), 1.0)


def test_rouge_f1_basic():
    # exclusive F1；完全相同应接近 1
    r1 = RougeMetric(True, "rouge-1", "f")
    _approx(
        r1.compute(MetricInput(generated_texts="a b c", generated_gt="a b c")),
        1.0,
        abs_tol=1e-6,
    )
    # 半重叠
    score = r1.compute(MetricInput(generated_texts="a b", generated_gt="a c"))
    assert 0.0 < score < 1.0


def test_duplicate_retrieval_suite():
    ideal_two = 1.0 + 1.0 / math.log2(3)
    p, r, n = PrecisionMetric(), RecallMetric(), NDCGMetric(3)
    _approx(p.compute(_mi([[1]], [1, 1])), 0.5)
    _approx(r.compute(_mi([[1]], [1, 1])), 1.0)
    _approx(n.compute(_mi([[1]], [1, 1])), 1.0)
    _approx(p.compute(_mi([[1, 2]], [1, 1])), 0.5)
    _approx(r.compute(_mi([[1, 2]], [1, 1])), 0.5)
    _approx(n.compute(_mi([[1, 2]], [1, 1])), 1.0 / ideal_two)
    _approx(p.compute(_mi([[1, 2]], [1, 1, 2])), 2.0 / 3.0)
    _approx(n.compute(_mi([[1, 2]], [1, 1, 2])), 1.5 / ideal_two)
    _approx(p.compute(_mi([[1]], [9, 9, 1])), 1.0 / 3.0)
    _approx(n.compute(_mi([[1]], [9, 9, 1])), 0.5)


# —— 2. 数据集加载 ——


def test_dataset_loader_nonempty():
    pairs = load_dataset()
    assert len(pairs) >= 1
    assert pairs[0].question
    assert pairs[0].pids
    assert any(p.passages for p in pairs)


# —— 3/4/5. HTTP 任务流 + capability ——


def _app(tmp_path: Path):
    reset_evaluation_store()
    EvaluationService._retrieve_fn = None
    EvaluationService._chat_fn = None
    EvaluationService._skip_ingest = False
    EvaluationService._max_workers = 2
    SessionLocal = make_weknora_session_factory(
        f"sqlite:///{(tmp_path / 'eval_parity.db').as_posix()}"
    )
    app = FastAPI()
    mount_weknora_v1(app, SessionLocal, tmp_path)
    return TestClient(app), SessionLocal, app


def test_evaluation_post_poll_success(tmp_path: Path):
    c, _SessionLocal, app = _app(tmp_path)
    svc: EvaluationService = app.state.evaluation_service
    svc._skip_ingest = True
    svc._max_workers = 1

    # 注入检索：直接返回该题 GT 段落正文，保证双向匹配命中
    def fake_retrieve(question, kb_id, params):
        pairs = load_dataset()
        qa = next(p for p in pairs if p.question == question)
        return [{"content": text} for text in qa.passages if text]

    def fake_chat(question, search_results):
        pairs = load_dataset()
        qa = next(p for p in pairs if p.question == question)
        return {"content": qa.answer}

    EvaluationService._retrieve_fn = fake_retrieve
    EvaluationService._chat_fn = fake_chat

    created = c.post(
        "/api/v1/evaluation",
        json={"dataset_id": "default", "chat_id": "local-summary"},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["success"] is True
    task_id = body["data"]["task"]["id"]
    assert task_id.startswith("evaluation_")
    assert body["data"]["task"]["status"] in (0, 1, 2)

    detail = None
    for _ in range(80):
        got = c.get("/api/v1/evaluation", params={"task_id": task_id})
        assert got.status_code == 200, got.text
        detail = got.json()["data"]
        if detail["task"]["status"] in (2, 3):
            break
        time.sleep(0.05)

    assert detail is not None
    assert detail["task"]["status"] == 2, detail
    assert detail["task"]["finished"] >= 1
    metric = detail["metric"]
    assert metric["retrieval_metrics"]["precision"] > 0
    assert metric["retrieval_metrics"]["recall"] > 0
    assert "bleu1" in metric["generation_metrics"]
    assert "rouge1" in metric["generation_metrics"]


def test_evaluation_get_missing_404(tmp_path: Path):
    c, _, _ = _app(tmp_path)
    got = c.get("/api/v1/evaluation", params={"task_id": "no_such_task"})
    assert got.status_code == 404


def test_run_evaluations_capability(tmp_path: Path):
    assert "run_evaluations" in API_KEY_CAPABILITIES
    c, _, _ = _app(tmp_path)
    key = c.post(
        "/api/v1/tenant-api-keys",
        json={"name": "eval-key", "capabilities": ["run_evaluations"]},
    )
    assert key.status_code == 200, key.text
    assert key.json()["data"]["api_key"].startswith("wk_")
    assert "run_evaluations" in key.json()["data"]["capabilities"]


@pytest.fixture(autouse=True)
def _reset_hooks():
    yield
    reset_evaluation_store()
    EvaluationService._retrieve_fn = None
    EvaluationService._chat_fn = None
    EvaluationService._skip_ingest = False
    EvaluationService._max_workers = None
