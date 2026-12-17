// What each website check found the last time it ran (Stats page).
import { Card } from "@/components/ui";
import { formatTime } from "@/lib/dates";
import { sourceName } from "@/lib/sources";

const COLUMNS = [
  ["found", "Listed"],
  ["known", "Already known"],
  ["rejected", "Filtered out"],
  ["duplicates", "Duplicates"],
  ["emailed", "Emailed"],
  ["apply_manually", "Apply manually"],
];

export default function SourcesPanel({ lastRuns }) {
  const rows = Object.entries(lastRuns || {}).sort(([a], [b]) => a.localeCompare(b));
  return (
    <Card title="Last check of each website">
      {rows.length === 0 ? (
        <p className="text-sm text-muted">No website has been checked yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead className="text-muted">
              <tr>
                {["Source", "When", ...COLUMNS.map(([, h]) => h)].map((h) => (
                  <th key={h} scope="col" className="py-1 pr-3 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(([source, r]) => (
                <tr key={source} className="border-t border-line">
                  <td className="py-1 pr-3">{sourceName(source)}</td>
                  <td className="py-1 pr-3 whitespace-nowrap">{formatTime(r.at)}</td>
                  {r.error ? (
                    <td colSpan={COLUMNS.length} className="py-1 pr-3 text-danger">
                      {r.error}
                    </td>
                  ) : (
                    COLUMNS.map(([k]) => (
                      <td key={k} className="py-1 pr-3 tabular-nums">
                        {r[k] ?? "–"}
                      </td>
                    ))
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
