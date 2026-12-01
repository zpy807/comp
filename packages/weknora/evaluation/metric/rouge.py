"""ROUGE 指标封装：生产路径 exclusive=True、stats=f。"""

from __future__ import annotations

from typing import Callable

from weknora.evaluation.metric.common import split_sentences
from weknora.evaluation.metric.rouge_score import rouge_l_summary_level, rouge_n
from weknora.evaluation.types import MetricInput

AvailableMetrics: dict[str, Callable[[list[str], list[str], bool], dict[str, float]]] = {
    "rouge-1": lambda hyp, ref, exclusive: rouge_n(hyp, ref, 1, exclusive=exclusive),
    "rouge-2": lambda hyp, ref, exclusive: rouge_n(hyp, ref, 2, exclusive=exclusive),
    "rouge-3": lambda hyp, ref, exclusive: rouge_n(hyp, ref, 3, exclusive=exclusive),
    "rouge-4": lambda hyp, ref, exclusive: rouge_n(hyp, ref, 4, exclusive=exclusive),
    "rouge-5": lambda hyp, ref, exclusive: rouge_n(hyp, ref, 5, exclusive=exclusive),
    "rouge-l": lambda hyp, ref, exclusive: rouge_l_summary_level(
        hyp, ref, exclusive=exclusive
    ),
}


class RougeMetric:
    def __init__(self, exclusive: bool, metric: str, stats: str):
        self.exclusive = exclusive
        self.metric = metric
        self.stats = stats

    def compute(self, metric_input: MetricInput) -> float:
        hyps = [metric_input.generated_texts]
        refs = [metric_input.generated_gt]
        if not hyps:
            return 0.0
        scores = 0.0
        count = 0
        fn = AvailableMetrics[self.metric]
        for i in range(len(hyps)):
            hyp = split_sentences(hyps[i])
            ref = split_sentences(refs[i])
            sc = fn(hyp, ref, self.exclusive)
            scores += sc[self.stats]
            count += 1
        if count == 0:
            return 0.0
        return scores / float(count)
