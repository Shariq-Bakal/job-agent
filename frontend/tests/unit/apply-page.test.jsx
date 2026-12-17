import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ApplyManuallyPage from "@/app/apply/page";
import { ToastProvider } from "@/components/Toast";
import { getCoverNote, getManualJobs, updateJob } from "@/lib/api";

vi.mock("@/lib/api", () => ({ getManualJobs: vi.fn(), getCoverNote: vi.fn(), updateJob: vi.fn() }));

const today = new Date().toISOString();
const JOBS = [
  {
    id: 1,
    role: "React Developer",
    company: "Acme",
    location: "Remote - India",
    source: "himalayas",
    posted_at: today,
    apply_url: "https://himalayas.app/jobs/1",
    match_score: 90,
  },
  {
    id: 3,
    role: "IT Support Engineer",
    company: "Gulfnet Systems",
    location: "Sharjah, UAE",
    source: "alert:naukrigulf",
    posted_at: today,
    apply_url: "https://www.naukrigulf.com/x-jid-231210000456",
    country: "UAE",
    gulf_tier: 2,
    tags: "family visa OK, check carefully: WhatsApp-only contact",
  },
  {
    id: 2,
    role: null,
    company: null,
    location: null,
    source: "alert:naukri",
    posted_at: null,
    apply_url: null,
  },
];

const page = () =>
  render(
    <ToastProvider>
      <ApplyManuallyPage />
    </ToastProvider>,
  );
const card = async (name) => (await screen.findByText(name)).closest("li");

beforeEach(() => {
  getManualJobs.mockResolvedValue({ items: JOBS, total: 3 });
  updateJob.mockResolvedValue({});
});

describe("Apply manually page", () => {
  it("lists the last 14 days by default with the match score and an Open link in a new tab", async () => {
    page();
    const first = await card("React Developer");
    expect(getManualJobs).toHaveBeenCalledWith(14, 1, 20, { sort: "newest", source: "", region: "" });
    expect(within(first).getByText("New today")).toBeInTheDocument();
    expect(within(first).getByText("90% match")).toBeInTheDocument();
    const open = within(first).getByRole("link", { name: /Open job/ });
    expect(open).toHaveAttribute("href", "https://himalayas.app/jobs/1");
    expect(open).toHaveAttribute("target", "_blank");
    expect(open).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("button", { name: "14 days" })).toHaveAttribute("aria-pressed", "true");
  });

  it("a job without a date or details still shows, marked 'Date unknown'", async () => {
    page();
    const second = await card("Unknown role");
    expect(within(second).getByText("Date unknown")).toBeInTheDocument();
    expect(within(second).queryByRole("link", { name: /Open job/ })).toBeNull();
  });

  it("time range, source and sort reload from page 1", async () => {
    page();
    await card("React Developer");
    await userEvent.click(screen.getByRole("button", { name: "Last 24 hours" }));
    expect(getManualJobs).toHaveBeenLastCalledWith(1, 1, 20, { sort: "newest", source: "", region: "" });
    await userEvent.selectOptions(screen.getByLabelText("Sort"), "score");
    expect(getManualJobs).toHaveBeenLastCalledWith(1, 1, 20, { sort: "score", source: "", region: "" });
    await userEvent.selectOptions(screen.getByLabelText("From"), "alert:");
    expect(getManualJobs).toHaveBeenLastCalledWith(1, 1, 20, { sort: "score", source: "alert:", region: "" });
  });

  it("Gulf jobs show country, tier and tags, and the Where filter asks for them", async () => {
    page();
    const gulf = await card("IT Support Engineer");
    expect(within(gulf).getByText("UAE · Tier 2 IT")).toBeInTheDocument();
    expect(within(gulf).getByText("family visa OK")).toBeInTheDocument();
    expect(within(gulf).getByText("check carefully: WhatsApp-only contact")).toBeInTheDocument();
    expect(within(gulf).getByText("Naukrigulf alerts", { exact: false })).toBeInTheDocument();
    expect(within(await card("React Developer")).queryByText(/Tier/)).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Where"), "gulf");
    expect(getManualJobs).toHaveBeenLastCalledWith(14, 1, 20, { sort: "newest", source: "", region: "gulf" });
  });

  it("I applied: the job leaves the list at once, and Undo brings it back", async () => {
    page();
    const first = await card("React Developer");
    await userEvent.click(within(first).getByRole("button", { name: "I applied" }));
    expect(screen.queryByText("React Developer")).toBeNull();
    expect(updateJob).toHaveBeenCalledWith(1, { status: "applied" });
    expect(await screen.findByText("Marked as applied.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(updateJob).toHaveBeenLastCalledWith(1, { status: "apply_manually" });
    expect(await screen.findByText("React Developer")).toBeInTheDocument();
  });

  it("Skip that the server refuses puts the job back and says why", async () => {
    updateJob.mockRejectedValueOnce(new Error("Cannot reach the backend at x. Is it running?"));
    page();
    const first = await card("React Developer");
    await userEvent.click(within(first).getByRole("button", { name: "Skip" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The app's server is not answering.");
    expect(screen.getByText("React Developer")).toBeInTheDocument();
  });

  it("Copy cover note puts the note on the clipboard", async () => {
    const user = userEvent.setup(); // gives the page a working clipboard
    getCoverNote.mockResolvedValue({ text: "Hi Acme team, ..." });
    page();
    const first = await card("React Developer");
    await user.click(within(first).getByRole("button", { name: "Copy cover note" }));
    expect(await within(first).findByRole("button", { name: "Copied ✓" })).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe("Hi Acme team, ...");
    expect(getCoverNote).toHaveBeenCalledWith(1);
  });

  it("empty and error states", async () => {
    getManualJobs.mockResolvedValueOnce({ items: [], total: 0 });
    const { unmount } = page();
    expect(await screen.findByText("Nothing to apply to here.")).toBeInTheDocument();
    unmount();

    getManualJobs.mockRejectedValueOnce(new Error("Request failed (HTTP 500)"));
    page();
    // plain words first; the technical text only under "Details"
    expect(await screen.findByText("The server had a problem.")).toBeInTheDocument();
    expect(screen.getByText("Request failed (HTTP 500)").closest("details")).not.toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByText("React Developer")).toBeInTheDocument());
  });
});
