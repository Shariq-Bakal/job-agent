import { Badge } from "@/components/ui";
import { gulfLabel } from "@/lib/region";

// Country and role tier of a Gulf job; nothing for an India / remote job.
export default function GulfBadge({ job }) {
  const label = gulfLabel(job);
  if (!label) return null;
  return (
    <Badge tone="grey" title="Gulf job. Tier 1 = developer, 2 = IT, 3 = office computer work">
      {label}
    </Badge>
  );
}
