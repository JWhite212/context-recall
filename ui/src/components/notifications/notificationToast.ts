import type { WSEvent } from "../../lib/types";

type ToastLike = { info: (m: string) => void; error: (m: string) => void };

/** Raise a single governed toast for a WS `notification` event (deduped). */
export function raiseNotificationToast(
  toast: ToastLike,
  event: Extract<WSEvent, { type: "notification" }>,
  seen: Set<string>,
): void {
  const key =
    event.dedup_key ??
    event.id ??
    `${event.notification_type}:${event.reference_id ?? ""}`;
  if (seen.has(key)) return;
  seen.add(key);
  const msg = event.title ?? "Notification";
  if (event.notification_type === "meeting_failed") toast.error(msg);
  else toast.info(msg);
}
