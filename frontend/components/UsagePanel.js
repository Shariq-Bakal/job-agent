// "AI models & usage": each model's state (ok / exhausted until / gone / no key),
// tokens used today per model, and the last 7 days.
import { Badge } from "@/components/ui";
import { formatTime } from "@/lib/dates";

const STATE_TONE = { ok: "green", exhausted: "amber", gone: "red", "no key": "grey" };

export default function UsagePanel({ usage }) {
  if (!usage) return null;
  const fmt = (n) => n.toLocaleString();
  const label = (model) => model;
  const exhausted = usage.models.filter((m) => m.state === "exhausted" || m.state === "gone");
  return (
    <div className="space-y-3 rounded-2xl border border-line bg-surface p-4 shadow-sm">
      <h2 className="font-semibold">AI models & usage: {fmt(usage.today_total)} tokens today</h2>
      {exhausted.length > 0 && (
        <p className="rounded-lg bg-warn-light p-2 text-sm text-warn">
          {exhausted.length} model(s) unavailable right now; the next model in the chain is used.
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[520px] text-left text-sm">
          <thead className="text-muted">
            <tr>
              {["Model (in chain order)", "Role", "State", "Until"].map((h) => (
                <th key={h} className="py-1 pr-3 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {usage.models.map((m) => (
              <tr key={m.spec} className="border-t border-line" title={m.reason || ""}>
                <td className="py-1 pr-3 font-mono text-xs">{m.spec}</td>
                <td className="py-1 pr-3">{m.roles.join(", ")}</td>
                <td className="py-1 pr-3">
                  <Badge tone={STATE_TONE[m.state] || "grey"}>{m.state}</Badge>
                </td>
                <td className="py-1 pr-3 text-xs">{m.until ? formatTime(m.until) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="text-sm font-medium">Tokens today</div>
      {usage.today.length === 0 ? (
        <p className="text-sm text-muted">No AI calls today.</p>
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-muted">
            <tr>
              {["Model", "Requests", "Input", "Output", "Total"].map((h) => (
                <th key={h} className="py-1 pr-3 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {usage.today.map((row) => (
              <tr key={row.model} className="border-t border-line">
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
        <div className="flex flex-wrap gap-3 text-xs text-muted">
          <span className="text-muted">Last days:</span>
          {usage.days.map((d) => (
            <span key={d.day}>
              {d.day}: <b>{fmt(d.total_tokens)}</b> ({d.requests} calls)
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
