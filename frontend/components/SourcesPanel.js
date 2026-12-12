import Link from "next/link";

// Names shown for each source key the backend uses.
const NAMES = {
  linkedin: "LinkedIn posts",
  manual: "Added by hand",
  greenhouse: "Greenhouse career pages",
  lever: "Lever career pages",
  ashby: "Ashby career pages",
  himalayas: "Himalayas",
  remoteok: "RemoteOK",
  remotive: "Remotive",
  jobicy: "Jobicy",
  weworkremotely: "We Work Remotely",
  job_alerts: "Job-alert emails",
  "alert:naukri": "Naukri alerts",
  "alert:linkedin": "LinkedIn Jobs alerts",
  "alert:instahyre": "Instahyre alerts",
  "alert:wellfound": "Wellfound alerts",
  "alert:cutshort": "Cutshort alerts",
};

// "Jobs found today, by source" + what each website check found last time.
export default function SourcesPanel({ today, lastRuns, applyManually }) {
  const todayRows = Object.entries(today || {});
  const runRows = Object.entries(lastRuns || {}).sort(([a], [b]) => a.localeCompare(b));
  return (
    <div className="space-y-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">Jobs found today, by source</h2>
        <Link href="/jobs?status=apply_manually" className="text-sm text-indigo-700">
          {applyManually || 0} to apply on the website →
        </Link>
      </div>
      {todayRows.length === 0 ? (
        <p className="text-sm text-gray-500">No new jobs yet today.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {todayRows.map(([source, n]) => (
            <span key={source} className="rounded-full bg-gray-100 px-3 py-1 text-sm">
              {NAMES[source] || source}: <b>{n}</b>
            </span>
          ))}
        </div>
      )}
      {runRows.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-gray-600">Last check of each website</summary>
          <table className="mt-2 w-full text-left text-xs">
            <thead className="text-gray-500">
              <tr>
                {[
                  "Source",
                  "When",
                  "Listed",
                  "Already known",
                  "Filtered out",
                  "Duplicates",
                  "Emailed",
                  "Apply manually",
                ].map((h) => (
                  <th key={h} className="py-1 pr-3 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {runRows.map(([source, r]) => (
                <tr key={source} className="border-t">
                  <td className="py-1 pr-3">{NAMES[source] || source}</td>
                  <td className="py-1 pr-3">{r.at ? new Date(r.at).toLocaleString() : "–"}</td>
                  {r.error ? (
                    <td colSpan={6} className="py-1 pr-3 text-red-700">
                      {r.error}
                    </td>
                  ) : (
                    ["found", "known", "rejected", "duplicates", "emailed", "apply_manually"].map((k) => (
                      <td key={k} className="py-1 pr-3">
                        {r[k] ?? "–"}
                      </td>
                    ))
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </div>
  );
}
