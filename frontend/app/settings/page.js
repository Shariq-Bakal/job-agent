"use client";
import { useCallback, useEffect, useState } from "react";
import AutomationPanel from "@/components/AutomationPanel";
import { DryRunBadge, ErrorBox } from "@/components/Feedback";
import InstahyrePanel from "@/components/InstahyrePanel";
import { Card, Info, PageHeader, Skeleton, TextLink } from "@/components/ui";
import { getAutomation, getStats, setLinkedInEnabled } from "@/lib/api";
import useAutoRefresh from "@/lib/useAutoRefresh";

// Switches and limits. The main ON/OFF switch is on Home.
export default function SettingsPage() {
  const [data, setData] = useState(null); // { auto, stats }
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);

  const load = useCallback(
    () =>
      Promise.all([getAutomation(), getStats()])
        .then(([auto, stats]) => {
          setData({ auto, stats });
          setError(null);
        })
        .catch((e) => setError(e.message)),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);
  useAutoRefresh(load, 30_000);

  async function toggleLinkedIn(on) {
    setBusy("linkedin");
    setError(null);
    try {
      await setLinkedInEnabled(on);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Settings">
        Switches and safety limits. Keys and limits themselves live in backend/.env.
      </PageHeader>
      <ErrorBox error={error} onRetry={load} />
      {!data && !error && <Skeleton className="h-48 w-full rounded-2xl" />}
      {data && (
        <>
          <Card title="Safety" description="Limits that protect your Gmail account.">
            <div className="mb-4">
              <DryRunBadge dryRun={data.stats.dry_run} />
            </div>
            <dl className="grid gap-4 text-sm sm:grid-cols-3">
              <Info label="Emails per day (max)" value={data.stats.daily_limit} />
              <Info label="Sent today" value={data.stats.sent_today} />
              <Info label="Left today" value={data.stats.remaining_today} />
            </dl>
          </Card>
          <AutomationPanel auto={data.auto} busy={busy} onLinkedIn={toggleLinkedIn} />
        </>
      )}
      <InstahyrePanel />
      <Card
        title="AI usage and job sources"
        description="Token use per AI model and what each website check found."
      >
        <TextLink href="/stats">Open the stats →</TextLink>
      </Card>
    </div>
  );
}
