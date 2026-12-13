import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GameTimer, formatSeconds } from "./GameTimer";

describe("GameTimer", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("formats minutes and seconds, and hours only when there are any", () => {
    expect(formatSeconds(245)).toBe("4:05");
    expect(formatSeconds(59)).toBe("0:59");
    expect(formatSeconds(5025)).toBe("1:23:45");
    expect(formatSeconds(3600)).toBe("1:00:00");
  });

  it("counts down every second and says when the time is up", () => {
    render(<GameTimer secondsLeft={3602} />);
    expect(screen.getByRole("timer")).toHaveTextContent("Game time 1:00:02");

    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Game time 1:00:00");
    act(() => {
      vi.advanceTimersByTime(3600 * 1000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Time is up");
    expect(screen.getByText("The game time is up")).toBeInTheDocument();
  });

  it("stands still while the game is paused", () => {
    render(<GameTimer secondsLeft={90} paused />);

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("Game time 1:30 (paused)");
  });

  it("shows the length of a timer that waits for the start", () => {
    render(<GameTimer secondsLeft={null} waitingMinutes={90} />);

    expect(screen.getByRole("timer")).toHaveTextContent("Game time 1:30:00 (starts with the game)");
  });

  it("shows nothing when no timer runs", () => {
    const { container } = render(<GameTimer secondsLeft={null} />);

    expect(container).toBeEmptyDOMElement();
  });
});
