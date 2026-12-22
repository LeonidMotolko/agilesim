import { useCountdown } from "../hooks/useCountdown";

/** "4:05" from 245 seconds, "1:23:45" from 5025: hours appear only when there are any. */
export function formatSeconds(total: number): string {
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = String(total % 60).padStart(2, "0");
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}`
    : `${minutes}:${seconds}`;
}

/**
 * The advisory timer of the whole game (Q14, feedback of 13 December: it replaced the day
 * timer). It counts down from the seconds the server reported at the last poll, so a wrong
 * device clock does not matter, and it never blocks anything. While the game is paused the
 * server keeps it still, and so does this. A timer set in the lobby waits for the start: the
 * facilitator's page then shows its length.
 */
export function GameTimer({
  secondsLeft,
  paused = false,
  waitingMinutes = null,
}: {
  secondsLeft: number | null;
  paused?: boolean;
  /** The length set in the lobby, shown while the timer waits for the start; null: none. */
  waitingMinutes?: number | null;
}) {
  const left = useCountdown(secondsLeft, paused);

  if (left === null) {
    return waitingMinutes !== null && waitingMinutes > 0 ? (
      <span className="game-timer game-timer-waiting" role="timer">
        Game time {formatSeconds(waitingMinutes * 60)} (starts with the game)
      </span>
    ) : null;
  }
  const up = left === 0;
  return (
    <span className="game-timer-wrap">
      {/* The ticking text is not announced every second; only the end is (below). */}
      <span className={`game-timer${up ? " game-timer-up" : ""}`} role="timer" aria-live="off">
        {up ? "Time is up" : `Game time ${formatSeconds(left)}`}
        {paused && !up ? " (paused)" : null}
      </span>
      <span className="visually-hidden" aria-live="polite">
        {up ? "The game time is up" : ""}
      </span>
    </span>
  );
}
