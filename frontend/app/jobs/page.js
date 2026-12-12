"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ErrorBox } from "@/components/Feedback";
import JobTable from "@/components/JobTable";
import Pagination from "@/components/Pagination";
import { ChoiceGroup, EmptyState, PageHeader, SkeletonList } from "@/components/ui";
import { getJobs } from "@/lib/api";
import { statusLabel } from "@/lib/status";

const TABS = [
  "new",
  "needs_review",
  "drafted",
  "approved",
  "sent",
  "replied",
  "interview",
  "apply_manually",
  "applied",
  "skipped",
  "rejected",
  "bounced",
  "",
].map((value) => ({ value, label: value ? statusLabel(value) : "all" }));
const LIMIT = 20;

// useSearchParams needs a Suspense boundary in Next.js.
export default function JobsPageWithParams() {
  return (
    <Suspense fallback={<SkeletonList rows={5} label="Loading jobs" />}>
      <JobsPage />
    </Suspense>
  );
}

function JobsPage() {
  // /jobs?status=needs_review opens that tab (the Dashboard numbers link here)
  const initialTab = useSearchParams().get("status");
  const [tab, setTab] = useState(TABS.some((t) => t.value === initialTab) ? initialTab : "new");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data } of the last response
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const key = `${tab}|${page}|${reloadKey}`;

  useEffect(() => {
    let cancelled = false; // ignore old responses if the user clicks fast
    getJobs(tab, page, LIMIT)
      .then((d) => {
        if (!cancelled) {
          setResult({ key, data: d });
          setError(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [tab, page, key]);

  const data = result?.data;
  const loading = !error && result?.key !== key; // derived, not stored

  return (
    <div className="space-y-4">
      <PageHeader title="Jobs">
        Every job the agent found. Click one to see the post and the email.
      </PageHeader>
      <ChoiceGroup
        label="Status"
        options={TABS}
        value={tab}
        onChange={(t) => {
          setTab(t);
          setPage(1);
        }}
      />
      <ErrorBox error={error} onRetry={() => setReloadKey((k) => k + 1)} />
      {loading && !data && <SkeletonList rows={5} label="Loading jobs" />}
      {data && (
        <div className={`transition-opacity ${loading ? "opacity-60" : ""}`}>
          {data.items.length === 0 ? (
            <EmptyState title={`No ${tab ? statusLabel(tab) : ""} jobs.`}>Try another tab.</EmptyState>
          ) : (
            <JobTable jobs={data.items} />
          )}
          <Pagination page={page} limit={LIMIT} total={data.total} onChange={setPage} />
        </div>
      )}
    </div>
  );
}
