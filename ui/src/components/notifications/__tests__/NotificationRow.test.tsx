import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { NotificationRow } from "../NotificationRow";
import type { AppNotification } from "../../../lib/types";

const base: AppNotification = {
  id: "n1",
  type: "meeting_failed",
  priority: "high",
  reference_type: "meeting",
  reference_id: "m1",
  channels: ["in_app"],
  group_key: null,
  title: "Failed",
  body: "boom",
  status: "unread",
  read_at: null,
  snoozed_until: null,
  sent_at: 1,
  created_at: 1,
};

describe("NotificationRow", () => {
  it("shows severity + unread state and title", () => {
    render(
      <NotificationRow n={base} onDismiss={() => {}} onClick={() => {}} />,
    );
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByTestId("severity-stripe").dataset.priority).toBe("high");
    expect(screen.getByTestId("notification-row").dataset.unread).toBe("true");
  });

  it("routes clicks correctly", () => {
    const onClick = vi.fn();
    const onDismiss = vi.fn();
    render(
      <NotificationRow n={base} onDismiss={onDismiss} onClick={onClick} />,
    );
    fireEvent.click(screen.getByTestId("notification-body"));
    expect(onClick).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByLabelText("Dismiss notification"));
    expect(onDismiss).toHaveBeenCalledWith("n1");
    expect(onClick).toHaveBeenCalledTimes(1); // dismiss did not bubble to row click
  });

  it('shows "Mark done" for an action_item row and calls onComplete', () => {
    const onComplete = vi.fn();
    const actionItemNotification: AppNotification = {
      ...base,
      reference_type: "action_item",
    };
    render(
      <NotificationRow
        n={actionItemNotification}
        onDismiss={() => {}}
        onClick={() => {}}
        onComplete={onComplete}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Mark done" }));
    expect(onComplete).toHaveBeenCalledWith(actionItemNotification);
  });

  it('does not show "Mark done" for a non-action_item row', () => {
    const onComplete = vi.fn();
    render(
      <NotificationRow
        n={base}
        onDismiss={() => {}}
        onClick={() => {}}
        onComplete={onComplete}
      />,
    );
    expect(
      screen.queryByRole("button", { name: "Mark done" }),
    ).not.toBeInTheDocument();
  });

  it("calls onSnooze(id, 60) when the 1 hour snooze option is selected", () => {
    const onSnooze = vi.fn();
    render(
      <NotificationRow
        n={base}
        onDismiss={() => {}}
        onClick={() => {}}
        onSnooze={onSnooze}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Snooze" }));
    fireEvent.click(screen.getByRole("button", { name: "1 hour" }));
    expect(onSnooze).toHaveBeenCalledWith("n1", 60);
  });
});
