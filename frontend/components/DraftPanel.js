"use client";
import { Badge } from "@/components/ui";

// Reviewer score: 8+ is good enough to auto-send (green), 6-7 needs you (amber).
const scoreColor = (score) => (score >= 8 ? "text-brand-dark" : score >= 6 ? "text-warn" : "text-danger");

// Read-only V1 draft.
export function DraftView({ draft }) {
  if (!draft) return <p className="text-sm text-muted">No draft yet. Click &quot;Re-run AI&quot;.</p>;
  return (
    <div>
      <div className="mb-2 text-sm">
        <span className="text-muted">Subject:</span> {draft.subject}
      </div>
      <pre className="whitespace-pre-wrap rounded-lg bg-page p-3 font-sans text-sm">{draft.body}</pre>
      {draft.model_used && <div className="mt-1 text-xs text-muted">by {draft.model_used}</div>}
    </div>
  );
}

// Reviewer score + issues, then the editable V2.
export function ReviewPanel({ draft, subject, body, onSubject, onBody, problems, readOnly }) {
  if (!draft)
    return <p className="text-sm text-muted">No email yet. Click &quot;Re-run AI&quot; to write one.</p>;
  const feedback = parseFeedback(draft.reviewer_feedback);
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <span className={`text-3xl font-bold tabular-nums ${scoreColor(draft.reviewer_score)}`}>
          {draft.reviewer_score ?? "–"}/10
        </span>
        <span className="text-xs text-muted">
          {draft.model_used && `reviewed by ${draft.model_used}`}
          {draft.tokens_used ? ` · ${draft.tokens_used.toLocaleString()} tokens` : ""}
        </span>
        {feedback.needs_edit && <Badge tone="amber">Needs an edit</Badge>}
      </div>
      <List title="Issues" items={feedback.issues} />
      <List title="Things that may not be true" items={feedback.made_up_claims} danger />
      <List
        title="Rule checks"
        items={problems ?? feedback.code_check_problems}
        danger
        empty="All rule checks passed ✓"
      />
      <label className="block text-sm">
        <span className="text-muted">Subject</span>
        <input
          value={subject}
          onChange={(e) => onSubject(e.target.value)}
          disabled={readOnly}
          className="mt-1 w-full rounded-lg border border-line px-2 py-1 disabled:bg-page"
        />
      </label>
      <label className="block text-sm">
        <span className="text-muted">Email text</span>
        <textarea
          value={body}
          onChange={(e) => onBody(e.target.value)}
          rows={14}
          disabled={readOnly}
          className="mt-1 w-full rounded-lg border border-line px-2 py-1 font-sans text-sm disabled:bg-page"
        />
        <span className="text-xs text-muted">{body.trim().split(/\s+/).filter(Boolean).length} words</span>
      </label>
    </div>
  );
}

function List({ title, items, danger, empty }) {
  if (!items || items.length === 0) {
    return empty ? <p className="text-xs text-brand-dark">{empty}</p> : null;
  }
  return (
    <div>
      <div className="text-xs font-semibold uppercase text-muted">{title}</div>
      <ul className={`ml-4 list-disc text-sm ${danger ? "text-danger" : ""}`}>
        {items.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function parseFeedback(text) {
  try {
    return JSON.parse(text || "{}");
  } catch {
    return {};
  }
}
