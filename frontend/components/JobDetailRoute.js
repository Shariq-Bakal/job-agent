"use client";
import { useParams } from "next/navigation";
import JobDetail from "./JobDetail";

// Reads [id] from the URL (/jobs/42 -> "42") and renders the detail page.
export default function JobDetailRoute() {
  const { id } = useParams();
  return <JobDetail id={id} />;
}
