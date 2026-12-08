"""MAP：平均精度均值。文件名避开 Python 内置 map。"""

from __future__ import annotations

from ragbase.evaluation.types import MetricInput


class MAPMetric:
    def compute(self, metric_input: MetricInput) -> float:
        gts = metric_input.retrieval_gt
        ids = metric_input.retrieval_ids
        gt_sets: list[dict[int, None]] = []
        for gt in gts:
            gt_sets.append({doc_id: None for doc_id in gt})
        if not gt_sets:
            return 0.0

        ap_sum = 0.0
        for gt_set in gt_sets:
            # 拷一份，命中后 delete，保证每个相关 ID 只在第一次出现时计分
            local = dict(gt_set)
            relevant_count = len(local)
            pred_hits = [False] * len(ids)
            for i, pred_id in enumerate(ids):
                if pred_id in local:
                    pred_hits[i] = True
                    del local[pred_id]
            ap = 0.0
            hit_count = 0
            for k, is_hit in enumerate(pred_hits):
                if is_hit:
                    hit_count += 1
                    ap += float(hit_count) / float(k + 1)
            if hit_count > 0 and relevant_count > 0:
                ap /= float(relevant_count)
            else:
                ap = 0.0
            ap_sum += ap
        return ap_sum / float(len(gt_sets))
