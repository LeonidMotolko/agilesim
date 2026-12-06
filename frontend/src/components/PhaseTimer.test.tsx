import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { scrumState } from "../testing/scrumFixtures";
import { PhaseTimer, beep } from "./PhaseTimer";
import { ScrumPhaseBar } from "./ScrumPhaseBar";

const started = vi.fn();

class FakeAudioContext {
  currentTime = 0;
  destination = {};
  constructor() {
    started();
  }
  createOscillator() {
    return { frequency: { value: 0 }, connect: vi.fn(), start: vi.fn(), stop: vi.fn() };
  }
  createGain() {
    return { gain: { value: 0 }, connect: vi.fn() };
  }
  close() {
    return Promise.resolve();
  }
}

describe("PhaseTimer (US-31)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    started.mockReset();
    vi.stubGlobal("AudioContext", FakeAudioContext);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("counts down, shows and announces that the time is up, and beeps once", () => {
    render(<PhaseTimer secondsLeft={2} />);
    expect(screen.getByRole("timer")).toHaveTextContent("Time left 0:02");
    expect(screen.queryByText("Time is up")).not.toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Time left 0:00");
    const signal = screen.getByText("Time is up");
    expect(signal).toHaveAttribute("aria-live", "assertive");
    expect(started).toHaveBeenCalledTimes(1);

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(started).toHaveBeenCalledTimes(1);
  });

  it("does not beep when the page opens on a timer that is already up", () => {
    render(<PhaseTimer secondsLeft={0} />);

    expect(screen.getByText("Time is up")).toBeInTheDocument();
    expect(started).not.toHaveBeenCalled();
  });

  it("stands still while the game is paused", () => {
    render(<PhaseTimer secondsLeft={90} paused />);

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Time left 1:30 (paused)");
  });

  it("stays silent when the browser refuses the sound", () => {
    vi.stubGlobal(
      "AudioContext",
      class {
        constructor() {
          throw new Error("not allowed");
        }
      },
    );
    expect(() => beep()).not.toThrow();
  });
});

describe("ScrumPhaseBar", () => {
  it("shows the sprint, the current phase and its length", () => {
    render(
      <ScrumPhaseBar
        state={scrumState({ current_sprint: 2, phase: "review", phase_minutes: 5 })}
      />,
    );

    expect(screen.getByText("Sprint 2 of 3")).toBeInTheDocument();
    expect(screen.getByText("(5 min)")).toBeInTheDocument();
    expect(screen.getByText("Review", { selector: "li" })).toHaveAttribute("aria-current", "step");
    expect(screen.getByText("Planning", { selector: "li" })).toHaveClass("passed");
    expect(screen.getByRole("timer")).toBeInTheDocument();
  });

  it("waits in the lobby and says when the game is over", () => {
    const lobby = scrumState({
      status: "lobby",
      current_sprint: null,
      phase: null,
      phase_minutes: null,
      timer_seconds_left: null,
    });
    const { rerender } = render(<ScrumPhaseBar state={lobby} />);
    expect(screen.getByText("Waiting to start: 3 sprints")).toBeInTheDocument();
    expect(screen.queryByRole("timer")).not.toBeInTheDocument();

    rerender(<ScrumPhaseBar state={{ ...lobby, status: "finished", current_sprint: 3 }} />);
    expect(screen.getByText("The game is over")).toBeInTheDocument();
  });
});
