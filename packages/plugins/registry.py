"""应用/材料类型/规则包扩展注册表（编制表预留位）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class MaterialTypePlugin:
    code: str
    label: str
    description: str = ""
    enabled: bool = True
    audit_supported: bool = False  # 编制表首期 False


@dataclass
class AppPlugin:
    code: str
    label: str
    description: str = ""
    enabled: bool = True


_MATERIAL_TYPES: dict[str, MaterialTypePlugin] = {
    "duty_list": MaterialTypePlugin(
        code="duty_list",
        label="职责清单",
        description="各部门职责互核（首期主业务）",
        enabled=True,
        audit_supported=True,
    ),
    "staffing_table": MaterialTypePlugin(
        code="staffing_table",
        label="编制表",
        description="人数/职数/资源经费（首期仅预留，不做审核规则）",
        enabled=True,
        audit_supported=False,
    ),
}

_APPS: dict[str, AppPlugin] = {
    "duty_audit": AppPlugin("duty_audit", "职责清单审核", "多部门职责互核", True),
    "staffing_audit": AppPlugin(
        "staffing_audit", "编制表审查", "预留应用位，首期不启用审核", False
    ),
}

_OCR_ADAPTERS: dict[str, dict[str, Any]] = {
    "none": {
        "code": "none",
        "label": "未启用 OCR",
        "available": True,
        "installed": True,
        "desc": "纯文本抽取；扫描件进待确认",
    },
    "paddle_ocr_stub": {
        "code": "paddle_ocr_stub",
        "label": "版面/OCR（可装）",
        "available": False,
        "installed": False,
        "desc": "内网可装 PaddleOCR/版面增强；当前标记为可装未开",
        "how_to_enable": "安装内网 OCR 组件后设置 DUTY_OCR_ADAPTER=paddle_ocr_stub 并实现适配器",
    },
}


def list_material_types() -> list[dict]:
    return [
        {
            "code": m.code,
            "label": m.label,
            "description": m.description,
            "enabled": m.enabled,
            "audit_supported": m.audit_supported,
        }
        for m in _MATERIAL_TYPES.values()
    ]


def list_apps() -> list[dict]:
    return [
        {
            "code": a.code,
            "label": a.label,
            "description": a.description,
            "enabled": a.enabled,
        }
        for a in _APPS.values()
    ]


def list_ocr_adapters() -> list[dict]:
    return list(_OCR_ADAPTERS.values())


def register_material_type(plugin: MaterialTypePlugin) -> None:
    _MATERIAL_TYPES[plugin.code] = plugin
