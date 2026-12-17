// "Recent drafts": which model wrote and which reviewed each draft, its score and token cost.
import Link from "next/link";
import JobTags from "@/components/JobTags";
import StatusBadge from "@/components/StatusBadge";

const model = (label) => (label ? label.split(":").slice(1).join(":") : "—"); // "writer:groq:x" -> "groq:x"

export default function RecentDrafts({ drafts }) {
  if (!drafts?.length) return null;
  return (
    <div className="space-y-2 rounded-2xl border border-line bg-surface p-4 shadow-sm">
      <h2 className="font-semibold">Recent drafts</h2>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[560px] text-left text-sm">
          <thead className="text-muted">
            <tr>
              {["Job", "Status", "Written by", "Reviewed by", "Score", "Tokens"].map((h) => (
                <th key={h} className="py-1 pr-3 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {drafts.map((d) => (
              <tr key={d.job_id} className="border-t border-line">
                <td className="py-1 pr-3">
                  <Link href={`/jobs/${d.job_id}`} className="text-brand-dark hover:underline">
                    {d.role || "Unknown role"}
                    {d.company ? ` · ${d.company}` : ""}
                  </Link>{" "}
                  <JobTags tags={d.tags} />
                </td>
                <td className="py-1 pr-3">
                  <StatusBadge status={d.status} />
                </td>
                <td className="py-1 pr-3 font-mono text-xs">{model(d.written_by)}</td>
                <td className="py-1 pr-3 font-mono text-xs">{model(d.reviewed_by)}</td>
                <td className="py-1 pr-3">{d.score ?? "—"}</td>
                <td className="py-1 pr-3">{d.tokens ? d.tokens.toLocaleString() : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
