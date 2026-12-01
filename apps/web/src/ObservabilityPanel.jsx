import React, { useEffect, useState } from "react";

/**
 * 可观测性与审计面板：对齐 WeKnora 设置页「运行时队列 / 审计日志 / 健康检查」。
 * Vue 侧完整 UI 在 apps/weknora-web；本面板供职责审核平台 React 壳联调。
 */
export default function ObservabilityPanel({ api, wrap, setMsg }) {
  const [tab, setTab] = useState("health"); // health | queues | audit | system-audit
  const [health, setHealth] = useState(null);
  const [queues, setQueues] = useState(null);
  const [queueName, setQueueName] = useState("default");
  const [taskState, setTaskState] = useState("pending");
  const [tasks, setTasks] = useState([]);
  const [audit, setAudit] = useState([]);
  const [systemAudit, setSystemAudit] = useState([]);
  const [tenantId, setTenantId] = useState(1);
  const [lastRequestId, setLastRequestId] = useState("");

  async function loadHealth() {
    const r = await api.health();
    setHealth(r.body);
    setLastRequestId(r.requestId || "");
  }

  async function loadQueues() {
    const r = await api.runtimeQueues();
    setQueues(r);
    const first = (r.queues || [])[0]?.name;
    if (first) setQueueName(first);
  }

  async function loadTasks(q = queueName, st = taskState) {
    const r = await api.runtimeTasks(q, st);
    setTasks(r.tasks || []);
  }

  async function loadAudit() {
    const r = await api.tenantAuditLog(tenantId, { limit: 50 });
    setAudit(r.data || []);
  }

  async function loadSystemAudit() {
    const r = await api.systemAuditLog({ limit: 50 });
    setSystemAudit(r.data || []);
  }

  useEffect(() => {
    wrap(async () => {
      if (tab === "health") await loadHealth();
      if (tab === "queues") {
        await loadQueues();
        await loadTasks();
      }
      if (tab === "audit") await loadAudit();
      if (tab === "system-audit") await loadSystemAudit();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  return (
    <div className="card">
      <h2>可观测性与审计</h2>
      <p className="lead">
        对齐官方文档：健康检查、X-Request-ID、空间/平台审计、运行时队列。完整 Vue 设置页见 weknora-web。
      </p>
      <div className="seg" style={{ marginBottom: 12 }}>
        {[
          ["health", "健康 / Request-ID"],
          ["queues", "运行时队列"],
          ["audit", "空间审计"],
          ["system-audit", "平台审计"],
        ].map(([id, label]) => (
          <button key={id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "health" && (
        <div>
          <div className="actions">
            <button className="primary" onClick={() => wrap(loadHealth)}>
              探测 /health
            </button>
          </div>
          <pre className="preview">{health ? JSON.stringify(health, null, 2) : "尚未探测"}</pre>
          <p className="muted">最近响应头 X-Request-ID：{lastRequestId || "—"}</p>
        </div>
      )}

      {tab === "queues" && (
        <div>
          <div className="actions">
            <button className="ghost" onClick={() => wrap(loadQueues)}>
              刷新队列
            </button>
            <select value={queueName} onChange={(e) => setQueueName(e.target.value)}>
              {(queues?.queues || [{ name: "default" }]).map((q) => (
                <option key={q.name} value={q.name}>
                  {q.name} ({q.pool}) p={q.pending} a={q.active} r={q.retry} x={q.archived}
                </option>
              ))}
            </select>
            <select value={taskState} onChange={(e) => setTaskState(e.target.value)}>
              {["pending", "active", "scheduled", "retry", "archived", "completed"].map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  await loadTasks(queueName, taskState);
                  setMsg(`已加载 ${queueName}/${taskState}`);
                })
              }
            >
              查任务
            </button>
            <button
              className="danger"
              onClick={() =>
                wrap(async () => {
                  const r = await api.purgeArchivedTasks(queueName);
                  setMsg(`已清理 archived ${r.deleted ?? 0} 条`);
                  await loadQueues();
                  await loadTasks(queueName, "archived");
                })
              }
            >
              清空 archived
            </button>
          </div>
          <p className="muted">
            available={String(queues?.available)} · pools={(queues?.pools || []).length} · upstream=
            {queues?.upstream_concurrency ?? "-"}
          </p>
          <div className="chunk-list">
            {tasks.map((t) => (
              <div key={t.id} className="chunk-item">
                <div>
                  <strong>{t.type || t.id}</strong> · {t.state} · retry {t.retried}/{t.max_retry}
                </div>
                <div className="muted">{t.last_error || ""}</div>
                <div className="row-actions">
                  {(t.allowed_actions || []).map((act) => (
                    <button
                      key={act}
                      className="ghost"
                      onClick={() =>
                        wrap(async () => {
                          await api.mutateRuntimeTask(queueName, t.id, act);
                          setMsg(`已执行 ${act}`);
                          await loadTasks(queueName, taskState);
                          await loadQueues();
                        })
                      }
                    >
                      {act}
                    </button>
                  ))}
                </div>
              </div>
            ))}
            {!tasks.length && <p className="muted">当前状态无任务</p>}
          </div>
        </div>
      )}

      {tab === "audit" && (
        <div>
          <div className="actions">
            <input
              type="number"
              style={{ width: 80 }}
              value={tenantId}
              onChange={(e) => setTenantId(Number(e.target.value) || 1)}
            />
            <button className="primary" onClick={() => wrap(loadAudit)}>
              刷新空间审计
            </button>
          </div>
          <ul className="plain-list">
            {audit.map((row) => (
              <li key={row.id}>
                #{row.id} · {row.action} · {row.outcome} · {row.actor_user_id || row.actor || "system"} ·{" "}
                {(row.created_at || "").slice(0, 19)}
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "system-audit" && (
        <div>
          <div className="actions">
            <button className="primary" onClick={() => wrap(loadSystemAudit)}>
              刷新平台审计
            </button>
          </div>
          <ul className="plain-list">
            {systemAudit.map((row) => (
              <li key={row.id}>
                #{row.id} · {row.action} · {row.outcome} · {row.actor_user_id || "system"} ·{" "}
                {(row.created_at || "").slice(0, 19)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
