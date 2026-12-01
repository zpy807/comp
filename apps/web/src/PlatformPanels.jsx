import React, { useEffect, useState } from "react";

export function OrgPanel({ api, wrap, setMsg }) {
  const [scenes, setScenes] = useState([]);
  const [code, setCode] = useState("army-military-region");
  const [depts, setDepts] = useState([]);
  const [orgPath, setOrgPath] = useState("docs/samples/army-military-region/org/organization-directory.csv");
  const [uniPath, setUniPath] = useState("docs/samples/university/org/organization-directory.csv");

  useEffect(() => {
    wrap(async () => {
      setScenes(await api.listScenes());
      try {
        setDepts(await api.departments(code));
      } catch {
        setDepts([]);
      }
    });
  }, [code]);

  return (
    <div className="card">
      <h2>组织名录</h2>
      <p className="lead">多组织场景切换：名录跟着场景走，不能串场景。</p>
      <div className="actions">
        <select value={code} onChange={(e) => setCode(e.target.value)}>
          <option value="army-military-region">陆军军区样例</option>
          <option value="university-demo">大学样例</option>
          {scenes.map((s) => (
            <option key={s.code} value={s.code}>
              {s.name}
            </option>
          ))}
        </select>
        <button
          className="primary"
          onClick={() =>
            wrap(async () => {
              const isUni = code === "university-demo";
              await api.createScene({
                code,
                name: isUni ? "示例·某大学" : "示例·某陆军军区",
                framework_mounted: false,
              });
              await api.importOrg(code, isUni ? uniPath : orgPath);
              setDepts(await api.departments(code));
              setScenes(await api.listScenes());
              setMsg("名录已导入");
            })
          }
        >
          创建/导入名录
        </button>
      </div>
      <input style={{ width: "100%", marginTop: 8 }} value={code === "university-demo" ? uniPath : orgPath} onChange={(e) => (code === "university-demo" ? setUniPath(e.target.value) : setOrgPath(e.target.value))} />
      <table style={{ marginTop: 12 }}>
        <thead>
          <tr>
            <th>编码</th>
            <th>名称</th>
            <th>类型</th>
          </tr>
        </thead>
        <tbody>
          {depts.map((d) => (
            <tr key={d.code + d.name}>
              <td>{d.code}</td>
              <td>{d.name}</td>
              <td>{d.type}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ReportCenterPanel({ api, wrap, setMsg }) {
  const [scenes, setScenes] = useState([]);
  const [sceneCode, setSceneCode] = useState("army-military-region");
  const [batches, setBatches] = useState([]);
  const [batchId, setBatchId] = useState(null);
  const [report, setReport] = useState("");

  useEffect(() => {
    wrap(async () => {
      setScenes(await api.listScenes());
      const list = await api.listBatches(sceneCode).catch(() => []);
      setBatches(list);
      setBatchId(list[0]?.id || null);
    });
  }, [sceneCode]);

  return (
    <div className="card">
      <h2>报告中心</h2>
      <p className="lead">仅内部审核使用；可预览 Markdown 并导出 Word（页眉带内部使用声明）。</p>
      <div className="actions">
        <select value={sceneCode} onChange={(e) => setSceneCode(e.target.value)}>
          {scenes.map((s) => (
            <option key={s.code} value={s.code}>
              {s.name}
            </option>
          ))}
        </select>
        <select value={batchId || ""} onChange={(e) => setBatchId(Number(e.target.value))}>
          {batches.map((b) => (
            <option key={b.id} value={b.id}>
              #{b.id} {b.name} · {b.status}
            </option>
          ))}
        </select>
        <button
          className="ghost"
          disabled={!batchId}
          onClick={() =>
            wrap(async () => {
              setReport((await api.reportMd(batchId)).markdown || "");
            })
          }
        >
          预览
        </button>
        <button
          className="primary"
          disabled={!batchId}
          onClick={() =>
            wrap(async () => {
              await api.downloadReportDocx(batchId);
              setMsg("已导出 Word");
            })
          }
        >
          导出 Word
        </button>
      </div>
      {report && (
        <pre style={{ whiteSpace: "pre-wrap", marginTop: 12, maxHeight: 480, overflow: "auto", background: "#fff", padding: 12, borderRadius: 8, border: "1px solid var(--line)" }}>
          {report}
        </pre>
      )}
    </div>
  );
}

export function EvalPanel({ api, wrap, setMsg }) {
  const [result, setResult] = useState(null);
  return (
    <div className="card">
      <h2>金标评测</h2>
      <p className="lead">用陆军样例重跑互核，对照 expected-findings；含无框架用例。</p>
      <div className="actions">
        <button
          className="primary"
          onClick={() =>
            wrap(async () => {
              const r = await api.evalArmyGold(false);
              setResult(r);
              setMsg(r.pass ? "无框架金标通过" : "无框架金标未通过");
            })
          }
        >
          跑无框架金标
        </button>
        <button
          className="warn"
          onClick={() =>
            wrap(async () => {
              const r = await api.evalArmyGold(true);
              setResult(r);
              setMsg(r.pass ? "有框架评测完成" : "有框架评测未达标");
            })
          }
        >
          跑有框架增强
        </button>
      </div>
      {result && (
        <pre style={{ marginTop: 12, whiteSpace: "pre-wrap" }}>{JSON.stringify(result, null, 2)}</pre>
      )}
    </div>
  );
}

export function RulesPanel({ api, wrap, setMsg }) {
  const [packs, setPacks] = useState([]);
  const [active, setActive] = useState(null);
  const [snaps, setSnaps] = useState([]);
  const scene = "army-military-region";

  async function refresh() {
    setPacks(await api.rulePacks());
    setActive(await api.ruleActive());
    setSnaps(await api.frameworkSnapshots(scene));
  }

  useEffect(() => {
    wrap(refresh);
  }, []);

  return (
    <div className="workbench two">
      <div className="card">
        <h2>规则包治理</h2>
        <p className="lead">版本切换会归档当前包；流水线读生效包。</p>
        <button className="ghost" onClick={() => wrap(refresh)}>
          刷新
        </button>
        <table>
          <thead>
            <tr>
              <th>文件</th>
              <th>版本</th>
              <th>生效</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {packs.map((p) => (
              <tr key={p.file}>
                <td>{p.file}</td>
                <td>{p.version}</td>
                <td>{String(!!p.active)}</td>
                <td>
                  {!p.active && (
                    <button
                      className="primary"
                      onClick={() =>
                        wrap(async () => {
                          await api.activateRule(p.file.replace(/^archive\//, ""));
                          setMsg("已切换规则包");
                          await refresh();
                        })
                      }
                    >
                      启用
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {active && (
          <pre style={{ marginTop: 10, maxHeight: 200, overflow: "auto", fontSize: "0.75rem" }}>
            {active.raw?.slice(0, 1200)}
          </pre>
        )}
      </div>
      <div className="card">
        <h2>对照框架版本回滚</h2>
        <p className="lead">采纳知识库反哺前会自动快照；可回滚。</p>
        {snaps.map((s) => (
          <div key={s.file} className="doc-item">
            <strong>
              {s.file} · {s.version}
            </strong>
            <div className="cite">{s.note}</div>
            <button
              className="warn"
              onClick={() =>
                wrap(async () => {
                  await api.frameworkRollback(s.file);
                  setMsg("框架已回滚");
                  await refresh();
                })
              }
            >
              回滚到此版本
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

export function AuditLogPanel({ api, wrap }) {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    wrap(async () => setRows(await api.audit(80)));
  }, []);
  return (
    <div className="card">
      <h2>权限与审计</h2>
      <p className="lead">谁、何时、哪版规则/框架、人机结论均可回查。</p>
      <button className="ghost" onClick={() => wrap(async () => setRows(await api.audit(80)))}>
        刷新
      </button>
      <table style={{ marginTop: 10 }}>
        <thead>
          <tr>
            <th>时间</th>
            <th>人</th>
            <th>动作</th>
            <th>批次</th>
            <th>详情</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id}>
              <td style={{ fontSize: "0.75rem" }}>{e.created_at}</td>
              <td>{e.actor}</td>
              <td>{e.action}</td>
              <td>{e.batch_id ?? e.detail?.batch_id ?? "-"}</td>
              <td style={{ fontSize: "0.75rem" }}>{JSON.stringify(e.detail || {}).slice(0, 120)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PluginsPanel({ api, wrap }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    wrap(async () => setData(await api.plugins()));
  }, []);
  if (!data) return null;
  return (
    <div className="card">
      <h2>扩展插件位</h2>
      <p className="lead">职责清单已启用；编制表仅预留材料类型，不做审核规则。</p>
      <h3>业务应用</h3>
      <ul>
        {data.apps.map((a) => (
          <li key={a.code}>
            {a.label} · {a.enabled ? "启用" : "未启用"} — {a.description}
          </li>
        ))}
      </ul>
      <h3>材料类型</h3>
      <ul>
        {data.material_types.map((m) => (
          <li key={m.code}>
            {m.label} · 审核支持={String(m.audit_supported)} — {m.description}
          </li>
        ))}
      </ul>
      <h3>OCR / 版面（可装）</h3>
      <ul>
        {data.ocr_adapters.map((o) => (
          <li key={o.code}>
            {o.label} · installed={String(o.installed)} · available={String(o.available)}
            <div className="cite">{o.desc}</div>
            {o.how_to_enable && <div className="cite">{o.how_to_enable}</div>}
          </li>
        ))}
      </ul>
    </div>
  );
}
