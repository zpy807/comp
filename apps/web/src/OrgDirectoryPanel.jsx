import React, { useEffect, useMemo, useState } from "react";

const SAMPLE_ORG = "docs/samples/army-military-region/org/organization-directory.csv";

const LEVEL_LABEL = {
  root: "根",
  department: "部门",
  office: "处室",
};

const LEVEL_OPTIONS = [
  { id: "root", label: "根" },
  { id: "department", label: "部门" },
  { id: "office", label: "处室" },
];

const OUTLINE_HINT = `示例·某陆军军区
  参谋部
    作战处
    训练处
  政治工作部
  后勤保障部`;

function countNodes(nodes) {
  let n = 0;
  const walk = (list) => {
    for (const node of list || []) {
      n += 1;
      walk(node.children);
    }
  };
  walk(nodes);
  return n;
}

function maxDepth(nodes, depth = 1) {
  if (!nodes?.length) return 0;
  return Math.max(...nodes.map((n) => Math.max(depth, maxDepth(n.children, depth + 1))));
}

function childCount(node) {
  return (node.children || []).length;
}

function collectIdsByDepth(nodes, maxOpenDepth, depth = 0, acc = new Set()) {
  for (const node of nodes || []) {
    if (depth >= maxOpenDepth && node.children?.length) acc.add(node.id);
    collectIdsByDepth(node.children, maxOpenDepth, depth + 1, acc);
  }
  return acc;
}

function filterTree(nodes, q) {
  if (!q) return nodes || [];
  const needle = q.trim().toLowerCase();
  if (!needle) return nodes || [];
  const walk = (list) => {
    const out = [];
    for (const node of list || []) {
      const kids = walk(node.children || []);
      const hit =
        String(node.name || "").toLowerCase().includes(needle) ||
        String(node.code || "").toLowerCase().includes(needle) ||
        String(node.path || "").toLowerCase().includes(needle);
      if (hit || kids.length) out.push({ ...node, children: kids });
    }
    return out;
  };
  return walk(nodes);
}

function levelLabel(level) {
  return LEVEL_LABEL[level] || level || "节点";
}

function TreeRow({ node, depth, selectedId, collapsed, query, onToggle, onSelect, onQuickAdd }) {
  const hasChildren = Boolean(node.children?.length);
  const isCollapsed = collapsed.has(node.id);
  const disabled = node.enabled === false;
  const name = String(node.name || "");
  const q = query.trim().toLowerCase();
  const matched = q && name.toLowerCase().includes(q);

  return (
    <div className="od-tree-branch">
      <div
        className={`od-tree-row${selectedId === node.id ? " is-active" : ""}${disabled ? " is-disabled" : ""}${matched ? " is-match" : ""}`}
        style={{ "--od-depth": depth }}
        onClick={() => onSelect(node)}
      >
        <button
          type="button"
          className="od-tree-twist"
          aria-label={isCollapsed ? "展开" : "折叠"}
          disabled={!hasChildren}
          onClick={(e) => {
            e.stopPropagation();
            if (hasChildren) onToggle(node.id);
          }}
        >
          {hasChildren ? (isCollapsed ? "▸" : "▾") : ""}
        </button>
        <span className={`od-dot od-dot--${node.level_type || "department"}`} />
        <div className="od-tree-main">
          <div className="od-tree-title">{node.name}</div>
          <div className="od-tree-sub">
            {levelLabel(node.level_type)}
            {node.code ? ` · ${node.code}` : ""}
            {hasChildren ? ` · ${childCount(node)} 下级` : ""}
          </div>
        </div>
        {disabled && <span className="od-pill od-pill--muted">停用</span>}
        <button
          type="button"
          className="od-icon-btn"
          title="新增下级"
          disabled={disabled}
          onClick={(e) => {
            e.stopPropagation();
            onSelect(node);
            onQuickAdd(node);
          }}
        >
          +
        </button>
      </div>
      {hasChildren && !isCollapsed &&
        node.children.map((child) => (
          <TreeRow
            key={child.id}
            node={child}
            depth={depth + 1}
            selectedId={selectedId}
            collapsed={collapsed}
            query={query}
            onToggle={onToggle}
            onSelect={onSelect}
            onQuickAdd={onQuickAdd}
          />
        ))}
    </div>
  );
}

