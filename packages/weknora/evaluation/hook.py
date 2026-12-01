"""指标注册与逐样本汇聚：对齐 metric_hook.go。"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from weknora.evaluation.metric import (
    BLEU1Gram,
    BLEU2Gram,
    BLEU4Gram,
    BLEUMetric,
    MAPMetric,
    MRRMetric,
    NDCGMetric,
    PrecisionMetric,
    RecallMetric,
    RougeMetric,
)
from weknora.evaluation.types import (
    GenerationMetrics,
    MetricInput,
    MetricResult,
    QAPair,
    RetrievalMetrics,
)

# 固定 12 项：(计算器, 分组, 字段名)
_METRIC_CALCULATORS: list[tuple[Any, str, str]] = [
    (PrecisionMetric(), "retrieval", "precision"),
    (RecallMetric(), "retrieval", "recall"),
    (NDCGMetric(3), "retrieval", "ndcg3"),
    (NDCGMetric(10), "retrieval", "ndcg10"),
    (MRRMetric(), "retrieval", "mrr"),
    (MAPMetric(), "retrieval", "map"),
    (BLEUMetric(True, BLEU1Gram), "generation", "bleu1"),
    (BLEUMetric(True, BLEU2Gram), "generation", "bleu2"),
    (BLEUMetric(True, BLEU4Gram), "generation", "bleu4"),
    (RougeMetric(True, "rouge-1", "f"), "generation", "rouge1"),
    (RougeMetric(True, "rouge-2", "f"), "generation", "rouge2"),
    (RougeMetric(True, "rouge-l", "f"), "generation", "rougel"),
]


def _set_metric(result: MetricResult, group: str, attr: str, value: float) -> None:
    target = (
        result.retrieval_metrics if group == "retrieval" else result.generation_metrics
    )
    setattr(target, attr, value)


def _get_metric(result: MetricResult, group: str, attr: str) -> float:
    target = (
        result.retrieval_metrics if group == "retrieval" else result.generation_metrics
    )
    return float(getattr(target, attr))


class MetricList:
    def __init__(self) -> None:
        self.results: list[MetricResult] = []

    def append(self, metric_input: MetricInput) -> None:
        result = MetricResult(
            retrieval_metrics=RetrievalMetrics(),
            generation_metrics=GenerationMetrics(),
        )
        for calc, group, attr in _METRIC_CALCULATORS:
            _set_metric(result, group, attr, float(calc.compute(metric_input)))
        self.results.append(result)

    def avg(self) -> MetricResult:
        if not self.results:
            return MetricResult()
        avg_result = MetricResult(
            retrieval_metrics=RetrievalMetrics(),
            generation_metrics=GenerationMetrics(),
        )
        count = float(len(self.results))
        for _calc, group, attr in _METRIC_CALCULATORS:
            total = sum(_get_metric(r, group, attr) for r in self.results)
            _set_metric(avg_result, group, attr, total / count)
        return avg_result


@dataclass
class _QaPairMetric:
    qa_pair: QAPair | None = None
    search_result: list[dict[str, Any]] = field(default_factory=list)
    rerank_result: list[dict[str, Any]] = field(default_factory=list)
    chat_response: dict[str, Any] | None = None


class HookMetric:
    """逐样本记录检索/生成，最后 Avg 出 12 项指标。"""

    def __init__(self, capacity: int):
        self.qa_pair_metric_list: list[_QaPairMetric | None] = [None] * capacity
        self.metric_results = MetricList()
        self._mu = threading.RLock()

    def record_init(self, index: int) -> None:
        self.qa_pair_metric_list[index] = _QaPairMetric()

    def record_qa_pair(self, index: int, qa_pair: QAPair) -> None:
        slot = self.qa_pair_metric_list[index]
        assert slot is not None
        slot.qa_pair = qa_pair

    def record_search_result(
        self, index: int, search_result: list[dict[str, Any]]
    ) -> None:
        slot = self.qa_pair_metric_list[index]
        assert slot is not None
        slot.search_result = list(search_result)

    def record_rerank_result(
        self, index: int, rerank_result: list[dict[str, Any]]
    ) -> None:
        slot = self.qa_pair_metric_list[index]
        assert slot is not None
        slot.rerank_result = list(rerank_result)

    def record_chat_response(
        self, index: int, chat_response: dict[str, Any] | None
    ) -> None:
        slot = self.qa_pair_metric_list[index]
        assert slot is not None
        slot.chat_response = chat_response

    def record_finish(self, index: int) -> None:
        slot = self.qa_pair_metric_list[index]
        assert slot is not None and slot.qa_pair is not None
        retrieval_source = slot.rerank_result or slot.search_result
        qa_pair = slot.qa_pair

        # 用正文双向包含反查数据集里的 passage id，不能用 ChunkIndex
        retrieval_ids: list[int] = []
        seen: dict[int, None] = {}
        for r in retrieval_source:
            content = str(r.get("content") or "")
            if not content:
                continue
            for i, passage in enumerate(qa_pair.passages):
                if not passage:
                    continue
                if passage in content or content in passage:
                    pid = qa_pair.pids[i]
                    if pid not in seen:
                        seen[pid] = None
                        retrieval_ids.append(pid)
                    break

        generated = ""
        if slot.chat_response:
            generated = str(slot.chat_response.get("content") or "")

        metric_input = MetricInput(
            retrieval_gt=[list(qa_pair.pids)],
            retrieval_ids=retrieval_ids,
            generated_texts=generated,
            generated_gt=qa_pair.answer,
        )
        with self._mu:
            self.metric_results.append(metric_input)

    def metric_result(self) -> MetricResult:
        with self._mu:
            return self.metric_results.avg()
