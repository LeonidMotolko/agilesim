import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { setAuth } from "../services/authStorage";
import { ApiError } from "../services/http";
import { AuthProvider } from "../state/AuthContext";
import { scrumState } from "../testing/scrumFixtures";
import type {
  Board,
  Card,
  GameEvent,
  GameSession,
  Participant,
  Retro,
  SpendResult,
  TeamFeedback,
  TeamState,
} from "../types/api";
import {
  CaptainPanel,
  DAY_INSTRUCTIONS,
  FeedbackCard,
  PlayPage,
  RefactoringOffer,
  CloseDayBar,
  SpendPanel,
  usablePoints,
  SurveyCard,
  describeRoll,
  describeSpend,
  eventsOfTeamDay,
  lockReason,
  noRollReason,
  spendNeed,
  teamBadge,
} from "./PlayPage";

vi.mock("../services/api", () => ({
  api: {
    me: vi.fn(),
    board: vi.fn(),
    listTeams: vi.fn(),
    captainVote: vi.fn(),
    closeTeamDay: vi.fn(),
    teamVersion: vi.fn(),
    // The live stream never opens here: the pages poll the version every second, as without it.
    sessionLive: vi.fn(() => new Promise<never>(() => undefined)),
    listEvents: vi.fn(),
    getSession: vi.fn(),
    teamFeedback: vi.fn(),
    mySurvey: vi.fn(),
    answerSurvey: vi.fn(),
    scrumState: vi.fn(),
  },
}));

