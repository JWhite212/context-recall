import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  render,
  screen,
  waitFor,
  fireEvent,
  within,
} from "@testing-library/react";

import { NotificationPanel } from "../NotificationPanel";
import { NotificationBadge } from "../NotificationBadge";
import { useAppStore } from "../../../stores/appStore";
import { makeWrapper } from "../../../test/queryWrapper";

interface Row {
  id: string;
  type: string;
  title: string;
  status: string;
  created_at: number;
  body: string | null;
  priority: string;
  reference_type: string | null;
  reference_id: string | null;
  channels: string[];
  group_key: string | null;
  read_at: number | null;
  snoozed_until: number | null;
  sent_at: number | null;
}

function row(partial: Partial<Row>): Row {
  return {
    id: "n1",
    type: "meeting_processed",
    title: "Notes ready",
    status: "unread",
    created_at: 1_600_000_000, // fixed epoch — deterministic test input
    body: null,
    priority: "normal",
    reference_type: null,
    reference_id: null,
    channels: ["in_app"],
    group_key: null,
    read_at: null,
    snoozed_until: null,
    sent_at: null,
    ...partial,
  };
}

/** A stateful fetch stub that mutates an in-memory row set like the real API. */
function installFetch(
  initial: Row[],
  options: {
    /** due_today/overdue counts served by /api/action-items/summary. */
    summary?: { due_today: number; overdue: number };
    /** Force PATCH /api/notifications/:id to fail (for rollback tests). */
    failNotificationPatch?: boolean;
  } = {},
) {
  const rows = [...initial];
  const summary = options.summary ?? { due_today: 0, overdue: 0 };
  const json = (b: unknown, status = 200) =>
    new Response(JSON.stringify(b), {
      status,
      headers: { "content-type": "application/json" },
    });

  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();
      const method = init?.method ?? "GET";

      if (url.includes("/api/notifications/unread-count")) {
        return json({
          count: rows.filter((r) => r.status === "unread").length,
        });
      }
      if (url.includes("/api/notifications/read-all") && method === "POST") {
        let updated = 0;
        for (const r of rows)
          if (r.status === "unread") {
            r.status = "read";
            updated++;
          }
        return json({ updated });
      }
      if (url.includes("/api/notifications/clear-all") && method === "POST") {
        let updated = 0;
        for (const r of rows)
          if (r.status !== "dismissed") {
            r.status = "dismissed";
            updated++;
          }
        return json({ updated });
      }
      if (url.includes("/api/action-items/summary")) {
        return json(summary);
      }
      if (url.match(/\/api\/action-items\/[^/?]+$/) && method === "PATCH") {
        summary.due_today = Math.max(0, summary.due_today - 1);
        return json({ status: "done" });
      }
      const patch = url.match(/\/api\/notifications\/([^/?]+)$/);
      if (patch && method === "PATCH") {
        if (options.failNotificationPatch) return json({ error: "boom" }, 500);
        const id = decodeURIComponent(patch[1]);
        const body = JSON.parse((init?.body as string) || "{}");
        const target = rows.find((r) => r.id === id);
        if (target && body.action === "dismiss") target.status = "dismissed";
        if (target && body.action === "read") target.status = "read";
        return json({ status: body.action });
      }
      if (url.includes("/api/notifications")) {
        return json({
          notifications: rows.filter((r) => r.status !== "dismissed"),
        });
      }
      return json({});
    },
  );
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function openPanel() {
  fireEvent(window, new Event("toggle-notifications"));
}

