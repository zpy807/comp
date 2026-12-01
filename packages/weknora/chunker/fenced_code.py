"""Markdown 围栏代码块扫描（对齐 Go fenced_code.go）。"""

from __future__ import annotations


class MarkdownFence:
    """跟踪顶层 ``` / ~~~ 围栏；不解析列表/引用等容器块。"""

    def __init__(self) -> None:
        self.marker: str = ""
        self.length: int = 0

    def consume(self, line: str) -> tuple[bool, bool]:
        """返回 (是否在代码块内, 是否是开/闭围栏行)。"""
        inside = self.length > 0
        if line.endswith("\r"):
            line = line[:-1]
        indent = 0
        while indent < len(line) and line[indent] == " ":
            indent += 1
        if indent > 3 or indent == len(line):
            return inside, False
        line = line[indent:]
        marker = line[0]
        if marker not in ("`", "~"):
            return inside, False
        length = 0
        while length < len(line) and line[length] == marker:
            length += 1
        if length < 3:
            return inside, False
        rest = line[length:]
        if inside:
            if (
                marker == self.marker
                and length >= self.length
                and rest.strip(" \t") == ""
            ):
                self.marker = ""
                self.length = 0
                return True, True
            return True, False
        if marker == "`" and "`" in rest:
            return False, False
        self.marker = marker
        self.length = length
        return True, True
