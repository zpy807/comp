"""租户级解析引擎配置（进程内共享，供 API 与入库共用）。"""

from __future__ import annotations

from typing import Any

_PARSER_ENGINE_CONFIG: dict[str, Any] = {}


def get_parser_engine_config() -> dict[str, Any]:
    return dict(_PARSER_ENGINE_CONFIG)


def set_parser_engine_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    _PARSER_ENGINE_CONFIG.clear()
    if cfg:
        _PARSER_ENGINE_CONFIG.update(cfg)
    return get_parser_engine_config()


def default_parser_engine_config() -> dict[str, Any]:
    return {
        "mineru_endpoint": "",
        "mineru_server_api_key": "",
        "mineru_tier": "",
        "mineru_parse_method": "auto",
        "mineru_model": "pipeline",
        "mineru_enable_formula": True,
        "mineru_enable_table": True,
        "mineru_language": "ch",
        "mineru_cloud_api_key": "",
        "mineru_api_key": "",
        "mineru_cloud_endpoint": "",
        "mineru_cloud_model": "pipeline",
        "mineru_cloud_enable_ocr": True,
        "mineru_cloud_enable_formula": True,
        "mineru_cloud_enable_table": True,
        "mineru_cloud_language": "ch",
        "paddleocr_vl_endpoint": "",
        "paddleocr_vl_use_seal_recognition": True,
        "paddleocr_vl_use_chart_recognition": False,
        "paddleocr_vl_cloud_token": "",
        "paddleocr_vl_cloud_endpoint": "",
        "paddleocr_vl_cloud_base_url": "",
        "paddleocr_vl_cloud_model": "PaddleOCR-VL-1.6",
        "paddleocr_vl_cloud_use_seal_recognition": True,
        "paddleocr_vl_cloud_use_chart_recognition": False,
    }
