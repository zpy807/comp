"""BLEU：对齐 NLTK 风格实现（含零精度直接返回 0、可选 add-one 平滑）。"""

from __future__ import annotations

import json
import math
from typing import Sequence

from weknora.evaluation.metric.common import split_into_words, split_sentences
from weknora.evaluation.types import MetricInput

BLEU1Gram: list[float] = [1.0, 0.0, 0.0, 0.0]
BLEU2Gram: list[float] = [0.5, 0.5, 0.0, 0.0]
BLEU3Gram: list[float] = [0.33, 0.33, 0.33, 0.0]
BLEU4Gram: list[float] = [0.25, 0.25, 0.25, 0.25]


class BLEUMetric:
    def __init__(self, smoothing: bool, weights: Sequence[float]):
        self.smoothing = smoothing
        self.weights = list(weights)

    def compute(self, metric_input: MetricInput) -> float:
        candidate = split_into_words(split_sentences(metric_input.generated_texts))
        references = [split_into_words(split_sentences(metric_input.generated_gt))]
        candidate = [t.lower() for t in candidate]
        references = [[t.lower() for t in ref] for ref in references]

        ps = [
            self._modified_precision(candidate, references, i + 1)
            for i in range(len(self.weights))
        ]
        s = 0.0
        overlap = 0
        for w, pn in zip(self.weights, ps):
            # 未开平滑时，任一权重大于 0 的精度为 0 → 整分直接 0
            if (not self.smoothing) and w > 0 and pn == 0:
                return 0.0
            if pn > 0.0:
                overlap += 1
                s += w * math.log(pn)
        if overlap == 0:
            return 0.0
        bp = self._brevity_penalty(candidate, references)
        return bp * math.exp(s)

    def _get_nphrase(self, sentence: list[str], n: int) -> list[list[str]]:
        return [sentence[i : i + n] for i in range(len(sentence) - n + 1)]

    def _count_nphrase(self, nphrase: list[list[str]]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for gram in nphrase:
            key = json.dumps(gram, ensure_ascii=False)
            counts[key] = counts.get(key, 0) + 1
        return counts

    def _modified_precision(
        self,
        candidate: list[str],
        references: list[list[str]],
        n: int,
    ) -> float:
        nphrase = self._get_nphrase(candidate, n)
        if not nphrase:
            return 0.0
        counts = self._count_nphrase(nphrase)
        if not counts:
            return 0.0

        max_counts: dict[str, int] = {}
        for ref in references:
            ref_counts = self._count_nphrase(self._get_nphrase(ref, n))
            for ngram in counts:
                v = ref_counts.get(ngram, 0)
                if ngram not in max_counts or v > max_counts[ngram]:
                    max_counts[ngram] = v

        clipped = {ng: min(c, max_counts.get(ng, 0)) for ng, c in counts.items()}
        smooth = 1.0 if self.smoothing else 0.0
        return (float(sum(clipped.values())) + smooth) / (
            float(sum(counts.values())) + smooth
        )

    def _brevity_penalty(
        self, candidate: list[str], references: list[list[str]]
    ) -> float:
        c = len(candidate)
        if c == 0:
            return 0.0
        ref_lens = [len(r) for r in references]
        min_diff_ind = 0
        min_diff = -1
        for i, rl in enumerate(ref_lens):
            diff = abs(rl - c)
            if min_diff == -1 or diff < min_diff:
                min_diff_ind = i
                min_diff = diff
        r = ref_lens[min_diff_ind]
        if c > r:
            return 1.0
        return math.exp(1.0 - float(r) / float(c))
