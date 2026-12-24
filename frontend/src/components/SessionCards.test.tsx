import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import type { CardProposals, SessionCard, TeamState } from "../types/api";
import {
  AddCardForm,
  CardsEditor,
  EMPTY_CARD,
  cardBody,
  cardProblem,
  type CardForm,
} from "./SessionCards";

vi.mock("../services/api", () => ({
  api: {
    listCards: vi.fn(),
    addCard: vi.fn(),
    addCards: vi.fn(),
    updateCard: vi.fn(),
    deleteCard: vi.fn(),
    deleteAllCards: vi.fn(),
    proposeCards: vi.fn(),
  },
}));

function sessionCard(overrides: Partial<SessionCard> = {}): SessionCard {
  return {
    id: "k1",
    number: 101,
    title: "Landing page",
    value: 40,
    work: { analysis: 2, development: 3, testing: 1 },
    is_emergency: false,
    added_during_game: false,
    ...overrides,
  };
}

function form(overrides: Partial<CardForm> = {}): CardForm {
  return {
    title: "Pitch deck",
    value: "60",
    analysis: "1",
    development: "2",
    testing: "0",
    ...overrides,
  };
}

const TEAMS: TeamState[] = [
  {
    id: "t1",
    session_id: "s1",
    name: "Rockets",
    current_day: 3,
    finished: false,
    captain_id: null,
    captain_name: null,
    captain_by_facilitator: false,
    votes: [],
  },
  {
    id: "t2",
    session_id: "s1",
    name: "Comets",
    current_day: 4,
    finished: false,
    captain_id: null,
    captain_name: null,
    captain_by_facilitator: false,
    votes: [],
  },
];

const PROPOSALS: CardProposals = {
  cards: [
    { title: "Payment page", value: 90, work: { analysis: 2, development: 4, testing: 2 } },
    { title: "KYC check", value: 50, work: { analysis: 1, development: 2, testing: 1 } },
    { title: "Fraud alerts", value: 120, work: { analysis: 3, development: 5, testing: 3 } },
  ],
  source: "ai",
  fallback_reason: null,
  dropped: 1,
  model: "claude-haiku-5-5",
};

function fillCard(values: Partial<CardForm>) {
  const field = (label: string) => screen.getByLabelText(label);
  if (values.title !== undefined) {
    fireEvent.change(field("Card title"), { target: { value: values.title } });
  }
  if (values.value !== undefined) {
    fireEvent.change(field("Value ($)"), { target: { value: values.value } });
  }
  for (const [key, label] of [
    ["analysis", "Analysis work"],
    ["development", "Development work"],
    ["testing", "Testing work"],
  ] as const) {
    const value = values[key];
    if (value !== undefined) {
      fireEvent.change(field(label), { target: { value } });
    }
  }
}

describe("cardProblem", () => {
  it("uses the API's limits for every field", () => {
    expect(cardProblem(form())).toBeUndefined();
    expect(cardProblem(form({ title: "  " }))).toBe("Enter the card title");
    expect(cardProblem(form({ title: "x".repeat(121) }))).toBe(
      "The title has at most 120 characters",
    );
    for (const value of ["", "-1", "1001", "abc"]) {
      expect(cardProblem(form({ value }))).toBe("The value is a number from 0 to 1000");
    }
    expect(cardProblem(form({ value: "12.5" }))).toBeUndefined();
    expect(cardProblem(form({ testing: "13" }))).toBe(
      "The work of a stage is a whole number from 0 to 12",
    );
    expect(cardProblem(form({ analysis: "0", development: "0", testing: "0" }))).toBe(
      "Give the card work in at least one stage",
    );
    expect(cardProblem(EMPTY_CARD)).toBe("Enter the card title");
  });

  it("builds the card body with numbers and a trimmed title", () => {
    expect(cardBody(form({ title: " Pitch deck " }))).toEqual({
      title: "Pitch deck",
      value: 60,
      work: { analysis: 1, development: 2, testing: 0 },
    });
  });
});

