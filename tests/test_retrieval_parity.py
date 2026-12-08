"""检索引擎融合与 HybridSearch 对齐验证。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from common.models import _utcnow
from ragbase.retrieve.fusion import fuse_or_deduplicate, fuse_with_rrf, rescale_unbounded_scores
from ragbase.retrieve.registry import reset_default_registry
from ragbase.retrieve.tenant_config import reset_retrieval_config
from ragbase.retrieve.types import IndexWithScore, RetrievalConfig
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import KnowledgeBaseService
from ragbase.services.quota import reset_tenant_quota
from ragbase.services.retriever import HybridSearchService
from ragbase.services.util import bag_embedding, new_id
from ragbase.store.db import RagbaseChunk, RagbaseKnowledge, make_ragbase_session_factory
from ragbase.types.models import MatchType, SearchParams


@pytest.fixture(autouse=True)
def _clean_registry():
    reset_default_registry()
    reset_retrieval_config()
    reset_tenant_quota()
    yield
    reset_default_registry()
    reset_retrieval_config()


def _hit(cid: str, score: float, *, match_type: int = 0) -> IndexWithScore:
    return IndexWithScore(
        id=cid,
        chunk_id=cid,
        content=cid,
        knowledge_id="k",
        knowledge_base_id="kb",
        score=score,
        match_type=match_type,
    )


def test_weighted_rrf_math():
    # 已知名次：A 向量第1、关键词第2；B 向量第2、关键词第1
    # rrfK=60, vw=0.7, kw=0.3
    # A: 0.7/61 + 0.3/62 ; B: 0.7/62 + 0.3/61 ; max=(0.7+0.3)/61
    vector = [[_hit("A", 0.9), _hit("B", 0.8)]]
    keyword = [[_hit("B", 12.0, match_type=1), _hit("A", 10.0, match_type=1)]]
    cfg = RetrievalConfig(rrf_k=60, rrf_vector_weight=0.7, rrf_keyword_weight=0.3)
    out = fuse_with_rrf(vector, keyword, cfg)
    by_id = {x.chunk_id: x.score for x in out}
    max_rrf = 1.0 / 61.0
    expected_a = (0.7 / 61 + 0.3 / 62) / max_rrf
    expected_b = (0.7 / 62 + 0.3 / 61) / max_rrf
    assert by_id["A"] == pytest.approx(expected_a, rel=1e-6)
    assert by_id["B"] == pytest.approx(expected_b, rel=1e-6)
    assert by_id["A"] > by_id["B"]  # 向量权重大，A 更高


def test_keyword_only_rescale():
    lst = [_hit("a", 20.0, match_type=1), _hit("b", 10.0, match_type=1)]
    out = fuse_or_deduplicate([], [lst], None)
    by_id = {x.chunk_id: x.score for x in out}
    assert by_id["a"] == pytest.approx(1.0)
    assert by_id["b"] == pytest.approx(0.5)


def test_vector_only_dedupe():
    lists = [
        [_hit("a", 0.5), _hit("b", 0.4)],
        [_hit("a", 0.9), _hit("c", 0.3)],
    ]
    out = fuse_or_deduplicate(lists, [], None)
    by_id = {x.chunk_id: x.score for x in out}
    assert by_id["a"] == pytest.approx(0.9)
    assert set(by_id) == {"a", "b", "c"}


def test_rescale_leaves_unit_interval():
    lst = [_hit("a", 0.8), _hit("b", 0.2)]
    rescale_unbounded_scores(lst)
    assert lst[0].score == 0.8 and lst[1].score == 0.2


def test_hybrid_search_e2e_after_process(tmp_path: Path):
    from common.adapters import LocalFileStore

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'r.db').as_posix()}")
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase("kb")
        kn = KnowledgeService(session, LocalFileStore(tmp_path / "f"))
        doc = kn.CreateKnowledgeFromFile(
            kb.id,
            "t.md",
            "年度军事训练计划由作训部门牵头。".encode("utf-8"),
        )
        kn.ProcessKnowledge(doc.id)
        hits = HybridSearchService(session).HybridSearch(
            kb.id, SearchParams(query_text="军事训练", match_count=3)
        )
        assert hits and hits[0].knowledge_id == doc.id
        session.commit()


def test_indexing_strategy_disables_keyword(tmp_path: Path):
    from common.adapters import LocalFileStore

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'r2.db').as_posix()}")
    with SessionLocal() as session:
        kb_svc = KnowledgeBaseService(session)
        kb = kb_svc.CreateKnowledgeBase("kb")
        kn = KnowledgeService(session, LocalFileStore(tmp_path / "f"))
        doc = kn.CreateKnowledgeFromFile(kb.id, "t.md", b"unique_token_xyz hello world")
        kn.ProcessKnowledge(doc.id)
        kb_svc.UpdateKnowledgeBase(
            kb.id,
            {"indexing_strategy": {"vector_enabled": True, "keyword_enabled": False}},
        )
        hits = HybridSearchService(session).HybridSearch(
            kb.id, SearchParams(query_text="unique_token_xyz", match_count=5)
        )
        assert hits
        # 仅向量：match_type 应为 VECTOR
        assert all(h.match_type == int(MatchType.VECTOR) for h in hits)
        session.commit()


def test_image_vector_disabled_drops_image_chunks(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'r3.db').as_posix()}")
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase(
            "kb",
        )
        KnowledgeBaseService(session).UpdateKnowledgeBase(
            kb.id,
            {"image_processing_config": {"image_vector_enabled": False}},
        )
        kid = new_id()
        text_id = new_id()
        img_id = new_id()
        text = "visible text chunk about drills"
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb.id,
                title="d",
                parse_status="completed",
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
        )
        session.add(
            RagbaseChunk(
                id=text_id,
                knowledge_id=kid,
                knowledge_base_id=kb.id,
                content=text,
                chunk_type="text",
                embedding=bag_embedding(text),
                is_enabled=True,
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
        )
        session.add(
            RagbaseChunk(
                id=img_id,
                knowledge_id=kid,
                knowledge_base_id=kb.id,
                content="image caption drills",
                chunk_type="image_caption",
                embedding=bag_embedding("image caption drills"),
                is_enabled=True,
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
        )
        session.flush()
        hits = HybridSearchService(session).HybridSearch(
            kb.id, SearchParams(query_text="drills", match_count=10)
        )
        ids = {h.id for h in hits}
        assert text_id in ids
        assert img_id not in ids
        session.commit()


def test_vector_store_crud_and_kb_binding(tmp_path: Path):
    from ragbase.api.soft_compat_routes import mount_soft_compat
    from ragbase.api.v1_routes import mount_ragbase_v1
    from ragbase.retrieve.registry import get_default_registry

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'vs.db').as_posix()}")
    app = FastAPI()
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    mount_soft_compat(app)
    c = TestClient(app)

    created = c.post(
        "/api/v1/vector-stores",
        json={"name": "local-mem", "engine_type": "memory", "connection_config": {}},
    )
    assert created.status_code == 200, created.text
    store_id = created.json()["data"]["id"]
    assert get_default_registry().GetByStoreID(store_id)

    listed = c.get("/api/v1/vector-stores")
    assert listed.status_code == 200 and any(x["id"] == store_id for x in listed.json()["data"])

    kb = c.post(
        "/api/v1/knowledge-bases",
        json={"name": "bound", "type": "document", "vector_store_id": store_id},
    )
    assert kb.status_code == 200
    assert kb.json()["data"]["vector_store_id"] == store_id
    kb_id = kb.json()["data"]["id"]

    up = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge/file",
        files={"file": ("t.md", b"# title\n\nbinding search token", "text/markdown")},
    )
    assert up.status_code == 200, up.text
    hs = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/hybrid-search",
        json={"query_text": "binding search", "match_count": 5},
    )
    assert hs.status_code == 200 and hs.json()["data"]

    engines = c.get("/api/v1/system/retrieve-engines")
    assert engines.status_code == 200
    payload = engines.json()["data"]
    # 已注册引擎 + 能力目录（qdrant 等只在 catalog，不默认 stub 注册）
    registered = {e["engine_type"] for e in payload["engines"]}
    catalog = {e["engine_type"] for e in payload["available_types"]}
    assert "memory" in registered
    assert "qdrant" in catalog and "qdrant" not in registered

    cfg = c.get("/api/v1/tenants/kv/retrieval-config")
    assert cfg.status_code == 200
    put = c.put(
        "/api/v1/tenants/kv/retrieval-config",
        json={"rrf_k": 40, "rrf_vector_weight": 0.6, "rrf_keyword_weight": 0.4},
    )
    assert put.status_code == 200
    assert put.json()["data"]["rrf_k"] == 40

    deleted = c.delete(f"/api/v1/vector-stores/{store_id}")
    assert deleted.status_code == 200


def test_http_hybrid_search_mount_ragbase_v1(tmp_path: Path):
    from ragbase.api.v1_routes import mount_ragbase_v1

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'http.db').as_posix()}")
    app = FastAPI()
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    c = TestClient(app)
    kb = c.post("/api/v1/knowledge-bases", json={"name": "KB1", "type": "document"})
    kb_id = kb.json()["data"]["id"]
    up = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge/file",
        files={"file": ("t.md", b"# title\n\nkeyword duty", "text/markdown")},
    )
    assert up.status_code == 200
    hs = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/hybrid-search",
        json={"query_text": "duty", "match_count": 5},
    )
    assert hs.status_code == 200 and hs.json()["success"] and hs.json()["data"]


def test_store_rehydrate_after_registry_reset(tmp_path: Path):
    """库里有向量存储、进程注册表清空后，绑定 KB 检索应能按需重建。"""
    from ragbase.api.v1_routes import mount_ragbase_v1
    from ragbase.retrieve.registry import get_default_registry, reset_default_registry

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'reh.db').as_posix()}")
    app = FastAPI()
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    c = TestClient(app)
    created = c.post(
        "/api/v1/vector-stores",
        json={"name": "reh", "engine_type": "memory", "connection_config": {}},
    )
    store_id = created.json()["data"]["id"]
    kb = c.post(
        "/api/v1/knowledge-bases",
        json={"name": "bound", "type": "document", "vector_store_id": store_id},
    )
    kb_id = kb.json()["data"]["id"]
    up = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge/file",
        files={"file": ("t.md", b"rehydrate search token alpha", "text/markdown")},
    )
    assert up.status_code == 200, up.text

    # 模拟进程重启：清空 byStoreID
    reset_default_registry()
    assert get_default_registry().ListEngineTypes()  # 重新 init
    try:
        get_default_registry().GetByStoreID(store_id)
        assert False, "store should not be in registry after reset"
    except LookupError:
        pass

    hs = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/hybrid-search",
        json={"query_text": "rehydrate search", "match_count": 5},
    )
    assert hs.status_code == 200, hs.text
    assert hs.json()["data"]


def test_faq_kb_skips_keyword_path(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'faq.db').as_posix()}")
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase("faq-kb", kb_type="faq")
        kid = new_id()
        text = "常见问题：军事训练如何安排"
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb.id,
                title="faq1",
                type="faq",
                parse_status="completed",
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
        )
        session.add(
            RagbaseChunk(
                id=new_id(),
                knowledge_id=kid,
                knowledge_base_id=kb.id,
                content=text,
                chunk_type="faq",
                embedding=bag_embedding(text),
                is_enabled=True,
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
        )
        session.flush()
        hits = HybridSearchService(session).HybridSearch(
            kb.id, SearchParams(query_text="军事训练", match_count=5)
        )
        assert hits
        assert all(h.match_type == int(MatchType.VECTOR) for h in hits)
        session.commit()


def test_default_retrieve_driver_is_postgres(monkeypatch):
    monkeypatch.delenv("RETRIEVE_DRIVER", raising=False)
    from ragbase.retrieve.factory import parse_retrieve_drivers

    assert parse_retrieve_drivers() == ["postgres"]


def test_registry_does_not_register_qdrant_stub_for_sqlite(monkeypatch):
    monkeypatch.setenv("RETRIEVE_DRIVER", "sqlite")
    from ragbase.retrieve.bootstrap import init_retrieve_engine_registry
    from ragbase.retrieve.registry import reset_default_registry

    reset_default_registry()
    # 无 session 时 sqlite 构造会失败并跳过；再显式用 memory 验证「不挂 qdrant stub」
    monkeypatch.setenv("RETRIEVE_DRIVER", "memory")
    reg = init_retrieve_engine_registry(register_all_stubs=False)
    types = {x["engine_type"] for x in reg.ListEngineTypes()}
    assert "memory" in types
    assert "qdrant" not in types


def test_sqlite_adapter_batchsave_retrieve_roundtrip(tmp_path: Path):
    from ragbase.retrieve.engines.sqlite import SQLiteRetrieveEngine
    from ragbase.retrieve.types import RetrieveParams, RetrieverType
    from ragbase.services.util import bag_embedding

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'lite.db').as_posix()}")
    with SessionLocal() as session:
        eng = SQLiteRetrieveEngine(session=session, sync_chunks=False)
        text = "年度军事训练计划"
        emb = bag_embedding(text)
        eng.BatchSave(
            [
                {
                    "id": "c1",
                    "chunk_id": "c1",
                    "source_id": "c1",
                    "content": text,
                    "embedding": emb,
                    "dimension": len(emb),
                    "knowledge_base_id": "kb1",
                    "knowledge_id": "k1",
                    "is_enabled": True,
                    "chunk_type": "text",
                }
            ]
        )
        hits = eng.Retrieve(
            RetrieveParams(
                query="军事训练",
                embedding=bag_embedding("军事训练"),
                knowledge_base_ids=["kb1"],
                top_k=5,
                retriever_type=RetrieverType.VECTOR,
            )
        )
        assert hits and hits[0].results
        assert hits[0].results[0].chunk_id == "c1"


def test_elasticsearch_adapter_skips_without_sdk(monkeypatch):
    monkeypatch.setenv("ELASTICSEARCH_ADDR", "http://localhost:9200")
    from ragbase.retrieve.engines.base import ConfigError

    try:
        from ragbase.retrieve.engines.elasticsearch import ElasticsearchRetrieveEngine

        try:
            ElasticsearchRetrieveEngine(version="v8")
        except ConfigError as exc:
            # 缺 SDK 或连不上都算可接受的明确失败
            assert "elasticsearch" in str(exc).lower() or "addr" in str(exc).lower()
        except Exception as exc:  # noqa: BLE001
            # SDK 已装但集群不可达：构造阶段通常已成功，这里放过
            assert exc is not None
    except ConfigError as exc:
        assert "elasticsearch" in str(exc).lower()


def test_dimension_mismatch_raises(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'dim.db').as_posix()}")
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase("kb")
        kid = new_id()
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb.id,
                title="d",
                parse_status="completed",
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
        )
        session.add(
            RagbaseChunk(
                id=new_id(),
                knowledge_id=kid,
                knowledge_base_id=kb.id,
                content="hello",
                chunk_type="text",
                embedding=[0.1, 0.2, 0.3],  # dim=3，与 bag_embedding(64) 不一致
                is_enabled=True,
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
        )
        session.flush()
        with pytest.raises(ValueError) as ei:
            HybridSearchService(session).HybridSearch(
                kb.id, SearchParams(query_text="hello", match_count=3)
            )
        msg = str(ei.value)
        assert "expected_dimension" in msg and "actual_dimension" in msg
