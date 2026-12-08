"""NDCG@k：理想排序用「全部相关文档最多取前 k」，不是只用实际召回的。"""

from __future__ import annotations

import math

from ragbase.evaluation.types import MetricInput


class NDCGMetric:
    def __init__(self, k: int):
        self.k = k

    def compute(self, metric_input: MetricInput) -> float:
        gts = metric_input.retrieval_gt
        ids = list(metric_input.retrieval_ids)
        if self.k <= 0:
            return 0.0
        if len(ids) > self.k:
            ids = ids[: self.k]

        gt_sets: dict[int, None] = {}
        for gt in gts:
            for g in gt:
                gt_sets[g] = None

        dcg = 0.0
        counted: dict[int, None] = {}
        for i, doc_id in enumerate(ids):
            if doc_id not in gt_sets:
                continue
            if doc_id in counted:
                continue
            counted[doc_id] = None
            # binary relevance → (2^1 - 1) / log2(i+2)
            dcg += 1.0 / math.log2(float(i + 2))

        ideal_len = min(len(gt_sets), self.k)
        idcg = 0.0
        for i in range(ideal_len):
            idcg += 1.0 / math.log2(float(i + 2))
        if idcg == 0:
            return 0.0
        return dcg / idcg
