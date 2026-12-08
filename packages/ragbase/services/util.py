from __future__ import annotations

import hashlib
import math
import re
import uuid
from collections import Counter

_ASCII_TOKEN = re.compile(r"[A-Za-z0-9_]+")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")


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


def _tokenize_cjk_bigram(raw: str) -> list[str]:
    """无 jieba 时：英文按词；中文按字 + 二元组（对齐官方 nocgo 桩思路）。"""
    out: list[str] = []
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch.isascii() and (ch.isalnum() or ch == "_"):
            m = _ASCII_TOKEN.match(raw, i)
            if m:
                out.append(m.group(0).lower())
                i = m.end()
                continue
        if "\u4e00" <= ch <= "\u9fff":
            m = _CJK_RUN.match(raw, i)
            if m:
                run = m.group(0)
                out.extend(list(run))
                out.extend(run[j : j + 2] for j in range(len(run) - 1))
                i = m.end()
                continue
        i += 1
    return out


def tokenize(text: str) -> list[str]:
    """中英混合分词：有 jieba 用搜索切分；否则字+二元组，避免整句粘成一词导致 BM25 全空。"""
    raw = text or ""
    if not raw.strip():
        return []
    try:
        import jieba  # type: ignore

        words = [w.strip() for w in jieba.cut_for_search(raw) if w and w.strip()]
        if words:
            # 专名可能被切碎：再补字级二元组，提高短专名重叠
            extra: list[str] = []
            for w in words:
                if any("\u4e00" <= ch <= "\u9fff" for ch in w) and len(w) >= 2:
                    extra.extend(w[j : j + 2] for j in range(len(w) - 1))
            return words + extra
    except Exception:
        pass
    return _tokenize_cjk_bigram(raw)


def expand_search_queries(query: str) -> list[str]:
    """检索查询改写：保留原句，并去掉常见问法尾巴，提高专名命中。"""
    q = (query or "").strip()
    if not q:
        return []
    variants = [q]
    for suffix in ("的职责是什么", "的职责有哪些", "的职责", "职责是什么", "是什么", "有哪些"):
        if q.endswith(suffix) and len(q) > len(suffix) + 1:
            head = q[: -len(suffix)].strip(" ：:，,")
            if head and head not in variants:
                variants.append(head)
    return variants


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
