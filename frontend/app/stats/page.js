"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ErrorBox } from "@/components/Feedback";
import RecentDrafts from "@/components/RecentDrafts";
import SourcesPanel from "@/components/SourcesPanel";
import UsagePanel from "@/components/UsagePanel";
import { Card, PageHeader, SkeletonList } from "@/components/ui";
import { getRecentDrafts, getSourceRuns, getStats, getUsage } from "@/lib/api";
import { sourceName } from "@/lib/sources";
import { statusLabel, statusTone } from "@/lib/status";

const BAR = { green: "bg-green-500", amber: "bg-amber-500", red: "bg-red-500", grey: "bg-gray-400" };

export default function StatsPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(
    () =>
      Promise.all([getStats(), getSourceRuns(), getUsage(), getRecentDrafts(10)])
        .then(([stats, runs, usage, drafts]) => {
          setData({ stats, runs, usage, drafts });
          setError(null);
        })
        .catch((e) => setError(e.message)),
    [],
  );

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="space-y-5">
      <PageHeader title="Stats">
        Every job by status, what each source found, and how much AI was used.
      </PageHeader>
      <ErrorBox error={error} onRetry={load} />
      {!data && !error && <SkeletonList rows={4} label="Loading stats" />}
      {data && (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            <JobsByStatus counts={data.stats.jobs_by_status} total={data.stats.total_jobs} />
            <Card title="Found today, by source">
              <BarList
                rows={Object.entries(data.stats.found_today_by_source).map(([k, n]) => [
                  sourceName(k),
                  n,
                  "grey",
                ])}
                empty="No new jobs yet today."
              />
            </Card>
          </div>
          <SourcesPanel lastRuns={data.runs} />
          <UsagePanel usage={data.usage} />
          <RecentDrafts drafts={data.drafts} />
        </>
      )}
    </div>
  );
}

function JobsByStatus({ counts, total }) {
  const rows = Object.entries(counts)
    .filter(([, n]) => n > 0)
    .sort(([, a], [, b]) => b - a)
    .map(([status, n]) => [
      <Link key={status} href={`/jobs?status=${status}`} className="hover:underline">
        {statusLabel(status)}
      </Link>,
      n,
      statusTone(status),
    ]);
  return (
    <Card title={`All jobs by status (${total})`}>
      <BarList rows={rows} empty="No jobs yet." />
    </Card>
  );
}

// Horizontal bars, longest = 100%. Each row: [label, number, tone].
function BarList({ rows, empty }) {
  if (rows.length === 0) return <p className="text-sm text-gray-500">{empty}</p>;
  const max = Math.max(...rows.map(([, n]) => n));
  return (
    <ul className="space-y-2">
      {rows.map(([label, n, tone], i) => (
        <li key={i} className="grid grid-cols-[minmax(7rem,12rem)_1fr_3rem] items-center gap-3 text-sm">
          <span className="truncate text-gray-700">{label}</span>
          <span className="h-2.5 rounded-full bg-gray-100">
            <span
              className={`block h-2.5 rounded-full ${BAR[tone]}`}
              style={{ width: `${(100 * n) / max}%` }}
            />
          </span>
          <span className="text-right font-medium tabular-nums">{n.toLocaleString()}</span>
        </li>
      ))}
    </ul>
  );
}
