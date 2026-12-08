"""模型凭据落盘：有 SYSTEM_AES_KEY 时用 AES-GCM，否则 base64 标记。

列表/详情响应绝不返回明文，只报 credentials.configured。
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
from typing import Optional

_B64_PREFIX = "b64:"
_AES_PREFIX = "aesgcm:"


def _aes_key() -> Optional[bytes]:
    raw = (os.getenv("SYSTEM_AES_KEY") or os.getenv("RAGBASE_AES_KEY") or "").strip()
    if not raw:
        return None
    # 接受 32 字节原始、hex、或任意字符串经 sha256 派生
    if len(raw) == 64:
        try:
            return bytes.fromhex(raw)
        except ValueError:
            pass
    try:
        decoded = base64.b64decode(raw, validate=True)
        if len(decoded) in (16, 24, 32):
            return decoded
    except Exception:
        pass
    return hashlib.sha256(raw.encode("utf-8")).digest()


def encrypt_secret(plaintext: str) -> str:
    """加密后写入 parameters；空串保持空串。"""
    if not plaintext:
        return ""
    key = _aes_key()
    if key is None:
        return _B64_PREFIX + base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        nonce = secrets.token_bytes(12)
        ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
        blob = base64.b64encode(nonce + ct).decode("ascii")
        return _AES_PREFIX + blob
    except Exception:
        return _B64_PREFIX + base64.b64encode(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(stored: str) -> str:
    """解密；坏密文返回空串（对齐 Go 宽松 Scan）。"""
    if not stored:
        return ""
    if stored.startswith(_AES_PREFIX):
        key = _aes_key()
        if key is None:
            return ""
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            raw = base64.b64decode(stored[len(_AES_PREFIX) :])
            nonce, ct = raw[:12], raw[12:]
            return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8")
        except Exception:
            return ""
    if stored.startswith(_B64_PREFIX):
        try:
            return base64.b64decode(stored[len(_B64_PREFIX) :]).decode("utf-8")
        except Exception:
            return ""
    # 历史明文兼容：直接返回
    return stored


def has_secret(stored: str) -> bool:
    return bool(decrypt_secret(stored) or (stored and not stored.startswith((_AES_PREFIX, _B64_PREFIX))))
