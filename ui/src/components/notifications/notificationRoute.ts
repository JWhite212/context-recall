import type { AppNotification } from "../../lib/types";

/** Maps a notification's referenced object to a route, or null if there's nowhere to go. */
export function routeFor(
  n: Pick<AppNotification, "reference_type" | "reference_id">,
): string | null {
  const { reference_type, reference_id } = n;
  if (reference_type === "action_item") return "/action-items";
  if (reference_type === "prep") return "/calendar";
  if (reference_type === "meeting" && reference_id)
    return `/meetings/${reference_id}`;
  return null;
}
