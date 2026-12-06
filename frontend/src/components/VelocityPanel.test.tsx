import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { scrumState, scrumTeam } from "../testing/scrumFixtures";
import { VelocityPanel } from "./VelocityPanel";

const TEAM = scrumTeam({
  velocities: [
    {
      sprint: 1,
      planned_points: 13,
      accepted_points: 5,
      accepted_items: 2,
      notes: ["The roof is missing"],
    },
    { sprint: 2, planned_points: 6, accepted_points: 0, accepted_items: 0, notes: [] },
  ],
});

describe("VelocityPanel (US-30)", () => {
  it("shows the velocity of every reviewed sprint with the notes", () => {
    render(
      <VelocityPanel state={scrumState({ current_sprint: 2, phase: "planning", teams: [TEAM] })} />,
    );

    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(2); // the header and sprint 1; sprint 2 is not reviewed yet
    expect(rows[1]).toHaveTextContent("Builders11352The roof is missing");
  });

  it("shows a sprint with nothing accepted as velocity 0 at its review (UC-03 4a)", () => {
    render(
      <VelocityPanel state={scrumState({ current_sprint: 2, phase: "review", teams: [TEAM] })} />,
    );

    expect(screen.getAllByRole("row")).toHaveLength(3);
    expect(screen.getAllByRole("row")[2]).toHaveTextContent("Builders2600–");
  });

  it("says when the first velocity appears", () => {
    render(<VelocityPanel state={scrumState()} />);

    expect(screen.getByText("The velocity of a sprint appears at its review.")).toBeInTheDocument();
  });
});
