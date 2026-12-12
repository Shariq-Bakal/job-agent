import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ApplyManuallyPage from "@/app/apply/page";
import { getManualJobs } from "@/lib/api";

vi.mock("@/lib/api", () => ({ getManualJobs: vi.fn() }));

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

beforeEach(() => {
  getManualJobs.mockResolvedValue({ items: JOBS, total: 2 });
});

describe("Apply manually page", () => {
  it("lists the last 14 days by default, newest first, with an Open link in a new tab", async () => {
    render(<ApplyManuallyPage />);
    const first = (await screen.findByText("React Developer")).closest("li");
    expect(getManualJobs).toHaveBeenCalledWith(14, 1, 20);
    expect(within(first).getByText("New today")).toBeInTheDocument();
    const open = within(first).getByRole("link", { name: /Open job/ });
    expect(open).toHaveAttribute("href", "https://himalayas.app/jobs/1");
    expect(open).toHaveAttribute("target", "_blank");
    expect(open).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("button", { name: "14 days" })).toHaveAttribute("aria-pressed", "true");
  });

  it("a job without a date or details still shows, marked 'date unknown'", async () => {
    render(<ApplyManuallyPage />);
    const second = (await screen.findByText("Unknown role")).closest("li");
    expect(within(second).getByText("date unknown")).toBeInTheDocument();
    expect(within(second).queryByRole("link", { name: /Open job/ })).toBeNull();
  });

  it("the time filter reloads from page 1", async () => {
    render(<ApplyManuallyPage />);
    await screen.findByText("React Developer");
    await userEvent.click(screen.getByRole("button", { name: "Last 24 hours" }));
    expect(getManualJobs).toHaveBeenLastCalledWith(1, 1, 20);
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(getManualJobs).toHaveBeenLastCalledWith(null, 1, 20);
  });

  it("empty and error states", async () => {
    getManualJobs.mockResolvedValueOnce({ items: [], total: 0 });
    const { unmount } = render(<ApplyManuallyPage />);
    expect(await screen.findByText("No jobs in this time range.")).toBeInTheDocument();
    unmount();

    getManualJobs.mockRejectedValueOnce(new Error("Cannot reach the backend"));
    render(<ApplyManuallyPage />);
    expect(await screen.findByText("Cannot reach the backend")).toBeInTheDocument();
  });
});
