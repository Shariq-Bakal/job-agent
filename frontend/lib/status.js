// What each colour means, used everywhere:
//   green = sent / ok, amber = needs you (a warning), red = error / paused, grey = old / unknown.
// The colours themselves live in app/globals.css.
export const TONES = {
  green: "bg-brand-light text-brand-dark ring-brand/25",
  amber: "bg-warn-light text-warn ring-warn/25",
  red: "bg-danger-light text-danger ring-danger/25",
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

// Words shown for each status. The API's values (apply_manually, needs_review...) stay as they are.
const STATUS_LABEL = {
  new: "New",
  drafted: "Draft ready",
  needs_review: "Needs review",
  approved: "Approved",
  sent: "Sent",
  replied: "Replied",
  interview: "Interview",
  apply_manually: "Apply on website",
  applied: "Applied",
  skipped: "Skipped",
  rejected: "Rejected",
  bounced: "Bounced",
  dry_run: "Test only (not sent)",
};

export const statusTone = (status) => STATUS_TONE[status] || "grey";

// "needs_review" -> "Needs review"; an unknown "something_new" -> "Something new".
export function statusLabel(status) {
  if (!status) return "Unknown";
  if (STATUS_LABEL[status]) return STATUS_LABEL[status];
  const words = status.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// Match score (0-100) of a website job.
export const scoreTone = (score) =>
  score == null ? "grey" : score >= 70 ? "green" : score >= 40 ? "amber" : "grey";
