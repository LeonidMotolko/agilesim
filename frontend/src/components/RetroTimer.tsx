import { useCountdown } from "../hooks/useCountdown";
import { formatSeconds } from "./GameTimer";

/** The advisory timer of a retrospective: it only shows the time, the facilitator ends it. */
export function RetroTimer({ secondsLeft }: { secondsLeft: number | null }) {
  const left = useCountdown(secondsLeft);
  if (left === null) {
    return null;
  }
  const up = left === 0;
  return (
    <span className={`game-timer${up ? " game-timer-up" : ""}`} role="timer" aria-live="off">
      {up ? "Retrospective time is up" : `Retrospective ${formatSeconds(left)}`}
    </span>
  );
}
