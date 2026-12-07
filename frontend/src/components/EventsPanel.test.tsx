import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import type { EventEffectProposal, GameEvent } from "../types/api";
import { EventsPanel, effectProblem, eventBody, type EventForm } from "./EventsPanel";

vi.mock("../services/api", () => ({
  api: {
    listEvents: vi.fn(),
    assistantStatus: vi.fn(),
    createEvent: vi.fn(),
    applyEvent: vi.fn(),
    dismissEvent: vi.fn(),
    eventEffect: vi.fn(),
  },
}));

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
  return render(<EventsPanel sessionId="s1" running currentDay={3} aiFreeText={aiFreeText} />);
}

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
    expect(screen.getAllByRole("button", { name: "Apply" })).toHaveLength(2);
  });

  it("shows only the fields of the chosen effect", async () => {
    renderPanel();
    await screen.findByText("Events appear here on their day.");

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
    render(<EventsPanel sessionId="s1" running currentDay={3} onChange={onChange} />);
    await screen.findByText("Events appear here on their day.");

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

  it("checks the parameters before sending them", async () => {
    renderPanel();
    await screen.findByText("Events appear here on their day.");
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
    await screen.findByText("Events appear here on their day.");
    typeEvent("Outage", "The server is down.");
    chooseEffect("block_top_card");
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The game is not running");
    expect(screen.getByLabelText("Event title")).toHaveValue("Outage");
  });

  it("lets the AI set the effect from the typed text and adds it after the review", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue({
      enabled: true,
      chat_model: "claude-sonnet-5-5",
      fast_model: "claude-haiku-5-5",
      tools: [],
    });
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

  it("shows the AI's refusal in the server's words", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue({
      enabled: true,
      chat_model: "claude-sonnet-5-5",
      fast_model: "claude-haiku-5-5",
      tools: [],
    });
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
    vi.mocked(api.assistantStatus).mockResolvedValue({
      enabled: true,
      chat_model: "claude-sonnet-5-5",
      fast_model: "claude-haiku-5-5",
      tools: [],
    });
    renderPanel({ aiFreeText: false });
    const button = await screen.findByRole("button", { name: "Let the AI set the effect" });
    typeEvent("Outage", "The server is down.");

    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(
      /switch on “Send my typed text to the AI” in the AI assistant panel/,
    );
    expect(api.eventEffect).not.toHaveBeenCalled();
  });

  it("offers no AI button when the assistant is off on the server", async () => {
    renderPanel({ aiFreeText: true });
    await screen.findByText("Events appear here on their day.");
    await waitFor(() => expect(api.assistantStatus).toHaveBeenCalled());

    expect(screen.queryByRole("button", { name: "Let the AI set the effect" })).toBeNull();
    expect(screen.getByRole("button", { name: "Add event" })).toBeEnabled();
  });
});
