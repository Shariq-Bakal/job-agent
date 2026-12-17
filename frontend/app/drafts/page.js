"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Button from "@/components/Button";
import { ErrorBox } from "@/components/Feedback";
import JobTable from "@/components/JobTable";
import Pagination from "@/components/Pagination";
import { ChoiceGroup, EmptyState, PageHeader, SkeletonList } from "@/components/ui";
import { getDraftBatchStatus, getJobs, startDraftBatch } from "@/lib/api";
import { shortError } from "@/lib/errors";
import useAutoRefresh from "@/lib/useAutoRefresh";

// Emails the AI wrote, by how far along they are. Click one to read, edit and approve it.
const TABS = [
  { value: "needs_review", label: "Needs review" },
  { value: "drafted", label: "Draft ready" },
  { value: "approved", label: "Approved, waiting to send" },
];
const EMPTY = {
  needs_review: "Nothing needs your review.",
  drafted: "No drafts yet. They'll appear after the next run.",
  approved: "Nothing is waiting to be sent.",
};
const LIMIT = 20;

export default function DraftsPage() {
  const [tab, setTab] = useState("needs_review");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data } of the last response
  const [error, setError] = useState(null);
  const [batch, setBatch] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const wasRunning = useRef(false);
  const key = `${tab}|${page}|${reloadKey}`;
  const reload = () => setReloadKey((k) => k + 1);

  useEffect(() => {
    let cancelled = false; // ignore old responses if the user clicks fast
    getJobs(tab, page, LIMIT)
      .then((data) => {
        if (!cancelled) {
          setResult({ key, data });
          setError(null);
        }
      })
      .catch((e) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [tab, page, key]);

  const loadBatch = useCallback(
    () =>
      getDraftBatchStatus()
        .then((b) => {
          if (wasRunning.current && !b.running) setReloadKey((k) => k + 1); // finished: show the new drafts
          wasRunning.current = b.running;
          setBatch(b);
        })
        .catch(() => {}), // the list's own error box is enough
    [],
  );
  useEffect(() => {
    loadBatch();
  }, [loadBatch]);
  useAutoRefresh(loadBatch, batch?.running ? 3_000 : 30_000);

  async function draftMore() {
    setError(null);
    try {
      await startDraftBatch(10);
      await loadBatch();
    } catch (e) {
      setError(e.message);
    }
  }

  const data = result?.data;
  const loading = !error && result?.key !== key;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Drafts"
        action={
          <Button onClick={draftMore} busy={batch?.running} busyText="Writing drafts...">
            Draft 10 new jobs
          </Button>
        }
      >
        Emails written by the AI and checked by a second AI. Open one to read, edit and approve it.
      </PageHeader>
      {batch && (batch.running || batch.started_at) && (
        <p role="status" className="text-sm text-muted">
          {batch.running ? "Writing: " : "Last batch: "}
          {batch.done}/{batch.total} done · {batch.drafted} written · {batch.rejected} not a match
          {batch.error && <span className="text-danger"> · {shortError(batch.error)}</span>}
        </p>
      )}
      <ChoiceGroup
        label="Drafts"
        options={TABS}
        value={tab}
        onChange={(t) => {
          setTab(t);
          setPage(1);
        }}
      />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <SkeletonList rows={4} label="Loading drafts" />}
      {data && (
        <div className={`transition-opacity ${loading ? "opacity-60" : ""}`}>
          {data.items.length === 0 ? (
            <EmptyState title={EMPTY[tab]}>Automatic mode writes drafts every few hours.</EmptyState>
          ) : (
            <JobTable jobs={data.items} />
          )}
          <Pagination page={page} limit={LIMIT} total={data.total} onChange={setPage} />
        </div>
      )}
    </div>
  );
}
