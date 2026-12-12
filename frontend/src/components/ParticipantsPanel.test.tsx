import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import type { Participant } from "../types/api";
import { ParticipantsPanel } from "./ParticipantsPanel";

vi.mock("../services/api", () => ({
  api: { listParticipants: vi.fn(), assignTeam: vi.fn() },
}));

const TEAMS = [
  { id: "t1", session_id: "s1", name: "Alpha" },
  { id: "t2", session_id: "s1", name: "Beta" },
];

function person(id: string, name: string, teamId: string | null): Participant {
  return { id, session_id: "s1", team_id: teamId, display_name: name, role: "player" };
}

describe("ParticipantsPanel", () => {
  beforeEach(() => {
    vi.mocked(api.listParticipants).mockReset();
    vi.mocked(api.assignTeam).mockReset();
  });

  it("warns about participants without a team and assigns one", async () => {
    vi.mocked(api.listParticipants).mockResolvedValue([
      person("p1", "Anna", "t1"),
      person("p2", "Boris", null),
    ]);
    vi.mocked(api.assignTeam).mockResolvedValue(person("p2", "Boris", "t2"));
    render(<ParticipantsPanel sessionId="s1" teams={TEAMS} canAssign />);

    expect(await screen.findByText(/1 participant has no team/)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Team of Anna" })).toHaveValue("t1");
    fireEvent.change(screen.getByRole("combobox", { name: "Team of Boris" }), {
      target: { value: "t2" },
    });

    await waitFor(() => expect(api.assignTeam).toHaveBeenCalledWith("s1", "p2", "t2"));
  });

  it("while the game runs, assigns only players without a team (M1)", async () => {
    vi.mocked(api.listParticipants).mockResolvedValue([
      person("p1", "Anna", "t1"),
      person("p2", "Boris", null),
    ]);
    vi.mocked(api.assignTeam).mockResolvedValue(person("p2", "Boris", "t2"));
    render(<ParticipantsPanel sessionId="s1" teams={TEAMS} canAssign lobby={false} />);

    expect(await screen.findByText("Alpha", { selector: ".participant-team" })).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Team of Anna" })).not.toBeInTheDocument();
    expect(screen.getByText("Players change teams only in the lobby.")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "Team of Boris" }), {
      target: { value: "t2" },
    });

    await waitFor(() => expect(api.assignTeam).toHaveBeenCalledWith("s1", "p2", "t2"));
  });

  it("takes a participant out of a team and locks the choice after the game", async () => {
    vi.mocked(api.listParticipants).mockResolvedValue([person("p1", "Anna", "t1")]);
    vi.mocked(api.assignTeam).mockResolvedValue(person("p1", "Anna", null));
    const { rerender } = render(<ParticipantsPanel sessionId="s1" teams={TEAMS} canAssign />);

    const select = await screen.findByRole("combobox", { name: "Team of Anna" });
    fireEvent.change(select, { target: { value: "" } });
    await waitFor(() => expect(api.assignTeam).toHaveBeenCalledWith("s1", "p1", null));

    rerender(<ParticipantsPanel sessionId="s1" teams={TEAMS} canAssign={false} />);
    expect(screen.getByRole("combobox", { name: "Team of Anna" })).toBeDisabled();
  });

  it("does not assign while the facilitator browses the teams with the arrow keys (V2-05)", async () => {
    vi.mocked(api.listParticipants).mockResolvedValue([person("p2", "Boris", null)]);
    vi.mocked(api.assignTeam).mockResolvedValue(person("p2", "Boris", "t2"));
    render(<ParticipantsPanel sessionId="s1" teams={TEAMS} canAssign lobby={false} />);

    const select = await screen.findByRole("combobox", { name: "Team of Boris" });
    // On Windows every arrow key on a closed select changes the value and fires "change".
    fireEvent.keyDown(select, { key: "ArrowDown" });
    fireEvent.change(select, { target: { value: "t1" } });
    fireEvent.keyDown(select, { key: "ArrowDown" });
    fireEvent.change(select, { target: { value: "t2" } });

    expect(api.assignTeam).not.toHaveBeenCalled();
    expect(select).toHaveValue("t2");
    expect(select).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "Assign Boris" }));
    await waitFor(() => expect(api.assignTeam).toHaveBeenCalledTimes(1));
    expect(api.assignTeam).toHaveBeenCalledWith("s1", "p2", "t2");
    expect(select).toHaveFocus();
  });

  it("assigns the keyboard choice with Enter and drops it with Escape", async () => {
    vi.mocked(api.listParticipants).mockResolvedValue([person("p2", "Boris", null)]);
    vi.mocked(api.assignTeam).mockResolvedValue(person("p2", "Boris", "t1"));
    render(<ParticipantsPanel sessionId="s1" teams={TEAMS} canAssign />);

    const select = await screen.findByRole("combobox", { name: "Team of Boris" });
    fireEvent.keyDown(select, { key: "ArrowDown" });
    fireEvent.change(select, { target: { value: "t2" } });
    fireEvent.keyDown(select, { key: "Escape" });
    expect(select).toHaveValue("");
    expect(screen.queryByRole("button", { name: "Assign Boris" })).not.toBeInTheDocument();

    fireEvent.keyDown(select, { key: "ArrowDown" });
    fireEvent.change(select, { target: { value: "t1" } });
    fireEvent.keyDown(select, { key: "Enter" });

    await waitFor(() => expect(api.assignTeam).toHaveBeenCalledWith("s1", "p2", "t1"));
    expect(api.assignTeam).toHaveBeenCalledTimes(1);
  });
});
