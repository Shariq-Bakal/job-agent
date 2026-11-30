// Shared loading / error UI so every page handles both the same way.

export function Loading({ text = "Loading..." }) {
  return <p className="animate-pulse text-gray-500">{text}</p>;
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null;
  return (
    <div className="my-3 flex items-start justify-between gap-4 rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">
      <span>{error}</span>
      {onRetry && (
        <button onClick={onRetry} className="shrink-0 underline">
          Retry
        </button>
      )}
    </div>
  );
}

export function DryRunBadge({ dryRun }) {
  if (!dryRun) {
    return (
      <div className="rounded-lg bg-red-600 px-4 py-2 text-center font-bold text-white">
        LIVE: emails are really sent
      </div>
    );
  }
  return (
    <div className="rounded-lg border-2 border-yellow-500 bg-yellow-300 px-4 py-3 text-center text-2xl font-extrabold tracking-wide text-yellow-950">
      DRY RUN: nothing is really sent
    </div>
  );
}
