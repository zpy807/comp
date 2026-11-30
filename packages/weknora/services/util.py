from __future__ import annotations

import hashlib
import math
import re
import uuid
from collections import Counter

_TOKEN = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)


def new_id() -> str:
    return str(uuid.uuid4())


def bag_embedding(text: str, dim: int = 64) -> list[float]:
    vec = [0.0] * dim
    for ch in (text or "").lower():
        vec[hash(ch) % dim] += 1.0
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return [x / norm for x in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text or "")]


def bm25_scores(query: str, docs: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    q_terms = tokenize(query)
    if not q_terms or not docs:
        return [0.0] * len(docs)
    tokenized = [tokenize(d) for d in docs]
    n = len(tokenized)
    avgdl = sum(len(t) for t in tokenized) / n
    df: Counter[str] = Counter()
    for toks in tokenized:
        for term in set(toks):
            df[term] += 1
    scores = []
    for toks in tokenized:
        tf = Counter(toks)
        dl = len(toks) or 1
        s = 0.0
        for term in q_terms:
            if term not in tf:
                continue
            n_q = df.get(term, 0) or 1
            idf = math.log(1 + (n - n_q + 0.5) / (n_q + 0.5))
            freq = tf[term]
            s += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * dl / avgdl))
        scores.append(s)
    return scores


def rrf(rank_lists: list[list[str]], k: int = 60) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranks in rank_lists:
        for i, cid in enumerate(ranks):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + i + 1)
    return scores


def split_text(text: str, size: int = 400, overlap: int = 40) -> list[tuple[int, int, str]]:
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    out: list[tuple[int, int, str]] = []
    i = 0
    n = len(text)
    while i < n:
        j = min(i + size, n)
        out.append((i, j, text[i:j]))
        if j >= n:
            break
        i = max(j - overlap, i + 1)
    return out


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
