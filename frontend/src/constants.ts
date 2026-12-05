import type { StageCode, WorkStage } from "./types/api";

export const STAGES: { code: StageCode; label: string }[] = [
  { code: "backlog", label: "Backlog" },
  { code: "analysis", label: "Analysis" },
  { code: "development", label: "Development" },
  { code: "testing", label: "Testing" },
  { code: "done", label: "Done" },
];

export const WORK_STAGES: WorkStage[] = ["analysis", "development", "testing"];

export const GAME_DAYS = 8;
/** Days 1-4 are Round 1, without WIP limits; the facilitator switches them on from day 4. */
export const FIRST_ROUND_LAST_DAY = 4;
export const POLL_MS = 3000;
/** Live updates (US-04, US-21: within 2 s): the version is asked for every second... */
export const VERSION_POLL_MS = 1000;
/** ...and the data is fetched again on a change, plus this slow safety reload. */
export const SAFETY_POLL_MS = 15000;
/** Points one spend can use: a 6 counts as 7 after refactoring (US-14). */
export const SPEND_MAX = 7;
/** Help from another stage counts half, so it needs at least 2 points (US-09). */
export const HELP_MIN_POINTS = 2;

export function stageLabel(code: string): string {
  return STAGES.find((stage) => stage.code === code)?.label ?? code;
}

/** The column a card moves to next, or null when it is already in Done. */
export function nextStage(code: string): StageCode | null {
  const index = STAGES.findIndex((stage) => stage.code === code);
  const next = index >= 0 ? STAGES[index + 1] : undefined;
  return next?.code ?? null;
}
