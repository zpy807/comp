"""评估相关类型：字段名对齐 WeKnora internal/types/evaluation.go 与 dataset.go。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


class EvaluationStatue:
    """任务状态枚举。

    注意：Go 源码拼写是 EvaluationStatue（少了 s），这里刻意保持同名。
    Pending=0 / Running=1 / Success=2 / Failed=3。
    """

    Pending = 0
    Running = 1
    Success = 2
    Failed = 3


@dataclass
class EvaluationTask:
    id: str
    tenant_id: int = 1
    dataset_id: str = "default"
    start_time: datetime | None = None
    status: int = EvaluationStatue.Pending
    err_msg: str = ""
    total: int = 0
    finished: int = 0

    def to_dict(self) -> dict[str, Any]:
        start = self.start_time or datetime.now(timezone.utc)
        # 输出带时区的 ISO，前端/文档都能直接解析
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        out: dict[str, Any] = {
            "id": self.id,
            "tenant_id": int(self.tenant_id),
            "dataset_id": self.dataset_id,
            "start_time": start.isoformat(),
            "status": int(self.status),
        }
        if self.err_msg:
            out["err_msg"] = self.err_msg
        if self.total:
            out["total"] = self.total
        if self.finished:
            out["finished"] = self.finished
        return out


@dataclass
class RetrievalMetrics:
    precision: float = 0.0
    recall: float = 0.0
    ndcg3: float = 0.0
    ndcg10: float = 0.0
    mrr: float = 0.0
    map: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "precision": self.precision,
            "recall": self.recall,
            "ndcg3": self.ndcg3,
            "ndcg10": self.ndcg10,
            "mrr": self.mrr,
            "map": self.map,
        }


@dataclass
class GenerationMetrics:
    bleu1: float = 0.0
    bleu2: float = 0.0
    bleu4: float = 0.0
    rouge1: float = 0.0
    rouge2: float = 0.0
    rougel: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "bleu1": self.bleu1,
            "bleu2": self.bleu2,
            "bleu4": self.bleu4,
            "rouge1": self.rouge1,
            "rouge2": self.rouge2,
            "rougel": self.rougel,
        }


@dataclass
class MetricResult:
    retrieval_metrics: RetrievalMetrics = field(default_factory=RetrievalMetrics)
    generation_metrics: GenerationMetrics = field(default_factory=GenerationMetrics)

    def to_dict(self) -> dict[str, Any]:
        return {
            "retrieval_metrics": self.retrieval_metrics.to_dict(),
            "generation_metrics": self.generation_metrics.to_dict(),
        }


@dataclass
class MetricInput:
    """单条样本的指标输入（不进 JSON 响应）。"""

    retrieval_gt: list[list[int]] = field(default_factory=list)
    retrieval_ids: list[int] = field(default_factory=list)
    generated_texts: str = ""
    generated_gt: str = ""


@dataclass
class EvaluationDetail:
    task: EvaluationTask
    params: dict[str, Any] = field(default_factory=dict)
    metric: MetricResult | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "task": self.task.to_dict(),
            "params": self.params,
        }
        if self.metric is not None:
            out["metric"] = self.metric.to_dict()
        return out


@dataclass
class TextInfo:
    id: int
    text: str


@dataclass
class RelsInfo:
    qid: int
    pid: int


@dataclass
class QaInfo:
    qid: int
    aid: int


@dataclass
class QAPair:
    qid: int
    question: str
    pids: list[int] = field(default_factory=list)
    passages: list[str] = field(default_factory=list)
    aid: int = 0
    answer: str = ""
