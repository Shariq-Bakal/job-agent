"use client";
import { useCallback, useEffect, useState } from "react";
import AutomationPanel from "@/components/AutomationPanel";
import Button from "@/components/Button";
import { DryRunBadge, ErrorBox, Loading } from "@/components/Feedback";
import SourcesPanel from "@/components/SourcesPanel";
import StatCard from "@/components/StatCard";
import RecentDrafts from "@/components/RecentDrafts";
import UsagePanel from "@/components/UsagePanel";
import {
  getAutomation,
  getDraftBatchStatus,
  getScrapeStatus,
  getRecentDrafts,
  getSendStatus,
  getSourceRuns,
  getStats,
  getUsage,
  resumeAutomation,
  runAutomationNow,
  setAutomationEnabled,
  setLinkedInEnabled,
  startDraftBatch,
  startScrape,
  startSending,
  stopSending,
} from "@/lib/api";

const POLL_MS = 3000;

export default function Dashboard() {
  const [stats, setStats] = useState(null);
  const [scrape, setScrape] = useState(null);
  const [batch, setBatch] = useState(null);
  const [send, setSend] = useState(null);
  const [auto, setAuto] = useState(null);
  const [usage, setUsage] = useState(null);
  const [drafts, setDrafts] = useState(null);
  const [sourceRuns, setSourceRuns] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null); // which button is waiting for the server

  // Load everything the dashboard shows (8 requests in parallel), then store it.
  const refresh = useCallback(
    () =>
      loadAll()
        .then(({ s, sc, b, se, a, u, d, sr }) => {
          setStats(s);
          setScrape(sc);
          setBatch(b);
          setSend(se);
          setAuto(a);
          setUsage(u);
          setDrafts(d);
          setSourceRuns(sr);
          setError(null);
        })
        .catch((e) => setError(e.message)),
    [],
  );

  useEffect(() => {
    refresh(); // state is only set inside the promise callbacks above
  }, [refresh]);

  // Poll every 3 s, but only while something is running in the background.
  const anythingRunning = scrape?.running || batch?.running || send?.running || auto?.running;
  useEffect(() => {
    if (!anythingRunning) return;
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer); // cleanup, like componentWillUnmount
  }, [anythingRunning, refresh]);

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

  if (!stats && !error) return <Loading />;
  const counts = stats?.jobs_by_status || {};

  return (
    <div className="space-y-6">
      {stats && <DryRunBadge dryRun={stats.dry_run} />}
      <ErrorBox error={error} onRetry={refresh} />

      <AutomationPanel
        auto={auto}
        busy={busy}
        onToggle={(on) => run("toggle", () => setAutomationEnabled(on))}
        onLinkedIn={(on) => run("linkedin", () => setLinkedInEnabled(on))}
        onRunNow={() => run("runnow", runAutomationNow)}
        onResume={(what) => run(`resume-${what}`, () => resumeAutomation(what))}
      />

      {stats && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          <StatCard label="New jobs" value={counts.new} />
          <StatCard
            label="Drafted"
            value={(counts.drafted || 0) + (counts.needs_review || 0)}
            hint="waiting for your review"
          />
          <StatCard label="Approved" value={counts.approved} hint="ready to send" />
          <StatCard label="Sent today" value={stats.sent_today} hint={`limit ${stats.daily_limit}`} />
          <StatCard label="Follow-ups due" value={stats.followups_due} />
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-3">
        <Panel title="1. Find jobs on LinkedIn">
          <Button
            onClick={() => run("scrape", startScrape)}
            busy={busy === "scrape"}
            disabled={scrape?.running}
          >
            {scrape?.running ? "Scraping..." : "Start scraping"}
          </Button>
          <ScrapeProgress s={scrape} />
        </Panel>

        <Panel title="2. Draft emails with AI">
          <Button
            onClick={() => run("batch", () => startDraftBatch(10))}
            busy={busy === "batch"}
            disabled={batch?.running || !counts.new}
          >
            {batch?.running ? "Drafting..." : "Draft 10 new jobs"}
          </Button>
          <BatchProgress b={batch} />
        </Panel>

        <Panel title="3. Send approved emails">
          <div className="flex gap-2">
            <Button
              variant="success"
              onClick={() => run("send", startSending)}
              busy={busy === "send"}
              disabled={send?.running || !counts.approved}
            >
              {send?.running ? "Sending..." : "Send approved"}
            </Button>
            {send?.running && (
              <Button variant="danger" onClick={() => run("stop", stopSending)} busy={busy === "stop"}>
                Stop
              </Button>
            )}
          </div>
          <SendProgress s={send} />
        </Panel>
      </div>

      {stats && (
        <SourcesPanel
          today={stats.found_today_by_source}
          lastRuns={sourceRuns}
          applyManually={stats.apply_manually_recent}
        />
      )}

      <RecentDrafts drafts={drafts} />
      <UsagePanel usage={usage} />
    </div>
  );
}

async function loadAll() {
  const [s, sc, b, se, a, u, d, sr] = await Promise.all([
    getStats(),
    getScrapeStatus(),
    getDraftBatchStatus(),
    getSendStatus(),
    getAutomation(),
    getUsage(),
    getRecentDrafts(10),
    getSourceRuns(),
  ]);
  return { s, sc, b, se, a, u, d, sr };
}

function Panel({ title, children }) {
  return (
    <div className="space-y-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h2 className="font-semibold">{title}</h2>
      {children}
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
  if (!s || (!s.running && !s.started_at)) return <p className="text-sm text-gray-500">Not run yet.</p>;
  return (
    <div className="space-y-0.5 text-sm">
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
  if (!b || (!b.running && !b.started_at)) return <p className="text-sm text-gray-500">Not run yet.</p>;
  return (
    <div className="space-y-0.5 text-sm">
      <Line label="Progress" value={`${b.done} / ${b.total}`} />
      <Line label="Drafted / rejected by AI / failed" value={`${b.drafted} / ${b.rejected} / ${b.failed}`} />
      {b.error && <p className="text-red-700">{b.error}</p>}
    </div>
  );
}

function SendProgress({ s }) {
  if (!s) return null;
  return (
    <div className="space-y-0.5 text-sm">
      <Line label="Sent today" value={`${s.sent_today} (remaining ${s.remaining_today})`} />
      {s.running && <Line label="Now sending to" value={s.current_email || "waiting (random delay)..."} />}
      {s.started_at && (
        <Line label="This run" value={`${s.sent} sent, ${s.bounced} bounced, ${s.skipped.length} skipped`} />
      )}
      {s.stopped_reason && <p className="text-orange-700">Stopped: {s.stopped_reason}</p>}
      {s.errors?.map((e, i) => (
        <p key={i} className="text-xs text-red-700">
          {e}
        </p>
      ))}
    </div>
  );
}
