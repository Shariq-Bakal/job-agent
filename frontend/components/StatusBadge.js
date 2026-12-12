// A small coloured pill for a job or application status.
const COLORS = {
  new: "bg-blue-100 text-blue-800",
  rejected: "bg-gray-200 text-gray-700",
  drafted: "bg-purple-100 text-purple-800",
  needs_review: "bg-amber-100 text-amber-900",
  approved: "bg-green-100 text-green-800",
  sent: "bg-emerald-600 text-white",
  dry_run: "bg-yellow-200 text-yellow-900",
  replied: "bg-cyan-100 text-cyan-800",
  interview: "bg-orange-200 text-orange-900",
  bounced: "bg-red-100 text-red-800",
  apply_manually: "bg-indigo-100 text-indigo-800",
};

export default function StatusBadge({ status }) {
  const color = COLORS[status] || "bg-gray-100 text-gray-700";
  return (
    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${color}`}>
      {status?.replaceAll("_", " ")}
    </span>
  );
}
