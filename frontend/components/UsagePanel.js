// "AI usage (Groq)": tokens used today per model, and the last 7 days.
// Groq's free tier has daily limits per model; the numbers here help you stay under them.
export default function UsagePanel({ usage }) {
  if (!usage) return null;
  const fmt = (n) => n.toLocaleString();
  const label = (model) =>
    model === usage.writer_model ? `${model} (writer)` : model === usage.reviewer_model ? `${model} (reviewer)` : model;
  return (
    <div className="space-y-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h2 className="font-semibold">AI usage (Groq): {fmt(usage.today_total)} tokens today</h2>
      {usage.today.length === 0 ? (
        <p className="text-sm text-gray-500">No AI calls today.</p>
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-gray-500">
            <tr>{["Model", "Requests", "Input", "Output", "Total"].map((h) => (
              <th key={h} className="py-1 pr-3 font-medium">{h}</th>))}</tr>
          </thead>
          <tbody>
            {usage.today.map((row) => (
              <tr key={row.model} className="border-t">
                <td className="py-1 pr-3 font-mono text-xs">{label(row.model)}</td>
                <td className="py-1 pr-3">{fmt(row.requests)}</td>
                <td className="py-1 pr-3">{fmt(row.prompt_tokens)}</td>
                <td className="py-1 pr-3">{fmt(row.completion_tokens)}</td>
                <td className="py-1 pr-3 font-medium">{fmt(row.total_tokens)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {usage.days.length > 0 && (
        <div className="flex flex-wrap gap-3 text-xs text-gray-600">
          <span className="text-gray-500">Last days:</span>
          {usage.days.map((d) => (
            <span key={d.day}>{d.day}: <b>{fmt(d.total_tokens)}</b> ({d.requests} calls)</span>
          ))}
        </div>
      )}
    </div>
  );
}
