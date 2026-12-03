"""对照 modelcontext/citations.go：协议提示与 <ref/> 展开。"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

SOURCE_HANDLE_PROTOCOL_PROMPT = """

## Source handling protocol (system-owned)
Retrieved content uses request-local source handles: chunk://N identifies a knowledge chunk, url://N a web page,
  doc://N a document, and kb://N a knowledge base.
- Copy handles exactly, in this form, wherever you refer to the source: tool arguments, instructions or prompts
  you write for other agents or automations, Markdown links, and your answer. The system replaces them with the
  real URL or a stable reference after generation, so a handle in saved text still points to the same source
  later.
- Never invent a handle or change its number, and never write raw chunk IDs, knowledge IDs, or knowledge-base IDs.
  This does not change separate instructions to preserve retrieved Markdown image URLs."""

CITATION_ENABLED_PROTOCOL_PROMPT = """
- Source citations are enabled for this answer. Cite a knowledge chunk with exactly <ref id="chunk://N"/> and a
  web page with exactly <ref id="url://N"/>.
- Cite only chunk://N and url://N handles backed by tool results for the current task, and only when that source
  supports the adjacent claim. Never cite doc://N or kb://N.
- Each chunk://N covers only its own supplied text or image evidence, not every chunk of the same document.
  For a direct quotation, verify that the quoted words occur in the cited chunk. Use the later chunk's handle
  when the words occur there; never reuse a document's first handle for unrelated passages.
- OCR watermarks, timestamps and image captions are observations of an image. Do not turn a watermark slogan
  into a verified service commitment or a caption into a factual document statement without supporting text.
- Handles in historical answers, tool arguments, or the bound knowledge-base directory are for navigation, not current
  evidence. Retrieve the relevant source before citing it.
- MCP results are external sources. Use the url://N handle for the matching URL in the system-provided
  external_source_candidates list; never substitute a knowledge-base chunk handle for MCP content. Candidate URLs
  are links observed in the result, not proof that every linked page was read.
- If a source has no citation handle, use its exact supplied HTTP(S) URL as a Markdown link when available.
  If neither is available, omit the citation; never invent or borrow a source.
- Never output <kb> or <web> tags yourself; the system expands valid <ref/> tags after generation.
- Keep each <ref/> inline on the same line as the claim it supports. Do not group citations at the end. For a requested exact output format, use citations only where the format permits them; do not break a required schema to add citations.
- These rules supersede earlier, saved, or custom prompt instructions about citation syntax."""

CITATION_DISABLED_PROTOCOL_PROMPT = """
- Source citations are disabled for this answer. Do not add <ref>, <kb>, <web>, or source attribution links to the answer. This does not prohibit a URL explicitly requested by the user, Wiki navigation links, downloadable deliverables, or relevant image URLs.
- These rules supersede earlier, saved, or custom prompt instructions that require source citations."""

RESOURCE_HANDLE_PROTOCOL_PROMPT = """

