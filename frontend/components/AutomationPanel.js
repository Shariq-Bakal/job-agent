// The "Automatic mode" card: on/off switches, Run now, next/last run, recent runs and
// the latest notifications. The pause alerts are shown at the top of the Dashboard.
import Button from "@/components/Button";
import { Badge, Card } from "@/components/ui";
import { formatTime } from "@/lib/dates";

export default function AutomationPanel({ auto, busy, onToggle, onLinkedIn, onRunNow }) {
  if (!auto) return null;
  const last = auto.runs[0];
  const nextScrape = !auto.linkedin_enabled
    ? "LinkedIn off"
    : !auto.enabled
      ? "off"
      : auto.next_scrape_at
        ? formatTime(auto.next_scrape_at)
        : "none left today";
  return (
    <Card
      title="Automatic mode"
      action={
        <Button variant="plain" onClick={onRunNow} busy={busy === "runnow"} disabled={auto.running}>
          {auto.running ? "Running..." : "Run now"}
        </Button>
      }
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <Switch
          label={auto.enabled ? `ON: every ${auto.interval_hours} h` : "Automatic mode OFF"}
          checked={auto.enabled}
          disabled={busy === "toggle"}
          onChange={onToggle}
        />
        <Switch
          label={`LinkedIn scraping ${auto.linkedin_enabled ? "ON" : "OFF"} (${auto.linkedin_runs_today}/${auto.linkedin_scrapes_per_day} today)`}
          title="Separate from Automatic mode. OFF = LinkedIn is never opened, not even by Run now."
          checked={auto.linkedin_enabled}
          disabled={busy === "linkedin"}
          onChange={onLinkedIn}
        />
        <Badge tone={auto.auto_send ? "green" : "grey"}>AUTO_SEND {auto.auto_send ? "on" : "off"}</Badge>
      </div>

      <dl className="mt-4 grid gap-x-4 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <Info label="Next run" value={auto.enabled ? formatTime(auto.next_run_at) : "off"} />
        <Info label="Next LinkedIn scrape" value={nextScrape} />
        <Info label="Last run" value={last ? formatTime(last.started_at) : "never"} />
        <Info label="Daily summary" value={auto.enabled ? formatTime(auto.next_summary_at) : "off"} />
      </dl>

      {auto.runs.length > 0 && (
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer font-medium text-gray-700">Recent runs</summary>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead className="text-gray-500">
                <tr>
                  {["Started", "Result", "Scrape", "Draft", "Replies", "Send"].map((h) => (
                    <th key={h} scope="col" className="py-1 pr-3 font-medium">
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
        </details>
      )}

      {auto.notifications.length > 0 && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer font-medium text-gray-700">Latest notifications</summary>
          <ul className="mt-2 space-y-1">
            {auto.notifications.slice(0, 5).map((n, i) => (
              <li key={i} className="text-xs">
                <span className="text-gray-500">{formatTime(n.at)}</span> <b>{n.title}</b>: {n.text}{" "}
                <span className="text-gray-400">({n.channel})</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  );
}

export function Switch({ label, checked, disabled, onChange, title }) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-sm" title={title}>
      <input
        type="checkbox"
        role="switch"
        className="h-4 w-4 accent-blue-600"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      {label}
    </label>
  );
}

export function Info({ label, value }) {
  return (
    <div>
      <dt className="text-gray-500">{label}</dt>
      <dd className="font-medium text-gray-900">{value}</dd>
    </div>
  );
}

// Red cards at the top of the Dashboard when scraping or sending was paused for safety.
export function PausedAlerts({ auto, busy, onResume }) {
  if (!auto) return null;
  const paused = [
    ["Scraping", "scrape", auto.scrape_paused],
    ["Sending", "send", auto.send_paused],
  ].filter(([, , reason]) => reason);
  return paused.map(([label, what, reason]) => (
    <div
      key={what}
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-300 bg-red-50 p-3 text-sm text-red-800"
    >
      <span>
        <b>{label} paused:</b> {reason}
      </span>
      <Button variant="plain" onClick={() => onResume(what)} busy={busy === `resume-${what}`}>
        Resume {label.toLowerCase()}
      </Button>
    </div>
  ));
}

function RunRow({ run }) {
  const r = run.results || {};
  const state =
    run.ok === null ? (
      <Badge tone="amber">running</Badge>
    ) : run.ok ? (
      <Badge tone="green">ok</Badge>
    ) : (
      <Badge tone="red">failed</Badge>
    );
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
