import type { StageCode, WorkStage } from "./types/api";

export const STAGES: { code: StageCode; label: string }[] = [
  { code: "backlog", label: "Backlog" },
  { code: "analysis", label: "Analysis" },
  { code: "development", label: "Development" },
  { code: "testing", label: "Testing" },
  { code: "done", label: "Done" },
];

export const WORK_STAGES: WorkStage[] = ["analysis", "development", "testing"];

/** Days of a Startup Flow game unless the facilitator chooses another number (1 to 30). */
export const GAME_DAYS = 8;
export const MIN_DAYS = 1;
export const MAX_DAYS = 30;
/** The longest game timer the facilitator can set, in minutes (POST /sessions/{id}/timer). */
export const MAX_TIMER_MINUTES = 240;
/** A team's retrospective in the scenario: after day 4, for 15 minutes (at most 120 here). */
export const RETRO_AFTER_DAY = 4;
export const RETRO_MINUTES = 15;
export const MAX_RETRO_MINUTES = 120;
export const POLL_MS = 3000;
/** Live updates (US-04, US-21: within 2 s): the version is asked for every second... */
export const VERSION_POLL_MS = 1000;
/** ...and the data is fetched again on a change, plus this slow safety reload. */
export const SAFETY_POLL_MS = 15000;
/**
 * While the live stream (Server-Sent Events) is connected the server pushes every change, so the
 * version is asked for only this often, as a safety net; without the stream it is VERSION_POLL_MS.
 */
export const LIVE_VERSION_POLL_MS = SAFETY_POLL_MS;
/**
 * While the stream is connected the version check above already finds a change that got lost, so
 * the data themselves are loaded again only once a minute. (Every 15 s, 36 players loading six
 * things each took most of the free server for nothing.)
 */
export const LIVE_DATA_POLL_MS = 60000;
/** The waits before the live stream is opened again after it failed: 1, 2, 5, 10, then 30 s. */
export const LIVE_RECONNECT_MS = [1000, 2000, 5000, 10000, 30000] as const;
/**
 * The server sends a comment every 15 s; a stream that stays silent three times as long is
 * treated as dead (a proxy may drop it without closing it) and opened again.
 */
export const LIVE_STALL_MS = 45000;
/** Points one spend can use: a 6 counts as 7 after refactoring (US-14). */
export const SPEND_MAX = 7;
/** Help from another stage counts half, so it needs at least 2 points (US-09). */
export const HELP_MIN_POINTS = 2;

/** The label of a card's state in a work stage: "ready" is shown as "Done" (supervisor's table). */
export function stateLabel(state: "in_progress" | "ready" | null): string {
  if (state === "ready") {
    return "Done";
  }
  return state === "in_progress" ? "In progress" : "";
}

export function stageLabel(code: string): string {
  return STAGES.find((stage) => stage.code === code)?.label ?? code;
}

/** The column a card moves to next, or null when it is already in Done. */
export function nextStage(code: string): StageCode | null {
  const index = STAGES.findIndex((stage) => stage.code === code);
  const next = index >= 0 ? STAGES[index + 1] : undefined;
  return next?.code ?? null;
}
