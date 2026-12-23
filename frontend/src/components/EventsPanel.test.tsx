import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import type {
  AiDraft,
  EventEffectProposal,
  EventProposal,
  GameEvent,
  LibraryEvent,
  TeamState,
} from "../types/api";
import {
  EventsPanel,
  effectProblem,
  isPlanned,
  eventBody,
  eventDaysText,
  proposalBody,
  type EventForm,
} from "./EventsPanel";

vi.mock("../services/api", () => ({
  api: {
    listEvents: vi.fn(),
    eventLibrary: vi.fn(),
    assistantStatus: vi.fn(),
    createEvent: vi.fn(),
    planEvent: vi.fn(),
    applyEvent: vi.fn(),
    dismissEvent: vi.fn(),
    eventEffect: vi.fn(),
    proposeEvent: vi.fn(),
    updateSettings: vi.fn(),
    reviewDraft: vi.fn(),
  },
}));

function teamState(id: string, name: string, overrides: Partial<TeamState> = {}): TeamState {
  return {
    id,
    session_id: "s1",
    name,
    current_day: 3,
    finished: false,
    captain_id: null,
    captain_name: null,
    captain_by_facilitator: false,
    votes: [],
    ...overrides,
  };
}

const TEAMS = [
  teamState("t1", "Rockets"),
  teamState("t2", "Comets", { current_day: 5 }),
  teamState("t3", "Owls", { finished: true }),
];

const LIBRARY: LibraryEvent[] = [
  {
    code: "marketing_push",
    title: "Marketing push",
    description: "Pull the three most valuable backlog cards into Analysis.",
    effect: "pull_cards",
    stage: null,
    amount: 3,
    points: null,
    effect_text: "Pulls the 3 most valuable backlog cards into Analysis",
  },
  {
    code: "integration_error",
    title: "Integration error",
    description: "A broken build blocks the best card in Development.",
    effect: "block_top_card",
    stage: "development",
    amount: 1,
    points: 3,
    effect_text: "Blocks the top Development card until 3 points are spent",
  },
];

const ENABLED = {
  enabled: true,
  chat_model: "claude-sonnet-5-5",
  fast_model: "claude-haiku-5-5",
  tools: [],
};

function proposal(overrides: Partial<EventProposal> = {}): EventProposal {
  return {
    kind: "library",
    library_code: "integration_error",
    title: "Integration error",
    description: "The best card in Development is blocked.",
    effect: "block_top_card",
    stage: null,
    amount: null,
    points: null,
    effect_text: "Blocks the 1 most valuable card in Development of each team",
    team_ids: ["t1", "t2"],
    affected: [
      { team_id: "t1", team_name: "Rockets", cards: [104] },
      { team_id: "t2", team_name: "Comets", cards: [] },
    ],
    reason: "Development is the busiest column.",
    draft_id: "d7",
    model: "claude-haiku-5-5",
    ...overrides,
  };
}

function reviewed(status: "approved" | "rejected"): AiDraft {
  return {
    id: "d7",
    kind: "event",
    team_id: null,
    content: "{}",
    model: "claude-haiku-5-5",
    status,
    created_at: "2026-12-12T10:00:00Z",
    reviewed_at: "2026-12-12T10:01:00Z",
  };
}

function event(overrides: Partial<GameEvent> = {}): GameEvent {
  return {
    id: "e3",
    day: 3,
    title: "Integration error",
    description: "The best card in Development is blocked.",
    source: "template",
    status: "proposed",
    effect: "block_top_card",
    effect_stage: "development",
    effect_amount: 1,
    effect_points: 3,
    effect_text:
      "Blocks the 1 most valuable card in Development of every team until 3 Development points are spent on it",
    applied_at: null,
    team_ids: [],
    team_days: {},
    ...overrides,
  };
}

const PROPOSAL: EventEffectProposal = {
  title: "Sick testers",
  description: "Half of the testers are ill today.",
  effect: "roll_modifier",
  stage: "testing",
  amount: null,
  points: -1,
  effect_text: "Testing rolls give 1 point fewer today",
  reason: "Ill testers make every Testing roll weaker.",
  model: "claude-haiku-5-5",
};

