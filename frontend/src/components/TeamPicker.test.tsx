import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { TeamState } from "../types/api";
import { TeamPicker, teamChoiceProblem, teamIdsOf } from "./TeamPicker";

function team(id: string, name: string, finished = false): TeamState {
  return {
    id,
    session_id: "s1",
    name,
    current_day: 2,
    finished,
    captain_id: null,
    captain_name: null,
    captain_by_facilitator: false,
    votes: [],
  };
}

const TEAMS = [team("t1", "Rockets"), team("t2", "Comets"), team("t3", "Owls", true)];

describe("TeamPicker", () => {
  it("sends no team list for all teams and refuses an empty choice", () => {
    expect(teamIdsOf(null)).toBeUndefined();
    expect(teamIdsOf(["t2"])).toEqual(["t2"]);
    expect(teamChoiceProblem(null)).toBeUndefined();
    expect(teamChoiceProblem([])).toBe("Choose at least one team");
  });

  it("starts from every team still playing when All teams is unticked", () => {
    const onChange = vi.fn();
    render(<TeamPicker legend="Teams" teams={TEAMS} value={null} onChange={onChange} />);

    expect(screen.getByRole("group", { name: "Teams" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Rockets" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));

    expect(onChange).toHaveBeenCalledWith(["t1", "t2"]);
  });

  it("ticks teams one by one; a finished team cannot be chosen", () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <TeamPicker legend="Teams" teams={TEAMS} value={["t1"]} onChange={onChange} />,
    );

    expect(screen.getByRole("checkbox", { name: "Owls (finished)" })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Comets" }));
    expect(onChange).toHaveBeenLastCalledWith(["t1", "t2"]);

    rerender(<TeamPicker legend="Teams" teams={TEAMS} value={["t1", "t2"]} onChange={onChange} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Rockets" }));
    expect(onChange).toHaveBeenLastCalledWith(["t2"]);

    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));
    expect(onChange).toHaveBeenLastCalledWith(null);
  });
});
