"""ROUGE 底层：n-gram / LCS，对齐 rouge_score.go。"""

from __future__ import annotations

from weknora.evaluation.metric.common import split_into_words


class Ngrams:
    def __init__(self, exclusive: bool):
        self.ngrams: dict[str, int] = {}
        self.exclusive = exclusive

    def add(self, o: str) -> None:
        if self.exclusive:
            self.ngrams[o] = 1
        else:
            self.ngrams[o] = self.ngrams.get(o, 0) + 1

    def __len__(self) -> int:
        return len(self.ngrams)

    def intersection(self, other: "Ngrams") -> "Ngrams":
        out = Ngrams(self.exclusive)
        for k in self.ngrams:
            if k in other.ngrams:
                out.add(k)
        return out

    def batch_add(self, items: list[str]) -> None:
        for v in items:
            self.add(v)

    def union(self, *others: "Ngrams") -> "Ngrams":
        out = Ngrams(self.exclusive)
        for k in self.ngrams:
            out.add(k)
        for other in others:
            for k in other.ngrams:
                out.add(k)
        return out


def get_ngrams(n: int, text: list[str], exclusive: bool) -> Ngrams:
    s = Ngrams(exclusive)
    for i in range(0, len(text) - n + 1):
        s.add(" ".join(text[i : i + n]))
    return s


def get_word_ngrams(n: int, sentences: list[str], exclusive: bool) -> Ngrams:
    return get_ngrams(n, split_into_words(sentences), exclusive)


def lcs_table(x: list[str], y: list[str]) -> list[list[int]]:
    n, m = len(x), len(y)
    table = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if x[i - 1] == y[j - 1]:
                table[i][j] = table[i - 1][j - 1] + 1
            else:
                table[i][j] = max(table[i - 1][j], table[i][j - 1])
    return table


def recon_lcs(x: list[str], y: list[str], exclusive: bool) -> Ngrams:
    table = lcs_table(x, y)

    def _recon(i: int, j: int) -> list[str]:
        if i == 0 or j == 0:
            return []
        if x[i - 1] == y[j - 1]:
            return _recon(i - 1, j - 1) + [x[i - 1]]
        if table[i - 1][j] > table[i][j - 1]:
            return _recon(i - 1, j)
        return _recon(i, j - 1)

    ngram = Ngrams(exclusive)
    for word in _recon(len(x), len(y)):
        ngram.add(word)
    return ngram


def calculate_rouge_n(
    evaluated_count: int, reference_count: int, overlapping_count: int
) -> dict[str, float]:
    p = (
        float(overlapping_count) / float(evaluated_count)
        if evaluated_count
        else 0.0
    )
    r = (
        float(overlapping_count) / float(reference_count)
        if reference_count
        else 0.0
    )
    f = 2.0 * ((p * r) / (p + r + 1e-8))
    return {"p": p, "r": r, "f": f}


def rouge_n(
    evaluated_sentences: list[str],
    reference_sentences: list[str],
    n: int,
    *,
    exclusive: bool,
    raw_results: bool = False,
) -> dict[str, float]:
    evaluated = get_word_ngrams(n, evaluated_sentences, exclusive)
    reference = get_word_ngrams(n, reference_sentences, exclusive)
    overlap = evaluated.intersection(reference)
    if raw_results:
        return {
            "hyp": float(len(evaluated)),
            "ref": float(len(reference)),
            "overlap": float(len(overlap)),
        }
    return calculate_rouge_n(len(evaluated), len(reference), len(overlap))


def union_lcs(
    evaluated_sentences: list[str],
    reference_sentence: str,
    prev_union: Ngrams | None,
    exclusive: bool,
) -> tuple[int, Ngrams]:
    if prev_union is None:
        prev_union = Ngrams(exclusive)
    lcs_union = prev_union
    prev_count = len(prev_union.ngrams)
    reference_words = split_into_words([reference_sentence])
    for eval_s in evaluated_sentences:
        evaluated_words = split_into_words([eval_s])
        lcs = recon_lcs(reference_words, evaluated_words, exclusive)
        lcs_union = lcs_union.union(lcs)
    new_lcs_count = len(lcs_union) - prev_count
    return new_lcs_count, lcs_union


def rouge_l_summary_level(
    evaluated_sentences: list[str],
    reference_sentences: list[str],
    *,
    exclusive: bool,
    raw_results: bool = False,
) -> dict[str, float]:
    reference_ngrams = Ngrams(exclusive)
    reference_ngrams.batch_add(split_into_words(reference_sentences))
    m = len(reference_ngrams)

    evaluated_ngrams = Ngrams(exclusive)
    evaluated_ngrams.batch_add(split_into_words(evaluated_sentences))
    n = len(evaluated_ngrams)

    union_lcs_sum = 0
    union = Ngrams(exclusive)
    for ref_s in reference_sentences:
        lcs_count, union = union_lcs(evaluated_sentences, ref_s, union, exclusive)
        union_lcs_sum += lcs_count

    llcs = union_lcs_sum
    r_lcs = float(llcs) / float(m) if m else 0.0
    p_lcs = float(llcs) / float(n) if n else 0.0
    f_lcs = 2.0 * ((p_lcs * r_lcs) / (p_lcs + r_lcs + 1e-8))
    if raw_results:
        return {"hyp": float(n), "ref": float(m), "overlap": float(llcs)}
    return {"f": f_lcs, "p": p_lcs, "r": r_lcs}
