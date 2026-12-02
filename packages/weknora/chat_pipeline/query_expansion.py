"""对照 chat_pipeline/query_expansion.go：本地改写检索词（无 LLM）。"""

from __future__ import annotations

import re

_STOPWORDS = {
    "的",
    "是",
    "在",
    "了",
    "和",
    "与",
    "或",
    "a",
    "an",
    "the",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "have",
    "has",
    "had",
    "do",
    "does",
    "did",
    "will",
    "would",
    "could",
    "should",
    "may",
    "might",
    "must",
    "can",
    "to",
    "of",
    "in",
    "for",
    "on",
    "with",
    "at",
    "by",
    "from",
    "as",
    "into",
    "through",
    "about",
    "what",
    "how",
    "why",
    "when",
    "where",
    "which",
    "who",
    "whom",
    "whose",
}

_QUESTION_WORDS = re.compile(
    r"^(什么是|什么|如何|怎么|怎样|为什么|为何|哪个|哪些|谁|何时|何地|请问|请告诉我|帮我|我想知道|我想了解)"
)
_QUOTED = re.compile(r"""["'"「」『』]([^"'"「」『』]+)["'"「」『』]""")
_DELIMS = re.compile(r"[,，;；、。！？!?\s]+")


def _tokenize(text: str) -> list[str]:
    try:
        from weknora.searchutil.textutil import tokenize_simple

        return list(tokenize_simple(text) or [])
    except Exception:
        return [t for t in re.split(r"\s+", text) if t]


def extract_keywords(text: str) -> list[str]:
    out: list[str] = []
    for w in _tokenize(text):
        lower = w.lower()
        if lower in _STOPWORDS:
            continue
        if len(w) <= 1:
            continue
        out.append(w)
    return out


def expand_queries(rewrite_query: str, original_query: str = "") -> list[str]:
    """对照 expandQueries：最多 5 个本地变体。"""
    query = (rewrite_query or "").strip()
    if not query:
        return []
    expansions: list[str] = []
    seen = {query.lower()}
    oq = (original_query or "").strip().lower()
    if oq:
        seen.add(oq)

    def add_if_new(s: str) -> None:
        s = (s or "").strip()
        if not s or len(s) < 3:
            return
        key = s.lower()
        if key in seen:
            return
        seen.add(key)
        expansions.append(s)

    keywords = extract_keywords(query)
    if len(keywords) >= 2:
        add_if_new(" ".join(keywords))

    for m in _QUOTED.finditer(query):
        phrase = (m.group(1) or "").strip()
        if len(phrase) > 2:
            add_if_new(phrase)

    for seg in _DELIMS.split(query):
        seg = (seg or "").strip()
        if len(seg) > 5:
            add_if_new(seg)

    cleaned = _QUESTION_WORDS.sub("", query).strip()
    if cleaned != query:
        add_if_new(cleaned)

    return expansions[:5]
