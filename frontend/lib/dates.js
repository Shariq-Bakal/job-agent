// The backend sends UTC dates without a time zone ("2026-12-12T01:32:27"): read them as UTC.
export function parseUtc(value) {
  if (!value) return null;
  const hasZone = /[zZ]|[+-]\d\d:?\d\d$/.test(value);
  return new Date(hasZone ? value : `${value}Z`);
}

export function isToday(value, now = new Date()) {
  const d = parseUtc(value);
  return Boolean(d) && d.toDateString() === now.toDateString();
}

// "today", "yesterday", "3 days ago", or a date for older jobs.
export function postedLabel(value, now = new Date()) {
  const d = parseUtc(value);
  if (!d) return "";
  const startOfDay = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate());
  const days = Math.round((startOfDay(now) - startOfDay(d)) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 14) return `${days} days ago`;
  return d.toLocaleDateString();
}

// A date and time in YOUR time zone ("—" if there is none).
export function formatTime(value) {
  const d = parseUtc(value);
  return d ? d.toLocaleString() : "—";
}
