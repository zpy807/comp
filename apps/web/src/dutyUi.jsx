import React from "react";

export const CATEGORIES = [
  { id: "", label: "全部" },
  { id: "omission", label: "遗漏" },
  { id: "vague", label: "模糊" },
  { id: "broken_handoff", label: "流程不完整" },
  { id: "conflict", label: "冲突" },
  { id: "coverage", label: "应管未管" },
  { id: "overlap", label: "重叠" },
  { id: "suspended", label: "悬空职责" },
];

export const CATEGORY_LABEL = Object.fromEntries(
  CATEGORIES.filter((c) => c.id).map((c) => [c.id, c.label])
);

/** 联审 / 人审状态：英文码 → 页面展示 */
export const REVIEW_STATUS_LABEL = {
  draft: "草稿",
  queued: "排队中",
  running: "机审中",
  reviewed_machine: "机审完成",
  in_review: "人审中",
  returned: "已退回",
  accepted: "已通过",
  rejected: "已驳回",
  finalized: "报告已生成",
  finalizing: "正在生成报告",
  done: "已完成",
  pending: "待处理",
  revised: "已改写",
  exception: "已确认例外",
  failed: "失败",
  ok: "正常",
  yellow: "需复核",
  red: "高风险",
};

/** 问题来源：智能体主审 / 硬规则兜底等 */
export const SOURCE_KIND_LABEL = {
  audit_agent: "智能体审核",
  hard_rule_fallback: "硬规则兜底",
  coverage_rule: "应管未管规则",
  cross_check: "交叉检查",
};

/** 证据条上来源通道（材料原文旁的小标签） */
export const EVIDENCE_CHANNEL_LABEL = {
  agent: "材料原文",
  llm: "材料原文",
  structural: "结构规则",
  graph: "关系图",
  coverage: "覆盖检查",
  kb: "知识库",
};

export const CONFIDENCE_LABEL = {
  high: "高",
  medium: "中",
  low: "低",
};

/** 风险分档：含义与判定口径（给人看） */
export const SEVERITY_BAND = {
  red: {
    short: "红档",
    title: "红档（高风险）",
    meaning: "牵涉面大、易出事难追责、表述直接打架，或多部门主责冲突，应优先处理。",
  },
  yellow: {
    short: "黄档",
    title: "黄档（需复核）",
    meaning: "需要改写或人工再看，但暂不至于立刻造成重大定责风险。",
  },
  green: {
    short: "绿档",
    title: "绿档（提示）",
    meaning: "仅作提示，一般可关闭或确认例外。",
  },
};

export function severityBandLabel(value) {
  const v = String(value || "").trim().toLowerCase();
  if (v === "red" || v === "红" || v === "红档") return SEVERITY_BAND.red;
  if (v === "green" || v === "绿" || v === "绿档") return SEVERITY_BAND.green;
  return SEVERITY_BAND.yellow;
}

export const STAGE_LABEL = {
  audit_agent: "智能体审核",
  graph_check: "关系图检查",
  semantic_cluster: "语义聚类",
  structural_rules_primary: "结构规则主审",
  hard_rule_fallback: "硬规则兜底",
  coverage_check: "覆盖检查",
  kb_evidence: "知识库取证",
  escalate: "升级人审",
  fuse: "结果融合",
};

export function statusLabel(value) {
  const v = String(value || "").trim();
  if (!v || v === "-") return "—";
  return REVIEW_STATUS_LABEL[v] || v;
}

export function confidenceLabel(value) {
  const v = String(value || "").trim();
  if (!v) return "—";
  return CONFIDENCE_LABEL[v] || v;
}

export function stageLabel(value) {
  const v = String(value || "").trim();
  if (!v) return "—";
  return STAGE_LABEL[v] || v;
}

export function DutyHero({ kicker = "职责审核", title, desc, stats = [] }) {
  return (
    <header className="od-hero">
      <div className="od-hero__text">
        <div className="od-kicker">{kicker}</div>
        <h2 className="od-title">{title}</h2>
        {desc && <p className="od-desc">{desc}</p>}
      </div>
      {!!stats.length && (
        <div className="od-stats">
          {stats.map((s) => (
            <div key={s.label} className="od-stat">
              <strong>{s.value}</strong>
              <span>{s.label}</span>
            </div>
          ))}
        </div>
      )}
    </header>
  );
}

export function DutyToolbar({ children, left }) {
  return (
    <div className="od-toolbar">
      {left}
      <div className="od-toolbar__actions" style={{ marginLeft: left ? "auto" : undefined }}>
        {children}
      </div>
    </div>
  );
}