describe("NotificationPanel", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => useAppStore.setState({ unreadNotifications: 0 }));
  afterEach(() => {
    globalThis.fetch = originalFetch;
    useAppStore.setState({ unreadNotifications: 0 });
  });

  it("marks all read and zeroes the badge", async () => {
    const fetchMock = installFetch([
      row({ id: "a", title: "Notes ready" }),
      row({ id: "b", type: "task_overdue", title: "Task overdue" }),
    ]);
    useAppStore.setState({ unreadNotifications: 2 });

    render(<NotificationPanel />, { wrapper: makeWrapper() });
    openPanel();
    await screen.findByText("Notes ready");

    fireEvent.click(screen.getByRole("button", { name: "Mark all read" }));

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([u, i]) =>
            u.toString().includes("/read-all") &&
            (i as RequestInit)?.method === "POST",
        ),
      ).toBe(true),
    );
    await waitFor(() =>
      expect(useAppStore.getState().unreadNotifications).toBe(0),
    );
  });

  it("opening the panel does NOT auto-mark everything read", async () => {
    const fetchMock = installFetch([
      row({ id: "a", title: "Notes ready" }),
      row({ id: "b", type: "task_overdue", title: "Task overdue" }),
    ]);
    useAppStore.setState({ unreadNotifications: 2 });

    render(<NotificationPanel />, { wrapper: makeWrapper() });
    openPanel();
    await screen.findByText("Notes ready");

    // Give any (incorrect) auto-mark-all effect a chance to fire.
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([u]) =>
          u.toString().includes("/api/notifications"),
        ),
      ).toBe(true),
    );

    expect(
      fetchMock.mock.calls.some(([u]) => u.toString().includes("/read-all")),
    ).toBe(false);
    expect(useAppStore.getState().unreadNotifications).toBe(2);
  });

  it("clicking a row marks only that item read and navigates by reference", async () => {
    const fetchMock = installFetch([
      row({
        id: "a",
        title: "Notes ready",
        reference_type: "meeting",
        reference_id: "m1",
      }),
      row({ id: "b", type: "task_overdue", title: "Task overdue" }),
    ]);
    useAppStore.setState({ unreadNotifications: 2 });

    render(<NotificationPanel />, { wrapper: makeWrapper() });
    openPanel();
    await screen.findByText("Notes ready");

    const targetRow = screen.getByText("Notes ready").closest("li")!;
    fireEvent.click(within(targetRow).getByTestId("notification-body"));

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([u, i]) => {
          const url = u.toString();
          const body = (i as RequestInit)?.body;
          return (
            url.endsWith("/api/notifications/a") &&
            (i as RequestInit)?.method === "PATCH" &&
            typeof body === "string" &&
            JSON.parse(body).action === "read"
          );
        }),
      ).toBe(true),
    );

    // Only the clicked item was marked read — not a bulk read-all.
    expect(
      fetchMock.mock.calls.some(([u]) => u.toString().includes("/read-all")),
    ).toBe(false);

    await waitFor(() =>
      expect(useAppStore.getState().unreadNotifications).toBe(1),
    );
  });

  it("filter chips filter the visible rows", async () => {
    installFetch([
      row({ id: "a", type: "meeting_processed", title: "Notes ready" }),
      row({ id: "b", type: "task_overdue", title: "Task overdue" }),
    ]);

    render(<NotificationPanel />, { wrapper: makeWrapper() });
    openPanel();
    await screen.findByText("Notes ready");
    expect(screen.getByText("Task overdue")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Meetings" }));

    expect(screen.getByText("Notes ready")).toBeInTheDocument();
    expect(screen.queryByText("Task overdue")).not.toBeInTheDocument();
  });

  it("dismiss removes a row", async () => {
    installFetch([
      row({ id: "a", title: "Notes ready" }),
      row({ id: "b", type: "insight", title: "Risk flagged" }),
    ]);

    render(<NotificationPanel />, { wrapper: makeWrapper() });
    openPanel();
    await screen.findByText("Risk flagged");

    const riskRow = screen.getByText("Risk flagged").closest("li")!;
    fireEvent.click(
      within(riskRow).getByRole("button", { name: "Dismiss notification" }),
    );

    await waitFor(() =>
      expect(screen.queryByText("Risk flagged")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("Notes ready")).toBeInTheDocument();
  });

  it("marking an action-item notification done refreshes the digest card counts", async () => {
    installFetch(
      [
        row({
          id: "a",
          type: "task_reminder",
          title: "Follow up with Bob",
          reference_type: "action_item",
          reference_id: "ai1",
        }),
      ],
      { summary: { due_today: 2, overdue: 1 } },
    );

    render(<NotificationPanel />, { wrapper: makeWrapper() });
    openPanel();
    await screen.findByText("Follow up with Bob");

    // DigestCard mounts alongside the list and shows the initial counts.
    await screen.findByText(/2 due today/i);

    const targetRow = screen.getByText("Follow up with Bob").closest("li")!;
    fireEvent.click(
      within(targetRow).getByRole("button", { name: "Mark done" }),
    );

    // The stub decrements due_today by 1 once the action item is patched;
    // the digest card must refetch (not just the notification list).
    await waitFor(() =>
      expect(screen.getByText(/1 due today/i)).toBeInTheDocument(),
    );
  });

  it("rolls back the optimistic badge decrement when dismiss fails", async () => {
    installFetch([row({ id: "a", title: "Notes ready" })], {
      failNotificationPatch: true,
    });
    useAppStore.setState({ unreadNotifications: 1 });

    render(<NotificationPanel />, { wrapper: makeWrapper() });
    openPanel();
    await screen.findByText("Notes ready");

    const targetRow = screen.getByText("Notes ready").closest("li")!;
    fireEvent.click(
      within(targetRow).getByRole("button", { name: "Dismiss notification" }),
    );

    // Optimistic decrement fires immediately...
    await waitFor(() =>
      expect(useAppStore.getState().unreadNotifications).toBe(0),
    );
    // ...but the failed request must re-fetch the authoritative count
    // rather than leaving the badge permanently under-counted.
    await waitFor(() =>
      expect(useAppStore.getState().unreadNotifications).toBe(1),
    );
  });

  it("NotificationBadge reflects the single store source", () => {
    useAppStore.setState({ unreadNotifications: 3 });
    const { rerender } = render(<NotificationBadge />, {
      wrapper: makeWrapper(),
    });
    expect(screen.getByText("3")).toBeInTheDocument();

    useAppStore.setState({ unreadNotifications: 0 });
    rerender(<NotificationBadge />);
    expect(screen.queryByText("3")).not.toBeInTheDocument();
  });
});
