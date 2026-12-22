import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import { backlogItem, scrumState, scrumTeam } from "../testing/scrumFixtures";
import type { GameSession } from "../types/api";
import { ScrumSessionView, startProblems, teamSizeHints } from "./ScrumSessionView";

vi.mock("../services/api", () => ({
  api: {
    scrumState: vi.fn(),
    listParticipants: vi.fn(),
    surveyResults: vi.fn(),
    startScrum: vi.fn(),
    nextPhase: vi.fn(),
    pause: vi.fn(),
    setTimer: vi.fn(),
  },
}));

const GAME = {
  id: "s1",
  name: "Scrum group",
  join_code: "ABC123",
  status: "lobby",
  kind: "scrum",
  sprint_count: 3,
  current_sprint: null,
  sprint_phase: null,
} as GameSession;

const LOBBY = scrumState({
  status: "lobby",
  current_sprint: null,
  phase: null,
  phase_minutes: null,
  timer_seconds_left: null,
});

function renderView(onSessionChanged = vi.fn(), path = "/sessions/s1") {
  render(
    <MemoryRouter initialEntries={[path]}>
      <ScrumSessionView game={GAME} version="1.0" onSessionChanged={onSessionChanged} />
    </MemoryRouter>,
  );
  return onSessionChanged;
}

describe("teamSizeHints", () => {
  it("names the teams outside the 4 to 6 players of the scenario (US-26)", () => {
    const state = scrumState({
      teams: [
        scrumTeam({ team_name: "Builders", members: 5 }),
        scrumTeam({ team_name: "Solo", members: 1 }),
        scrumTeam({ team_name: "Crowd", members: 7 }),
      ],
    });

    expect(teamSizeHints(state)).toEqual([
      "Solo has 1 player; the scenario asks for 4 to 6.",
      "Crowd has 7 players; the scenario asks for 4 to 6.",
    ]);
  });
});

describe("ScrumSessionView", () => {
  beforeEach(() => {
    vi.mocked(api.scrumState).mockReset();
    vi.mocked(api.listParticipants).mockReset().mockResolvedValue([]);
    vi.mocked(api.surveyResults)
      .mockReset()
      .mockResolvedValue({ answers: [], paired: 0, mean_pre: null, mean_post: null });
    vi.mocked(api.startScrum).mockReset().mockResolvedValue(GAME);
    vi.mocked(api.nextPhase).mockReset().mockResolvedValue(GAME);
  });

  it("lists what the start still needs (UC-03 preconditions)", async () => {
    vi.mocked(api.scrumState).mockResolvedValue({
      ...LOBBY,
      teams: [scrumTeam({ capacity: null })],
    });
    renderView();

    expect(await screen.findByRole("button", { name: "Start sprint 1" })).toBeDisabled();
    expect(screen.getByText("Give every team a capacity.")).toBeInTheDocument();
    expect(screen.getByText("Write the product backlog.")).toBeInTheDocument();
    // Kanban panels are not part of a LegoScrum session
    expect(screen.queryByRole("heading", { name: "Events" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Results" })).not.toBeInTheDocument();
  });

  it("starts sprint 1 when everything is ready", async () => {
    vi.mocked(api.scrumState).mockResolvedValue({ ...LOBBY, backlog: [backlogItem()] });
    const onSessionChanged = renderView();
    fireEvent.click(await screen.findByRole("button", { name: "Start sprint 1" }));

    await waitFor(() => expect(api.startScrum).toHaveBeenCalledWith("s1"));
    expect(onSessionChanged).toHaveBeenCalled();
  });

  it("goes to the next phase and shows a refusal of the server", async () => {
    vi.mocked(api.scrumState).mockResolvedValue(scrumState({ backlog: [backlogItem()] }));
    vi.mocked(api.nextPhase).mockRejectedValueOnce(
      new ApiError(409, "conflict", "The game is not running"),
    );
    renderView();

    fireEvent.click(await screen.findByRole("link", { name: "Sprint" }));
    expect(await screen.findByRole("heading", { name: "Sprint 1 backlogs" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Backlog" }));
    expect(await screen.findByRole("heading", { name: "Product backlog" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Overview" }));
    fireEvent.click(await screen.findByRole("button", { name: "Next phase: Sprinting" }));

    expect(await screen.findByText("The game is not running")).toBeInTheDocument();
    expect(api.nextPhase).toHaveBeenCalledWith("s1");
  });

  it("shows the review and the velocity in the review phase", async () => {
    vi.mocked(api.scrumState).mockResolvedValue(
      scrumState({
        phase: "review",
        phase_minutes: 5,
        teams: [
          scrumTeam({
            velocities: [
              { sprint: 1, planned_points: 5, accepted_points: 0, accepted_items: 0, notes: [] },
            ],
          }),
        ],
      }),
    );
    renderView(vi.fn(), "/sessions/s1?view=sprint");

    expect(await screen.findByRole("heading", { name: "Sprint 1 review" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Velocity" })).toBeInTheDocument();
    // The phase and its timer stay in the status bar of every section.
    expect(screen.getByRole("region", { name: "Sprint and phase" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Overview" }));
    expect(await screen.findByRole("button", { name: "Next phase: Retrospective" })).toBeEnabled();
  });

  it("marks the sections that still stop the start", async () => {
    vi.mocked(api.scrumState).mockResolvedValue({
      ...LOBBY,
      teams: [scrumTeam({ capacity: null })],
    });
    renderView();

    expect(
      await screen.findByRole("link", { name: "Teams, 1 team needs a capacity" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Backlog, the product backlog is empty" }),
    ).toBeInTheDocument();
  });

  it("names the missing preconditions", () => {
    expect(startProblems(LOBBY)).toEqual(["Write the product backlog."]);
    expect(startProblems({ ...LOBBY, teams: [] })).toEqual([
      "Add at least one team.",
      "Write the product backlog.",
    ]);
  });
});
