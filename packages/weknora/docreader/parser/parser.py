"""对齐 WeKnora docreader/parser/parser.py 的 Parser 门面。"""

from __future__ import annotations

from typing import Any, Optional

from weknora.docreader.models import Document
from weknora.docreader.parser.registry import registry

_OLE_COMPOUND_FILE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def detect_effective_file_type(file_type: str, content: bytes) -> str:
    normalized = file_type.lower().lstrip(".")
    if normalized == "docx" and content.startswith(_OLE_COMPOUND_FILE_MAGIC):
        return "doc"
    return normalized


class Parser:
    def __init__(self):
        self.registry = registry

    def parse_file(
        self,
        file_name: str,
        file_type: str,
        content: bytes,
        parser_engine: Optional[str] = None,
        engine_overrides: Optional[dict[str, Any]] = None,
    ) -> Document:
        engine = parser_engine or ""
        overrides = engine_overrides or {}
        effective_file_type = detect_effective_file_type(file_type, content)
        cls = self.registry.get_parser_class(engine, effective_file_type)
        parser = cls(
            file_name=file_name,
            file_type=effective_file_type,
            **overrides,
        )
        return parser.parse(content)
