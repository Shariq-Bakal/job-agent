import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Button from "@/components/Button";
import { DryRunBadge, ErrorBox } from "@/components/Feedback";
import Pagination from "@/components/Pagination";
import StatusBadge from "@/components/StatusBadge";

describe("StatusBadge", () => {
  it("shows the status in words", () => {
    render(<StatusBadge status="needs_review" />);
    expect(screen.getByText("needs review")).toBeInTheDocument();
  });
  it("an unknown status still renders", () => {
    render(<StatusBadge status="something_new" />);
    expect(screen.getByText("something new")).toBeInTheDocument();
  });
});

describe("Pagination", () => {
  it("moves between pages and disables the ends", async () => {
    const onChange = vi.fn();
    const { rerender } = render(<Pagination page={1} limit={20} total={45} onChange={onChange} />);
    expect(screen.getByText("Page 1 of 3 (45 total)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Prev/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(onChange).toHaveBeenCalledWith(2);

    rerender(<Pagination page={3} limit={20} total={45} onChange={onChange} />);
    expect(screen.getByRole("button", { name: /Next/ })).toBeDisabled();
  });
  it("no results is still 'page 1 of 1'", () => {
    render(<Pagination page={1} limit={20} total={0} onChange={() => {}} />);
    expect(screen.getByText("Page 1 of 1 (0 total)")).toBeInTheDocument();
  });
});

describe("Feedback", () => {
  it("ErrorBox shows the message and a Retry button", async () => {
    const retry = vi.fn();
    render(<ErrorBox error="Cannot reach the backend" onRetry={retry} />);
    expect(screen.getByText("Cannot reach the backend")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
  });
  it("ErrorBox shows nothing without an error", () => {
    const { container } = render(<ErrorBox error={null} />);
    expect(container).toBeEmptyDOMElement();
  });
  it("says loudly when emails are really sent", () => {
    render(<DryRunBadge dryRun={false} />);
    expect(screen.getByText("LIVE: emails are really sent")).toBeInTheDocument();
  });
});

describe("Button", () => {
  it("is disabled and says Working... while busy (no double clicks)", async () => {
    const click = vi.fn();
    render(
      <Button busy onClick={click}>
        Approve
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Working..." });
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(click).not.toHaveBeenCalled();
  });
});
