import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Button from "@/components/Button";
import Nav from "@/components/Nav";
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
  it("labels are words", () => {
    expect(statusLabel("needs_review")).toBe("needs review");
    expect(statusLabel("applied")).toBe("I applied");
    expect(statusLabel(undefined)).toBe("unknown");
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
  it("marks the current page and folds into a Menu button on a phone", async () => {
    render(<Nav />);
    const current = screen.getAllByRole("link", { name: "Apply manually" })[0];
    expect(current).toHaveAttribute("aria-current", "page");
    const menu = screen.getByRole("button", { name: "Menu" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(menu);
    expect(screen.getByRole("button", { name: "Close" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByRole("link", { name: "Stats" })).toHaveLength(2); // desktop + phone list
  });
});
