"use client";
// The Instahyre "Interested" clicker: ON/OFF (OFF by default), DRY-RUN (on by default),
// today's count, the 7-day safety pause and the last actions. See backend/app/instahyre.py.
import { useCallback, useEffect, useState } from "react";
import Button from "@/components/Button";
import { ErrorBox } from "@/components/Feedback";
import { Badge, Card, Info, Skeleton, Switch } from "@/components/ui";
import {
  getInstahyre,
  resumeInstahyre,
  setInstahyreDryRun,
  setInstahyreEnabled,
  startInstahyreDryRun,
} from "@/lib/api";
import { formatTime } from "@/lib/dates";
import useAutoRefresh from "@/lib/useAutoRefresh";

const REAL_CLICKS_WARNING =
  "Turn DRY-RUN off? The clicker will then REALLY click Interested on Instahyre (max 10 a day).";

export default function InstahyrePanel() {
  const [state, setState] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);

  const load = useCallback(
    () =>
      getInstahyre()
        .then((s) => {
          setState(s);
          setError(null);
        })
        .catch((e) => setError(e.message)),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);
  useAutoRefresh(load, state?.running ? 3_000 : 30_000);

  async function act(name, action) {
    setBusy(name);
    setError(null);
    try {
      const next = await action();
      if (next && "enabled" in next) setState(next);
      else await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  if (!state) {
    if (error) return <ErrorBox error={error} onRetry={load} />;
    return <Skeleton className="h-40 w-full rounded-2xl" />;
  }
  const today = state.dry_run
    ? `${state.would_click_today} would-click (dry run) · ${state.clicks_today}/${state.max_per_day} real`
    : `${state.clicks_today}/${state.max_per_day} clicks`;

  return (
    <Card
      title="Instahyre clicker"
      tone={state.paused ? "red" : undefined}
      action={
        <Button
          variant="secondary"
          onClick={() => act("dryrun", startInstahyreDryRun)}
          busy={busy === "dryrun" || state.running}
          busyText="Running..."
        >
          Dry run now
        </Button>
      }
    >
      <ErrorBox error={error} onRetry={load} />
      {state.paused && (
        <div
          role="alert"
          className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-danger/30 bg-danger-light p-3 text-sm text-danger"
        >
          <span>
            <b>Instahyre clicker stopped:</b> {state.paused}
          </span>
          <Button
            variant="secondary"
            onClick={() => act("resume", resumeInstahyre)}
            busy={busy === "resume"}
            busyText="Resuming..."
          >
            Resume now
          </Button>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <Switch
          label={`Instahyre clicker ${state.enabled ? "ON" : "OFF"}`}
          title="OFF = Instahyre is never opened by the schedule"
          checked={state.enabled}
          disabled={busy === "enabled"}
          onChange={(on) => act("enabled", () => setInstahyreEnabled(on))}
        />
        <Switch
          label="DRY-RUN: only log what it would click"
          checked={state.dry_run}
          disabled={busy === "dry"}
          onChange={(on) => {
            if (on || window.confirm(REAL_CLICKS_WARNING)) act("dry", () => setInstahyreDryRun(on));
          }}
        />
        <Badge tone={state.dry_run ? "grey" : "amber"}>{state.dry_run ? "DRY RUN" : "REAL CLICKS"}</Badge>
      </div>
      <dl className="mt-4 grid gap-x-4 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <Info label="Today" value={today} />
        <Info
          label="Next run"
          value={
            !state.enabled ? "off" : state.next_run_at ? formatTime(state.next_run_at) : "none left today"
          }
        />
        <Info label={`Waiting jobs (score ≥ ${state.min_score})`} value={state.eligible} />
        <Info label="Hours" value={`${state.hours}, 1 run a day`} />
      </dl>
      {state.log.length > 0 && (
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer font-medium text-ink">Last actions</summary>
          <ul className="mt-2 space-y-1">
            {state.log.map((entry, i) => (
              <li key={`${entry.at}-${i}`} className="text-ink">
                <span className="text-muted">{formatTime(entry.at)}</span> · {entry.action}
                {entry.role && ` · ${entry.role}`}
                {entry.company && ` at ${entry.company}`}
                {entry.detail && ` · ${entry.detail}`}
                {entry.screenshot && <span className="font-mono text-xs"> · {entry.screenshot}</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  );
}
