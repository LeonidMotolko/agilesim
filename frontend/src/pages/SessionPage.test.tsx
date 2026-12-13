import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import type { Board, GameSession, TeamState } from "../types/api";
import { DaysSetting, SessionPage } from "./SessionPage";

vi.mock("../services/api", () => ({
  api: {
    getSession: vi.fn(),
    sessionVersion: vi.fn(),
    listTeams: vi.fn(),
    step: vi.fn(),
    openHelp: vi.fn(),
    listEvents: vi.fn(),
    eventLibrary: vi.fn(),
    assistantStatus: vi.fn(),
    dashboard: vi.fn(),
    listParticipants: vi.fn(),
    rounds: vi.fn(),
    results: vi.fn(),
    surveyResults: vi.fn(),
    board: vi.fn(),
    listCards: vi.fn(),
    updateSettings: vi.fn(),
    finishSession: vi.fn(),
    setWipLimits: vi.fn(),
    startGame: vi.fn(),
    pause: vi.fn(),
    setTimer: vi.fn(),
  },
}));

function game(overrides: Partial<GameSession> = {}): GameSession {
  return {
    id: "s1",
    name: "Group 7",
    join_code: "ABC123",
    status: "running",
    current_day: 2,
    total_days: 8,
    wip_limits_enabled: false,
    lead_time_convention: "difference",
    cycle_time_definition: "active",
    started_at: "2026-12-12T09:00:00Z",
    finished_at: null,
    timer_seconds_left: null,
    paused: false,
    emergency_penalty: 0,
    dev_bonus_capped: false,
    ai_free_text: false,
    wip_switched_on_day: null,
    kind: "kanban",
    sprint_count: null,
    current_sprint: null,
    sprint_phase: null,
    ...overrides,
  };
}

const ROCKETS: TeamState = {
  id: "t1",
  session_id: "s1",
  name: "Rockets",
  current_day: 2,
  finished: false,
  captain_id: "p1",
  captain_name: "Anna",
  captain_by_facilitator: false,
  votes: [{ participant_id: "p1", display_name: "Anna", votes: 1 }],
};

const BOARD: Board = {
  team_id: "t1",
  day: 2,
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
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/sessions/s1"]}>
      <Routes>
        <Route path="/sessions/:sessionId" element={<SessionPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("SessionPage of a Startup Flow session", () => {
  beforeEach(() => {
    vi.mocked(api.getSession).mockReset().mockResolvedValue(game());
    vi.mocked(api.sessionVersion).mockReset().mockResolvedValue({ version: "1" });
    vi.mocked(api.listTeams).mockReset().mockResolvedValue([ROCKETS]);
    vi.mocked(api.step).mockReset().mockResolvedValue({
      code: "play",
      day: 2,
      title: "The teams play",
      detail: "Each captain closes the team's day.",
      help: "Rules",
      close_allowed: true,
      help_opened: 0,
    });
    vi.mocked(api.listEvents).mockReset().mockResolvedValue([]);
    vi.mocked(api.eventLibrary).mockReset().mockResolvedValue([]);
    vi.mocked(api.assistantStatus).mockReset().mockResolvedValue({
      enabled: false,
      chat_model: null,
      fast_model: null,
      tools: [],
    });
    vi.mocked(api.dashboard).mockReset().mockResolvedValue([]);
    vi.mocked(api.listParticipants).mockReset().mockResolvedValue([]);
    vi.mocked(api.rounds).mockReset().mockResolvedValue([]);
    vi.mocked(api.results).mockReset().mockResolvedValue([]);
    vi.mocked(api.surveyResults).mockReset().mockResolvedValue({
      answers: [],
      paired: 0,
      mean_pre: null,
      mean_post: null,
    });
    vi.mocked(api.board).mockReset().mockResolvedValue(BOARD);
    vi.mocked(api.listCards).mockReset().mockResolvedValue([]);
    vi.mocked(api.setWipLimits).mockReset().mockResolvedValue(game());
    vi.mocked(api.finishSession)
      .mockReset()
      .mockResolvedValue(game({ status: "finished" }));
    vi.mocked(api.updateSettings)
      .mockReset()
      .mockResolvedValue(game({ status: "lobby" }));
  });

  it("closes days per team only, with the WIP switch on any day", async () => {
    renderPage();

    expect(await screen.findByRole("button", { name: "Close day 2 for Rockets" })).toBeVisible();
    // No session-wide "Close day" any more: every close button names its team.
    for (const button of screen.getAllByRole("button", { name: /^Close day/ })) {
      expect(button).toHaveAccessibleName(/ for /);
    }
    expect(screen.getByText("8 days")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Add a card" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Cards" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Switch on WIP limits" }));
    await waitFor(() => expect(api.setWipLimits).toHaveBeenCalledWith("s1", true));
  });

  it("finishes the game for every team only after asking", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Finish the game" }));
    expect(api.finishSession).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Yes, finish the game" }));

    await waitFor(() => expect(api.finishSession).toHaveBeenCalledWith("s1"));
  });

  it("shows the card list and the number of days in the lobby", async () => {
    vi.mocked(api.getSession).mockResolvedValue(game({ status: "lobby", current_day: 0 }));
    vi.mocked(api.listTeams).mockResolvedValue([{ ...ROCKETS, current_day: 0 }]);
    renderPage();

    expect(await screen.findByRole("heading", { name: "Cards" })).toBeInTheDocument();
    expect(screen.getByLabelText("Days of the game")).toHaveValue(8);
    expect(screen.queryByRole("button", { name: /^Close day/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Switch on WIP limits" })).not.toBeInTheDocument();
  });
});

describe("DaysSetting", () => {
  beforeEach(() => {
    vi.mocked(api.updateSettings)
      .mockReset()
      .mockResolvedValue(game({ status: "lobby", total_days: 10 }));
  });

  it("saves 1 to 30 days and refuses anything else before the request", async () => {
    const onSaved = vi.fn();
    render(<DaysSetting sessionId="s1" totalDays={8} onSaved={onSaved} />);
    const days = screen.getByLabelText("Days of the game");

    fireEvent.change(days, { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Save days" }));
    expect(screen.getByText("Enter 1 to 30 days")).toBeVisible();
    expect(api.updateSettings).not.toHaveBeenCalled();

    fireEvent.change(days, { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Save days" }));

    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith("s1", { total_days: 10 }));
    expect(await screen.findByText("The game has 10 days")).toBeInTheDocument();
    expect(onSaved).toHaveBeenCalled();
  });
});
