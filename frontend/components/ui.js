// Small building blocks shared by every page, so they all look and behave the same.
// Colours come from app/globals.css (bg-brand, text-ink, border-line...).
import Link from "next/link";
import { TONES } from "@/lib/status";

export function Badge({ tone = "grey", children, title }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

const CARD_BORDER = { red: "border-danger/40", amber: "border-warn/40", green: "border-brand/40" };

// A white box with an optional title, one-line description and one action on the right.
export function Card({ title, description, action, children, className = "", tone, label }) {
  return (
    <section
      aria-label={label}
      className={`fade-in rounded-2xl border bg-surface p-5 shadow-sm ${CARD_BORDER[tone] || "border-line"} ${className}`}
    >
      {(title || action) && (
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-base font-semibold text-ink">{title}</h2>}
            {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

// The title at the top of every page, a short line saying what the page is for, and
// (optional) the page's one main action.
export function PageHeader({ title, children, action }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">{title}</h1>
        {children && <p className="max-w-3xl text-sm text-muted">{children}</p>}
      </div>
      {action}
    </div>
  );
}

const METRIC_COLOR = { green: "text-brand-dark", amber: "text-warn", red: "text-danger" };

// A big number card. With href the whole card is a link.
export function Metric({ label, value, hint, tone, href }) {
  const inner = (
    <>
      <div className="text-sm font-medium text-muted">{label}</div>
      <div className={`mt-2 text-4xl font-bold tabular-nums ${METRIC_COLOR[tone] || "text-ink"}`}>
        {value ?? "–"}
      </div>
      {hint && <div className="mt-1 text-sm text-muted">{hint}</div>}
    </>
  );
  const style = "fade-in block rounded-2xl border border-line bg-surface p-5 shadow-sm";
  return href ? (
    <Link
      href={href}
      className={`${style} transition hover:-translate-y-0.5 hover:border-brand hover:shadow-md focus-visible:outline-2 focus-visible:outline-brand`}
    >
      {inner}
    </Link>
  ) : (
    <div className={style}>{inner}</div>
  );
}

// An ON/OFF switch. It is a button with role="switch", so screen readers say "on" / "off".
export function Switch({ label, checked, disabled, onChange, title, size = "md" }) {
  const big = size === "lg";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      title={title}
      onClick={() => onChange(!checked)}
      className="group inline-flex items-center gap-3 rounded-lg text-left text-sm font-medium text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand disabled:cursor-wait disabled:opacity-60"
    >
      <span
        aria-hidden="true"
        className={`relative shrink-0 rounded-full transition-colors ${big ? "h-8 w-14" : "h-6 w-11"} ${
          checked ? "bg-brand" : "bg-gray-300"
        }`}
      >
        <span
          className={`absolute top-1 left-1 rounded-full bg-white shadow transition-transform ${
            big ? "h-6 w-6" : "h-4 w-4"
          } ${checked ? (big ? "translate-x-6" : "translate-x-5") : ""}`}
        />
      </span>
      <span className={big ? "text-base" : ""}>{label}</span>
    </button>
  );
}

// A small "label: value" pair (Next run, Last run...).
export function Info({ label, value }) {
  return (
    <div>
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="font-semibold text-ink">{value}</dd>
    </div>
  );
}

// Grey placeholder blocks while data loads: the page keeps its shape (no jumping).
export function Skeleton({ className = "h-4 w-full" }) {
  return <div className={`animate-pulse rounded-lg bg-gray-200/80 ${className}`} />;
}

export function SkeletonList({ rows = 5, label = "Loading" }) {
  return (
    <div role="status" aria-label={label} className="space-y-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="rounded-2xl border border-line bg-surface p-5">
          <Skeleton className="mb-3 h-4 w-1/3" />
          <Skeleton className="h-3 w-2/3" />
        </div>
      ))}
    </div>
  );
}

export function EmptyState({ title, children, action }) {
  return (
    <div className="fade-in rounded-2xl border border-dashed border-line bg-surface px-6 py-12 text-center">
      <p className="font-semibold text-ink">{title}</p>
      {children && <p className="mt-1 text-sm text-muted">{children}</p>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  );
}

// A row of buttons where one is chosen (time range, tab...). aria-pressed says which.
export function ChoiceGroup({ label, options, value, onChange }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={`rounded-full px-3 py-1.5 text-sm font-medium ring-1 ring-inset transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand ${
            value === o.value
              ? "bg-brand text-white ring-brand"
              : "bg-surface text-ink ring-line hover:bg-brand-light"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Select({ label, value, onChange, options }) {
  return (
    <label className="flex items-center gap-2 text-sm text-muted">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-lg border border-line bg-surface px-2 py-1.5 text-ink focus-visible:outline-2 focus-visible:outline-brand"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

// A text link in the brand colour.
export function TextLink({ href, children }) {
  return (
    <Link href={href} className="text-sm font-medium text-brand-dark hover:underline">
      {children}
    </Link>
  );
}
