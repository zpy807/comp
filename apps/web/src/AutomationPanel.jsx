import React, { useEffect, useState } from "react";

/**
 * 自动化联调面板（对齐官方文档 27-automations + weknora-web Automation* 页）。
 */
export default function AutomationPanel({ api, wrap, setMsg }) {
  const [tab, setTab] = useState("list");
  const [items, setItems] = useState([]);
  const [selected, setSelected] = useState(null);
  const [runs, setRuns] = useState([]);
  const [notifications, setNotifications] = useState(null);
  const [preview, setPreview] = useState(null);
  const [form, setForm] = useState({
    name: "每日摘要",
    instruction: "汇总我有权访问的知识库新增内容，只读不修改。",
    expr: "0 9 * * *",
    timezone: "Asia/Shanghai",
    session_mode: "per_run",
    access_level: "read_only",
    notify_on_success: true,
  });

  async function refreshList() {
    const r = await api.listAutomations();
    setItems(r.data || []);
  }

  async function refreshRuns(id) {
    if (!id) return;
    const r = await api.listAutomationRuns(id);
    setRuns(r.data || []);
  }

  useEffect(() => {
    wrap(async () => {
      if (tab === "list" || tab === "editor") await refreshList();
      if (tab === "notifications") setNotifications(await api.listNotifications());
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  return (
    <div className="card">
      <h2>自动化</h2>
      <p className="lead">
        按计划让助手执行任务：Cron/一次性、暂停恢复、立即运行、运行记录、待审批与站内通知。完整 UI 见
        weknora-web。
      </p>
      <div className="seg" style={{ marginBottom: 12 }}>
        {[
          ["list", "任务列表"],
          ["editor", "新建 / 校验"],
          ["detail", "运行记录"],
          ["notifications", "通知中心"],
        ].map(([id, label]) => (
          <button key={id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "list" && (
        <div>
          <div className="actions">
            <button className="ghost" onClick={() => wrap(refreshList)}>
              刷新
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  const r = await api.automationSchedulerTick();
                  setMsg(`调度一拍：claimed=${r.data?.claimed} executed=${r.data?.executed}`);
                  await refreshList();
                })
              }
            >
              手动调度一拍
            </button>
          </div>
          <ul className="plain-list">
            {items.map((a) => (
              <li key={a.id}>
                <strong>{a.name}</strong> · {a.enabled ? "开启" : "暂停"} · {a.trigger?.expr || a.trigger?.at} ·
                next={a.next_run_at || "—"} · last={a.last_run_status || "—"}
                <button
                  className="ghost"
                  onClick={() => {
                    setSelected(a);
                    setTab("detail");
                    wrap(() => refreshRuns(a.id));
                  }}
                >
                  详情
                </button>
                <button
                  className="primary"
                  onClick={() =>
                    wrap(async () => {
                      await api.runAutomationNow(a.id);
                      setMsg("已触发运行");
                      setSelected(a);
                      setTab("detail");
                      await refreshRuns(a.id);
                    })
                  }
                >
                  立即运行
                </button>
                {a.enabled ? (
                  <button
                    className="ghost"
                    onClick={() =>
                      wrap(async () => {
                        await api.pauseAutomation(a.id);
                        await refreshList();
                      })
                    }
                  >
                    暂停
                  </button>
                ) : (
                  <button
                    className="ghost"
                    onClick={() =>
                      wrap(async () => {
                        await api.resumeAutomation(a.id);
                        await refreshList();
                      })
                    }
                  >
                    恢复
                  </button>
                )}
                <button
                  className="danger"
                  onClick={() =>
                    wrap(async () => {
                      await api.deleteAutomation(a.id);
                      await refreshList();
                    })
                  }
                >
                  删除
                </button>
              </li>
            ))}
          </ul>
          {!items.length && <p className="lead">暂无任务，去「新建 / 校验」创建一条。</p>}
        </div>
      )}

      {tab === "editor" && (
        <div>
          <div className="actions" style={{ flexWrap: "wrap", gap: 8 }}>
            <input
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="名称"
            />
            <input
              style={{ minWidth: 280 }}
              value={form.instruction}
              onChange={(e) => setForm({ ...form, instruction: e.target.value })}
              placeholder="任务说明"
            />
            <input
              value={form.expr}
              onChange={(e) => setForm({ ...form, expr: e.target.value })}
              placeholder="Cron"
            />
            <input
              value={form.timezone}
              onChange={(e) => setForm({ ...form, timezone: e.target.value })}
              placeholder="时区"
            />
            <select
              value={form.session_mode}
              onChange={(e) => setForm({ ...form, session_mode: e.target.value })}
            >
              <option value="per_run">每次新会话</option>
              <option value="persistent">同一会话</option>
            </select>
            <select
              value={form.access_level}
              onChange={(e) => setForm({ ...form, access_level: e.target.value })}
            >
              <option value="read_only">只读</option>
              <option value="confirm">需确认</option>
              <option value="auto_write">自动写入</option>
            </select>
          </div>
          <div className="actions">
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  const r = await api.validateAutomationTrigger({
                    type: "cron",
                    expr: form.expr,
                    timezone: form.timezone,
                  });
                  setPreview(r.data);
                  setMsg(`下次运行预览 ${((r.data && r.data.next_runs) || []).length} 次`);
                })
              }
            >
              校验并预览
            </button>
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  const r = await api.createAutomation({
                    name: form.name,
                    instruction: form.instruction,
                    trigger: { type: "cron", expr: form.expr, timezone: form.timezone },
                    session_mode: form.session_mode,
                    access_level: form.access_level,
                    notify_on_success: form.notify_on_success,
                    misfire_policy: "skip",
                    overlap_policy: "skip",
                  });
                  setMsg(`已创建 ${r.data.id}`);
                  setSelected(r.data);
                  setTab("list");
                  await refreshList();
                })
              }
            >
              创建
            </button>
          </div>
          <pre className="preview">{preview ? JSON.stringify(preview, null, 2) : "—"}</pre>
        </div>
      )}

      {tab === "detail" && (
        <div>
          {!selected ? (
            <p className="lead">先从列表选一个任务</p>
          ) : (
            <>
              <p className="lead">
                {selected.name} · {selected.id}
              </p>
              <div className="actions">
                <button className="ghost" onClick={() => wrap(() => refreshRuns(selected.id))}>
                  刷新运行记录
                </button>
                <button
                  className="primary"
                  onClick={() =>
                    wrap(async () => {
                      await api.runAutomationNow(selected.id);
                      await refreshRuns(selected.id);
                    })
                  }
                >
                  立即运行
                </button>
              </div>
              <ul className="plain-list">
                {runs.map((r) => (
                  <li key={r.id}>
                    {r.status} · {r.trigger_kind} · {r.scheduled_at}
                    {r.error ? ` · err=${r.error}` : ""}
                    {r.status === "queued" || r.status === "running" || r.status === "awaiting_approval" ? (
                      <button
                        className="danger"
                        onClick={() =>
                          wrap(async () => {
                            await api.cancelAutomationRun(r.id);
                            await refreshRuns(selected.id);
                          })
                        }
                      >
                        取消
                      </button>
                    ) : null}
                    {r.pending_prompt_id ? (
                      <>
                        <button
                          className="primary"
                          onClick={() =>
                            wrap(async () => {
                              await api.answerAutomationPrompt(r.pending_prompt_id, true);
                              await refreshRuns(selected.id);
                            })
                          }
                        >
                          批准
                        </button>
                        <button
                          className="danger"
                          onClick={() =>
                            wrap(async () => {
                              await api.answerAutomationPrompt(r.pending_prompt_id, false);
                              await refreshRuns(selected.id);
                            })
                          }
                        >
                          拒绝
                        </button>
                      </>
                    ) : null}
                  </li>
                ))}
              </ul>
              <pre className="preview">{JSON.stringify(selected, null, 2)}</pre>
            </>
          )}
        </div>
      )}

      {tab === "notifications" && (
        <div>
          <div className="actions">
            <button
              className="ghost"
              onClick={() => wrap(async () => setNotifications(await api.listNotifications()))}
            >
              刷新
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  await api.markNotificationsRead();
                  setNotifications(await api.listNotifications());
                })
              }
            >
              全部已读
            </button>
            <button
              className="danger"
              onClick={() =>
                wrap(async () => {
                  await api.clearReadNotifications();
                  setNotifications(await api.listNotifications());
                })
              }
            >
              清空已读
            </button>
          </div>
          <pre className="preview">
            {notifications ? JSON.stringify(notifications.data || notifications, null, 2) : "—"}
          </pre>
        </div>
      )}
    </div>
  );
}
