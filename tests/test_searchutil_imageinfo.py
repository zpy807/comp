"""对照 searchutil 图像信息：过滤、裁剪、聊天 enrich。"""

from __future__ import annotations

import json

from weknora.searchutil.imageinfo import (
    clear_image_info_text_matching_body,
    enrich_content_with_image_info_for_chat,
    filter_image_info_by_content_urls,
    image_urls_in_content,
    is_image_child_chunk_type,
    prune_markdown_images_by_image_info,
)


def test_is_image_child_types():
    assert is_image_child_chunk_type("image_ocr")
    assert is_image_child_chunk_type("image_caption")
    assert is_image_child_chunk_type("image_vector")
    assert not is_image_child_chunk_type("text")


def test_image_urls_markdown_and_html():
    content = '见 ![a](https://a/x.png) 与 <img src="https://b/y.png" alt="b">'
    urls = image_urls_in_content(content)
    assert "https://a/x.png" in urls
    assert "https://b/y.png" in urls


def test_filter_and_prune_by_urls():
    info = json.dumps(
        [
            {"url": "https://keep/me.png", "ocr_text": "KEEP"},
            {"url": "https://drop/me.png", "ocr_text": "DROP"},
        ],
        ensure_ascii=False,
    )
    content = "正文 ![x](https://keep/me.png) 结束"
    filtered = filter_image_info_by_content_urls(content, info)
    data = json.loads(filtered)
    assert len(data) == 1
    assert data[0]["url"] == "https://keep/me.png"

    pruned = prune_markdown_images_by_image_info(
        "A ![k](https://keep/me.png) B ![d](https://drop/me.png) C",
        filtered,
    )
    assert "https://keep/me.png" in pruned
    assert "https://drop/me.png" not in pruned


def test_clear_matching_ocr_body():
    info = json.dumps([{"url": "u", "ocr_text": "ABC", "caption": "cap"}])
    out = clear_image_info_text_matching_body(info, "ABC", "image_ocr")
    data = json.loads(out)
    assert data[0]["ocr_text"] == ""
    assert data[0]["caption"] == "cap"


def test_enrich_for_chat_injects_metadata():
    content = "见图 ![面板](https://img/panel.png)"
    info = json.dumps(
        [
            {
                "url": "https://img/panel.png",
                "caption": "设备面板",
                "ocr_text": "SN-001",
            }
        ],
        ensure_ascii=False,
    )
    out = enrich_content_with_image_info_for_chat(content, info)
    assert "![面板](https://img/panel.png)" in out
    assert "Image caption" in out
    assert "设备面板" in out
    assert "SN-001" in out
    # 无匹配的图信息不追加
    out2 = enrich_content_with_image_info_for_chat(
        "无图文本",
        json.dumps([{"url": "https://other.png", "caption": "x"}]),
    )
    assert out2 == "无图文本"
