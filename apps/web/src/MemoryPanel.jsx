import React, { useEffect, useState } from "react";

/**
 * 长期记忆联调面板（对齐官方文档 23-memory + weknora-web MemorySettings）。
 */
export default function MemoryPanel({ api, wrap, setMsg }) {
  const [tab, setTab] = useState("settings");
  const [settings, setSettings] = useState(null);
  const [wsConfig, setWsConfig] = useState(null);
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState("active");
  const [topics, setTopics] = useState([]);
  const [docs, setDocs] = useState([]);
  const [draftKind, setDraftKind] = useState("preference");
  const [draftContent, setDraftContent] = useState("");
  const [recallQuery, setRecallQuery] = useState("偏好");
  const [recallResult, setRecallResult] = useState(null);
  const [consolidateResult, setConsolidateResult] = useState(null);

  async function refreshSettings() {
    const [s, w] = await Promise.all([api.getMemorySettings(), api.getMemoryWorkspace()]);
    setSettings(s.data);
    setWsConfig(w.data);
  }

  async function refreshItems(status = statusFilter) {
    const r = await api.listMemoryItems({ status, limit: 100 });
    setItems(r.data || []);
    setTotal(r.total ?? (r.data || []).length);
  }

  async function refreshTopics() {
    const r = await api.listMemoryTopics({ limit: 50 });
    setTopics(r.data || []);
  }

  async function refreshDocs() {
    const r = await api.listMemoryDocuments({ limit: 50 });
    setDocs(r.data || []);
  }

  useEffect(() => {
    wrap(async () => {
      if (tab === "settings") await refreshSettings();
      if (tab === "items") await refreshItems();
      if (tab === "topics") await refreshTopics();
      if (tab === "docs") await refreshDocs();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, statusFilter]);

  return (
    <div className="card">
      <h2>长期记忆</h2>
      <p className="lead">
        工作区开关 + 个人开关、条目确认/拒绝、主题提升、文档亲和、整理与导出。完整设置页见
        weknora-web。
      </p>
      <div className="seg" style={{ marginBottom: 12 }}>
        {[
          ["settings", "开关 / 配置"],
          ["items", "记忆条目"],
          ["topics", "主题跟踪"],
          ["docs", "常用文档"],
          ["ops", "召回 / 整理"],
        ].map(([id, label]) => (
          <button key={id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "settings" && (
        <div>
          <div className="actions">
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  await api.updateMemoryWorkspace({
                    enabled: true,
                    write_mode: "auto",
                    extract_delay_seconds: 90,
                    extract_min_interval_seconds: 300,
                    max_items: 200,
                    interest_threshold: 3,
                    vector_recall: true,
                    retrieval_conditioning: true,
                  });
                  await api.updateMemoryEnabled(true);
                  await refreshSettings();
                  setMsg("已开启工作区与个人记忆（自动抽取）");
                })
              }
            >
              一键开启（自动抽取）
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  await api.updateMemoryWorkspace({ enabled: true, write_mode: "explicit_only" });
                  await refreshSettings();
                  setMsg("已设为仅显式记忆");
                })
              }
            >
              仅显式记忆
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  await api.updateMemoryEnabled(!(settings?.user_enabled ?? true));
                  await refreshSettings();
                })
              }
            >
              切换个人开关
            </button>
            <button className="ghost" onClick={() => wrap(refreshSettings)}>
              刷新
            </button>
          </div>
          <pre className="preview">
            {JSON.stringify({ settings, workspace: wsConfig }, null, 2)}
          </pre>
        </div>
      )}

      {tab === "items" && (
        <div>
          <div className="actions">
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              {["active", "pending", "superseded", "archived", ""].map((s) => (
                <option key={s || "all"} value={s}>
                  {s || "全部"}
                </option>
              ))}
            </select>
            <select value={draftKind} onChange={(e) => setDraftKind(e.target.value)}>
              {["profile", "preference", "fact", "task", "interest"].map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
            <input
              style={{ minWidth: 240 }}
              value={draftContent}
              onChange={(e) => setDraftContent(e.target.value)}
              placeholder="记忆内容"
            />
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  if (!draftContent.trim()) return;
                  await api.createMemoryItem({
                    kind: draftKind,
                    content: draftContent.trim(),
                    importance: 3,
                  });
                  setDraftContent("");
                  await refreshItems();
                  setMsg("已新增记忆");
                })
              }
            >
              新增
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  const r = await api.exportMemoryItems();
                  setMsg(`导出 ${r.total} 条${r.truncated ? "（截断）" : ""}`);
                })
              }
            >
              导出
            </button>
            <button
              className="danger"
              onClick={() =>
                wrap(async () => {
                  const r = await api.clearMemoryItems();
                  setMsg(`已清空 ${r.removed} 条`);
                  await refreshItems();
                })
              }
            >
              清空
            </button>
          </div>
          <p className="lead">共 {total} 条</p>
          <ul className="plain-list">
            {items.map((m) => (
              <li key={m.id}>
                <strong>{m.kind}</strong> · {m.status} · {m.origin} · {m.content}
                {m.status === "pending" && (
                  <>
                    {" "}
                    <button
                      className="ghost"
                      onClick={() =>
                        wrap(async () => {
                          await api.confirmMemoryItem(m.id);
                          await refreshItems();
                        })
                      }
                    >
                      确认
                    </button>
                    <button
                      className="danger"
                      onClick={() =>
                        wrap(async () => {
                          await api.rejectMemoryItem(m.id);
                          await refreshItems();
                        })
                      }
                    >
                      拒绝
                    </button>
                  </>
                )}
                {m.status !== "pending" && (
                  <button
                    className="danger"
                    onClick={() =>
                      wrap(async () => {
                        await api.deleteMemoryItem(m.id);
                        await refreshItems();
                      })
                    }
                  >
                    删除
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "topics" && (
        <div>
          <div className="actions">
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  await api.observeMemoryTopics(["连接池调优", "连接池调优", "连接池调优"]);
                  await refreshTopics();
                  setMsg("已观察主题 3 次（达阈值会提升为 interest）");
                })
              }
            >
              模拟观察主题×3
            </button>
            <button className="ghost" onClick={() => wrap(refreshTopics)}>
              刷新
            </button>
          </div>
          <ul className="plain-list">
            {topics.map((t) => (
              <li key={t.id}>
                {t.topic} · {t.hits}/{t.threshold}
                <button
                  className="ghost"
                  onClick={() =>
                    wrap(async () => {
                      await api.promoteMemoryTopic(t.id);
                      await refreshTopics();
                      await refreshItems();
                    })
                  }
                >
                  立即提升
                </button>
                <button
                  className="danger"
                  onClick={() =>
                    wrap(async () => {
                      await api.deleteMemoryTopic(t.id);
                      await refreshTopics();
                    })
                  }
                >
                  停止跟踪
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "docs" && (
        <div>
          <div className="actions">
            <button className="ghost" onClick={() => wrap(refreshDocs)}>
              刷新
            </button>
          </div>
          <ul className="plain-list">
            {docs.map((d) => (
              <li key={d.id}>
                {d.title || d.knowledge_id} · hits={d.hits}
                <button
                  className="danger"
                  onClick={() =>
                    wrap(async () => {
                      await api.deleteMemoryDocument(d.id);
                      await refreshDocs();
                    })
                  }
                >
                  删除
                </button>
              </li>
            ))}
          </ul>
          {!docs.length && <p className="lead">暂无达到习惯门槛的文档（至少引用 2 次）</p>}
        </div>
      )}

      {tab === "ops" && (
        <div>
          <div className="actions">
            <input
              value={recallQuery}
              onChange={(e) => setRecallQuery(e.target.value)}
              placeholder="召回查询"
            />
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  setRecallResult(await api.recallMemory({ query: recallQuery }));
                })
              }
            >
              召回
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  setRecallResult(await api.searchMemory({ query: recallQuery, limit: 10 }));
                })
              }
            >
              搜索工具
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  setConsolidateResult((await api.consolidateMemory()).data);
                  setMsg("整理完成");
                })
              }
            >
              立刻整理
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  await api.extractMemory({
                    query: "我喜欢用 PostgreSQL，生产库已经迁过去了",
                    session_id: "demo",
                  });
                  setMsg("已跑抽取");
                  setTab("items");
                })
              }
            >
              试跑抽取
            </button>
          </div>
          <pre className="preview">
            {JSON.stringify({ recall: recallResult, consolidate: consolidateResult }, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
