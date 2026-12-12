// A job or application status as a coloured pill (colours: lib/status.js).
import { Badge } from "@/components/ui";
import { statusLabel, statusTone } from "@/lib/status";

export default function StatusBadge({ status }) {
  return <Badge tone={statusTone(status)}>{statusLabel(status)}</Badge>;
}
