import type { AppNotification } from "../../lib/types";

/**
 * Splits a list of notifications into "today" and "earlier" buckets by
 * local-day of `created_at` (epoch seconds). The cutoff is local midnight
 * of `nowMs`; items at or after the cutoff are "today".
 */
export function bucketByDay(items: AppNotification[], nowMs: number) {
  const midnight = new Date(nowMs);
  midnight.setHours(0, 0, 0, 0);
  const cutoff = midnight.getTime() / 1000; // seconds
  const today: AppNotification[] = [];
  const earlier: AppNotification[] = [];
  for (const n of items) (n.created_at >= cutoff ? today : earlier).push(n);
  return { today, earlier };
}
