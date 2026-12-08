from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from sqlalchemy.orm import Session

from common.adapters import LocalFileStore
from ragbase.docreader.parser import Parser
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import KnowledgeBaseService
from ragbase.store.db import make_ragbase_session_factory

FIXTURES = ROOT / "tests" / "fixtures" / "docreader"


def _session(tmp_path: Path) -> Session:
    factory = make_ragbase_session_factory(f"sqlite:///{tmp_path / 't.db'}")
    return factory()


def test_process_txt_writes_locators(tmp_path: Path):
    session = _session(tmp_path)
    store = LocalFileStore(tmp_path / "files")
    kb_svc = KnowledgeBaseService(session)
    kn_svc = KnowledgeService(session, store)
    kb = kb_svc.CreateKnowledgeBase("t", chunking_config={"chunk_size": 64, "chunk_overlap": 8})
    session.commit()
    raw = (FIXTURES / "sample.txt").read_bytes()
    kn = kn_svc.CreateKnowledgeFromFile(kb.id, "sample.txt", raw)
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
    assert any(
        (c.source_locators or (c.metadata_json or {}).get("source_locators")) for c in chunks
    )


def test_xlsx_header_rule(tmp_path: Path):
    xlsx = FIXTURES / "sample.xlsx"
    if not xlsx.exists():
        return
    session = _session(tmp_path)
    store = LocalFileStore(tmp_path / "files")
    kb_svc = KnowledgeBaseService(session)
    kn_svc = KnowledgeService(session, store)
    kb = kb_svc.CreateKnowledgeBase(
        "excel",
        chunking_config={
            "chunk_size": 256,
            "chunk_overlap": 32,
            "parser_engine_rules": [
                {
                    "file_types": ["xlsx"],
                    "engine": "builtin",
                    "xlsx_first_row_as_header": True,
                }
            ],
        },
    )
    session.commit()
    kn = kn_svc.CreateKnowledgeFromFile(kb.id, "sample.xlsx", xlsx.read_bytes())
    session.commit()
    out = kn_svc.ProcessKnowledge(kn.id)
    session.commit()
    assert out.parse_status == "completed"
    from ragbase.store.db import RagbaseChunk

    text = "\n".join(
        c.content
        for c in session.query(RagbaseChunk)
        .filter_by(knowledge_id=kn.id)
        .filter(RagbaseChunk.deleted_at.is_(None))
        .all()
    )
    assert "张三" in text


def test_pdf_force_scanned_override():
    raw = (FIXTURES / "blank.pdf").read_bytes()
    doc = Parser().parse_file(
        "blank.pdf", "pdf", raw, engine_overrides={"pdf_force_scanned": True}
    )
    assert doc.metadata.get("image_source_type") == "scanned_pdf"
    assert doc.source_blocks


def test_image_pipeline_remote_noop_without_backend():
    from ragbase.docparser.image_pipeline import run_image_pipeline
    from ragbase.docreader.models import Document

    doc = Document(content="hello", images={})
    out = run_image_pipeline(doc, kb_config={"image_processing_config": {"image_pipeline": "default"}})
    assert out.content == "hello"


def test_engines_check_marks_missing_backends():
    from ragbase.docparser.engines import list_all_engines

    rows = {e["name"]: e for e in list_all_engines({})}
    assert rows["mineru"]["available"] is False
    assert rows["anydoc"]["available"] is False
    assert rows["simple"]["available"] is True
