import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Board, Card } from "../types/api";
import { BoardView, StageProgress, canMoveOn, canTakePoints, waitText } from "./BoardView";

function card(overrides: Partial<Card> = {}): Card {
  return {
    id: "c1",
    number: 101,
    title: "Landing page copy",
    value: 30,
    is_emergency: false,
    stage: "analysis",
    state: "in_progress",
    is_blocked: false,
    squares_left: { analysis: 1, development: 4, testing: 3 },
    squares_total: { analysis: 3, development: 4, testing: 3 },
    entered_today: false,
    ...overrides,
  };
}

function boardOf(cards: Card[], overrides: Partial<Board> = {}): Board {
  return {
    team_id: "t1",
    day: 2,
    total_days: 8,
    finished: false,
    captain_id: null,
    captain_name: null,
    is_captain: false,
    close_day: { allowed: false, reasons: [] },
    wip_limits_enabled: false,
    cards,
    wip: [{ stage: "analysis", count: cards.length, limit: 2 }],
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

/** A card in the Done list of Analysis: it can move on. */
function readyCard(overrides: Partial<Card> = {}): Card {
  return card({
    state: "ready",
    squares_left: { analysis: 0, development: 4, testing: 3 },
    ...overrides,
  });
}

/** jsdom has no DataTransfer; the board only sets data and reads the types. */
function fakeDataTransfer() {
  const data = new Map<string, string>();
  return {
    setData: (type: string, value: string) => data.set(type, value),
    getData: (type: string) => data.get(type) ?? "",
    get types() {
      return Array.from(data.keys());
    },
    effectAllowed: "all",
    dropEffect: "none",
  };
}

describe("BoardView", () => {
  afterEach(() => {
    delete (HTMLElement.prototype as { animate?: unknown }).animate;
  });

  it("puts every card in the column of its stage", () => {
    render(<BoardView board={boardOf([card(), card({ id: "c2", number: 102, stage: "done" })])} />);

    expect(within(screen.getByLabelText("Analysis")).getByText("ID-101")).toBeInTheDocument();
    expect(within(screen.getByLabelText("Done")).getByText("ID-102")).toBeInTheDocument();
    expect(within(screen.getByLabelText("Testing")).getAllByText("Nothing here yet")).toHaveLength(
      2,
    );
  });

  it("splits each work stage into In progress and Done, as the supervisor's table", () => {
    const ready = card({ id: "c2", number: 102, state: "ready" });
    render(<BoardView board={boardOf([card(), ready])} />);

    const analysis = within(screen.getByLabelText("Analysis"));
    expect(analysis.getByRole("heading", { name: "In progress" })).toBeInTheDocument();
    expect(analysis.getByRole("heading", { name: "Done" })).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Analysis in progress cards" })).getByText("ID-101"),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Analysis done cards" })).getByText("ID-102"),
    ).toBeInTheDocument();
    // The backlog and the final Done column stay single columns.
    expect(screen.getByRole("list", { name: "Backlog cards" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Done cards" })).toBeInTheDocument();
  });

  it("offers only what a card can do today: work, wait for the night, or move on", () => {
    const working = card();
    const finished = card({
      id: "c2",
      number: 102,
      finished_today: true,
      squares_left: { analysis: 0, development: 4, testing: 3 },
    });
    const ready = card({
      ...finished,
      id: "c3",
      number: 103,
      state: "ready",
      finished_today: false,
    });
    render(
      <BoardView
        board={boardOf([working, finished, ready], { day: 4 })}
        onMove={vi.fn()}
        onSelect={vi.fn()}
      />,
    );
    const tile = (number: number) =>
      within(screen.getByText(`ID-${number}`).closest("li") as HTMLElement);

    expect(tile(101).getByRole("button", { name: "Work on it" })).toBeEnabled();
    expect(tile(101).queryByRole("button", { name: /Move/ })).not.toBeInTheDocument();
    expect(tile(102).queryByRole("button")).not.toBeInTheDocument();
    expect(tile(102).getByText("Finished today: moves on from day 5")).toBeVisible();
    expect(tile(103).getByRole("button", { name: "Move to Development" })).toBeEnabled();
    expect(tile(103).queryByRole("button", { name: "Work on it" })).not.toBeInTheDocument();
    expect(screen.getByText("ID-102").closest("li")).toHaveAttribute("draggable", "false");
    expect(screen.getByText("ID-103").closest("li")).toHaveAttribute("draggable", "true");
  });

  it("says when a card without work left moves on", () => {
    const done = { analysis: 0, development: 0, testing: 0 };
    const finished = card({ squares_left: done, finished_today: true });
    expect(waitText(finished, 3, 8)).toBe("Finished today: moves on from day 4");
    expect(waitText({ ...finished, stage: "testing" }, 8, 8)).toBe(
      "Goes to Done when the day closes",
    );
    expect(waitText(finished, 8, 8)).toBe("Finished today");
    // A card without work in this stage: ready at once, but one stage a day.
    expect(waitText(card({ squares_left: done, state: "ready", entered_today: true }), 3, 8)).toBe(
      "No work here: moves on from day 4",
    );
    expect(waitText(card(), 3, 8)).toBeNull();
    expect(waitText(card({ stage: "backlog", state: null }), 3, 8)).toBeNull();
  });

  it("lets points go to a blocked card, which does not move", () => {
    const blocked = card({ state: "ready", is_blocked: true, squares_left: { analysis: 0 } });
    expect(canTakePoints(blocked)).toBe(true);
    expect(canMoveOn(blocked)).toBe(false);
  });

  it("lets a keyboard user focus the scrolling board and columns even without cards", () => {
    render(<BoardView board={boardOf([])} />);

    const region = screen.getByRole("region", { name: "Board" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("list", { name: "Analysis in progress cards" })).toHaveAttribute(
      "tabindex",
      "0",
    );
    expect(screen.getByRole("list", { name: "Analysis done cards" })).toHaveAttribute(
      "tabindex",
      "0",
    );
  });

  it("shows no buttons to a viewer and a move button to a player", () => {
    const { rerender } = render(<BoardView board={boardOf([card()])} />);
    // The stage tabs only show a column; nothing on a card can be pressed.
    const ticket = screen.getByText("ID-101").closest("li")!;
    expect(within(ticket).queryByRole("button")).not.toBeInTheDocument();

    const onMove = vi.fn();
    rerender(<BoardView board={boardOf([readyCard()])} onMove={onMove} onSelect={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Move to Development" }));

    expect(onMove).toHaveBeenCalledWith(expect.objectContaining({ id: "c1" }), "development");
  });

  it("puts the focus on the moved card in its new column (WCAG 2.4.3)", () => {
    const onMove = vi.fn().mockResolvedValue(true);
    const ready = card({
      state: "ready",
      squares_left: { analysis: 0, development: 4, testing: 3 },
    });
    const { rerender } = render(<BoardView board={boardOf([ready])} onMove={onMove} />);

    const button = screen.getByRole("button", { name: "Move to Development" });
    button.focus();
    fireEvent.click(button);
    expect(onMove).toHaveBeenCalledWith(expect.objectContaining({ id: "c1" }), "development");

    // The board reload shows the card in Development: a new element, which takes the focus.
    rerender(
      <BoardView
        board={boardOf([{ ...ready, stage: "development", state: "in_progress" }])}
        onMove={onMove}
      />,
    );
    const moved = within(screen.getByLabelText("Development")).getByText("ID-101").closest("li");
    expect(moved).toHaveFocus();
  });

  it("leaves the focus alone when the move failed", async () => {
    const onMove = vi.fn().mockResolvedValue(false);
    const ready = card({
      state: "ready",
      squares_left: { analysis: 0, development: 4, testing: 3 },
    });
    const { rerender } = render(<BoardView board={boardOf([ready])} onMove={onMove} />);

    fireEvent.click(screen.getByRole("button", { name: "Move to Development" }));
    await waitFor(() => expect(onMove).toHaveBeenCalled());
    await Promise.resolve();

    // A later poll in which a teammate moved the card does not pull the focus over.
    rerender(<BoardView board={boardOf([{ ...ready, stage: "development" }])} onMove={onMove} />);
    const moved = within(screen.getByLabelText("Development")).getByText("ID-101").closest("li");
    expect(moved).not.toHaveFocus();
  });

  it("draws one square per point of the stage, the full ones still to do", () => {
    const { container } = render(<BoardView board={boardOf([card()])} />);

    // Analysis: 1 of 3 squares left. The sentence says it, the squares only repeat it.
    const row = container.querySelector(".work-squares");
    expect(screen.getByText("ID-101").closest("li")).toHaveTextContent("Analysis 1 left of 3");
    expect(row).toHaveAttribute("aria-hidden", "true");
    expect(row?.querySelectorAll("i")).toHaveLength(3);
    expect(row?.querySelectorAll("i.on")).toHaveLength(1);
  });

  it("lists the work of the later stages as numbers, without the stages already passed", () => {
    render(
      <BoardView
        board={boardOf([
          card({ stage: "development", squares_left: { analysis: 2, development: 5, testing: 1 } }),
        ])}
      />,
    );

    const later = screen.getByRole("list", { name: "Work in the next stages" });
    expect(later).toHaveTextContent(/^Testing 1$/);
  });

  it("brings a column into view from the stage tabs of a narrow board", () => {
    const scrollTo = vi.fn();
    Element.prototype.scrollTo = scrollTo as typeof Element.prototype.scrollTo;
    render(<BoardView board={boardOf([card()])} />);

    const tabs = screen.getByRole("group", { name: "Show a column" });
    expect(within(tabs).getAllByRole("button")).toHaveLength(5);
    fireEvent.click(within(tabs).getByRole("button", { name: /^Testing/ }));

    expect(scrollTo).toHaveBeenCalledOnce();
    expect(within(tabs).getByRole("button", { name: /^Testing/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("says when the stage's work is done, when a card has none, and falls back without totals", () => {
    const { rerender } = render(
      <StageProgress card={card({ state: "ready", squares_left: { analysis: 0 } })} />,
    );
    expect(screen.getByText(/done$/)).toHaveTextContent("Analysis done");

    rerender(
      <StageProgress
        card={card({
          stage: "testing",
          squares_left: { analysis: 0, development: 0, testing: 0 },
          squares_total: { analysis: 2, development: 3, testing: 0 },
        })}
      />,
    );
    expect(screen.getByText("No Testing work")).toBeInTheDocument();

    // An answer from before squares_total: the number alone, no bar.
    const older = { ...card(), squares_total: undefined } as unknown as Card;
    const { container } = render(<StageProgress card={older} />);
    expect(container).toHaveTextContent("Analysis 1 left");
    expect(container.querySelector(".card-progress-bar")).toBeNull();
  });

  it("marks the card chosen for spending clearly", () => {
    render(
      <BoardView
        board={boardOf([card(), card({ id: "c2", number: 102 })])}
        onMove={vi.fn()}
        onSelect={vi.fn()}
        selectedCardId="c2"
      />,
    );

    const chosen = screen.getByText("ID-102").closest("li");
    expect(chosen).toHaveClass("card-selected");
    expect(within(chosen as HTMLElement).getByText("Selected")).toBeVisible();
    expect(screen.getAllByText("Selected")).toHaveLength(1);
  });

  it("offers Work on it only for cards in a work stage", () => {
    const cards = [
      card(),
      card({ id: "c2", number: 102, stage: "backlog", squares_left: {} }),
      card({ id: "c3", number: 103, stage: "done", squares_left: {} }),
    ];
    render(<BoardView board={boardOf(cards)} onMove={vi.fn()} onSelect={vi.fn()} />);

    expect(screen.getAllByRole("button", { name: "Work on it" })).toHaveLength(1);
  });

  it("marks a column that is over its limit once the limits are on", () => {
    const cards = [card(), card({ id: "c2", number: 102 }), card({ id: "c3", number: 103 })];
    const { container, rerender } = render(<BoardView board={boardOf(cards)} />);
    expect(container.querySelector(".wip-over")).toBeNull();

    rerender(<BoardView board={boardOf(cards, { wip_limits_enabled: true })} />);
    expect(container.querySelector(".wip-over")).not.toBeNull();
  });

  it("moves a card dragged onto the next column", () => {
    const onMove = vi.fn();
    render(<BoardView board={boardOf([readyCard()])} onMove={onMove} onSelect={vi.fn()} />);
    const tile = screen.getByText("ID-101").closest("li");
    expect(tile).toHaveAttribute("draggable", "true");
    const dataTransfer = fakeDataTransfer();

    fireEvent.dragStart(tile as HTMLElement, { dataTransfer });
    const development = screen.getByLabelText("Development");
    expect(development).toHaveClass("column-drop");
    expect(within(development).getByText("Drop ID-101 here")).toBeInTheDocument();
    fireEvent.dragOver(development, { dataTransfer });
    expect(development).toHaveClass("column-drop-over");
    fireEvent.drop(development, { dataTransfer });

    expect(onMove).toHaveBeenCalledWith(expect.objectContaining({ id: "c1" }), "development");
    expect(development).not.toHaveClass("column-drop");
  });

  it("accepts a dragged card only in the next column", () => {
    const onMove = vi.fn();
    render(<BoardView board={boardOf([readyCard()])} onMove={onMove} onSelect={vi.fn()} />);
    const dataTransfer = fakeDataTransfer();

    const tile = screen.getByText("ID-101").closest("li") as HTMLElement;
    fireEvent.dragStart(tile, { dataTransfer });
    expect(screen.getByLabelText("Testing")).not.toHaveClass("column-drop");
    fireEvent.drop(screen.getByLabelText("Testing"), { dataTransfer });
    fireEvent.dragStart(tile, { dataTransfer });
    fireEvent.drop(screen.getByLabelText("Backlog"), { dataTransfer });

    expect(onMove).not.toHaveBeenCalled();
  });

  it("clears the drop hint when a poll moves the dragged card away (S2)", () => {
    const { rerender } = render(
      <BoardView board={boardOf([readyCard()])} onMove={vi.fn()} onSelect={vi.fn()} />,
    );
    const tile = screen.getByText("ID-101").closest("li") as HTMLElement;
    fireEvent.dragStart(tile, { dataTransfer: fakeDataTransfer() });
    expect(screen.getByText("Drop ID-101 here")).toBeInTheDocument();

    // Another player moved the card; its tile is remounted and dragend never comes.
    rerender(
      <BoardView
        board={boardOf([readyCard({ stage: "development", state: "in_progress" })])}
        onMove={vi.fn()}
        onSelect={vi.fn()}
      />,
    );

    expect(screen.queryByText(/^Drop ID-101 here$/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Testing")).not.toHaveClass("column-drop");
  });

  it("does not let a viewer, a card in Done or a busy board drag", () => {
    const done = card({ id: "c2", number: 102, stage: "done", squares_left: {} });
    const { rerender } = render(<BoardView board={boardOf([readyCard(), done])} />);
    expect(screen.getByText("ID-101").closest("li")).toHaveAttribute("draggable", "false");

    rerender(
      <BoardView board={boardOf([readyCard(), done])} onMove={vi.fn()} onSelect={vi.fn()} />,
    );
    expect(screen.getByText("ID-102").closest("li")).toHaveAttribute("draggable", "false");

    rerender(
      <BoardView board={boardOf([readyCard(), done])} onMove={vi.fn()} onSelect={vi.fn()} busy />,
    );
    expect(screen.getByText("ID-101").closest("li")).toHaveAttribute("draggable", "false");
  });

  it("animates a card that arrives in another column, but not the first render", () => {
    const animate = vi.fn();
    Object.defineProperty(HTMLElement.prototype, "animate", {
      value: animate,
      configurable: true,
    });
    const { rerender } = render(<BoardView board={boardOf([card()])} />);
    expect(animate).not.toHaveBeenCalled();

    rerender(<BoardView board={boardOf([card({ stage: "development" })])} />);
    expect(animate).toHaveBeenCalledTimes(1);

    rerender(<BoardView board={boardOf([card({ stage: "development" })])} />);
    expect(animate).toHaveBeenCalledTimes(1);
  });
});