function form(overrides: Partial<EventForm> = {}): EventForm {
  return {
    title: "Outage",
    description: "The server is down.",
    effect: "none",
    stage: "",
    amount: "",
    points: "",
    ...overrides,
  };
}

function renderPanel({ aiFreeText = false }: { aiFreeText?: boolean } = {}) {
  return render(<EventsPanel sessionId="s1" teams={TEAMS} running aiFreeText={aiFreeText} />);
}

const EMPTY_LOG = "No event yet. The events that happened appear here.";

function typeEvent(title: string, description: string) {
  fireEvent.change(screen.getByLabelText("Event title"), { target: { value: title } });
  fireEvent.change(screen.getByLabelText("What happens"), { target: { value: description } });
}

function chooseEffect(value: string) {
  fireEvent.change(screen.getByLabelText("Effect"), { target: { value } });
}

describe("effectProblem", () => {
  it("uses the server's words for every refused parameter", () => {
    expect(effectProblem(form())).toBeUndefined();
    expect(effectProblem(form({ effect: "block_top_card" }))).toBeUndefined();
    expect(effectProblem(form({ effect: "block_top_card", amount: "4" }))).toBe(
      "Block 1 to 3 cards",
    );
    expect(effectProblem(form({ effect: "block_top_card", points: "7" }))).toBe(
      "Unblocking needs 1 to 6 points",
    );
    expect(effectProblem(form({ effect: "skip_roll" }))).toBe(
      "Choose the stage whose die is not rolled",
    );
    expect(effectProblem(form({ effect: "roll_modifier", points: "1" }))).toBe(
      "Choose the stage whose rolls change",
    );
    for (const points of ["0", "4", "-4", "1.5", ""]) {
      expect(effectProblem(form({ effect: "roll_modifier", stage: "testing", points }))).toBe(
        "A roll changes by -3 to +3 points, not 0",
      );
    }
    expect(effectProblem(form({ effect: "roll_modifier", stage: "testing", points: "-3" }))).toBe(
      undefined,
    );
    expect(effectProblem(form({ effect: "pull_cards" }))).toBe("Pull 1 to 5 cards");
    expect(effectProblem(form({ effect: "pull_cards", amount: "6" }))).toBe("Pull 1 to 5 cards");
    expect(effectProblem(form({ effect: "pull_cards", amount: "5" }))).toBeUndefined();
  });

  it("sends the chosen teams only when the facilitator chose some", () => {
    expect(eventBody(form(), false, null)).not.toHaveProperty("team_ids");
    expect(eventBody(form(), false, ["t2"])).toMatchObject({ team_ids: ["t2"] });
  });

  it("names the team day an event hit for each team", () => {
    expect(eventDaysText(event({ team_days: { t1: 3, t2: 5 } }), TEAMS)).toBe(
      "Rockets day 3, Comets day 5",
    );
    expect(eventDaysText(event(), TEAMS)).toBe("Day 3");
  });

  it("triggers a library proposal by its code and an own proposal with its effect", () => {
    expect(proposalBody(proposal(), "x", "y")).toEqual({
      library_code: "integration_error",
      team_ids: ["t1", "t2"],
    });
    const own = proposal({
      kind: "own",
      library_code: null,
      effect: "roll_modifier",
      stage: "testing",
      points: -1,
    });
    expect(proposalBody(own, " Sick testers ", "Fewer points. ")).toEqual({
      title: "Sick testers",
      description: "Fewer points.",
      effect: "roll_modifier",
      stage: "testing",
      amount: null,
      points: -1,
      from_ai: true,
      team_ids: ["t1", "t2"],
    });
  });

  it("sends only the parameters the effect uses", () => {
    const body = eventBody(
      form({ effect: "pull_cards", stage: "testing", amount: "2", points: "3" }),
      false,
    );
    expect(body).toEqual({
      title: "Outage",
      description: "The server is down.",
      effect: "pull_cards",
      stage: null,
      amount: 2,
      points: null,
      from_ai: false,
    });
  });
});

