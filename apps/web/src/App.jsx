import React, { useMemo, useState } from "react";
import { makeApi } from "./api.js";
import DutyAuditPanel from "./DutyAuditPanel.jsx";
import { AuditLogPanel, EvalPanel, RulesPanel } from "./PlatformPanels.jsx";

const DUTY_CHILDREN = [
  { id: "scenes", label: "组织名录" },
  { id: "batches", label: "材料与联审" },
  { id: "workbench", label: "审核工作台" },
  { id: "reports", label: "报告中心" },
  { id: "assign", label: "难落责查询" },
  { id: "improve", label: "规则与经验" },
  { id: "rules", label: "规则治理" },
  { id: "eval", label: "金标评测" },
];

const DUTY_CHILD_IDS = new Set(DUTY_CHILDREN.map((c) => c.id));
const DUTY_PAGES = new Set(["scenes", "batches", "workbench", "reports", "assign", "improve"]);

const NAV = [
  {
    id: "dutyAudit",
    label: "职责审核",
    children: DUTY_CHILDREN,
  },
  { id: "audit", label: "审核审计" },
];

export default function App() {
  const [active, setActive] = useState("workbench");
  const [dutyOpen, setDutyOpen] = useState(true);
  const [authHeader, setAuthHeader] = useState("Bearer admin");
  const api = useMemo(() => makeApi(authHeader), [authHeader]);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  async function wrap(fn) {
    setError("");
    setMsg("");
    try {
      await fn();
    } catch (e) {
      setError(String(e.message || e));
    }
  }

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">职责审核</div>
        <div className="brand-sub">组织树 · 材料联审 · 工作台 · 报告</div>
        <nav className="nav">
          {NAV.map((m) =>
            m.children ? (
              <div key={m.id} className="nav-group">
                <button
                  type="button"
                  className={
                    DUTY_CHILD_IDS.has(active) || active === m.id
                      ? "active nav-group__parent"
                      : "nav-group__parent"
                  }
                  onClick={() => {
                    setDutyOpen((v) => !v);
                    if (!DUTY_CHILD_IDS.has(active)) {
                      setActive("workbench");
                      setDutyOpen(true);
                    }
                  }}
                >
                  {m.label}
                  <span className="nav-group__caret">
                    {dutyOpen || DUTY_CHILD_IDS.has(active) ? "▾" : "▸"}
                  </span>
                </button>
                {(dutyOpen || DUTY_CHILD_IDS.has(active)) &&
                  m.children.map((child) => (
                    <button
                      key={child.id}
                      type="button"
                      className={active === child.id ? "active nav-group__child" : "nav-group__child"}
                      onClick={() => {
                        setDutyOpen(true);
                        setActive(child.id);
                      }}
                    >
                      {child.label}
                    </button>
                  ))}
              </div>
            ) : (
              <button
                key={m.id}
                type="button"
                className={active === m.id ? "active" : ""}
                onClick={() => setActive(m.id)}
              >
                {m.label}
              </button>
            )
          )}
        </nav>
      </aside>
      <main className="main">
        <div className="topbar">
          <div className="chip">职责审核专用前台</div>
          <label className="chip">
            身份
            <select value={authHeader} onChange={(e) => setAuthHeader(e.target.value)}>
              <option value="Bearer admin">admin</option>
              <option value="Bearer approver">approver</option>
              <option value="Bearer reviewer">reviewer</option>
            </select>
          </label>
        </div>
        {error && <p className="error">{error}</p>}
        {msg && <p className="okmsg">{msg}</p>}

        {DUTY_PAGES.has(active) && (
          <DutyAuditPanel api={api} wrap={wrap} setMsg={setMsg} page={active} />
        )}
        {active === "rules" && <RulesPanel api={api} wrap={wrap} setMsg={setMsg} />}
        {active === "eval" && <EvalPanel api={api} wrap={wrap} setMsg={setMsg} />}
        {active === "audit" && <AuditLogPanel api={api} wrap={wrap} />}
      </main>
    </div>
  );
}
