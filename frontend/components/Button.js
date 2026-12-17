"use client";
import { useState } from "react";

// A button that can't be clicked twice: while `busy` is true, or while the promise its
// onClick returned is still running, it is disabled and shows a spinner and `busyText`
// ("Sending...", "Saving..."). Use at most one "primary" button per section.
const STYLES = {
  primary: "bg-brand text-white shadow-sm hover:bg-brand-dark",
  secondary: "border border-line bg-surface text-ink hover:bg-brand-light",
  danger: "border border-danger/40 bg-surface text-danger hover:bg-danger-light",
};
// Older names, still accepted.
STYLES.success = STYLES.primary;
STYLES.plain = STYLES.secondary;

export default function Button({
  children,
  onClick,
  busy,
  disabled,
  variant = "primary",
  busyText = "Working...",
  title,
  className = "",
}) {
  const [pending, setPending] = useState(false);
  const working = busy || pending;

  async function handleClick(event) {
    if (working) return;
    const result = onClick?.(event);
    if (result && typeof result.then === "function") {
      setPending(true);
      try {
        await result;
      } finally {
        setPending(false);
      }
    }
  }

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={working || disabled}
      aria-busy={working || undefined}
      title={title}
      className={`inline-flex min-h-9 items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand disabled:cursor-not-allowed disabled:opacity-50 ${STYLES[variant]} ${className}`}
    >
      {working && <Spinner />}
      {working ? busyText : children}
    </button>
  );
}

export function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent"
    />
  );
}
