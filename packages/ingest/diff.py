from __future__ import annotations

from typing import Any


def item_key(item: dict[str, Any]) -> str:
    return f"{item.get('department_name','')}|{item.get('matter_title','')}|{item.get('role','')}"


def diff_item_snapshots(
    old_items: list[dict[str, Any]],
    new_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """简易行级差异：增删改、主责是否变化。"""
    old_map = {item_key(i): i for i in old_items}
    new_map = {item_key(i): i for i in new_items}
    added = [new_map[k] for k in new_map.keys() - old_map.keys()]
    removed = [old_map[k] for k in old_map.keys() - new_map.keys()]
    changed = []
    role_changed = []
    for k in old_map.keys() & new_map.keys():
        o, n = old_map[k], new_map[k]
        if (o.get("duty_text") or "") != (n.get("duty_text") or "") or (
            o.get("remark") or ""
        ) != (n.get("remark") or ""):
            changed.append({"before": o, "after": n})
        if (o.get("role") or "") != (n.get("role") or ""):
            role_changed.append({"before": o, "after": n})
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "role_changed": role_changed,
        "summary": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "role_changed": len(role_changed),
        },
    }