function ChartNode({ node, depth, selectedId, collapsed, onToggle, onSelect }) {
  const kids = node.children || [];
  const hasChildren = kids.length > 0;
  const isCollapsed = collapsed.has(node.id);
  const disabled = node.enabled === false;
  const showKids = hasChildren && !isCollapsed;

  return (
    <li className={`od-chart-item${showKids ? " has-kids" : ""}`}>
      <div
        className={`od-chart-card od-chart-card--${node.level_type || "department"}${selectedId === node.id ? " is-active" : ""}${disabled ? " is-disabled" : ""}`}
        onClick={() => onSelect(node)}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onSelect(node);
          }
        }}
      >
        <div className="od-chart-card__level">{levelLabel(node.level_type)}</div>
        <div className="od-chart-card__name">{node.name}</div>
        <div className="od-chart-card__meta">
          {hasChildren ? `${kids.length} 个下级` : "末端节点"}
          {disabled ? " · 已停用" : ""}
        </div>
        {hasChildren && (
          <button
            type="button"
            className="od-chart-toggle"
            onClick={(e) => {
              e.stopPropagation();
              onToggle(node.id);
            }}
          >
            {isCollapsed ? `展开 ${kids.length} 个下级` : "收起下级"}
          </button>
        )}
      </div>
      {showKids && (
        <ul className="od-chart-row">
          {kids.map((child) => (
            <ChartNode
              key={child.id}
              node={child}
              depth={depth + 1}
              selectedId={selectedId}
              collapsed={collapsed}
              onToggle={onToggle}
              onSelect={onSelect}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

export default function OrgDirectoryPanel({
  api,
  wrap,
  setMsg,
  sceneCode,
  setSceneCode,
  scenes,
  orgTree,
  orgFlat,
  refreshOrg,
  refreshScenes,
  ensureScene,
  newSceneName,
  setNewSceneName,
}) {
  const [view, setView] = useState("chart");
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState(() => new Set());
  const [selectedId, setSelectedId] = useState(null);
  const [editName, setEditName] = useState("");
  const [editLevel, setEditLevel] = useState("department");
  const [editAliases, setEditAliases] = useState("");
  const [childName, setChildName] = useState("");
  const [childCode, setChildCode] = useState("");
  const [childLevel, setChildLevel] = useState("department");
  const [showChildForm, setShowChildForm] = useState(false);
  const [sheet, setSheet] = useState(null); // import | outline | scene | power
  const [outlineText, setOutlineText] = useState(OUTLINE_HINT);
  const [outlineReplace, setOutlineReplace] = useState(false);
  const [chartScale, setChartScale] = useState(1);
  const [powerIngestItems, setPowerIngestItems] = useState(true);
  const [powerExtractRules, setPowerExtractRules] = useState(true);
  const [powerReplaceMaterials, setPowerReplaceMaterials] = useState(false);
  const [powerBusy, setPowerBusy] = useState(false);

  const selected = useMemo(
    () => orgFlat.find((n) => String(n.id) === String(selectedId)) || null,
    [orgFlat, selectedId]
  );

  const visibleTree = useMemo(() => filterTree(orgTree, query), [orgTree, query]);

  const stats = useMemo(() => {
    const total = orgFlat.length;
    const enabled = orgFlat.filter((n) => n.enabled !== false).length;
    const depth = maxDepth(orgTree);
    return { total, enabled, depth, nodes: countNodes(orgTree) };
  }, [orgFlat, orgTree]);

  useEffect(() => {
    if (!orgTree.length) {
      setCollapsed(new Set());
      return;
    }
    // 结构图默认只展开两层，避免一上来铺满
    setCollapsed(collectIdsByDepth(orgTree, 1));
  }, [sceneCode]);

  useEffect(() => {
    if (query.trim()) setCollapsed(new Set());
  }, [query]);

  useEffect(() => {
    if (!selectedId && orgFlat[0]) setSelectedId(orgFlat[0].id);
    if (selectedId && orgFlat.length && !orgFlat.some((n) => n.id === selectedId)) {
      setSelectedId(orgFlat[0]?.id || null);
    }
  }, [orgFlat, selectedId]);

  useEffect(() => {
    if (!selected) {
      setEditName("");
      setEditLevel("department");
      setEditAliases("");
      return;
    }
    setEditName(selected.name || "");
    setEditLevel(selected.level_type || "department");
    setEditAliases((selected.aliases || []).join("、"));
    setShowChildForm(false);
  }, [selected?.id]);

  function toggleCollapsed(id) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function expandAll() {
    setCollapsed(new Set());
  }

  function collapseDeep() {
    setCollapsed(collectIdsByDepth(orgTree, 1));
  }

  function selectNode(node) {
    setSelectedId(node.id);
  }

  async function saveNode() {
    if (!selected) return;
    await api.updateOrgNode(selected.id, {
      name: editName.trim(),
      level_type: editLevel,
      aliases: editAliases
        .split(/[、,，]/)
        .map((s) => s.trim())
        .filter(Boolean),
    });
    await refreshOrg();
    setMsg("节点已保存");
  }

  async function addChild() {
    const parent = selected;
    const name = childName.trim();
    if (!parent) throw new Error("请先在树上点选上级节点");
    if (!name) throw new Error("请填写下级名称");
    if (parent.enabled === false) throw new Error("上级已停用，不能再加下级");
    const code =
      childCode.trim() ||
      `n-${String(parent.id)}-${Date.now().toString(36).slice(-6)}`;
    const created = await api.createOrgNode(sceneCode, {
      code,
      name,
      level_type: childLevel,
      parent_id: Number(parent.id),
    });
    setChildName("");
    setChildCode("");
    setShowChildForm(false);
    setCollapsed((prev) => {
      const next = new Set(prev);
      next.delete(parent.id);
      return next;
    });
    await refreshOrg();
    if (created?.id != null) setSelectedId(created.id);
    setMsg(`已新增下级「${name}」`);
  }

  async function deleteSelectedNode() {
    if (!selected) throw new Error("请先选择要删除的节点");
    const childHint = childCount(selected) ? `及其 ${childCount(selected)} 个直接下级` : "";
    const ok = window.confirm(
      `确定删除「${selected.name}」${childHint}吗？\n会一并删除该节点（含下级）下的材料文件，以及挂在本套结构上的相关知识库内容。此操作不可恢复。`
    );
    if (!ok) return;
    const result = await api.deleteOrgNode(selected.id);
    const parentId = selected.parent_id;
    await refreshOrg();
    setSelectedId(parentId ?? orgFlat[0]?.id ?? null);
    setMsg(
      `已删除 ${result.deleted_node_ids?.length || 1} 个节点，材料 ${result.deleted_materials || 0} 份，知识库文档 ${result.deleted_kb_documents || 0} 份`
    );
  }

  async function deleteOrganization(target) {
    const scene =
      target && typeof target === "object"
        ? target
        : (scenes || []).find((s) => s.code === target || String(s.id) === String(target));
    if (!scene?.id) throw new Error("请先选择要删除的组织");
    const label = scene.name || scene.code || `组织#${scene.id}`;
    const ok = window.confirm(
      `确定删除组织「${label}」吗？\n会永久删除该组织下的全部部门节点、职责材料、联审记录、规则、知识库文档及相关文件。此操作不可恢复。`
    );
    if (!ok) return;
    // 按编号删，避免空编码/编码冲突时删错或请求打空
    const result = await api.deleteSceneById(scene.id);
    await refreshScenes?.();
    const next = (await api.listScenes().catch(() => [])) || [];
    const removedCode = result.scene_code ?? scene.code;
    const nextCode =
      next.find((s) => s.id !== scene.id && s.code !== removedCode)?.code || next[0]?.code || "";
    setSceneCode(nextCode);
    if (nextCode) {
      await refreshOrg(nextCode);
    } else {
      setSelectedId(null);
      await refreshOrg("");
    }
    setSheet(null);
    setMsg(
      `已删除组织「${label}」：节点 ${result.deleted_node_ids?.length || 0}，材料 ${result.deleted_materials || 0}，规则 ${result.deleted_rules || 0}，知识库文档 ${result.deleted_kb_documents || 0}`
    );
  }

  async function createOrganization() {
    const name = String(newSceneName || "").trim();
    if (!name) throw new Error("请填写组织名称");
    const code = await ensureScene(undefined, name);
    await refreshOrg(code);
    setSheet(null);
    setNewSceneName("");
    setMsg(`已新增组织「${name}」`);
  }

  return (
    <div className="od">
      <header className="od-hero">
        <div className="od-hero__text">
          <div className="od-kicker">组织结构</div>
          <h2 className="od-title">组织名录</h2>
          <p className="od-desc">用结构图看清上下级，点节点在右侧改；导入和整树录入收在工具里，不占主画面。</p>
        </div>
        <div className="od-stats">
          <div className="od-stat">
            <strong>{stats.total}</strong>
            <span>节点</span>
          </div>
          <div className="od-stat">
            <strong>{stats.depth}</strong>
            <span>层数</span>
          </div>
          <div className="od-stat">
            <strong>{stats.enabled}</strong>
            <span>启用</span>
          </div>
        </div>
      </header>

      <div className="od-toolbar">
        <div className="od-seg" role="tablist" aria-label="视图">
          <button
            type="button"
            className={view === "chart" ? "is-on" : ""}
            onClick={() => setView("chart")}
          >
            结构图
          </button>
          <button
            type="button"
            className={view === "tree" ? "is-on" : ""}
            onClick={() => setView("tree")}
          >
            树列表
          </button>
        </div>

        <div className="od-search">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索名称 / 编码 / 路径"
          />
        </div>

        <div className="od-toolbar__actions">
          <button type="button" className="ghost" onClick={expandAll}>
            全部展开
          </button>
          <button type="button" className="ghost" onClick={collapseDeep}>
            只看两层
          </button>
          <button type="button" className="ghost" onClick={() => setSheet("import")}>
            导入
          </button>
          <button type="button" className="primary" onClick={() => setSheet("power")}>
            从权责清单导入
          </button>
          <button type="button" className="ghost" onClick={() => setSheet("outline")}>
            整树录入
          </button>
          <button type="button" className="ghost" onClick={() => setSheet("scene")}>
            组织管理
          </button>
          <button
            type="button"
            className="ghost"
            disabled={!selected || selected.enabled === false}
            onClick={() => {
              if (!selected) return;
              setShowChildForm(true);
              setView("tree");
            }}
          >
            新增下级
          </button>
          <button
            type="button"
            className="danger"
            disabled={!selected}
            onClick={() => wrap(deleteSelectedNode)}
          >
            删除节点
          </button>
          <button type="button" className="ghost" onClick={() => wrap(() => refreshOrg())}>
            刷新
          </button>
        </div>
      </div>

      <div className={`od-body${selected ? " has-detail" : ""}`}>
        <section className="od-stage card">
          {!orgTree.length && (
            <div className="od-empty">
              <div className="od-empty__title">还没有组织结构</div>
              <p>可以导入样例、从权责清单建树、上传 CSV，或粘贴缩进大纲。</p>
              <div className="actions">
                <button
                  type="button"
                  className="primary"
                  onClick={() =>
                    wrap(async () => {
                      const code = await ensureScene("army-military-region", "示例·某陆军军区");
                      await api.importOrg(code, SAMPLE_ORG);
                      await refreshOrg(code);
                      setMsg("已导入样例组织名录");
                    })
                  }
                >
                  导入样例
                </button>
                <button type="button" className="ghost" onClick={() => setSheet("power")}>
                  从权责清单导入
                </button>
                <button type="button" className="ghost" onClick={() => setSheet("import")}>
                  上传 CSV
                </button>
                <button type="button" className="ghost" onClick={() => setSheet("outline")}>
                  粘贴大纲
                </button>
                <button
                  type="button"
                  className="ghost"
                  onClick={() =>
                    wrap(async () => {
                      const code = await ensureScene();
                      await api.createOrgNode(code, {
                        code: `${code}-root`,
                        name: newSceneName || code,
                        level_type: "root",
                      });
                      await refreshOrg(code);
                      setMsg("已创建根节点");
                    })
                  }
                >
                  从空根开始
                </button>
              </div>
            </div>
          )}

          {!!orgTree.length && view === "tree" && (
            <div className="od-tree">
              {visibleTree.map((n) => (
                <TreeRow
                  key={n.id}
                  node={n}
                  depth={0}
                  selectedId={selectedId}
                  collapsed={collapsed}
                  query={query}
                  onToggle={toggleCollapsed}
                  onSelect={selectNode}
                  onQuickAdd={() => setShowChildForm(true)}
                />
              ))}
              {!visibleTree.length && <p className="lead">没有匹配「{query}」的节点</p>}
            </div>
          )}

          {!!orgTree.length && view === "chart" && (
            <div className="od-chart-wrap">
              <div className="od-chart-zoom">
                <button type="button" className="ghost" onClick={() => setChartScale((s) => Math.max(0.6, +(s - 0.1).toFixed(1)))}>
                  缩小
                </button>
                <button type="button" className="ghost" onClick={() => setChartScale(1)}>
                  适合窗口
                </button>
                <button type="button" className="ghost" onClick={() => setChartScale((s) => Math.min(1.4, +(s + 0.1).toFixed(1)))}>
                  放大
                </button>
              </div>
              <div className="od-chart-canvas" style={{ "--od-scale": chartScale }}>
                <ul className="od-chart">
                  {visibleTree.map((n) => (
                    <ChartNode
                      key={n.id}
                      node={n}
                      depth={0}
                      selectedId={selectedId}
                      collapsed={collapsed}
                      onToggle={toggleCollapsed}
                      onSelect={selectNode}
                    />
                  ))}
                </ul>
              </div>
            </div>
          )}
        </section>

        <aside className="od-detail card">
          {!selected && (
            <div className="od-detail__empty">
              <h3>节点详情</h3>
              <p className="lead">在结构图或树列表里点选一个节点，这里改名称、层级，并加下级。</p>
            </div>
          )}
          {selected && (
            <>
              <div className="od-detail__head">
                <div>
                  <div className="od-kicker">{levelLabel(selected.level_type)}</div>
                  <h3>{selected.name}</h3>
                </div>
                <span className={`od-pill${selected.enabled === false ? " od-pill--muted" : " od-pill--ok"}`}>
                  {selected.enabled === false ? "停用" : "启用"}
                </span>
              </div>
              <p className="od-path">{selected.path || selected.name}</p>

              <label>
                名称
                <input value={editName} onChange={(e) => setEditName(e.target.value)} />
              </label>
              <label>
                层级
                <select value={editLevel} onChange={(e) => setEditLevel(e.target.value)}>
                  {LEVEL_OPTIONS.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.label}
                    </option>
                  ))}
                  {!LEVEL_OPTIONS.some((o) => o.id === editLevel) && (
                    <option value={editLevel}>{editLevel}</option>
                  )}
                </select>
              </label>
              <label>
                别名
                <input
                  value={editAliases}
                  onChange={(e) => setEditAliases(e.target.value)}
                  placeholder="可用顿号分隔"
                />
              </label>

              <div className="actions od-detail__actions">
                <button type="button" className="primary" onClick={() => wrap(saveNode)}>
                  保存
                </button>
                {selected.enabled === false ? (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() =>
                      wrap(async () => {
                        await api.enableOrgNode(selected.id);
                        await refreshOrg();
                        setMsg("已启用");
                      })
                    }
                  >
                    启用
                  </button>
                ) : (
                  selected.parent_id != null && (
                    <button
                      type="button"
                      className="ghost"
                      onClick={() =>
                        wrap(async () => {
                          await api.disableOrgNode(selected.id);
                          await refreshOrg();
                          setMsg("已停用");
                        })
                      }
                    >
                      停用
                    </button>
                  )
                )}
                <button
                  type="button"
                  className="ghost"
                  disabled={selected.enabled === false}
                  onClick={() => setShowChildForm((v) => !v)}
                >
                  {showChildForm ? "收起新增" : "新增下级"}
                </button>
                <button type="button" className="danger" onClick={() => wrap(deleteSelectedNode)}>
                  删除
                </button>
              </div>

              {showChildForm && (
                <div className="od-child-form">
                  <div className="od-kicker">新增下级</div>
                  <label>
                    名称
                    <input value={childName} onChange={(e) => setChildName(e.target.value)} />
                  </label>
                <label>
                  编码（可空，空则自动生成）
                  <input
                    value={childCode}
                    onChange={(e) => setChildCode(e.target.value)}
                    placeholder="可留空自动生成"
                  />
                </label>
                <label>
                  层级
                  <select value={childLevel} onChange={(e) => setChildLevel(e.target.value)}>
                    {LEVEL_OPTIONS.filter((o) => o.id !== "root").map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  className="primary"
                  disabled={!childName.trim()}
                  onClick={() =>
                    wrap(async () => {
                      await addChild();
                    })
                  }
                >
                  确认新增
                </button>
                </div>
              )}
            </>
          )}
        </aside>
      </div>

      {sheet && (
        <div className="od-sheet" role="dialog" aria-modal="true">
          <button type="button" className="od-sheet__mask" aria-label="关闭" onClick={() => setSheet(null)} />
          <div className="od-sheet__panel card">
            {sheet === "import" && (
              <>
                <h3>导入组织名录</h3>
                <p className="lead">CSV 表头：编码、名称、类型、隶属、职能概要。也可一键导入内置样例。</p>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() =>
                      wrap(async () => {
                        const code = await ensureScene("army-military-region", "示例·某陆军军区");
                        await api.importOrg(code, SAMPLE_ORG);
                        await refreshOrg(code);
                        setSheet(null);
                        setMsg("已导入样例组织名录");
                      })
                    }
                  >
                    导入样例
                  </button>
                  <label className="ghost od-file-btn">
                    选择 CSV 文件
                    <input
                      type="file"
                      accept=".csv,text/csv,text/plain"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        e.target.value = "";
                        if (!file) return;
                        wrap(async () => {
                          const code = await ensureScene();
                          const r = await api.importOrgFile(code, file);
                          await refreshOrg(code);
                          setSheet(null);
                          setMsg(`已导入 ${r.imported} 条`);
                        });
                      }}
                    />
                  </label>
                  <button type="button" className="ghost" onClick={() => setSheet(null)}>
                    取消
                  </button>
                </div>
              </>
            )}

            {sheet === "power" && (
              <>
                <h3>从权责清单导入</h3>
                <p className="lead">
                  支持县级权责 Excel、住建局类 Word 权责表/大纲目录、PDF 调整目录。没有组织树时会按文档建部门；也可顺带拆条入库并生成待审规则。
                </p>
                <label className="od-check">
                  <input
                    type="checkbox"
                    checked={powerIngestItems}
                    onChange={(e) => setPowerIngestItems(e.target.checked)}
                  />
                  同时拆条入库（按部门挂材料）
                </label>
                <label className="od-check">
                  <input
                    type="checkbox"
                    checked={powerExtractRules}
                    onChange={(e) => setPowerExtractRules(e.target.checked)}
                  />
                  生成覆盖/重叠规则草稿（待审，不直接启用）
                </label>
                <label className="od-check">
                  <input
                    type="checkbox"
                    checked={powerReplaceMaterials}
                    onChange={(e) => setPowerReplaceMaterials(e.target.checked)}
                  />
                  若部门已有材料则替换
                </label>
                <div className="actions">
                  <label className={`primary od-file-btn${powerBusy ? " is-disabled" : ""}`}>
                    {powerBusy ? "正在导入…" : "选择清单文件"}
                    <input
                      type="file"
                      accept=".xlsx,.xlsm,.docx,.doc,.pdf,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/pdf,text/csv"
                      disabled={powerBusy}
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        e.target.value = "";
                        if (!file) return;
                        wrap(async () => {
                          setPowerBusy(true);
                          try {
                            const code = await ensureScene();
                            const r = await api.bootstrapFromPowerListFile(code, file, {
                              ingestItems: powerIngestItems,
                              extractRules: powerExtractRules,
                              replaceMaterials: powerReplaceMaterials,
                            });
                            await refreshOrg(code);
                            await refreshScenes?.();
                            setSheet(null);
                            setView("chart");
                            const orgCreated = r?.org?.created ?? 0;
                            const parents = r?.parse?.parent_count ?? 0;
                            const pending = r?.rules?.pending ?? 0;
                            setMsg(
                              `权责清单已导入：新建/补齐组织 ${orgCreated} 个节点，主项 ${parents} 条` +
                                (powerExtractRules ? `，待审规则 ${pending} 条` : "")
                            );
                          } finally {
                            setPowerBusy(false);
                          }
                        });
                      }}
                    />
                  </label>
                  <button type="button" className="ghost" disabled={powerBusy} onClick={() => setSheet(null)}>
                    取消
                  </button>
                </div>
              </>
            )}

            {sheet === "outline" && (
              <>
                <h3>整树录入</h3>
                <p className="lead">按缩进写整棵树，每两格空格低一级。需要替换旧结构时再勾选覆盖。</p>
                <textarea
                  rows={12}
                  value={outlineText}
                  onChange={(e) => setOutlineText(e.target.value)}
                  className="od-outline"
                />
                <label className="od-check">
                  <input
                    type="checkbox"
                    checked={outlineReplace}
                    onChange={(e) => setOutlineReplace(e.target.checked)}
                  />
                  覆盖未出现在大纲里的启用节点
                </label>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() =>
                      wrap(async () => {
                        const code = await ensureScene();
                        const r = await api.importOrgOutline(code, outlineText, outlineReplace);
                        await refreshOrg(code);
                        setSheet(null);
                        setView("chart");
                        setMsg(`已写入 ${r.imported} 个节点`);
                      })
                    }
                  >
                    应用大纲
                  </button>
                  <button type="button" className="ghost" onClick={() => setSheet(null)}>
                    取消
                  </button>
                </div>
              </>
            )}

            {sheet === "scene" && (
              <>
                <h3>组织管理</h3>
                <p className="lead">新增或删除整套组织。删除会清掉该组织下的部门树、材料、联审、规则和知识库文档。</p>

                <div className="od-kicker">已有组织</div>
                <div className="od-org-list">
                  {(scenes || []).length ? (
                    scenes.map((s) => {
                      const active = s.code === sceneCode;
                      return (
                        <div key={s.id ?? s.code} className={`od-org-row${active ? " is-active" : ""}`}>
                          <button
                            type="button"
                            className="od-org-row__main"
                            onClick={() => {
                              if (s.code) setSceneCode(s.code);
                              setSheet(null);
                            }}
                          >
                            <strong>{s.name || s.code || `组织#${s.id}`}</strong>
                            {active ? <span className="od-pill od-pill--ok">当前</span> : null}
                          </button>
                          <button
                            type="button"
                            className="danger"
                            onClick={(e) => {
                              e.stopPropagation();
                              wrap(() => deleteOrganization(s));
                            }}
                          >
                            删除
                          </button>
                        </div>
                      );
                    })
                  ) : (
                    <p className="lead">还没有组织，先在下面新增一个。</p>
                  )}
                </div>

                <div className="od-kicker" style={{ marginTop: 12 }}>
                  新增组织
                </div>
                <label>
                  组织名称
                  <input
                    value={newSceneName}
                    onChange={(e) => setNewSceneName(e.target.value)}
                    placeholder="例如：旌德县"
                  />
                </label>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    disabled={!String(newSceneName || "").trim()}
                    onClick={() => wrap(createOrganization)}
                  >
                    新增
                  </button>
                  <button type="button" className="ghost" onClick={() => setSheet(null)}>
                    关闭
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
