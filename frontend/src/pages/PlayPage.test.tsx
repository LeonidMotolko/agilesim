import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { setAuth } from "../services/authStorage";
import { ApiError } from "../services/http";
import { AuthProvider } from "../state/AuthContext";
import { scrumState } from "../testing/scrumFixtures";
import type { Board, Card, GameEvent, GameSession, Participant, SpendResult } from "../types/api";
import {
  FeedbackCard,
  PlayPage,
  RefactoringOffer,
  SpendPanel,
  SurveyCard,
  describeRoll,
  describeSpend,
  lockReason,
  noRollReason,
} from "./PlayPage";

vi.mock("../services/api", () => ({
  api: {
    me: vi.fn(),
    board: vi.fn(),
    teamVersion: vi.fn(),
    listEvents: vi.fn(),
    getSession: vi.fn(),
    teamFeedback: vi.fn(),
    mySurvey: vi.fn(),
    answerSurvey: vi.fn(),
    scrumState: vi.fn(),
  },
}));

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
    event_waiting: false,
    emergency_open: false,
    rules_today: [],
    no_roll_stages: [],
    ...overrides,
  };
}

describe("SpendPanel", () => {
  it("spends the points of the card's own stage, up to 7 after refactoring", () => {
    const onSpend = vi.fn();
    render(<SpendPanel board={boardWith()} selectedId="c1" busy={false} onSpend={onSpend} />);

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

  it("waits while the game is paused or the event of the day is open", () => {
    render(
      <SpendPanel
        board={boardWith({ event_waiting: true })}
        selectedId="c1"
        busy={false}
        locked="Wait for the facilitator to decide the event of the day"
        onSpend={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Spend" })).toBeDisabled();
    expect(
      screen.getByText("Wait for the facilitator to decide the event of the day."),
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

describe("lockReason", () => {
  it("names the pause first, then the waiting event", () => {
    expect(lockReason(boardWith())).toBeNull();
    expect(lockReason(boardWith({ event_waiting: true }))).toBe(
      "Wait for the facilitator to decide the event of the day",
    );
    expect(lockReason(boardWith({ paused: true, event_waiting: true }))).toBe("Game paused");
  });
});

describe("SpendPanel after the game", () => {
  const board: Board = {
    team_id: "t1",
    day: 8,
    wip_limits_enabled: true,
    cards: [card()],
    wip: [],
    dice: [{ stage: "development", day: 8, value: 5, points: 5, points_left: 3 }],
    timer_seconds_left: null,
    paused: false,
    refactoring_available: false,
    refactored_on_day: null,
    event_waiting: false,
    emergency_open: false,
    rules_today: [],
    no_roll_stages: [],
  };

  it("explains why points can no longer be spent and disables the button", () => {
    render(<SpendPanel board={board} selectedId="c1" busy={false} finished onSpend={vi.fn()} />);

    expect(screen.getByText(/the game is over/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Spend" })).toBeDisabled();
  });
});

describe("RefactoringOffer", () => {
  const day6: Board = {
    team_id: "t1",
    day: 6,
    wip_limits_enabled: true,
    cards: [],
    wip: [],
    dice: [],
    timer_seconds_left: null,
    paused: false,
    refactoring_available: true,
    refactored_on_day: null,
    event_waiting: false,
    emergency_open: false,
    rules_today: [],
    no_roll_stages: [],
  };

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

describe("FeedbackCard", () => {
  it("shows the approved feedback of the team (US-23)", () => {
    render(
      <FeedbackCard
        feedback={[
          {
            draft_id: "d1",
            content: {
              summary: "You finished 4 cards.",
              went_well: ["ID-104 went through quickly."],
              to_improve: [],
              experiments: ["Keep Analysis at 2 cards."],
            },
            approved_at: "2026-12-05T10:00:00Z",
          },
        ]}
      />,
    );

    expect(screen.getByRole("heading", { name: "Feedback from your facilitator" })).toBeVisible();
    expect(screen.getByText("You finished 4 cards.")).toBeInTheDocument();
    expect(screen.getByText("Keep Analysis at 2 cards.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "What to improve" })).not.toBeInTheDocument();
  });

  it("shows nothing before an approval", () => {
    const { container } = render(<FeedbackCard feedback={[]} />);

    expect(container).toBeEmptyDOMElement();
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
    render(
      <AuthProvider>
        <PlayPage />
      </AuthProvider>,
    );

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
      .mockResolvedValue({ id: "s1", kind: "kanban", status: "running" } as GameSession);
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
    render(
      <AuthProvider>
        <PlayPage />
      </AuthProvider>,
    );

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
    render(
      <AuthProvider>
        <PlayPage />
      </AuthProvider>,
    );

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
    render(
      <AuthProvider>
        <PlayPage />
      </AuthProvider>,
    );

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
    render(
      <AuthProvider>
        <PlayPage />
      </AuthProvider>,
    );

    expect(
      await screen.findByRole("heading", { name: "How confident are you in Kanban?" }),
    ).toBeInTheDocument();
  });

  it("asks nothing until the game is known", async () => {
    vi.mocked(api.getSession)
      .mockReset()
      .mockReturnValue(new Promise<GameSession>(() => undefined));
    render(
      <AuthProvider>
        <PlayPage />
      </AuthProvider>,
    );

    expect(
      await screen.findByText(/Your facilitator is putting the players into teams/),
    ).toBeInTheDocument();
    await waitFor(() => expect(api.getSession).toHaveBeenCalled());
    expect(screen.queryByRole("heading", { name: /How confident/ })).not.toBeInTheDocument();
  });
});
