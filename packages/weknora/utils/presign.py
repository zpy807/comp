"""对照官方 internal/utils/presign.go：本地文件 HMAC 预签名 URL。"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from urllib.parse import urlencode

PRESIGN_PATH = "/api/v1/files/presigned"
PRESIGN_DEFAULT_TTL_SEC = 2 * 60 * 60
_EXAMPLE_KEYS = frozenset(
    {
        "weknora-system-aes-key-32bytes!!",
        "your-32-byte-long-encryption-key!",
    }
)


def SystemHMACKey() -> bytes | None:
    """SYSTEM_SIGNING_KEY，否则 SYSTEM_AES_KEY；过短或示例值返回 None。"""
    key = (os.getenv("SYSTEM_SIGNING_KEY") or "").strip()
    if not key:
        key = (os.getenv("SYSTEM_AES_KEY") or "").strip()
    if len(key) < 16 or key in _EXAMPLE_KEYS:
        return None
    return key.encode("utf-8")


def _sign_payload(key: bytes, file_path: str, tenant_id: int, expires: int) -> str:
    payload = f"file_path={file_path}&tenant_id={tenant_id}&expires={expires}"
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def SignFileURL(
    base_url: str,
    file_path: str,
    tenant_id: int,
    ttl_sec: int = 0,
) -> str:
    """生成 /api/v1/files/presigned?... 签名链接；无密钥则抛错。"""
    key = SystemHMACKey()
    if key is None:
        raise ValueError("presign: SYSTEM_AES_KEY not configured")
    ttl = int(ttl_sec) if ttl_sec and ttl_sec > 0 else PRESIGN_DEFAULT_TTL_SEC
    expires = int(time.time()) + ttl
    sig = _sign_payload(key, file_path, int(tenant_id), expires)
    base = (base_url or "").rstrip("/")
    if not base:
        raise ValueError("presign: invalid base URL")
    query = urlencode(
        {
            "file_path": file_path,
            "tenant_id": str(int(tenant_id)),
            "expires": str(expires),
            "sig": sig,
        }
    )
    return f"{base}{PRESIGN_PATH}?{query}"


def VerifyFileURLSig(
    file_path: str,
    tenant_id: int,
    expires_str: str,
    sig: str,
) -> bool:
    key = SystemHMACKey()
    if key is None:
        return False
    try:
        expires = int(expires_str)
    except (TypeError, ValueError):
        return False
    if int(time.time()) > expires:
        return False
    expected = _sign_payload(key, file_path, int(tenant_id), expires)
    return hmac.compare_digest(expected, str(sig or ""))


def ParseTenantIDFromStoragePath(file_path: str) -> int:
    """从 provider://... 路径里扫第一个数字段当租户 ID。"""
    text = (file_path or "").strip()
    if text.startswith("storage:"):
        rest = text[len("storage:") :].lstrip("/")
        i = rest.find("/")
        text = rest[i + 1 :] if i >= 0 else rest
    if "://" not in text:
        return 0
    _, rest = text.split("://", 1)
    for part in rest.split("/"):
        if part.isdigit():
            try:
                return int(part)
            except ValueError:
                continue
    return 0


__all__ = [
    "PRESIGN_PATH",
    "PRESIGN_DEFAULT_TTL_SEC",
    "SystemHMACKey",
    "SignFileURL",
    "VerifyFileURLSig",
    "ParseTenantIDFromStoragePath",
]
