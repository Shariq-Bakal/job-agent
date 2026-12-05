"use client";
import { useEffect, useState } from "react";
import { ErrorBox, Loading } from "@/components/Feedback";
import Pagination from "@/components/Pagination";
import StatusBadge from "@/components/StatusBadge";
import { getApplications, updateApplication } from "@/lib/api";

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
      <h1 className="mb-4 text-2xl font-bold">Applications tracker</h1>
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
        <Loading />
      ) : (
        data && (
          <div className={loading ? "opacity-60" : ""}>
            {data.items.length === 0 ? (
              <p className="py-6 text-gray-500">{dueOnly ? "No follow-ups due. 🎉" : "Nothing sent yet."}</p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
                <table className="w-full text-left text-sm">
                  <thead className="bg-gray-50 text-gray-600">
                    <tr>
                      {["Email", "Role / company", "Subject", "Sent", "Follow up", "Status", "Notes"].map(
                        (h) => (
                          <th key={h} className="px-3 py-2 font-medium">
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
    </div>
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
    <tr className={`border-t ${due ? "bg-yellow-50" : ""}`}>
      <td className="px-3 py-2 font-mono text-xs">{app.email}</td>
      <td className="px-3 py-2">
        {item.role || "–"}
        <div className="text-xs text-gray-500">{item.company}</div>
      </td>
      <td className="px-3 py-2 text-xs">{app.subject}</td>
      <td className="px-3 py-2 text-xs">{formatDate(app.sent_at)}</td>
      <td className={`px-3 py-2 text-xs ${due ? "font-semibold text-orange-700" : ""}`}>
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
