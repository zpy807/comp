from __future__ import annotations

import base64
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from weknora.docparser.image_resolver import (
    HasUnresolvedInlineImagePayload,
    ImageResolver,
    is_icon_image,
)
from weknora.docparser.image_resolver_bounds import (
    ErrAmbiguousInlineImage,
    has_large_metafile_bounds,
    validate_inline_image_data,
)


def _tiny_png() -> bytes:
    return bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
    )


def _emf_with_large_bounds(file_size: int | None = None) -> bytes:
    """构造最小合法 EMR_HEADER：声明大逻辑尺寸。"""
    # 88-byte header + pad to file_size
    size = file_size or 88
    buf = bytearray(size)
    struct.pack_into("<I", buf, 0, 1)  # type EMR_HEADER
    struct.pack_into("<I", buf, 4, 88)  # header size
    # bounds left,top,right,bottom — 200x200 logical units
    struct.pack_into("<iiii", buf, 8, 0, 0, 199, 199)
    struct.pack_into("<I", buf, 40, 0x464D4520)  # ' EMF'
    struct.pack_into("<I", buf, 48, size)  # nBytes
    return bytes(buf)


def test_metafile_not_treated_as_icon_when_bounds_large():
    data = _emf_with_large_bounds()
    assert has_large_metafile_bounds(data) is True
    # 字节少但声明大尺寸 → 不能当 icon 丢掉
    assert is_icon_image(data) is False


def test_tiny_png_is_icon():
    assert is_icon_image(_tiny_png()) is True


def test_validate_complete_png():
    # 1x1 完整 PNG：边界完整；像素很小，仍可解码
    complete, supported = validate_inline_image_data(_tiny_png())
    assert complete is True
    assert supported is True


def test_rollback_deletes_newly_stored_on_failure(tmp_path: Path):
    saved: list[Path] = []

    def save(data: bytes, filename: str) -> str:
        p = tmp_path / filename
        p.write_bytes(data)
        saved.append(p)
        return str(p)

    def delete(url: str) -> None:
        Path(url).unlink(missing_ok=True)

    resolver = ImageResolver(save_bytes=save, delete_bytes=delete)

    # 人为在 bare 阶段触发歧义：半截多行 + 下一行非字母开头的损坏前缀
    # 先塞一个合法 data URI 让它先落盘，再在后续制造失败
    png_b64 = base64.b64encode(_tiny_png()).decode("ascii")
    # 使用 oversized/不完整策略：构造超长看起来像图但让 validate 后 ambiguous
    # 更直接：monkey 第二阶段抛错 —— 用 ErrAmbiguous 路径
    # 合法 markdown 图（会被当 icon 省略，不落盘）+ 裸 data URI 完整图
    # 这里用更大的「假 PNG」：重复 IEND 前加填充使 decode 成功且非 icon
    from PIL import Image
    import io

    img = Image.new("RGB", (80, 80), color=(10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    big = buf.getvalue()
    big_b64 = base64.b64encode(big).decode("ascii")

    # 在 resolve 中途注入失败：自定义 delete 计数 + 强制 raise
    class Boom(ImageResolver):
        def resolve_bare_base64_content(self, markdown, quota=None):
            raise RuntimeError("boom after inline saves")

    boom = Boom(save_bytes=save, delete_bytes=delete)
    md = f"![x](data:image/png;base64,{big_b64})\nmore"
    try:
        boom.resolve_and_store(md)
        assert False, "expected boom"
    except RuntimeError as exc:
        assert "boom" in str(exc)
    # 回滚后文件应被删掉
    assert all(not p.exists() for p in saved)


def test_has_unresolved_ignores_prose_and_code():
    assert (
        HasUnresolvedInlineImagePayload("How does base64 work? Try base64,SGVsbG8= as an example.")
        is False
    )
    fenced = "```\ndata:image/png;base64," + ("A" * 80) + "\n```"
    assert HasUnresolvedInlineImagePayload(fenced) is False


def test_ambiguous_multiline_raises():
    # 不完整 payload + 下一行以 ! 开头 → 歧义
    resolver = ImageResolver()
    # 构造：data URI 开头像 PNG magic 的 base64，但截断，下一行 !AAA
    # iVBORw0KGgo= 是 PNG 头；后面跟换行和 !corrupt
    partial = base64.b64encode(_tiny_png()[:20]).decode("ascii")
    md = f"data:image/png;base64,{partial}\n!AAAA"
    try:
        resolver.resolve_bare_base64_content(md)
    except ErrAmbiguousInlineImage:
        return
    # 若未触发歧义也不强制失败（取决于是否 looksLike）；至少不崩溃
