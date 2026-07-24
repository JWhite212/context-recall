import { createElement, type ReactNode, type SVGProps } from "react";

/**
 * Left severity-stripe color, keyed by notification priority.
 * No "danger" token exists in this app — high priority maps to the
 * status-error token, low priority to a muted border, everything else
 * (normal) to the accent color.
 */
export function stripeClassFor(priority: string): string {
  if (priority === "high") return "border-l-2 border-l-status-error";
  if (priority === "low") return "border-l-2 border-l-border";
  return "border-l-2 border-l-accent";
}

const ICON_PROPS: SVGProps<SVGSVGElement> = {
  xmlns: "http://www.w3.org/2000/svg",
  width: "16",
  height: "16",
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: "2",
  strokeLinecap: "round",
  strokeLinejoin: "round",
};

/** Builds an inline stroke-icon `<svg>` (same style as CloseIcon) with a color className. */
function icon(className: string, children: ReactNode): ReactNode {
  return createElement("svg", { ...ICON_PROPS, className }, children);
}

const checkIcon = () =>
  icon("text-accent", createElement("path", { d: "M20 6 9 17l-5-5" }));

const alertIcon = () =>
  icon("text-status-error", [
    createElement("path", {
      key: "tri",
      d: "M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z",
    }),
    createElement("line", { key: "l1", x1: "12", y1: "9", x2: "12", y2: "13" }),
    createElement("line", {
      key: "l2",
      x1: "12",
      y1: "17",
      x2: "12.01",
      y2: "17",
    }),
  ]);

const sparkleIcon = () =>
  icon(
    "text-accent",
    createElement("path", {
      d: "M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8",
    }),
  );

const calendarIcon = () =>
  icon("text-accent", [
    createElement("rect", {
      key: "rect",
      x: "3",
      y: "4",
      width: "18",
      height: "18",
      rx: "2",
    }),
    createElement("line", { key: "l1", x1: "16", y1: "2", x2: "16", y2: "6" }),
    createElement("line", { key: "l2", x1: "8", y1: "2", x2: "8", y2: "6" }),
    createElement("line", {
      key: "l3",
      x1: "3",
      y1: "10",
      x2: "21",
      y2: "10",
    }),
  ]);

const clockIcon = () =>
  icon("text-muted", [
    createElement("circle", { key: "c", cx: "12", cy: "12", r: "10" }),
    createElement("polyline", { key: "p", points: "12 6 12 12 16 14" }),
  ]);

const gearIcon = () =>
  icon("text-muted", [
    createElement("circle", { key: "c", cx: "12", cy: "12", r: "3" }),
    createElement("path", {
      key: "p",
      d: "M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z",
    }),
  ]);

const bellIcon = () =>
  icon("text-muted", [
    createElement("path", {
      key: "p1",
      d: "M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9",
    }),
    createElement("path", { key: "p2", d: "M10.3 21a1.94 1.94 0 0 0 3.4 0" }),
  ]);

/** Per-type icon, falling back to a bell for unknown/future types. */
export function iconFor(type: string): ReactNode {
  switch (type) {
    case "meeting_processed":
      return checkIcon();
    case "meeting_failed":
      return alertIcon();
    case "insight":
      return sparkleIcon();
    case "prep_ready":
      return calendarIcon();
    case "task_overdue":
    case "task_reminder":
    case "digest":
      return clockIcon();
    case "automation":
      return gearIcon();
    default:
      return bellIcon();
  }
}
