import React, { useEffect, useState } from "react";
import {
  DutyEmpty,
  DutyHero,
  DutyListCard,
  DutyPage,
  DutyPanel,
  DutyPill,
  DutyStatus,
  DutyToolbar,
} from "./dutyUi.jsx";

export function EvalPanel({ api, wrap, setMsg }) {
  const [result, setResult] = useState(null);
  return (
    <DutyPage>
      <DutyHero
        title="金标评测"
        desc="用陆军样例重跑互核，对照 expected-findings；可分别看无框架与有框架增强。"
        stats={[
          { value: result ? (result.pass ? "通过" : "未过") : "—", label: "最近结果" },
          { value: result?.matched ?? "—", label: "命中" },
          { value: result?.total ?? "—", label: "用例" },
        ]}
      />
      <DutyToolbar>
        <button
          type="button"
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
          type="button"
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
      </DutyToolbar>
      <DutyPanel>
        {!result ? (
          <DutyEmpty title="还没有评测结果">
            <p>点上方按钮跑一轮金标，结果会显示在这里。</p>
          </DutyEmpty>
        ) : (
          <div className="du-assign">
            <div className={`du-banner ${result.pass ? "du-banner--ok" : "du-banner--warn"}`}>
              <strong>{result.pass ? "通过" : "未通过"}</strong>
              <span>对照样例期望结论查看下方明细。</span>
            </div>
            <pre className="du-mini-pre du-mini-pre--lg">{JSON.stringify(result, null, 2)}</pre>
          </div>
        )}
      </DutyPanel>
    </DutyPage>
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
    <DutyPage>
      <DutyHero
        title="规则治理"
        desc="切换规则包会归档当前包；流水线只读生效包。对照框架可回滚到历史快照。"
        stats={[
          { value: packs.length, label: "规则包" },
          { value: snaps.length, label: "快照" },
          { value: active?.version || "—", label: "生效版本" },
        ]}
      />
      <DutyToolbar>
        <button type="button" className="ghost" onClick={() => wrap(refresh)}>
          刷新
        </button>
      </DutyToolbar>
      <div className="du-body has-side">
        <DutyPanel className="du-stage">
          <div className="od-kicker">规则包</div>
          <h3 style={{ marginTop: 0 }}>版本切换</h3>
          {!packs.length ? (
            <DutyEmpty title="暂无规则包">
              <p>规则包就绪后会出现在这里。</p>
            </DutyEmpty>
          ) : (
            <div className="du-card-grid">
              {packs.map((p) => (
                <DutyListCard
                  key={p.file}
                  title={p.file}
                  meta={`版本 ${p.version}`}
                  badges={p.active ? <DutyPill tone="ok">生效中</DutyPill> : <DutyPill tone="muted">未启用</DutyPill>}
                  actions={
                    !p.active ? (
                      <button
                        type="button"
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
                    ) : null
                  }
                />
              ))}
            </div>
          )}
          {active?.raw && (
            <pre className="du-mini-pre du-mini-pre--lg" style={{ marginTop: 14 }}>
              {active.raw.slice(0, 1600)}
            </pre>
          )}
        </DutyPanel>
        <aside className="card du-side">
          <div className="od-kicker">对照框架</div>
          <h3>版本回滚</h3>
          <p className="lead">采纳知识库反哺前会自动快照；可回滚。</p>
          {!snaps.length && <p className="lead">暂无快照。</p>}
          <div className="du-mini-list">
            {snaps.map((s) => (
              <div key={s.file} className="du-mini-item" style={{ cursor: "default" }}>
                <strong>
                  {s.file} · {s.version}
                </strong>
                <span>{s.note}</span>
                <button
                  type="button"
                  className="warn"
                  style={{ marginTop: 8 }}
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
        </aside>
      </div>
    </DutyPage>
  );
}

export function AuditLogPanel({ api, wrap }) {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    wrap(async () => setRows(await api.audit(80)));
  }, []);
  return (
    <DutyPage>
      <DutyHero
        title="权限审计"
        desc="谁、何时、哪版规则/框架、人机结论均可回查。"
        stats={[{ value: rows.length, label: "最近记录" }]}
      />
      <DutyToolbar>
        <button type="button" className="ghost" onClick={() => wrap(async () => setRows(await api.audit(80)))}>
          刷新
        </button>
      </DutyToolbar>
      <DutyPanel>
        {!rows.length ? (
          <DutyEmpty title="暂无审计记录">
            <p>操作发生后会出现在这里。</p>
          </DutyEmpty>
        ) : (
          <div className="du-card-grid du-card-grid--wide">
            {rows.map((e) => (
              <DutyListCard
                key={e.id}
                title={`${e.actor} · ${e.action}`}
                meta={String(e.created_at || "")}
                badges={<DutyStatus value={e.action} />}
              >
                <pre className="du-mini-pre">{JSON.stringify(e.detail || {}).slice(0, 180)}</pre>
              </DutyListCard>
            ))}
          </div>
        )}
      </DutyPanel>
    </DutyPage>
  );
}

export function PluginsPanel({ api, wrap }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    wrap(async () => setData(await api.plugins()));
  }, []);
  if (!data) return null;
  return (
    <DutyPage>
      <DutyHero
        title="扩展位"
        desc="职责清单已启用；编制表仅预留材料类型，不做审核规则。"
        stats={[
          { value: data.apps?.length || 0, label: "应用" },
          { value: data.material_types?.length || 0, label: "材料类型" },
        ]}
      />
      <div className="du-body has-side">
        <DutyPanel>
          <h3 style={{ marginTop: 0 }}>业务应用</h3>
          <div className="du-card-grid">
            {(data.apps || []).map((a) => (
              <DutyListCard
                key={a.code}
                title={a.label}
                meta={a.description}
                badges={
                  a.enabled ? <DutyPill tone="ok">启用</DutyPill> : <DutyPill tone="muted">未启用</DutyPill>
                }
              />
            ))}
          </div>
          <h3>材料类型</h3>
          <div className="du-card-grid">
            {(data.material_types || []).map((m) => (
              <DutyListCard
                key={m.code}
                title={m.label}
                meta={m.description}
                badges={
                  <DutyPill tone={m.audit_supported ? "ok" : "muted"}>
                    审核={String(m.audit_supported)}
                  </DutyPill>
                }
              />
            ))}
          </div>
        </DutyPanel>
        <aside className="card du-side">
          <div className="od-kicker">OCR / 版面</div>
          <h3>可装适配器</h3>
          <div className="du-mini-list">
            {(data.ocr_adapters || []).map((o) => (
              <div key={o.code} className="du-mini-item" style={{ cursor: "default" }}>
                <strong>{o.label || o.code}</strong>
                <span>{o.description || o.code}</span>
              </div>
            ))}
            {!(data.ocr_adapters || []).length && <p className="lead">暂无适配器。</p>}
          </div>
        </aside>
      </div>
    </DutyPage>
  );
}
