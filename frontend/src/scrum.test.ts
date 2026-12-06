import { describe, expect, it } from "vitest";

import { nextStepLabel, phaseLabel, velocityShown } from "./scrum";

const velocity = {
  sprint: 1,
  planned_points: 13,
  accepted_points: 5,
  accepted_items: 2,
  notes: [],
};

describe("scrum rules of the pages", () => {
  it("names the phases", () => {
    expect(phaseLabel("sprinting")).toBe("Sprinting");
    expect(phaseLabel(null)).toBe("");
  });

  it("names what the next-phase button leads to", () => {
    const sprint1 = { current_sprint: 1, sprint_count: 3 };
    expect(nextStepLabel({ ...sprint1, phase: "planning" })).toBe("Next phase: Sprinting");
    expect(nextStepLabel({ ...sprint1, phase: "review" })).toBe("Next phase: Retrospective");
    expect(nextStepLabel({ ...sprint1, phase: "retrospective" })).toBe(
      "Next sprint: Planning of sprint 2",
    );
    expect(nextStepLabel({ current_sprint: 3, sprint_count: 3, phase: "retrospective" })).toBe(
      "Finish the game",
    );
  });

  it("shows the velocity of a sprint from its review on (US-30)", () => {
    const at = (phase: "planning" | "sprinting" | "review" | "retrospective", sprint = 1) => ({
      status: "running",
      sprint_count: 3,
      current_sprint: sprint,
      phase,
    });
    expect(velocityShown(at("planning"), velocity)).toBe(false);
    expect(velocityShown(at("sprinting"), velocity)).toBe(false);
    expect(velocityShown(at("review"), velocity)).toBe(true);
    expect(velocityShown(at("retrospective"), velocity)).toBe(true);
    expect(velocityShown(at("planning", 2), velocity)).toBe(true);
    const finished = { status: "finished", sprint_count: 3, current_sprint: 3, phase: null };
    expect(velocityShown(finished, velocity)).toBe(true);
  });
});
