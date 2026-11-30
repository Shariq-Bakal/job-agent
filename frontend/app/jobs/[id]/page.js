import { Suspense } from "react";
import { Loading } from "@/components/Feedback";
import JobDetailRoute from "@/components/JobDetailRoute";

// Next.js 16 pre-renders the page "shell" at build time. The job id is only known
// in the browser, so the part that reads it sits inside <Suspense> with a fallback.
export default function JobPage() {
  return (
    <Suspense fallback={<Loading />}>
      <JobDetailRoute />
    </Suspense>
  );
}
