// Shared loading / error / test-mode UI so every page handles them the same way.
import { SkeletonList } from "@/components/ui";
import { explainError } from "@/lib/errors";

export function Loading({ text = "Loading" }) {
  return <SkeletonList rows={3} label={text} />;
}

// Errors in plain words, with a "Try again" button when the action can be tried again.
// Technical text is hidden under "Details", never shown as the main message.
export function ErrorBox({ error, onRetry }) {
  if (!error) return null;
  const { title, text, details } = explainError(error);
  return (
    <div
      role="alert"
      className="fade-in my-3 flex flex-col gap-3 rounded-2xl border border-danger/30 bg-danger-light p-4 text-sm text-danger sm:flex-row sm:items-start sm:justify-between"
    >
      <div className="min-w-0">
        <p className="font-semibold">{title}</p>
        <p className="mt-0.5 text-ink">{text}</p>
        {details && (
          <details className="mt-2 text-xs text-muted">
            <summary className="cursor-pointer">Details</summary>
            <p className="mt-1 break-words font-mono">{details}</p>
          </details>
        )}
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="shrink-0 rounded-lg border border-danger/40 bg-surface px-4 py-2 font-semibold text-danger hover:bg-danger-light focus-visible:outline-2 focus-visible:outline-danger"
        >
          Try again
        </button>
      )}
    </div>
  );
}

// Test mode (DRY_RUN) is a warning: amber. Live mode is normal: a quiet green note.
export function DryRunBadge({ dryRun }) {
  if (!dryRun) {
    return (
      <p className="inline-flex items-center gap-2 rounded-full bg-brand-light px-3 py-1 text-sm font-medium text-brand-dark">
        <span aria-hidden="true" className="h-2 w-2 rounded-full bg-brand" />
        Live: emails are really sent
      </p>
    );
  }
  return (
    <div className="rounded-2xl border border-warn/40 bg-warn-light px-4 py-3 text-center text-base font-bold text-warn">
      DRY RUN: nothing is really sent
    </div>
  );
}
