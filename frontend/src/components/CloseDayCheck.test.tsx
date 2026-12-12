import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { GameEvent } from "../types/api";
import { CloseDayCheck, waitingEvents } from "./CloseDayCheck";

function event(overrides: Partial<GameEvent> = {}): GameEvent {
  return {
    id: "e1",
    day: 2,
    title: "Marketing push",
    description: "Pull the cards ID-107 and ID-108 into Analysis.",
    source: "template",
    status: "proposed",
    effect: "pull_cards",
    effect_stage: null,
    effect_amount: 3,
    effect_points: null,
    effect_text:
      "Pulls the cards ID-107, ID-108 and ID-106 into Analysis if they are still in the backlog",
    applied_at: null,
    ...overrides,
  };
}

describe("CloseDayCheck", () => {
  it("finds the events that are neither applied nor dismissed", () => {
    const events = [
      event(),
      event({ id: "e2", status: "confirmed" }),
      event({ id: "e3", status: "applied" }),
      event({ id: "e4", status: "dismissed" }),
    ];

    expect(waitingEvents(events).map((item) => item.id)).toEqual(["e1", "e2"]);
  });

  it("takes the focus when it opens, since Close day is disabled meanwhile", () => {
    render(
      <CloseDayCheck
        day={2}
        finishing={false}
        waiting={[event()]}
        offerWipLimits={false}
        busy={false}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    );

    expect(screen.getByRole("region", { name: "Before closing the day" })).toHaveFocus();
  });

  it("names the waiting event and dismisses only that one on confirm", () => {
    const onConfirm = vi.fn();
    render(
      <CloseDayCheck
        day={2}
        finishing={false}
        waiting={[event()]}
        offerWipLimits={false}
        busy={false}
        onConfirm={onConfirm}
        onCancel={vi.fn()}
      />,
    );

    expect(screen.getByText("Marketing push")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm: close day 2" }));

    expect(onConfirm).toHaveBeenCalledWith({ switchOnWipLimits: false, dismissEventIds: ["e1"] });
  });

  it("offers the Round 2 WIP limits at the end of day 4, switched on by default", () => {
    const onConfirm = vi.fn();
    render(
      <CloseDayCheck
        day={4}
        finishing={false}
        waiting={[]}
        offerWipLimits
        busy={false}
        onConfirm={onConfirm}
        onCancel={vi.fn()}
      />,
    );

    const option = screen.getByRole("checkbox", { name: /Switch on the WIP limits/ });
    expect(option).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Confirm: close day 4" }));
    fireEvent.click(option);
    fireEvent.click(screen.getByRole("button", { name: "Confirm: close day 4" }));

    // No event was shown, so nothing is dismissed (m6: never a blanket skip).
    expect(onConfirm.mock.calls).toEqual([
      [{ switchOnWipLimits: true, dismissEventIds: null }],
      [{ switchOnWipLimits: false, dismissEventIds: null }],
    ]);
  });

  it("can be cancelled and says when the game finishes", () => {
    const onCancel = vi.fn();
    render(
      <CloseDayCheck
        day={8}
        finishing
        waiting={[event({ day: 8, title: "Fire drill", source: "manual" })]}
        offerWipLimits={false}
        busy={false}
        onConfirm={vi.fn()}
        onCancel={onCancel}
      />,
    );

    expect(screen.getByRole("button", { name: "Confirm: finish the game" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});
