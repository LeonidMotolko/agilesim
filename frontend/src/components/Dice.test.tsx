import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DayStrip } from "./DayStrip";
import { DieTray, PointMeter } from "./Dice";

describe("DieTray", () => {
  it("rolls the die of its stage when pressed", () => {
    const onRoll = vi.fn().mockReturnValue(new Promise<boolean>(() => undefined));
    render(
      <ul>
        <DieTray stage="analysis" die={undefined} disabled={false} onRoll={onRoll} />
      </ul>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Roll the Analysis die" }));

    expect(onRoll).toHaveBeenCalledWith("analysis");
    expect(screen.getByRole("button", { name: "Roll the Analysis die" })).toBeDisabled();
    expect(screen.getByText("Rolling")).toBeInTheDocument();
  });

  it("lets the player try again right away when the roll failed", async () => {
    const onRoll = vi.fn().mockResolvedValue(false);
    render(
      <ul>
        <DieTray stage="analysis" die={undefined} disabled={false} onRoll={onRoll} />
      </ul>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Roll the Analysis die" }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Roll the Analysis die" })).toBeEnabled(),
    );
    expect(screen.getByText("Press to roll")).toBeInTheDocument();
  });

  it("cannot be rolled while the game has not started", () => {
    render(
      <ul>
        <DieTray stage="testing" die={undefined} disabled onRoll={vi.fn()} />
      </ul>,
    );

    expect(screen.getByRole("button", { name: "Roll the Testing die" })).toBeDisabled();
  });

  it("cannot be rolled on a day an event skips the stage, and says why", () => {
    const onRoll = vi.fn();
    render(
      <ul>
        <DieTray
          stage="testing"
          die={undefined}
          disabled={false}
          noRoll="No roll today: Testers are sick"
          onRoll={onRoll}
        />
      </ul>,
    );

    const button = screen.getByRole("button", { name: "Roll the Testing die" });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription("No roll today: Testers are sick");
    expect(screen.queryByText("Press to roll")).not.toBeInTheDocument();
    fireEvent.click(button);
    expect(onRoll).not.toHaveBeenCalled();
  });

  it("moves focus to the rolled face after a roll from this tray (WCAG 2.4.3)", async () => {
    const onRoll = vi.fn().mockResolvedValue(true);
    const rolled = { stage: "analysis" as const, day: 2, value: 4, points: 4, points_left: 4 };
    const { rerender } = render(
      <ul>
        <DieTray stage="analysis" die={undefined} disabled={false} onRoll={onRoll} />
      </ul>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Roll the Analysis die" }));
    await waitFor(() => expect(onRoll).toHaveBeenCalled());
    // The board reload brings the rolled die.
    rerender(
      <ul>
        <DieTray stage="analysis" die={rolled} disabled={false} onRoll={onRoll} />
      </ul>,
    );

    expect(screen.getByRole("img", { name: "Analysis die shows 4" })).toHaveFocus();
  });

  it("does not take the focus for a die that was already rolled", () => {
    render(
      <ul>
        <DieTray
          stage="analysis"
          die={{ stage: "analysis", day: 2, value: 4, points: 4, points_left: 4 }}
          disabled={false}
          onRoll={vi.fn()}
        />
      </ul>,
    );

    expect(screen.getByRole("img", { name: "Analysis die shows 4" })).not.toHaveFocus();
  });

  it("shows the rolled value and the points that are left", () => {
    render(
      <ul>
        <DieTray
          stage="development"
          die={{ stage: "development", day: 2, value: 5, points: 5, points_left: 3 }}
          disabled={false}
          onRoll={vi.fn()}
        />
      </ul>,
    );

    expect(screen.getByRole("img", { name: "Development die shows 5" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "3 of 5 points left" })).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("PointMeter", () => {
  it("fills one square per point left", () => {
    const { container } = render(<PointMeter total={6} left={2} />);

    expect(container.querySelectorAll("i")).toHaveLength(6);
    expect(container.querySelectorAll("i.on")).toHaveLength(2);
  });
});

describe("DayStrip", () => {
  it("names the day and how many days there are", () => {
    render(<DayStrip day={3} />);

    expect(screen.getByText("Day 3 of 8")).toBeInTheDocument();
  });

  it("says the game is waiting before day one", () => {
    render(<DayStrip day={0} />);

    expect(screen.getByText("Waiting to start")).toBeInTheDocument();
  });
});
