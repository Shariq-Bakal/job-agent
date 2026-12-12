// Shared loading / error / DRY RUN UI so every page handles them the same way.
import { SkeletonList } from "@/components/ui";

export function Loading({ text = "Loading" }) {
  return <SkeletonList rows={3} label={text} />;
}

// Errors in plain words, with a Retry button when the action can be tried again.
export function ErrorBox({ error, onRetry }) {
  if (!error) return null;
  const offline = /Cannot reach the backend/.test(error);
  return (
    <div
      role="alert"
      className="my-3 flex items-start justify-between gap-4 rounded-xl border border-red-300 bg-red-50 p-3 text-sm text-red-800"
    >
      <div>
        <p className="font-medium">{offline ? "The backend is not answering." : "Something went wrong."}</p>
        <p>{error}</p>
        {offline && <p className="mt-1 text-red-700">Start it with: scripts/service.sh start</p>}
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="shrink-0 rounded-lg border border-red-300 bg-white px-3 py-1 font-medium hover:bg-red-100"
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function DryRunBadge({ dryRun }) {
  if (!dryRun) {
    return (
      <div className="rounded-xl bg-red-600 px-4 py-2 text-center text-sm font-bold text-white">
        LIVE: emails are really sent
      </div>
    );
  }
  return (
    <div className="rounded-xl border-2 border-amber-500 bg-amber-300 px-4 py-3 text-center text-xl font-extrabold tracking-wide text-amber-950 sm:text-2xl">
      DRY RUN: nothing is really sent
    </div>
  );
}
