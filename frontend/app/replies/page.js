"use client";
import { useEffect, useState } from "react";
import { formatTime } from "@/components/AutomationPanel";
import Button from "@/components/Button";
import { ErrorBox, Loading } from "@/components/Feedback";
import Pagination from "@/components/Pagination";
import { editReply, getReplies, sendReply } from "@/lib/api";

const LIMIT = 20;
const LABEL_COLORS = {
  interview: "bg-orange-200 text-orange-900",
  asks_question: "bg-cyan-100 text-cyan-800",
  rejected: "bg-gray-200 text-gray-700",
  auto_reply: "bg-gray-100 text-gray-500",
  bounce: "bg-red-100 text-red-800",
  unknown: "bg-yellow-100 text-yellow-900",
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
      <h1 className="text-2xl font-bold">Replies from recruiters</h1>
      <p className="text-sm text-gray-600">
        Found automatically in your Gmail inbox. For interviews and questions the AI writes an answer draft
        from your profile only. Nothing here is sent until you click Send.
      </p>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? (
        <Loading />
      ) : (
        data && (
          <div className={`space-y-4 ${loading ? "opacity-60" : ""}`}>
            {data.items.length === 0 && <p className="py-6 text-gray-500">No replies yet.</p>}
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
    <div className="space-y-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${LABEL_COLORS[reply.label] || ""}`}>
          {reply.label.replaceAll("_", " ")}
        </span>
        <span className="font-mono">{reply.from_email}</span>
        <span className="text-gray-500">
          {item.role || ""}
          {item.company ? ` at ${item.company}` : ""}
        </span>
        <span className="text-gray-400">{formatTime(reply.received_at)}</span>
      </div>
      <div>
        <div className="font-medium">{reply.subject}</div>
        <pre className="mt-1 whitespace-pre-wrap rounded bg-gray-50 p-2 font-sans text-sm">{reply.body}</pre>
      </div>

      {(reply.draft_body || ["interview", "asks_question", "unknown"].includes(reply.label)) && (
        <div className="space-y-2 border-t pt-3">
          <div className="text-sm font-medium">
            Your answer{" "}
            {sent && <span className="text-green-700">(sent {formatTime(reply.answered_at)})</span>}
            {reply.draft_status === "dry_run" && (
              <span className="text-yellow-700"> (dry run: not really sent)</span>
            )}
          </div>
          <input
            className="w-full rounded border p-2 text-sm"
            value={subject}
            disabled={sent}
            onChange={(e) => setSubject(e.target.value)}
          />
          <textarea
            className="h-40 w-full rounded border p-2 font-mono text-sm"
            value={body}
            disabled={sent}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Write your answer..."
          />
          {problems.length > 0 && (
            <ul className="list-disc pl-5 text-sm text-orange-700">
              {problems.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          )}
          {!sent && (
            <div className="flex gap-2">
              <Button
                variant="plain"
                busy={busy === "save"}
                disabled={!dirty || !body.trim()}
                onClick={() => act("save", () => editReply(reply.id, subject, body))}
              >
                Save edit
              </Button>
              <Button
                variant="success"
                busy={busy === "send"}
                disabled={dirty || !reply.draft_body}
                onClick={() => act("send", () => sendReply(reply.id))}
              >
                Send
              </Button>
              {dirty && (
                <span className="self-center text-xs text-gray-500">Save your edit before sending.</span>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
