"use client";
import { useRouter } from "next/navigation";
import JobTags from "./JobTags";
import StatusBadge from "./StatusBadge";

// Clicking a row opens the job detail page.
export default function JobTable({ jobs }) {
  const router = useRouter();
  if (jobs.length === 0) return <p className="py-6 text-gray-500">No jobs here yet.</p>;
  return (
    <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
      <table className="w-full text-left text-sm">
        <thead className="bg-gray-50 text-gray-600">
          <tr>
            {["Email / source", "Role", "Company", "Tech", "Years", "Tags", "Status", "Reject reason"].map(
              (h) => (
                <th key={h} className="px-3 py-2 font-medium">
                  {h}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <tr
              key={job.id}
              onClick={() => router.push(`/jobs/${job.id}`)}
              className="cursor-pointer border-t hover:bg-blue-50"
            >
              <td className="px-3 py-2 font-mono text-xs">{job.email || job.source || "–"}</td>
              <td className="px-3 py-2">{job.role || "–"}</td>
              <td className="px-3 py-2">{job.company || "–"}</td>
              <td className="px-3 py-2 text-xs">{job.technology || "–"}</td>
              <td className="px-3 py-2">{job.min_years ?? "–"}</td>
              <td className="px-3 py-2">
                <JobTags tags={job.tags} />
              </td>
              <td className="px-3 py-2">
                <StatusBadge status={job.status} />
              </td>
              <td className="px-3 py-2 text-xs text-gray-500">{job.reject_reason || ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
