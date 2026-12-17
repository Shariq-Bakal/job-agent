// Home: the three steps by hand (find jobs, write drafts, send), each with its progress.
// Automatic mode does the same by itself; these buttons are for "right now".
import Button from "@/components/Button";
import { Card } from "@/components/ui";
import { startDraftBatch, startScrape, startSending, stopSending } from "@/lib/api";
import { shortError } from "@/lib/errors";

export default function ManualSteps({ data, busy, run }) {
  const { stats, scrape, batch, send } = data;
  const counts = stats.jobs_by_status;
  return (
    <Card title="Do it yourself" description="Run one step right now, without waiting for the automatic run.">
      <ol className="divide-y divide-line">
        <Step number={1} title="Find new jobs on LinkedIn" progress={<ScrapeProgress s={scrape} />}>
          <Button
            variant="secondary"
            onClick={() => run("scrape", startScrape)}
            busy={busy === "scrape" || scrape.running}
            busyText={scrape.running ? "Finding jobs..." : "Starting..."}
          >
            Start scraping
          </Button>
        </Step>
        <Step
          number={2}
          title="Write emails with AI"
          progress={<BatchProgress b={batch} newJobs={counts.new || 0} />}
        >
          <Button
            variant="secondary"
            onClick={() => run("batch", () => startDraftBatch(10))}
            busy={busy === "batch" || batch.running}
            busyText={batch.running ? "Writing drafts..." : "Starting..."}
            disabled={!counts.new}
          >
            Draft 10 new jobs
          </Button>
        </Step>
        <Step
          number={3}
          title="Send approved emails"
          progress={<SendProgress s={send} approved={counts.approved || 0} />}
        >
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              onClick={() => run("send", startSending)}
              busy={busy === "send" || send.running}
              busyText={send.running ? "Sending..." : "Starting..."}
              disabled={!counts.approved}
            >
              Send approved
            </Button>
            {send.running && (
              <Button
                variant="danger"
                onClick={() => run("stop", stopSending)}
                busy={busy === "stop"}
                busyText="Stopping..."
              >
                Stop
              </Button>
            )}
          </div>
        </Step>
      </ol>
    </Card>
  );
}

function Step({ number, title, progress, children }) {
  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex gap-3">
        <span
          aria-hidden="true"
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-light text-sm font-bold text-brand-dark"
        >
          {number}
        </span>
        <div>
          <p className="font-medium text-ink">{title}</p>
          <div className="text-sm text-muted">{progress}</div>
        </div>
      </div>
      <div className="sm:shrink-0">{children}</div>
    </li>
  );
}

function ErrorLine({ text }) {
  return text ? <p className="text-danger">{shortError(text)}</p> : null;
}

function ScrapeProgress({ s }) {
  if (!s.running && !s.started_at) return <p>Not run yet.</p>;
  return (
    <>
      <p>
        {s.running ? `Searching "${s.current_search || "..."}" · ` : ""}
        {s.searches_done}/{s.searches_total} searches · {s.posts_found} posts · {s.jobs_created} new jobs
      </p>
      <ErrorLine text={s.error} />
    </>
  );
}

function BatchProgress({ b, newJobs }) {
  if (!b.running && !b.started_at)
    return <p>{newJobs ? `${newJobs} new jobs waiting.` : "No new jobs to draft."}</p>;
  return (
    <>
      <p>
        {b.done}/{b.total} done · {b.drafted} written · {b.rejected} not a match · {b.failed} failed
      </p>
      <ErrorLine text={b.error} />
    </>
  );
}

function SendProgress({ s, approved }) {
  return (
    <>
      <p>
        {s.running
          ? `Now sending to ${s.current_email || "... (waiting a random gap)"}`
          : `${approved} approved, ready to send · ${s.remaining_today} left today`}
      </p>
      {s.started_at && (
        <p>
          Last send: {s.sent} sent, {s.bounced} bounced, {s.skipped.length} skipped
        </p>
      )}
      {s.stopped_reason && <p className="text-warn">Stopped: {s.stopped_reason}</p>}
      {s.errors?.map((e, i) => (
        <ErrorLine key={i} text={e} />
      ))}
    </>
  );
}
