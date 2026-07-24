import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  setAuthToken,
  getNotifications,
  markAllRead,
  clearAllNotifications,
  dismissNotification,
  markNotificationRead,
  snoozeNotification,
} from "../api";

const originalFetch = globalThis.fetch;

beforeEach(() => setAuthToken("t"));
afterEach(() => {
  globalThis.fetch = originalFetch;
});

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("notifications api", () => {
  it("getNotifications passes limit, type and include_dismissed", async () => {
    const calls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      calls.push(input.toString());
      return json({ notifications: [] });
    }) as unknown as typeof fetch;

    await getNotifications(25, {
      type: "meeting_failed",
      includeDismissed: true,
    });
    expect(calls[0]).toContain("/api/notifications?");
    expect(calls[0]).toContain("limit=25");
    expect(calls[0]).toContain("type=meeting_failed");
    expect(calls[0]).toContain("include_dismissed=true");
  });

  it("getNotifications passes status filter", async () => {
    const calls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      calls.push(input.toString());
      return json({ notifications: [] });
    }) as unknown as typeof fetch;

    await getNotifications(50, { status: "unread" });
    expect(calls[0]).toContain("status=unread");
  });

  it("getNotifications omits optional params when not given", async () => {
    const calls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      calls.push(input.toString());
      return json({ notifications: [] });
    }) as unknown as typeof fetch;

    await getNotifications();
    expect(calls[0]).toContain("limit=50");
    expect(calls[0]).not.toContain("type=");
    expect(calls[0]).not.toContain("include_dismissed");
  });

  it("markAllRead POSTs the type filter", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: input.toString(), init });
        return json({ updated: 3 });
      },
    ) as unknown as typeof fetch;

    const res = await markAllRead("task_overdue");
    expect(res.updated).toBe(3);
    const call = calls.find((c) => c.init?.method === "POST")!;
    expect(call.url).toContain("/api/notifications/read-all");
    expect(JSON.parse(call.init?.body as string)).toEqual({
      type: "task_overdue",
    });
  });

  it("markAllRead sends an empty body when no type", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: input.toString(), init });
        return json({ updated: 0 });
      },
    ) as unknown as typeof fetch;

    await markAllRead();
    const call = calls.find((c) => c.init?.method === "POST")!;
    expect(JSON.parse(call.init?.body as string)).toEqual({});
  });

  it("clearAllNotifications POSTs to clear-all", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: input.toString(), init });
        return json({ updated: 5 });
      },
    ) as unknown as typeof fetch;

    const res = await clearAllNotifications();
    expect(res.updated).toBe(5);
    const call = calls.find((c) => c.init?.method === "POST")!;
    expect(call.url).toContain("/api/notifications/clear-all");
  });

  it("dismissNotification PATCHes action=dismiss", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: input.toString(), init });
        return json({ status: "dismissed" });
      },
    ) as unknown as typeof fetch;

    await dismissNotification("n1");
    expect(calls[0].url).toContain("/api/notifications/n1");
    expect(calls[0].init?.method).toBe("PATCH");
    expect(JSON.parse(calls[0].init?.body as string)).toEqual({
      action: "dismiss",
    });
  });

  it("markNotificationRead PATCHes action=read", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: input.toString(), init });
        return json({ status: "read" });
      },
    ) as unknown as typeof fetch;

    await markNotificationRead("n2");
    expect(JSON.parse(calls[0].init?.body as string)).toEqual({
      action: "read",
    });
  });

  it("snoozeNotification PATCHes action=snooze with minutes", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: input.toString(), init });
        return json({ status: "unread", snoozed_until: 123 });
      },
    ) as unknown as typeof fetch;

    await snoozeNotification("n3", 30);
    expect(JSON.parse(calls[0].init?.body as string)).toEqual({
      action: "snooze",
      snooze_minutes: 30,
    });
  });
});
