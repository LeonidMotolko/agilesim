import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DayTimer, formatSeconds } from "./DayTimer";

describe("DayTimer", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("formats minutes and seconds", () => {
    expect(formatSeconds(245)).toBe("4:05");
    expect(formatSeconds(59)).toBe("0:59");
  });

  it("counts down every second and says when the time is up", () => {
    render(<DayTimer secondsLeft={2} />);
    expect(screen.getByRole("timer")).toHaveTextContent("Day timer 0:02");

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Day timer 0:01");
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Time is up for this day");
  });

  it("stands still while the game is paused", () => {
    render(<DayTimer secondsLeft={90} paused />);

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Day timer 1:30 (paused)");
  });

  it("shows nothing when no timer runs", () => {
    const { container } = render(<DayTimer secondsLeft={null} />);

    expect(container).toBeEmptyDOMElement();
  });
});
