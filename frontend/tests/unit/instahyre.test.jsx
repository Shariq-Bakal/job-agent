import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import InstahyrePanel from "@/components/InstahyrePanel";
import {
  getInstahyre,
  resumeInstahyre,
  setInstahyreDryRun,
  setInstahyreEnabled,
  startInstahyreDryRun,
} from "@/lib/api";

vi.mock("@/lib/api", () => ({
  getInstahyre: vi.fn(),
  setInstahyreEnabled: vi.fn(),
  setInstahyreDryRun: vi.fn(),
  startInstahyreDryRun: vi.fn(),
  resumeInstahyre: vi.fn(),
}));

const STATE = {
  enabled: false,
  dry_run: true,
  running: false,
  clicks_today: 0,
  would_click_today: 2,
  max_per_day: 10,
  min_score: 70,
  hours: "10:00-20:00",
  paused: null,
  next_run_at: null,
  ran_today: false,
  dry_ran_today: true,
  eligible: 3,
  log: [
    {
      at: "2026-12-14T06:00:00+00:00",
      action: "would click 'Interested'",
      role: "React Developer",
      company: "Zeta",
    },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  getInstahyre.mockResolvedValue(STATE);
});

describe("Instahyre clicker card", () => {
  it("starts OFF and in DRY-RUN, with today's count and the last actions", async () => {
    render(<InstahyrePanel />);
    expect(await screen.findByRole("switch", { name: "Instahyre clicker OFF" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: /DRY-RUN/ })).toBeChecked();
    expect(screen.getByText("DRY RUN")).toBeInTheDocument();
    expect(screen.getByText("2 would-click (dry run) · 0/10 real")).toBeInTheDocument();
    expect(screen.getByText("Waiting jobs (score ≥ 70)").nextSibling).toHaveTextContent("3");
    expect(screen.getByText(/would click 'Interested' · React Developer at Zeta/)).toBeInTheDocument();
  });

  it("the switch turns it on; Dry run now starts a dry run", async () => {
    setInstahyreEnabled.mockResolvedValue({ ...STATE, enabled: true });
    startInstahyreDryRun.mockResolvedValue({ started: true });
    render(<InstahyrePanel />);
    await userEvent.click(await screen.findByRole("switch", { name: "Instahyre clicker OFF" }));
    expect(setInstahyreEnabled).toHaveBeenCalledWith(true);
    expect(await screen.findByRole("switch", { name: "Instahyre clicker ON" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Dry run now" }));
    expect(startInstahyreDryRun).toHaveBeenCalled();
  });

  it("real clicks need a confirmation", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<InstahyrePanel />);
    await userEvent.click(await screen.findByRole("switch", { name: /DRY-RUN/ }));
    expect(confirm).toHaveBeenCalled();
    expect(setInstahyreDryRun).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    setInstahyreDryRun.mockResolvedValue({ ...STATE, dry_run: false });
    await userEvent.click(screen.getByRole("switch", { name: /DRY-RUN/ }));
    expect(setInstahyreDryRun).toHaveBeenCalledWith(false);
    expect(await screen.findByText("REAL CLICKS")).toBeInTheDocument();
    confirm.mockRestore();
  });

  it("a safety stop shows in red with Resume now; a refused dry run shows why", async () => {
    getInstahyre.mockResolvedValue({ ...STATE, paused: "paused until Mon 21 Dec 11:00: captcha: a CAPTCHA" });
    resumeInstahyre.mockResolvedValue({ ...STATE, paused: null });
    startInstahyreDryRun.mockRejectedValue(new Error("Only between 10:00 and 20:00"));
    render(<InstahyrePanel />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Instahyre clicker stopped: paused until Mon 21 Dec 11:00");
    await userEvent.click(within(alert).getByRole("button", { name: "Resume now" }));
    expect(resumeInstahyre).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByText(/Instahyre clicker stopped/)).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Dry run now" }));
    expect(await screen.findByText("Only between 10:00 and 20:00")).toBeInTheDocument();
  });
});
