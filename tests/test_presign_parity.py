"""对照官方 internal/utils/presign.go：SignFileURL / VerifyFileURLSig 同题金标。"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse


def test_sign_file_url_roundtrip(monkeypatch):
    from weknora.utils.presign import SignFileURL, VerifyFileURLSig

    monkeypatch.setenv("SYSTEM_SIGNING_KEY", "")
    monkeypatch.setenv("SYSTEM_AES_KEY", "weknora-test-aes-key-32bytes!!!")

    signed = SignFileURL(
        "https://weknora.example.com",
        "local://1/abc/img.png",
        1,
        ttl_sec=3600,
    )
    assert "https://weknora.example.com/api/v1/files/presigned" in signed
    q = parse_qs(urlparse(signed).query)
    assert q["file_path"][0] == "local://1/abc/img.png"
    assert q["tenant_id"][0] == "1"
    assert q["sig"][0]
    assert VerifyFileURLSig(
        q["file_path"][0],
        int(q["tenant_id"][0]),
        q["expires"][0],
        q["sig"][0],
    )


def test_sign_file_url_no_key(monkeypatch):
    from weknora.utils.presign import SignFileURL

    monkeypatch.setenv("SYSTEM_SIGNING_KEY", "")
    monkeypatch.setenv("SYSTEM_AES_KEY", "")
    try:
        SignFileURL("https://example.com", "local://1/img.png", 1, 0)
        assert False, "expected error"
    except ValueError as exc:
        assert "SYSTEM_AES_KEY" in str(exc)


def test_verify_expired_and_tampered(monkeypatch):
    from weknora.utils.presign import SystemHMACKey, VerifyFileURLSig, _sign_payload
    import time

    monkeypatch.setenv("SYSTEM_SIGNING_KEY", "")
    monkeypatch.setenv("SYSTEM_AES_KEY", "weknora-test-aes-key-32bytes!!!")
    key = SystemHMACKey()
    assert key is not None

    file_path = "local://1/img.png"
    expired = int(time.time()) - 3600
    sig = _sign_payload(key, file_path, 1, expired)
    assert not VerifyFileURLSig(file_path, 1, str(expired), sig)

    ok_exp = int(time.time()) + 3600
    good = _sign_payload(key, file_path, 1, ok_exp)
    assert VerifyFileURLSig(file_path, 1, str(ok_exp), good)
    assert not VerifyFileURLSig("local://2/img.png", 1, str(ok_exp), good)


def test_parse_tenant_id_from_storage_path():
    from weknora.utils.presign import ParseTenantIDFromStoragePath

    assert ParseTenantIDFromStoragePath("local://7/abc/img.png") == 7
    assert ParseTenantIDFromStoragePath(
        "storage://be-1/local://42/exports/a.png"
    ) == 42
    assert ParseTenantIDFromStoragePath("https://cdn.example/a.png") == 0
