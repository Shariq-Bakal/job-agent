import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Button from "@/components/Button";
import Nav, { LINKS, isActive } from "@/components/Nav";
import { statusLabel, statusTone, scoreTone } from "@/lib/status";

vi.mock("next/navigation", () => ({ usePathname: () => "/apply" }));

describe("status colours (the design system)", () => {
  it.each([
    ["sent", "green"],
    ["interview", "green"],
    ["applied", "green"],
    ["needs_review", "amber"],
    ["apply_manually", "amber"],
    ["bounced", "red"],
    ["rejected", "grey"],
    ["skipped", "grey"],
    ["something_new", "grey"],
  ])("%s is %s", (status, tone) => {
    expect(statusTone(status)).toBe(tone);
  });
  it("labels are plain words, never internal names", () => {
    expect(statusLabel("needs_review")).toBe("Needs review");
    expect(statusLabel("apply_manually")).toBe("Apply on website");
    expect(statusLabel("dry_run")).toBe("Test only (not sent)");
    expect(statusLabel("applied")).toBe("Applied");
    expect(statusLabel("something_new")).toBe("Something new");
    expect(statusLabel(undefined)).toBe("Unknown");
  });
  it("match score colours", () => {
    expect([scoreTone(90), scoreTone(50), scoreTone(10), scoreTone(null)]).toEqual([
      "green",
      "amber",
      "grey",
      "grey",
    ]);
  });
});

describe("Button", () => {
  it("can't be clicked twice while its action is still running", async () => {
    let finish;
    const action = vi.fn(() => new Promise((resolve) => (finish = resolve)));
    render(<Button onClick={action}>Approve</Button>);
    const button = screen.getByRole("button", { name: "Approve" });
    await userEvent.click(button);
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    await userEvent.click(button);
    expect(action).toHaveBeenCalledOnce();
    await act(async () => finish());
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });
});

describe("Nav", () => {
  it("has the six places, in order", () => {
    expect(LINKS.map((l) => l.label)).toEqual([
      "Home",
      "Jobs",
      "Drafts",
      "Applications",
      "Replies",
      "Settings",
    ]);
  });
  it("highlights the menu item a page belongs to", () => {
    const [home, jobs, , applications] = LINKS;
    expect(isActive(home, "/")).toBe(true);
    expect(isActive(home, "/jobs")).toBe(false);
    expect(isActive(jobs, "/jobs/12")).toBe(true);
    expect(isActive(jobs, "/apply")).toBe(true); // Apply on website is part of Jobs
    expect(isActive(applications, "/stats")).toBe(true);
    expect(isActive(jobs, "/jobsx")).toBe(false);
  });
  it("marks the current page and folds into a Menu button on a phone", async () => {
    render(<Nav />);
    // /apply belongs to Jobs (sidebar link; the phone menu is folded)
    expect(screen.getByRole("link", { name: /Jobs/ })).toHaveAttribute("aria-current", "page");
    const menu = screen.getByRole("button", { name: "Menu" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(menu);
    expect(screen.getByRole("button", { name: "Close" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByRole("link", { name: /Settings/ })).toHaveLength(2); // sidebar + phone list
  });
});
