import React from "react";

export const CATEGORIES = [
  { id: "", label: "全部" },
  { id: "overlap", label: "抢着管" },
  { id: "conflict", label: "说法打架" },
  { id: "suspended", label: "悬空" },
  { id: "vague", label: "写不清" },
  { id: "broken_handoff", label: "上下游断开" },
  { id: "omission", label: "覆盖遗漏" },
  { id: "hard_to_assign", label: "难落责" },
];

export const CATEGORY_LABEL = Object.fromEntries(
  CATEGORIES.filter((c) => c.id).map((c) => [c.id, c.label])
);

/** 问题来源：智能体主审 / 硬规则兜底等 */
export const SOURCE_KIND_LABEL = {
  audit_agent: "智能体联审",
  hard_rule_fallback: "硬规则兜底",
  coverage_rule: "工作覆盖规则",
  cross_check: "交叉检查",
};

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
    v === "accepted" || v === "done" || v === "finalized" || v === "ok"
      ? "ok"
      : v === "rejected" || v === "failed" || v === "red"
        ? "danger"
        : v === "pending" || v === "yellow" || v === "returned"
          ? "warn"
          : "default";
  return <DutyPill tone={tone}>{v}</DutyPill>;
}

export function DutyPage({ children }) {
  return <div className="du">{children}</div>;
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
