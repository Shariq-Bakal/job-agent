"use client";
import { useState } from "react";

// A button that can't be clicked twice: while `busy` is true, or while the promise its
// onClick returned is still running, it is disabled and shows a spinner.
const STYLES = {
  primary: "bg-blue-600 text-white hover:bg-blue-700",
  success: "bg-green-600 text-white hover:bg-green-700",
  danger: "bg-red-600 text-white hover:bg-red-700",
  plain: "border border-gray-300 bg-white text-gray-800 hover:bg-gray-50",
};

export default function Button({
  children,
  onClick,
  busy,
  disabled,
  variant = "primary",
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
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:opacity-50 ${STYLES[variant]} ${className}`}
    >
      {working && <Spinner />}
      {working ? "Working..." : children}
    </button>
  );
}

export function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
    />
  );
}
