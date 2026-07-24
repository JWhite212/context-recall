import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getConfig, updateConfig } from "../../lib/api";
import { useToast } from "../common/Toast";
import type { NotificationsConfig } from "../../lib/types";

function Toggle({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
        checked ? "bg-accent" : "bg-border"
      }`}
    >
      <span
        className={`inline-block h-3.5 w-3.5 rounded-full bg-white transition-transform ${
          checked ? "translate-x-[18px]" : "translate-x-[2px]"
        }`}
      />
    </button>
  );
}

const NOTIFY_TYPES: { type: string; label: string }[] = [
  { type: "meeting_processed", label: "Meeting processed" },
  { type: "meeting_failed", label: "Meeting failed" },
  { type: "prep_ready", label: "Meeting prep ready" },
  { type: "insight", label: "Insights" },
  { type: "automation", label: "Automations" },
  { type: "task_overdue", label: "Task overdue" },
  { type: "task_reminder", label: "Task reminders" },
  { type: "digest", label: "Daily digest" },
];

/** Settings panel: per-type mute, quiet hours, macOS sound, and the hourly cap. */
export function NotificationsSection({ id }: { id?: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const { data: config } = useQuery({
    queryKey: ["config"],
    queryFn: getConfig,
  });
  const n = config?.notifications;

  const save = useMutation({
    mutationFn: (patch: Partial<NotificationsConfig>) =>
      updateConfig({ notifications: patch }),
    onSuccess: (data) => {
      queryClient.setQueryData(["config"], data);
      toast.success("Notification settings saved.");
    },
    onError: () => toast.error("Failed to save notification settings."),
  });

  if (!n) return null;

  const muted = n.muted_types ?? [];
  const isMuted = (t: string) => muted.includes(t);
  const toggleType = (t: string, enabled: boolean) => {
    const next = enabled ? muted.filter((x) => x !== t) : [...muted, t];
    save.mutate({ muted_types: next });
  };

  return (
    <fieldset
      id={id}
      className="scroll-mt-20 rounded-xl bg-surface-raised border border-border p-5"
    >
      <legend className="sr-only">Notification rules</legend>
      <h2 className="text-sm font-medium text-text-primary">
        Notification rules
      </h2>
      <p className="text-xs text-text-muted mt-1">
        Choose which events notify you, silence banners overnight, and cap how
        often you&apos;re interrupted.
      </p>

      <div className="divide-y divide-border mt-3">
        <div className="py-3 flex items-center justify-between">
          <span className="text-sm text-text-secondary">
            Play sound with macOS banners
          </span>
          <Toggle
            checked={n.macos_sound}
            onChange={(v) => save.mutate({ macos_sound: v })}
            label="Play sound with macOS banners"
          />
        </div>

        <div className="py-3 flex items-center justify-between">
          <span className="text-sm text-text-secondary">Quiet hours</span>
          <Toggle
            checked={n.quiet_hours_enabled}
            onChange={(v) => save.mutate({ quiet_hours_enabled: v })}
            label="Quiet hours"
          />
        </div>

        <div className="py-3 flex items-center justify-between gap-4">
          <span className="text-sm text-text-secondary">
            Quiet hours window
          </span>
          <div className="flex items-center gap-2">
            <input
              type="time"
              aria-label="Quiet hours start"
              value={n.quiet_start}
              onChange={(e) => save.mutate({ quiet_start: e.target.value })}
              className="rounded-md bg-surface border border-border px-2 py-1 text-sm"
            />
            <span className="text-xs text-text-muted">to</span>
            <input
              type="time"
              aria-label="Quiet hours end"
              value={n.quiet_end}
              onChange={(e) => save.mutate({ quiet_end: e.target.value })}
              className="rounded-md bg-surface border border-border px-2 py-1 text-sm"
            />
          </div>
        </div>

        <div className="py-3 flex items-center justify-between">
          <span className="text-sm text-text-secondary">
            Max notifications per hour
          </span>
          <input
            type="number"
            min={1}
            step={1}
            aria-label="Max notifications per hour"
            value={n.max_per_hour}
            onChange={(e) =>
              save.mutate({ max_per_hour: Number(e.target.value) })
            }
            className="w-24 text-right rounded-md bg-surface border border-border px-2 py-1 text-sm"
          />
        </div>

        <div className="py-3">
          <p className="text-xs font-medium text-text-secondary mb-2">
            Notify me about
          </p>
          <div className="flex flex-col gap-2">
            {NOTIFY_TYPES.map((t) => (
              <div key={t.type} className="flex items-center justify-between">
                <span className="text-sm text-text-secondary">{t.label}</span>
                <Toggle
                  checked={!isMuted(t.type)}
                  onChange={(v) => toggleType(t.type, v)}
                  label={t.label}
                />
              </div>
            ))}
          </div>
        </div>
      </div>
    </fieldset>
  );
}
