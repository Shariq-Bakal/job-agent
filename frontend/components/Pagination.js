export default function Pagination({ page, limit, total, onChange }) {
  const pages = Math.max(1, Math.ceil(total / limit));
  const style =
    "rounded-lg border border-gray-300 bg-white px-3 py-1 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40";
  return (
    <nav aria-label="Pages" className="mt-4 flex items-center gap-3 text-sm">
      <button type="button" className={style} disabled={page <= 1} onClick={() => onChange(page - 1)}>
        ← Prev
      </button>
      <span className="text-gray-600">
        Page {page} of {pages} ({total} total)
      </span>
      <button type="button" className={style} disabled={page >= pages} onClick={() => onChange(page + 1)}>
        Next →
      </button>
    </nav>
  );
}
