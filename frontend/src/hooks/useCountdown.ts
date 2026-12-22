import { useEffect, useState } from "react";

/**
 * Seconds left of an advisory timer, counted down from what the server reported at the last
 * load, so a wrong device clock does not matter; null when no timer runs, still while paused.
 */
export function useCountdown(secondsLeft: number | null, paused = false): number | null {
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

  return left;
}
