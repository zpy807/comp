"""按引擎名路由到本地解析器或远程/扩展引擎。对齐 Go engine_registry.NewReader。"""

from __future__ import annotations

from typing import Any

from ragbase.docreader.models import Document
from ragbase.docreader.parser.parser import Parser
from ragbase.docparser import anydoc_adapter, mineru, paddleocr_vl, ragbasecloud
from ragbase.docparser.simple_reader import parse_simple


def parse_with_engines(
    parser: Parser,
    *,
    file_name: str,
    file_type: str,
    content: bytes,
    parser_engine: str = "",
    engine_overrides: dict[str, Any] | None = None,
    kb_config: dict[str, Any] | None = None,
) -> Document:
    engine = (parser_engine or "").strip().lower()
    overrides = dict(engine_overrides or {})
    cfg = dict(kb_config or {})
    pec = cfg.get("parser_engine_config") or {}
    if isinstance(pec, dict):
        cfg = {**pec, **cfg}
    # 覆盖项优先（租户配置 / 规则透传）
    for k, v in overrides.items():
        if v is not None and v != "":
            cfg[k] = v

    if engine in ("", "builtin", "markitdown", "opendataloader"):
        if engine == "":
            simple = parse_simple(file_name, file_type, content)
            if simple is not None:
                return simple
        try:
            return parser.parse_file(
                file_name,
                file_type,
                content,
                parser_engine=engine,
                engine_overrides=overrides,
            )
        except ValueError:
            # markitdown/odl 不覆盖的简单格式（如 txt）回退 simple
            simple = parse_simple(file_name, file_type, content)
            if simple is not None:
                return simple
            raise

    if engine == "simple":
        doc = parse_simple(file_name, file_type, content)
        if doc is None:
            raise ValueError(f"simple engine does not support {file_type}")
        return doc

    if engine == "anydoc":
        extract = overrides.get("anydoc_extract_images", True)
        if isinstance(extract, str):
            extract = extract.strip().lower() not in ("false", "0", "no", "off")
        return anydoc_adapter.parse_anydoc(
            content,
            file_name,
            file_type,
            extract_images=bool(extract),
            fallback_parser=parser,
        )

    if engine == "mineru":
        return mineru.parse_mineru(
            content, file_name, file_type=file_type, cfg=cfg, cloud=False
        )

    if engine == "mineru_cloud":
        return mineru.parse_mineru(
            content, file_name, file_type=file_type, cfg=cfg, cloud=True
        )

    if engine == "paddleocr_vl":
        return paddleocr_vl.parse_paddleocr_vl(
            content, file_name, file_type=file_type, cfg=cfg, cloud=False
        )

    if engine == "paddleocr_vl_cloud":
        return paddleocr_vl.parse_paddleocr_vl(
            content, file_name, file_type=file_type, cfg=cfg, cloud=True
        )

    if engine == "ragbasecloud":
        return ragbasecloud.parse_ragbasecloud(
            content, file_name, file_type=file_type, cfg=cfg
        )

    # 未知引擎：回退 builtin / 远程 docreader 路径
    return parser.parse_file(
        file_name, file_type, content, parser_engine="", engine_overrides=overrides
    )
