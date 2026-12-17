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
    expect(screen.getByText("Needs review")).toBeInTheDocument();
  });
  it("uses plain words, never the API's internal names", () => {
    render(<StatusBadge status="apply_manually" />);
    expect(screen.getByText("Apply on website")).toBeInTheDocument();
  });
  it("an unknown status still renders", () => {
    render(<StatusBadge status="something_new" />);
    expect(screen.getByText("Something new")).toBeInTheDocument();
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
  it("ErrorBox explains in plain words and has a Try again button", async () => {
    const retry = vi.fn();
    render(
      <ErrorBox error="Cannot reach the backend at http://localhost:8010. Is it running?" onRetry={retry} />,
    );
    expect(screen.getByText("The app's server is not answering.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
  });
  it("ErrorBox shows a plain message as it is", () => {
    render(<ErrorBox error="Job 9999 not found" />);
    expect(screen.getByText("Job 9999 not found")).toBeInTheDocument();
    expect(screen.queryByText("Details")).toBeNull();
  });
  it("ErrorBox hides a stack trace under Details", () => {
    const trace = 'Traceback (most recent call last):\n  File "app.py", line 1\nTargetClosedError: boom';
    render(<ErrorBox error={trace} />);
    expect(screen.getByText("Something went wrong.")).toBeInTheDocument();
    expect(screen.getByText(/Please try again/)).toBeInTheDocument();
    expect(screen.getByText(/TargetClosedError/).closest("details")).not.toBeNull();
  });
  it("ErrorBox shows nothing without an error", () => {
    const { container } = render(<ErrorBox error={null} />);
    expect(container).toBeEmptyDOMElement();
  });
  it("says when emails are really sent, and warns in test mode", () => {
    const { rerender } = render(<DryRunBadge dryRun={false} />);
    expect(screen.getByText("Live: emails are really sent")).toBeInTheDocument();
    rerender(<DryRunBadge dryRun />);
    expect(screen.getByText("DRY RUN: nothing is really sent")).toBeInTheDocument();
  });
});

describe("Button", () => {
  it("shows its busy text while busy", () => {
    render(
      <Button busy busyText="Sending...">
        Send
      </Button>,
    );
    expect(screen.getByRole("button", { name: "Sending..." })).toBeDisabled();
  });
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
