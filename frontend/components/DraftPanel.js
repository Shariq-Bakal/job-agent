"use client";

// Read-only V1 draft.
export function DraftView({ draft }) {
  if (!draft) return <p className="text-sm text-gray-500">No draft yet. Click &quot;Re-run AI&quot;.</p>;
  return (
    <div>
      <div className="mb-2 text-sm">
        <span className="text-gray-500">Subject:</span> {draft.subject}
      </div>
      <pre className="whitespace-pre-wrap rounded bg-gray-50 p-3 font-sans text-sm">{draft.body}</pre>
      <div className="mt-1 text-xs text-gray-400">by {draft.model_used}</div>
    </div>
  );
}

// Reviewer score + issues, then the editable V2.
export function ReviewPanel({ draft, subject, body, onSubject, onBody, problems, readOnly }) {
  if (!draft) return <p className="text-sm text-gray-500">No reviewed draft yet.</p>;
  const feedback = parseFeedback(draft.reviewer_feedback);
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <span className="text-3xl font-bold">{draft.reviewer_score ?? "–"}/10</span>
        <span className="text-xs text-gray-500">
          reviewed by {draft.model_used}
          {draft.tokens_used ? ` · ${draft.tokens_used.toLocaleString()} tokens` : ""}
        </span>
        {feedback.needs_edit && (
          <span className="rounded bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-700">
            needs edit
          </span>
        )}
      </div>
      <List title="Issues" items={feedback.issues} />
      <List title="Made-up claims" items={feedback.made_up_claims} danger />
      <List
        title="Automatic checks"
        items={problems ?? feedback.code_check_problems}
        danger
        empty="All checks passed ✓"
      />
      <label className="block text-sm">
        <span className="text-gray-500">Subject (V2)</span>
        <input
          value={subject}
          onChange={(e) => onSubject(e.target.value)}
          disabled={readOnly}
          className="mt-1 w-full rounded border px-2 py-1"
        />
      </label>
      <label className="block text-sm">
        <span className="text-gray-500">Body (V2)</span>
        <textarea
          value={body}
          onChange={(e) => onBody(e.target.value)}
          rows={14}
          disabled={readOnly}
          className="mt-1 w-full rounded border px-2 py-1 font-sans text-sm"
        />
        <span className="text-xs text-gray-400">{body.trim().split(/\s+/).filter(Boolean).length} words</span>
      </label>
    </div>
  );
}

function List({ title, items, danger, empty }) {
  if (!items || items.length === 0) {
    return empty ? <p className="text-xs text-green-700">{empty}</p> : null;
  }
  return (
    <div>
      <div className="text-xs font-semibold uppercase text-gray-500">{title}</div>
      <ul className={`ml-4 list-disc text-sm ${danger ? "text-red-700" : ""}`}>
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
