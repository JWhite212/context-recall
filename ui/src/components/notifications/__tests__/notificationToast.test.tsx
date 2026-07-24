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
});
