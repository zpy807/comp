"""对齐 WeKnora docreader/parser/registry.py 的 ParserEngineRegistry API。"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple, Type

from weknora.docreader.parser.base_parser import BaseParser
from weknora.docreader.parser.parsers_impl import (
    CsvParser,
    DocParser,
    Docx2Parser,
    EPUBParser,
    ExcelParser,
    HTMLParser,
    ImageParser,
    MarkdownParser,
    MarkitdownParser,
    MHTMLParser,
    PDFParser,
    PptxParser,
    TextParser,
    XMindParser,
)

BUILTIN_ENGINE = "builtin"

_DEFAULT_ENGINE_BY_TYPE = {
    "ppt": "markitdown",
    "pptx": "markitdown",
    "csv": "markitdown",
}


class ParserEngineRegistry:
    def __init__(self):
        self._engines: Dict[str, Dict[str, Type[BaseParser]]] = {}
        self._descriptions: Dict[str, str] = {}
        self._check_available: Dict[str, Callable[..., Tuple[bool, str]]] = {}
        self._unavailable_hint: Dict[str, str] = {}

    def register(
        self,
        name: str,
        file_types: Dict[str, Type[BaseParser]],
        description: str = "",
        check_available: Callable[..., Tuple[bool, str]] | None = None,
        unavailable_hint: str = "",
    ):
        self._engines[name] = file_types
        self._descriptions[name] = description
        if check_available is not None:
            self._check_available[name] = check_available
            self._unavailable_hint[name] = unavailable_hint

    def get_parser_class(self, engine: str, file_type: str) -> Type[BaseParser]:
        ft = file_type.lower().lstrip(".")
        if engine and engine in self._engines:
            cls = self._engines[engine].get(ft)
            if cls:
                return cls
        default_engine = _DEFAULT_ENGINE_BY_TYPE.get(ft)
        if default_engine:
            cls = self._engines.get(default_engine, {}).get(ft)
            if cls:
                return cls
        builtin = self._engines.get(BUILTIN_ENGINE, {})
        cls = builtin.get(ft)
        if cls:
            return cls
        supported = sorted(name for name, parsers in self._engines.items() if ft in parsers)
        engine_label = engine or BUILTIN_ENGINE
        if supported:
            raise ValueError(
                f"Unsupported file type {file_type!r} for engine {engine_label!r}. "
                f"Configure one of: {', '.join(supported)}"
            )
        raise ValueError(f"Unsupported file type: {file_type}")

    def list_engines(self, overrides: Optional[Dict[str, str]] = None) -> List[Dict]:
        result = []
        for name, parsers in self._engines.items():
            available = True
            unavailable_reason = ""
            check = self._check_available.get(name)
            if check is not None:
                try:
                    available, unavailable_reason = check(overrides)
                except Exception as e:  # noqa: BLE001
                    available = False
                    unavailable_reason = str(e) or self._unavailable_hint.get(name, "")
            if not available and not unavailable_reason:
                unavailable_reason = self._unavailable_hint.get(name, "不可用")
            result.append(
                {
                    "name": name,
                    "description": self._descriptions.get(name, ""),
                    "file_types": sorted(parsers.keys()),
                    "available": available,
                    "unavailable_reason": unavailable_reason,
                }
            )
        return result

    def get_engine_names(self) -> List[str]:
        return list(self._engines.keys())


def _markitdown_available(overrides=None) -> Tuple[bool, str]:
    try:
        import markitdown  # noqa: F401

        return True, ""
    except ImportError:
        return True, ""  # 有回退实现，仍标可用


def _build_default_registry() -> ParserEngineRegistry:
    reg = ParserEngineRegistry()
    _image_types = {
        ext: ImageParser for ext in ("jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp")
    }
    reg.register(
        BUILTIN_ENGINE,
        {
            "txt": TextParser,
            "docx": Docx2Parser,
            "doc": DocParser,
            "pdf": PDFParser,
            "md": MarkdownParser,
            "markdown": MarkdownParser,
            "xlsx": ExcelParser,
            "xls": ExcelParser,
            "pptx": MarkitdownParser,
            "ppt": MarkitdownParser,
            "epub": EPUBParser,
            "html": HTMLParser,
            "htm": HTMLParser,
            "mhtml": MHTMLParser,
            "xmind": XMindParser,
            **_image_types,
        },
        description="内置解析引擎",
    )
    reg.register(
        "markitdown",
        {
            "md": MarkitdownParser,
            "markdown": MarkitdownParser,
            "pdf": MarkitdownParser,
            "docx": MarkitdownParser,
            "doc": MarkitdownParser,
            "pptx": MarkitdownParser,
            "ppt": MarkitdownParser,
            "xlsx": MarkitdownParser,
            "xls": MarkitdownParser,
            "csv": MarkitdownParser,
            "txt": MarkitdownParser,
        },
        description="MarkItDown 解析引擎（微软 MarkItDown 库）",
        check_available=_markitdown_available,
    )
    return reg


registry = _build_default_registry()