describe("CardsEditor", () => {
  beforeEach(() => {
    vi.mocked(api.listCards)
      .mockReset()
      .mockResolvedValue([
        sessionCard(),
        sessionCard({ id: "k9", number: 999, title: "Critical bug", value: 0, is_emergency: true }),
      ]);
    vi.mocked(api.addCard)
      .mockReset()
      .mockResolvedValue(sessionCard({ id: "k2", number: 102 }));
    vi.mocked(api.addCards).mockReset().mockResolvedValue([]);
    vi.mocked(api.updateCard).mockReset().mockResolvedValue(sessionCard());
    vi.mocked(api.deleteCard).mockReset().mockResolvedValue(null);
    vi.mocked(api.proposeCards).mockReset().mockResolvedValue(PROPOSALS);
  });

  it("lists the cards with their value and work per stage", async () => {
    render(<CardsEditor sessionId="s1" />);

    const row = (await screen.findByRole("rowheader", { name: "ID-101" })).closest("tr");
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement).getAllByRole("cell");
    expect(cells.map((cell) => cell.textContent)).toEqual([
      "Landing page",
      "$40",
      "2",
      "3",
      "1",
      "EditRemove",
    ]);
    // The emergency card belongs to the Critical bug event: it cannot be edited here.
    expect(screen.queryByRole("button", { name: "Edit ID-999" })).not.toBeInTheDocument();
    expect(screen.getByText("2 cards")).toBeInTheDocument();
  });

  it("adds a card after checking it", async () => {
    render(<CardsEditor sessionId="s1" />);
    await screen.findByRole("rowheader", { name: "ID-101" });

    fireEvent.click(screen.getByRole("button", { name: "Add card" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter the card title");
    expect(api.addCard).not.toHaveBeenCalled();

    fillCard({ title: "Pitch deck", value: "60", analysis: "1", development: "2" });
    fireEvent.click(screen.getByRole("button", { name: "Add card" }));

    await waitFor(() =>
      expect(api.addCard).toHaveBeenCalledWith("s1", {
        title: "Pitch deck",
        value: 60,
        work: { analysis: 1, development: 2, testing: 0 },
      }),
    );
    await waitFor(() => expect(screen.getByLabelText("Card title")).toHaveValue(""));
    expect(api.listCards).toHaveBeenCalledTimes(2);
  });

  it("edits a card in its own form and gives the focus back to its Edit button", async () => {
    render(<CardsEditor sessionId="s1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit ID-101" }));

    expect(screen.getByRole("heading", { name: "Edit ID-101" })).toBeVisible();
    const title = screen.getByLabelText("Card title");
    expect(title).toHaveFocus();
    expect(title).toHaveValue("Landing page");
    fireEvent.change(title, { target: { value: "Landing page v2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save card" }));

    await waitFor(() =>
      expect(api.updateCard).toHaveBeenCalledWith("s1", "k1", {
        title: "Landing page v2",
        value: 40,
        work: { analysis: 2, development: 3, testing: 1 },
      }),
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Edit ID-101" })).toHaveFocus());
    expect(screen.getByRole("heading", { name: "Add a card" })).toBeVisible();
  });

  it("removes a card and puts the focus on the list's heading", async () => {
    render(<CardsEditor sessionId="s1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove ID-101" }));

    await waitFor(() => expect(api.deleteCard).toHaveBeenCalledWith("s1", "k1"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Cards" })).toHaveFocus());
  });

  it("explains that an older session cannot edit its cards", async () => {
    vi.mocked(api.listCards).mockRejectedValue(
      new ApiError(
        409,
        "conflict",
        "This session was created before card editing; create a new session",
      ),
    );
    render(<CardsEditor sessionId="s1" />);

    expect(await screen.findByRole("status")).toHaveTextContent(
      "This session was created before card editing",
    );
    expect(screen.queryByRole("button", { name: "Add card" })).not.toBeInTheDocument();
  });

  it("lets the AI propose cards; only the accepted ones are saved", async () => {
    render(<CardsEditor sessionId="s1" />);
    const open = await screen.findByRole("button", { name: "Generate with AI" });
    fireEvent.click(open);

    expect(open).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("region", { name: "Generate cards with AI" })).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));
    expect(screen.getByText("Write what cards you want")).toBeVisible();
    expect(api.proposeCards).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("What cards do you want?"), {
      target: { value: " 3 cards for a fintech startup " },
    });
    fireEvent.change(screen.getByLabelText("Number of cards"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText("Payment page")).toBeVisible();
    expect(api.proposeCards).toHaveBeenCalledWith("s1", "3 cards for a fintech startup", 3);
    expect(screen.getByText(/1 of the AI's cards broke the card rules/)).toBeVisible();
    const add = screen.getByRole("button", { name: "Add accepted cards (0)" });
    expect(add).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Accept card 1, Payment page" }));
    fireEvent.click(screen.getByRole("button", { name: "Drop card 2, KYC check" }));
    fireEvent.click(screen.getByRole("button", { name: "Accept card 3, Fraud alerts" }));
    expect(screen.getByRole("button", { name: "Accept card 1, Payment page" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByText("2 accepted, 1 dropped, 0 to decide.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add accepted cards (2)" }));

    await waitFor(() =>
      expect(api.addCards).toHaveBeenCalledWith("s1", [PROPOSALS.cards[0], PROPOSALS.cards[2]]),
    );
    await waitFor(() => expect(open).toHaveFocus());
    expect(
      screen.queryByRole("region", { name: "Generate cards with AI" }),
    ).not.toBeInTheDocument();
  });

  it("accepts or drops all proposed cards at once", async () => {
    render(<CardsEditor sessionId="s1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Generate with AI" }));
    fireEvent.change(screen.getByLabelText("What cards do you want?"), {
      target: { value: "cards" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));

    fireEvent.click(await screen.findByRole("button", { name: "Drop all" }));
    expect(screen.getByText("0 accepted, 3 dropped, 0 to decide.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Drop all" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Accept all" }));
    // One card can still be changed afterwards.
    fireEvent.click(screen.getByRole("button", { name: "Drop card 2, KYC check" }));
    fireEvent.click(screen.getByRole("button", { name: "Add accepted cards (2)" }));

    await waitFor(() =>
      expect(api.addCards).toHaveBeenCalledWith("s1", [PROPOSALS.cards[0], PROPOSALS.cards[2]]),
    );
  });

  it("removes all cards after asking, and says how many a game needs", async () => {
    vi.mocked(api.deleteAllCards).mockResolvedValue(undefined as never);
    render(<CardsEditor sessionId="s1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove all cards" }));
    expect(api.deleteAllCards).not.toHaveBeenCalled();

    vi.mocked(api.listCards).mockResolvedValue([]);
    fireEvent.click(screen.getByRole("button", { name: "Yes, remove all cards" }));

    await waitFor(() => expect(api.deleteAllCards).toHaveBeenCalledWith("s1"));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Remove all cards" })).not.toBeInTheDocument(),
    );
    expect(screen.getByText(/needs at least 5 cards to start/)).toBeVisible();
    expect(screen.getByRole("heading", { name: "Cards" })).toHaveFocus();
  });

  it("says when the cards come from the template instead of the AI", async () => {
    vi.mocked(api.proposeCards).mockResolvedValue({
      ...PROPOSALS,
      source: "template",
      fallback_reason: "The AI assistant is not configured; generic cards are shown",
      dropped: 0,
    });
    render(<CardsEditor sessionId="s1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Generate with AI" }));
    fireEvent.change(screen.getByLabelText("What cards do you want?"), {
      target: { value: "cards" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText(/The AI assistant is not configured/)).toBeVisible();
    expect(screen.getByText("Template cards")).toBeVisible();
  });
});

