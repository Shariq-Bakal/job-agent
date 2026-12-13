"use client";
import Link from "next/link";
import GulfBadge from "./GulfBadge";
import JobTags from "./JobTags";
import StatusBadge from "./StatusBadge";
import { sourceName } from "@/lib/sources";

// A table on wide screens, cards on a phone. The role is a real link (keyboard and
// middle-click work); the whole row is clickable too.
export default function JobTable({ jobs }) {
  return (
    <>
      <div className="hidden overflow-x-auto rounded-xl border border-gray-200 bg-white shadow-sm md:block">
        <table className="w-full text-left text-sm">
          <thead className="bg-gray-50 text-gray-600">
            <tr>
              {["Role", "Company", "Email / source", "Tech", "Years", "Status", "Note"].map((h) => (
                <th key={h} scope="col" className="px-3 py-2 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {jobs.map((job) => (
              <tr key={job.id} className="border-t hover:bg-blue-50">
                <td className="px-3 py-2">
                  <Link href={`/jobs/${job.id}`} className="font-medium text-gray-900 hover:underline">
                    {job.role || "Unknown role"}
                  </Link>{" "}
                  <GulfBadge job={job} /> <JobTags tags={job.tags} />
                </td>
                <td className="px-3 py-2">{job.company || "–"}</td>
                <td className="px-3 py-2 font-mono text-xs">{job.email || sourceName(job.source)}</td>
                <td className="px-3 py-2 text-xs">{job.technology || "–"}</td>
                <td className="px-3 py-2 tabular-nums">{job.min_years ?? "–"}</td>
                <td className="px-3 py-2">
                  <StatusBadge status={job.status} />
                </td>
                <td className="px-3 py-2 text-xs text-gray-500">{job.reject_reason || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="space-y-3 md:hidden">
        {jobs.map((job) => (
          <li key={job.id} className="rounded-xl border border-gray-200 bg-white p-3 shadow-sm">
            <div className="flex items-start justify-between gap-2">
              <Link href={`/jobs/${job.id}`} className="font-medium text-gray-900 hover:underline">
                {job.role || "Unknown role"}
              </Link>
              <StatusBadge status={job.status} />
            </div>
            <p className="text-sm text-gray-600">{job.company || "–"}</p>
            <GulfBadge job={job} />
            <JobTags tags={job.tags} />
            <p className="truncate font-mono text-xs text-gray-500">{job.email || sourceName(job.source)}</p>
            {job.reject_reason && <p className="mt-1 text-xs text-gray-500">{job.reject_reason}</p>}
          </li>
        ))}
      </ul>
    </>
  );
}
