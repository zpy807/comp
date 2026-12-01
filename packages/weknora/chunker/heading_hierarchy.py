"""标题栈：压入 N 级标题会弹出所有 ≥N 的层（对齐 Go heading_hierarchy.go）。"""

from __future__ import annotations

from weknora.chunker.patterns import MarkdownHeadingPattern


class HeadingHierarchy:
    def __init__(self) -> None:
        self.stack: list[str] = [""] * 6
        self.depth: int = 0

    def Observe(self, line: str) -> tuple[int, str]:
        m = MarkdownHeadingPattern.match(line)
        if not m:
            return 0, ""
        level = len(m.group(1))
        if level < 1 or level > 6:
            return 0, ""
        heading = m.group(2).strip()
        self.stack[level - 1] = heading
        for i in range(level, 6):
            self.stack[i] = ""
        if level > self.depth:
            self.depth = level
        else:
            self.depth = 0
            for i in range(6):
                if self.stack[i]:
                    self.depth = i + 1
        return level, heading

    def Breadcrumb(self) -> str:
        if self.depth == 0:
            return ""
        parts = [self.stack[i] for i in range(self.depth) if self.stack[i]]
        return " > ".join(parts)

    def BreadcrumbWithHashes(self) -> str:
        if self.depth == 0:
            return ""
        lines: list[str] = []
        for i in range(self.depth):
            if not self.stack[i]:
                continue
            lines.append("#" * (i + 1) + " " + self.stack[i])
        return "\n".join(lines)

    def Depth(self) -> int:
        return self.depth

    def Reset(self) -> None:
        self.stack = [""] * 6
        self.depth = 0

    def copy(self) -> "HeadingHierarchy":
        h = HeadingHierarchy()
        h.stack = list(self.stack)
        h.depth = self.depth
        return h


def NewHeadingHierarchy() -> HeadingHierarchy:
    return HeadingHierarchy()
