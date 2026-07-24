import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";

import { NotificationsSection } from "../NotificationsSection";
import { makeWrapper } from "../../../test/queryWrapper";

const CONFIG = {
  notifications: {
    enabled: true,
    in_app: true,
    macos: true,
    macos_sound: false,
    webhook: { enabled: false, url: "", format: "slack" },
    email: {
      enabled: false,
      smtp_host: "",
      smtp_port: 587,
      smtp_user: "",
      smtp_password: "",
      from_address: "",
      to_address: "",
      max_per_day: 20,
    },
    muted_types: [],
    macos_min_priority: "normal",
    external_min_priority: "high",
    max_per_hour: 12,
    per_type_max_per_hour: {},
    quiet_hours_enabled: true,
    quiet_start: "22:00",
    quiet_end: "08:00",
    task_digest: "daily",
    digest_time: "08:00",
    overdue_recheck_minutes: 360,
    dedup_window_minutes: 60,
    retention_days: 30,
    dismissed_retention_days: 7,
    max_rows: 500,
    default_reminder_before_due: "1d",
    overdue_check_interval: "6h",
  },
};

describe("NotificationsSection", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn(async () => {
      return new Response(JSON.stringify(CONFIG), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;
  });

  it("renders the macOS sound toggle off from config", async () => {
    render(<NotificationsSection id="notifications-rules" />, {
      wrapper: makeWrapper(),
    });
    await waitFor(() =>
      expect(
        screen.getByRole("switch", {
          name: "Play sound with macOS banners",
        }),
      ).toHaveAttribute("aria-checked", "false"),
    );
  });

  it("PUTs notifications.macos_sound=true when toggled on", async () => {
    render(<NotificationsSection id="notifications-rules" />, {
      wrapper: makeWrapper(),
    });
    const sw = await screen.findByRole("switch", {
      name: "Play sound with macOS banners",
    });
    fireEvent.click(sw);

    await waitFor(() => {
      const put = fetchMock.mock.calls.find(
        ([, i]) => (i as RequestInit)?.method === "PUT",
      );
      expect(put).toBeTruthy();
    });
    const [, init] = fetchMock.mock.calls.find(
      ([, i]) => (i as RequestInit)?.method === "PUT",
    )!;
    const body = JSON.parse((init as RequestInit).body as string);
    expect(body.notifications.macos_sound).toBe(true);
  });

  it("mutes an event type by toggling it off (adds to muted_types)", async () => {
    render(<NotificationsSection id="notifications-rules" />, {
      wrapper: makeWrapper(),
    });
    const sw = await screen.findByRole("switch", { name: "Insights" });
    expect(sw).toHaveAttribute("aria-checked", "true");

    fireEvent.click(sw);

    await waitFor(() => {
      const put = fetchMock.mock.calls.find(
        ([, i]) => (i as RequestInit)?.method === "PUT",
      );
      expect(put).toBeTruthy();
    });
    const [, init] = fetchMock.mock.calls.find(
      ([, i]) => (i as RequestInit)?.method === "PUT",
    )!;
    const body = JSON.parse((init as RequestInit).body as string);
    expect(body.notifications.muted_types).toEqual(["insight"]);
  });
});
