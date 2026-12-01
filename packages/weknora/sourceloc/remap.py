"""改写后的 Markdown 重新瞄准 source blocks（对齐 Go sourceloc/remap.go）。"""

from __future__ import annotations

from bisect import bisect_left

from weknora.sourceloc.align import align, normalize_markdown
from weknora.sourceloc.types import Unit


class Remapper:
    """旧文本偏移 → 新文本偏移（已弃用路径；正式用 remap_blocks）。"""

    def __init__(self, old_text: str, new_text: str):
        old_keys, old_starts, old_len = split_lines(old_text)
        new_keys, new_starts, new_len = split_lines(new_text)
        self.old_starts = old_starts
        self.new_starts = new_starts
        self.old_len = old_len
        self.new_len = new_len
        self.pair = match_lines(old_keys, new_keys)

    def map(self, pos: int) -> int:
        if pos <= 0:
            return 0
        if pos >= self.old_len:
            return self.new_len
        i = bisect_left(self.old_starts, pos + 1) - 1
        j = self.pair[i]
        if j >= 0:
            line_len = self._line_len(self.new_starts, self.new_len, j)
            return self.new_starts[j] + min(pos - self.old_starts[i], line_len)
        lo = i
        while lo > 0 and self.pair[lo - 1] < 0:
            lo -= 1
        hi = i
        while hi + 1 < len(self.pair) and self.pair[hi + 1] < 0:
            hi += 1
        new_lo, new_hi = 0, len(self.new_starts) - 1
        if lo > 0:
            new_lo = self.pair[lo - 1] + 1
        if hi + 1 < len(self.pair):
            new_hi = self.pair[hi + 1] - 1
        if new_hi - new_lo == hi - lo:
            j2 = new_lo + (i - lo)
            old_line = self._line_len(self.old_starts, self.old_len, i)
            new_line = self._line_len(self.new_starts, self.new_len, j2)
            within = pos - self.old_starts[i]
            if within >= old_line:
                return self.new_starts[j2] + new_line
            if old_line == 0:
                return self.new_starts[j2]
            return self.new_starts[j2] + within * new_line // old_line
        old_a = self.old_starts[lo]
        old_b = self.old_len
        if hi + 1 < len(self.old_starts):
            old_b = self.old_starts[hi + 1]
        new_a = 0
        if lo > 0:
            prev = self.pair[lo - 1]
            new_a = self.new_starts[prev] + self._line_len(self.new_starts, self.new_len, prev) + 1
        new_b = self.new_len
        if hi + 1 < len(self.pair):
            new_b = self.new_starts[self.pair[hi + 1]]
        new_a = min(new_a, new_b)
        if old_b <= old_a:
            return new_a
        return new_a + (pos - old_a) * (new_b - new_a) // (old_b - old_a)

    def _line_len(self, starts: list[int], total: int, j: int) -> int:
        end = total
        if j + 1 < len(starts):
            end = starts[j + 1] - 1
        return max(end - starts[j], 0)


def remap_blocks(blocks: list[dict], old_text: str, new_text: str) -> list[dict]:
    if not blocks or old_text == new_text:
        return list(blocks)
    old_runes = list(old_text)
    units: list[Unit] = []
    for b in blocks:
        start, end = int(b.get("start") or 0), int(b.get("end") or 0)
        if start < 0 or end > len(old_runes) or end <= start:
            continue
        text = normalize_markdown("".join(old_runes[start:end])).text
        units.append(Unit(text=text, locator=dict(b.get("locator") or {})))
    return align(new_text, units)


def split_lines(text: str) -> tuple[list[str], list[int], int]:
    keys: list[str] = []
    starts: list[int] = []
    pos = 0
    while True:
        idx = text.find("\n")
        if idx >= 0:
            line = text[:idx]
        else:
            line = text
        keys.append(line[:-1] if line.endswith("\r") else line)
        starts.append(pos)
        pos += len(line)
        if idx < 0:
            break
        pos += 1
        text = text[idx + 1 :]
    return keys, starts, pos


def match_lines(a: list[str], b: list[str]) -> list[int]:
    pair = [-1] * len(a)
    count_a: dict[str, int] = {}
    for k in a:
        count_a[k] = count_a.get(k, 0) + 1
    count_b: dict[str, int] = {}
    index_b: dict[str, int] = {}
    for j, k in enumerate(b):
        count_b[k] = count_b.get(k, 0) + 1
        index_b[k] = j
    cand_a: list[int] = []
    cand_b: list[int] = []
    for i, k in enumerate(a):
        if count_a[k] == 1 and count_b.get(k) == 1:
            cand_a.append(i)
            cand_b.append(index_b[k])
    anchors = longest_increasing(cand_b)
    prev_a, prev_b = 0, 0
    for idx in anchors:
        ai, bj = cand_a[idx], cand_b[idx]
        fill_gap(a, b, pair, prev_a, ai, prev_b, bj)
        pair[ai] = bj
        prev_a, prev_b = ai + 1, bj + 1
    fill_gap(a, b, pair, prev_a, len(a), prev_b, len(b))
    return pair


def fill_gap(a: list[str], b: list[str], pair: list[int], a0: int, a1: int, b0: int, b1: int) -> None:
    while a0 < a1 and b0 < b1 and a[a0] == b[b0]:
        pair[a0] = b0
        a0 += 1
        b0 += 1
    while a0 < a1 and b0 < b1 and a[a1 - 1] == b[b1 - 1]:
        pair[a1 - 1] = b1 - 1
        a1 -= 1
        b1 -= 1


def longest_increasing(seq: list[int]) -> list[int]:
    if not seq:
        return []
    tails: list[int] = []
    prev = [-1] * len(seq)
    for i, v in enumerate(seq):
        lo, hi = 0, len(tails)
        while lo < hi:
            mid = (lo + hi) // 2
            if seq[tails[mid]] >= v:
                hi = mid
            else:
                lo = mid + 1
        k = lo
        prev[i] = tails[k - 1] if k > 0 else -1
        if k == len(tails):
            tails.append(i)
        else:
            tails[k] = i
    out = [0] * len(tails)
    k = tails[-1]
    for i in range(len(tails) - 1, -1, -1):
        out[i] = k
        k = prev[k]
    return out
