"""把 OCR 输出里的 HTML <table> 尽量转成 GFM 表格（对齐 Go NormalizeHTMLTables）。"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_TABLE_BLOCK = re.compile(r"(?is)<table\b[^>]*>.*?</table>")
_FENCED = re.compile(r"(?s)(?:```|~~~)[^\n]*\n.*?(?:```|~~~)")
_SPAN_ATTR = re.compile(r"""(?i)\b(?:row|col)span\s*=\s*["']?(?:[2-9]|\d{2,})""")
_TR_OPEN = re.compile(r"(?i)<tr\b")
_MD_SEP = re.compile(r"(?m)^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_LAYOUT_ATTRS = {"style", "class", "align", "valign", "width", "height", "bgcolor"}


def normalize_html_tables(md: str) -> str:
    if not md or "<table" not in md.lower():
        return md
    locs = list(_TABLE_BLOCK.finditer(md))
    if not locs:
        return md
    fences = [m.span() for m in _FENCED.finditer(md)]
    out: list[str] = []
    last = 0
    for m in locs:
        start, end = m.span()
        out.append(md[last:start])
        block = m.group(0)
        if _inside(start, fences):
            out.append(block)
            last = end
            continue
        buf = "".join(out).rstrip("\n")
        out = [buf, "\n\n", _normalize_one(block)]
        last = end
        while last < len(md) and md[last] == "\n":
            last += 1
        out.append("\n\n")
    out.append(md[last:])
    return "".join(out)


def _inside(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


def _normalize_one(block: str) -> str:
    fallback = lambda: _split_rows(_strip_layout_attrs(block))  # noqa: E731
    if _SPAN_ATTR.search(block):
        return fallback()
    converted = _to_gfm(block)
    if not converted or not _MD_SEP.search(converted):
        return fallback()
    from ragbase.docparser.markdown_images import unescape_markdown_image_syntax

    return unescape_markdown_image_syntax(converted.strip())


def _to_gfm(block: str) -> str:
    try:
        from markdownify import markdownify as md
    except ImportError:
        return ""
    try:
        text = md(block, heading_style="ATX", strip=["script", "style"])
    except Exception:
        return ""
    return (text or "").strip()


def _strip_layout_attrs(fragment: str) -> str:
    class _Stripper(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=False)
            self.parts: list[str] = []

        def handle_starttag(self, tag, attrs):
            kept = [(k, v) for k, v in attrs if k.lower() not in _LAYOUT_ATTRS]
            self.parts.append(self._tag(tag, kept, self_closing=False))

        def handle_startendtag(self, tag, attrs):
            kept = [(k, v) for k, v in attrs if k.lower() not in _LAYOUT_ATTRS]
            self.parts.append(self._tag(tag, kept, self_closing=True))

        def handle_endtag(self, tag):
            self.parts.append(f"</{tag}>")

        def handle_data(self, data):
            self.parts.append(data)

        def handle_entityref(self, name):
            self.parts.append(f"&{name};")

        def handle_charref(self, name):
            self.parts.append(f"&#{name};")

        def handle_comment(self, data):
            self.parts.append(f"<!--{data}-->")

        @staticmethod
        def _tag(tag: str, attrs, *, self_closing: bool) -> str:
            bits = [f"<{tag}"]
            for k, v in attrs:
                if v is None:
                    bits.append(f" {k}")
                else:
                    bits.append(f' {k}="{v}"')
            bits.append(" />" if self_closing else ">")
            return "".join(bits)

    p = _Stripper()
    try:
        p.feed(fragment)
        p.close()
        return "".join(p.parts)
    except Exception:
        return fragment


def _split_rows(block: str) -> str:
    locs = list(_TR_OPEN.finditer(block))
    if not locs:
        return block.strip()
    parts: list[str] = []
    last = 0
    for m in locs:
        parts.append(block[last : m.start()])
        if m.start() == 0 or block[m.start() - 1] != "\n":
            parts.append("\n")
        parts.append(block[m.start() : m.end()])
        last = m.end()
    parts.append(block[last:])
    return "".join(parts).strip()
