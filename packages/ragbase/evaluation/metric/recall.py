"""Recall：检索召回率。"""

from __future__ import annotations

from ragbase.evaluation.metric.common import hit, slice_map, to_set
from ragbase.evaluation.types import MetricInput


class RecallMetric:
    def compute(self, metric_input: MetricInput) -> float:
        gts = metric_input.retrieval_gt
        ids = metric_input.retrieval_ids
        gt_sets = slice_map(gts, to_set)
        if not gt_sets or not ids:
            return 0.0
        total = 0.0
        for gt_set in gt_sets:
            if len(gt_set) > 0:
                total += hit(ids, gt_set) / float(len(gt_set))
        return total / float(len(gt_sets))
