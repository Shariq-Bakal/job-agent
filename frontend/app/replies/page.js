"use client";
import { useEffect, useState } from "react";
import { formatTime } from "@/lib/dates";
import Button from "@/components/Button";
import { ErrorBox } from "@/components/Feedback";
import Pagination from "@/components/Pagination";
import { Badge, EmptyState, PageHeader, SkeletonList } from "@/components/ui";
import { editReply, getReplies, sendReply } from "@/lib/api";

const LIMIT = 20;
// green = good news, amber = needs your answer, red = the address bounced, grey = nothing to do
// Plain words for the AI's label of each reply.
const LABEL_NAMES = {
  interview: "Interview",
  asks_question: "Has a question",
  unknown: "Not sure",
  bounce: "Bounced",
  rejected: "Not selected",
  auto_reply: "Auto-reply",
};
const LABEL_TONES = {
  interview: "green",
  asks_question: "amber",
  unknown: "amber",
  bounce: "red",
  rejected: "grey",
  auto_reply: "grey",
};

export default function RepliesPage() {
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null); // { key, data } of the last response
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const key = `${page}|${reloadKey}`;

  useEffect(() => {
    let cancelled = false;
    getReplies(page, LIMIT)
      .then((d) => {
        if (!cancelled) {
          setResult({ key, data: d });
          setError(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [page, key]);

  const data = result?.data;
  const loading = !error && result?.key !== key;
  const reload = () => setReloadKey((k) => k + 1);

  return (
    <div className="space-y-4">
      <PageHeader title="Replies">
        Found automatically in your Gmail inbox. For interviews and questions the AI writes an answer draft
        from your profile only. Nothing here is sent until you click Send.
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? (
        <SkeletonList rows={3} label="Loading replies" />
      ) : (
        data && (
          <div className={`space-y-4 ${loading ? "opacity-60" : ""}`}>
            {data.items.length === 0 && (
              <EmptyState title="No replies yet.">
                Answers from recruiters show up here by themselves after the next inbox check.
              </EmptyState>
            )}
            {data.items.map((item) => (
              <ReplyCard
                key={`${item.reply.id}-${item.reply.draft_status}`}
                item={item}
                onChanged={reload}
                onError={setError}
              />
            ))}
            <Pagination page={page} limit={LIMIT} total={data.total} onChange={setPage} />
          </div>
        )
      )}
    </div>
  );
}

function ReplyCard({ item, onChanged, onError }) {
  const { reply } = item;
  const [subject, setSubject] = useState(reply.draft_subject || `Re: ${reply.subject}`);
  const [body, setBody] = useState(reply.draft_body || "");
  const [problems, setProblems] = useState(item.problems);
  const [busy, setBusy] = useState(null);
  const sent = reply.draft_status === "sent";
  const dirty = subject !== (reply.draft_subject || "") || body !== (reply.draft_body || "");

  async function act(name, action) {
    setBusy(name);
    onError(null);
    try {
      const updated = await action();
      if (updated?.problems) setProblems(updated.problems);
      onChanged(); // reload, so "Send" compares against the saved text
    } catch (e) {
      onError(e.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <article className="space-y-3 rounded-2xl border border-line bg-surface p-4 shadow-sm">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Badge tone={LABEL_TONES[reply.label] || "grey"}>
          {LABEL_NAMES[reply.label] || reply.label.replaceAll("_", " ")}
        </Badge>
        <span className="font-mono">{reply.from_email}</span>
        <span className="text-muted">
          {item.role || ""}
          {item.company ? ` at ${item.company}` : ""}
        </span>
        <span className="text-muted">{formatTime(reply.received_at)}</span>
      </div>
      <div>
        <div className="font-medium">{reply.subject}</div>
        <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-page p-2 font-sans text-sm">{reply.body}</pre>
      </div>

      {(reply.draft_body || ["interview", "asks_question", "unknown"].includes(reply.label)) && (
        <div className="space-y-2 border-t border-line pt-3">
          <div className="text-sm font-medium">
            Your answer{" "}
            {sent && <span className="text-brand-dark">(sent {formatTime(reply.answered_at)})</span>}
            {reply.draft_status === "dry_run" && (
              <span className="text-warn"> (test only: not really sent)</span>
            )}
          </div>
          <input
            aria-label="Subject of your answer"
            className="w-full rounded-lg border border-line p-2 text-sm"
            value={subject}
            disabled={sent}
            onChange={(e) => setSubject(e.target.value)}
          />
          <textarea
            aria-label="Your answer"
            className="h-40 w-full rounded-lg border border-line p-2 font-sans text-sm"
            value={body}
            disabled={sent}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Write your answer..."
          />
          {problems.length > 0 && (
            <ul className="list-disc pl-5 text-sm text-warn">
              {problems.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          )}
          {!sent && (
            <div className="flex gap-2">
              <Button
                variant="secondary"
                busy={busy === "save"}
                busyText="Saving..."
                disabled={!dirty || !body.trim()}
                onClick={() => act("save", () => editReply(reply.id, subject, body))}
              >
                Save edit
              </Button>
              <Button
                busy={busy === "send"}
                busyText="Sending..."
                disabled={dirty || !reply.draft_body}
                onClick={() => act("send", () => sendReply(reply.id))}
              >
                Send
              </Button>
              {dirty && (
                <span className="self-center text-xs text-muted">Save your edit before sending.</span>
              )}
            </div>
          )}
        </div>
      )}
    </article>
  );
}
