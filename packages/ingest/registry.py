from __future__ import annotations

"""解析器注册表：能力形态对齐 WeKnora docreader/parser/registry.py。

参考本地源码：D:\\project\\WeKnora\\docreader\\parser\\
自行实现，不整文件拷贝。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class ParsedDocument:
    """对齐 WeKnora Document：正文 + 可选图片引用。"""

    content: str
    images: dict[str, str] = field(default_factory=dict)


class BaseParser(ABC):
    def __init__(self, file_name: str = "", file_type: str | None = None, **kwargs):
        self.file_name = file_name
        self.file_type = (file_type or Path(file_name).suffix.lstrip(".")).lower()

    @abstractmethod
    def parse_into_text(self, content: bytes) -> ParsedDocument: ...

    def parse(self, content: bytes) -> ParsedDocument:
        return self.parse_into_text(content)


class TextParser(BaseParser):
    def parse_into_text(self, content: bytes) -> ParsedDocument:
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                return ParsedDocument(content=content.decode(enc))
            except UnicodeDecodeError:
                continue
        return ParsedDocument(content=content.decode("utf-8", errors="replace"))


class CsvAsTextParser(BaseParser):
    def parse_into_text(self, content: bytes) -> ParsedDocument:
        return TextParser(self.file_name, "csv").parse_into_text(content)


class DocxParser(BaseParser):
    def parse_into_text(self, content: bytes) -> ParsedDocument:
        try:
            import io

            from docx import Document  # type: ignore
        except ImportError as exc:
            raise RuntimeError("python-docx 未安装，无法解析 docx") from exc
        doc = Document(io.BytesIO(content))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                parts.append(" | ".join(cells))
        return ParsedDocument(content="\n".join(parts))


class PdfParser(BaseParser):
    def parse_into_text(self, content: bytes) -> ParsedDocument:
        try:
            import io

            from pypdf import PdfReader  # type: ignore
        except ImportError as exc:
            raise RuntimeError("pypdf 未安装，无法解析 pdf") from exc
        reader = PdfReader(io.BytesIO(content))
        pages = []
        for i, page in enumerate(reader.pages):
            pages.append(f"## page {i + 1}\n{page.extract_text() or ''}")
        return ParsedDocument(content="\n\n".join(pages))


class PptxParser(BaseParser):
    """PPTX：对齐 WeKnora 对 ppt/pptx 的支持面（其默认走 markitdown；此处用 python-pptx）。"""

    def parse_into_text(self, content: bytes) -> ParsedDocument:
        try:
            import io

            from pptx import Presentation  # type: ignore
        except ImportError as exc:
            raise RuntimeError("python-pptx 未安装，无法解析 pptx") from exc
        prs = Presentation(io.BytesIO(content))
        parts: list[str] = []
        for idx, slide in enumerate(prs.slides, start=1):
            texts = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    texts.append(shape.text.strip())
            if texts:
                parts.append(f"## slide {idx}\n" + "\n".join(texts))
        return ParsedDocument(content="\n\n".join(parts))


# WeKnora: 某类型在 builtin 不支持时的默认引擎
_DEFAULT_ENGINE_BY_TYPE = {
    "ppt": "office",
    "pptx": "office",
}


class ParserEngineRegistry:
    """多引擎注册：builtin / office；解析失败可探测可用性。"""

    def __init__(self) -> None:
        self._engines: dict[str, dict[str, type[BaseParser]]] = {}
        self._check: dict[str, Callable[[], tuple[bool, str]]] = {}
        self.register(
            "builtin",
            {
                "txt": TextParser,
                "md": TextParser,
                "markdown": TextParser,
                "csv": CsvAsTextParser,
                "docx": DocxParser,
                "pdf": PdfParser,
            },
            description="内置文本/Office/PDF",
        )
        self.register(
            "office",
            {
                "docx": DocxParser,
                "pptx": PptxParser,
                "ppt": PptxParser,
                "pdf": PdfParser,
            },
            description="Office 增强（含 PPTX）",
            check_available=lambda: self._office_available(),
        )

    @staticmethod
    def _office_available() -> tuple[bool, str]:
        try:
            import pptx  # noqa: F401

            return True, ""
        except ImportError:
            return False, "缺少 python-pptx"

    def register(
        self,
        name: str,
        file_types: dict[str, type[BaseParser]],
        description: str = "",
        check_available: Callable[[], tuple[bool, str]] | None = None,
    ) -> None:
        self._engines[name] = {k.lower().lstrip("."): v for k, v in file_types.items()}
        if check_available:
            self._check[name] = check_available

    def get_parser_class(self, engine: str, file_type: str) -> type[BaseParser]:
        ft = file_type.lower().lstrip(".")
        if engine and engine in self._engines and ft in self._engines[engine]:
            return self._engines[engine][ft]
        default_engine = _DEFAULT_ENGINE_BY_TYPE.get(ft)
        if default_engine and ft in self._engines.get(default_engine, {}):
            return self._engines[default_engine][ft]
        builtin = self._engines.get("builtin", {})
        if ft in builtin:
            return builtin[ft]
        raise ValueError(f"no parser for type={ft} engine={engine or 'auto'}")

    def parse_bytes(
        self, content: bytes, file_name: str = "", file_type: str = "", engine: str = ""
    ) -> ParsedDocument:
        ext = (file_type or Path(file_name).suffix).lower().lstrip(".")
        cls = self.get_parser_class(engine, ext)
        return cls(file_name=file_name, file_type=ext).parse(content)

    def parse_file(self, path: Path, hint_ext: str = "", engine: str = "") -> str:
        doc = self.parse_bytes(path.read_bytes(), file_name=path.name, file_type=hint_ext or path.suffix, engine=engine)
        return doc.content

    def supported(self) -> list[str]:
        types: set[str] = set()
        for eng in self._engines.values():
            types.update(eng.keys())
        return sorted(types)


# 兼容旧名
ParserRegistry = ParserEngineRegistry
