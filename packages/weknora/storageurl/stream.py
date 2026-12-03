"""对照官方 storageurl/stream.go：SSE 分片 holdback + 流式改写。"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any

from weknora.storageurl.rewriter import Rewriter

_INCOMPLETE_REF_SUFFIX = re.compile(
    r'\b(?:resource|storage|local|minio|s3|cos|tos|oss|obs|ks3)://[^\s)\]>"]*$'
)
_INCOMPLETE_MD_IMAGE_SUFFIX = re.compile(r"!\[[^\]]*\]\([^)\s]*$")

MAX_INCOMPLETE_IMAGE_BYTES = 2048
MAX_HELD_BYTES = 4096

_SCHEMES = (
    "resource://",
    "storage://",
    "local://",
    "minio://",
    "s3://",
    "cos://",
    "tos://",
    "oss://",
    "obs://",
    "ks3://",
)


def FindIncompleteRef(s: str) -> int:
    m = _INCOMPLETE_REF_SUFFIX.search(s)
    return -1 if m is None else m.start()


def FindIncompleteMarkdownImage(s: str) -> int:
    url_idx = FindIncompleteRef(s)
    if url_idx >= 0:
        img_idx = s.rfind("![", 0, url_idx)
        if img_idx >= 0 and "](" in s[img_idx:url_idx]:
            return img_idx
    m = _INCOMPLETE_MD_IMAGE_SUFFIX.search(s)
    if m is None or len(s) - m.start() > MAX_INCOMPLETE_IMAGE_BYTES:
        return -1
    return m.start()


def _incomplete_scheme_suffix(s: str) -> int:
    for scheme in _SCHEMES:
        for n in range(min(len(s), len(scheme) - 1), 0, -1):
            start = len(s) - n
            if start > 0:
                b = s[start - 1]
                if b.isalnum() or b == "_":
                    continue
            if s.endswith(scheme[:n]):
                return start
    return -1


def HoldbackCutoff(chunk: str) -> int:
    cutoff = len(chunk)
    idx = FindIncompleteMarkdownImage(chunk)
    if 0 <= idx < cutoff:
        return idx
    idx = FindIncompleteRef(chunk)
    if 0 <= idx < cutoff:
        return idx
    idx = _incomplete_scheme_suffix(chunk)
    if 0 <= idx < cutoff:
        cutoff = idx
    return cutoff


def _rune_start(s: str, idx: int) -> int:
    # Python str 按码点切；这里只保证不越界
    if idx <= 0:
        return 0
    if idx >= len(s):
        return len(s)
    return idx


@dataclass
class Held:
    content: str
    meta: Any = None


class StreamRewriter:
    def __init__(self, rewriter: Rewriter | None) -> None:
        self.rewriter = rewriter
        self._lock = threading.Lock()
        self._held: dict[str, tuple[str, Any]] = {}

    def Enabled(self) -> bool:
        return self.rewriter is not None and self.rewriter.Enabled()

    def Rewriter(self) -> Rewriter | None:
        return self.rewriter

    def Push(
        self,
        key: str,
        chunk: str,
        *,
        flush: bool = False,
        meta: Any = None,
    ) -> str:
        if not self.Enabled():
            return chunk
        assert self.rewriter is not None
        with self._lock:
            pending = (self._held.get(key, ("", None))[0]) + chunk
            cutoff = len(pending) if flush else HoldbackCutoff(pending)
            if not flush and len(pending) - cutoff > MAX_HELD_BYTES:
                cutoff = _rune_start(pending, len(pending) - MAX_HELD_BYTES)
            emit = pending[:cutoff]
            remainder = pending[cutoff:]
            if remainder == "":
                self._held.pop(key, None)
            else:
                self._held[key] = (remainder, meta)
        return self.rewriter.String(emit)

    def FlushAll(self) -> dict[str, Held]:
        if not self.Enabled():
            return {}
        assert self.rewriter is not None
        with self._lock:
            items = dict(self._held)
            self._held.clear()
        out: dict[str, Held] = {}
        for key, (content, meta) in items.items():
            out[key] = Held(content=self.rewriter.String(content), meta=meta)
        return out


def NewStreamRewriter(rewriter: Rewriter | None) -> StreamRewriter:
    return StreamRewriter(rewriter)
