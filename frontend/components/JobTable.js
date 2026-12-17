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
      <div className="hidden overflow-x-auto rounded-2xl border border-line bg-surface shadow-sm md:block">
        <table className="w-full text-left text-sm">
          <thead className="bg-page text-muted">
            <tr>
              {["Role", "Company", "Contact", "Tech", "Years", "Status", "Why"].map((h) => (
                <th key={h} scope="col" className="px-3 py-2 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {jobs.map((job) => (
              <tr key={job.id} className="border-t border-line hover:bg-brand-light/40">
                <td className="px-3 py-2">
                  <Link href={`/jobs/${job.id}`} className="font-medium text-ink hover:underline">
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
                <td className="px-3 py-2 text-xs text-muted">{job.reject_reason || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="space-y-3 md:hidden">
        {jobs.map((job) => (
          <li key={job.id} className="rounded-2xl border border-line bg-surface p-3 shadow-sm">
            <div className="flex items-start justify-between gap-2">
              <Link href={`/jobs/${job.id}`} className="font-medium text-ink hover:underline">
                {job.role || "Unknown role"}
              </Link>
              <StatusBadge status={job.status} />
            </div>
            <p className="text-sm text-muted">{job.company || "–"}</p>
            <GulfBadge job={job} />
            <JobTags tags={job.tags} />
            <p className="truncate font-mono text-xs text-muted">{job.email || sourceName(job.source)}</p>
            {job.reject_reason && <p className="mt-1 text-xs text-muted">{job.reject_reason}</p>}
          </li>
        ))}
      </ul>
    </>
  );
}
