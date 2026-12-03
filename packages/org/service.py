from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.models import Department, OrgNode, OrgScene, ReviewRule, validate_review_rule_scope

_LEVEL_FROM_TYPE = {
    "处": "office",
    "处室": "office",
    "科": "office",
    "office": "office",
    "root": "root",
    "军区": "root",
    "大学": "root",
}


def _level_from_dept_type(dept_type: str, *, depth: int = 1) -> str:
    mapped = _LEVEL_FROM_TYPE.get((dept_type or "").strip())
    if mapped:
        return mapped
    if depth <= 0:
        return "root"
    if depth == 1:
        return "department"
    return "office"


def _auto_code(prefix: str, index: int) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "", prefix)[:24]
    return f"{slug or 'n'}-{index}"


class OrgService:
    def __init__(self, session: Session):
        self.session = session

    def ensure_scene(self, code: str, name: str, framework_mounted: bool = False) -> OrgScene:
        scene = self.session.query(OrgScene).filter_by(code=code).one_or_none()
        if scene is None:
            scene = OrgScene(code=code, name=name, framework_mounted=framework_mounted)
            self.session.add(scene)
            self.session.flush()
        else:
            scene.name = name
            scene.framework_mounted = framework_mounted
            if not framework_mounted:
                scene.framework_version = None
        return scene

    def import_directory_csv(self, scene: OrgScene, csv_path: Path) -> int:
        """旧扁平导入：仍写 departments，并同步生成 org_nodes 树。"""
        text = csv_path.read_text(encoding="utf-8-sig")
        return self.import_directory_csv_text(scene, text)

    def import_directory_csv_text(self, scene: OrgScene, text: str) -> int:
        """从 CSV 文本导入名录并同步组织树。"""
        self.session.query(Department).filter_by(scene_id=scene.id).delete()
        count = 0
        rows: list[dict[str, str]] = []
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            item = {
                "code": (row.get("编码") or "").strip(),
                "name": (row.get("名称") or "").strip(),
                "dept_type": (row.get("类型") or "").strip(),
                "parent_name": (row.get("隶属") or "").strip(),
                "summary": (row.get("职能概要") or "").strip(),
            }
            if not item["name"]:
                continue
            rows.append(item)
            self.session.add(
                Department(
                    scene_id=scene.id,
                    code=item["code"],
                    name=item["name"],
                    dept_type=item["dept_type"],
                    parent_name=item["parent_name"],
                    summary=item["summary"],
                )
            )
            count += 1
        self.session.flush()
        self.sync_org_nodes_from_flat_rows(scene, rows)
        return count

    def ensure_root(self, scene: OrgScene) -> OrgNode:
        root = (
            self.session.query(OrgNode)
            .filter_by(scene_id=scene.id, parent_id=None, code=f"{scene.code}-root")
            .one_or_none()
        )
        if root is None:
            # 兼容手工建的无编码根节点
            root = (
                self.session.query(OrgNode)
                .filter_by(scene_id=scene.id, parent_id=None)
                .order_by(OrgNode.id)
                .first()
            )
        if root is None:
            root = OrgNode(
                scene_id=scene.id,
                parent_id=None,
                code=f"{scene.code}-root",
                name=scene.name,
                level_type="root",
                enabled=True,
                sort_order=0,
                path_cache=scene.name,
            )
            self.session.add(root)
            self.session.flush()
        else:
            if not root.code:
                root.code = f"{scene.code}-root"
            if root.name != scene.name and root.code == f"{scene.code}-root":
                root.name = scene.name
            root.enabled = True
            root.level_type = root.level_type or "root"
            root.path_cache = root.name
            self.session.flush()
        return root

    def sync_org_nodes_from_flat_rows(self, scene: OrgScene, rows: list[dict[str, str]]) -> OrgNode:
        """
        用扁平名录生成树：按「隶属」挂到对应上级；找不到上级则挂根。
        已有同 code 节点则更新，不整表清空以免弄丢材料归属。
        """
        root = self.ensure_root(scene)
        existing = {
            n.code: n
            for n in self.session.query(OrgNode).filter_by(scene_id=scene.id).all()
        }
        by_name: dict[str, OrgNode] = {root.name: root}
        for n in existing.values():
            by_name.setdefault(n.name, n)

        pending = [r for r in rows if r.get("name")]
        created_or_updated = 0
        guard = 0
        while pending and guard < len(rows) + 3:
            guard += 1
            still: list[dict[str, str]] = []
            progressed = False
            for i, row in enumerate(pending):
                name = row["name"]
                parent_name = (row.get("parent_name") or "").strip()
                if parent_name and parent_name in by_name:
                    parent = by_name[parent_name]
                elif not parent_name or parent_name == root.name:
                    parent = root
                else:
                    still.append(row)
                    continue
                code = row.get("code") or _auto_code(name, created_or_updated + i + 1)
                depth = 1 if parent.parent_id is None else 2
                if parent.path_cache and parent.path_cache.count("/"):
                    depth = parent.path_cache.count("/") + 1
                level = _level_from_dept_type(row.get("dept_type") or "", depth=depth)
                path = f"{parent.path_cache}/{name}" if parent.path_cache else name
                node = existing.get(code)
                if node is None:
                    # 同上级同名则复用，避免重复导入
                    node = (
                        self.session.query(OrgNode)
                        .filter_by(scene_id=scene.id, parent_id=parent.id, name=name)
                        .one_or_none()
                    )
                if node is None:
                    node = OrgNode(
                        scene_id=scene.id,
                        parent_id=parent.id,
                        code=code,
                        name=name,
                        level_type=level,
                        aliases=[],
                        enabled=True,
                        sort_order=created_or_updated,
                        path_cache=path,
                    )
                    self.session.add(node)
                    self.session.flush()
                    existing[code] = node
                else:
                    node.name = name
                    node.parent_id = parent.id
                    node.level_type = level
                    node.sort_order = created_or_updated
                    node.path_cache = path
                    node.enabled = True
                by_name[name] = node
                created_or_updated += 1
                progressed = True
            if not progressed:
                # 找不到上级的行挂到根，避免死循环
                for i, row in enumerate(still):
                    name = row["name"]
                    code = row.get("code") or _auto_code(name, created_or_updated + i + 1)
                    level = _level_from_dept_type(row.get("dept_type") or "", depth=1)
                    path = f"{root.path_cache}/{name}" if root.path_cache else name
                    node = existing.get(code)
                    if node is None:
                        node = (
                            self.session.query(OrgNode)
                            .filter_by(scene_id=scene.id, parent_id=root.id, name=name)
                            .one_or_none()
                        )
                    if node is None:
                        node = OrgNode(
                            scene_id=scene.id,
                            parent_id=root.id,
                            code=code,
                            name=name,
                            level_type=level,
                            aliases=[],
                            enabled=True,
                            sort_order=created_or_updated,
                            path_cache=path,
                        )
                        self.session.add(node)
                        self.session.flush()
                        existing[code] = node
                    else:
                        node.parent_id = root.id
                        node.name = name
                        node.level_type = level
                        node.path_cache = path
                        node.enabled = True
                    by_name[name] = node
                    created_or_updated += 1
                break
            pending = still
        self.session.flush()
        return root

    def import_outline_text(self, scene: OrgScene, text: str, *, replace: bool = False) -> int:
        """
        按缩进大纲导入整棵组织树。
        例：
          示例军区
            参谋部
              作战处
            政治工作部
        replace=True 时：大纲里没出现的启用节点会被停用（有下级启用节点的会跳过并留给后续）。
        """
        lines = []
        for raw in (text or "").splitlines():
            if not raw.strip() or raw.strip().startswith("#"):
                continue
            expanded = raw.replace("\t", "  ")
            indent = len(expanded) - len(expanded.lstrip(" "))
            depth = indent // 2
            name = expanded.strip()
            if not name:
                continue
            lines.append((depth, name))
        if not lines:
            raise ValueError("大纲为空，请按缩进填写组织名称")

        # 若首行不是 depth0，整体抬到从 0 开始
        min_depth = min(d for d, _ in lines)
        lines = [(d - min_depth, name) for d, name in lines]

        root = self.ensure_root(scene)
        # 首行 depth0 与场景名不同时，把首行当作根名称
        if lines[0][0] == 0:
            root_name = lines[0][1]
            if root.name != root_name:
                root.name = root_name
                root.path_cache = root_name
                self.session.flush()
            body = lines[1:]
        else:
            body = lines

        stack: list[tuple[int, OrgNode]] = [(-1, root)]
        touched: set[int] = {root.id}
        count = 0
        for depth, name in body:
            while len(stack) > 1 and stack[-1][0] >= depth:
                stack.pop()
            parent = stack[-1][1]
            sibling = (
                self.session.query(OrgNode)
                .filter_by(scene_id=scene.id, parent_id=parent.id, name=name)
                .one_or_none()
            )
            level = _level_from_dept_type("", depth=depth + 1)
            path = f"{parent.path_cache}/{name}" if parent.path_cache else name
            if sibling is None:
                code = _auto_code(name, count + 1)
                # 保证 code 唯一
                while (
                    self.session.query(OrgNode)
                    .filter_by(scene_id=scene.id, code=code)
                    .one_or_none()
                    is not None
                ):
                    count += 1
                    code = _auto_code(name, count + 1)
                sibling = OrgNode(
                    scene_id=scene.id,
                    parent_id=parent.id,
                    code=code,
                    name=name,
                    level_type=level,
                    aliases=[],
                    enabled=True,
                    sort_order=count,
                    path_cache=path,
                )
                self.session.add(sibling)
                self.session.flush()
            else:
                sibling.enabled = True
                sibling.level_type = level
                sibling.sort_order = count
                sibling.path_cache = path
            touched.add(sibling.id)
            stack.append((depth, sibling))
            count += 1

        if replace:
            nodes = (
                self.session.query(OrgNode)
                .filter_by(scene_id=scene.id, enabled=True)
                .order_by(OrgNode.id.desc())
                .all()
            )
            for node in nodes:
                if node.id in touched:
                    continue
                try:
                    self.disable_node(node.id)
                except ValueError:
                    # 仍有下级或规则引用时跳过，避免半截失败
                    continue
        self.session.flush()
        return count

    def create_node(
        self,
        scene_code: str,
        *,
        code: str,
        name: str,
        level_type: str,
        parent_id: int | None = None,
        aliases: list[str] | None = None,
        sort_order: int = 0,
    ) -> OrgNode:
        scene = self.session.query(OrgScene).filter_by(code=scene_code).one()
        if parent_id is not None:
            parent = self.session.get(OrgNode, parent_id)
            if parent is None or parent.scene_id != scene.id:
                raise ValueError("上级节点不存在或不属于当前组织结构")
            if not parent.enabled:
                raise ValueError("上级节点已停用")
            sibling = (
                self.session.query(OrgNode)
                .filter_by(scene_id=scene.id, parent_id=parent_id, name=name)
                .one_or_none()
            )
            if sibling is not None:
                raise ValueError("同级下已有同名节点")
        dup_code = (
            self.session.query(OrgNode).filter_by(scene_id=scene.id, code=code).one_or_none()
        )
        if dup_code is not None:
            raise ValueError("节点编码在本套结构内必须唯一")

        path = name
        if parent_id is not None:
            parent = self.session.get(OrgNode, parent_id)
            assert parent is not None
            path = f"{parent.path_cache}/{name}" if parent.path_cache else name

        node = OrgNode(
            scene_id=scene.id,
            parent_id=parent_id,
            code=code,
            name=name,
            level_type=level_type,
            aliases=list(aliases or []),
            enabled=True,
            sort_order=sort_order,
            path_cache=path,
        )
        self.session.add(node)
        self.session.flush()
        return node

    def update_node(
        self,
        node_id: int,
        *,
        name: str | None = None,
        level_type: str | None = None,
        aliases: list[str] | None = None,
        sort_order: int | None = None,
        parent_id: int | None = None,
        move_parent: bool = False,
    ) -> OrgNode:
        node = self.session.get(OrgNode, node_id)
        if node is None:
            raise ValueError("节点不存在")
        target_parent_id = parent_id if move_parent else node.parent_id
        if move_parent:
            if parent_id == node.id:
                raise ValueError("不能把节点挂到自己下面")
            if parent_id is not None:
                parent = self.session.get(OrgNode, parent_id)
                if parent is None or parent.scene_id != node.scene_id:
                    raise ValueError("上级节点不存在或不属于当前组织结构")
                # 禁止挂到自己的子孙下
                cur = parent
                guard = 0
                while cur is not None and guard < 64:
                    if cur.id == node.id:
                        raise ValueError("不能把节点挂到自己的下级下面")
                    cur = self.session.get(OrgNode, cur.parent_id) if cur.parent_id else None
                    guard += 1
                if not parent.enabled:
                    raise ValueError("上级节点已停用")
            target_parent_id = parent_id

        new_name = name if name is not None else node.name
        sibling = (
            self.session.query(OrgNode)
            .filter_by(scene_id=node.scene_id, parent_id=target_parent_id, name=new_name)
            .one_or_none()
        )
        if sibling is not None and sibling.id != node.id:
            raise ValueError("同级下已有同名节点")

        if name is not None:
            node.name = name.strip()
            if not node.name:
                raise ValueError("名称不能为空")
        if level_type is not None:
            node.level_type = level_type
        if aliases is not None:
            node.aliases = list(aliases)
        if sort_order is not None:
            node.sort_order = sort_order
        if move_parent:
            node.parent_id = target_parent_id
        self.session.flush()
        self.refresh_path_cache(node)
        self._refresh_descendants_path(node.id)
        return node

    def _refresh_descendants_path(self, node_id: int) -> None:
        children = (
            self.session.query(OrgNode).filter_by(parent_id=node_id).order_by(OrgNode.id).all()
        )
        for child in children:
            self.refresh_path_cache(child)
            self._refresh_descendants_path(child.id)

    def build_path(self, node_id: int) -> str:
        node = self.session.get(OrgNode, node_id)
        if node is None:
            raise ValueError("节点不存在")
        parts: list[str] = []
        cur: OrgNode | None = node
        guard = 0
        while cur is not None and guard < 64:
            parts.append(cur.name)
            cur = self.session.get(OrgNode, cur.parent_id) if cur.parent_id else None
            guard += 1
        return "/".join(reversed(parts))

    def refresh_path_cache(self, node: OrgNode) -> None:
        node.path_cache = self.build_path(node.id)
        self.session.flush()

    def enable_node(self, node_id: int) -> OrgNode:
        node = self.session.get(OrgNode, node_id)
        if node is None:
            raise ValueError("节点不存在")
        if node.parent_id is not None:
            parent = self.session.get(OrgNode, node.parent_id)
            if parent is None or not parent.enabled:
                raise ValueError("上级节点未启用，不能启用本节点")
        node.enabled = True
        self.session.flush()
        return node

    def disable_node(self, node_id: int) -> OrgNode:
        node = self.session.get(OrgNode, node_id)
        if node is None:
            raise ValueError("节点不存在")
        if node.parent_id is None:
            raise ValueError("根节点不能停用")
        active_children = (
            self.session.query(OrgNode)
            .filter_by(parent_id=node_id, enabled=True)
            .count()
        )
        if active_children:
            raise ValueError("仍有启用的下级节点，不能停用")
        rules = (
            self.session.query(ReviewRule)
            .filter_by(scene_id=node.scene_id, enabled=True)
            .all()
        )
        for rule in rules:
            depts = list(rule.scope_dept_ids or [])
            if node_id in depts:
                raise ValueError("仍有启用规则引用该节点，不能停用")
        node.enabled = False
        self.session.flush()
        return node

    def get_org_tree(self, scene_code: str, *, only_enabled: bool = False) -> list[dict[str, Any]]:
        scene = self.session.query(OrgScene).filter_by(code=scene_code).one()
        q = self.session.query(OrgNode).filter_by(scene_id=scene.id)
        if only_enabled:
            q = q.filter_by(enabled=True)
        nodes = list(q.order_by(OrgNode.sort_order, OrgNode.id).all())
        by_parent: dict[int | None, list[OrgNode]] = {}
        for n in nodes:
            by_parent.setdefault(n.parent_id, []).append(n)

        def walk(parent_id: int | None) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for n in by_parent.get(parent_id, []):
                out.append(
                    {
                        "id": n.id,
                        "code": n.code,
                        "name": n.name,
                        "level_type": n.level_type,
                        "parent_id": n.parent_id,
                        "enabled": n.enabled,
                        "path": n.path_cache,
                        "aliases": list(n.aliases or []),
                        "sort_order": n.sort_order,
                        "children": walk(n.id),
                    }
                )
            return out

        return walk(None)

    def list_departments(self, scene_code: str) -> list[Department]:
        scene = self.session.query(OrgScene).filter_by(code=scene_code).one()
        return list(self.session.query(Department).filter_by(scene_id=scene.id).all())

    def resolve_department_name(self, scene_code: str, name: str) -> tuple[bool, str]:
        depts = self.list_departments(scene_code)
        names = {d.name for d in depts}
        if name in names:
            return True, name
        return False, name

    def find_node_by_name(self, scene_code: str, name: str) -> OrgNode | None:
        scene = self.session.query(OrgScene).filter_by(code=scene_code).one_or_none()
        if scene is None:
            return None
        return (
            self.session.query(OrgNode)
            .filter_by(scene_id=scene.id, name=name, enabled=True)
            .order_by(OrgNode.id)
            .first()
        )


