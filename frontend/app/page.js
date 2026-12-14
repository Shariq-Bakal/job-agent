"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import AutomationPanel, { PausedAlerts } from "@/components/AutomationPanel";
import InstahyrePanel from "@/components/InstahyrePanel";
import Button from "@/components/Button";
import { DryRunBadge, ErrorBox } from "@/components/Feedback";
import { Badge, Card, Metric, Skeleton } from "@/components/ui";
import { GULF_COUNTRIES } from "@/lib/region";
import {
  getAutomation,
  getDraftBatchStatus,
  getScrapeStatus,
  getSendStatus,
  getStats,
  resumeAutomation,
  runAutomationNow,
  setAutomationEnabled,
  setLinkedInEnabled,
  startDraftBatch,
  startScrape,
  startSending,
  stopSending,
} from "@/lib/api";
import { sourceName } from "@/lib/sources";
import useAutoRefresh from "@/lib/useAutoRefresh";

const REFRESH_MS = 30_000; // always, quietly in the background
const BUSY_REFRESH_MS = 3_000; // while a scrape, draft batch or send is running

export default function Dashboard() {
  const [data, setData] = useState(null); // { stats, scrape, batch, send, auto }
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null); // which button is waiting for the server

  const refresh = useCallback(
    () =>
      loadAll()
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch((e) => setError(e.message)),
    [],
  );

  useEffect(() => {
    refresh(); // state is only set inside the promise callbacks above
  }, [refresh]);

  const running =
    data && (data.scrape.running || data.batch.running || data.send.running || data.auto.running);
  useAutoRefresh(refresh, running ? BUSY_REFRESH_MS : REFRESH_MS);

  async function run(name, action) {
    setBusy(name);
    setError(null);
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  if (!data) {
    return error ? <ErrorBox error={error} onRetry={refresh} /> : <DashboardSkeleton />;
  }
  const { stats, scrape, batch, send, auto } = data;
  const counts = stats.jobs_by_status;
  const toReview = (counts.drafted || 0) + (counts.needs_review || 0);

  return (
    <div className="space-y-5">
      <DryRunBadge dryRun={stats.dry_run} />
      <ErrorBox error={error} onRetry={refresh} />
      <PausedAlerts
        auto={auto}
        busy={busy}
        onResume={(what) => run(`resume-${what}`, () => resumeAutomation(what))}
      />

      <section
        aria-label="Today at a glance"
        className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6"
      >
        <Metric
          label="Needs your review"
          value={toReview}
          tone={toReview ? "amber" : undefined}
          hint="drafts to approve or edit"
          href="/jobs?status=needs_review"
        />
        <Metric
          label="Ready to send"
          value={counts.approved}
          tone={counts.approved ? "green" : undefined}
          hint="approved"
          href="/jobs?status=approved"
        />
        <Metric
          label="Sent today"
          value={stats.sent_today}
          hint={`of ${stats.daily_limit} a day`}
          tone="green"
        />
        <Metric
          label="Interviews"
          value={counts.interview}
          tone={counts.interview ? "green" : undefined}
          hint={`${counts.replied || 0} other replies`}
          href="/replies"
        />
        <Metric
          label="Apply manually"
          value={stats.apply_manually_recent}
          tone={stats.apply_manually_recent ? "amber" : undefined}
          hint="website jobs, last 14 days"
          href="/apply"
        />
        <Metric
          label="Follow-ups due"
          value={stats.followups_due}
          hint="sent with the next run"
          href="/tracker"
        />
      </section>

      <GulfJobs byCountry={stats.gulf_by_country || {}} />

      <AutomationPanel
        auto={auto}
        busy={busy}
        onToggle={(on) => run("toggle", () => setAutomationEnabled(on))}
        onLinkedIn={(on) => run("linkedin", () => setLinkedInEnabled(on))}
        onRunNow={() => run("runnow", runAutomationNow)}
      />

      <InstahyrePanel />

      <div className="grid gap-4 md:grid-cols-3">
        <Card title="1. Find jobs on LinkedIn">
          <Button
            onClick={() => run("scrape", startScrape)}
            busy={busy === "scrape"}
            disabled={scrape.running}
          >
            {scrape.running ? "Scraping..." : "Start scraping"}
          </Button>
          <ScrapeProgress s={scrape} />
        </Card>
        <Card title="2. Draft emails with AI">
          <Button
            onClick={() => run("batch", () => startDraftBatch(10))}
            busy={busy === "batch"}
            disabled={batch.running || !counts.new}
          >
            {batch.running ? "Drafting..." : "Draft 10 new jobs"}
          </Button>
          <BatchProgress b={batch} />
        </Card>
        <Card title="3. Send approved emails">
          <div className="flex gap-2">
            <Button
              variant="success"
              onClick={() => run("send", startSending)}
              busy={busy === "send"}
              disabled={send.running || !counts.approved}
            >
              {send.running ? "Sending..." : "Send approved"}
            </Button>
            {send.running && (
              <Button variant="danger" onClick={() => run("stop", stopSending)} busy={busy === "stop"}>
                Stop
              </Button>
            )}
          </div>
          <SendProgress s={send} />
        </Card>
      </div>

      <Card
        title="Found today"
        action={
          <Link href="/stats" className="text-sm text-blue-700 hover:underline">
            All stats →
          </Link>
        }
      >
        {Object.keys(stats.found_today_by_source).length === 0 ? (
          <p className="text-sm text-gray-500">No new jobs yet today.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {Object.entries(stats.found_today_by_source).map(([source, n]) => (
              <Badge key={source} tone="grey">
                {sourceName(source)}: <b className="ml-1">{n}</b>
              </Badge>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

async function loadAll() {
  const [stats, scrape, batch, send, auto] = await Promise.all([
    getStats(),
    getScrapeStatus(),
    getDraftBatchStatus(),
    getSendStatus(),
    getAutomation(),
  ]);
  return { stats, scrape, batch, send, auto };
}

function DashboardSkeleton() {
  return (
    <div role="status" aria-label="Loading the Dashboard" className="space-y-5">
      <Skeleton className="h-14 w-full rounded-xl" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="h-24 rounded-xl" />
        ))}
      </div>
      <Skeleton className="h-40 w-full rounded-xl" />
    </div>
  );
}

function Line({ label, value }) {
  return (
    <div>
      <span className="text-gray-500">{label}:</span> {value}
    </div>
  );
}

function ScrapeProgress({ s }) {
  if (!s.running && !s.started_at) return <p className="mt-2 text-sm text-gray-500">Not run yet.</p>;
  return (
    <div className="mt-2 space-y-0.5 text-sm">
      {s.running && <Line label="Searching" value={s.current_search || "starting..."} />}
      <Line label="Searches" value={`${s.searches_done} / ${s.searches_total}`} />
      <Line label="Posts found" value={s.posts_found} />
      <Line label="Jobs created" value={s.jobs_created} />
      <Line label="Rejected / duplicates" value={`${s.rejected} / ${s.duplicates}`} />
      {s.error && <p className="text-red-700">{s.error}</p>}
    </div>
  );
}

function BatchProgress({ b }) {
  if (!b.running && !b.started_at) return <p className="mt-2 text-sm text-gray-500">Not run yet.</p>;
  return (
    <div className="mt-2 space-y-0.5 text-sm">
      <Line label="Progress" value={`${b.done} / ${b.total}`} />
      <Line label="Drafted / rejected by AI / failed" value={`${b.drafted} / ${b.rejected} / ${b.failed}`} />
      {b.error && <p className="text-red-700">{b.error}</p>}
    </div>
  );
}

function SendProgress({ s }) {
  return (
    <div className="mt-2 space-y-0.5 text-sm">
      <Line label="Sent today" value={`${s.sent_today} (remaining ${s.remaining_today})`} />
      {s.running && <Line label="Now sending to" value={s.current_email || "waiting (random delay)..."} />}
      {s.started_at && (
        <Line label="This run" value={`${s.sent} sent, ${s.bounced} bounced, ${s.skipped.length} skipped`} />
      )}
      {s.stopped_reason && <p className="text-amber-800">Stopped: {s.stopped_reason}</p>}
      {s.errors?.map((e, i) => (
        <p key={i} className="text-xs text-red-700">
          {e}
        </p>
      ))}
    </div>
  );
}

// Gulf mode: jobs in the UAE, Saudi Arabia and Qatar that passed the filters, per country.
function GulfJobs({ byCountry }) {
  const total = Object.values(byCountry).reduce((sum, n) => sum + n, 0);
  return (
    <section aria-label="Gulf jobs" className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <Metric label="Gulf jobs" value={total} hint="UAE, Saudi Arabia, Qatar" href="/jobs?region=gulf" />
      {GULF_COUNTRIES.map((country) => (
        <Metric
          key={country}
          label={country}
          value={byCountry[country] || 0}
          hint="Tier 1 developer jobs first"
          href={`/jobs?country=${encodeURIComponent(country)}`}
        />
      ))}
    </section>
  );
}