/** The player's page needs a router: the open section is in the address (?view=). */
function renderPlay(path = "/play"): ReturnType<typeof render> {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <PlayPage />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function card(overrides: Partial<Card> = {}): Card {
  return {
    id: "c1",
    number: 104,
    title: "Pitch deck upload",
    value: 100,
    is_emergency: false,
    stage: "development",
    state: "in_progress",
    is_blocked: false,
    squares_left: { analysis: 0, development: 2, testing: 3 },
    squares_total: { analysis: 3, development: 5, testing: 3 },
    entered_today: false,
    ...overrides,
  };
}

function resultOf(overrides: Partial<SpendResult> = {}, cardOverrides: Partial<Card> = {}) {
  return {
    card: card(cardOverrides),
    points_spent: 1,
    squares_crossed: 0,
    points_lost_to_rounding: 0,
    points_left: 4,
    replayed: false,
    ...overrides,
  } satisfies SpendResult;
}

describe("describeSpend", () => {
  it("says that the card is unblocked once the last block point is spent", () => {
    const message = describeSpend(card({ is_blocked: true }), resultOf({ points_left: 1 }));
    expect(message).toBe("ID-104 is unblocked; 1 point left");
  });

  it("says that the points went to the block while the card stays blocked", () => {
    const blocked = card({ is_blocked: true });
    const message = describeSpend(blocked, resultOf({}, { is_blocked: true }));
    expect(message).toBe("Points went to unblocking ID-104; 4 points left");
  });

  it("counts crossed squares with the right plural", () => {
    expect(describeSpend(card(), resultOf({ squares_crossed: 1 }))).toBe(
      "Crossed out 1 square; 4 points left",
    );
    expect(describeSpend(card(), resultOf({ squares_crossed: 2 }))).toBe(
      "Crossed out 2 squares; 4 points left",
    );
  });

  it("says how many points help lost to rounding (US-09)", () => {
    const result = resultOf({ points_spent: 3, squares_crossed: 1, points_lost_to_rounding: 1 });
    expect(describeSpend(card(), result)).toBe(
      "Crossed out 1 square; 1 point lost to rounding; 4 points left",
    );
  });
});

function boardWith(overrides: Partial<Board> = {}): Board {
  return {
    team_id: "t1",
    day: 3,
    total_days: 8,
    finished: false,
    captain_id: null,
    captain_name: null,
    is_captain: false,
    close_day: { allowed: false, reasons: [] },
    wip_limits_enabled: false,
    cards: [card()],
    wip: [],
    dice: [
      { stage: "analysis", day: 3, value: 3, points: 3, points_left: 3 },
      { stage: "development", day: 3, value: 6, points: 7, points_left: 7 },
    ],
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

describe("SpendPanel", () => {
  it("names the chosen card and the points it still needs", () => {
    render(<SpendPanel board={boardWith()} selectedId="c1" busy={false} onSpend={vi.fn()} />);

    expect(screen.getByText("ID-104 needs 2 Development points; you have 7")).toBeVisible();
  });

  it("offers no more points than the card can use, so the server never refuses them", () => {
    // The supervisor's case: the die gave more points than the card needs.
    const onSpend = vi.fn();
    render(<SpendPanel board={boardWith()} selectedId="c1" busy={false} onSpend={onSpend} />);

    for (let press = 0; press < 8; press += 1) {
      fireEvent.click(screen.getByRole("button", { name: "More points" }));
    }
    expect(screen.getByLabelText("Points to spend")).toHaveTextContent("2");
    expect(screen.getByRole("button", { name: "More points" })).toBeDisabled();
  });

  it("spends the points of the card's own stage, up to 7 after refactoring", () => {
    const onSpend = vi.fn();
    const big = card({ squares_left: { development: 9 } });
    render(
      <SpendPanel
        board={boardWith({ cards: [big] })}
        selectedId="c1"
        busy={false}
        onSpend={onSpend}
      />,
    );

    expect(screen.getByRole("radio", { name: "Development, 7 points left" })).toBeChecked();
    for (let press = 0; press < 8; press += 1) {
      fireEvent.click(screen.getByRole("button", { name: "More points" }));
    }
    expect(screen.getByLabelText("Points to spend")).toHaveTextContent("7");
    expect(screen.queryByRole("button", { name: "Give as help" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Spend" }));

    expect(onSpend).toHaveBeenCalledWith(
      expect.objectContaining({ id: "c1" }),
      "development",
      7,
      false,
    );
  });

  it("gives points of another stage only as help, with at least 2 points", () => {
    const onSpend = vi.fn();
    render(<SpendPanel board={boardWith()} selectedId="c1" busy={false} onSpend={onSpend} />);

    fireEvent.click(screen.getByRole("radio", { name: "Analysis, 3 points left" }));
    expect(screen.getByRole("button", { name: "Spend" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Give as help" })).toBeDisabled();
    expect(screen.getByText(/needs at least 2 points/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "More points" }));
    fireEvent.click(screen.getByRole("button", { name: "More points" }));
    expect(
      screen.getByText(/3 points cross out 1 square, 1 point lost to rounding/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Give as help" }));

    expect(onSpend).toHaveBeenCalledWith(
      expect.objectContaining({ id: "c1" }),
      "analysis",
      3,
      true,
    );
  });

  it("waits while the game is paused", () => {
    render(
      <SpendPanel
        board={boardWith({ paused: true })}
        selectedId="c1"
        busy={false}
        locked="Game paused"
        onSpend={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Spend" })).toBeDisabled();
    expect(screen.getByText("Game paused.")).toBeInTheDocument();
  });

  it("gives no points to a card that entered its stage today, and says from when", () => {
    const entered = card({ stage: "testing", entered_today: true });
    render(
      <SpendPanel
        board={boardWith({
          day: 4,
          cards: [entered],
          dice: [{ stage: "testing", day: 4, value: 4, points: 4, points_left: 4 }],
        })}
        selectedId="c1"
        busy={false}
        onSpend={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Spend" })).toBeDisabled();
    expect(
      screen.getByText(
        "ID-104 entered Testing today: it can take Testing points and move from day 5.",
      ),
    ).toBeInTheDocument();
  });

  it("sends every point to the open emergency card (US-13)", () => {
    const urgent = card({ id: "c9", number: 999, is_emergency: true, stage: "analysis" });
    const board = boardWith({ emergency_open: true, cards: [card(), urgent] });
    const { rerender } = render(
      <SpendPanel board={board} selectedId="c1" busy={false} onSpend={vi.fn()} />,
    );
    expect(screen.getByRole("button", { name: "Spend" })).toBeDisabled();
    expect(screen.getByText(/All dice go to the emergency card/)).toBeInTheDocument();

    rerender(<SpendPanel board={board} selectedId="c9" busy={false} onSpend={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Spend" })).toBeEnabled();
  });
});

describe("SpendPanel with a blocked card", () => {
  it("names the stage whose points unblock the card", () => {
    const blocked = card({ stage: "testing", is_blocked: true });
    render(
      <SpendPanel
        board={boardWith({ cards: [blocked] })}
        selectedId="c1"
        busy={false}
        onSpend={vi.fn()}
      />,
    );

    expect(screen.getByText("Card blocked: only Testing points can unblock it.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Give as help" })).toBeDisabled();
  });
});

const SKIP_TESTING: GameEvent = {
  id: "e9",
  day: 3,
  title: "Testers are sick",
  description: "Nobody tests today.",
  source: "manual",
  status: "applied",
  effect: "skip_roll",
  effect_stage: "testing",
  effect_amount: null,
  effect_points: null,
  effect_text: "The Testing die is not rolled today",
  applied_at: "2026-12-07T10:00:00Z",
  team_ids: [],
  team_days: {},
};

describe("today's rules (own events with an effect)", () => {
  it("names the event that skips the die of a stage", () => {
    const board = boardWith({ no_roll_stages: ["testing"] });

    expect(noRollReason(board, [SKIP_TESTING], "testing")).toBe("No roll today: Testers are sick");
    expect(noRollReason(board, [], "testing")).toBe("No roll today");
    expect(noRollReason(board, [SKIP_TESTING], "analysis")).toBeUndefined();
  });

  it("shows the points of a roll when they differ from the face", () => {
    expect(describeRoll({ stage: "testing", day: 3, value: 4, points: 3, points_left: 3 })).toBe(
      "Testing die: 4 → 3 points",
    );
    expect(describeRoll({ stage: "analysis", day: 3, value: 5, points: 5, points_left: 5 })).toBe(
      "Analysis die: 5",
    );
  });
});

describe("spendNeed", () => {
  it("counts the squares of the card's stage against the points of that die", () => {
    const board = boardWith();
    expect(spendNeed(card({ squares_left: { development: 1 } }), board)).toBe(
      "ID-104 needs 1 Development point; you have 7",
    );
    expect(spendNeed(card({ stage: "testing" }), board)).toBe(
      "ID-104 needs 3 Testing points; you have 0",
    );
    expect(spendNeed(card({ squares_left: { development: 0 } }), board)).toBe(
      "ID-104 needs no more Development points: move it on",
    );
    expect(spendNeed(card({ is_blocked: true }), board)).toBe(
      "ID-104 is blocked: Development points unblock it; you have 7",
    );
  });
});

describe("lockReason", () => {
  it("locks the board only while the game is paused (no event lock any more)", () => {
    expect(lockReason(boardWith())).toBeNull();
    expect(lockReason(boardWith({ paused: true }))).toBe("Game paused");
  });
});

describe("eventsOfTeamDay", () => {
  const rush: GameEvent = {
    ...SKIP_TESTING,
    id: "e1",
    day: 5,
    team_ids: ["t1", "t2"],
    team_days: { t1: 3, t2: 5 },
  };

  it("takes the events that hit this team on its own current day", () => {
    expect(eventsOfTeamDay([rush], "t1", 3).map((event) => event.id)).toEqual(["e1"]);
    expect(eventsOfTeamDay([rush], "t1", 5)).toEqual([]);
    expect(eventsOfTeamDay([rush], "t2", 5).map((event) => event.id)).toEqual(["e1"]);
  });

  it("leaves out events of other teams and events that are not applied", () => {
    expect(eventsOfTeamDay([rush], "t3", 3)).toEqual([]);
    expect(eventsOfTeamDay([{ ...rush, status: "proposed" }], "t1", 3)).toEqual([]);
  });

  it("counts an event without team days on its own day", () => {
    expect(eventsOfTeamDay([SKIP_TESTING], "t9", 3)).toHaveLength(1);
  });
});

describe("SpendPanel after the game", () => {
  const board = boardWith({
    day: 8,
    wip_limits_enabled: true,
    dice: [{ stage: "development", day: 8, value: 5, points: 5, points_left: 3 }],
  });

  it("explains why points can no longer be spent and disables the button", () => {
    render(<SpendPanel board={board} selectedId="c1" busy={false} finished onSpend={vi.fn()} />);

    expect(screen.getByText(/the game is over/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Spend" })).toBeDisabled();
  });
});

describe("RefactoringOffer", () => {
  const day6 = boardWith({
    day: 6,
    wip_limits_enabled: true,
    cards: [],
    dice: [],
    refactoring_available: true,
  });

  it("asks to roll the Development die first", () => {
    render(<RefactoringOffer board={day6} busy={false} onRefactor={vi.fn()} />);

    expect(screen.getByText(/Roll the Development die first/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Refactor/ })).toBeDisabled();
  });

  it("refactors only while the whole roll is still there", () => {
    const onRefactor = vi.fn().mockResolvedValue(true);
    const rolled = { stage: "development", day: 6, value: 3, points: 3, points_left: 3 };
    const { rerender } = render(
      <RefactoringOffer board={{ ...day6, dice: [rolled] }} busy={false} onRefactor={onRefactor} />,
    );

    fireEvent.click(screen.getByRole("button", { name: /Refactor/ }));
    expect(onRefactor).toHaveBeenCalledTimes(1);
    rerender(
      <RefactoringOffer
        board={{ ...day6, dice: [{ ...rolled, points_left: 2 }] }}
        busy={false}
        onRefactor={onRefactor}
      />,
    );
    expect(screen.getByRole("button", { name: /Refactor/ })).toBeDisabled();
  });

  it("reminds the team of the bonus after refactoring", () => {
    const done = { ...day6, refactoring_available: false, refactored_on_day: 6 };
    render(<RefactoringOffer board={done} busy={false} onRefactor={vi.fn()} />);

    expect(screen.getByText(/Refactored on day 6/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("SurveyCard", () => {
  beforeEach(() => {
    vi.mocked(api.mySurvey).mockReset();
    vi.mocked(api.answerSurvey).mockReset();
  });

  it("asks the confidence question once and thanks the player (US-25)", async () => {
    vi.mocked(api.mySurvey)
      .mockResolvedValueOnce({ pre: null, post: null, open_phase: "pre" })
      .mockResolvedValue({ pre: 4, post: null, open_phase: null });
    vi.mocked(api.answerSurvey).mockResolvedValue({ pre: 4, post: null, open_phase: null });
    render(<SurveyCard />);

    expect(
      await screen.findByRole("heading", { name: "How confident are you in Kanban?" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "4 of 5" }));

    expect(await screen.findByText("Thank you for your answer.")).toBeInTheDocument();
    expect(api.answerSurvey).toHaveBeenCalledWith("pre", 4);
    expect(screen.queryByRole("heading", { name: /How confident/ })).not.toBeInTheDocument();
  });

  it("shows nothing when no question is open", async () => {
    vi.mocked(api.mySurvey).mockResolvedValue({ pre: 3, post: 5, open_phase: null });
    const { container } = render(<SurveyCard />);

    await waitFor(() => expect(api.mySurvey).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

function feedbackItem(overrides: Partial<TeamFeedback> = {}): TeamFeedback {
  return {
    draft_id: "d1",
    content: {
      summary: "You finished 4 cards.",
      went_well: ["ID-104 went through quickly."],
      to_improve: [],
      experiments: ["Keep Analysis at 2 cards."],
    },
    approved_at: "2026-12-05T10:00:00Z",
    number: 1,
    team_day: 4,
    created_at: "2026-12-05T09:58:00Z",
    ...overrides,
  };
}

describe("FeedbackCard", () => {
  it("shows the approved feedback of the team (US-23)", () => {
    render(<FeedbackCard feedback={[feedbackItem()]} />);

    expect(screen.getByRole("heading", { name: "Feedback from your facilitator" })).toBeVisible();
    expect(screen.getByText("You finished 4 cards.")).toBeInTheDocument();
    expect(screen.getByText("Keep Analysis at 2 cards.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "What to improve" })).not.toBeInTheDocument();
  });

  it("shows each feedback as its own block, the newest open and older ones folded", () => {
    const second = feedbackItem({
      draft_id: "d2",
      number: 2,
      team_day: 8,
      approved_at: "2026-12-05T14:32:00Z",
      content: { summary: "The final round.", went_well: [], to_improve: [], experiments: [] },
    });
    // The server sends the newest first; the blocks keep that order whatever comes in.
    const { container } = render(<FeedbackCard feedback={[feedbackItem(), second]} />);

    const blocks = container.querySelectorAll("details");
    expect(blocks).toHaveLength(2);
    const time = new Date("2026-12-05T14:32:00Z");
    const clock = `${String(time.getHours()).padStart(2, "0")}:${String(time.getMinutes()).padStart(2, "0")}`;
    expect(blocks[0]?.querySelector("summary")).toHaveTextContent(`Feedback 2 · day 8 · ${clock}`);
    expect(blocks[0]).toHaveAttribute("open");
    expect(blocks[1]?.querySelector("summary")).toHaveTextContent(/^Feedback 1 · day 4 · /);
    expect(blocks[1]).not.toHaveAttribute("open");
  });

  it("says that no feedback has come yet", () => {
    render(<FeedbackCard feedback={[]} />);

    expect(screen.getByText(/No feedback yet/)).toBeInTheDocument();
  });
});

describe("PlayPage after a team change (M1)", () => {
  const anna: Participant = {
    id: "p1",
    session_id: "s1",
    team_id: "t1",
    display_name: "Anna",
    role: "player",
  };

  beforeEach(() => {
    const forbidden = new ApiError(403, "forbidden", "You are not a player of this team");
    vi.mocked(api.teamVersion).mockReset().mockRejectedValue(forbidden);
    vi.mocked(api.board).mockReset().mockRejectedValue(forbidden);
    vi.mocked(api.listEvents).mockReset().mockResolvedValue([]);
    vi.mocked(api.listTeams).mockReset().mockRejectedValue(forbidden);
    vi.mocked(api.getSession).mockReset().mockRejectedValue(forbidden);
    vi.mocked(api.teamFeedback).mockReset().mockRejectedValue(forbidden);
    vi.mocked(api.mySurvey).mockReset().mockResolvedValue({
      pre: null,
      post: null,
      open_phase: null,
    });
    vi.mocked(api.me)
      .mockReset()
      .mockResolvedValue({ ...anna, team_id: null });
    setAuth({ token: "t", role: "participant", participant: anna, rejoinToken: null });
  });

  afterEach(() => {
    setAuth(null);
  });

  it("reads the player again and shows the waiting screen when she has no team", async () => {
    renderPlay();

    expect(
      await screen.findByText(/Your facilitator is putting the players into teams/),
    ).toBeInTheDocument();
    expect(api.me).toHaveBeenCalled();
  });
});

describe("PlayPage with today's rules", () => {
  const anna: Participant = {
    id: "p1",
    session_id: "s1",
    team_id: "t1",
    display_name: "Anna",
    role: "player",
  };

  beforeEach(() => {
    vi.mocked(api.getSession)
      .mockReset()
      .mockResolvedValue({
        id: "s1",
        kind: "kanban",
        status: "running",
        timer_seconds_left: null,
      } as GameSession);
    vi.mocked(api.teamVersion).mockReset().mockResolvedValue({ version: "1.1" });
    vi.mocked(api.board)
      .mockReset()
      .mockResolvedValue(
        boardWith({
          dice: [],
          rules_today: [
            "The Testing die is not rolled today",
            "Analysis rolls give 1 point more today",
          ],
          no_roll_stages: ["testing"],
        }),
      );
    vi.mocked(api.listEvents).mockReset().mockResolvedValue([SKIP_TESTING]);
    vi.mocked(api.listTeams).mockReset().mockResolvedValue([]);
    vi.mocked(api.teamFeedback).mockReset().mockResolvedValue([]);
    vi.mocked(api.mySurvey).mockReset().mockResolvedValue({
      pre: null,
      post: null,
      open_phase: null,
    });
    setAuth({ token: "t", role: "participant", participant: anna, rejoinToken: null });
  });

  afterEach(() => {
    setAuth(null);
  });

  it("lists the rules near the dice and locks the die of the skipped stage", async () => {
    renderPlay();

    const rules = await screen.findByRole("list", { name: "Rules of today" });
    expect(rules).toHaveTextContent("The Testing die is not rolled today");
    expect(rules).toHaveTextContent("Analysis rolls give 1 point more today");
    const testing = screen.getByRole("button", { name: "Roll the Testing die" });
    expect(testing).toBeDisabled();
    await waitFor(() =>
      expect(testing).toHaveAccessibleDescription("No roll today: Testers are sick"),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Roll the Analysis die" })).toBeEnabled(),
    );
  });
});

describe("PlayPage in a LegoScrum session", () => {
  const anna: Participant = {
    id: "p1",
    session_id: "s1",
    team_id: "t1",
    display_name: "Anna",
    role: "player",
  };

  beforeEach(() => {
    vi.mocked(api.getSession)
      .mockReset()
      .mockResolvedValue({ id: "s1", kind: "scrum", status: "running" } as GameSession);
    vi.mocked(api.teamVersion).mockReset().mockResolvedValue({ version: "1.1" });
    vi.mocked(api.scrumState).mockReset().mockResolvedValue(scrumState());
    vi.mocked(api.board).mockReset();
    vi.mocked(api.mySurvey).mockReset().mockResolvedValue({
      pre: null,
      post: null,
      open_phase: "pre",
    });
    setAuth({ token: "t", role: "participant", participant: anna, rejoinToken: null });
  });

  afterEach(() => {
    setAuth(null);
  });

  it("shows the sprint page instead of the Kanban board, with the Scrum survey", async () => {
    renderPlay("/play?view=survey");

    expect(await screen.findByRole("heading", { name: "Your sprint" })).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: "How confident are you in Scrum?" }),
    ).toBeInTheDocument();
    expect(api.board).not.toHaveBeenCalled();
  });
});

describe("PlayPage for a player without a team (V2-06)", () => {
  const ben: Participant = {
    id: "p2",
    session_id: "s1",
    team_id: null,
    display_name: "Ben",
    role: "player",
  };

  beforeEach(() => {
    vi.mocked(api.me).mockReset().mockResolvedValue(ben);
    vi.mocked(api.mySurvey).mockReset().mockResolvedValue({
      pre: null,
      post: null,
      open_phase: "pre",
    });
    setAuth({ token: "t", role: "participant", participant: ben, rejoinToken: null });
  });

  afterEach(() => {
    setAuth(null);
  });

  it("asks a LegoScrum player about Scrum, never about Kanban", async () => {
    vi.mocked(api.getSession)
      .mockReset()
      .mockResolvedValue({ id: "s1", kind: "scrum", status: "lobby" } as GameSession);
    renderPlay();

    expect(
      await screen.findByRole("heading", { name: "How confident are you in Scrum?" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /in Kanban/ })).not.toBeInTheDocument();
    expect(api.getSession).toHaveBeenCalledWith("s1", expect.anything());
  });

  it("asks a Startup Flow player about Kanban", async () => {
    vi.mocked(api.getSession)
      .mockReset()
      .mockResolvedValue({ id: "s1", kind: "kanban", status: "lobby" } as GameSession);
    renderPlay();

    expect(
      await screen.findByRole("heading", { name: "How confident are you in Kanban?" }),
    ).toBeInTheDocument();
  });

  it("asks nothing until the game is known", async () => {
    vi.mocked(api.getSession)
      .mockReset()
      .mockReturnValue(new Promise<GameSession>(() => undefined));
    renderPlay();

    expect(
      await screen.findByText(/Your facilitator is putting the players into teams/),
    ).toBeInTheDocument();
    await waitFor(() => expect(api.getSession).toHaveBeenCalled());
    expect(screen.queryByRole("heading", { name: /How confident/ })).not.toBeInTheDocument();
  });
});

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

describe("CaptainPanel", () => {
  const captain = { captain_id: "p1", captain_name: "Anna", is_captain: true };

  it("shows everyone the instructions and what is still missing today", () => {
    render(
      <CaptainPanel
        board={boardWith({
          captain_id: "p1",
          captain_name: "Anna",
          close_day: { allowed: false, reasons: ["Roll the Testing die"] },
        })}
        team={team()}
        participantId="p2"
        busy={false}
        finished={false}
        locked={null}
        onVote={vi.fn()}
        onCloseDay={vi.fn()}
      />,
    );

    expect(screen.getByText(DAY_INSTRUCTIONS)).toBeVisible();
    expect(screen.getByText("Your captain is Anna (chosen by vote).")).toBeVisible();
    expect(screen.getByRole("list", { name: "Before the day can be closed:" })).toHaveTextContent(
      "Roll the Testing die",
    );
    // Only the captain closes the day.
    expect(screen.queryByRole("button", { name: /^Close day/ })).not.toBeInTheDocument();
  });

  it("lets the captain close the day only when it is allowed, then moves the focus", async () => {
    const onCloseDay = vi.fn().mockResolvedValue(true);
    const props = {
      team: team(),
      participantId: "p1",
      busy: false,
      finished: false,
      locked: null,
      onVote: vi.fn(),
      onCloseDay,
    };
    const { rerender } = render(
      <CaptainPanel
        {...props}
        board={boardWith({
          ...captain,
          close_day: { allowed: false, reasons: ["Spend at least one point today"] },
        })}
      />,
    );
    const button = screen.getByRole("button", { name: "Close day 3" });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription("Before the day can be closed:");
    expect(
      screen.getByText("You are the captain (chosen by vote): you close the day."),
    ).toBeVisible();

    rerender(
      <CaptainPanel
        {...props}
        board={boardWith({ ...captain, close_day: { allowed: true, reasons: [] } })}
      />,
    );
    expect(button).toBeEnabled();
    fireEvent.click(button);

    await waitFor(() => expect(onCloseDay).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Your team's day" })).toHaveFocus(),
    );
  });

  it("does not let the captain close the day while the game is paused", () => {
    render(
      <CaptainPanel
        board={boardWith({ ...captain, paused: true, close_day: { allowed: true, reasons: [] } })}
        team={team()}
        participantId="p1"
        busy={false}
        finished={false}
        locked="Game paused"
        onVote={vi.fn()}
        onCloseDay={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Close day 3" })).toBeDisabled();
  });

  it("lets a player vote for a member of her team, with the votes so far", async () => {
    const onVote = vi.fn().mockResolvedValue(true);
    render(
      <CaptainPanel
        board={boardWith()}
        team={team({ captain_id: null, captain_name: null })}
        participantId="p1"
        busy={false}
        finished={false}
        locked={null}
        onVote={onVote}
        onCloseDay={vi.fn()}
      />,
    );

    expect(screen.getByText("No captain yet: vote for one of your team below.")).toBeVisible();
    const vote = screen.getByRole("button", { name: "Vote" });
    expect(vote).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Anna (you): 2 votes" })).not.toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "Ben: 1 vote" }));
    fireEvent.click(vote);

    await waitFor(() => expect(onVote).toHaveBeenCalledWith("p2", "Ben"));
  });

  it("says when the facilitator set the captain", () => {
    render(
      <CaptainPanel
        board={boardWith({ captain_id: "p2", captain_name: "Ben" })}
        team={team({ captain_id: "p2", captain_name: "Ben", captain_by_facilitator: true })}
        participantId="p1"
        busy={false}
        finished={false}
        locked={null}
        onVote={vi.fn()}
        onCloseDay={vi.fn()}
      />,
    );

    expect(screen.getByText("Your captain is Ben (set by your facilitator).")).toBeVisible();
    expect(screen.getByText(/the votes count again/)).toBeVisible();
  });

  it("shows no instructions, close button or vote once the team has finished", () => {
    render(
      <CaptainPanel
        board={boardWith({
          ...captain,
          finished: true,
          close_day: { allowed: false, reasons: [] },
        })}
        team={team()}
        participantId="p1"
        busy={false}
        finished
        locked={null}
        onVote={vi.fn()}
        onCloseDay={vi.fn()}
      />,
    );

    expect(screen.queryByText(DAY_INSTRUCTIONS)).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("CaptainPanel after the player has voted", () => {
  const props = {
    team: team(),
    participantId: "p1",
    busy: false,
    finished: false,
    locked: null,
    onCloseDay: vi.fn(),
  };

  it("hides the vote form behind the player's vote and opens it again on request", async () => {
    const onVote = vi.fn().mockResolvedValue(true);
    render(<CaptainPanel {...props} board={boardWith({ my_vote_id: "p2" })} onVote={onVote} />);

    expect(screen.queryByRole("group", { name: "Vote for your captain" })).not.toBeInTheDocument();
    expect(screen.getByText("You voted for Ben.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Change vote" }));

    // The form opens with the vote ticked, and the focus goes to it.
    const ben = screen.getByRole("radio", { name: "Ben: 1 vote" });
    expect(ben).toBeChecked();
    await waitFor(() => expect(ben).toHaveFocus());
    fireEvent.click(screen.getByRole("button", { name: "Keep my vote" }));

    expect(screen.queryByRole("group", { name: "Vote for your captain" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Change vote" })).toHaveFocus());
    expect(onVote).not.toHaveBeenCalled();
  });

  it("closes the form again after a changed vote", async () => {
    const onVote = vi.fn().mockResolvedValue(true);
    const { rerender } = render(
      <CaptainPanel {...props} board={boardWith({ my_vote_id: "p2" })} onVote={onVote} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Change vote" }));
    fireEvent.click(screen.getByRole("radio", { name: "Anna (you): 2 votes" }));
    fireEvent.click(screen.getByRole("button", { name: "Vote" }));
    await waitFor(() => expect(onVote).toHaveBeenCalledWith("p1", "Anna"));

    // The board reloads with the new vote.
    rerender(<CaptainPanel {...props} board={boardWith({ my_vote_id: "p1" })} onVote={onVote} />);
    expect(await screen.findByText("You voted for yourself.")).toBeVisible();
    expect(screen.queryByRole("group", { name: "Vote for your captain" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Change vote" })).toHaveFocus());
  });
});

describe("teamBadge", () => {
  it("asks the captain to close the day, else a player without a vote to vote", () => {
    const ready = boardWith({ is_captain: true, close_day: { allowed: true, reasons: [] } });
    expect(teamBadge(ready, false, null)?.text).toBe("Close");
    expect(teamBadge(ready, false, "Game paused")?.text).toBe("Vote");
    expect(teamBadge(boardWith({ my_vote_id: "p2" }), false, null)).toBeNull();
    expect(teamBadge(ready, true, null)).toBeNull();
  });
});

describe("usablePoints", () => {
  it("counts help half and a block by the points it still needs", () => {
    const needsTwo = card({ squares_left: { development: 2 } });
    expect(usablePoints(needsTwo, "development")).toBe(2);
    expect(usablePoints(needsTwo, "analysis")).toBe(4);
    expect(usablePoints(card({ is_blocked: true, unblock_points_left: 1 }), "development")).toBe(1);
  });
});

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
  points_spent: 21,
  roi: 1.9,
};

describe("CloseDayBar", () => {
  it("says that unused points do not stop the day", () => {
    const ready = boardWith({ is_captain: true, close_day: { allowed: true, reasons: [] } });
    render(<CloseDayBar board={ready} busy={false} locked={null} onCloseDay={vi.fn()} />);

    expect(screen.getByRole("button", { name: "Close day 3" })).toBeEnabled();
    expect(screen.getByText(/10 unused points will be lost/)).toBeInTheDocument();
  });

  it("tells the other players who closes the day and what is missing", () => {
    const waiting = boardWith({
      captain_name: "Anna",
      close_day: { allowed: false, reasons: ["Roll the Testing die."] },
    });
    render(<CloseDayBar board={waiting} busy={false} locked={null} onCloseDay={vi.fn()} />);

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("Your captain Anna closes the day.")).toBeInTheDocument();
    expect(screen.getByText("Roll the Testing die.")).toBeInTheDocument();
  });
});

describe("PlayPage of the captain", () => {
  const anna: Participant = {
    id: "p1",
    session_id: "s1",
    team_id: "t1",
    display_name: "Anna",
    role: "player",
  };

  beforeEach(() => {
    vi.mocked(api.getSession)
      .mockReset()
      .mockResolvedValue({
        id: "s1",
        kind: "kanban",
        status: "running",
        timer_seconds_left: null,
      } as GameSession);
    vi.mocked(api.teamVersion).mockReset().mockResolvedValue({ version: "1.1" });
    vi.mocked(api.board)
      .mockReset()
      .mockResolvedValue(
        boardWith({
          captain_id: "p1",
          captain_name: "Anna",
          is_captain: true,
          close_day: { allowed: true, reasons: [] },
          cards: [card({ stage: "analysis", entered_today: true })],
        }),
      );
    vi.mocked(api.listTeams).mockReset().mockResolvedValue([team()]);
    vi.mocked(api.closeTeamDay)
      .mockReset()
      .mockResolvedValue(boardWith({ day: 4 }));
    vi.mocked(api.captainVote).mockReset().mockResolvedValue(team());
    vi.mocked(api.listEvents).mockReset().mockResolvedValue([]);
    vi.mocked(api.teamFeedback).mockReset().mockResolvedValue([]);
    vi.mocked(api.mySurvey).mockReset().mockResolvedValue({
      pre: null,
      post: null,
      open_phase: null,
    });
    setAuth({ token: "t", role: "participant", participant: anna, rejoinToken: null });
  });

  afterEach(() => {
    setAuth(null);
  });

  afterEach(() => {
    window.localStorage.clear();
  });

  it("closes the team's day in the Team section, which the badge points to", async () => {
    renderPlay();

    const nav = await screen.findByRole("navigation", { name: "Session sections" });
    expect(within(nav).getByRole("link", { name: "Board" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const teamLink = await within(nav).findByRole("link", {
      name: "Team, your team's day can be closed",
    });
    fireEvent.click(teamLink);

    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Your team's day" })).toHaveFocus(),
    );
    expect(teamLink).toHaveAttribute("aria-current", "page");
    const close = screen.getByRole("button", { name: "Close day 3" });
    await waitFor(() => expect(close).toBeEnabled());
    fireEvent.click(close);

    await waitFor(() => expect(api.closeTeamDay).toHaveBeenCalledWith("t1", 3));
  });

  it("closes the day on the board itself", async () => {
    renderPlay();

    fireEvent.click(await screen.findByRole("button", { name: "Close day 3" }));

    await waitFor(() => expect(api.closeTeamDay).toHaveBeenCalledWith("t1", 3));
    await waitFor(() => expect(screen.getByRole("heading", { name: /^End of day/ })).toHaveFocus());
  });

  it("shows the team's numbers and locks the board during the retrospective", async () => {
    vi.mocked(api.board).mockResolvedValue(
      boardWith({ is_captain: true, retro: RETRO, close_day: { allowed: true, reasons: [] } }),
    );
    renderPlay();

    expect(
      await screen.findByRole("heading", { name: "Retrospective 1: days 1–4" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Stuck in Development or Testing").nextSibling).toHaveTextContent("3");
    expect(screen.getByRole("timer")).toHaveTextContent(/^Retrospective 1[45]:/);
    expect(screen.getByRole("button", { name: "Close day 3" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Roll the Testing die" })).toBeDisabled();
  });

  it("loads only the board again when the team's part of the version changes", async () => {
    vi.mocked(api.board).mockResolvedValue(boardWith({ version: "1.1", feedback_count: 0 }));
    renderPlay();
    await screen.findByText("Day 3 of 8");
    const others = [api.getSession, api.listEvents, api.teamFeedback, api.mySurvey, api.listTeams];
    // Everything is loaded once more when the first version is known.
    await waitFor(() => {
      for (const call of others) {
        expect(vi.mocked(call).mock.calls.length).toBeGreaterThan(1);
      }
    });
    const before = others.map((call) => vi.mocked(call).mock.calls.length);
    const boards = vi.mocked(api.board).mock.calls.length;

    vi.mocked(api.board).mockResolvedValue(
      boardWith({ version: "1.2", feedback_count: 0, day: 4 }),
    );
    vi.mocked(api.teamVersion).mockResolvedValue({ version: "1.2" });

    expect(await screen.findByText("Day 4 of 8", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(vi.mocked(api.board).mock.calls.length).toBe(boards + 1);
    expect(others.map((call) => vi.mocked(call).mock.calls.length)).toEqual(before);
  });

  it("leaves the board alone when only the session changes", async () => {
    vi.mocked(api.board).mockResolvedValue(boardWith({ version: "1.1" }));
    vi.mocked(api.getSession).mockResolvedValue({
      id: "s1",
      kind: "kanban",
      status: "running",
      timer_seconds_left: null,
      paused: false,
      wip_limits_enabled: false,
      total_days: 8,
    } as GameSession);
    renderPlay();
    await screen.findByText("Day 3 of 8");
    await waitFor(() => expect(api.listEvents).toHaveBeenCalled());
    const boards = vi.mocked(api.board).mock.calls.length;
    const events = vi.mocked(api.listEvents).mock.calls.length;

    vi.mocked(api.teamVersion).mockResolvedValue({ version: "2.1" });

    await waitFor(
      () => expect(vi.mocked(api.listEvents).mock.calls.length).toBeGreaterThan(events),
      { timeout: 4000 },
    );
    expect(vi.mocked(api.board).mock.calls.length).toBe(boards);
  });

  it("votes with the player's choice and marks a card that entered today", async () => {
    renderPlay("/play?view=team");

    fireEvent.click(await screen.findByRole("radio", { name: "Ben: 1 vote" }));
    fireEvent.click(screen.getByRole("button", { name: "Vote" }));
    await waitFor(() => expect(api.captainVote).toHaveBeenCalledWith("t1", "p2"));

    fireEvent.click(screen.getByRole("link", { name: "Board" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Dice" })).toHaveFocus());
    expect(screen.getByText("Entered today")).toBeVisible();
    const work = screen.getByRole("button", { name: "Work on it" });
    expect(work).toBeDisabled();
    expect(work).toHaveAccessibleDescription(
      "ID-104 entered Analysis today: it can take Analysis points and move from day 4",
    );
    expect(screen.getByRole("button", { name: "Move to Development" })).toBeDisabled();
  });

  it("marks new feedback until the player opens the Feedback section", async () => {
    vi.mocked(api.teamFeedback).mockResolvedValue([feedbackItem()]);
    renderPlay();

    const link = await screen.findByRole("link", { name: "Feedback, 1 new feedback" });
    fireEvent.click(link);

    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Feedback from your facilitator" })).toHaveFocus(),
    );
    await waitFor(() => expect(link).toHaveAccessibleName("Feedback"));
    expect(window.localStorage.getItem("agilesim.feedbackSeen.t1")).toBe("1");
  });

  it("keeps the game timer and the day in the status bar of every section", async () => {
    vi.mocked(api.board).mockResolvedValue(
      boardWith({ timer_seconds_left: 3725, captain_id: "p1", captain_name: "Anna" }),
    );
    vi.mocked(api.getSession).mockResolvedValue({
      id: "s1",
      kind: "kanban",
      status: "running",
      timer_seconds_left: 3725,
    } as GameSession);
    renderPlay("/play?view=help");

    expect(await screen.findByRole("heading", { name: "How to play" })).toBeInTheDocument();
    expect(screen.getByRole("timer")).toHaveTextContent(/^Game time 1:02:0[45]$/);
    expect(screen.getByText("Day 3 of 8")).toBeInTheDocument();
    expect(await screen.findByText("Playing as Anna in Rockets")).toBeInTheDocument();
  });
});
