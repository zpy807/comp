"""对照官方 storageurl/resolver + local file + ReadChunkImage 同题金标。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_parse_storage_and_provider_paths():
    from ragbase.storageurl import (
        BuildStorageBackendPath,
        ParseProviderScheme,
        ParseResourcePath,
        ParseStorageBackendPath,
        is_stored_image_url,
    )

    assert BuildStorageBackendPath("be-1", "local://1/a.png") == (
        "storage://be-1/local://1/a.png"
    )
    bid, inner, ok = ParseStorageBackendPath("storage://be-1/local://1/a.png")
    assert ok and bid == "be-1" and inner == "local://1/a.png"
    assert ParseProviderScheme("local://1/a.png") == "local"
    assert ParseProviderScheme("storage://be-1/cos://bucket/a.png") == "cos"
    assert ParseProviderScheme("https://x") == ""
    handle, ok = ParseResourcePath("resource://xifDo7NTSL300Lp1goVutw")
    assert ok and handle == "xifDo7NTSL300Lp1goVutw"
    assert not ParseResourcePath("resource://short")[1]
    assert is_stored_image_url("local://a.png")
    assert is_stored_image_url("storage://b/minio://bucket/a.png")
    assert is_stored_image_url("resource://xifDo7NTSL300Lp1goVutw")
    assert not is_stored_image_url("https://cdn.example/a.png")


def test_local_file_service_normalize_and_get(tmp_path, monkeypatch):
    from ragbase.storageurl import LocalFileService

    root = tmp_path / "files"
    target = root / "10000" / "doc1" / "file.md"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"hello-img")
    svc = LocalFileService(str(root), "")

    assert Path(svc.normalize_path_for_base("local://10000/doc1/file.md")).as_posix().endswith(
        "10000/doc1/file.md"
    )
    scoped = "storage://3ac51020-0fe9-4eb6-a58e-e3f8eaee9d04/local://10000/doc1/file.md"
    assert Path(svc.normalize_path_for_base(scoped)).as_posix().endswith("10000/doc1/file.md")
    assert svc.GetFile("local://10000/doc1/file.md") == b"hello-img"
    assert svc.GetFile(scoped) == b"hello-img"
    assert svc.GetFileURL("local://1/abc/img.png") == "local://1/abc/img.png"

    monkeypatch.setenv("APP_EXTERNAL_URL", "https://ragbase.example.com")
    monkeypatch.delenv("SYSTEM_SIGNING_KEY", raising=False)
    monkeypatch.delenv("SYSTEM_AES_KEY", raising=False)
    # 无签名密钥：对照官方退回 local://
    svc_no_key = LocalFileService(str(root), "https://ragbase.example.com")
    assert svc_no_key.GetFileURL("local://7/abc/img.png") == "local://7/abc/img.png"

    monkeypatch.setenv("SYSTEM_AES_KEY", "ragbase-test-aes-key-32bytes!!!")
    svc2 = LocalFileService(str(root), "https://ragbase.example.com")
    url = svc2.GetFileURL("local://7/abc/img.png")
    assert url.startswith("https://ragbase.example.com/api/v1/files/presigned?")
    assert "file_path=" in url and "tenant_id=7" in url and "sig=" in url


def test_file_service_resolver_local_and_storage_backend(monkeypatch):
    from ragbase.storageurl import LocalFileService, NewFileServiceResolver, NewRewriter

    monkeypatch.setenv("APP_EXTERNAL_URL", "https://cdn.example")
    monkeypatch.setenv("SYSTEM_AES_KEY", "ragbase-test-aes-key-32bytes!!!")
    default = LocalFileService("/data/files", "https://cdn.example")
    calls: list[tuple] = []

    class Backend:
        def ResolveFileService(self, tenant, backend_id, provider, local_base_dir=""):
            calls.append((getattr(tenant, "ID", None), backend_id, provider))

            class Svc:
                def GetFileURL(self, ref: str) -> str:
                    return f"https://{backend_id}.example/signed.png"

            return Svc(), provider

    tenant = type("T", (), {"ID": 7})()
    resolver = NewFileServiceResolver(tenant, default, Backend())
    # 无 backend 包装：允许回退到 local FileService
    svc = resolver.ResolveFileService("local://7/a.png")
    assert svc is not None
    assert "https://" in svc.GetFileURL("local://7/a.png")

    # 有 backend：必须走 storageResolver，失败不回退
    class FailBackend:
        def ResolveFileService(self, tenant, backend_id, provider, local_base_dir=""):
            raise RuntimeError("no backend")

    r2 = NewFileServiceResolver(tenant, default, FailBackend())
    assert r2.ResolveFileService("storage://be-x/oss://bucket/7/a.png") is None

    r3 = NewFileServiceResolver(tenant, default, Backend())
    w = NewRewriter(r3, "TEST")
    out = w.String("![x](storage://oss-a/oss://bucket/7/exports/a.png)")
    assert "https://oss-a.example/signed.png" in out
    assert calls[-1][1] == "oss-a"


def test_read_chunk_image_reads_first_from_file_service(tmp_path):
    from ragbase.services.knowledge_base import KnowledgeBaseService
    from ragbase.store.db import make_ragbase_session_factory

    reads: list[str] = []

    class Files:
        def GetFile(self, path: str) -> bytes:
            reads.append(path)
            return b"png bytes"

    factory = make_ragbase_session_factory(f"sqlite:///{tmp_path / 'kb.db'}")
    session = factory()
    svc = KnowledgeBaseService(session, file_svc=Files())
    result = {
        "id": "c1",
        "knowledge_base_id": "kb-1",
        "image_info": json.dumps(
            [{"url": "local://a.png"}, {"url": "local://b.png"}],
            ensure_ascii=False,
        ),
    }
    assert svc.ReadChunkImage(result) == b"png bytes"
    assert reads == ["local://a.png"]
    session.close()


def test_read_chunk_image_refuses_oversized_and_empty(tmp_path):
    from ragbase.services.knowledge_base import KnowledgeBaseService
    from ragbase.store.db import make_ragbase_session_factory

    max_bytes = 32 << 20

    class Huge:
        def GetFile(self, path: str) -> bytes:
            return b"\x01" * (max_bytes + 1)

    factory = make_ragbase_session_factory(f"sqlite:///{tmp_path / 'kb2.db'}")
    session = factory()
    svc = KnowledgeBaseService(session, file_svc=Huge())
    with pytest.raises(ValueError, match="larger than"):
        svc.ReadChunkImage(
            {
                "id": "c1",
                "knowledge_base_id": "kb-1",
                "image_info": json.dumps([{"url": "local://huge.png"}]),
            }
        )
    with pytest.raises(ValueError, match="carries no image"):
        svc.ReadChunkImage({"id": "c2", "image_info": ""})
    with pytest.raises(ValueError, match="no image URL"):
        svc.ReadChunkImage(
            {"id": "c3", "image_info": json.dumps([{"url": ""}])}
        )
    session.close()


def test_read_chunk_image_storage_scoped_local_path(tmp_path, monkeypatch):
    from ragbase.services.knowledge_base import KnowledgeBaseService
    from ragbase.store.db import make_ragbase_session_factory

    root = tmp_path / "store"
    f = root / "1" / "exports" / "a.png"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"scoped-png")
    monkeypatch.setenv("LOCAL_STORAGE_BASE_DIR", str(root))

    factory = make_ragbase_session_factory(f"sqlite:///{tmp_path / 'kb3.db'}")
    session = factory()
    svc = KnowledgeBaseService(session)
    data = svc.ReadChunkImage(
        {
            "id": "c1",
            "knowledge_base_id": "kb-1",
            "image_info": json.dumps(
                [{"url": "storage://backend-local/local://1/exports/a.png"}]
            ),
        }
    )
    assert data == b"scoped-png"
    session.close()


def test_new_request_rewriter_uses_default_local_svc(monkeypatch):
    from ragbase.storageurl import LocalFileService, NewRequestRewriter

    monkeypatch.setenv("APP_EXTERNAL_URL", "https://app.example")
    monkeypatch.setenv("SYSTEM_AES_KEY", "ragbase-test-aes-key-32bytes!!!")
    svc = LocalFileService("/data/files", "https://app.example")
    w = NewRequestRewriter("public", default_svc=svc)
    assert w.Enabled()
    out = w.String("see ![x](local://7/a.png)")
    assert "https://app.example/api/v1/files/presigned" in out
    assert "local://" not in out

    assert not NewRequestRewriter("handle", default_svc=svc).Enabled()