def collect_coverage_matters(rules: list[ReviewRule]) -> list[str]:
    """从已启用的 coverage 规则 definition 收集应覆盖事项。"""
    out: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        if rule.check_type != "coverage":
            continue
        definition = rule.definition or {}
        matters = definition.get("coverage_matters") or []
        for m in matters:
            text = str(m).strip()
            if text and text not in seen:
                seen.add(text)
                out.append(text)
    return out


def ancestor_chain(session: Session, org_node_id: int) -> list[int]:
    """从近到远：本节点 → 父 → … → 根。"""
    chain: list[int] = []
    seen: set[int] = set()
    cur = session.get(OrgNode, org_node_id)
    while cur is not None and cur.id not in seen:
        chain.append(cur.id)
        seen.add(cur.id)
        if cur.parent_id is None:
            break
        cur = session.get(OrgNode, cur.parent_id)
    return chain


def _rule_distance(rule: ReviewRule, chain: list[int]) -> int:
    """距离越小越优先（下级覆盖上级）。不在链上记为大数。"""
    owner = getattr(rule, "owner_dept_id", None)
    if owner is None:
        return 10_000
    try:
        return chain.index(int(owner))
    except ValueError:
        return 10_000


def load_rules_for_material(
    session: Session,
    *,
    scene_id: int,
    org_node_id: int,
    level_type: str,
) -> list[ReviewRule]:
    """按材料归属加载启用规则；同 rule_key 取离材料部门最近者（下级覆盖上级）。"""
    chain = ancestor_chain(session, org_node_id)
    rules = (
        session.query(ReviewRule)
        .filter_by(scene_id=scene_id, enabled=True)
        .order_by(ReviewRule.rule_key, ReviewRule.id)
        .all()
    )
    by_key: dict[str, ReviewRule] = {}
    for rule in rules:
        depts = list(rule.scope_dept_ids or [])
        ok = False
        if rule.scope_level == "*":
            ok = True
        elif org_node_id in depts:
            ok = True
        elif rule.scope_level == level_type and (
            rule.scope_all_in_level or org_node_id in depts
        ):
            ok = True
        if not ok:
            continue
        key = rule.rule_key or f"id:{rule.id}"
        prev = by_key.get(key)
        if prev is None or _rule_distance(rule, chain) < _rule_distance(prev, chain):
            by_key[key] = rule
    return list(by_key.values())


