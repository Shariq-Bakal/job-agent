import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Home from "@/app/page";
import DraftsPage from "@/app/drafts/page";
import * as api from "@/lib/api";
import { explainError, shortError } from "@/lib/errors";

vi.mock("@/lib/api", () => ({
  getStats: vi.fn(),
  getScrapeStatus: vi.fn(),
  getDraftBatchStatus: vi.fn(),
  getSendStatus: vi.fn(),
  getAutomation: vi.fn(),
  setAutomationEnabled: vi.fn(),
  runAutomationNow: vi.fn(),
  resumeAutomation: vi.fn(),
  startScrape: vi.fn(),
  startDraftBatch: vi.fn(),
  startSending: vi.fn(),
  stopSending: vi.fn(),
  getJobs: vi.fn(),
}));

const STATS = {
  dry_run: false,
  sent_today: 12,
  daily_limit: 70,
  remaining_today: 58,
  total_jobs: 340,
  followups_due: 3,
  apply_manually_recent: 4,
  found_today_by_source: { linkedin: 5, himalayas: 2 },
  gulf_by_country: { UAE: 1 },
  jobs_by_status: { new: 2, drafted: 1, needs_review: 2, approved: 0, replied: 1, interview: 1 },
};
const AUTO = {
  enabled: true,
  running: false,
  interval_hours: 2,
  next_run_at: "2026-12-17T10:00:00+00:00",
  runs: [{ id: 1, started_at: "2026-12-17T08:00:00+00:00" }],
  scrape_paused: null,
  send_paused: null,
};
const IDLE = { running: false, started_at: null };
const SEND = { running: false, started_at: null, remaining_today: 58, skipped: [] };

beforeEach(() => {
  vi.clearAllMocks();
  api.getStats.mockResolvedValue(STATS);
  api.getScrapeStatus.mockResolvedValue(IDLE);
  api.getDraftBatchStatus.mockResolvedValue(IDLE);
  api.getSendStatus.mockResolvedValue(SEND);
  api.getAutomation.mockResolvedValue(AUTO);
});

describe("Home", () => {
  it("shows a skeleton first, never a blank page", () => {
    render(<Home />);
    expect(screen.getByRole("status", { name: "Loading Home" })).toBeInTheDocument();
  });

  it("big cards: emails sent X/limit, jobs found, waiting for review, replies", async () => {
    render(<Home />);
    const cards = await screen.findByRole("region", { name: "Today at a glance" });
    expect(within(cards).getByRole("link", { name: /Emails sent today\s*12\/70/ })).toBeInTheDocument();
    expect(within(cards).getByRole("link", { name: /Jobs found\s*7/ })).toHaveAttribute("href", "/jobs");
    expect(within(cards).getByRole("link", { name: /Waiting for review\s*3/ })).toHaveAttribute(
      "href",
      "/drafts",
    );
    expect(within(cards).getByRole("link", { name: /Replies\s*2/ })).toBeInTheDocument();
    expect(screen.getByText("Live: emails are really sent")).toBeInTheDocument();
  });

  it("the ON/OFF switch is at the top, with last and next run", async () => {
    api.setAutomationEnabled.mockResolvedValue({});
    render(<Home />);
    const toggle = await screen.findByRole("switch", { name: "Automatic mode is ON" });
    expect(toggle).toBeChecked();
    expect(screen.getByText("Last run")).toBeInTheDocument();
    expect(screen.getByText("Next run")).toBeInTheDocument();
    await userEvent.click(toggle);
    expect(api.setAutomationEnabled).toHaveBeenCalledWith(false);
  });

  it("a button shows what it is doing and can't be pressed twice", async () => {
    let finish;
    api.startSending.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    api.getStats.mockResolvedValue({ ...STATS, jobs_by_status: { ...STATS.jobs_by_status, approved: 2 } });
    render(<Home />);
    await userEvent.click(await screen.findByRole("button", { name: "Send approved" }));
    expect(screen.getByRole("button", { name: "Starting..." })).toBeDisabled();
    finish({});
    expect(await screen.findByRole("button", { name: "Send approved" })).toBeEnabled();
    expect(api.startSending).toHaveBeenCalledOnce();
  });

  it("a server that is down: plain words and Try again", async () => {
    api.getStats.mockRejectedValueOnce(new Error("Cannot reach the backend at x. Is it running?"));
    render(<Home />);
    expect(await screen.findByText("The app's server is not answering.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("region", { name: "Today at a glance" })).toBeInTheDocument();
  });

  it("a scrape that could not open the browser says so in plain words", async () => {
    const message =
      "Browser can't open: no screen found. Run scripts/service.sh restart from a desktop terminal.";
    api.getScrapeStatus.mockResolvedValue({
      ...IDLE,
      started_at: "x",
      searches_done: 0,
      searches_total: 1,
      posts_found: 0,
      jobs_created: 0,
      error: message,
    });
    render(<Home />);
    expect(await screen.findByText(message)).toBeInTheDocument();
  });
});

describe("Drafts", () => {
  it("an empty list says when drafts will come", async () => {
    api.getJobs.mockResolvedValue({ items: [], total: 0 });
    render(<DraftsPage />);
    expect(screen.getByRole("status", { name: "Loading drafts" })).toBeInTheDocument();
    expect(await screen.findByText("Nothing needs your review.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Draft ready" }));
    expect(await screen.findByText("No drafts yet. They'll appear after the next run.")).toBeInTheDocument();
    expect(api.getJobs).toHaveBeenLastCalledWith("drafted", 1, 20);
  });

  it("lists drafts with plain status words", async () => {
    api.getJobs.mockResolvedValue({
      items: [{ id: 4, role: "React Developer", company: "Acme", status: "needs_review" }],
      total: 1,
    });
    render(<DraftsPage />);
    expect((await screen.findAllByRole("link", { name: "React Developer" }))[0]).toHaveAttribute(
      "href",
      "/jobs/4",
    );
    expect(screen.getAllByText("Needs review").length).toBeGreaterThan(0);
  });

  it("Draft 10 new jobs starts a batch and shows progress", async () => {
    api.getJobs.mockResolvedValue({ items: [], total: 0 });
    api.startDraftBatch.mockResolvedValue({});
    render(<DraftsPage />);
    api.getDraftBatchStatus.mockResolvedValue({
      running: true,
      started_at: "x",
      done: 1,
      total: 10,
      drafted: 1,
      rejected: 0,
    });
    await userEvent.click(await screen.findByRole("button", { name: "Draft 10 new jobs" }));
    expect(api.startDraftBatch).toHaveBeenCalledWith(10);
    await waitFor(() => expect(screen.getByRole("button", { name: "Writing drafts..." })).toBeDisabled());
    expect(screen.getByText(/1\/10 done/)).toBeInTheDocument();
  });
});

describe("errors in plain English", () => {
  it("hides tracebacks and Python error names", () => {
    expect(explainError("TargetClosedError: BrowserType.launch_persistent_context failed")).toMatchObject({
      title: "Something went wrong.",
      details: "TargetClosedError: BrowserType.launch_persistent_context failed",
    });
    expect(shortError("Not logged in to LinkedIn.")).toBe("Not logged in to LinkedIn.");
    expect(shortError("ValueError: bad")).toMatch(/Please try again/);
    expect(shortError(null)).toBeNull();
  });
});
