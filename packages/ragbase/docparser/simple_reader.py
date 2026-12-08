"""对齐 Go SimpleFormatReader：md/txt/csv/json/图片/音频快速路径。"""

from __future__ import annotations

import base64
import csv
import io
import json
from typing import Any
from urllib.parse import quote

from ragbase.docreader.models import Document
from ragbase.docreader.utils.endecode import decode_bytes

SIMPLE_TYPES = {
    "txt",
    "text",
    "md",
    "markdown",
    "json",
    "csv",
    "jpg",
    "jpeg",
    "png",
    "gif",
    "bmp",
    "tiff",
    "webp",
    "mp3",
    "wav",
    "m4a",
    "flac",
    "ogg",
    "aac",
}

_CSV_MD_LIMIT = 64 * 1024 * 1024
_DEFAULT_JSON_CHUNK = 1536
_MIN_JSON_CHUNK = _DEFAULT_JSON_CHUNK - 200


def parse_simple(file_name: str, file_type: str, content: bytes) -> Document | None:
    ft = (file_type or "").lower().lstrip(".")
    if ft not in SIMPLE_TYPES:
        return None
    if ft in ("md", "markdown"):
        # 对齐 Go SimpleFormatReader：markdown 直接解码，不走 PipelineParser
        return Document(content=decode_bytes(content))
    if ft in ("txt", "text"):
        return _text_doc(content)
    if ft == "json":
        return _json_doc(content)
    if ft == "csv":
        return _csv_doc(file_name, content)
    if ft in ("jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp"):
        return _image_doc(file_name, content)
    return Document(
        content=f"[Audio file: {file_name}]",
        metadata={"needs_asr": True, "file_type": ft, "is_audio": True},
    )


def _text_doc(content: bytes) -> Document:
    text = decode_bytes(content)
    blocks = []
    offset = 0
    parts = []
    for para in text.split("\n\n"):
        if not para.strip():
            continue
        start = offset
        parts.append(para)
        end = start + len(para)
        blocks.append(
            {
                "start": start,
                "end": end,
                "locator": {"type": "text", "start": start, "end": end},
            }
        )
        offset = end + 2
    return Document(content="\n\n".join(parts) if parts else text, source_blocks=blocks)


def _json_doc(content: bytes) -> Document:
    data = content[3:] if content.startswith(b"\xef\xbb\xbf") else content
    if not data.strip():
        raise RuntimeError("empty JSON content")
    try:
        obj = json.loads(data.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("invalid JSON content") from exc
    text = _json_to_markdown(obj)
    return Document(content=text, metadata={"source_format": "json"})


def _json_to_markdown(obj: Any) -> str:
    normalized = _list_to_dict(obj)
    if _json_size(normalized) <= _DEFAULT_JSON_CHUNK:
        return _wrap_json(_format_value(normalized))
    chunks = _recursive_json_split(normalized, [], [{}])
    blocks = [_wrap_json(_format_value(c)) for c in chunks if c]
    return "\n\n".join(blocks) if blocks else _wrap_json(_format_value(normalized))


def _list_to_dict(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _list_to_dict(v) for k, v in data.items()}
    if isinstance(data, list):
        return {str(i): _list_to_dict(v) for i, v in enumerate(data)}
    return data


def _recursive_json_split(data: Any, path: list[str], chunks: list[dict]) -> list[dict]:
    if not isinstance(data, dict):
        if path and chunks:
            _set_nested(chunks[-1], path, data)
        return chunks
    for key in _sorted_keys(data):
        value = data[key]
        new_path = path + [key]
        chunk_size = _json_size(chunks[-1])
        item_size = _json_size({key: value})
        remaining = _DEFAULT_JSON_CHUNK - chunk_size
        if item_size <= remaining:
            _set_nested(chunks[-1], new_path, value)
            continue
        if chunk_size >= _MIN_JSON_CHUNK:
            chunks.append({})
        normalized = _list_to_dict(value)
        if isinstance(normalized, dict) and _can_split_dict(normalized):
            chunks = _recursive_json_split(normalized, new_path, chunks)
        else:
            _set_nested(chunks[-1], new_path, value)
    return chunks


def _set_nested(d: dict, path: list[str], value: Any) -> None:
    cur = d
    for key in path[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[path[-1]] = value


def _can_split_dict(d: dict) -> bool:
    while len(d) == 1:
        only = next(iter(d.values()))
        if not isinstance(only, dict):
            return False
        d = only
    return len(d) > 1


def _sorted_keys(m: dict) -> list[str]:
    keys = list(m.keys())
    if all(_is_int(k) for k in keys):
        return sorted(keys, key=lambda k: (int(k), k))
    return sorted(keys)


def _is_int(s: str) -> bool:
    try:
        int(s)
        return True
    except Exception:
        return False


def _json_size(v: Any) -> int:
    return len(json.dumps(v, ensure_ascii=False, separators=(",", ":")))


def _format_value(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, indent=2)


def _wrap_json(content: str) -> str:
    return f"```json\n{content}\n```"


def _csv_doc(file_name: str, content: bytes) -> Document:
    if content.startswith(b"\xef\xbb\xbf"):
        content = content[3:]
    text = decode_bytes(content)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return Document(content="", metadata={"source_format": "csv"})
    width = max(len(r) for r in rows)
    lines = []
    header = rows[0] + [""] * (width - len(rows[0]))
    lines.append("| " + " | ".join(_esc(c) for c in header) + " |")
    lines.append("| " + " | ".join(["---"] * width) + " |")
    for row in rows[1:]:
        cells = row + [""] * (width - len(row))
        lines.append("| " + " | ".join(_esc(c) for c in cells) + " |")
    md = "\n".join(lines)
    if len(md.encode("utf-8")) > _CSV_MD_LIMIT:
        raise RuntimeError("CSV markdown exceeds 64 MiB limit")
    return Document(content=md, metadata={"source_format": "csv", "file_name": file_name})


def _image_doc(file_name: str, content: bytes) -> Document:
    name = file_name or "image.png"
    ref = "images/" + quote(name, safe="")
    alt = (
        name.replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    return Document(
        content=f"![{alt}]({ref})",
        images={ref: base64.b64encode(content).decode("ascii")},
        metadata={"source_format": "image", "file_name": name},
    )


def _esc(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r\n", "<br />")
        .replace("\n", "<br />")
        .replace("\r", "<br />")
    )