def upsert_review_rule(
    session: Session,
    *,
    scene_id: int,
    rule_key: str,
    version: str,
    name: str,
    check_type: str,
    scope_level: str,
    scope_dept_ids: list[int] | None,
    scope_all_in_level: bool,
    definition: dict,
    enabled: bool = True,
    owner_dept_id: int | None = None,
    overrides_parent: bool = True,
    created_by: str = "",
) -> ReviewRule:
    # 兼容旧调用：未传归属时，若指定了唯一部门则用作归属
    depts = list(scope_dept_ids or [])
    if owner_dept_id is None and len(depts) == 1:
        owner_dept_id = int(depts[0])
    validate_review_rule_scope(
        scope_level=scope_level,
        scope_dept_ids=depts,
        scope_all_in_level=scope_all_in_level,
        enabled=enabled,
        owner_dept_id=owner_dept_id,
        require_owner=True,
    )
    rule = ReviewRule(
        scene_id=scene_id,
        rule_key=rule_key,
        version=version,
        name=name,
        check_type=check_type,
        owner_dept_id=owner_dept_id,
        scope_level=scope_level,
        scope_dept_ids=depts,
        scope_all_in_level=scope_all_in_level,
        overrides_parent=overrides_parent,
        definition=definition or {},
        enabled=enabled,
        created_by=created_by or "",
    )
    session.add(rule)
    session.flush()
    return rule


def set_review_rule_enabled(
    session: Session,
    rule_id: int,
    *,
    enabled: bool,
) -> ReviewRule:
    rule = session.get(ReviewRule, rule_id)
    if rule is None:
        raise ValueError("rule not found")
    if enabled:
        validate_review_rule_scope(
            scope_level=rule.scope_level,
            scope_dept_ids=list(rule.scope_dept_ids or []),
            scope_all_in_level=bool(rule.scope_all_in_level),
            enabled=True,
            owner_dept_id=getattr(rule, "owner_dept_id", None),
            require_owner=True,
        )
    rule.enabled = enabled
    session.flush()
    return rule
