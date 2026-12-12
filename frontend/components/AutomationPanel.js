// The "Automatic mode" box on the Dashboard: on/off switch, Run now, next/last run,
// safety pauses (with Resume buttons) and the latest notifications.
import Button from "@/components/Button";

// SQLite gives times without a timezone, but they are UTC. Add "Z" so the browser
// shows them in YOUR local time.
export function formatTime(value) {
  if (!value) return "—";
  const iso = /Z|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`;
  return new Date(iso).toLocaleString();
}

export default function AutomationPanel({ auto, busy, onToggle, onLinkedIn, onRunNow, onResume }) {
  if (!auto) return null;
  const last = auto.runs[0];
  return (
    <div className="space-y-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center gap-4">
        <h2 className="font-semibold">Automatic mode</h2>
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={auto.enabled}
            disabled={busy === "toggle"}
            onChange={(e) => onToggle(e.target.checked)}
          />
          {auto.enabled ? `ON: every ${auto.interval_hours} h` : "OFF"}
        </label>
        <label
          className="flex cursor-pointer items-center gap-2 text-sm"
          title="Separate from Automatic mode. OFF = LinkedIn is never opened, not even by Run now."
        >
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={auto.linkedin_enabled}
            disabled={busy === "linkedin"}
            onChange={(e) => onLinkedIn(e.target.checked)}
          />
          LinkedIn scraping {auto.linkedin_enabled ? "ON" : "OFF"}
          <span className="text-xs text-gray-500">
            ({auto.linkedin_runs_today}/{auto.linkedin_scrapes_per_day} today)
          </span>
        </label>
        <Button variant="plain" onClick={onRunNow} busy={busy === "runnow"} disabled={auto.running}>
          {auto.running ? "Running..." : "Run now"}
        </Button>
        <span
          className={`rounded px-2 py-0.5 text-xs font-medium ${
            auto.auto_send ? "bg-green-100 text-green-800" : "bg-gray-100 text-gray-700"
          }`}
        >
          AUTO_SEND {auto.auto_send ? "on" : "off"}
        </span>
      </div>

      <Paused
        label="Scraping"
        reason={auto.scrape_paused}
        onResume={() => onResume("scrape")}
        busy={busy === "resume-scrape"}
      />
      <Paused
        label="Sending"
        reason={auto.send_paused}
        onResume={() => onResume("send")}
        busy={busy === "resume-send"}
      />

      <div className="grid gap-1 text-sm md:grid-cols-4">
        <div>
          <span className="text-gray-500">Next run:</span>{" "}
          {auto.enabled ? formatTime(auto.next_run_at) : "off"}
        </div>
        <div title={`LinkedIn: at most ${auto.linkedin_scrapes_per_day} scrapes a day, at random times`}>
          <span className="text-gray-500">Next LinkedIn scrape:</span>{" "}
          {!auto.linkedin_enabled
            ? "LinkedIn off"
            : auto.enabled
              ? auto.next_scrape_at
                ? formatTime(auto.next_scrape_at)
                : "none left today"
              : "off"}
        </div>
        <div>
          <span className="text-gray-500">Last run:</span> {last ? formatTime(last.started_at) : "never"}
        </div>
        <div>
          <span className="text-gray-500">Daily summary:</span>{" "}
          {auto.enabled ? formatTime(auto.next_summary_at) : "off"}
        </div>
      </div>

      {auto.runs.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-gray-500">
              <tr>
                {["Started", "", "Scrape", "Draft", "Replies", "Send"].map((h) => (
                  <th key={h} className="py-1 pr-3 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {auto.runs.map((run) => (
                <RunRow key={run.id} run={run} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {auto.notifications.length > 0 && (
        <div className="text-sm">
          <div className="mb-1 text-gray-500">Latest notifications</div>
          {auto.notifications.slice(0, 5).map((n, i) => (
            <div key={i} className="text-xs">
              <span className="text-gray-400">{formatTime(n.at)}</span> <b>{n.title}</b>: {n.text}{" "}
              <span className="text-gray-400">({n.channel})</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Paused({ label, reason, onResume, busy }) {
  if (!reason) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded border border-red-300 bg-red-50 p-2 text-sm text-red-800">
      <span>
        <b>{label} paused:</b> {reason}
      </span>
      <Button variant="plain" onClick={onResume} busy={busy}>
        Resume {label.toLowerCase()}
      </Button>
    </div>
  );
}

function RunRow({ run }) {
  const r = run.results || {};
  const state = run.ok === null ? "⏳" : run.ok ? "✅" : "❌";
  return (
    <>
      <tr className="border-t align-top">
        <td className="py-1 pr-3 whitespace-nowrap">{formatTime(run.started_at)}</td>
        <td className="py-1 pr-3" title={run.trigger}>
          {state}
        </td>
        <td className="py-1 pr-3">
          {step(r.scrape, (s) => `${s.posts_found} posts, ${s.jobs_created} jobs`)}
        </td>
        <td className="py-1 pr-3">
          {step(r.draft, (s) => `${s.drafted} drafted, ${s.auto_approved} auto, ${s.needs_review} review`)}
        </td>
        <td className="py-1 pr-3">{step(r.replies, (s) => `${s.new_replies} new`)}</td>
        <td className="py-1 pr-3">
          {step(
            r.send,
            (s) => `${s.sent} sent, ${s.followups_sent} follow-ups${s.dry_run ? " (dry run)" : ""}`,
          )}
        </td>
      </tr>
      {run.error && (
        <tr>
          <td colSpan={6} className="pb-1 text-xs text-red-700">
            {run.error}
          </td>
        </tr>
      )}
    </>
  );
}

// One cell: "skipped: why", the error, or the step's numbers.
function step(result, describe) {
  if (!result) return "—";
  if (result.skipped)
    return (
      <span className="text-gray-500" title={result.skipped}>
        skipped
      </span>
    );
  if (result.error && Object.keys(result).length <= 2) return <span className="text-red-700">error</span>;
  return describe(result);
}
