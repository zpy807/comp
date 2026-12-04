# -*- coding: utf-8 -*-
"""待审队列按组织筛选：归属部门或适用范围命中即保留。"""

from __future__ import annotations


def filter_pending_by_org(rows, root_id, include_children, descendants_fn):
    id_set = descendants_fn(root_id) if include_children else {root_id}
    out = []
    for s in rows:
        oid = s.get("proposed_owner_dept_id")
        if oid is not None and int(oid) in id_set:
            out.append(s)
            continue
        scope = [int(x) for x in (s.get("proposed_scope_dept_ids") or [])]
        if any(x in id_set for x in scope):
            out.append(s)
    return out


def test_filter_by_owner_and_scope():
    # 1 根 -> 2 参谋部 -> 3 作战处
    tree = {1: [2], 2: [3], 3: []}

    def descendants(root):
        ids = {root}
        stack = [root]
        while stack:
            cur = stack.pop()
            for kid in tree.get(cur, []):
                if kid not in ids:
                    ids.add(kid)
                    stack.append(kid)
        return ids

    rows = [
        {"id": 10, "proposed_owner_dept_id": 2, "proposed_scope_dept_ids": [2]},
        {"id": 11, "proposed_owner_dept_id": 3, "proposed_scope_dept_ids": [3]},
        {"id": 12, "proposed_owner_dept_id": 1, "proposed_scope_dept_ids": [1, 2]},
        {"id": 13, "proposed_owner_dept_id": 99, "proposed_scope_dept_ids": []},
    ]

    only_staff = filter_pending_by_org(rows, 2, False, descendants)
    assert [r["id"] for r in only_staff] == [10, 12]

    staff_with_kids = filter_pending_by_org(rows, 2, True, descendants)
    assert [r["id"] for r in staff_with_kids] == [10, 11, 12]

    office_only = filter_pending_by_org(rows, 3, False, descendants)
    assert [r["id"] for r in office_only] == [11]
