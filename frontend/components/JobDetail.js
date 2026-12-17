"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import Button from "@/components/Button";
import { DraftView, ReviewPanel } from "@/components/DraftPanel";
import { ErrorBox } from "@/components/Feedback";
import GulfBadge from "@/components/GulfBadge";
import JobTags from "@/components/JobTags";
import StatusBadge from "@/components/StatusBadge";
import { Card, Skeleton } from "@/components/ui";
import { approveJob, draftJob, editDraft, getJob, updateJob } from "@/lib/api";
import { postedLabel } from "@/lib/dates";
import { sourceName } from "@/lib/sources";

const LOCKED = ["sent", "replied", "interview", "bounced"]; // already emailed: no more edits

// The job page: the post on the left, the email on the right, the actions above both.
export default function JobDetail({ id }) {
  const [detail, setDetail] = useState(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [problems, setProblems] = useState(null); // code_checks after a manual edit
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(null);

  // Fetch the job, then copy its V2 draft into the editable fields.
  const load = useCallback(
    () =>
      getJob(id)
        .then((d) => {
          setDetail(d);
          const v2 = d.drafts.find((x) => x.version === 2);
          setSubject(v2?.subject || "");
          setBody(v2?.body || "");
          setProblems(null);
          setError(null);
        })
        .catch((e) => setError(e.message)),
    [id],
  );

  useEffect(() => {
    load(); // state is only set inside the promise callbacks above
  }, [load]);

  if (!detail && !error) return <DetailSkeleton />;
  if (!detail) return <ErrorBox error={error} onRetry={load} />;

  const { job, raw_post: post, drafts } = detail;
  const v1 = drafts.find((d) => d.version === 1);
  const v2 = drafts.find((d) => d.version === 2);
  const locked = LOCKED.includes(job.status);
  // The old scripts already emailed this recruiter: the backend refuses to draft it.
  const oldScript = job.reject_reason === "emailed by old script";
  const dirty = Boolean(v2) && (subject !== v2.subject || body !== v2.body);

  // Optimistic: show the new status at once; put the old one back if the server says no.
  async function changeStatus(name, newStatus, action, message) {
    const before = detail;
    setBusy(name);
    setError(null);
    setNotice(null);
    setDetail({ ...detail, job: { ...job, status: newStatus } });
    try {
      await action();
      setNotice(message);
      await load();
    } catch (e) {
      setDetail(before);
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    setBusy("save");
    setError(null);
    setNotice(null);
    try {
      const result = await editDraft(v2.id, subject, body);
      await load();
      setProblems(result.problems);
      setNotice("Saved.");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  async function rerun() {
    setBusy("rerun");
    setError(null);
    setNotice(null);
    try {
      await draftJob(id);
      await load();
      setNotice("AI pipeline finished.");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-4">
      <Link href="/jobs" className="text-sm text-brand-dark hover:underline">
        ← All jobs
      </Link>
      <header className="space-y-1">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            {job.role || "Unknown role"}
          </h1>
          <StatusBadge status={job.status} />
          <GulfBadge job={job} />
          <JobTags tags={job.tags} />
        </div>
        <p className="text-sm text-muted">
          {[
            job.company,
            job.location,
            sourceName(job.source),
            job.posted_at && `posted ${postedLabel(job.posted_at)}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {job.email && <p className="font-mono text-sm">{job.email}</p>}
        {job.reject_reason && (
          <p className="text-sm text-muted">
            {job.status === "needs_review" ? "Waiting for you because" : "Reason"}: {job.reject_reason}
          </p>
        )}
      </header>

      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-surface p-3 shadow-sm">
        <Button
          busy={busy === "approve"}
          busyText="Approving..."
          disabled={!v2 || locked || Boolean(busy) || (job.status === "approved" && !dirty)}
          onClick={() =>
            changeStatus(
              "approve",
              "approved",
              async () => {
                if (dirty) await editDraft(v2.id, subject, body);
                await approveJob(id);
              },
              "Approved. It will be sent with the next 'Send approved' (or the next automatic run).",
            )
          }
        >
          {dirty ? "Save & Approve" : "Approve"}
        </Button>
        <Button
          variant="secondary"
          busy={busy === "save"}
          busyText="Saving..."
          disabled={!dirty || locked || Boolean(busy)}
          onClick={save}
        >
          Save edit
        </Button>
        <Button
          variant="danger"
          busy={busy === "reject"}
          busyText="Rejecting..."
          disabled={locked || job.status === "rejected" || Boolean(busy)}
          onClick={() =>
            changeStatus(
              "reject",
              "rejected",
              () => updateJob(id, { status: "rejected", reject_reason: "rejected by me" }),
              "Rejected.",
            )
          }
        >
          Reject
        </Button>
        <Button
          variant="secondary"
          busy={busy === "rerun"}
          busyText="AI is writing..."
          disabled={locked || oldScript || Boolean(busy) || job.status === "apply_manually"}
          onClick={rerun}
        >
          Re-run AI
        </Button>
        {busy === "rerun" && <span className="text-sm text-muted">This can take about 30 seconds.</span>}
        {dirty && !busy && <span className="text-sm text-warn">You have changes that are not saved.</span>}
      </div>
      <ErrorBox error={error} />
      {notice && (
        <p
          role="status"
          className="fade-in rounded-lg bg-brand-light p-3 text-sm font-medium text-brand-dark"
        >
          {notice}
        </p>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="The job post">
          <PostView job={job} post={post} />
        </Card>
        <Card title="Your email">
          <ReviewPanel
            draft={v2}
            subject={subject}
            body={body}
            onSubject={setSubject}
            onBody={setBody}
            problems={problems}
            readOnly={locked}
          />
          {v1 && (
            <details className="mt-4 border-t border-line pt-3">
              <summary className="cursor-pointer text-sm font-medium text-ink">
                First draft (before the second AI checked it)
              </summary>
              <div className="mt-2">
                <DraftView draft={v1} />
              </div>
            </details>
          )}
        </Card>
      </div>
    </div>
  );
}

function PostView({ job, post }) {
  const linkStyle = "text-brand-dark hover:underline";
  return (
    <div className="space-y-3">
      {job.apply_url && (
        <a
          href={job.apply_url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-dark"
        >
          Open the job and apply ↗<span className="sr-only"> (opens in a new tab)</span>
        </a>
      )}
      {!post ? (
        <p className="text-sm text-muted">
          {job.status === "apply_manually"
            ? "No recruiter email in this job: apply on the website."
            : "Added by hand, no post saved."}
        </p>
      ) : (
        <>
          <p className="text-sm text-muted">
            {post.author_url?.startsWith("https://www.linkedin.com/") ? (
              <a href={post.author_url} target="_blank" rel="noreferrer" className={linkStyle}>
                {post.author || "Author"} ↗
              </a>
            ) : (
              post.author
            )}
            {post.headline ? ` · ${post.headline}` : ""}
          </p>
          <pre className="max-h-[70vh] overflow-y-auto whitespace-pre-wrap font-sans text-sm leading-relaxed">
            {post.text}
          </pre>
          {post.post_url?.startsWith("https://www.linkedin.com/") && (
            <a href={post.post_url} target="_blank" rel="noreferrer" className={`block text-sm ${linkStyle}`}>
              Open on LinkedIn ↗
            </a>
          )}
        </>
      )}
    </div>
  );
}

function DetailSkeleton() {
  return (
    <div role="status" aria-label="Loading the job" className="space-y-4">
      <Skeleton className="h-8 w-1/2" />
      <Skeleton className="h-12 w-full rounded-2xl" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-80 rounded-2xl" />
        <Skeleton className="h-80 rounded-2xl" />
      </div>
    </div>
  );
}
