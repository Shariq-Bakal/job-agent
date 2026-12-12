"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import Button from "@/components/Button";
import { DraftView, ReviewPanel } from "@/components/DraftPanel";
import { ErrorBox, Loading } from "@/components/Feedback";
import JobTags from "@/components/JobTags";
import StatusBadge from "@/components/StatusBadge";
import { approveJob, draftJob, editDraft, getJob, updateJob } from "@/lib/api";

const LOCKED = ["sent", "replied", "interview", "bounced"]; // already emailed: no more edits

// The detail page UI. `id` comes from the server page in app/jobs/[id]/page.js.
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

  if (!detail && !error) return <Loading />;
  if (!detail) return <ErrorBox error={error} onRetry={load} />;

  const { job, raw_post: post, drafts } = detail;
  const v1 = drafts.find((d) => d.version === 1);
  const v2 = drafts.find((d) => d.version === 2);
  const locked = LOCKED.includes(job.status);
  // The old scripts already emailed this recruiter: the backend refuses to draft it.
  const oldScript = job.reject_reason === "emailed by old script";
  const dirty = v2 && (subject !== v2.subject || body !== v2.body);

  // Wrap every action: one busy flag, one error box, reload afterwards.
  async function act(name, action, message) {
    setBusy(name);
    setError(null);
    setNotice(null);
    try {
      await action();
      await load();
      setNotice(message);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    const result = await editDraft(v2.id, subject, body);
    return result.problems;
  }

  return (
    <div className="space-y-4">
      <Link href="/jobs" className="text-sm text-blue-600">
        ← All jobs
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-bold">{job.role || "Unknown role"}</h1>
        <span className="text-gray-500">{job.company || ""}</span>
        <StatusBadge status={job.status} />
        <JobTags tags={job.tags} />
        {job.email && <span className="font-mono text-sm">{job.email}</span>}
        {job.source && <span className="text-xs text-gray-500">from {job.source}</span>}
      </div>
      {job.apply_url && (
        <p className="text-sm">
          <a
            href={job.apply_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-block rounded bg-indigo-600 px-3 py-1.5 font-medium text-white hover:bg-indigo-700"
          >
            Open the job and apply ↗
          </a>
          {job.status === "apply_manually" && (
            <span className="ml-2 text-gray-600">No recruiter email in this post: apply on the website.</span>
          )}
        </p>
      )}
      {job.reject_reason && (
        <p className="text-sm text-gray-600">
          {job.status === "needs_review" ? "Not auto-sent because" : "Reject reason"}: {job.reject_reason}
        </p>
      )}
      <ErrorBox error={error} />
      {notice && <p className="rounded bg-green-50 p-2 text-sm text-green-800">{notice}</p>}

      <div className="flex flex-wrap gap-2">
        <Button
          busy={busy === "save"}
          disabled={!v2 || locked || !dirty}
          onClick={async () => {
            setBusy("save");
            setError(null);
            setNotice(null);
            try {
              const p = await save();
              setProblems(p);
              await load();
              setProblems(p);
              setNotice("Saved.");
            } catch (e) {
              setError(e.message);
            } finally {
              setBusy(null);
            }
          }}
        >
          Save
        </Button>
        <Button
          variant="success"
          busy={busy === "approve"}
          disabled={!v2 || locked || (job.status === "approved" && !dirty)}
          onClick={() =>
            act(
              "approve",
              async () => {
                if (dirty) await save();
                await approveJob(id);
              },
              "Approved. It will be sent with the next 'Send approved'.",
            )
          }
        >
          {dirty ? "Save & Approve" : "Approve"}
        </Button>
        <Button
          variant="danger"
          busy={busy === "reject"}
          disabled={locked || job.status === "rejected"}
          onClick={() =>
            act(
              "reject",
              () => updateJob(id, { status: "rejected", reject_reason: "rejected by me" }),
              "Rejected.",
            )
          }
        >
          Reject
        </Button>
        <Button
          variant="plain"
          busy={busy === "rerun"}
          disabled={locked || oldScript}
          onClick={() => act("rerun", () => draftJob(id), "AI pipeline finished.")}
        >
          Re-run AI
        </Button>
        {busy === "rerun" && <span className="text-sm text-gray-500">This can take ~30 seconds…</span>}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Column title="Original LinkedIn post">
          {post ? (
            <>
              <div className="mb-2 text-sm text-gray-600">
                {post.author_url?.startsWith("https://www.linkedin.com/") ? (
                  <a href={post.author_url} target="_blank" rel="noreferrer" className="text-blue-600">
                    {post.author || "Author"} ↗
                  </a>
                ) : (
                  post.author
                )}{" "}
                {post.headline ? `· ${post.headline}` : ""}
              </div>
              <pre className="whitespace-pre-wrap font-sans text-sm">{post.text}</pre>
              {post.post_url?.startsWith("https://www.linkedin.com/") && (
                <a
                  href={post.post_url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2 block text-sm text-blue-600"
                >
                  Open on LinkedIn ↗
                </a>
              )}
            </>
          ) : (
            <p className="text-sm text-gray-500">Added by hand, no post.</p>
          )}
        </Column>
        <Column title="V1: first draft (writer model)">
          <DraftView draft={v1} />
        </Column>
        <Column title="Review + V2 (editable)">
          <ReviewPanel
            draft={v2}
            subject={subject}
            body={body}
            onSubject={setSubject}
            onBody={setBody}
            problems={problems}
            readOnly={locked}
          />
        </Column>
      </div>
    </div>
  );
}

function Column({ title, children }) {
  return (
    <section className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h2 className="mb-3 font-semibold">{title}</h2>
      {children}
    </section>
  );
}
