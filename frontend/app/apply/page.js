"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorBox, Loading } from "@/components/Feedback";
import Pagination from "@/components/Pagination";
import { getManualJobs } from "@/lib/api";
import { isToday, postedLabel } from "@/lib/dates";

// Website jobs without a recruiter email: you apply on the site yourself.
// Older jobs are only hidden by the filter, never deleted.
const RANGES = [
  { days: 1, label: "Last 24 hours" },
  { days: 7, label: "7 days" },
  { days: 14, label: "14 days" },
  { days: null, label: "All" },
];
const LIMIT = 20;

export default function ApplyManuallyPage() {
  const [days, setDays] = useState(14);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data }
  const [error, setError] = useState(null);
  const key = `${days}|${page}`;

  useEffect(() => {
    let cancelled = false;
    getManualJobs(days, page, LIMIT)
      .then((data) => !cancelled && (setResult({ key, data }), setError(null)))
      .catch((e) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [days, page, key]);

  const data = result?.data;
  const loading = !error && result?.key !== key;

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Apply manually</h1>
      <p className="text-sm text-gray-600">
        Jobs from career pages, job boards and alert emails with no recruiter email. Newest posted first.
      </p>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Posted within">
        {RANGES.map((r) => (
          <button
            key={r.label}
            onClick={() => {
              setDays(r.days);
              setPage(1);
            }}
            aria-pressed={days === r.days}
            className={`rounded-full px-3 py-1 text-sm ${
              days === r.days ? "bg-indigo-600 text-white" : "bg-white text-gray-700 hover:bg-gray-50"
            }`}
          >
            {r.label}
          </button>
        ))}
      </div>
      <ErrorBox error={error} />
      {loading && !data && <Loading />}
      {data && data.items.length === 0 && <p className="py-6 text-gray-500">No jobs in this time range.</p>}
      {data && data.items.length > 0 && (
        <ul className="space-y-2">
          {data.items.map((job) => (
            <ManualJob key={job.id} job={job} />
          ))}
        </ul>
      )}
      {data && <Pagination page={page} total={data.total} limit={LIMIT} onChange={setPage} />}
    </div>
  );
}

function ManualJob({ job }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-200 bg-white p-3">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <Link href={`/jobs/${job.id}`} className="font-medium hover:underline">
            {job.role || "Unknown role"}
          </Link>
          {job.posted_at && isToday(job.posted_at) && (
            <span className="rounded-full bg-green-600 px-2 py-0.5 text-xs font-medium text-white">
              New today
            </span>
          )}
          {!job.posted_at && (
            <span className="rounded-full bg-gray-200 px-2 py-0.5 text-xs text-gray-700">date unknown</span>
          )}
        </div>
        <div className="text-sm text-gray-600">
          {job.company || "–"} · {job.location || "location not given"} · {job.source}
          {job.posted_at && <> · posted {postedLabel(job.posted_at)}</>}
        </div>
      </div>
      {job.apply_url && (
        <a
          href={job.apply_url}
          target="_blank"
          rel="noopener noreferrer"
          className="rounded bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
        >
          Open job ↗
        </a>
      )}
    </li>
  );
}