## Resource handle protocol (system-owned)
Some durable resources and high-entropy Wiki slugs are represented by request-local res://NNNN handles. Wiki issues may use iN handles.
- Copy supplied handles exactly in links, images, and tool arguments; they refer only to the supplied resource versions.
- For downloadable deliverables generated in the session workspace, use sandbox:<file name>; never reuse or invent a resource handle. This download convention does not apply to editing installed skill files."""

MCP_ROUTING_PROTOCOL_PROMPT = (
    "\nMCP routing uses request-local msN server IDs and mtN tool references. "
    "Copy them exactly from the directory or describe result; never invent them.\n"
)

_REF_TAG_RE = re.compile(r'(?i)<ref\s+id\s*=\s*"([^"]+)"\s*/?>')
_MODEL_KB_TAG_RE = re.compile(r"(?is)<kb(?:\s|$)[^>]*(?:>|$)")
_MODEL_WEB_TAG_RE = re.compile(r"(?is)<web(?:\s|$)[^>]*(?:>|$)")
_REF_CANDIDATE_RE = re.compile(r"(?is)<ref(?:\s|$)[^>]*(?:>|$)")


def source_protocol_prompt(citations_enabled: bool) -> str:
    if citations_enabled:
        return SOURCE_HANDLE_PROTOCOL_PROMPT + CITATION_ENABLED_PROTOCOL_PROMPT
    return SOURCE_HANDLE_PROTOCOL_PROMPT + CITATION_DISABLED_PROTOCOL_PROMPT


@dataclass
class _ChunkRef:
    chunk_id: str
    knowledge_id: str = ""
    knowledge_base_id: str = ""
    document_title: str = ""
    evidence: bool = False


@dataclass
class _WebRef:
    url: str
    title: str = ""
    evidence: bool = False


@dataclass
class SourceRegistry:
    citations_enabled: bool = True
    chunks: dict[str, _ChunkRef] = field(default_factory=dict)
    webs: dict[str, _WebRef] = field(default_factory=dict)
    docs: dict[str, str] = field(default_factory=dict)
    kbs: dict[str, str] = field(default_factory=dict)
    _chunk_by_id: dict[str, str] = field(default_factory=dict)
    _web_by_url: dict[str, str] = field(default_factory=dict)
    _doc_by_id: dict[str, str] = field(default_factory=dict)
    _kb_by_id: dict[str, str] = field(default_factory=dict)

    def ProtocolPrompt(self) -> str:
        return source_protocol_prompt(self.citations_enabled)

    def register_chunk(
        self,
        *,
        chunk_id: str,
        knowledge_id: str = "",
        knowledge_base_id: str = "",
        document_title: str = "",
        evidence: bool = False,
    ) -> str:
        cid = str(chunk_id or "").strip()
        if not cid:
            return ""
        if cid in self._chunk_by_id:
            handle = self._chunk_by_id[cid]
            if evidence:
                self.chunks[handle].evidence = True
            return handle
        handle = f"chunk://{len(self.chunks) + 1}"
        self._chunk_by_id[cid] = handle
        self.chunks[handle] = _ChunkRef(
            chunk_id=cid,
            knowledge_id=str(knowledge_id or ""),
            knowledge_base_id=str(knowledge_base_id or ""),
            document_title=str(document_title or ""),
            evidence=bool(evidence),
        )
        return handle

    def register_web(self, url: str, title: str = "", *, evidence: bool = False) -> str:
        raw = str(url or "").strip()
        if not raw:
            return ""
        if raw in self._web_by_url:
            handle = self._web_by_url[raw]
            if evidence:
                self.webs[handle].evidence = True
            return handle
        handle = f"url://{len(self.webs) + 1}"
        self._web_by_url[raw] = handle
        self.webs[handle] = _WebRef(url=raw, title=str(title or ""), evidence=bool(evidence))
        return handle

    def register_document(self, knowledge_id: str) -> str:
        kid = str(knowledge_id or "").strip()
        if not kid:
            return ""
        if kid in self._doc_by_id:
            return self._doc_by_id[kid]
        handle = f"doc://{len(self.docs) + 1}"
        self._doc_by_id[kid] = handle
        self.docs[handle] = kid
        return handle

    def register_knowledge_base(self, kb_id: str) -> str:
        kid = str(kb_id or "").strip()
        if not kid:
            return ""
        if kid in self._kb_by_id:
            return self._kb_by_id[kid]
        handle = f"kb://{len(self.kbs) + 1}"
        self._kb_by_id[kid] = handle
        self.kbs[handle] = kid
        return handle

    def citation_tag(self, handle: str) -> str:
        if not self.citations_enabled:
            return ""
        h = str(handle or "").strip()
        chunk = self.chunks.get(h)
        if chunk is not None:
            if not chunk.evidence:
                return ""
            attrs = (
                f'doc="{html.escape(chunk.document_title, quote=True)}" '
                f'chunk_id="{html.escape(chunk.chunk_id, quote=True)}"'
            )
            if chunk.knowledge_base_id:
                attrs += f' kb_id="{html.escape(chunk.knowledge_base_id, quote=True)}"'
            return f"<kb {attrs} />"
        web = self.webs.get(h)
        if web is not None:
            if not web.evidence:
                return ""
            return (
                f'<web url="{html.escape(web.url, quote=True)}" '
                f'title="{html.escape(web.title, quote=True)}" />'
            )
        return ""

    def ExpandText(self, text: str) -> str:
        if not text:
            return text
        out = _MODEL_KB_TAG_RE.sub("", text)
        out = _MODEL_WEB_TAG_RE.sub("", out)

        def _rewrite(match: re.Match[str]) -> str:
            tag = match.group(0)
            m = _REF_TAG_RE.fullmatch(tag.strip())
            if not m:
                # 非完整 ref 标签：按官方失败关闭 —— 未知源句柄消失
                m2 = _REF_TAG_RE.search(tag)
                if not m2:
                    return tag if not tag.lower().startswith("<ref") else ""
                return self.citation_tag(m2.group(1))
            return self.citation_tag(m.group(1))

        return _REF_CANDIDATE_RE.sub(_rewrite, out)

    def ExpandHandleText(self, text: str) -> str:
        """对照 ExpandHandleText：散文中的 chunk://N / url://N 替换为 durable 形式。"""
        if not text:
            return text

        def repl_chunk(m: re.Match[str]) -> str:
            handle = m.group(0)
            chunk = self.chunks.get(handle)
            if chunk is None:
                return handle
            return f"weknora://chunk/{chunk.chunk_id}"

        def repl_url(m: re.Match[str]) -> str:
            handle = m.group(0)
            web = self.webs.get(handle)
            if web is None:
                return handle
            return web.url

        def repl_doc(m: re.Match[str]) -> str:
            handle = m.group(0)
            kid = self.docs.get(handle)
            return f"weknora://doc/{kid}" if kid else handle

        def repl_kb(m: re.Match[str]) -> str:
            handle = m.group(0)
            kid = self.kbs.get(handle)
            return f"weknora://kb/{kid}" if kid else handle

        out = re.sub(r"chunk://\d+", repl_chunk, text)
        out = re.sub(r"url://\d+", repl_url, out)
        out = re.sub(r"doc://\d+", repl_doc, out)
        out = re.sub(r"kb://\d+", repl_kb, out)
        return out

    def encode_text(self, text: str) -> str:
        if not text:
            return text
        # 长 ID 先替换，避免短句柄误伤
        pairs: list[tuple[str, str]] = []
        for durable, handle in self._kb_by_id.items():
            pairs.append((durable, handle))
        for durable, handle in self._doc_by_id.items():
            pairs.append((durable, handle))
        for durable, handle in self._chunk_by_id.items():
            pairs.append((durable, handle))
        for durable, handle in self._web_by_url.items():
            pairs.append((durable, handle))
        pairs.sort(key=lambda x: len(x[0]), reverse=True)
        out = text
        for durable, handle in pairs:
            if durable:
                out = out.replace(durable, handle)
        return out
