from __future__ import annotations

import csv
from pathlib import Path


class CsvDutyParser:
    """从标准职责 CSV 拆条（样例金标与 Word 导出对齐）。"""

    def parse(self, path: Path, department_hint: str = "") -> list[dict]:
        items: list[dict] = []
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=1):
                dept = (row.get("部门名称") or department_hint or "").strip()
                title = (row.get("事项名称") or "").strip()
                text = (row.get("职责内容") or "").strip()
                role = (row.get("责任角色") or "不明").strip() or "不明"
                needs = not title or not text or not dept
                items.append(
                    {
                        "seq": (row.get("序号") or str(idx)).strip(),
                        "department_name": dept,
                        "office_name": (row.get("内设机构") or "").strip(),
                        "matter_title": title,
                        "duty_text": text,
                        "role": role,
                        "basis": (row.get("设定依据（模拟）") or row.get("设定依据") or "").strip(),
                        "remark": (row.get("备注") or "").strip(),
                        "source_ref": f"{path.name}#row={idx}",
                        "needs_confirm": needs,
                    }
                )
        return items
