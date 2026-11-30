# -*- coding: utf-8 -*-
"""对齐 WeKnora docreader/parser/base_parser.py。"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Optional

from weknora.docreader.models import Document


class BaseParser(ABC):
    def __init__(
        self,
        file_name: str = "",
        file_type: Optional[str] = None,
        **kwargs,
    ):
        self.file_name = file_name
        self.file_type = file_type or os.path.splitext(file_name)[1].lstrip(".")
        self.kwargs = kwargs

    @abstractmethod
    def parse_into_text(self, content: bytes) -> Document: ...

    def parse(self, content: bytes) -> Document:
        return self.parse_into_text(content)
