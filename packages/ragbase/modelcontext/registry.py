"""对照 modelcontext/registry.go：请求级 Registry 门面。"""

from __future__ import annotations

from typing import Any

from ragbase.modelcontext.citations import (
    MCP_ROUTING_PROTOCOL_PROMPT,
    RESOURCE_HANDLE_PROTOCOL_PROMPT,
    SourceRegistry,
)
from ragbase.modelcontext.leaks import find_uuid_leaks


class Registry:
    def __init__(self, citations_enabled: bool = True):
        self.sources = SourceRegistry(citations_enabled=bool(citations_enabled))

    def ProtocolPrompt(self) -> str:
        return (
            self.sources.ProtocolPrompt()
            + RESOURCE_HANDLE_PROTOCOL_PROMPT
            + MCP_ROUTING_PROTOCOL_PROMPT
        )

    def RegisterSearchResults(self, results: list[dict[str, Any]] | None) -> None:
        for hit in results or []:
            if not isinstance(hit, dict):
                continue
            title = str(
                hit.get("knowledge_title")
                or hit.get("knowledge_filename")
                or hit.get("title")
                or ""
            )
            self.sources.register_chunk(
                chunk_id=str(hit.get("id") or hit.get("chunk_id") or ""),
                knowledge_id=str(hit.get("knowledge_id") or ""),
                knowledge_base_id=str(hit.get("knowledge_base_id") or ""),
                document_title=title,
                evidence=True,
            )
            kid = str(hit.get("knowledge_id") or "")
            if kid:
                self.sources.register_document(kid)
            kbid = str(hit.get("knowledge_base_id") or "")
            if kbid:
                self.sources.register_knowledge_base(kbid)

    def EncodeMessages(self, messages: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        if not messages:
            return []
        out: list[dict[str, Any]] = []
        for msg in messages:
            item = dict(msg or {})
            content = item.get("content")
            if isinstance(content, str):
                item["content"] = self.sources.encode_text(content)
            out.append(item)
        return out

    def DecodeOutputText(self, text: str) -> str:
        if not text:
            return text
        text = self.sources.ExpandText(text)
        return self.sources.ExpandHandleText(text)

    def LeakedIdentifiers(self, messages: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        return find_uuid_leaks(messages or [])

    def StreamDecoder(self) -> "_StreamDecoder":
        return _StreamDecoder(self)


class _StreamDecoder:
    """对照 StreamDecoder：完整文本路径先缓冲，收尾再 DecodeOutputText。"""

    def __init__(self, registry: Registry):
        self._registry = registry
        self._buf = ""

    def Feed(self, chunk: str) -> str:
        # 流式完整展开留给后续对齐 citationStreamExpander；此处先直出非标签片段
        text = chunk or ""
        if "<" not in text and not self._buf:
            return text
        self._buf += text
        if ">" not in self._buf:
            return ""
        decoded = self._registry.DecodeOutputText(self._buf)
        self._buf = ""
        return decoded

    def Flush(self) -> str:
        if not self._buf:
            return ""
        out = self._registry.DecodeOutputText(self._buf)
        self._buf = ""
        return out


def new_registry(citations_enabled: bool = True) -> Registry:
    """对照 NewRegistry。"""
    return Registry(citations_enabled=citations_enabled)
