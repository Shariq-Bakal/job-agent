// Gulf mode: where a job is, and its role tier (see the backend's app/gulf.py).

// The "Where" filter. The value is sent as ?region= (gulf / india) or ?country= (one country).
export const REGIONS = [
  { value: "", label: "Everywhere" },
  { value: "india", label: "India & remote" },
  { value: "gulf", label: "Gulf (all)" },
  { value: "UAE", label: "UAE" },
  { value: "Saudi Arabia", label: "Saudi Arabia" },
  { value: "Qatar", label: "Qatar" },
];

export const GULF_COUNTRIES = ["UAE", "Saudi Arabia", "Qatar"];

// "gulf" -> "&region=gulf", "UAE" -> "&country=UAE", "" -> ""
export function regionQuery(value) {
  if (!value) return "";
  if (value === "gulf" || value === "india") return `&region=${value}`;
  return `&country=${encodeURIComponent(value)}`;
}

// The filter value for a URL like /jobs?region=gulf or /jobs?country=UAE ("" if none).
export function regionFromParams(params) {
  const value = params.get("country") || params.get("region") || "";
  return REGIONS.some((r) => r.value === value) ? value : "";
}

export const TIER_NAMES = { 1: "developer", 2: "IT", 3: "office computer" };

// "UAE · Tier 1 developer", or null for an India / remote job.
export function gulfLabel(job) {
  if (!job?.country) return null;
  const tier = TIER_NAMES[job.gulf_tier];
  return tier ? `${job.country} · Tier ${job.gulf_tier} ${tier}` : job.country;
}
