// Automatic mode. Home shows <AutomationSwitch> (ON/OFF, last and next run, Run now);
// Settings shows <AutomationPanel> (LinkedIn switch, recent runs, notifications).
import Button from "@/components/Button";
import { Badge, Card, Info, Switch } from "@/components/ui";
import { formatTime } from "@/lib/dates";
import { shortError } from "@/lib/errors";

export { Info, Switch }; // older imports

export function AutomationSwitch({ auto, busy, onToggle, onRunNow }) {
  const last = auto.runs[0];
  return (
    <Card label="Automatic mode" className="border-brand/30">
      <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <Switch
            size="lg"
            label={auto.enabled ? "Automatic mode is ON" : "Automatic mode is OFF"}
            checked={auto.enabled}
            disabled={busy === "toggle"}
            onChange={onToggle}
          />
          <p className="text-sm text-muted">
            {auto.enabled
              ? `Every ${auto.interval_hours} hours it finds jobs, writes drafts, checks replies and sends.`
              : "Nothing runs by itself. Turn it on, or use Run now."}
          </p>
        </div>
        <Button
          onClick={onRunNow}
          busy={busy === "runnow" || auto.running}
          busyText="Running..."
          className="sm:min-w-32"
        >
          Run now
        </Button>
      </div>
      <dl className="mt-5 grid grid-cols-2 gap-4 border-t border-line pt-4">
        <Info label="Last run" value={last ? formatTime(last.started_at) : "Never"} />
        <Info label="Next run" value={auto.enabled ? formatTime(auto.next_run_at) : "Off"} />
      </dl>
    </Card>
  );
}

export default function AutomationPanel({ auto, busy, onLinkedIn }) {
  if (!auto) return null;
  const nextScrape = !auto.linkedin_enabled
    ? "LinkedIn is off"
    : !auto.enabled
      ? "Automatic mode is off"
      : auto.next_scrape_at
        ? formatTime(auto.next_scrape_at)
        : "None left today";
  return (
    <Card title="Automatic mode" description="What the automatic runs do, and what they did lately.">
      <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
        <Switch
          label={`LinkedIn scraping ${auto.linkedin_enabled ? "ON" : "OFF"} (${auto.linkedin_runs_today}/${auto.linkedin_scrapes_per_day} today)`}
          title="Separate from Automatic mode. OFF = LinkedIn is never opened, not even by Run now."
          checked={auto.linkedin_enabled}
          disabled={busy === "linkedin"}
          onChange={onLinkedIn}
        />
        <Badge tone={auto.auto_send ? "green" : "grey"}>
          {auto.auto_send ? "Good emails are sent by themselves" : "Every email waits for your approval"}
        </Badge>
      </div>

      <dl className="mt-5 grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <Info label="Status" value={auto.enabled ? `ON, every ${auto.interval_hours} h` : "OFF"} />
        <Info label="Next run" value={auto.enabled ? formatTime(auto.next_run_at) : "Off"} />
        <Info label="Next LinkedIn scrape" value={nextScrape} />
        <Info label="Daily summary" value={auto.enabled ? formatTime(auto.next_summary_at) : "Off"} />
      </dl>

      {auto.runs.length > 0 && (
        <details className="mt-5 text-sm">
          <summary className="cursor-pointer font-medium text-ink">Recent runs</summary>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead className="text-muted">
                <tr>
                  {["Started", "Result", "Find jobs", "Drafts", "Replies", "Send"].map((h) => (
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
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer font-medium text-ink">Latest notifications</summary>
          <ul className="mt-2 space-y-1">
            {auto.notifications.slice(0, 5).map((n, i) => (
              <li key={i} className="text-xs">
                <span className="text-muted">{formatTime(n.at)}</span> <b>{n.title}</b>: {shortError(n.text)}{" "}
                <span className="text-muted">({n.channel})</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  );
}

// Red boxes at the top of Home when scraping or sending was paused for safety.
export function PausedAlerts({ auto, busy, onResume }) {
  if (!auto) return null;
  const paused = [
    ["Finding jobs", "scrape", auto.scrape_paused],
    ["Sending", "send", auto.send_paused],
  ].filter(([, , reason]) => reason);
  return paused.map(([label, what, reason]) => (
    <div
      key={what}
      role="alert"
      className="fade-in flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-danger/30 bg-danger-light p-4 text-sm text-danger"
    >
      <span>
        <b>{label} is paused:</b> <span className="text-ink">{reason}</span>
      </span>
      <Button
        variant="secondary"
        onClick={() => onResume(what)}
        busy={busy === `resume-${what}`}
        busyText="Resuming..."
      >
        Resume {what === "scrape" ? "scraping" : "sending"}
      </Button>
    </div>
  ));
}

function RunRow({ run }) {
  const r = run.results || {};
  const state =
    run.ok === null ? (
      <Badge tone="amber">Running</Badge>
    ) : run.ok ? (
      <Badge tone="green">OK</Badge>
    ) : (
      <Badge tone="red">Failed</Badge>
    );
  return (
    <>
      <tr className="border-t border-line align-top">
        <td className="py-1.5 pr-3 whitespace-nowrap">{formatTime(run.started_at)}</td>
        <td className="py-1.5 pr-3" title={run.trigger}>
          {state}
        </td>
        <td className="py-1.5 pr-3">
          {step(r.scrape, (s) => `${s.posts_found} posts, ${s.jobs_created} jobs`)}
        </td>
        <td className="py-1.5 pr-3">
          {step(
            r.draft,
            (s) => `${s.drafted} written, ${s.auto_approved} approved, ${s.needs_review} to review`,
          )}
        </td>
        <td className="py-1.5 pr-3">{step(r.replies, (s) => `${s.new_replies} new`)}</td>
        <td className="py-1.5 pr-3">
          {step(
            r.send,
            (s) => `${s.sent} sent, ${s.followups_sent} follow-ups${s.dry_run ? " (test only)" : ""}`,
          )}
        </td>
      </tr>
      {run.error && (
        <tr>
          <td colSpan={6} className="pb-1.5 text-xs text-danger">
            {shortError(run.error)}
          </td>
        </tr>
      )}
    </>
  );
}

// One cell: "skipped", "error", or the step's numbers.
function step(result, describe) {
  if (!result) return "—";
  if (result.skipped)
    return (
      <span className="text-muted" title={result.skipped}>
        Skipped
      </span>
    );
  if (result.error && Object.keys(result).length <= 2)
    return (
      <span className="text-danger" title={result.error}>
        Error
      </span>
    );
  return describe(result);
}
