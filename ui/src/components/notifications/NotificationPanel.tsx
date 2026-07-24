import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import {
  getNotifications,
  getUnreadCount,
  dismissNotification,
  markAllRead,
  clearAllNotifications,
  markNotificationRead,
  snoozeNotification,
  updateActionItem,
} from "../../lib/api";
import { useAppStore } from "../../stores/appStore";
import type { AppNotification } from "../../lib/types";
import { NotificationRow } from "./NotificationRow";
import { routeFor } from "./notificationRoute";
import { bucketByDay } from "./notificationBuckets";
import { DigestCard } from "./DigestCard";

/** Maps a notification type to the filter-chip category it belongs to. */
const CATEGORY: Record<string, string> = {
  meeting_processed: "meetings",
  meeting_failed: "failures",
  prep_ready: "calendar",
  insight: "insights",
  automation: "insights",
  task_overdue: "tasks",
  task_reminder: "tasks",
  digest: "tasks",
};

const CHIPS: { id: string; label: string }[] = [
  { id: "all", label: "All" },
  { id: "meetings", label: "Meetings" },
  { id: "failures", label: "Failures" },
  { id: "insights", label: "Insights" },
  { id: "calendar", label: "Calendar" },
  { id: "tasks", label: "Tasks" },
];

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

export function NotificationPanel() {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("all");
  const queryClient = useQueryClient();
  const setUnreadNotifications = useAppStore((s) => s.setUnreadNotifications);
  const decrementNotifications = useAppStore((s) => s.decrementNotifications);

  // Listen for the global toggle-notifications custom event.
  useEffect(() => {
    const handler = () => setOpen((prev) => !prev);
    window.addEventListener("toggle-notifications", handler);
    return () => window.removeEventListener("toggle-notifications", handler);
  }, []);

  // Fetch notifications (only when the panel is open). The API already
  // excludes dismissed rows by default.
  const { data } = useQuery({
    queryKey: ["notifications"],
    queryFn: () => getNotifications(100),
    enabled: open,
    refetchInterval: open ? 10_000 : false,
  });

  // Poll the unread count into the single store source.
  useQuery({
    queryKey: ["notifications-unread"],
    queryFn: async () => {
      const res = await getUnreadCount();
      setUnreadNotifications(res.count);
      return res;
    },
    refetchInterval: 30_000,
  });

  const invalidate = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ["notifications"] });
    queryClient.invalidateQueries({ queryKey: ["notifications-unread"] });
  }, [queryClient]);

  const markAll = useMutation({
    mutationFn: () => markAllRead(),
    onMutate: () => setUnreadNotifications(0),
    onSuccess: invalidate,
  });

  const clearAll = useMutation({
    mutationFn: () => clearAllNotifications(),
    onMutate: () => setUnreadNotifications(0),
    onSuccess: invalidate,
  });

  const dismiss = useMutation({
    mutationFn: dismissNotification,
    onMutate: () => decrementNotifications(1),
    onSuccess: invalidate,
    onError: invalidate,
  });

  const readOne = useMutation({
    mutationFn: markNotificationRead,
    onMutate: () => decrementNotifications(1),
    onSuccess: invalidate,
    onError: invalidate,
  });

  const snooze = useMutation({
    mutationFn: ({ id, minutes }: { id: string; minutes: number }) =>
      snoozeNotification(id, minutes),
    onMutate: () => decrementNotifications(1),
    onSuccess: invalidate,
    onError: invalidate,
  });

  const complete = useMutation({
    mutationFn: async (n: AppNotification) => {
      if (n.reference_id)
        await updateActionItem(n.reference_id, { status: "done" });
      await dismissNotification(n.id);
    },
    onSuccess: () => {
      invalidate();
      queryClient.invalidateQueries({ queryKey: ["action-items"] });
      queryClient.invalidateQueries({ queryKey: ["action-items-summary"] });
    },
  });

  const close = useCallback(() => setOpen(false), []);

  const navigate = useNavigate();
  const handleRowClick = useCallback(
    (n: AppNotification) => {
      if (n.status === "unread") readOne.mutate(n.id);
      const path = routeFor(n);
      if (path) {
        navigate(path);
        close();
      }
    },
    [readOne, navigate, close],
  );

  const notifications: AppNotification[] = useMemo(
    () =>
      (data?.notifications ?? []).filter(
        (n) =>
          n.status !== "dismissed" &&
          (filter === "all" || CATEGORY[n.type] === filter),
      ),
    [data, filter],
  );

  const { today, earlier } = useMemo(
    () => bucketByDay(notifications, Date.now()),
    [notifications],
  );

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            key="notification-backdrop"
            className="fixed inset-0 bg-black/30 z-40"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={close}
          />

          <motion.aside
            key="notification-panel"
            className="fixed right-0 top-0 bottom-0 w-[360px] bg-surface-raised border-l border-border z-50 flex flex-col"
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ type: "spring", damping: 25, stiffness: 200 }}
          >
            {/* Header */}
            <div className="flex items-center justify-between px-4 py-3 border-b border-border">
              <h2 className="text-lg font-semibold">Notifications</h2>
              <button
                onClick={close}
                className="p-1 rounded hover:bg-surface text-muted hover:text-foreground transition-colors"
                aria-label="Close notifications"
              >
                <CloseIcon />
              </button>
            </div>

            {/* Bulk actions */}
            <div className="flex items-center gap-2 px-4 py-2 border-b border-border">
              <button
                onClick={() => markAll.mutate()}
                className="text-xs px-2 py-1 rounded hover:bg-surface text-muted hover:text-foreground transition-colors"
              >
                Mark all read
              </button>
              <button
                onClick={() => clearAll.mutate()}
                className="text-xs px-2 py-1 rounded hover:bg-surface text-muted hover:text-foreground transition-colors"
              >
                Clear all
              </button>
            </div>

            {/* Filter chips */}
            <div className="flex flex-wrap gap-1.5 px-4 py-2 border-b border-border">
              {CHIPS.map((chip) => (
                <button
                  key={chip.id}
                  onClick={() => setFilter(chip.id)}
                  aria-pressed={filter === chip.id}
                  className={`text-xs px-2 py-0.5 rounded-full border transition-colors ${
                    filter === chip.id
                      ? "bg-accent/20 text-accent border-accent/40"
                      : "border-border text-muted hover:text-foreground"
                  }`}
                >
                  {chip.label}
                </button>
              ))}
            </div>

            <DigestCard open={open} />

            {/* Scrollable list */}
            <div className="flex-1 overflow-y-auto">
              {notifications.length === 0 ? (
                <p className="text-muted text-sm text-center py-8">
                  You&apos;re all caught up.
                </p>
              ) : (
                <>
                  {today.length > 0 && (
                    <div>
                      <h3 className="px-4 py-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
                        Today
                      </h3>
                      <ul className="divide-y divide-border">
                        {today.map((n) => (
                          <li key={n.id}>
                            <NotificationRow
                              n={n}
                              onDismiss={dismiss.mutate}
                              onClick={handleRowClick}
                              onSnooze={(id, minutes) =>
                                snooze.mutate({ id, minutes })
                              }
                              onComplete={complete.mutate}
                            />
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {earlier.length > 0 && (
                    <div>
                      <h3 className="px-4 py-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
                        Earlier
                      </h3>
                      <ul className="divide-y divide-border">
                        {earlier.map((n) => (
                          <li key={n.id}>
                            <NotificationRow
                              n={n}
                              onDismiss={dismiss.mutate}
                              onClick={handleRowClick}
                              onSnooze={(id, minutes) =>
                                snooze.mutate({ id, minutes })
                              }
                              onComplete={complete.mutate}
                            />
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              )}
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
