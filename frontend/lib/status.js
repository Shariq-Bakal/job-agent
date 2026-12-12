// The design system's meaning of colour, used everywhere:
//   green = sent / ok, amber = needs you, red = paused / error, grey = old / unknown.
export const TONES = {
  green: "bg-green-100 text-green-800 ring-green-600/20",
  amber: "bg-amber-100 text-amber-900 ring-amber-600/25",
  red: "bg-red-100 text-red-800 ring-red-600/20",
  grey: "bg-gray-100 text-gray-700 ring-gray-500/20",
};

const STATUS_TONE = {
  approved: "green",
  sent: "green",
  replied: "green",
  interview: "green",
  applied: "green",
  new: "amber",
  drafted: "amber",
  needs_review: "amber",
  apply_manually: "amber",
  dry_run: "amber",
  bounced: "red",
  rejected: "grey",
  skipped: "grey",
};

// Words shown for each status (the API's values stay as they are).
const STATUS_LABEL = {
  needs_review: "needs review",
  apply_manually: "apply manually",
  dry_run: "dry run",
  applied: "I applied",
};

export const statusTone = (status) => STATUS_TONE[status] || "grey";
export const statusLabel = (status) => STATUS_LABEL[status] || status?.replaceAll("_", " ") || "unknown";

// Match score (0-100) of a website job.
export const scoreTone = (score) =>
  score == null ? "grey" : score >= 70 ? "green" : score >= 40 ? "amber" : "grey";
