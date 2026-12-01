"""从 WeKnora/docreader 原样迁入 packages/weknora/docreader，仅改包名。"""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(r"D:\project\WeKnora\docreader")
DST = Path(r"D:\project\comp\packages\weknora\docreader")


def rewrite(text: str) -> str:
    text = re.sub(r"^from docreader\.", "from weknora.docreader.", text, flags=re.M)
    text = re.sub(r"^import docreader\.", "import weknora.docreader.", text, flags=re.M)
    text = re.sub(r"\bfrom docreader ", "from weknora.docreader ", text)
    text = re.sub(r"\bimport docreader\b", "import weknora.docreader", text)
    return text


def copy_tree(rel: str) -> int:
    sdir = SRC / rel
    ddir = DST / rel
    n = 0
    for p in sdir.rglob("*.py"):
        out = ddir / p.relative_to(sdir)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rewrite(p.read_text(encoding="utf-8")), encoding="utf-8")
        print("copied", rel, p.relative_to(sdir))
        n += 1
    return n


def main() -> None:
    total = 0
    for rel in ("parser", "utils", "models", "splitter"):
        if (SRC / rel).exists():
            total += copy_tree(rel)
    for name in ("config.py", "__init__.py"):
        p = SRC / name
        if p.is_file():
            (DST / name).write_text(rewrite(p.read_text(encoding="utf-8")), encoding="utf-8")
            print("copied", name)
            total += 1
    # 其它可能被引用的顶层模块
    for p in SRC.glob("*.py"):
        if p.name in {"config.py", "__init__.py", "main.py", "auth.py"}:
            continue
        out = DST / p.name
        out.write_text(rewrite(p.read_text(encoding="utf-8")), encoding="utf-8")
        print("copied top", p.name)
        total += 1
    print("total", total)


if __name__ == "__main__":
    main()