describe("EventsPanel", () => {
  beforeEach(() => {
    vi.mocked(api.listEvents).mockReset().mockResolvedValue([]);
    vi.mocked(api.eventLibrary).mockReset().mockResolvedValue(LIBRARY);
    vi.mocked(api.proposeEvent).mockReset().mockResolvedValue(proposal());
    vi.mocked(api.reviewDraft).mockReset().mockResolvedValue(reviewed("approved"));
    vi.mocked(api.assistantStatus).mockReset().mockResolvedValue({
      enabled: false,
      chat_model: null,
      fast_model: null,
      tools: [],
    });
    vi.mocked(api.createEvent)
      .mockReset()
      .mockResolvedValue(event({ source: "manual" }));
    vi.mocked(api.applyEvent).mockReset();
    vi.mocked(api.dismissEvent).mockReset();
    vi.mocked(api.eventEffect).mockReset().mockResolvedValue(PROPOSAL);
  });

  it("says under every event what it does, as the server explains it", async () => {
    vi.mocked(api.listEvents).mockResolvedValue([
      event(),
      event({
        id: "e9",
        title: "Sick testers",
        description: "Half of the testers are ill.",
        source: "ai",
        status: "applied",
        effect: "roll_modifier",
        effect_stage: "testing",
        effect_amount: null,
        effect_points: -1,
        effect_text: "Testing rolls give 1 point fewer today",
      }),
      event({
        id: "e10",
        title: "Coffee machine",
        source: "manual",
        effect: "none",
        effect_text: "No effect on the boards",
      }),
    ]);
    renderPanel();

    expect(
      await screen.findByText(/^Blocks the 1 most valuable card in Development/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Testing rolls give 1 point fewer today · effect set with the AI"),
    ).toBeInTheDocument();
    expect(screen.getByText("No effect on the boards")).toBeInTheDocument();
    // Only drafts still wait; the applied event has no buttons.
    expect(screen.getAllByRole("button", { name: /^Apply / })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Apply Sick testers" })).not.toBeInTheDocument();
  });

  it("lists the scenario events and triggers one for every team still playing", async () => {
    const onChange = vi.fn();
    vi.mocked(api.createEvent).mockResolvedValue(event({ status: "applied" }));
    render(<EventsPanel sessionId="s1" teams={TEAMS} running onChange={onChange} />);

    expect(await screen.findByText("Marketing push")).toBeInTheDocument();
    expect(
      screen.getByText("Blocks the top Development card until 3 points are spent"),
    ).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "All teams" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Trigger Marketing push" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", { library_code: "marketing_push" }),
    );
    expect(
      await screen.findByText("Marketing push applied to every team still playing"),
    ).toBeInTheDocument();
    expect(onChange).toHaveBeenCalled();
  });

  it("triggers a scenario event for the chosen teams only, never a finished one", async () => {
    vi.mocked(api.createEvent).mockResolvedValue(event({ status: "applied" }));
    renderPanel();
    await screen.findByText("Marketing push");

    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));
    expect(screen.getByRole("checkbox", { name: "Owls (finished)" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Owls (finished)" })).not.toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: "Rockets" }));
    fireEvent.click(screen.getByRole("button", { name: "Trigger Integration error" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", {
        library_code: "integration_error",
        team_ids: ["t2"],
      }),
    );
  });

  it("asks for a team before an event can hit nobody", async () => {
    renderPanel();
    await screen.findByText("Marketing push");

    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Rockets" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Comets" }));
    fireEvent.click(screen.getByRole("button", { name: "Trigger Marketing push" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Choose at least one team");
    expect(api.createEvent).not.toHaveBeenCalled();
  });

  it("shows the library without Trigger buttons before the game runs", async () => {
    render(<EventsPanel sessionId="s1" teams={TEAMS} running={false} />);

    expect(await screen.findByText("Marketing push")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Trigger/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "All teams" })).not.toBeInTheDocument();
  });

  it("shows only the fields of the chosen effect", async () => {
    renderPanel();
    await screen.findByText(EMPTY_LOG);

    expect(screen.getByLabelText("Effect")).toHaveValue("none");
    expect(screen.queryByLabelText("Stage")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Number of cards")).not.toBeInTheDocument();

    chooseEffect("block_top_card");
    expect(screen.getByLabelText("Stage")).toHaveValue("development");
    expect(screen.getByLabelText("Number of cards")).toHaveValue(1);
    expect(screen.getByLabelText("Points to unblock")).toHaveValue(3);
    expect(screen.getByText("1 to 3 cards")).toBeInTheDocument();

    chooseEffect("skip_roll");
    expect(screen.getByLabelText("Stage")).toBeInTheDocument();
    expect(screen.queryByLabelText("Number of cards")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Points to unblock")).not.toBeInTheDocument();

    chooseEffect("roll_modifier");
    expect(screen.getByLabelText("Points per roll")).toHaveValue(-1);
    expect(screen.queryByLabelText("Number of cards")).not.toBeInTheDocument();

    chooseEffect("pull_cards");
    expect(screen.queryByLabelText("Stage")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Number of cards")).toHaveValue(1);
    expect(screen.getByText("1 to 5 cards")).toBeInTheDocument();
  });

  it("adds an own event with its effect", async () => {
    const onChange = vi.fn();
    render(<EventsPanel sessionId="s1" teams={TEAMS} running onChange={onChange} />);
    await screen.findByText(EMPTY_LOG);

    typeEvent("No testers", "The testers are at a conference.");
    chooseEffect("skip_roll");
    fireEvent.change(screen.getByLabelText("Stage"), { target: { value: "testing" } });
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", {
        title: "No testers",
        description: "The testers are at a conference.",
        effect: "skip_roll",
        stage: "testing",
        amount: null,
        points: null,
        from_ai: false,
      }),
    );
    await waitFor(() => expect(screen.getByLabelText("Event title")).toHaveValue(""));
    expect(screen.getByLabelText("Effect")).toHaveValue("none");
    expect(onChange).toHaveBeenCalled();
  });

  it("sends an own event to the chosen teams", async () => {
    renderPanel();
    await screen.findByText(EMPTY_LOG);

    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Comets" }));
    typeEvent("Coffee", "The coffee machine is broken.");
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith(
        "s1",
        expect.objectContaining({ title: "Coffee", team_ids: ["t1"] }),
      ),
    );
  });

  it("checks the parameters before sending them", async () => {
    renderPanel();
    await screen.findByText(EMPTY_LOG);
    typeEvent("Fast testers", "A new tool.");

    chooseEffect("roll_modifier");
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose the stage whose rolls change");

    fireEvent.change(screen.getByLabelText("Stage"), { target: { value: "testing" } });
    fireEvent.change(screen.getByLabelText("Points per roll"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    expect(screen.getByRole("alert")).toHaveTextContent("A roll changes by -3 to +3 points, not 0");

    chooseEffect("pull_cards");
    fireEvent.change(screen.getByLabelText("Number of cards"), { target: { value: "9" } });
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Pull 1 to 5 cards");
    expect(api.createEvent).not.toHaveBeenCalled();
  });

  it("shows the server's message when it refuses the event", async () => {
    vi.mocked(api.createEvent).mockRejectedValue(
      new ApiError(409, "conflict", "The game is not running"),
    );
    renderPanel();
    await screen.findByText(EMPTY_LOG);
    typeEvent("Outage", "The server is down.");
    chooseEffect("block_top_card");
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The game is not running");
    expect(screen.getByLabelText("Event title")).toHaveValue("Outage");
  });

  it("lets the AI set the effect from the typed text and adds it after the review", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    renderPanel({ aiFreeText: true });
    const button = await screen.findByRole("button", { name: "Let the AI set the effect" });
    expect(button).toBeDisabled();

    typeEvent("Testers ill", "Testers are sick: -1");
    expect(button).toBeEnabled();
    fireEvent.click(button);

    expect(await screen.findByText(/Testing rolls give 1 point fewer today/)).toBeVisible();
    expect(api.eventEffect).toHaveBeenCalledWith("s1", "Testers ill\nTesters are sick: -1");
    expect(screen.getByText("The AI proposes:")).toBeVisible();
    expect(screen.getByText("Why: Ill testers make every Testing roll weaker.")).toBeVisible();
    expect(screen.getByLabelText("Event title")).toHaveValue("Sick testers");
    expect(screen.getByLabelText("What happens")).toHaveValue("Half of the testers are ill today.");
    expect(screen.getByLabelText("Effect")).toHaveValue("roll_modifier");
    expect(screen.getByLabelText("Stage")).toHaveValue("testing");
    expect(screen.getByLabelText("Points per roll")).toHaveValue(-1);

    // The facilitator still decides: she makes the change stronger before adding the event.
    fireEvent.change(screen.getByLabelText("Points per roll"), { target: { value: "-2" } });
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", {
        title: "Sick testers",
        description: "Half of the testers are ill today.",
        effect: "roll_modifier",
        stage: "testing",
        amount: null,
        points: -2,
        from_ai: true,
      }),
    );
  });

  it("lets the AI propose a scenario event for the chosen teams and triggers it (US-24)", async () => {
    const onChange = vi.fn();
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    vi.mocked(api.createEvent).mockResolvedValue(event({ status: "applied" }));
    render(<EventsPanel sessionId="s1" teams={TEAMS} running aiFreeText onChange={onChange} />);

    fireEvent.change(await screen.findByLabelText("Your wish (optional)"), {
      target: { value: "about focus" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Propose an event" }));

    expect(await screen.findByText("Rockets: ID-104")).toBeInTheDocument();
    expect(screen.getByText("Comets: no card")).toBeInTheDocument();
    expect(screen.getByText("Why: Development is the busiest column.")).toBeInTheDocument();
    expect(api.proposeEvent).toHaveBeenCalledWith("s1", "about focus", undefined);
    // A scenario event keeps its own text: nothing to edit.
    expect(screen.queryByLabelText("Proposed title")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Trigger the proposed event" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", {
        library_code: "integration_error",
        team_ids: ["t1", "t2"],
      }),
    );
    expect(api.reviewDraft).toHaveBeenCalledWith("s1", "d7", { approve: true });
    expect(await screen.findByText("Done: the event is in the list below.")).toBeVisible();
    expect(onChange).toHaveBeenCalled();
  });

  it("triggers an own event the AI proposed with the edited wording", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    vi.mocked(api.proposeEvent).mockResolvedValue(
      proposal({
        kind: "own",
        library_code: null,
        title: "Sick testers",
        description: "Half of the testers are ill.",
        effect: "roll_modifier",
        stage: "testing",
        points: -1,
        team_ids: ["t2"],
      }),
    );
    vi.mocked(api.createEvent).mockResolvedValue(event({ status: "applied" }));
    renderPanel({ aiFreeText: false });

    // Without the opt-in the wish cannot be typed and is not sent.
    expect(await screen.findByLabelText("Your wish (optional)")).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Rockets" }));
    fireEvent.click(screen.getByRole("button", { name: "Propose an event" }));
    await waitFor(() => expect(api.proposeEvent).toHaveBeenCalledWith("s1", "", ["t2"]));

    const title = await screen.findByLabelText("Proposed title");
    fireEvent.change(title, { target: { value: "Ill testers" } });
    fireEvent.click(screen.getByRole("button", { name: "Trigger the proposed event" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", {
        title: "Ill testers",
        description: "Half of the testers are ill.",
        effect: "roll_modifier",
        stage: "testing",
        amount: null,
        points: -1,
        from_ai: true,
        team_ids: ["t2"],
      }),
    );
    expect(api.reviewDraft).toHaveBeenCalledWith("s1", "d7", {
      approve: true,
      title: "Ill testers",
      description: "Half of the testers are ill.",
    });
  });

  it("drops the AI's proposal without changing the game", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    vi.mocked(api.reviewDraft).mockResolvedValue(reviewed("rejected"));
    renderPanel({ aiFreeText: true });

    fireEvent.click(await screen.findByRole("button", { name: "Propose an event" }));
    fireEvent.click(await screen.findByRole("button", { name: "Drop it" }));

    expect(await screen.findByText("Dropped: nothing changed.")).toBeVisible();
    expect(api.reviewDraft).toHaveBeenCalledWith("s1", "d7", { approve: false });
    expect(api.createEvent).not.toHaveBeenCalled();
  });

  it("shows the AI's refusal in the server's words", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    vi.mocked(api.eventEffect).mockRejectedValue(
      new ApiError(
        422,
        "rule_violation",
        "The AI could not turn the text into an allowed effect; choose it in the form",
      ),
    );
    renderPanel({ aiFreeText: true });
    const button = await screen.findByRole("button", { name: "Let the AI set the effect" });
    typeEvent("Teams swap", "Two teams swap their boards.");
    fireEvent.click(button);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The AI could not turn the text into an allowed effect; choose it in the form",
    );
    expect(screen.getByLabelText("Event title")).toHaveValue("Teams swap");
  });

  it("asks for the AI opt-in before the event text can go to the AI", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    renderPanel({ aiFreeText: false });
    const button = await screen.findByRole("button", { name: "Let the AI set the effect" });
    typeEvent("Outage", "The server is down.");

    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(/switch on “Send my typed text to the AI” below/);
    expect(api.eventEffect).not.toHaveBeenCalled();
  });

  it("offers no AI button when the assistant is off on the server", async () => {
    renderPanel({ aiFreeText: true });
    await screen.findByText(EMPTY_LOG);
    await waitFor(() => expect(api.assistantStatus).toHaveBeenCalled());

    expect(screen.queryByRole("button", { name: "Let the AI set the effect" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Propose an event" })).toBeNull();
    expect(screen.getByRole("button", { name: "Add event" })).toBeEnabled();
  });

  // ------------------------------------------------------------------ planned events (0022)

  const PLANNED: GameEvent = {
    id: "p1",
    day: 6,
    title: "Investor visit",
    description: "They want a demo.",
    source: "manual",
    status: "confirmed",
    effect: "pull_cards",
    effect_stage: null,
    effect_amount: 1,
    effect_points: null,
    effect_text: "The most valuable backlog card enters Analysis",
    applied_at: null,
    team_ids: [],
    team_days: {},
    planned: true,
    planned_day: 6,
    waiting_team_ids: ["t1", "t2"],
    skipped_teams: {},
  };

  it("gives every ready-made event its own day (24 December)", async () => {
    vi.mocked(api.createEvent).mockResolvedValue(PLANNED);
    render(<EventsPanel sessionId="s1" teams={TEAMS} running totalDays={8} />);
    await screen.findByText("Marketing push");

    const day = screen.getByRole("combobox", { name: "When Marketing push happens" });
    // Rockets is on day 3 and Comets on day 5: the first day that can come is day 4.
    expect(Array.from(day.querySelectorAll("option"), (option) => option.textContent)).toEqual([
      "Now",
      "Day 4",
      "Day 5",
      "Day 6",
      "Day 7",
      "Day 8",
      "Decide later",
    ]);
    fireEvent.change(day, { target: { value: "6" } });
    // The choice of one event leaves the others and the own event alone.
    expect(screen.getByRole("combobox", { name: "When Integration error happens" })).toHaveValue(
      "now",
    );
    expect(screen.getByRole("button", { name: "Trigger Integration error" })).toBeEnabled();
    expect(screen.getByRole("combobox", { name: "When it happens" })).toHaveValue("now");
    fireEvent.click(screen.getByRole("button", { name: "Plan Marketing push" }));

    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", {
        library_code: "marketing_push",
        planned: true,
        planned_day: 6,
      }),
    );
    expect(
      await screen.findByText("Marketing push planned for day 6 of every team"),
    ).toBeInTheDocument();
  });

  it("changes the day of a planned event, applies it now or removes it", async () => {
    vi.mocked(api.listEvents).mockResolvedValue([PLANNED]);
    vi.mocked(api.planEvent).mockResolvedValue({ ...PLANNED, planned_day: 7 });
    vi.mocked(api.applyEvent).mockResolvedValue({ ...PLANNED, status: "applied" });
    vi.mocked(api.dismissEvent).mockResolvedValue({ ...PLANNED, status: "dismissed" });
    render(<EventsPanel sessionId="s1" teams={TEAMS} running totalDays={8} />);

    const day = await screen.findByRole("combobox", { name: "Day of Investor visit" });
    expect(day).toHaveValue("6");
    expect(screen.getByText("Waits for Rockets, Comets")).toBeInTheDocument();
    fireEvent.change(day, { target: { value: "7" } });
    await waitFor(() => expect(api.planEvent).toHaveBeenCalledWith("s1", "p1", 7));
    fireEvent.change(day, { target: { value: "" } });
    await waitFor(() => expect(api.planEvent).toHaveBeenLastCalledWith("s1", "p1", null));

    fireEvent.click(screen.getByRole("button", { name: "Apply Investor visit now" }));
    await waitFor(() => expect(api.applyEvent).toHaveBeenCalledWith("s1", "p1"));
    fireEvent.click(screen.getByRole("button", { name: "Remove Investor visit" }));
    await waitFor(() => expect(api.dismissEvent).toHaveBeenCalledWith("s1", "p1"));
  });

  it("plans in the lobby, where nothing can be applied yet", async () => {
    vi.mocked(api.listEvents).mockResolvedValue([PLANNED]);
    render(
      <EventsPanel
        sessionId="s1"
        teams={TEAMS.map((team) => ({ ...team, current_day: 0, finished: false }))}
        running={false}
        lobby
        totalDays={3}
      />,
    );

    expect(await screen.findByRole("button", { name: "Plan Marketing push" })).toBeEnabled();
    const day = screen.getByRole("combobox", { name: "When it happens" });
    expect(day).toHaveValue("1");
    expect(within(day).queryByRole("option", { name: "Now" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /now$/ })).not.toBeInTheDocument();
  });

  it("lets the AI propose an event in the lobby and plans it for every team (24 December)", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    vi.mocked(api.createEvent).mockResolvedValue(PLANNED);
    render(<EventsPanel sessionId="s1" teams={TEAMS} running={false} lobby totalDays={8} />);

    fireEvent.click(await screen.findByRole("button", { name: "Propose an event" }));
    fireEvent.change(
      await screen.findByRole("combobox", { name: "When the proposed event happens" }),
      { target: { value: "6" } },
    );
    fireEvent.click(await screen.findByRole("button", { name: "Plan the proposed event" }));

    // No team list: a team that joins the lobby later gets the event as well.
    await waitFor(() =>
      expect(api.createEvent).toHaveBeenCalledWith("s1", {
        library_code: "integration_error",
        planned: true,
        planned_day: 6,
      }),
    );
  });

  it("shows on a ready-made event where it already stands in the plan", async () => {
    vi.mocked(api.listEvents).mockResolvedValue([
      { ...PLANNED, title: "Marketing push", source: "template", planned_day: 4 },
    ]);
    render(<EventsPanel sessionId="s1" teams={TEAMS} running totalDays={8} />);

    expect(await screen.findByText("In the plan: day 4")).toBeInTheDocument();
  });

  it("offers the AI opt-in where the wish is typed", async () => {
    const onSessionChanged = vi.fn();
    vi.mocked(api.assistantStatus).mockResolvedValue(ENABLED);
    vi.mocked(api.updateSettings).mockResolvedValue({} as never);
    render(
      <EventsPanel sessionId="s1" teams={TEAMS} running onSessionChanged={onSessionChanged} />,
    );

    expect(await screen.findByLabelText("Your wish (optional)")).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Send my typed text to the AI" }));

    await waitFor(() => expect(onSessionChanged).toHaveBeenCalled());
    expect(api.updateSettings).toHaveBeenCalledWith("s1", { ai_free_text: true });
  });

  it("tells which team a planned event could not hit, and why", async () => {
    const skipped: GameEvent = {
      ...PLANNED,
      waiting_team_ids: [],
      skipped_teams: { t1: "Rockets already has the emergency card" },
    };
    vi.mocked(api.listEvents).mockResolvedValue([skipped]);
    render(<EventsPanel sessionId="s1" teams={TEAMS} running />);

    expect(isPlanned(skipped)).toBe(false);
    expect(
      await screen.findByText("Skipped: Rockets already has the emergency card"),
    ).toBeInTheDocument();
    expect(screen.getByText("did not happen")).toBeInTheDocument();
  });
});
