import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../components/Toasts";
import { api } from "../services/api";
import type { Board, GameEvent, GameSession, Retro, TeamState } from "../types/api";
import { DaysSetting, GameTimerControl, SessionPage, waitingEvents } from "./SessionPage";

vi.mock("../services/api", () => ({
  api: {
    getSession: vi.fn(),
    sessionVersion: vi.fn(),
    // The live stream never opens here: the pages poll the version every second, as without it.
    sessionLive: vi.fn(() => new Promise<never>(() => undefined)),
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
    sessionFeedback: vi.fn(),
    sessionRetros: vi.fn(),
    startRetro: vi.fn(),
    endRetro: vi.fn(),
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
    timer_minutes: null,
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
  my_vote_id: null,
};

const RETRO: Retro = {
  id: "r1",
  team_id: "t1",
  team_name: "Rockets",
  number: 1,
  first_day: 1,
  after_day: 4,
  minutes: 15,
  automatic: true,
  started_at: "2026-12-22T10:00:00Z",
  ended_at: null,
  seconds_left: 900,
  done_cards: 1,
  stuck_cards: 3,
  money_earned: 40,
  points_spent: 20,
  roi: 2,
};

function renderPage(path = "/sessions/s1") {
  return render(
    <MemoryRouter initialEntries={[path]}>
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
    vi.mocked(api.setTimer).mockReset().mockResolvedValue(game());
    vi.mocked(api.sessionFeedback).mockReset().mockResolvedValue([]);
    vi.mocked(api.sessionRetros).mockReset().mockResolvedValue([]);
    vi.mocked(api.startRetro).mockReset().mockResolvedValue(RETRO);
    vi.mocked(api.endRetro).mockReset().mockResolvedValue(RETRO);
  });

  it("opens on the overview and shows one section at a time, named in the address", async () => {
    renderPage();

    const nav = await screen.findByRole("navigation", { name: "Session sections" });
    const overview = within(nav).getByRole("link", { name: "Overview" });
    expect(overview).toHaveAttribute("aria-current", "page");
    expect(overview).toHaveAttribute("href", "/sessions/s1?view=overview");
    expect(screen.getByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Teams" })).not.toBeInTheDocument();
    // The status bar stays above every section.
    expect(screen.getByText("8 days")).toBeInTheDocument();

    fireEvent.click(within(nav).getByRole("link", { name: "Teams" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Teams" })).toHaveFocus());
    expect(screen.queryByRole("heading", { name: "Overview" })).not.toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Teams" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByText("8 days")).toBeInTheDocument();
  });

  it("closes days per team only, with the WIP switch on any day", async () => {
    renderPage("/sessions/s1?view=teams");

    expect(await screen.findByRole("button", { name: "Close day 2 for Rockets" })).toBeVisible();
    // No session-wide "Close day" any more: every close button names its team.
    for (const button of screen.getAllByRole("button", { name: /^Close day/ })) {
      expect(button).toHaveAccessibleName(/ for /);
    }

    fireEvent.click(screen.getByRole("link", { name: "Cards" }));
    expect(await screen.findByRole("heading", { name: "Add a card" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Cards" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: "Overview" }));
    fireEvent.click(await screen.findByRole("button", { name: "Switch on WIP limits" }));
    await waitFor(() => expect(api.setWipLimits).toHaveBeenCalledWith("s1", true));
  });

  it("tells the facilitator on every section that a team's retrospective started", async () => {
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={["/sessions/s1?view=dashboard"]}>
          <Routes>
            <Route path="/sessions/:sessionId" element={<SessionPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>,
    );

    // The page knows that no retrospective runs; then the team closes its day.
    await screen.findByRole("heading", { name: "Dashboard" });
    await waitFor(() => expect(api.sessionVersion).toHaveBeenCalled());
    await waitFor(async () => {
      expect(api.sessionRetros).toHaveBeenCalled();
      await Promise.all(vi.mocked(api.sessionRetros).mock.results.map((call) => call.value));
    });
    vi.mocked(api.sessionRetros).mockResolvedValue([RETRO]);
    vi.mocked(api.sessionVersion).mockResolvedValue({ version: "2" });

    const notice = "Rockets is in its retrospective after day 4 (it started by itself)";
    // The banner of the status bar...
    expect(await screen.findByText(`${notice}.`, {}, { timeout: 4000 })).toBeInTheDocument();
    // ...the toast (on screen and in its live region)...
    expect((await screen.findAllByText(notice)).length).toBeGreaterThan(0);
    // ...and the badge of the section.
    expect(
      screen.getByRole("link", { name: "Retrospective, 1 team is in its retrospective" }),
    ).toBeInTheDocument();
  });

  it("starts a team's retrospective with the given minutes, without the WIP limits", async () => {
    renderPage("/sessions/s1?view=retro");

    fireEvent.change(await screen.findByLabelText("Minutes for the next one"), {
      target: { value: "10" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start the retrospective of Rockets" }));

    await waitFor(() => expect(api.startRetro).toHaveBeenCalledWith("t1", 10));
    expect(api.setWipLimits).not.toHaveBeenCalled();
  });

  it("refuses a length that is not 1 to 120 minutes", async () => {
    renderPage("/sessions/s1?view=retro");

    fireEvent.change(await screen.findByLabelText("Minutes for the next one"), {
      target: { value: "0" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start the retrospective of Rockets" }));

    expect(await screen.findByText("Enter 1 to 120 minutes")).toBeInTheDocument();
    expect(api.startRetro).not.toHaveBeenCalled();
  });

  it("shows the numbers of a running retrospective and ends it", async () => {
    vi.mocked(api.sessionRetros).mockResolvedValue([RETRO]);
    renderPage("/sessions/s1?view=retro");

    const table = await screen.findByRole("region", { name: "Retrospective numbers" });
    expect(within(table).getByText("days 1–4")).toBeInTheDocument();
    expect(within(table).getByText("$2.00")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "End the retrospective of Rockets" }));

    await waitFor(() => expect(api.endRetro).toHaveBeenCalledWith("t1"));
  });

  it("changes the day of the automatic retrospective, or switches it off", async () => {
    vi.mocked(api.getSession).mockResolvedValue(game({ retro_after_day: 4, retro_minutes: 15 }));
    renderPage("/sessions/s1?view=retro");

    const day = await screen.findByLabelText("Starts by itself after day");
    expect(day).toHaveValue(4);
    fireEvent.change(day, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith("s1", {
        retro_after_day: null,
        retro_minutes: 15,
      }),
    );
  });

  it("finishes the game for every team only after asking", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Finish the game" }));
    expect(api.finishSession).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Yes, finish the game" }));

    await waitFor(() => expect(api.finishSession).toHaveBeenCalledWith("s1"));
  });

  it("shows the card list under Cards and the number of days under Settings in the lobby", async () => {
    vi.mocked(api.getSession).mockResolvedValue(game({ status: "lobby", current_day: 0 }));
    vi.mocked(api.listTeams).mockResolvedValue([{ ...ROCKETS, current_day: 0 }]);
    renderPage("/sessions/s1?view=cards");

    expect(await screen.findByRole("heading", { name: "Cards" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Settings" }));
    expect(await screen.findByLabelText("Days of the game")).toHaveValue(8);
    expect(screen.queryByRole("button", { name: /^Close day/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: "Overview" }));
    const start = await screen.findByRole("button", { name: "Start the game" });
    await waitFor(() => expect(start).toBeEnabled());
    expect(screen.queryByRole("button", { name: "Switch on WIP limits" })).not.toBeInTheDocument();
  });

  it("sets the game timer in the lobby and shows it waiting in the status bar", async () => {
    vi.mocked(api.getSession).mockResolvedValue(
      game({ status: "lobby", current_day: 0, timer_minutes: 90 }),
    );
    renderPage();

    expect(await screen.findByRole("timer")).toHaveTextContent(
      "Game time 1:30:00 (starts with the game)",
    );
    expect(screen.getByText("The timer starts with the game: 90 minutes.")).toBeInTheDocument();
    const minutes = screen.getByLabelText("Length in minutes");
    expect(minutes).toHaveValue(90);
    fireEvent.change(minutes, { target: { value: "120" } });
    fireEvent.click(screen.getByRole("button", { name: "Change game timer" }));
    await waitFor(() => expect(api.setTimer).toHaveBeenCalledWith("s1", 120));

    const stop = screen.getByRole("button", { name: "Stop game timer" });
    await waitFor(() => expect(stop).toBeEnabled());
    fireEvent.click(stop);
    await waitFor(() => expect(api.setTimer).toHaveBeenCalledWith("s1", 0));
  });

  it("counts the game time down in the status bar while the game runs", async () => {
    vi.mocked(api.getSession).mockResolvedValue(
      game({ timer_seconds_left: 5400, timer_minutes: 90 }),
    );
    renderPage();

    expect(await screen.findByRole("timer")).toHaveTextContent(/^Game time 1:(30:00|29:59)$/);
    expect(screen.getByRole("button", { name: "Restart game timer" })).toBeEnabled();
  });

  it("marks the events that wait for a decision and the players without a team", async () => {
    vi.mocked(api.listEvents).mockResolvedValue([
      { id: "e1", status: "proposed" } as GameEvent,
      { id: "e2", status: "applied" } as GameEvent,
    ]);
    vi.mocked(api.listParticipants).mockResolvedValue([
      { id: "p9", session_id: "s1", team_id: null, display_name: "Ben", role: "player" },
    ]);
    renderPage();

    expect(
      await screen.findByRole("link", { name: "Events, 1 event waits for you" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("link", { name: "Participants, 1 participant has no team" }),
    ).toBeInTheDocument();
  });

  it("shows the published feedback of every team next to the draft tool", async () => {
    vi.mocked(api.sessionFeedback).mockResolvedValue([
      {
        team_id: "t1",
        team_name: "Rockets",
        items: [
          {
            draft_id: "d1",
            number: 1,
            team_day: 4,
            created_at: "2026-12-12T10:00:00Z",
            approved_at: "2026-12-12T10:05:00Z",
            content: {
              summary: "A calm first round.",
              went_well: [],
              to_improve: [],
              experiments: [],
            },
          },
        ],
      },
      { team_id: "t2", team_name: "Comets", items: [] },
    ]);
    renderPage("/sessions/s1?view=assistant");

    expect(await screen.findByRole("heading", { name: "AI assistant" })).toBeInTheDocument();
    const history = screen.getByRole("region", { name: "Published feedback" });
    expect(await within(history).findByRole("heading", { name: "Rockets" })).toBeInTheDocument();
    expect(within(history).getByText("A calm first round.")).toBeInTheDocument();
    expect(within(history).queryByRole("heading", { name: "Comets" })).not.toBeInTheDocument();
  });
});

describe("GameTimerControl", () => {
  it("refuses a length outside 1 to 240 minutes before sending it", () => {
    const onSet = vi.fn();
    render(<GameTimerControl game={game({ timer_minutes: null })} busy={false} onSet={onSet} />);

    const minutes = screen.getByLabelText("Length in minutes");
    fireEvent.change(minutes, { target: { value: "300" } });
    fireEvent.click(screen.getByRole("button", { name: "Start game timer" }));
    expect(screen.getByText("Enter 1 to 240 minutes")).toBeVisible();
    expect(onSet).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Stop game timer" })).not.toBeInTheDocument();

    fireEvent.change(minutes, { target: { value: "45" } });
    fireEvent.click(screen.getByRole("button", { name: "Start game timer" }));
    expect(onSet).toHaveBeenCalledWith(45);
  });

  it("counts only the events that wait for the facilitator", () => {
    expect(
      waitingEvents([
        { status: "proposed" },
        { status: "confirmed" },
        { status: "applied" },
        { status: "dismissed" },
      ] as GameEvent[]),
    ).toBe(2);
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
