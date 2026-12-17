"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import Button from "@/components/Button";
import { ErrorBox } from "@/components/Feedback";
import GulfBadge from "@/components/GulfBadge";
import JobTags from "@/components/JobTags";
import Pagination from "@/components/Pagination";
import { useToast } from "@/components/Toast";
import { Badge, ChoiceGroup, EmptyState, PageHeader, Select, SkeletonList, TextLink } from "@/components/ui";
import { getCoverNote, getManualJobs, updateJob } from "@/lib/api";
import { isToday, postedLabel } from "@/lib/dates";
import { REGIONS } from "@/lib/region";
import { SOURCE_GROUPS, sourceName } from "@/lib/sources";
import { scoreTone } from "@/lib/status";

// Website jobs without a recruiter email: you apply on the site yourself, then click
// "I applied" (or "Skip"). Older jobs are only hidden by the filter, never deleted.
const RANGES = [
  { value: 1, label: "Last 24 hours" },
  { value: 7, label: "7 days" },
  { value: 14, label: "14 days" },
  { value: null, label: "All" },
];
const SORTS = [
  { value: "newest", label: "Newest first" },
  { value: "score", label: "Best match first" },
];
const LIMIT = 20;

export default function ApplyManuallyPage() {
  const [days, setDays] = useState(14);
  const [sort, setSort] = useState("newest");
  const [source, setSource] = useState("");
  const [region, setRegion] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data }
  const [error, setError] = useState(null);
  const [hidden, setHidden] = useState(() => new Set()); // ids marked applied / skipped just now
  const [reloadKey, setReloadKey] = useState(0);
  const toast = useToast();
  const key = `${days}|${sort}|${source}|${region}|${page}|${reloadKey}`;

  useEffect(() => {
    let cancelled = false;
    getManualJobs(days, page, LIMIT, { sort, source, region })
      .then((data) => {
        if (cancelled) return;
        setResult({ key, data });
        setHidden(new Set());
        setError(null);
      })
      .catch((e) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [days, sort, source, region, page, key]);

  const choose = (setter) => (value) => {
    setter(value);
    setPage(1);
  };

  const hide = (id, on) =>
    setHidden((old) => {
      const next = new Set(old);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  // Optimistic: the job leaves the list at once; if the server says no, it comes back.
  const mark = useCallback(
    async (job, status) => {
      hide(job.id, true);
      setError(null);
      try {
        await updateJob(job.id, { status });
        toast(status === "applied" ? "Marked as applied." : "Skipped.", {
          label: "Undo",
          onClick: () =>
            updateJob(job.id, { status: "apply_manually" })
              .then(() => hide(job.id, false))
              .catch((e) => setError(e.message)),
        });
      } catch (e) {
        hide(job.id, false);
        setError(e.message);
      }
    },
    [toast],
  );

  const data = result?.data;
  const loading = !error && result?.key !== key;
  const items = data?.items.filter((job) => !hidden.has(job.id)) || [];

  return (
    <div className="space-y-4">
      <PageHeader title="Apply on website" action={<TextLink href="/jobs">← All jobs</TextLink>}>
        Jobs with no recruiter email. Open the job, apply on the website (copy the cover note if the form asks
        for one), then click <b>I applied</b>.
      </PageHeader>
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <ChoiceGroup label="Posted within" options={RANGES} value={days} onChange={choose(setDays)} />
        <div className="flex flex-wrap gap-3">
          <Select label="Where" value={region} onChange={choose(setRegion)} options={REGIONS} />
          <Select label="From" value={source} onChange={choose(setSource)} options={SOURCE_GROUPS} />
          <Select label="Sort" value={sort} onChange={choose(setSort)} options={SORTS} />
        </div>
      </div>
      <ErrorBox error={error} onRetry={() => setReloadKey((k) => k + 1)} />
      {!data && loading && <SkeletonList rows={4} label="Loading jobs" />}
      {data && items.length === 0 && (
        <EmptyState title="Nothing to apply to here.">
          {days ? "Try a longer time range or another source." : "New website jobs show up here."}
        </EmptyState>
      )}
      {items.length > 0 && (
        <ul className={`space-y-3 transition-opacity ${loading ? "opacity-60" : ""}`}>
          {items.map((job) => (
            <ManualJob key={job.id} job={job} onMark={mark} onError={setError} />
          ))}
        </ul>
      )}
      {data && <Pagination page={page} total={data.total} limit={LIMIT} onChange={setPage} />}
    </div>
  );
}

function ManualJob({ job, onMark, onError }) {
  const [copied, setCopied] = useState(false);

  async function copyNote() {
    try {
      const { text } = await getCoverNote(job.id);
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch (e) {
      onError(e.message || "Could not copy the cover note");
    }
  }

  return (
    <li className="rounded-2xl border border-line bg-surface p-4 shadow-sm">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Link href={`/jobs/${job.id}`} className="font-semibold text-ink hover:underline">
              {job.role || "Unknown role"}
            </Link>
            {job.match_score != null && (
              <Badge
                tone={scoreTone(job.match_score)}
                title="How well it matches your stack, years and places"
              >
                {job.match_score}% match
              </Badge>
            )}
            <GulfBadge job={job} />
            {job.posted_at && isToday(job.posted_at) && <Badge tone="green">New today</Badge>}
            {!job.posted_at && <Badge tone="grey">Date unknown</Badge>}
            <JobTags tags={job.tags} />
          </div>
          <p className="text-sm text-muted">
            {job.company || "–"} · {job.location || "location not given"}
          </p>
          <p className="text-xs text-muted">
            {sourceName(job.source)}
            {job.posted_at && <> · posted {postedLabel(job.posted_at)}</>}
            {job.technology && <> · {job.technology}</>}
          </p>
        </div>
        <div className="grid shrink-0 grid-cols-2 gap-2 sm:flex sm:flex-wrap">
          {job.apply_url && (
            <a
              href={job.apply_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-9 items-center justify-center rounded-lg border border-line bg-surface px-4 py-2 text-sm font-semibold text-ink hover:bg-brand-light focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
            >
              Open job ↗<span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
          <Button variant="secondary" onClick={copyNote} busyText="Copying...">
            {copied ? "Copied ✓" : "Copy cover note"}
          </Button>
          <Button onClick={() => onMark(job, "applied")} busyText="Saving...">
            I applied
          </Button>
          <Button variant="secondary" onClick={() => onMark(job, "skipped")} busyText="Skipping...">
            Skip
          </Button>
        </div>
      </div>
    </li>
  );
}
