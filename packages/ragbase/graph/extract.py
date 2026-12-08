"""分块实体关系抽取，对齐 extract.go + selectGraphChunks + ParseGraph。"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

from ragbase.graph.config import graph_store_available
from ragbase.graph.kb_flags import is_graph_enabled
from ragbase.graph.prompts import (
    DEFAULT_EXTRACT_EXAMPLE,
    DEFAULT_EXTRACT_TAGS,
    EXTRACT_GRAPH_DESCRIPTION,
    OUTPUT_JSON_PROTOCOL,
)
from ragbase.graph.repository import get_graph_repository
from ragbase.graph.types import GraphData, GraphNode, GraphRelation, NameSpace

logger = logging.getLogger(__name__)

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_HTML_IMAGE_RE = re.compile(r"<image\b[^>]*>.*?</image>", re.I | re.S)
_HTML_IMG_RE = re.compile(r"<img\b[^>]*/?>", re.I)
_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*([\s\S]*?)```")

ChatFn = Callable[[list[dict[str, str]]], str]


def strip_markdown_images(content: str) -> str:
    text = _MD_IMAGE_RE.sub("", content or "")
    text = _HTML_IMAGE_RE.sub("", text)
    text = _HTML_IMG_RE.sub("", text)
    return text


def chunk_has_extractable_text(content: str) -> bool:
    return bool(strip_markdown_images(content or "").strip())


def select_graph_chunks(chunks: list[Any]) -> list[Any]:
    """有正文的文本块；跳过纯图；父块空时用 image_ocr；跳过 image_caption。"""
    text_by_id: dict[str, Any] = {}
    for c in chunks or []:
        if c is None:
            continue
        ctype = getattr(c, "chunk_type", None) or (c.get("chunk_type") if isinstance(c, dict) else "")
        cid = getattr(c, "id", None) or (c.get("id") if isinstance(c, dict) else "")
        if ctype == "text" and cid:
            text_by_id[str(cid)] = c

    out: list[Any] = []
    for c in chunks or []:
        if c is None:
            continue
        if isinstance(c, dict):
            ctype = c.get("chunk_type") or "text"
            content = c.get("content") or ""
            parent_id = c.get("parent_chunk_id") or ""
        else:
            ctype = getattr(c, "chunk_type", None) or "text"
            content = getattr(c, "content", None) or ""
            parent_id = getattr(c, "parent_chunk_id", None) or ""

        if ctype == "image_caption":
            continue
        if ctype == "image_ocr":
            if not chunk_has_extractable_text(content):
                continue
            parent = text_by_id.get(str(parent_id))
            if parent is not None:
                pcontent = (
                    parent.get("content")
                    if isinstance(parent, dict)
                    else getattr(parent, "content", "")
                )
                if chunk_has_extractable_text(pcontent or ""):
                    continue
            out.append(c)
            continue
        if ctype == "text":
            if chunk_has_extractable_text(content):
                out.append(c)
    return out


def ParseGraph(text: str) -> GraphData:
    """从模型输出解析 GraphData（JSON 数组 / 对象 / fence）。"""
    raw = (text or "").strip()
    if not raw:
        return GraphData()
    m = _FENCE_RE.search(raw)
    if m:
        raw = m.group(1).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # 尝试截取第一个数组/对象
        start = min(
            (i for i in (raw.find("["), raw.find("{")) if i >= 0),
            default=-1,
        )
        if start < 0:
            raise
        data = json.loads(raw[start:])

    nodes: list[GraphNode] = []
    relations: list[GraphRelation] = []

    def _ingest_item(item: Any) -> None:
        if not isinstance(item, dict):
            return
        if "entity" in item or "name" in item and "node1" not in item:
            name = str(item.get("entity") or item.get("name") or "")
            attrs = item.get("entity_attributes") or item.get("attributes") or []
            if not isinstance(attrs, list):
                attrs = [str(attrs)]
            if name:
                nodes.append(GraphNode(name=name, attributes=[str(a) for a in attrs]))
            return
        if item.get("relation_source") or item.get("node1"):
            relations.append(
                GraphRelation(
                    node1=str(item.get("relation_source") or item.get("node1") or ""),
                    node2=str(item.get("relation_target") or item.get("node2") or ""),
                    type=str(item.get("relation") or item.get("type") or ""),
                )
            )
            return
        # GraphData 形态
        if "node" in item or "relation" in item:
            for n in item.get("node") or []:
                if isinstance(n, dict) and n.get("name"):
                    nodes.append(
                        GraphNode(
                            name=str(n["name"]),
                            attributes=[str(a) for a in (n.get("attributes") or [])],
                        )
                    )
            for r in item.get("relation") or []:
                if isinstance(r, dict):
                    relations.append(
                        GraphRelation(
                            node1=str(r.get("node1") or ""),
                            node2=str(r.get("node2") or ""),
                            type=str(r.get("type") or ""),
                        )
                    )

    if isinstance(data, list):
        for item in data:
            _ingest_item(item)
    elif isinstance(data, dict):
        if "node" in data or "relation" in data:
            _ingest_item(data)
        else:
            _ingest_item(data)

    return _rebuild_graph(GraphData(node=nodes, relation=relations))


def _rebuild_graph(graph: GraphData) -> GraphData:
    node_map: dict[str, GraphNode] = {}
    nodes: list[GraphNode] = []
    for node in graph.node or []:
        if node.name in node_map:
            prev = node_map[node.name]
            prev.attributes = list(
                dict.fromkeys(list(prev.attributes or []) + list(node.attributes or []))
            )
            continue
        node_map[node.name] = node
        nodes.append(node)
    relations: list[GraphRelation] = []
    for rel in graph.relation or []:
        if not rel.node1 or not rel.node2 or rel.node1 == rel.node2:
            continue
        if rel.node1 not in node_map:
            n = GraphNode(name=rel.node1)
            node_map[rel.node1] = n
            nodes.append(n)
        if rel.node2 not in node_map:
            n = GraphNode(name=rel.node2)
            node_map[rel.node2] = n
            nodes.append(n)
        relations.append(rel)
    return GraphData(node=nodes, relation=relations)


def build_extract_prompt(
    content: str,
    *,
    tags: list[str] | None = None,
    examples: list[dict[str, Any]] | None = None,
    custom_instructions: str = "",
) -> list[dict[str, str]]:
    tag_list = tags or DEFAULT_EXTRACT_TAGS
    desc = EXTRACT_GRAPH_DESCRIPTION % (", ".join(tag_list))
    if custom_instructions:
        desc = desc + "\n\n## Custom Instructions\n" + custom_instructions
    example = (examples or [DEFAULT_EXTRACT_EXAMPLE])[0]
    system = desc + "\n" + OUTPUT_JSON_PROTOCOL
    user = (
        "Example:\n"
        + json.dumps(example, ensure_ascii=False)
        + "\n\nText to extract:\n"
        + content
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def ExtractChunk(
    content: str,
    *,
    chat_fn: ChatFn,
    tags: list[str] | None = None,
    examples: list[dict[str, Any]] | None = None,
    custom_instructions: str = "",
    chunk_id: str = "",
) -> GraphData:
    messages = build_extract_prompt(
        content,
        tags=tags,
        examples=examples,
        custom_instructions=custom_instructions,
    )
    raw = chat_fn(messages)
    graph = ParseGraph(raw)
    if chunk_id:
        for node in graph.node or []:
            node.chunks = [chunk_id]
    return graph


def NewChunkExtract(
    *,
    knowledge_base_id: str,
    knowledge_id: str,
    chunks: list[Any],
    extract_config: dict[str, Any] | None,
    chat_fn: ChatFn | None,
) -> dict[str, Any]:
    """ProcessKnowledge 钩子：对选中分块抽取并 AddGraph。失败只记日志不抛。"""
    summary: dict[str, Any] = {"attempted": 0, "stored": 0, "errors": []}
    if not graph_store_available():
        summary["skipped"] = "graph_store_unavailable"
        return summary
    if chat_fn is None:
        summary["skipped"] = "no_chat_fn"
        return summary
    cfg = dict(extract_config or {})
    tags = list(cfg.get("tags") or DEFAULT_EXTRACT_TAGS)
    custom = str(cfg.get("custom_instructions") or "")
    examples = []
    if cfg.get("text") or cfg.get("nodes") or cfg.get("relations"):
        examples.append(
            {
                "text": cfg.get("text") or "",
                "node": cfg.get("nodes") or [],
                "relation": cfg.get("relations") or [],
            }
        )
    selected = select_graph_chunks(chunks)
    repo = get_graph_repository()
    ns = NameSpace(knowledge_base=knowledge_base_id, knowledge=knowledge_id)
    for chunk in selected:
        summary["attempted"] += 1
        if isinstance(chunk, dict):
            cid = str(chunk.get("id") or "")
            content = str(chunk.get("content") or "")
        else:
            cid = str(getattr(chunk, "id", "") or "")
            content = str(getattr(chunk, "content", "") or "")
        try:
            graph = ExtractChunk(
                content,
                chat_fn=chat_fn,
                tags=tags,
                examples=examples or None,
                custom_instructions=custom,
                chunk_id=cid,
            )
            if graph.node or graph.relation:
                repo.AddGraph(ns, [graph])
                summary["stored"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("graph extract failed for chunk %s: %s", cid, exc)
            summary["errors"].append(str(exc))
    return summary


def should_run_graph_extract(kb: Any) -> bool:
    return graph_store_available() and is_graph_enabled(kb)
