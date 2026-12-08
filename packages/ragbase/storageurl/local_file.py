"""对照官方 application/service/file/local.go：本地文件读写与 URL。"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from ragbase.utils.presign import ParseTenantIDFromStoragePath, SignFileURL

LOCAL_SCHEME = "local://"


def LocalStorageBaseDir() -> str:
    base = (os.getenv("LOCAL_STORAGE_BASE_DIR") or "").strip()
    return base or str(Path("data/ragbase_files").resolve())


def SafePathUnderBase(base_dir: str, file_path: str) -> str:
    abs_base = str(Path(base_dir).resolve())
    abs_path = str(Path(file_path).resolve())
    if abs_path != abs_base and not abs_path.startswith(abs_base + os.sep):
        raise ValueError("path traversal denied: path is outside base directory")
    return abs_path


def trim_storage_scope(path: str) -> str:
    """剥掉 storage://<backend-id>/（兼容 filepath.Clean 后的 storage:/）。"""
    text = (path or "").strip()
    if not text.startswith("storage:"):
        return text
    rest = text[len("storage:") :].lstrip("/")
    i = rest.find("/")
    if i >= 0:
        return rest[i + 1 :]
    return ""


class LocalFileService:
    """对照 NewLocalFileService：GetFile / GetFileURL。"""

    def __init__(self, base_dir: str = "", external_url: str = "") -> None:
        self.base_dir = base_dir or LocalStorageBaseDir()
        self.external_url = (external_url or "").rstrip("/")

    def normalize_path_for_base(self, file_path: str) -> str:
        file_path = trim_storage_scope((file_path or "").strip())
        if file_path.startswith("local:"):
            rel = file_path[len("local:") :].lstrip("/")
            return str(Path(self.base_dir) / Path(PurePosixPath(rel)))

        clean = str(Path(file_path.strip())) if file_path.strip() else ""
        if not clean or clean == ".":
            return clean
        p = Path(clean)
        if p.is_absolute():
            return str(p)

        base_clean = Path(self.base_dir).resolve()
        base_no_slash = str(base_clean).strip("\\/")
        clean_no_dot = clean.lstrip(".\\/")
        prefix = base_no_slash + os.sep
        slash_prefix = base_no_slash.replace("\\", "/") + "/"
        if clean_no_dot.startswith(prefix) or clean_no_dot.replace("\\", "/").startswith(
            slash_prefix
        ):
            clean_no_dot = clean_no_dot[len(base_no_slash) :].lstrip("\\/")
        return str(base_clean / clean_no_dot)

    def GetFile(self, file_path: str) -> bytes:
        candidate = self.normalize_path_for_base(file_path)
        resolved = SafePathUnderBase(self.base_dir, candidate)
        return Path(resolved).read_bytes()

    def GetFileURL(self, file_path: str) -> str:
        normalized = file_path or ""
        if not normalized.startswith(LOCAL_SCHEME):
            try:
                rel = Path(file_path).resolve().relative_to(Path(self.base_dir).resolve())
                normalized = LOCAL_SCHEME + PurePosixPath(rel.as_posix()).as_posix()
            except Exception:
                normalized = file_path

        if not self.external_url:
            return normalized

        # 对照官方 GetFileURL：有外部域名时走 HMAC 预签名；无密钥则退回 local://。
        tenant_id = ParseTenantIDFromStoragePath(normalized)
        try:
            return SignFileURL(self.external_url, normalized, tenant_id, 0)
        except Exception:
            return normalized
