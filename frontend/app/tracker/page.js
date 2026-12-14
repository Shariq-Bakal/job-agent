"use client";
import { useEffect, useState } from "react";
import { ErrorBox } from "@/components/Feedback";
import Pagination from "@/components/Pagination";
import StatusBadge from "@/components/StatusBadge";
import { Badge, EmptyState, PageHeader, SkeletonList } from "@/components/ui";
import { getApplications, getJobs, updateApplication } from "@/lib/api";
import { formatTime } from "@/lib/dates";
import { sourceName } from "@/lib/sources";

const STATUSES = ["sent", "dry_run", "replied", "interview", "rejected", "bounced"];
const LIMIT = 20;

export default function TrackerPage() {
  const [dueOnly, setDueOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data } of the last response
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const key = `${dueOnly}|${page}|${reloadKey}`;

  useEffect(() => {
    let cancelled = false;
    getApplications(dueOnly, page, LIMIT)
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
  }, [dueOnly, page, key]);

  const data = result?.data;
  const loading = !error && result?.key !== key;
  const load = () => setReloadKey((k) => k + 1); // reload after a change

  return (
    <div>
      <PageHeader title="Applications tracker">
        Every email sent. A highlighted row has a follow-up due; the agent sends it with the next run.
      </PageHeader>
      <label className="mb-4 flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={dueOnly}
          onChange={(e) => {
            setDueOnly(e.target.checked);
            setPage(1);
          }}
        />
        Only follow-ups due
      </label>
      <ErrorBox error={error} onRetry={load} />
      {loading && !data ? (
        <SkeletonList rows={5} label="Loading applications" />
      ) : (
        data && (
          <div className={loading ? "opacity-60" : ""}>
            {data.items.length === 0 ? (
              <EmptyState title={dueOnly ? "No follow-ups due." : "Nothing sent yet."}>
                {dueOnly ? "All caught up." : "Approved emails show up here once they are sent."}
              </EmptyState>
            ) : (
              <div className="overflow-x-auto rounded-xl border border-gray-200 bg-white shadow-sm">
                <table className="w-full min-w-[900px] text-left text-sm">
                  <thead className="bg-gray-50 text-gray-600">
                    <tr>
                      {["Email", "Role / company", "Subject", "Sent", "Follow up", "Status", "Notes"].map(
                        (h) => (
                          <th key={h} scope="col" className="px-3 py-2 font-medium">
                            {h}
                          </th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((item) => (
                      <Row key={item.application.id} item={item} onSaved={load} onError={setError} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Pagination page={page} limit={LIMIT} total={data.total} onChange={setPage} />
          </div>
        )
      )}
      <AppliedOnWebsites />
    </div>
  );
}

// Jobs you applied to on the job's website ("I applied"), or the Instahyre clicker did.
function AppliedOnWebsites() {
  const [jobs, setJobs] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    getJobs("applied", 1, 50)
      .then((d) => setJobs(d.items))
      .catch((e) => setError(e.message));
  }, []);
  if (error) return <ErrorBox error={error} />;
  if (!jobs || jobs.length === 0) return null;
  return (
    <section aria-label="Applied on job websites" className="mt-8">
      <h2 className="mb-3 text-lg font-semibold">Applied on job websites</h2>
      <ul className="space-y-2">
        {jobs.map((job) => (
          <li
            key={job.id}
            className="flex flex-wrap items-center gap-2 rounded-xl border border-gray-200 bg-white p-3 text-sm shadow-sm"
          >
            <Badge tone="green">
              {job.applied_via === "instahyre" ? "applied (Instahyre)" : "I applied"}
            </Badge>
            <span className="font-medium">{job.role || "Unknown role"}</span>
            <span className="text-gray-600">{job.company || "–"}</span>
            <span className="text-xs text-gray-500">
              {sourceName(job.source)}
              {job.applied_at && <> · {formatTime(job.applied_at)}</>}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Row({ item, onSaved, onError }) {
  const app = item.application;
  const [notes, setNotes] = useState(app.notes || "");
  const [saving, setSaving] = useState(false);
  const due =
    app.follow_up_on && new Date(app.follow_up_on) <= new Date() && ["sent", "dry_run"].includes(app.status);

  async function save(changes) {
    setSaving(true);
    try {
      await updateApplication(app.id, changes);
      onSaved();
    } catch (e) {
      onError(e.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <tr className={`border-t ${due ? "bg-amber-50" : ""}`}>
      <td className="px-3 py-2 font-mono text-xs">{app.email}</td>
      <td className="px-3 py-2">
        {item.role || "–"}
        <div className="text-xs text-gray-500">{item.company}</div>
      </td>
      <td className="px-3 py-2 text-xs">{app.subject}</td>
      <td className="px-3 py-2 text-xs">{formatDate(app.sent_at)}</td>
      <td className={`px-3 py-2 text-xs ${due ? "font-semibold text-amber-800" : ""}`}>
        {formatDate(app.follow_up_on)}
        {due ? " (due)" : ""}
      </td>
      <td className="px-3 py-2">
        <div className="flex items-center gap-2">
          <StatusBadge status={app.status} />
          <select
            value=""
            disabled={saving}
            onChange={(e) => e.target.value && save({ status: e.target.value })}
            aria-label={`Change the status of the email to ${app.email}`}
            className="rounded border px-1 py-0.5 text-xs"
          >
            <option value="">change…</option>
            {STATUSES.filter((s) => s !== app.status && s !== "dry_run").map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
      </td>
      <td className="px-3 py-2">
        <div className="flex gap-1">
          <input
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="notes"
            aria-label={`Notes for ${app.email}`}
            className="w-40 rounded border px-1 py-0.5 text-xs"
          />
          <button
            disabled={saving || notes === (app.notes || "")}
            onClick={() => save({ notes })}
            className="rounded border px-2 text-xs disabled:opacity-40"
          >
            {saving ? "…" : "Save"}
          </button>
        </div>
      </td>
    </tr>
  );
}

function formatDate(value) {
  return value ? new Date(value).toLocaleDateString() : "–";
}
