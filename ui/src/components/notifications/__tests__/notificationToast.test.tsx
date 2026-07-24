import { describe, it, expect, vi } from "vitest";
import { raiseNotificationToast } from "../notificationToast";

describe("raiseNotificationToast", () => {
  it("raises one toast per unique notification", () => {
    const toast = { info: vi.fn(), error: vi.fn() };
    const seen = new Set<string>();
    const ev = {
      type: "notification",
      id: "n1",
      notification_type: "meeting_processed",
      title: "Done",
      body: "ready",
    };
    raiseNotificationToast(toast as any, ev as any, seen);
    raiseNotificationToast(toast as any, ev as any, seen); // duplicate id
    expect(toast.info).toHaveBeenCalledTimes(1);
  });

  it("uses error styling for failures", () => {
    const toast = { info: vi.fn(), error: vi.fn() };
    const seen = new Set<string>();
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        id: "n2",
        notification_type: "meeting_failed",
        title: "Failed",
      } as any,
      seen,
    );
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.info).not.toHaveBeenCalled();
  });

  it("dedups on the server dedup_key even when other fields differ (real production path)", () => {
    const toast = { info: vi.fn(), error: vi.fn() };
    const seen = new Set<string>();
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        notification_type: "digest",
        dedup_key: "digest:2026-07-24",
        title: "Today's digest",
      } as any,
      seen,
    );
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        notification_type: "digest",
        dedup_key: "digest:2026-07-24",
        title: "A different title for the same dedup key",
      } as any,
      seen,
    );
    expect(toast.info).toHaveBeenCalledTimes(1);
  });

  it("toasts twice for id-less events with different dedup_key (e.g. task reminders on different days)", () => {
    const toast = { info: vi.fn(), error: vi.fn() };
    const seen = new Set<string>();
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        notification_type: "task_reminder",
        dedup_key: "task_reminder:t1:2026-07-23",
        title: "Reminder: follow up",
      } as any,
      seen,
    );
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        notification_type: "task_reminder",
        dedup_key: "task_reminder:t1:2026-07-24",
        title: "Reminder: follow up",
      } as any,
      seen,
    );
    expect(toast.info).toHaveBeenCalledTimes(2);
  });

  it("prefers dedup_key over id when both are present", () => {
    const toast = { info: vi.fn(), error: vi.fn() };
    const seen = new Set<string>();
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        id: "n3",
        notification_type: "meeting_processed",
        dedup_key: "meeting_processed:m1",
        title: "Done",
      } as any,
      seen,
    );
    raiseNotificationToast(
      toast as any,
      {
        type: "notification",
        id: "n4", // different id, same dedup_key — must still collapse
        notification_type: "meeting_processed",
        dedup_key: "meeting_processed:m1",
        title: "Done again",
      } as any,
      seen,
    );
    expect(toast.info).toHaveBeenCalledTimes(1);
  });
});
