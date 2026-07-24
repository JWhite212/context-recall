import { create } from "zustand";
import type { WSEvent, TranscriptSegment, WarningEvent } from "../lib/types";

interface AudioLevels {
  system: number;
  mic: number;
}

interface ModelProgress {
  percent: number;
  error?: string;
}

interface PipelineWarning {
  source: string;
  message: string;
}

/**
 * Generate a stable id for a warning. Uses source + message so a duplicate
 * warning from the daemon (e.g. periodic silent-source re-emission) does
 * not stack visually.
 */
function warningId(source: string, message: string): string {
  return `${source}::${message}`;
}

interface AppState {
  /** WebSocket connection status. */
  wsConnected: boolean;
  setWsConnected: (connected: boolean) => void;

  /** Current pipeline stage for the active meeting. */
  pipelineStage: string | null;

  /** Latest non-fatal pipeline warning (e.g. silent system audio). One
   *  per active recording session; cleared on session boundaries. */
  pipelineWarning: PipelineWarning | null;

  /** Unresolved warnings shown as a pinned diagnostics banner.
   *  De-duplicated by `source::message`; users can dismiss individually. */
  warnings: WarningEvent[];
  pushWarning: (w: WarningEvent) => void;
  dismissWarning: (id: string) => void;

  /** Latest pipeline.error message, used to surface contextual recovery
   *  hints in the diagnostics panel. */
  lastPipelineError: string | null;

  /** Live transcript segments for the active meeting. */
  liveSegments: TranscriptSegment[];

  /** Title of the calendar event matched to the active recording, seeded
   *  from meeting.calendar_match; used as the live editable title's default.
   *  Cleared on pipeline.complete / resetLive. */
  liveCalendarTitle: string | null;

  /** The user's edited live title during recording. Because no meeting row
   *  exists yet, it is applied via renameMeeting when pipeline.complete
   *  arrives with the new meeting_id. null = user hasn't edited. Cleared on
   *  pipeline.complete / resetLive. */
  liveTitleOverride: string | null;
  setLiveTitleOverride: (title: string | null) => void;

  /** started_at of the active recording session (from meeting.started).
   *  Keys the pending liveTitleOverride to its own session so a reprocess
   *  or back-to-back completion can never claim it (C1). Cleared on
   *  pipeline.complete / pipeline.error / resetLive. */
  liveSessionStartedAt: number | null;

  /** Live audio levels (RMS, 0.0–1.0). */
  audioLevels: AudioLevels;

  /** Model download progress from WebSocket events. */
  modelProgress: Record<string, ModelProgress>;

  /** Unread notification count. */
  unreadNotifications: number;
  decrementNotifications: (n?: number) => void;
  setUnreadNotifications: (count: number) => void;

  /** Handle a WebSocket event. */
  handleEvent: (event: WSEvent) => void;

  /** Reset live state (e.g., when a meeting completes). */
  resetLive: () => void;
}

export const useAppStore = create<AppState>((set) => ({
  wsConnected: false,
  setWsConnected: (connected) => set({ wsConnected: connected }),

  pipelineStage: null,
  pipelineWarning: null,
  warnings: [],
  lastPipelineError: null,
  liveSegments: [],
  liveCalendarTitle: null,
  liveTitleOverride: null,
  setLiveTitleOverride: (title) => set({ liveTitleOverride: title }),
  liveSessionStartedAt: null,
  audioLevels: { system: 0, mic: 0 },
  modelProgress: {},

  pushWarning: (w) =>
    set((state) => {
      // De-dupe by id: replace existing entry rather than appending.
      const filtered = state.warnings.filter((x) => x.id !== w.id);
      return { warnings: [...filtered, w] };
    }),
  dismissWarning: (id) =>
    set((state) => ({ warnings: state.warnings.filter((w) => w.id !== id) })),

  unreadNotifications: 0,
  decrementNotifications: (n = 1) =>
    set((state) => ({
      unreadNotifications: Math.max(0, state.unreadNotifications - n),
    })),
  setUnreadNotifications: (count) => set({ unreadNotifications: count }),

  handleEvent: (event) => {
    switch (event.type) {
      case "meeting.started":
        // New session — clear warnings AND any live titles left over from
        // a previous run (I1: a stale override must never leak into this
        // session's meeting). The daemon emits meeting.started BEFORE
        // meeting.calendar_match, so the fresh calendar seed still lands.
        set({
          pipelineWarning: null,
          warnings: [],
          lastPipelineError: null,
          liveCalendarTitle: null,
          liveTitleOverride: null,
          liveSessionStartedAt: event.started_at,
        });
        break;
      case "pipeline.stage":
        set({ pipelineStage: event.stage });
        break;
      case "pipeline.warning": {
        const id = warningId(event.source, event.message);
        set((state) => {
          // Duplicate emission: keep the existing entry (and its createdAt)
          // so the banner doesn't re-render or jump in order.
          const existing = state.warnings.find((w) => w.id === id);
          const nextWarnings = existing
            ? state.warnings
            : [
                ...state.warnings,
                {
                  id,
                  source: event.source,
                  message: event.message,
                  createdAt: Date.now(),
                },
              ];
          return {
            pipelineWarning: { source: event.source, message: event.message },
            warnings: nextWarnings,
          };
        });
        break;
      }
      case "meeting.calendar_match":
        set({ liveCalendarTitle: event.title });
        break;
      case "pipeline.complete":
        set({
          pipelineStage: null,
          pipelineWarning: null,
          warnings: [],
          lastPipelineError: null,
          liveSegments: [],
          liveCalendarTitle: null,
          liveTitleOverride: null,
          liveSessionStartedAt: null,
          audioLevels: { system: 0, mic: 0 },
        });
        break;
      case "pipeline.error":
        // The session is over — drop its live titles too (I1) so they
        // cannot be applied to some later completion.
        set({
          pipelineStage: null,
          pipelineWarning: null,
          warnings: [],
          lastPipelineError: event.error,
          liveCalendarTitle: null,
          liveTitleOverride: null,
          liveSessionStartedAt: null,
          audioLevels: { system: 0, mic: 0 },
        });
        break;
      case "transcript.segment":
        if (!event.segment?.text?.trim()) break;
        set((state) => {
          const segments = [...state.liveSegments, event.segment];
          return {
            liveSegments:
              segments.length > 200 ? segments.slice(-200) : segments,
          };
        });
        break;
      case "audio.level":
        set({
          audioLevels: {
            system: event.system_rms ?? 0,
            mic: event.mic_rms ?? 0,
          },
        });
        break;
      case "model.download.progress":
        set((state) => ({
          modelProgress: {
            ...state.modelProgress,
            [event.model]: { percent: event.percent, error: event.error },
          },
        }));
        break;
      case "notification":
        // Badge is single-source: App.tsx invalidates the unread-count query
        // on this event, which refetches the authoritative count. No local +1.
        break;
    }
  },

  resetLive: () =>
    set({
      pipelineStage: null,
      pipelineWarning: null,
      warnings: [],
      lastPipelineError: null,
      liveSegments: [],
      liveCalendarTitle: null,
      liveTitleOverride: null,
      liveSessionStartedAt: null,
      audioLevels: { system: 0, mic: 0 },
    }),
}));
