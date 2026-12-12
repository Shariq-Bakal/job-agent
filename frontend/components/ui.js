// Small building blocks shared by every page, so they all look and behave the same.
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

export function Card({ title, action, children, className = "", tone }) {
  const border = tone
    ? { red: "border-red-300", amber: "border-amber-300", green: "border-green-300" }[tone]
    : "";
  return (
    <section
      className={`rounded-xl border bg-white p-4 shadow-sm ${border || "border-gray-200"} ${className}`}
    >
      {(title || action) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="font-semibold text-gray-900">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, children }) {
  return (
    <div className="mb-5 space-y-1">
      <h1 className="text-2xl font-bold tracking-tight text-gray-900">{title}</h1>
      {children && <p className="max-w-3xl text-sm text-gray-600">{children}</p>}
    </div>
  );
}

// A big number at the top of the Dashboard. With href the whole card is a link.
export function Metric({ label, value, hint, tone, href }) {
  const color =
    { green: "text-green-700", amber: "text-amber-700", red: "text-red-700" }[tone] || "text-gray-900";
  const inner = (
    <>
      <div className="text-sm text-gray-500">{label}</div>
      <div className={`mt-1 text-3xl font-semibold tabular-nums ${color}`}>{value ?? "–"}</div>
      {hint && <div className="mt-1 text-xs text-gray-500">{hint}</div>}
    </>
  );
  const style = "block rounded-xl border border-gray-200 bg-white p-4 shadow-sm";
  return href ? (
    <Link href={href} className={`${style} transition hover:border-blue-300 hover:shadow`}>
      {inner}
    </Link>
  ) : (
    <div className={style}>{inner}</div>
  );
}

// Grey placeholder blocks while data loads: the page keeps its shape (no jumping).
export function Skeleton({ className = "h-4 w-full" }) {
  return <div className={`animate-pulse rounded bg-gray-200 ${className}`} />;
}

export function SkeletonList({ rows = 5, label = "Loading" }) {
  return (
    <div role="status" aria-label={label} className="space-y-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="rounded-xl border border-gray-200 bg-white p-4">
          <Skeleton className="mb-2 h-4 w-1/3" />
          <Skeleton className="h-3 w-2/3" />
        </div>
      ))}
    </div>
  );
}

export function EmptyState({ title, children }) {
  return (
    <div className="rounded-xl border border-dashed border-gray-300 bg-white px-6 py-10 text-center">
      <p className="font-medium text-gray-800">{title}</p>
      {children && <p className="mt-1 text-sm text-gray-500">{children}</p>}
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
          className={`rounded-full px-3 py-1 text-sm ring-1 ring-inset transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
            value === o.value
              ? "bg-blue-600 text-white ring-blue-600"
              : "bg-white text-gray-700 ring-gray-300 hover:bg-gray-50"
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
    <label className="flex items-center gap-2 text-sm text-gray-600">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-lg border border-gray-300 bg-white px-2 py-1 text-gray-900"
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
