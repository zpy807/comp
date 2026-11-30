"""对齐 WeKnora docreader/models/document.py。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class Chunk(BaseModel):
    content: str = Field(default="")
    seq: int = Field(default=0)
    start: int = Field(default=0)
    end: int = Field(default=0)
    images: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Document(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    content: str = Field(default="")
    images: dict[str, str] = Field(default_factory=dict)
    chunks: list[Chunk] = Field(default_factory=list)
    source_blocks: list[dict[str, Any]] = Field(default_factory=list)
