import { SPRINT_PHASES, phaseLabel } from "../scrum";
import type { ScrumState } from "../types/api";
import { PhaseTimer } from "./PhaseTimer";

/**
 * Where a LegoScrum game is (US-31): the sprint, the four phases with the current one marked,
 * the length of the phase in the scenario and its countdown.
 */
export function ScrumPhaseBar({ state }: { state: ScrumState }) {
  const sprint = state.current_sprint;
  const finished = state.status === "finished";
  let title = `Sprint ${sprint ?? 1} of ${state.sprint_count}`;
  if (finished) {
    title = "The game is over";
  } else if (sprint === null) {
    title = `Waiting to start: ${state.sprint_count} sprints`;
  }
  const current = SPRINT_PHASES.findIndex((item) => item.code === state.phase);

  return (
    <div className="scrum-phase-bar" role="region" aria-label="Sprint and phase">
      <p className="scrum-phase-title">
        <strong>{title}</strong>
        {state.phase !== null && !finished ? (
          <span>
            {phaseLabel(state.phase)}
            {state.phase_minutes !== null ? (
              <span className="muted"> ({state.phase_minutes} min)</span>
            ) : null}
          </span>
        ) : null}
        {state.paused && !finished ? <span className="chip chip-paused">Paused</span> : null}
      </p>
      <ol className="phase-steps">
        {SPRINT_PHASES.map((item, index) => {
          const done = finished || (current >= 0 && index < current);
          const now = !finished && index === current;
          return (
            <li
              key={item.code}
              className={now ? "current" : done ? "passed" : undefined}
              aria-current={now ? "step" : undefined}
            >
              {item.label}
            </li>
          );
        })}
      </ol>
      {finished ? null : (
        <PhaseTimer secondsLeft={state.timer_seconds_left} paused={state.paused} />
      )}
    </div>
  );
}
