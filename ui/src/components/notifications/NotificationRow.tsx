import { useState } from "react";
import { formatDistanceToNow } from "date-fns";

import type { AppNotification } from "../../lib/types";
import { iconFor, stripeClassFor } from "./notificationMeta";

function CloseIcon() {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <line x1="18" y1="6" x2="6" y2="18" />
      <line x1="6" y1="6" x2="18" y2="18" />
    </svg>
  );
}

/** Minutes from now until the next local 09:00 (today if before 9am, else tomorrow). */
function minutesUntilNext9am(): number {
  const now = new Date();
  const next9 = new Date(now);
  next9.setHours(9, 0, 0, 0);
  if (next9.getTime() <= now.getTime()) {
    next9.setDate(next9.getDate() + 1);
  }
  return Math.round((next9.getTime() - now.getTime()) / 60_000);
}

const SNOOZE_OPTIONS: { label: string; minutes: () => number }[] = [
  { label: "1 hour", minutes: () => 60 },
  { label: "3 hours", minutes: () => 180 },
  { label: "Tomorrow", minutes: minutesUntilNext9am },
];

export function NotificationRow({
  n,
  onDismiss,
  onClick,
  onSnooze,
  onComplete,
}: {
  n: AppNotification;
  onDismiss: (id: string) => void;
  onClick: (n: AppNotification) => void;
  onSnooze?: (id: string, minutes: number) => void;
  onComplete?: (n: AppNotification) => void;
}) {
  const unread = n.status === "unread";
  const [snoozeOpen, setSnoozeOpen] = useState(false);

  return (
    <div
      data-testid="notification-row"
      data-unread={String(unread)}
      className={`flex items-stretch ${unread ? "bg-accent/5" : "bg-surface"}`}
    >
      <span
        data-testid="severity-stripe"
        data-priority={n.priority}
        className={stripeClassFor(n.priority)}
      />
      <div className="flex items-start gap-2 flex-1 min-w-0 py-3 px-4">
        <span className="shrink-0 mt-0.5">{iconFor(n.type)}</span>
        <div className="flex-1 min-w-0">
          <button
            type="button"
            data-testid="notification-body"
            onClick={() => onClick(n)}
            className="w-full text-left"
          >
            <div className="flex items-center gap-1.5">
              {unread && (
                <span
                  className="h-1.5 w-1.5 rounded-full bg-accent shrink-0"
                  aria-hidden="true"
                />
              )}
              <p className="text-sm font-medium truncate">{n.title}</p>
            </div>
            {n.body && (
              <p className="text-xs text-muted mt-0.5 line-clamp-2">{n.body}</p>
            )}
            <p className="text-xs text-muted mt-1">
              {formatDistanceToNow(new Date(n.created_at * 1000), {
                addSuffix: true,
              })}
            </p>
          </button>
          {snoozeOpen && (
            <div className="flex items-center gap-1.5 mt-1.5">
              {SNOOZE_OPTIONS.map((opt) => (
                <button
                  key={opt.label}
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setSnoozeOpen(false);
                    onSnooze?.(n.id, opt.minutes());
                  }}
                  className="text-xs px-2 py-0.5 rounded border border-border text-muted hover:text-foreground hover:bg-surface-raised transition-colors"
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="shrink-0 flex items-center gap-1">
          {onComplete && n.reference_type === "action_item" && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onComplete(n);
              }}
              className="text-xs px-2 py-1 rounded hover:bg-surface-raised text-muted hover:text-foreground transition-colors"
            >
              Mark done
            </button>
          )}
          {onSnooze && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setSnoozeOpen((prev) => !prev);
              }}
              aria-expanded={snoozeOpen}
              className="text-xs px-2 py-1 rounded hover:bg-surface-raised text-muted hover:text-foreground transition-colors"
            >
              Snooze
            </button>
          )}
          <button
            onClick={(e) => {
              e.stopPropagation();
              onDismiss(n.id);
            }}
            className="shrink-0 p-1 rounded hover:bg-surface-raised text-muted hover:text-foreground transition-colors"
            aria-label="Dismiss notification"
          >
            <CloseIcon />
          </button>
        </div>
      </div>
    </div>
  );
}
