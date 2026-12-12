"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ErrorBox, Loading } from "@/components/Feedback";
import JobTable from "@/components/JobTable";
import Pagination from "@/components/Pagination";
import { getJobs } from "@/lib/api";

const TABS = [
  "",
  "new",
  "drafted",
  "needs_review",
  "approved",
  "apply_manually",
  "sent",
  "replied",
  "interview",
  "rejected",
  "bounced",
];
const LIMIT = 20;

// useSearchParams needs a Suspense boundary in Next.js.
export default function JobsPageWithParams() {
  return (
    <Suspense>
      <JobsPage />
    </Suspense>
  );
}

function JobsPage() {
  // /jobs?status=apply_manually opens that tab (the Dashboard links to it)
  const initialTab = useSearchParams().get("status");
  const [tab, setTab] = useState(TABS.includes(initialTab) ? initialTab : "new");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data } of the last response
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const key = `${tab}|${page}|${reloadKey}`;

  // Re-fetch whenever the tab or page changes (the dependency array).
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

  function chooseTab(t) {
    setTab(t);
    setPage(1);
  }

  return (
    <div>
      <h1 className="mb-4 text-2xl font-bold">Jobs</h1>
      <div className="mb-4 flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button
            key={t || "all"}
            onClick={() => chooseTab(t)}
            className={`rounded-full px-3 py-1 text-sm ${tab === t ? "bg-blue-600 text-white" : "bg-white border"}`}
          >
            {t ? t.replaceAll("_", " ") : "all"}
          </button>
        ))}
      </div>
      <ErrorBox error={error} onRetry={() => setReloadKey((k) => k + 1)} />
      {loading && !data ? (
        <Loading />
      ) : (
        data && (
          <div className={loading ? "opacity-60" : ""}>
            <JobTable jobs={data.items} />
            <Pagination page={page} limit={LIMIT} total={data.total} onChange={setPage} />
          </div>
        )
      )}
    </div>
  );
}
