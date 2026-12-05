import { useEffect, useState } from "react";

/** "4:05" from 245 seconds. */
export function formatSeconds(total: number): string {
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

/**
 * The advisory day timer (Q14): counts down from the seconds the server reported at the last
 * poll, so a wrong device clock does not matter. It never blocks anything; at zero it says that
 * the time is up. While the game is paused the server keeps the timer still, and so does this.
 */
export function DayTimer({
  secondsLeft,
  paused = false,
}: {
  secondsLeft: number | null;
  paused?: boolean;
}) {
  const [left, setLeft] = useState(secondsLeft);

  useEffect(() => {
    setLeft(secondsLeft);
    if (secondsLeft === null || secondsLeft <= 0 || paused) {
      return undefined;
    }
    const startedAt = Date.now();
    const id = window.setInterval(() => {
      const passed = Math.floor((Date.now() - startedAt) / 1000);
      setLeft(Math.max(0, secondsLeft - passed));
    }, 1000);
    return () => window.clearInterval(id);
  }, [secondsLeft, paused]);

  if (left === null) {
    return null;
  }
  const up = left === 0;
  return (
    <span className={`day-timer${up ? " day-timer-up" : ""}`} role="timer" aria-live="off">
      {up ? "Time is up for this day" : `Day timer ${formatSeconds(left)}`}
      {paused && !up ? " (paused)" : null}
    </span>
  );
}
