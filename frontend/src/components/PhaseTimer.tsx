import { useEffect, useRef, useState } from "react";

import { formatSeconds } from "./GameTimer";

/** A short tone at zero (US-31). Silent where the browser has no Web Audio or refuses it. */
export function beep(): void {
  try {
    if (typeof AudioContext === "undefined") {
      return;
    }
    const context = new AudioContext();
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    oscillator.frequency.value = 880;
    gain.gain.value = 0.08;
    oscillator.connect(gain);
    gain.connect(context.destination);
    oscillator.onended = () => {
      void context.close().catch(() => undefined);
    };
    oscillator.start();
    oscillator.stop(context.currentTime + 0.35);
  } catch {
    // No sound: the visual signal and the screen reader message are enough.
  }
}

/**
 * The timer of a sprint phase (US-31): counts down from the seconds the server reported at the
 * last poll, like the game timer, so a wrong device clock does not matter. At zero it shows
 * "Time is up", announces it to screen readers and plays a short tone once, when the time runs
 * out while the page is open (not when the page opens on a timer that is already up).
 */
export function PhaseTimer({
  secondsLeft,
  paused = false,
  label = "Time left",
  sound = true,
}: {
  secondsLeft: number | null;
  paused?: boolean;
  label?: string;
  sound?: boolean;
}) {
  const [left, setLeft] = useState(secondsLeft);
  const previous = useRef(secondsLeft);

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

  useEffect(() => {
    const before = previous.current;
    previous.current = left;
    if (sound && left === 0 && before !== null && before > 0) {
      beep();
    }
  }, [left, sound]);

  if (left === null) {
    return null;
  }
  const up = left === 0;
  return (
    <span className="phase-timer">
      <span className={`game-timer${up ? " game-timer-up phase-timer-up" : ""}`} role="timer">
        {label} {formatSeconds(left)}
        {paused && !up ? " (paused)" : null}
      </span>
      <span className="time-up" aria-live="assertive">
        {up ? "Time is up" : ""}
      </span>
    </span>
  );
}
