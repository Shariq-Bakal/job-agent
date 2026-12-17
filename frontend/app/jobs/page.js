"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ErrorBox } from "@/components/Feedback";
import JobTable from "@/components/JobTable";
import Pagination from "@/components/Pagination";
import { ChoiceGroup, EmptyState, PageHeader, SkeletonList, TextLink } from "@/components/ui";
import { getJobs } from "@/lib/api";
import { REGIONS, regionFromParams } from "@/lib/region";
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
].map((value) => ({ value, label: value ? statusLabel(value) : "All" }));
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
  // /jobs?status=needs_review opens that tab, /jobs?region=gulf the Gulf jobs (Dashboard links)
  const params = useSearchParams();
  const initialTab = params.get("status");
  const initialRegion = regionFromParams(params);
  const [tab, setTab] = useState(
    TABS.some((t) => t.value === initialTab) ? initialTab : initialRegion ? "" : "new",
  );
  const [region, setRegion] = useState(initialRegion);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data } of the last response
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const key = `${tab}|${region}|${page}|${reloadKey}`;

  useEffect(() => {
    let cancelled = false; // ignore old responses if the user clicks fast
    getJobs(tab, page, LIMIT, { region })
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
  }, [tab, region, page, key]);

  const data = result?.data;
  const loading = !error && result?.key !== key; // derived, not stored

  return (
    <div className="space-y-4">
      <PageHeader title="Jobs" action={<TextLink href="/apply">Apply on website →</TextLink>}>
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
      <ChoiceGroup
        label="Where"
        options={REGIONS}
        value={region}
        onChange={(r) => {
          setRegion(r);
          setPage(1);
        }}
      />
      <ErrorBox error={error} onRetry={() => setReloadKey((k) => k + 1)} />
      {loading && !data && <SkeletonList rows={5} label="Loading jobs" />}
      {data && (
        <div className={`transition-opacity ${loading ? "opacity-60" : ""}`}>
          {data.items.length === 0 ? (
            <EmptyState title={tab ? `No jobs in "${statusLabel(tab)}".` : "No jobs yet."}>
              Try another tab or place. New jobs appear after the next run.
            </EmptyState>
          ) : (
            <JobTable jobs={data.items} />
          )}
          <Pagination page={page} limit={LIMIT} total={data.total} onChange={setPage} />
        </div>
      )}
    </div>
  );
}
