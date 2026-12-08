"""Precision：检索准确率。"""

from __future__ import annotations

from ragbase.evaluation.metric.common import hit, slice_map, to_set
from ragbase.evaluation.types import MetricInput


class PrecisionMetric:
    def compute(self, metric_input: MetricInput) -> float:
        gts = metric_input.retrieval_gt
        ids = metric_input.retrieval_ids
        if not gts or not ids:
            return 0.0
        gt_sets = slice_map(gts, to_set)
        total = 0.0
        for gt_set in gt_sets:
            total += hit(ids, gt_set) / float(len(ids))
        return total / float(len(gts))
