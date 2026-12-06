// Tags from the post ("bond, stipend, training"): things to look at, never a reason to reject.
export default function JobTags({ tags }) {
  if (!tags) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {tags.split(", ").map((tag) => (
        <span key={tag} className="rounded border border-amber-300 bg-amber-50 px-1.5 text-xs text-amber-900">
          {tag}
        </span>
      ))}
    </span>
  );
}
