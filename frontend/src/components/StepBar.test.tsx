import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { GameStep } from "../types/api";
import { StepBar } from "./StepBar";

const STEP: GameStep = {
  code: "decide_event",
  day: 3,
  title: "Day 3: apply or dismiss the event",
  detail: "Waiting: Integration error. Close day 3 becomes possible once it is decided.",
  help: "Read the event of the day to the teams.",
  close_allowed: false,
  help_opened: 0,
};

describe("StepBar", () => {
  it("shows the step and what it waits for", () => {
    render(<StepBar step={STEP} onHelpOpened={vi.fn()} />);

    const bar = screen.getByRole("region", { name: "Current step" });
    expect(bar).toHaveTextContent("Day 3: apply or dismiss the event");
    expect(bar).toHaveTextContent("Waiting: Integration error.");
    expect(screen.queryByText(STEP.help)).not.toBeInTheDocument();
  });

  it("opens the rule of the step and counts only openings", () => {
    const onHelpOpened = vi.fn();
    render(<StepBar step={STEP} onHelpOpened={onHelpOpened} />);
    const button = screen.getByRole("button", { name: "Help" });

    fireEvent.click(button);
    expect(screen.getByText(STEP.help)).toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("button", { name: "Hide help" }));
    expect(screen.queryByText(STEP.help)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Help" }));

    expect(onHelpOpened).toHaveBeenCalledTimes(2);
  });
});
