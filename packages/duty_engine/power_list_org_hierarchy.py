# -*- coding: utf-8 -*-
"""权责清单：用大模型推断部门上下级，输出可写入组织树的父子表。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from common.adapters import NullLlmClient
from duty_engine.power_list_llm_extract import _read_plaintext
from duty_engine.remote_llm import (
    MockDutyLlmClient,
    OpenAICompatibleDutyClient,
    duty_llm_enabled,
    get_duty_chat_client,
    message_content,
)


def _parse_json_payload(raw: str) -> Any:
    text = (raw or "").strip()
    if not text:
        return None
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", text)
        if not m:
            return None
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return None


def _flatten_tree(node: dict[str, Any], parent_name: str, out: list[dict[str, str]]) -> None:
    name = str(node.get("name") or "").strip()
    if not name:
        return
    level = str(node.get("level_type") or node.get("level") or "department").strip().lower()
    if level not in {"root", "department", "office"}:
        level = "department"
    # 清单里的「组织根」（如县政府）在系统树里仍挂在 scene root 下，标成 department
    if level == "root":
        level = "department"
    out.append({"name": name, "parent_name": parent_name, "level_type": level})
    for child in node.get("children") or []:
        if isinstance(child, dict):
            _flatten_tree(child, name, out)


def _rows_from_payload(data: Any) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("department_name") or "").strip()
            if not name:
                continue
            parent = str(item.get("parent_name") or item.get("parent") or "").strip()
            level = str(item.get("level_type") or item.get("level") or "department").strip().lower()
            if level not in {"root", "department", "office"}:
                level = "department"
            if level == "root":
                level = "department"
            rows.append({"name": name, "parent_name": parent, "level_type": level})
        return rows
    if isinstance(data, dict):
        if isinstance(data.get("nodes"), list):
            return _rows_from_payload(data["nodes"])
        if "name" in data or "children" in data:
            _flatten_tree(data, "", rows)
            return rows
    return rows


# 政府本体（真正的组织上级），不是工作部门
_GOV_ROOT_RE = re.compile(
    r"(人民政府办公室|人民政府|街道办事处|(市|县|区|乡|镇)政府)$"
)
# 同级政府工作部门常见后缀（委/局/办 平级，不含「人民政府」）
_WORK_DEPT_RE = re.compile(
    r"(发展和改革委员会|卫生健康委员会|委员会|监督管理局|管理局|专卖局|救援局|"
    r"分局|局|办公室|工作部|服务中心)$"
)
# 内设处室常见后缀（挂在某一局委下）
_OFFICE_RE = re.compile(r"(科|股|处|室|内设机构)$")


def _looks_like_gov_root(name: str) -> bool:
    n = (name or "").strip()
    if not n:
        return False
    if _GOV_ROOT_RE.search(n):
        return True
    # 「旌德县人民政府」这类完整写法
    return bool(re.search(r".+(市|县|区)人民政府$", n))


def _looks_like_work_department(name: str) -> bool:
    """县级/市级工作部门：发改委、教育局、卫健委等，彼此平级。"""
    n = (name or "").strip()
    if not n or _looks_like_gov_root(n):
        return False
    # 纯内设简称，不是一级局委
    if n in {"办公室", "综合办公室", "综合科", "秘书科", "人事科", "业务科"}:
        return False
    if not _WORK_DEPT_RE.search(n):
        return False
    # 「办公室」作工作部门须带市/县/区等前缀（如县委办公室）
    if n.endswith("办公室") and not re.search(r"(市|县|区|旗|州)", n):
        return False
    # 科/股/处/室：除非同时命中局委后缀，否则不是工作部门
    if _OFFICE_RE.search(n) and not re.search(
        r"(委员会|监督管理局|管理局|专卖局|救援局|分局|局|工作部|服务中心)$", n
    ):
        return False
    return True


def _looks_like_office(name: str) -> bool:
    n = (name or "").strip()
    if not n or _looks_like_gov_root(n) or _looks_like_work_department(n):
        return False
    if n in {"办公室", "综合办公室"}:
        return True
    return bool(_OFFICE_RE.search(n))


def _pick_gov_root(names: list[str] | set[str]) -> str:
    roots = [n for n in names if _looks_like_gov_root(n)]
    if not roots:
        return ""
    # 优先人民政府，其次政府办公室
    roots.sort(
        key=lambda x: (
            0 if x.endswith("人民政府") else 1 if "人民政府办公室" in x else 2,
            len(x),
        )
    )
    return roots[0]


def _correct_peer_departments(by_name: dict[str, dict[str, str]]) -> None:
    """
    纠偏：政府工作部门彼此平级，禁止把发改委等局委当成其他局的上级。
    - 有人民政府等根节点时：各局委挂该根
    - 无根节点时：各局委 parent 置空（系统根下平铺）
    """
    if not by_name:
        return
    gov_root = _pick_gov_root(by_name.keys())
    work_depts = [n for n in by_name if _looks_like_work_department(n)]
    if not work_depts:
        return

    peer_parent = gov_root  # 可能为空字符串

    for name in work_depts:
        row = by_name[name]
        parent = row.get("parent_name") or ""
        # 局委不应挂在另一个局委下
        if parent and _looks_like_work_department(parent):
            row["parent_name"] = peer_parent
            row["level_type"] = "department"
            continue
        # 有政府根时，局委统一挂政府；无根则保持空（或清空误挂）
        if gov_root:
            if parent != gov_root and not _looks_like_office(name):
                row["parent_name"] = gov_root
                row["level_type"] = "department"
        else:
            # 无政府根：工作部门全部平铺
            if parent == "" or _looks_like_work_department(parent) or _looks_like_gov_root(parent):
                row["parent_name"] = ""
                row["level_type"] = "department"

    if gov_root and gov_root in by_name:
        by_name[gov_root]["parent_name"] = ""
        by_name[gov_root]["level_type"] = "department"


def _normalize_hierarchy_rows(
    rows: list[dict[str, str]],
    allowed: set[str],
) -> list[dict[str, str]] | None:
    """只保留给定部门名；非法上级改为空（挂系统根）；去掉成环边；纠偏局委平级。"""
    if not rows or not allowed:
        return None

    # 同名以首次为准
    by_name: dict[str, dict[str, str]] = {}
    for row in rows:
        name = (row.get("name") or "").strip()
        if name not in allowed or name in by_name:
            continue
        parent = (row.get("parent_name") or "").strip()
        if parent and parent not in allowed:
            parent = ""
        if parent == name:
            parent = ""
        level = (row.get("level_type") or "department").strip() or "department"
        if level not in {"department", "office"}:
            level = "department"
        if _looks_like_office(name):
            level = "office"
        elif _looks_like_work_department(name) or _looks_like_gov_root(name):
            level = "department"
        by_name[name] = {"name": name, "parent_name": parent, "level_type": level}

    # 补上模型漏掉的部门，挂系统根
    for name in allowed:
        if name not in by_name:
            level = "office" if _looks_like_office(name) else "department"
            by_name[name] = {"name": name, "parent_name": "", "level_type": level}

    # 先纠偏平级，再拆环
    _correct_peer_departments(by_name)

    # 拆环：DFS 发现回边则清空该边的 parent
    visiting: set[str] = set()
    visited: set[str] = set()

    def walk(n: str) -> None:
        if n in visited:
            return
        if n in visiting:
            # 环：断开当前指向
            by_name[n]["parent_name"] = ""
            return
        visiting.add(n)
        p = by_name[n]["parent_name"]
        if p and p in by_name:
            walk(p)
        visiting.discard(n)
        visited.add(n)

    for name in list(by_name):
        walk(name)

    # 拓扑友好排序：父先于子
    order: list[str] = []
    seen: set[str] = set()

    def place(n: str) -> None:
        if n in seen or n not in by_name:
            return
        p = by_name[n]["parent_name"]
        if p:
            place(p)
        if n not in seen:
            seen.add(n)
            order.append(n)

    for name in by_name:
        place(name)

    return [by_name[n] for n in order]


def _mock_hierarchy_rows(allowed: list[str]) -> list[dict[str, str]]:
    """无密钥联调：有政府根则局委挂其下；否则全部平铺（符合县级局委平级）。"""
    names = [n for n in allowed if n]
    if not names:
        return []
    gov_root = _pick_gov_root(names)
    rows: list[dict[str, str]] = []
    for n in names:
        if gov_root and n == gov_root:
            parent = ""
        elif gov_root and _looks_like_work_department(n):
            parent = gov_root
        else:
            parent = ""
        level = "office" if _looks_like_office(n) else "department"
        rows.append({"name": n, "parent_name": parent, "level_type": level})
    return rows


def infer_org_hierarchy(
    department_names: list[str],
    *,
    path: Path | None = None,
    text_hint: str = "",
    client: Any | None = None,
) -> dict[str, Any] | None:
    """
    推断部门层级。成功返回：
      {"rows": [{name, parent_name, level_type}, ...], "source": "llm"|"mock"}
    失败返回 None（调用方退回扁平挂根）。
    """
    names = []
    seen: set[str] = set()
    for n in department_names:
        t = str(n or "").strip()
        if t and t not in seen:
            seen.add(t)
            names.append(t)
    if len(names) < 2:
        return None
    if not duty_llm_enabled():
        return None

    client = client if client is not None else get_duty_chat_client()
    if isinstance(client, NullLlmClient):
        return None

    if isinstance(client, MockDutyLlmClient):
        rows = _normalize_hierarchy_rows(_mock_hierarchy_rows(names), set(names))
        if not rows:
            return None
        return {"rows": rows, "source": "mock", "applied": True}

    snippet = (text_hint or "").strip()
    if not snippet and path is not None:
        try:
            snippet = _read_plaintext(Path(path), limit=6000)
        except Exception:
            snippet = ""
    snippet = snippet[:6000]

    name_list = "\n".join(f"- {n}" for n in names)
    has_gov = bool(_pick_gov_root(names))
    prompt = (
        "你是中国地方政府机构编制助手，根据权责清单中的部门名推断组织树上下级，"
        "用于画组织结构图。\n"
        "行政常识（必须遵守）：\n"
        "- 县/市/区「人民政府」才是各工作部门的共同上级；\n"
        "- 「发展和改革委员会/发改委」「教育局」「财政局」「卫生健康委员会」等"
        "凡称委、局、办的政府工作部门彼此平级，不存在谁管谁；\n"
        "- 切勿因为「委员会」字样或名单排序靠前，就把发改委当成其他局的上级；\n"
        "- 只有「XX科/股/室」等内设机构才挂在某个局委下面；\n"
        + (
            "- 列表中已有人民政府类节点：各局委的 parent_name 应为其名称；\n"
            if has_gov
            else "- 列表中没有人民政府：所有局委的 parent_name 都必须是空字符串（彼此平铺）；\n"
        )
        + "输出硬性要求：\n"
        "1. 只能使用「部门列表」中的名称，禁止编造；\n"
        "2. 输出 JSON 数组，每项字段：name, parent_name, level_type；\n"
        "3. parent_name 为空字符串表示挂在系统根下；\n"
        "4. level_type 只能是 department 或 office；\n"
        "5. 禁止成环；\n"
        "6. 只输出 JSON，不要解释。\n\n"
        "示例（说明平级，勿照抄不存在的名字）：\n"
        '[{"name":"县人民政府","parent_name":"","level_type":"department"},'
        '{"name":"县发展和改革委员会","parent_name":"县人民政府","level_type":"department"},'
        '{"name":"县教育体育局","parent_name":"县人民政府","level_type":"department"}]\n'
        "若列表无县人民政府，则发改委与教育局的 parent_name 均为 \"\"。\n\n"
        f"部门列表：\n{name_list}\n\n"
        f"材料片段（可空）：\n{snippet or '（无）'}\n"
    )

    try:
        if isinstance(client, OpenAICompatibleDutyClient):
            resp = client.chat(
                [
                    {
                        "role": "system",
                        "content": (
                            "只输出 JSON。"
                            "县发改委与县教育局、财政局等政府工作部门平级，"
                            "禁止把发改委当作其他局的上级。"
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.0,
                max_tokens=4096,
                purpose="power_list_org_hierarchy",
            )
            raw = message_content(resp)
        else:
            raw = client.suggest(prompt)
        data = _parse_json_payload(raw)
        rows = _normalize_hierarchy_rows(_rows_from_payload(data), set(names))
        if not rows:
            return None
        return {"rows": rows, "source": "llm", "applied": True}
    except Exception:
        return None
