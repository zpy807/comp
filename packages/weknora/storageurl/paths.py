"""对照官方 types.ParseStorageBackendPath / ParseProviderScheme / ParseResourcePath。"""

from __future__ import annotations

STORAGE_BACKEND_SCHEME = "storage://"
RESOURCE_SCHEME = "resource://"
RESOURCE_HANDLE_LENGTH = 22
_PROVIDERS = ("local", "minio", "cos", "tos", "s3", "oss", "ks3", "obs", "dummy")


def BuildStorageBackendPath(backend_id: str, provider_path: str) -> str:
    return f"{STORAGE_BACKEND_SCHEME}{(backend_id or '').strip()}/{provider_path}"


def ParseStorageBackendPath(path: str) -> tuple[str, str, bool]:
    if not (path or "").startswith(STORAGE_BACKEND_SCHEME):
        return "", "", False
    rest = path[len(STORAGE_BACKEND_SCHEME) :]
    parts = rest.split("/", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return "", "", False
    return parts[0], parts[1], True


def ParseProviderScheme(file_path: str) -> str:
    path = file_path or ""
    _, inner, ok = ParseStorageBackendPath(path)
    if ok:
        path = inner
    for provider in _PROVIDERS:
        if path.startswith(f"{provider}://"):
            return provider
    return ""


def ParseResourcePath(value: str) -> tuple[str, bool]:
    text = (value or "").strip()
    if not text.startswith(RESOURCE_SCHEME):
        return "", False
    handle = text[len(RESOURCE_SCHEME) :]
    if len(handle) != RESOURCE_HANDLE_LENGTH:
        return "", False
    for ch in handle:
        if not (ch.isalnum() or ch in "_-"):
            return "", False
    return handle, True


def is_stored_image_url(image_url: str) -> bool:
    """对照 knowledge_image_reader.isStoredImageURL。"""
    _, is_res = ParseResourcePath(image_url)
    return is_res or bool(ParseProviderScheme(image_url))
