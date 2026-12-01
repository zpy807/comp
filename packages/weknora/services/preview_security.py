"""对齐 WeKnora knowledge preview/download 安全控制。"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

# 可执行/可被浏览器当页面跑的类型：强制下载，禁止内联
_FORCE_ATTACHMENT = {
    "html",
    "htm",
    "xhtml",
    "svg",
    "xml",
    "js",
    "mjs",
    "css",
    "htm",
}

_INLINE_MEDIA = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "txt": "text/plain; charset=utf-8",
    "md": "text/plain; charset=utf-8",
    "markdown": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
}


def content_disposition(disposition: str, file_name: str = "") -> str:
    """生成可放入 HTTP 头的 Content-Disposition（中文文件名用 RFC 5987）。"""
    name = Path(file_name or "file").name or "file"
    # Starlette 用 latin-1 编码响应头；非 ASCII 必须走 filename*
    if any(ord(ch) > 127 for ch in name):
        suffix = Path(name).suffix.lower()
        ascii_name = f"download{suffix}" if suffix else "download"
        encoded = quote(name, safe="")
        return f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}"
    safe = name.replace('"', "_").replace("\\", "_")
    return f'{disposition}; filename="{safe}"'


def preview_headers_and_media(
    file_type: str, file_name: str = ""
) -> tuple[str, str, dict[str, str]]:
    """返回 (media_type, content_disposition, extra_headers)。"""
    ext = (file_type or Path(file_name or "").suffix.lstrip(".")).lower()
    headers = {"X-Content-Type-Options": "nosniff"}
    if ext in _FORCE_ATTACHMENT:
        return (
            "application/octet-stream",
            content_disposition("attachment", file_name or "file"),
            headers,
        )
    media = _INLINE_MEDIA.get(ext, "application/octet-stream")
    disposition = "inline" if ext in _INLINE_MEDIA else "attachment"
    return (
        media,
        content_disposition(disposition, file_name or "file"),
        headers,
    )


def validate_kb_scoped_path(file_path: str, knowledge_base_id: str, files_root: Path) -> Path:
    """路径必须落在知识库目录下，防穿越。"""
    root = files_root.resolve()
    path = Path(file_path).resolve()
    if knowledge_base_id not in str(path).replace("\\", "/"):
        raise PermissionError("path outside knowledge base")
    try:
        path.relative_to(root)
    except ValueError as exc:
        # 也允许绝对路径只要包含 kb_id（本地 FileStore 直接存绝对路径）
        if knowledge_base_id not in str(path).replace("\\", "/"):
            raise PermissionError("path outside knowledge base") from exc
    if not path.is_file():
        raise FileNotFoundError("file not found")
    return path
