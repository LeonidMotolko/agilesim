import type { ScrumState, SprintPhase, Velocity } from "./types/api";

/** The four phases of a LegoScrum sprint, in order (supervisor's scenario, UC-03). */
export const SPRINT_PHASES: { code: SprintPhase; label: string }[] = [
  { code: "planning", label: "Planning" },
  { code: "sprinting", label: "Sprinting" },
  { code: "review", label: "Review" },
  { code: "retrospective", label: "Retrospective" },
];

/** Story points of an estimate (the scenario estimates from 1 to 12). */
export const STORY_POINTS = Array.from({ length: 12 }, (_, index) => index + 1);
/** Sprints of a new LegoScrum session: 3 in the scenario, 1 to 5 allowed (US-26). */
export const DEFAULT_SPRINTS = 3;
export const MAX_SPRINTS = 5;

export function phaseLabel(phase: string | null): string {
  return SPRINT_PHASES.find((item) => item.code === phase)?.label ?? "";
}

type Progress = Pick<ScrumState, "phase" | "current_sprint" | "sprint_count">;

/** What the "Next phase" button leads to: the next phase, the next sprint or the end. */
export function nextStepLabel(state: Progress): string {
  const index = SPRINT_PHASES.findIndex((item) => item.code === state.phase);
  const next = index >= 0 ? SPRINT_PHASES[index + 1] : undefined;
  if (next !== undefined) {
    return `Next phase: ${next.label}`;
  }
  const sprint = state.current_sprint ?? 1;
  return sprint < state.sprint_count
    ? `Next sprint: Planning of sprint ${sprint + 1}`
    : "Finish the game";
}

/**
 * Whether the velocity of a sprint is shown yet (US-30): from the review of that sprint on
 * (live during the review), for earlier sprints and after the game.
 */
export function velocityShown(
  state: Progress & Pick<ScrumState, "status">,
  row: Velocity,
): boolean {
  if (state.status === "finished" || state.current_sprint === null) {
    return state.status === "finished";
  }
  if (row.sprint < state.current_sprint) {
    return true;
  }
  return (
    row.sprint === state.current_sprint &&
    (state.phase === "review" || state.phase === "retrospective")
  );
}
