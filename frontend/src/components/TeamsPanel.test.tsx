import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import type { Board, TeamState } from "../types/api";
import { TeamsPanel, captainText, teamDayText, votesText } from "./TeamsPanel";

vi.mock("../services/api", () => ({
  api: {
    createTeam: vi.fn(),
    setCaptain: vi.fn(),
    closeTeamDay: vi.fn(),
  },
}));

function team(overrides: Partial<TeamState> = {}): TeamState {
  return {
    id: "t1",
    session_id: "s1",
    name: "Rockets",
    current_day: 3,
    finished: false,
    captain_id: "p1",
    captain_name: "Anna",
    captain_by_facilitator: false,
    votes: [
      { participant_id: "p1", display_name: "Anna", votes: 2 },
      { participant_id: "p2", display_name: "Ben", votes: 1 },
    ],
    ...overrides,
  };
}

function boardOf(overrides: Partial<Board> = {}): Board {
  return {
    team_id: "t1",
    day: 4,
    total_days: 8,
    finished: false,
    captain_id: "p1",
    captain_name: "Anna",
    is_captain: false,
    close_day: { allowed: false, reasons: [] },
    wip_limits_enabled: false,
    cards: [],
    wip: [],
    dice: [],
    timer_seconds_left: null,
    paused: false,
    refactoring_available: false,
    refactored_on_day: null,
    emergency_open: false,
    rules_today: [],
    no_roll_stages: [],
    my_vote_id: null,
    ...overrides,
  };
}

function renderPanel(
  teams: TeamState[],
  onChanged = vi.fn(),
  status: "lobby" | "running" = "running",
) {
  return render(
    <TeamsPanel sessionId="s1" teams={teams} status={status} totalDays={8} onChanged={onChanged} />,
  );
}

describe("team texts", () => {
  it("shows each team's own day, or that it finished or waits", () => {
    expect(teamDayText(team(), 8)).toBe("Day 3 of 8");
    expect(teamDayText(team({ current_day: 0 }), 8)).toBe("Waiting to start");
    expect(teamDayText(team({ finished: true, current_day: 8 }), 8)).toBe("Finished");
  });

  it("says who the captain is, how she was chosen, and the votes", () => {
    expect(captainText(team())).toBe("Anna (by vote)");
    expect(captainText(team({ captain_by_facilitator: true }))).toBe("Anna (set by you)");
    expect(captainText(team({ captain_id: null, captain_name: null }))).toBe("No captain yet");
    expect(votesText(team())).toBe("Anna 2 · Ben 1");
    expect(votesText(team({ votes: [] }))).toBe("Nobody in the team yet");
  });
});

describe("TeamsPanel", () => {
  beforeEach(() => {
    vi.mocked(api.createTeam).mockReset();
    vi.mocked(api.setCaptain)
      .mockReset()
      .mockResolvedValue(team({ captain_by_facilitator: true }));
    vi.mocked(api.closeTeamDay).mockReset().mockResolvedValue(boardOf());
  });

  it("lists each team with its day, captain and votes", () => {
    renderPanel([team(), team({ id: "t2", name: "Comets", finished: true, current_day: 8 })]);

    expect(screen.getByText("Day 3 of 8")).toBeVisible();
    expect(screen.getByText("Finished")).toBeVisible();
    expect(screen.getAllByText(/Captain: Anna \(by vote\)/)).toHaveLength(2);
    // A finished team has no day to close.
    expect(screen.getByRole("button", { name: "Close day 3 for Rockets" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /for Comets$/ })).not.toBeInTheDocument();
  });

  it("sets a captain with the select and hands the choice back to the vote", async () => {
    const onChanged = vi.fn();
    const { rerender } = renderPanel([team()], onChanged);

    const select = screen.getByRole("combobox", { name: "Captain of Rockets" });
    expect(select).toHaveValue("");
    // A choice with the pointer is saved at once (CommitSelect).
    fireEvent.change(select, { target: { value: "p2" } });
    await waitFor(() => expect(api.setCaptain).toHaveBeenCalledWith("s1", "t1", "p2"));
    expect(onChanged).toHaveBeenCalled();

    rerender(
      <TeamsPanel
        sessionId="s1"
        teams={[team({ captain_id: "p2", captain_name: "Ben", captain_by_facilitator: true })]}
        status="running"
        totalDays={8}
        onChanged={onChanged}
      />,
    );
    expect(screen.getByText(/Captain: Ben \(set by you\)/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Back to vote for Rockets" }));
    await waitFor(() => expect(api.setCaptain).toHaveBeenCalledWith("s1", "t1", null));
  });

  it("closes a team's day with the day it shows", async () => {
    const onChanged = vi.fn();
    renderPanel([team()], onChanged);

    fireEvent.click(screen.getByRole("button", { name: "Close day 3 for Rockets" }));

    await waitFor(() => expect(api.closeTeamDay).toHaveBeenCalledWith("t1", 3, false));
    expect(onChanged).toHaveBeenCalled();
    expect(await screen.findByText("Rockets closed day 3: day 4 begins")).toBeInTheDocument();
  });

  it("asks before it forces a day closed when a condition is not met", async () => {
    vi.mocked(api.closeTeamDay)
      .mockRejectedValueOnce(
        new ApiError(422, "rule_violation", "Roll the Testing die before the day is closed"),
      )
      .mockResolvedValueOnce(boardOf());
    renderPanel([team()]);

    const close = screen.getByRole("button", { name: "Close day 3 for Rockets" });
    fireEvent.click(close);

    const check = await screen.findByRole("region", { name: "Before closing day 3 of Rockets" });
    expect(check).toHaveFocus();
    expect(check).toHaveTextContent("Roll the Testing die before the day is closed");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(close).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Close day 3 anyway" }));
    await waitFor(() => expect(api.closeTeamDay).toHaveBeenLastCalledWith("t1", 3, true));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Close day 3 for Rockets" })).toHaveFocus(),
    );
  });

  it("gives the focus back to Close day when the facilitator cancels", async () => {
    vi.mocked(api.closeTeamDay).mockRejectedValueOnce(
      new ApiError(422, "rule_violation", "Spend at least one point today"),
    );
    renderPanel([team()]);

    fireEvent.click(screen.getByRole("button", { name: "Close day 3 for Rockets" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Close day 3 for Rockets" })).toHaveFocus(),
    );
    expect(api.closeTeamDay).toHaveBeenCalledTimes(1);
  });

  it("shows other refusals without offering to force", async () => {
    vi.mocked(api.closeTeamDay).mockRejectedValueOnce(
      new ApiError(409, "conflict", "Day 3 is already closed"),
    );
    renderPanel([team()]);

    fireEvent.click(screen.getByRole("button", { name: "Close day 3 for Rockets" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Day 3 is already closed");
    expect(screen.queryByRole("button", { name: "Close day 3 anyway" })).not.toBeInTheDocument();
  });

  it("adds teams only in the lobby, and closes no day there", () => {
    renderPanel([team({ current_day: 0 })], vi.fn(), "lobby");

    expect(screen.getByLabelText("Team name")).toBeInTheDocument();
    expect(screen.getByText("Waiting to start")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Close day/ })).not.toBeInTheDocument();
  });
});
