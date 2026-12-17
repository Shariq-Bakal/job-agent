"use client";
import { useCallback, useEffect, useState } from "react";
import { AutomationSwitch, PausedAlerts } from "@/components/AutomationPanel";
import { DryRunBadge, ErrorBox } from "@/components/Feedback";
import ManualSteps from "@/components/ManualSteps";
import { Metric, PageHeader, Skeleton, TextLink } from "@/components/ui";
import {
  getAutomation,
  getDraftBatchStatus,
  getScrapeStatus,
  getSendStatus,
  getStats,
  resumeAutomation,
  runAutomationNow,
  setAutomationEnabled,
} from "@/lib/api";
import { GULF_COUNTRIES } from "@/lib/region";
import useAutoRefresh from "@/lib/useAutoRefresh";

const REFRESH_MS = 30_000; // always, quietly in the background
const BUSY_REFRESH_MS = 3_000; // while a scrape, draft batch or send is running

export default function Home() {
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
    return (
      <>
        <PageHeader title="Home">Today at a glance.</PageHeader>
        {error ? <ErrorBox error={error} onRetry={refresh} /> : <HomeSkeleton />}
      </>
    );
  }
  const { stats, auto } = data;
  const counts = stats.jobs_by_status;
  const toReview = (counts.drafted || 0) + (counts.needs_review || 0);
  const foundToday = Object.values(stats.found_today_by_source).reduce((sum, n) => sum + n, 0);
  const replies = (counts.replied || 0) + (counts.interview || 0);

  return (
    <div className="space-y-6">
      <PageHeader title="Home" action={<DryRunBadge dryRun={stats.dry_run} />}>
        Today at a glance.
      </PageHeader>
      <ErrorBox error={error} onRetry={refresh} />
      <PausedAlerts
        auto={auto}
        busy={busy}
        onResume={(what) => run(`resume-${what}`, () => resumeAutomation(what))}
      />

      <AutomationSwitch
        auto={auto}
        busy={busy}
        onToggle={(on) => run("toggle", () => setAutomationEnabled(on))}
        onRunNow={() => run("runnow", runAutomationNow)}
      />

      <section aria-label="Today at a glance" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Metric
          label="Emails sent today"
          value={`${stats.sent_today}/${stats.daily_limit}`}
          tone={stats.sent_today ? "green" : undefined}
          hint={`${stats.remaining_today} left today`}
          href="/tracker"
        />
        <Metric
          label="Jobs found"
          value={foundToday}
          hint={`today · ${stats.total_jobs} in total`}
          href="/jobs"
        />
        <Metric
          label="Waiting for review"
          value={toReview}
          tone={toReview ? "amber" : undefined}
          hint={toReview ? "drafts to check" : "all done"}
          href="/drafts"
        />
        <Metric
          label="Replies"
          value={replies}
          tone={replies ? "green" : undefined}
          hint={counts.interview === 1 ? "1 interview" : `${counts.interview || 0} interviews`}
          href="/replies"
        />
      </section>

      <MoreNumbers stats={stats} />

      <ManualSteps data={data} busy={busy} run={run} />
    </div>
  );
}

// Smaller links under the big cards: website jobs, follow-ups and Gulf jobs per country.
function MoreNumbers({ stats }) {
  const gulf = stats.gulf_by_country || {};
  const gulfTotal = Object.values(gulf).reduce((sum, n) => sum + n, 0);
  return (
    <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
      <TextLink href="/apply">Apply on website: {stats.apply_manually_recent}</TextLink>
      <TextLink href="/tracker">Follow-ups due: {stats.followups_due}</TextLink>
      <nav aria-label="Gulf jobs" className="flex flex-wrap gap-x-4 gap-y-2">
        <TextLink href="/jobs?region=gulf">Gulf jobs: {gulfTotal}</TextLink>
        {GULF_COUNTRIES.map((country) => (
          <TextLink key={country} href={`/jobs?country=${encodeURIComponent(country)}`}>
            {country}: {gulf[country] || 0}
          </TextLink>
        ))}
      </nav>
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

function HomeSkeleton() {
  return (
    <div role="status" aria-label="Loading Home" className="space-y-6">
      <Skeleton className="h-36 w-full rounded-2xl" />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <Skeleton key={i} className="h-32 rounded-2xl" />
        ))}
      </div>
      <Skeleton className="h-48 w-full rounded-2xl" />
    </div>
  );
}
