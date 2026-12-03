import React from 'react'
import { createRoot } from 'react-dom/client'
import { makeApi } from '../../web/src/api.js'
import DutyAuditPanel from '../../web/src/DutyAuditPanel.jsx'
import { AuditLogPanel, EvalPanel, PluginsPanel, RulesPanel } from '../../web/src/PlatformPanels.jsx'
import '../../web/src/styles.css'

const PAGE_LABELS = {
  scenes: '组织名录',
  batches: '材料与联审',
  workbench: '审核工作台',
  reports: '报告中心',
  assign: '难落责查询',
  improve: '规则与经验',
  rules: '规则治理',
  eval: '金标评测',
  audit: '审核审计',
  plugins: '扩展位',
}

const DUTY_PAGES = new Set(['scenes', 'batches', 'workbench', 'reports', 'assign', 'improve'])
const PAGE_ALIASES = { org: 'scenes' }

function readPage() {
  try {
    const q = new URLSearchParams(window.location.search).get('page')
    const normalized = PAGE_ALIASES[q] || q
    if (normalized && PAGE_LABELS[normalized]) return normalized
  } catch {
    /* ignore */
  }
  return 'workbench'
}

function DutyApp() {
  const [authHeader, setAuthHeader] = React.useState('Bearer admin')
  const [error, setError] = React.useState('')
  const [msg, setMsg] = React.useState('')
  const [page, setPage] = React.useState(readPage)
  const api = React.useMemo(() => makeApi(authHeader), [authHeader])

  React.useEffect(() => {
    const onPop = () => setPage(readPage())
    window.addEventListener('popstate', onPop)
    const timer = setInterval(() => {
      const next = readPage()
      setPage((prev) => (prev === next ? prev : next))
    }, 400)
    return () => {
      window.removeEventListener('popstate', onPop)
      clearInterval(timer)
    }
  }, [])

  async function wrap(fn) {
    setError('')
    setMsg('')
    try {
      await fn()
    } catch (e) {
      setError(String(e.message || e))
    }
  }

  return (
    <div className="shell shell--embed">
      <main className="main">
        <div className="topbar">
          <div className="chip">职责审核 · {PAGE_LABELS[page] || '工作台'}</div>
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
        {DUTY_PAGES.has(page) && (
          <DutyAuditPanel api={api} wrap={wrap} setMsg={setMsg} page={page} />
        )}
        {page === 'rules' && <RulesPanel api={api} wrap={wrap} setMsg={setMsg} />}
        {page === 'eval' && <EvalPanel api={api} wrap={wrap} setMsg={setMsg} />}
        {page === 'audit' && <AuditLogPanel api={api} wrap={wrap} />}
        {page === 'plugins' && <PluginsPanel api={api} wrap={wrap} />}
      </main>
    </div>
  )
}

const el = document.getElementById('root')
if (!el) {
  document.body.innerHTML = '<pre style="color:red">duty root missing</pre>'
} else {
  try {
    createRoot(el).render(
      <React.StrictMode>
        <DutyApp />
      </React.StrictMode>,
    )
  } catch (e) {
    el.innerHTML = `<pre style="color:red;white-space:pre-wrap">${String(e?.stack || e)}</pre>`
  }
}
