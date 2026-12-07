from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.models import (
    AuditBatch,
    AuditEvent,
    AuditReview,
    Department,
    DutyItem,
    FeedbackEvent,
    Finding,
    Material,
    MaterialVersion,
    OrgNode,
    OrgScene,
    ReviewRule,
    RuleSuggestion,
    WorkTopic,
    validate_review_rule_scope,
)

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


def _scene_code_slug(name: str) -> str:
    ascii_part = re.sub(r"[^A-Za-z0-9_-]+", "", (name or "").strip().lower().replace(" ", "-"))
    ascii_part = re.sub(r"-+", "-", ascii_part).strip("-")[:28]
    return ascii_part or "org"


class OrgService:
    def __init__(self, session: Session):
        self.session = session

    def alloc_scene_code(self, name: str, *, prefer: str | None = None) -> str:
        """生成非空且不冲突的组织编码。中文名没有可用字母时用 org-序号。"""
        prefer = (prefer or "").strip()
        base = prefer or _scene_code_slug(name)
        if not base:
            base = "org"
        taken = {row.code for row in self.session.query(OrgScene.code).all() if row.code is not None}
        if base and base not in taken:
            return base
        n = 2
        while True:
            candidate = f"{base}-{n}"
            if candidate not in taken:
                return candidate
            n += 1

    def repair_blank_scene_codes(self) -> int:
        """把历史上空编码的组织补上可用编码，避免列表键冲突和删除 URL 失效。"""
        fixed = 0
        blanks = (
            self.session.query(OrgScene)
            .filter((OrgScene.code == None) | (OrgScene.code == ""))  # noqa: E711
            .order_by(OrgScene.id)
            .all()
        )
        for scene in blanks:
            scene.code = self.alloc_scene_code(scene.name or f"org-{scene.id}")
            fixed += 1
        if fixed:
            self.session.flush()
        return fixed

    def ensure_scene(self, code: str, name: str, framework_mounted: bool = False) -> OrgScene:
        name = (name or "").strip() or "未命名组织"
        code = (code or "").strip()
        if not code:
            code = self.alloc_scene_code(name)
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
        # 改挂或改名都会变路径：材料/条目上的 org_path 一并改掉
        if move_parent or name is not None:
            self._sync_material_paths_for_subtree(node.id)
        return node

    def _refresh_descendants_path(self, node_id: int) -> None:
        children = (
            self.session.query(OrgNode).filter_by(parent_id=node_id).order_by(OrgNode.id).all()
        )
        for child in children:
            self.refresh_path_cache(child)
            self._refresh_descendants_path(child.id)

    def _collect_subtree_ids(self, node_id: int) -> list[int]:
        out: list[int] = [node_id]
        children = (
            self.session.query(OrgNode).filter_by(parent_id=node_id).order_by(OrgNode.id).all()
        )
        for child in children:
            out.extend(self._collect_subtree_ids(child.id))
        return out

    def _sync_material_paths_for_subtree(self, root_node_id: int) -> int:
        """节点改挂后，同步材料与职责条目上的 org_path（org_node_id 不变）。"""
        from common.models import DutyItem, Material

        updated = 0
        for nid in self._collect_subtree_ids(root_node_id):
            node = self.session.get(OrgNode, nid)
            if node is None:
                continue
            path = node.path_cache or ""
            for m in self.session.query(Material).filter_by(org_node_id=nid).all():
                if m.org_path != path:
                    m.org_path = path
                    updated += 1
            for it in self.session.query(DutyItem).filter_by(org_node_id=nid).all():
                if it.org_path != path:
                    it.org_path = path
                    updated += 1
        if updated:
            self.session.flush()
        return updated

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

    def _subtree_ids(self, node_id: int) -> list[int]:
        """含子节点，子先于父，便于删除。"""
        ordered: list[int] = []

        def walk(nid: int) -> None:
            kids = (
                self.session.query(OrgNode)
                .filter_by(parent_id=nid)
                .order_by(OrgNode.id)
                .all()
            )
            for kid in kids:
                walk(kid.id)
            ordered.append(nid)

        walk(node_id)
        return ordered

    @staticmethod
    def _unlink_storage(path: str | None) -> None:
        if not path:
            return
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass

    def _purge_materials_for_nodes(self, node_ids: set[int]) -> dict[str, Any]:
        materials = (
            self.session.query(Material).filter(Material.org_node_id.in_(node_ids)).all()
            if node_ids
            else []
        )
        material_ids = {m.id for m in materials}
        filenames = {m.filename for m in materials if m.filename}
        for mid in material_ids:
            versions = self.session.query(MaterialVersion).filter_by(material_id=mid).all()
            for ver in versions:
                self._unlink_storage(ver.storage_path)
                self.session.delete(ver)
            items = self.session.query(DutyItem).filter_by(material_id=mid).all()
            for item in items:
                self.session.delete(item)
        for mat in materials:
            self._unlink_storage(mat.storage_path)
            self.session.delete(mat)
        # 无 material_id 但挂在节点上的旧条目
        orphan_items = (
            self.session.query(DutyItem).filter(DutyItem.org_node_id.in_(node_ids)).all()
            if node_ids
            else []
        )
        for item in orphan_items:
            self.session.delete(item)
        self.session.flush()
        return {
            "deleted_materials": len(material_ids),
            "material_ids": material_ids,
            "filenames": filenames,
        }

    def _purge_reviews_for_materials(
        self, scene_id: int, material_ids: set[int], node_ids: set[int]
    ) -> int:
        removed_reviews = 0
        reviews = self.session.query(AuditReview).filter_by(scene_id=scene_id).all()
        for review in reviews:
            mids = [int(x) for x in (review.material_ids or []) if x is not None]
            kept = [mid for mid in mids if mid not in material_ids]
            findings = (
                self.session.query(Finding).filter_by(audit_review_id=review.id).all()
            )
            for finding in findings:
                f_nodes = {int(x) for x in (finding.org_node_ids or []) if x is not None}
                if f_nodes & node_ids or not kept:
                    self.session.delete(finding)
            if not kept:
                feedback = (
                    self.session.query(FeedbackEvent)
                    .filter_by(audit_review_id=review.id)
                    .all()
                )
                for ev in feedback:
                    self.session.delete(ev)
                for event in (
                    self.session.query(AuditEvent)
                    .filter_by(audit_review_id=review.id)
                    .all()
                ):
                    self.session.delete(event)
                self.session.delete(review)
                removed_reviews += 1
            elif kept != mids:
                review.material_ids = kept
        self.session.flush()
        return removed_reviews

    def _purge_scene_storage_dir(self, scene_id: int) -> bool:
        """删掉 data/files/scene_{id} 整目录（权责清单、上传材料等）。"""
        root = Path(__file__).resolve().parents[2]
        folder = root / "data" / "files" / f"scene_{scene_id}"
        if not folder.exists() or not folder.is_dir():
            return False
        try:
            import shutil

            shutil.rmtree(folder, ignore_errors=True)
            return not folder.exists()
        except OSError:
            return False

    def _scrub_rules_for_nodes(self, scene_id: int, node_ids: set[int]) -> int:
        touched = 0
        rules = self.session.query(ReviewRule).filter_by(scene_id=scene_id).all()
        for rule in rules:
            changed = False
            if rule.owner_dept_id in node_ids:
                rule.owner_dept_id = None
                rule.enabled = False
                changed = True
            scope = [int(x) for x in (rule.scope_dept_ids or []) if x is not None]
            cleaned = [x for x in scope if x not in node_ids]
            if cleaned != scope:
                rule.scope_dept_ids = cleaned
                changed = True
            if changed:
                touched += 1
        suggestions = (
            self.session.query(RuleSuggestion).filter_by(scene_id=scene_id).all()
        )
        for sug in suggestions:
            if sug.proposed_owner_dept_id in node_ids:
                self.session.delete(sug)
                touched += 1
                continue
            scope = [int(x) for x in (sug.proposed_scope_dept_ids or []) if x is not None]
            cleaned = [x for x in scope if x not in node_ids]
            if cleaned != scope:
                sug.proposed_scope_dept_ids = cleaned
                touched += 1
        self.session.flush()
        return touched

    def _purge_kb_for_nodes(
        self,
        scene_id: int,
        *,
        node_ids: set[int],
        material_filenames: set[str],
        wipe_all: bool,
    ) -> int:
        from common.platform_models import (
            IndexJob,
            KbChunk,
            KbChunkVersion,
            KbDocument,
            KbFolder,
            KnowledgeBase,
        )

        kbs = (
            self.session.query(KnowledgeBase).filter_by(scene_id=scene_id).all()
        )
        deleted_docs = 0
        tag_keys = {f"org_node:{nid}" for nid in node_ids} | {str(nid) for nid in node_ids}

        def _doc_matches(doc: KbDocument) -> bool:
            if wipe_all:
                return True
            tags = {str(t) for t in (doc.tags or [])}
            if tags & tag_keys:
                return True
            if doc.filename and doc.filename in material_filenames:
                return True
            return False

        for kb in kbs:
            docs = self.session.query(KbDocument).filter_by(kb_id=kb.id).all()
            for doc in docs:
                if not _doc_matches(doc):
                    continue
                chunks = self.session.query(KbChunk).filter_by(document_id=doc.id).all()
                for chunk in chunks:
                    versions = (
                        self.session.query(KbChunkVersion)
                        .filter_by(chunk_id=chunk.id)
                        .all()
                    )
                    for ver in versions:
                        self.session.delete(ver)
                    self.session.delete(chunk)
                jobs = self.session.query(IndexJob).filter_by(document_id=doc.id).all()
                for job in jobs:
                    self.session.delete(job)
                self._unlink_storage(doc.storage_path)
                self.session.delete(doc)
                deleted_docs += 1
            if wipe_all:
                for folder in self.session.query(KbFolder).filter_by(kb_id=kb.id).all():
                    self.session.delete(folder)
                self.session.delete(kb)
        self.session.flush()
        return deleted_docs

    def delete_node(self, node_id: int, *, allow_with_children: bool = False) -> dict[str, Any]:
        """删除节点并清掉其材料/相关内容。
        默认有下级时拒绝（须先删下级）；整组织拆除时可 allow_with_children=True。
        """
        node = self.session.get(OrgNode, node_id)
        if node is None:
            raise ValueError("节点不存在")
        child_count = (
            self.session.query(OrgNode).filter_by(parent_id=node_id).count()
        )
        if child_count and not allow_with_children:
            raise ValueError(
                f"「{node.name}」下还有 {child_count} 个下级，请先删光下级再删本节点"
            )
        scene_id = node.scene_id
        wipe_all_kb = node.parent_id is None
        ordered_ids = self._subtree_ids(node_id) if allow_with_children else [node_id]
        node_ids = set(ordered_ids)

        material_info = self._purge_materials_for_nodes(node_ids)
        material_ids = material_info["material_ids"]
        filenames = material_info["filenames"]
        removed_reviews = self._purge_reviews_for_materials(scene_id, material_ids, node_ids)
        self._scrub_rules_for_nodes(scene_id, node_ids)
        deleted_kb_docs = self._purge_kb_for_nodes(
            scene_id,
            node_ids=node_ids,
            material_filenames=filenames,
            wipe_all=wipe_all_kb,
        )

        for nid in ordered_ids:
            row = self.session.get(OrgNode, nid)
            if row is not None:
                self.session.delete(row)
        self.session.flush()
        return {
            "deleted_node_ids": ordered_ids,
            "deleted_materials": material_info["deleted_materials"],
            "deleted_reviews": removed_reviews,
            "deleted_kb_documents": deleted_kb_docs,
        }

    def delete_scene_by_id(self, scene_id: int) -> dict[str, Any]:
        """按主键删除整套组织（编码为空时也能删对）。"""
        scene = self.session.get(OrgScene, scene_id)
        if scene is None:
            raise ValueError("组织不存在")
        return self._delete_scene_row(scene)

    def delete_scene(self, scene_code: str) -> dict[str, Any]:
        """删除整套组织，并清掉其节点、材料、职责条目、联审、规则、知识库等全部关联数据。"""
        code = (scene_code or "").strip()
        if not code:
            raise ValueError("组织编码为空，请按组织编号删除")
        scene = self.session.query(OrgScene).filter_by(code=code).one_or_none()
        if scene is None:
            raise ValueError("组织不存在")
        return self._delete_scene_row(scene)

    def _delete_scene_row(self, scene: OrgScene) -> dict[str, Any]:
        """按依赖顺序清空该组织下全部业务数据，再删组织本身。"""
        scene_id = scene.id
        nodes = self.session.query(OrgNode).filter_by(scene_id=scene_id).all()
        node_ids = {n.id for n in nodes}
        # 子先于父，便于删除
        ordered_node_ids: list[int] = []
        for root in [n for n in nodes if n.parent_id is None]:
            ordered_node_ids.extend(self._subtree_ids(root.id))
        for n in nodes:
            if n.id not in ordered_node_ids:
                ordered_node_ids.append(n.id)

        reviews = self.session.query(AuditReview).filter_by(scene_id=scene_id).all()
        review_ids = [r.id for r in reviews]
        batches = self.session.query(AuditBatch).filter_by(scene_id=scene_id).all()
        batch_ids = [b.id for b in batches]
        materials = self.session.query(Material).filter_by(scene_id=scene_id).all()
        material_ids = {m.id for m in materials}

        summary = {
            "scene_id": scene_id,
            "scene_code": scene.code,
            "scene_name": scene.name,
            "deleted_node_ids": list(ordered_node_ids),
            "deleted_materials": 0,
            "deleted_reviews": 0,
            "deleted_kb_documents": 0,
            "deleted_rules": 0,
            "deleted_suggestions": 0,
            "deleted_batches": 0,
            "deleted_duty_items": 0,
            "deleted_feedback": 0,
            "deleted_findings": 0,
            "deleted_events": 0,
            "deleted_topics": 0,
            "deleted_storage_dir": False,
        }

        # 1) 审核发现问题 / 操作记录（必须先于审核单、批次）
        for rid in review_ids:
            for finding in self.session.query(Finding).filter_by(audit_review_id=rid).all():
                self.session.delete(finding)
                summary["deleted_findings"] += 1
            for event in self.session.query(AuditEvent).filter_by(audit_review_id=rid).all():
                self.session.delete(event)
                summary["deleted_events"] += 1
        for bid in batch_ids:
            for finding in self.session.query(Finding).filter_by(batch_id=bid).all():
                self.session.delete(finding)
                summary["deleted_findings"] += 1
            for event in self.session.query(AuditEvent).filter_by(batch_id=bid).all():
                self.session.delete(event)
                summary["deleted_events"] += 1

        # 2) 飞轮 / 待审反馈
        for ev in self.session.query(FeedbackEvent).filter_by(scene_id=scene_id).all():
            self.session.delete(ev)
            summary["deleted_feedback"] += 1

        # 3) 审核单、旧批次
        for review in reviews:
            self.session.delete(review)
            summary["deleted_reviews"] += 1
        for batch in batches:
            self.session.delete(batch)
            summary["deleted_batches"] += 1

        # 4) 规则、待审草稿、工作主题
        rules = self.session.query(ReviewRule).filter_by(scene_id=scene_id).all()
        summary["deleted_rules"] = len(rules)
        for rule in rules:
            self.session.delete(rule)
        sugs = self.session.query(RuleSuggestion).filter_by(scene_id=scene_id).all()
        summary["deleted_suggestions"] = len(sugs)
        for sug in sugs:
            self.session.delete(sug)
        topics = self.session.query(WorkTopic).filter_by(scene_id=scene_id).all()
        summary["deleted_topics"] = len(topics)
        for topic in topics:
            self.session.delete(topic)

        # 5) 材料、版本、职责条目（含文件）
        filenames = {m.filename for m in materials if m.filename}
        for mid in material_ids:
            for ver in self.session.query(MaterialVersion).filter_by(material_id=mid).all():
                self._unlink_storage(ver.storage_path)
                self.session.delete(ver)
            for item in self.session.query(DutyItem).filter_by(material_id=mid).all():
                self.session.delete(item)
                summary["deleted_duty_items"] += 1
        for mat in materials:
            self._unlink_storage(mat.storage_path)
            self.session.delete(mat)
            summary["deleted_materials"] += 1
        for item in self.session.query(DutyItem).filter_by(scene_id=scene_id).all():
            self.session.delete(item)
            summary["deleted_duty_items"] += 1
        if node_ids:
            for item in (
                self.session.query(DutyItem).filter(DutyItem.org_node_id.in_(node_ids)).all()
            ):
                self.session.delete(item)
                summary["deleted_duty_items"] += 1

        # 6) 知识库（文档、分块、任务、库本身）
        summary["deleted_kb_documents"] = self._purge_kb_for_nodes(
            scene_id,
            node_ids=node_ids,
            material_filenames=filenames,
            wipe_all=True,
        )

        # 7) 组织树与旧部门表
        for nid in ordered_node_ids:
            row = self.session.get(OrgNode, nid)
            if row is not None:
                self.session.delete(row)
        for dept in self.session.query(Department).filter_by(scene_id=scene_id).all():
            self.session.delete(dept)

        # 8) 组织记录 + 磁盘目录
        self.session.delete(scene)
        self.session.flush()
        summary["deleted_storage_dir"] = self._purge_scene_storage_dir(scene_id)
        return summary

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

    def has_department_nodes(self, scene: OrgScene) -> bool:
        """是否已有非根的启用组织节点（有结构可对齐）。"""
        root_ids = [
            n.id
            for n in self.session.query(OrgNode)
            .filter_by(scene_id=scene.id, parent_id=None, enabled=True)
            .all()
        ]
        q = self.session.query(OrgNode).filter_by(scene_id=scene.id, enabled=True)
        if root_ids:
            q = q.filter(OrgNode.parent_id.isnot(None))
        return q.count() > 0

    def find_node_by_name_or_alias(self, scene: OrgScene, name: str) -> OrgNode | None:
        """按主名或 aliases 找启用节点。"""
        text = (name or "").strip()
        if not text:
            return None
        hit = (
            self.session.query(OrgNode)
            .filter_by(scene_id=scene.id, name=text, enabled=True)
            .order_by(OrgNode.id)
            .first()
        )
        if hit is not None:
            return hit
        for node in (
            self.session.query(OrgNode)
            .filter_by(scene_id=scene.id, enabled=True)
            .order_by(OrgNode.id)
            .all()
        ):
            aliases = list(node.aliases or [])
            if text in aliases:
                return node
        return None

    def ensure_org_from_power_sections(
        self,
        scene: OrgScene,
        sections: list[dict[str, Any]],
        *,
        force_create: bool = False,
        hierarchy_rows: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        从权责清单部门段对齐/补齐组织树。
        清单里有、树里没有的部门（及处室）一律自动新建；已有的合并别名。
        hierarchy_rows 可选：[{name, parent_name, level_type}]，用于按推断层级挂接/改挂。
        force_create 保留兼容，行为与「缺则建」一致。
        """
        root = self.ensure_root(scene)
        created = 0
        matched = 0
        updated_aliases = 0
        reparented = 0
        unmatched: list[str] = []
        mapping: dict[str, int] = {}

        # name -> section
        sec_by_name: dict[str, dict[str, Any]] = {}
        for sec in sections:
            primary = (sec.get("primary") or "").strip()
            if primary:
                sec_by_name[primary] = sec

        parent_by_name: dict[str, str] = {}
        level_by_name: dict[str, str] = {}
        for row in hierarchy_rows or []:
            name = str(row.get("name") or "").strip()
            if not name or name not in sec_by_name:
                continue
            parent_by_name[name] = str(row.get("parent_name") or "").strip()
            lv = str(row.get("level_type") or "department").strip() or "department"
            if lv not in {"department", "office"}:
                lv = "department"
            level_by_name[name] = lv

        # 处理顺序：有层级表时按父先于子；否则保持 sections 原序
        if hierarchy_rows:
            ordered_names: list[str] = []
            seen_names: set[str] = set()

            def _place(n: str) -> None:
                if n in seen_names or n not in sec_by_name:
                    return
                p = parent_by_name.get(n) or ""
                if p:
                    _place(p)
                if n not in seen_names:
                    seen_names.add(n)
                    ordered_names.append(n)

            for n in sec_by_name:
                _place(n)
            for n in sec_by_name:
                if n not in seen_names:
                    ordered_names.append(n)
        else:
            ordered_names = list(sec_by_name.keys())

        build = force_create or not self.has_department_nodes(scene)
        name_to_node: dict[str, OrgNode] = {root.name: root}

        def _resolve_parent(primary: str) -> OrgNode:
            parent_name = parent_by_name.get(primary) or ""
            if not parent_name:
                return root
            parent = name_to_node.get(parent_name)
            if parent is None:
                parent = self.find_node_by_name_or_alias(scene, parent_name)
            if parent is None:
                return root
            return parent

        for i, primary in enumerate(ordered_names):
            sec = sec_by_name[primary]
            aliases = [a for a in list(sec.get("aliases") or []) if a and a != primary]
            desired_level = level_by_name.get(primary) or "department"
            parent = _resolve_parent(primary)

            node = self.find_node_by_name_or_alias(scene, primary)
            if node is None:
                for a in aliases:
                    node = self.find_node_by_name_or_alias(scene, a)
                    if node is not None:
                        break
            if node is None:
                code = _auto_code(primary, i + 1)
                while (
                    self.session.query(OrgNode)
                    .filter_by(scene_id=scene.id, code=code)
                    .one_or_none()
                    is not None
                ):
                    code = _auto_code(primary, i + 1000 + created)
                path = f"{parent.path_cache}/{primary}" if parent.path_cache else primary
                node = OrgNode(
                    scene_id=scene.id,
                    parent_id=parent.id,
                    code=code,
                    name=primary,
                    level_type=desired_level,
                    aliases=aliases,
                    enabled=True,
                    sort_order=i,
                    path_cache=path,
                )
                self.session.add(node)
                self.session.flush()
                created += 1
            else:
                matched += 1
                existing = list(node.aliases or [])
                merged = list(existing)
                for a in aliases:
                    if a not in merged and a != node.name:
                        merged.append(a)
                if primary != node.name and primary not in merged:
                    merged.append(primary)
                if merged != existing:
                    node.aliases = merged
                    updated_aliases += 1
                    self.session.flush()
                # 已有节点：按推断改挂（防环失败则保持原样）
                need_move = node.parent_id != parent.id and node.id != root.id
                need_level = (node.level_type or "") != desired_level
                if need_move or need_level:
                    try:
                        self.update_node(
                            node.id,
                            parent_id=parent.id if need_move else None,
                            move_parent=need_move,
                            level_type=desired_level if need_level else None,
                        )
                        if need_move:
                            reparented += 1
                        node = self.session.get(OrgNode, node.id) or node
                    except ValueError:
                        unmatched.append(primary)

            name_to_node[primary] = node
            mapping[primary] = node.id
            for a in aliases:
                mapping.setdefault(a, node.id)

            # 责任科室 → 处室节点（挂在部门下）
            for oi, office_name in enumerate(sec.get("offices") or []):
                office_name = (office_name or "").strip()
                if not office_name or office_name == node.name:
                    continue
                office = (
                    self.session.query(OrgNode)
                    .filter_by(scene_id=scene.id, parent_id=node.id, name=office_name)
                    .one_or_none()
                )
                if office is None:
                    # 可能已挂在别处：按名查找后改挂到本部门下
                    office = self.find_node_by_name_or_alias(scene, office_name)
                    if office is not None and office.id != root.id:
                        try:
                            self.update_node(
                                office.id,
                                parent_id=node.id,
                                move_parent=True,
                                level_type="office",
                            )
                            reparented += 1
                            office = self.session.get(OrgNode, office.id) or office
                        except ValueError:
                            office = None
                if office is None:
                    ocode = _auto_code(office_name, created + oi + 1)
                    while (
                        self.session.query(OrgNode)
                        .filter_by(scene_id=scene.id, code=ocode)
                        .one_or_none()
                        is not None
                    ):
                        ocode = _auto_code(office_name, created + 2000 + oi)
                    office = OrgNode(
                        scene_id=scene.id,
                        parent_id=node.id,
                        code=ocode,
                        name=office_name,
                        level_type="office",
                        aliases=[],
                        enabled=True,
                        sort_order=oi,
                        path_cache=f"{node.path_cache}/{office_name}"
                        if node.path_cache
                        else office_name,
                    )
                    self.session.add(office)
                    self.session.flush()
                    created += 1
                if office is not None:
                    mapping[office_name] = office.id
                    name_to_node[office_name] = office

        self.session.flush()
        return {
            "built": build or created > 0,
            "created": created,
            "matched": matched,
            "updated_aliases": updated_aliases,
            "reparented": reparented,
            "unmatched": unmatched,
            "dept_node_ids": mapping,
            "root_id": root.id,
            "hierarchy": {
                "applied": bool(hierarchy_rows),
                "reparented": reparented,
                "row_count": len(hierarchy_rows or []),
            },
        }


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
    source: str | None = None,
) -> ReviewRule:
    from duty_engine.rule_source import (
        SOURCE_MANUAL,
        attach_provenance,
        resolve_rule_source,
    )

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
    definition = dict(definition or {})
    resolved = resolve_rule_source(source=source, definition=definition)
    # 列上存规范码；provenance 同步带上入口
    if not isinstance(definition.get("provenance"), dict) or not definition["provenance"].get(
        "entry"
    ):
        definition = attach_provenance(
            definition,
            entry=source or resolved or SOURCE_MANUAL,
        )
    else:
        # 保证 entry 可被展示层归一
        definition = attach_provenance(
            definition,
            entry=source or definition["provenance"].get("entry") or resolved,
            source_refs=definition["provenance"].get("source_refs"),
            extra={
                k: v
                for k, v in definition["provenance"].items()
                if k not in {"entry", "entry_raw", "source_refs"}
            },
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
        definition=definition,
        enabled=enabled,
        source=resolved,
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


def _subtree_node_ids(session: Session, root_id: int) -> list[int]:
    """含子节点的全部节点 id（含自身）。"""
    ids = [root_id]
    frontier = [root_id]
    guard = 0
    while frontier and guard < 10_000:
        guard += 1
        kids = (
            session.query(OrgNode)
            .filter(OrgNode.parent_id.in_(frontier), OrgNode.enabled.is_(True))
            .all()
        )
        frontier = [k.id for k in kids if k.id not in ids]
        ids.extend(frontier)
    return ids


def batch_set_rules_enabled_by_dept(
    session: Session,
    *,
    scene_id: int,
    owner_dept_id: int,
    enabled: bool,
    include_descendants: bool = False,
) -> dict:
    """
    按归属部门批量启停正式规则。
    include_descendants=True 时，归属为该部门或其下级处室的规则一并处理。
    """
    node = session.get(OrgNode, owner_dept_id)
    if node is None or node.scene_id != scene_id:
        raise ValueError("部门节点不存在或不属于当前组织结构")
    if not node.enabled:
        raise ValueError("部门节点已停用")

    owner_ids = (
        _subtree_node_ids(session, owner_dept_id)
        if include_descendants
        else [owner_dept_id]
    )
    rows = (
        session.query(ReviewRule)
        .filter(
            ReviewRule.scene_id == scene_id,
            ReviewRule.owner_dept_id.in_(owner_ids),
        )
        .order_by(ReviewRule.id)
        .all()
    )
    changed: list[int] = []
    skipped: list[dict] = []
    already = 0
    for rule in rows:
        if bool(rule.enabled) == bool(enabled):
            already += 1
            continue
        try:
            set_review_rule_enabled(session, rule.id, enabled=enabled)
            changed.append(rule.id)
        except ValueError as exc:
            skipped.append({"rule_id": rule.id, "reason": str(exc)})
    session.flush()
    return {
        "owner_dept_id": owner_dept_id,
        "owner_name": node.name,
        "include_descendants": include_descendants,
        "enabled": enabled,
        "matched": len(rows),
        "changed": len(changed),
        "already": already,
        "skipped": skipped,
        "rule_ids": changed,
    }
