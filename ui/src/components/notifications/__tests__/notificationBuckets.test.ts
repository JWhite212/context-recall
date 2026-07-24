import { describe, it, expect } from "vitest";
import { bucketByDay } from "../notificationBuckets";

describe("bucketByDay", () => {
  it("splits on local midnight", () => {
    const now = new Date(2026, 6, 24, 10, 0, 0).getTime(); // local
    const todayItem = {
      created_at: new Date(2026, 6, 24, 9, 0, 0).getTime() / 1000,
    } as any;
    const earlierItem = {
      created_at: new Date(2026, 6, 23, 23, 0, 0).getTime() / 1000,
    } as any;
    const { today, earlier } = bucketByDay([todayItem, earlierItem], now);
    expect(today).toHaveLength(1);
    expect(earlier).toHaveLength(1);
  });
});
