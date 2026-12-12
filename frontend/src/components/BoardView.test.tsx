import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Board, Card } from "../types/api";
import { BoardView } from "./BoardView";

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
    ...overrides,
  };
}

function boardOf(cards: Card[], overrides: Partial<Board> = {}): Board {
  return {
    team_id: "t1",
    day: 2,
    wip_limits_enabled: false,
    cards,
    wip: [{ stage: "analysis", count: cards.length, limit: 2 }],
    dice: [],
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
    expect(within(screen.getByLabelText("Testing")).getByText("Nothing here yet")).toBeVisible();
  });

  it("lets a keyboard user focus the scrolling board and columns even without cards", () => {
    render(<BoardView board={boardOf([])} />);

    const region = screen.getByRole("region", { name: "Board" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("list", { name: "Analysis cards" })).toHaveAttribute("tabindex", "0");
  });

  it("shows no buttons to a viewer and a move button to a player", () => {
    const { rerender } = render(<BoardView board={boardOf([card()])} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();

    const onMove = vi.fn();
    rerender(<BoardView board={boardOf([card()])} onMove={onMove} onSelect={vi.fn()} />);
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

  it("shortens a long row of squares to four boxes and the rest as a number", () => {
    const long = card({ squares_left: { analysis: 8, development: 5, testing: 1 } });
    const { container } = render(<BoardView board={boardOf([long])} />);

    const rows = container.querySelectorAll(".squares li");
    expect(rows[0]?.querySelectorAll("i")).toHaveLength(4);
    expect(rows[0]?.querySelector(".sq-more")).toHaveTextContent("+4");
    expect(rows[1]?.querySelectorAll("i")).toHaveLength(5);
    expect(rows[1]?.querySelector(".sq-more")).toBeNull();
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
    render(<BoardView board={boardOf([card()])} onMove={onMove} onSelect={vi.fn()} />);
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
    render(<BoardView board={boardOf([card()])} onMove={onMove} onSelect={vi.fn()} />);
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
      <BoardView board={boardOf([card()])} onMove={vi.fn()} onSelect={vi.fn()} />,
    );
    const tile = screen.getByText("ID-101").closest("li") as HTMLElement;
    fireEvent.dragStart(tile, { dataTransfer: fakeDataTransfer() });
    expect(screen.getByText("Drop ID-101 here")).toBeInTheDocument();

    // Another player moved the card; its tile is remounted and dragend never comes.
    rerender(
      <BoardView
        board={boardOf([card({ stage: "development" })])}
        onMove={vi.fn()}
        onSelect={vi.fn()}
      />,
    );

    expect(screen.queryByText(/^Drop ID-101 here$/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Testing")).not.toHaveClass("column-drop");
  });

  it("does not let a viewer, a card in Done or a busy board drag", () => {
    const done = card({ id: "c2", number: 102, stage: "done", squares_left: {} });
    const { rerender } = render(<BoardView board={boardOf([card(), done])} />);
    expect(screen.getByText("ID-101").closest("li")).toHaveAttribute("draggable", "false");

    rerender(<BoardView board={boardOf([card(), done])} onMove={vi.fn()} onSelect={vi.fn()} />);
    expect(screen.getByText("ID-102").closest("li")).toHaveAttribute("draggable", "false");

    rerender(
      <BoardView board={boardOf([card(), done])} onMove={vi.fn()} onSelect={vi.fn()} busy />,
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