export function DutySeg({ value, options, onChange, ariaLabel = "视图" }) {
  return (
    <div className="od-seg" role="tablist" aria-label={ariaLabel}>
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          className={value === o.id ? "is-on" : ""}
          onClick={() => onChange(o.id)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function DutyEmpty({ title, children, actions }) {
  return (
    <div className="od-empty">
      <div className="od-empty__title">{title}</div>
      {children}
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

export function DutyPill({ children, tone = "default" }) {
  const cls =
    tone === "ok"
      ? "od-pill od-pill--ok"
      : tone === "muted" || tone === "warn"
        ? "od-pill od-pill--muted"
        : tone === "danger"
          ? "od-pill od-pill--danger"
          : "od-pill";
  return <span className={cls}>{children}</span>;
}

export function DutyStatus({ value }) {
  const v = String(value || "-");
  const tone =
    v === "accepted" || v === "done" || v === "finalized" || v === "ok" || v === "reviewed_machine"
      ? "ok"
      : v === "rejected" || v === "failed" || v === "red"
        ? "danger"
        : v === "pending" || v === "yellow" || v === "returned" || v === "in_review" || v === "queued" || v === "running"
          ? "warn"
          : "default";
  return <DutyPill tone={tone}>{statusLabel(v)}</DutyPill>;
}

/** 轻量 Markdown 渲染：报告预览用，不引入第三方包 */
function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function inlineMd(text) {
  let s = escapeHtml(text);
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
  return s;
}

export function MarkdownReport({ source }) {
  const html = React.useMemo(() => {
    const lines = String(source || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let i = 0;
    let listOpen = null;

    const closeList = () => {
      if (listOpen) {
        out.push(`</${listOpen}>`);
        listOpen = null;
      }
    };

    while (i < lines.length) {
      const raw = lines[i];
      const line = raw.trimEnd();
      if (!line.trim()) {
        closeList();
        i += 1;
        continue;
      }
      if (line.startsWith("```")) {
        closeList();
        const buf = [];
        i += 1;
        while (i < lines.length && !lines[i].startsWith("```")) {
          buf.push(escapeHtml(lines[i]));
          i += 1;
        }
        i += 1;
        out.push(`<pre class="du-md__code"><code>${buf.join("\n")}</code></pre>`);
        continue;
      }
      const h = /^(#{1,4})\s+(.+)$/.exec(line);
      if (h) {
        closeList();
        const level = h[1].length;
        out.push(`<h${level}>${inlineMd(h[2])}</h${level}>`);
        i += 1;
        continue;
      }
      if (line.startsWith("> ")) {
        closeList();
        const buf = [line.slice(2)];
        i += 1;
        while (i < lines.length && lines[i].startsWith("> ")) {
          buf.push(lines[i].slice(2));
          i += 1;
        }
        out.push(`<blockquote>${buf.map((b) => `<p>${inlineMd(b)}</p>`).join("")}</blockquote>`);
        continue;
      }
      const ul = /^\s*[-*]\s+(.+)$/.exec(line);
      if (ul) {
        if (listOpen !== "ul") {
          closeList();
          out.push("<ul>");
          listOpen = "ul";
        }
        out.push(`<li>${inlineMd(ul[1])}</li>`);
        i += 1;
        continue;
      }
      const ol = /^\s*(\d+)\.\s+(.+)$/.exec(line);
      if (ol) {
        if (listOpen !== "ol") {
          closeList();
          out.push("<ol>");
          listOpen = "ol";
        }
        out.push(`<li>${inlineMd(ol[2])}</li>`);
        i += 1;
        continue;
      }
      closeList();
      out.push(`<p>${inlineMd(line)}</p>`);
      i += 1;
    }
    closeList();
    return out.join("\n");
  }, [source]);

  return <div className="du-md" dangerouslySetInnerHTML={{ __html: html }} />;
}

export function DutyPage({ children, className = "" }) {
  return <div className={`du ${className}`.trim()}>{children}</div>;
}

export function DutyPanel({ children, className = "" }) {
  return <section className={`card du-panel ${className}`.trim()}>{children}</section>;
}

export function DutyListCard({
  active,
  disabled,
  onClick,
  title,
  meta,
  badges,
  actions,
  children,
}) {
  return (
    <div
      className={`du-list-card${active ? " is-active" : ""}${disabled ? " is-disabled" : ""}`}
      onClick={onClick}
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClick(e);
              }
            }
          : undefined
      }
    >
      <div className="du-list-card__top">
        <div className="du-list-card__main">
          <div className="du-list-card__title">{title}</div>
          {meta && <div className="du-list-card__meta">{meta}</div>}
        </div>
        {badges && <div className="du-list-card__badges">{badges}</div>}
      </div>
      {children}
      {actions && (
        <div className="du-list-card__actions" onClick={(e) => e.stopPropagation()}>
          {actions}
        </div>
      )}
    </div>
  );
}
