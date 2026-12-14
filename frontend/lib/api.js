// One small fetch wrapper for the FastAPI backend.
// Like axios, but tiny: it adds the base URL, sends/reads JSON,
// and throws an Error with a readable message on non-2xx responses.

import { regionQuery } from "@/lib/region";

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  // The backend refuses changes without this header. Other websites can't add it
  // (the browser would ask the backend first, and it only allows localhost:3000).
  if (method !== "GET") headers["X-Job-Agent"] = "1";
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new Error(`Cannot reach the backend at ${API_URL}. Is it running?`);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(errorMessage(data, response.status));
  }
  return data;
}

// FastAPI errors look like {"detail": "..."} or {"detail": [{msg, loc}, ...]} (validation).
function errorMessage(data, status) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join(", ");
  return `Request failed (HTTP ${status})`;
}

// ---------- endpoints (one line each, so pages read clearly) ----------
export const getStats = () => api("/stats");
export const getSourceRuns = () => api("/sources/last-runs");
export const getJobs = (status, page, limit = 20, { region = "" } = {}) =>
  api(`/jobs?page=${page}&limit=${limit}${status ? `&status=${status}` : ""}${regionQuery(region)}`);
export const getManualJobs = (days, page, limit = 20, { sort = "newest", source = "", region = "" } = {}) =>
  api(
    `/jobs?status=apply_manually&page=${page}&limit=${limit}${days ? `&days=${days}` : ""}` +
      `${sort !== "newest" ? `&sort=${sort}` : ""}${source ? `&source=${encodeURIComponent(source)}` : ""}` +
      regionQuery(region),
  );
export const getCoverNote = (id) => api(`/jobs/${id}/cover-note`);
export const getJob = (id) => api(`/jobs/${id}`);
export const updateJob = (id, changes) => api(`/jobs/${id}`, { method: "PATCH", body: changes });
export const draftJob = (id) => api(`/jobs/${id}/draft`, { method: "POST" });
export const approveJob = (id) => api(`/jobs/${id}/approve`, { method: "POST" });
export const editDraft = (id, subject, body) =>
  api(`/drafts/${id}`, { method: "PUT", body: { subject, body } });

export const startScrape = () => api("/scrape", { method: "POST" });
export const getScrapeStatus = () => api("/scrape/status");
export const startDraftBatch = (limit = 10) => api("/drafts/batch", { method: "POST", body: { limit } });
export const getDraftBatchStatus = () => api("/drafts/batch/status");
export const startSending = () => api("/send/queue", { method: "POST" });
export const getSendStatus = () => api("/send/status");
export const stopSending = () => api("/send/stop", { method: "POST" });

export const getApplications = (dueFollowup, page, limit = 20) =>
  api(`/applications?page=${page}&limit=${limit}${dueFollowup ? "&due_followup=true" : ""}`);
export const updateApplication = (id, changes) =>
  api(`/applications/${id}`, { method: "PATCH", body: changes });

export const getAutomation = () => api("/automation");
export const setAutomationEnabled = (enabled) =>
  api("/automation/enabled", { method: "POST", body: { enabled } });
export const setLinkedInEnabled = (enabled) =>
  api("/automation/linkedin", { method: "POST", body: { enabled } });
export const runAutomationNow = () => api("/automation/run-now", { method: "POST" });
export const resumeAutomation = (what) => api("/automation/resume", { method: "POST", body: { what } });

export const getReplies = (page, limit = 20) => api(`/replies?page=${page}&limit=${limit}`);
export const editReply = (id, subject, body) =>
  api(`/replies/${id}`, { method: "PUT", body: { subject, body } });
export const sendReply = (id) => api(`/replies/${id}/send`, { method: "POST" });
export const getUsage = () => api("/usage");
export const getRecentDrafts = (limit = 10) => api(`/drafts/recent?limit=${limit}`);

export const getInstahyre = () => api("/instahyre");
export const setInstahyreEnabled = (enabled) =>
  api("/instahyre/enabled", { method: "POST", body: { enabled } });
export const setInstahyreDryRun = (enabled) =>
  api("/instahyre/dry-run", { method: "POST", body: { enabled } });
export const startInstahyreDryRun = () => api("/instahyre/dry-run-now", { method: "POST" });
export const resumeInstahyre = () => api("/instahyre/resume", { method: "POST" });
