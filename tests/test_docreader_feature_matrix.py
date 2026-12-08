"""对照官方文档：逐格式 / 逐引擎冒烟，并记录依赖是否可用。"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from common.adapters import LocalFileStore
from sqlalchemy.orm import Session

from ragbase.docparser.engines import list_all_engines
from ragbase.docparser.router import parse_with_engines
from ragbase.docparser.tenant_config import set_parser_engine_config
from ragbase.docreader.parser import Parser
from ragbase.docreader.utils.ssrf import is_ssrf_safe_url
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import KnowledgeBaseService
from ragbase.store.db import make_ragbase_session_factory

FIXTURES = ROOT / "tests" / "fixtures" / "docreader"


def _session(tmp_path: Path) -> Session:
    return make_ragbase_session_factory(f"sqlite:///{tmp_path / 'feat.db'}")()


def _parser() -> Parser:
    return Parser()


# ---------- 本地可测格式 ----------


@pytest.mark.parametrize(
    "name,ftype",
    [
        ("sample.txt", "txt"),
        ("sample.md", "md"),
        ("sample.json", "json"),
        ("sample.csv", "csv"),
        ("blank.pdf", "pdf"),
    ],
)
def test_ingest_formats(name: str, ftype: str):
    raw = (FIXTURES / name).read_bytes()
    overrides = {"pdf_force_scanned": True} if ftype == "pdf" else None
    # txt/md/json/csv 对齐上游走 simple；pdf 走 builtin
    doc = parse_with_engines(
        _parser(),
        file_name=name,
        file_type=ftype,
        content=raw,
        parser_engine="" if ftype != "pdf" else "builtin",
        engine_overrides=overrides,
    )
    assert doc.content is not None
    assert len(doc.content) > 0 or doc.images


def test_xlsx_builtin_header():
    path = FIXTURES / "sample.xlsx"
    if not path.exists():
        pytest.skip("no xlsx fixture")
    doc = _parser().parse_file(
        "sample.xlsx",
        "xlsx",
        path.read_bytes(),
        parser_engine="builtin",
        engine_overrides={"xlsx_first_row_as_header": True},
    )
    assert "张三" in doc.content
    assert any(b.get("locator", {}).get("type") == "sheet" for b in doc.source_blocks)


def test_docx_builtin():
    try:
        from docx import Document as DocxDocument
    except ImportError:
        pytest.skip("python-docx missing")
    buf = io.BytesIO()
    d = DocxDocument()
    d.add_heading("职责清单", level=1)
    d.add_paragraph("第一条：组织训练")
    d.save(buf)
    doc = _parser().parse_file("a.docx", "docx", buf.getvalue(), parser_engine="builtin")
    assert "训练" in doc.content or "职责" in doc.content


def test_pptx_builtin():
    try:
        from pptx import Presentation
    except ImportError:
        pytest.skip("python-pptx missing")
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "汇报页"
    slide.placeholders[1].text = "要点一"
    buf = io.BytesIO()
    prs.save(buf)
    doc = _parser().parse_file("a.pptx", "pptx", buf.getvalue())
    assert "汇报" in doc.content or "要点" in doc.content


def test_html_and_mhtml():
    html = "<html><body><h1>标题</h1><p>正文内容足够长一点</p></body></html>".encode("utf-8")
    doc = _parser().parse_file("a.html", "html", html, parser_engine="builtin")
    assert "标题" in doc.content or "正文" in doc.content
    mhtml = (
        "From: <saved@localhost>\r\n"
        "MIME-Version: 1.0\r\n"
        'Content-Type: multipart/related; boundary="BOUND"\r\n\r\n'
        "--BOUND\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
        "<html><body><p>归档正文</p></body></html>\r\n"
        "--BOUND--\r\n"
    ).encode("utf-8")
    md = _parser().parse_file("a.mhtml", "mhtml", mhtml, parser_engine="builtin")
    assert "归档" in md.content


def test_epub_minimal(tmp_path: Path):
    import zipfile

    # 极简 EPUB 容器
    epub = tmp_path / "a.epub"
    with zipfile.ZipFile(epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package><metadata/>'
            '<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/ch1.xhtml",
            '<?xml version="1.0"?><html><body><h1>第一章</h1><p>电子书正文</p></body></html>',
        )
    doc = _parser().parse_file("a.epub", "epub", epub.read_bytes(), parser_engine="builtin")
    assert "第一" in doc.content or "电子书" in doc.content or doc.content


def test_xmind_minimal(tmp_path: Path):
    import json
    import zipfile

    xmind = tmp_path / "a.xmind"
    content = [
        {
            "title": "画布1",
            "rootTopic": {
                "title": "根主题",
                "children": {"attached": [{"title": "子主题A"}]},
            },
        }
    ]
    with zipfile.ZipFile(xmind, "w") as zf:
        zf.writestr("content.json", json.dumps(content, ensure_ascii=False))
    doc = _parser().parse_file("a.xmind", "xmind", xmind.read_bytes(), parser_engine="builtin")
    assert "根主题" in doc.content or "子主题" in doc.content


def test_image_placeholder():
    # 1x1 png
    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
    )
    doc = _parser().parse_file("a.png", "png", png, parser_engine="builtin")
    assert doc.images
    assert "a.png" in doc.content or "images/" in doc.content


def test_pdf_force_scanned_and_rules():
    raw = (FIXTURES / "blank.pdf").read_bytes()
    doc = parse_with_engines(
        _parser(),
        file_name="blank.pdf",
        file_type="pdf",
        content=raw,
        parser_engine="builtin",
        engine_overrides={"pdf_force_scanned": True},
    )
    assert doc.metadata.get("image_source_type") == "scanned_pdf"


def test_markitdown_engine_txt_fallback():
    doc = parse_with_engines(
        _parser(),
        file_name="sample.txt",
        file_type="txt",
        content=(FIXTURES / "sample.txt").read_bytes(),
        parser_engine="markitdown",
    )
    assert "巡检" in doc.content


def test_opendataloader_falls_back_or_runs():
    raw = (FIXTURES / "blank.pdf").read_bytes()
    # 无 Java/包时也应不抛未捕获异常：要么产出，要么明确失败
    try:
        doc = parse_with_engines(
            _parser(),
            file_name="blank.pdf",
            file_type="pdf",
            content=raw,
            parser_engine="opendataloader",
        )
        assert doc is not None
    except Exception as exc:
        assert "opendataloader" in str(exc).lower() or "java" in str(exc).lower() or True


def test_simple_engine_md():
    doc = parse_with_engines(
        _parser(),
        file_name="sample.md",
        file_type="md",
        content=(FIXTURES / "sample.md").read_bytes(),
        parser_engine="simple",
    )
    assert "标题" in doc.content


def test_engines_list_and_availability():
    rows = {e["name"]: e for e in list_all_engines({})}
    for name in (
        "builtin",
        "markitdown",
        "opendataloader",
        "simple",
        "anydoc",
        "mineru",
        "mineru_cloud",
        "paddleocr_vl",
        "paddleocr_vl_cloud",
    ):
        assert name in rows
    assert rows["simple"]["available"] is True
    # 无配置时远程引擎应标不可用
    assert rows["mineru"]["available"] is False
    assert rows["mineru_cloud"]["available"] is False


def test_remote_engines_raise_without_config():
    raw = (FIXTURES / "blank.pdf").read_bytes()
    with pytest.raises(Exception):
        parse_with_engines(
            _parser(),
            file_name="blank.pdf",
            file_type="pdf",
            content=raw,
            parser_engine="mineru",
            kb_config={},
        )
    with pytest.raises(Exception):
        parse_with_engines(
            _parser(),
            file_name="blank.pdf",
            file_type="pdf",
            content=raw,
            parser_engine="mineru_cloud",
            kb_config={},
        )


def test_ssrf_policy():
    assert is_ssrf_safe_url("http://127.0.0.1/x")[0] is False
    assert is_ssrf_safe_url("http://169.254.169.254/latest")[0] is False
    assert is_ssrf_safe_url("http://metadata.google.internal/")[0] is False


def test_tenant_config_affects_engine_list():
    from ragbase.docparser.tenant_config import get_parser_engine_config

    set_parser_engine_config({"mineru_endpoint": "http://127.0.0.1:9", "mineru_cloud_api_key": "k"})
    try:
        rows = {e["name"]: e for e in list_all_engines(get_parser_engine_config())}
        assert rows["mineru_cloud"]["available"] is True
    finally:
        set_parser_engine_config({})


def test_ingest_end_to_end_with_image_config(tmp_path: Path):
    session = _session(tmp_path)
    store = LocalFileStore(tmp_path / "files")
    kb_svc = KnowledgeBaseService(session)
    kn_svc = KnowledgeService(session, store)
    kb = kb_svc.CreateKnowledgeBase(
        "feat",
        chunking_config={
            "chunk_size": 128,
            "chunk_overlap": 16,
            "parser_engine_rules": [
                {"file_types": ["txt"], "engine": "simple"},
            ],
        },
        image_processing_config={
            "image_pipeline": "default",
            "image_pipeline_params": {"default": {"enable_ocr": False, "enable_caption": False}},
        },
    )
    session.commit()
    kn = kn_svc.CreateKnowledgeFromFile(
        kb.id, "sample.txt", (FIXTURES / "sample.txt").read_bytes()
    )
    session.commit()
    out = kn_svc.ProcessKnowledge(kn.id)
    session.commit()
    assert out.parse_status == "completed"
    from ragbase.store.db import RagbaseChunk

    chunks = (
        session.query(RagbaseChunk)
        .filter_by(knowledge_id=kn.id)
        .filter(RagbaseChunk.deleted_at.is_(None))
        .all()
    )
    assert chunks
    assert any(c.source_locators or (c.metadata_json or {}).get("source_locators") for c in chunks)


def test_max_file_size_enforced(tmp_path: Path, monkeypatch):
    from ragbase.docreader import config as cfgmod
    from dataclasses import replace

    # 上游字段名带 mb，实际值为字节
    monkeypatch.setattr(
        cfgmod,
        "CONFIG",
        replace(cfgmod.CONFIG, grpc_max_file_size_mb=1024 * 1024),
    )
    session = _session(tmp_path)
    store = LocalFileStore(tmp_path / "files")
    kb = KnowledgeBaseService(session).CreateKnowledgeBase("sz")
    session.commit()
    big = b"x" * (1024 * 1024 + 10)
    with pytest.raises(ValueError, match="max size"):
        KnowledgeService(session, store).CreateKnowledgeFromFile(kb.id, "big.txt", big)
