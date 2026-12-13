// Tags from the post ("bond, stipend, training", "family visa OK", "check carefully: ..."):
// things to look at, never a reason to reject. Good news is green, the rest amber.
const GOOD_TAGS = new Set(["family visa OK"]);

export default function JobTags({ tags }) {
  if (!tags) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {tags.split(", ").map((tag) => (
        <span
          key={tag}
          className={`rounded border px-1.5 text-xs ${
            GOOD_TAGS.has(tag)
              ? "border-green-300 bg-green-50 text-green-900"
              : "border-amber-300 bg-amber-50 text-amber-900"
          }`}
        >
          {tag}
        </span>
      ))}
    </span>
  );
}
