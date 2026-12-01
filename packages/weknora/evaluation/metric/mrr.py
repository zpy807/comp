"""MRR：首个相关文档倒数排名的平均。"""

from __future__ import annotations

from weknora.evaluation.types import MetricInput


class MRRMetric:
    def compute(self, metric_input: MetricInput) -> float:
        gts = metric_input.retrieval_gt
        ids = metric_input.retrieval_ids
        gt_sets: list[dict[int, None]] = []
        for gt in gts:
            gt_sets.append({doc_id: None for doc_id in gt})
        if not gt_sets:
            return 0.0
        sum_rr = 0.0
        for gt_set in gt_sets:
            for i, pred_id in enumerate(ids):
                if pred_id in gt_set:
                    sum_rr += 1.0 / float(i + 1)
                    break
        return sum_rr / float(len(gt_sets))
