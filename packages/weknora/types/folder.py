"""对齐 WeKnora internal/types/knowledge_folder.go。"""

from __future__ import annotations

MAX_KNOWLEDGE_FOLDER_DEPTH = 16
MAX_KNOWLEDGE_FOLDER_PATH_LENGTH = 1024
MAX_KNOWLEDGE_FOLDER_SEGMENT_LENGTH = 128

FOLDER_SCOPE_ANY = ""
FOLDER_SCOPE_EXACT = "exact"
FOLDER_SCOPE_SUBTREE = "subtree"


def normalize_knowledge_folder_path(raw: str | None) -> str:
    if not raw:
        return ""
    raw = str(raw).replace("\\", "/")
    segments: list[str] = []
    for segment in raw.split("/"):
        segment = segment.strip().rstrip(". ")
        if not segment or segment in (".", ".."):
            continue
        if len(segment) > MAX_KNOWLEDGE_FOLDER_SEGMENT_LENGTH:
            cut = MAX_KNOWLEDGE_FOLDER_SEGMENT_LENGTH
            while cut > 0 and (ord(segment[cut - 1]) & 0xC0) == 0x80:
                cut -= 1
            segment = segment[:cut].strip()
        if not segment:
            continue
        segments.append(segment)
        if len(segments) >= MAX_KNOWLEDGE_FOLDER_DEPTH:
            break
    path = "/".join(segments)
    while len(path) > MAX_KNOWLEDGE_FOLDER_PATH_LENGTH and segments:
        segments = segments[:-1]
        path = "/".join(segments)
    return path


def split_knowledge_relative_path(raw: str) -> tuple[str, str]:
    normalized = (raw or "").replace("\\", "/")
    idx = normalized.rfind("/")
    if idx < 0:
        return "", normalized.strip()
    return normalize_knowledge_folder_path(normalized[:idx]), normalized[idx + 1 :].strip()


def knowledge_folder_name(path: str) -> str:
    if not path:
        return ""
    idx = path.rfind("/")
    return path[idx + 1 :] if idx >= 0 else path


def is_knowledge_folder_ancestor(ancestor: str, path: str) -> bool:
    a = normalize_knowledge_folder_path(ancestor)
    p = normalize_knowledge_folder_path(path)
    if not a:
        return bool(p)
    return p == a or p.startswith(a + "/")


def rewrite_folder_prefix(path: str, old: str, new: str) -> str:
    """把 old 前缀改成 new；用于文件夹重命名/移动。"""
    path = normalize_knowledge_folder_path(path)
    old = normalize_knowledge_folder_path(old)
    new = normalize_knowledge_folder_path(new)
    if path == old:
        return new
    if old and path.startswith(old + "/"):
        rest = path[len(old) + 1 :]
        return normalize_knowledge_folder_path(f"{new}/{rest}" if new else rest)
    return path
