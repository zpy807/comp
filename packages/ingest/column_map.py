"""职责表列名对照：把五花八门的表头映射到标准字段。"""

from __future__ import annotations

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "seq": ("序号", "编号", "seq", "no"),
    "department_name": ("部门名称", "部门", "单位", "院系", "实施主体", "department"),
    "office_name": ("内设机构", "处室", "科室", "办公室", "office"),
    "matter_title": (
        "事项名称",
        "职权名称",
        "权力名称",
        "职权事项",
        "事项",
        "职责事项",
        "工作事项",
        "title",
        "matter",
    ),
    "duty_text": ("职责内容", "内容", "职责表述", "正文", "duty", "text"),
    "role": ("责任角色", "角色", "主办配合", "主责配合", "role"),
    "basis": ("设定依据（模拟）", "设定依据", "实施依据", "依据", "basis"),
    "remark": ("备注", "说明", "remark", "note"),
    "power_type": ("事项类型", "职权类型", "权力类型", "事项类别", "powertype"),
    "sub_items": ("子项", "分项", "子事项", "细分事项"),
}


def normalize_header(name: str) -> str:
    return (name or "").strip().lower().replace(" ", "")


def build_header_index(headers: list[str]) -> dict[str, int]:
    """返回标准字段 → 列下标。认不出的列不进索引，由调用方原样保留。"""
    normed = [normalize_header(h) for h in headers]
    index: dict[str, int] = {}
    for field, aliases in FIELD_ALIASES.items():
        for alias in aliases:
            key = normalize_header(alias)
            for i, h in enumerate(normed):
                if h == key or key in h or h in key:
                    index[field] = i
                    break
            if field in index:
                break
    return index


def row_to_item(
    cells: list[str],
    header_index: dict[str, int],
    *,
    source_ref: str,
    department_hint: str = "",
    extra: dict | None = None,
) -> dict:
    def cell(field: str, default: str = "") -> str:
        i = header_index.get(field)
        if i is None or i >= len(cells):
            return default
        return (cells[i] or "").strip()

    dept = cell("department_name") or department_hint
    title = cell("matter_title")
    text = cell("duty_text")
    role = cell("role") or "不明"
    item = {
        "seq": cell("seq"),
        "department_name": dept,
        "office_name": cell("office_name"),
        "matter_title": title,
        "duty_text": text,
        "role": role,
        "basis": cell("basis"),
        "remark": cell("remark"),
        "source_ref": source_ref,
        "needs_confirm": not title or not text or not dept,
    }
    if extra:
        item.update(extra)
    return item