describe("AddCardForm", () => {
  beforeEach(() => {
    vi.mocked(api.addCard)
      .mockReset()
      .mockResolvedValue(sessionCard({ id: "k7", number: 120, title: "Chatbot" }));
  });

  it("adds a card to the backlog of every team by default", async () => {
    render(<AddCardForm sessionId="s1" teams={TEAMS} />);

    expect(screen.getByRole("checkbox", { name: "All teams" })).toBeChecked();
    expect(screen.getByLabelText("Column")).toHaveValue("backlog");
    fillCard({ title: "Chatbot", value: "70", development: "3" });
    fireEvent.click(screen.getByRole("button", { name: "Add the card" }));

    await waitFor(() =>
      expect(api.addCard).toHaveBeenCalledWith("s1", {
        title: "Chatbot",
        value: 70,
        work: { analysis: 0, development: 3, testing: 0 },
        team_ids: undefined,
        column: "backlog",
      }),
    );
    expect(await screen.findByText("ID-120 Chatbot is in the backlog of every team")).toBeVisible();
  });

  it("puts a card into Analysis of the chosen teams", async () => {
    render(<AddCardForm sessionId="s1" teams={TEAMS} />);

    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Rockets" }));
    fireEvent.change(screen.getByLabelText("Column"), { target: { value: "analysis" } });
    expect(screen.getByText(/can work on it at once/)).toBeVisible();
    fillCard({ title: "Chatbot", value: "70", analysis: "2" });
    fireEvent.click(screen.getByRole("button", { name: "Add the card" }));

    await waitFor(() =>
      expect(api.addCard).toHaveBeenCalledWith(
        "s1",
        expect.objectContaining({ team_ids: ["t2"], column: "analysis" }),
      ),
    );
  });

  it("checks the card and the teams before the request", () => {
    render(<AddCardForm sessionId="s1" teams={TEAMS} />);

    fillCard({ title: "Chatbot", value: "70", analysis: "2" });
    fireEvent.click(screen.getByRole("checkbox", { name: "All teams" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Rockets" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Comets" }));
    fireEvent.click(screen.getByRole("button", { name: "Add the card" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Choose at least one team");
    expect(api.addCard).not.toHaveBeenCalled();
  });
});
