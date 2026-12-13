import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import type { Card } from "../types/api";
import { CorrectionForm } from "./TeamBoardViewer";

vi.mock("../services/api", () => ({ api: { correctCard: vi.fn() } }));

function card(overrides: Partial<Card> = {}): Card {
  return {
    id: "c5",
    number: 105,
    title: "Mentor search",
    value: 80,
    is_emergency: false,
    stage: "development",
    state: "in_progress",
    is_blocked: false,
    squares_left: { analysis: 0, development: 3, testing: 1 },
    squares_total: { analysis: 2, development: 4, testing: 1 },
    entered_today: false,
    ...overrides,
  };
}

describe("CorrectionForm", () => {
  beforeEach(() => {
    vi.mocked(api.correctCard).mockReset();
  });

  it("moves the chosen card to any column with the comment", async () => {
    const onDone = vi.fn();
    vi.mocked(api.correctCard).mockResolvedValue(card({ stage: "analysis", state: "ready" }));
    render(<CorrectionForm teamId="t1" cards={[card()]} onDone={onDone} />);

    const button = screen.getByRole("button", { name: "Move the card" });
    expect(button).toBeDisabled(); // a card and a comment are needed
    fireEvent.change(screen.getByLabelText("Card"), { target: { value: "c5" } });
    fireEvent.change(screen.getByLabelText("Move to"), { target: { value: "analysis:ready" } });
    fireEvent.change(screen.getByLabelText("Why (kept in the log)"), {
      target: { value: " wrong drop " },
    });
    fireEvent.click(button);

    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(api.correctCard).toHaveBeenCalledWith("t1", "c5", {
      to_stage: "analysis",
      to_state: "ready",
      comment: "wrong drop",
    });
  });

  it("offers Done and the backlog without a state, and labels the ready state Done", () => {
    render(<CorrectionForm teamId="t1" cards={[card()]} onDone={vi.fn()} />);

    const options = Array.from((screen.getByLabelText("Move to") as HTMLSelectElement).options).map(
      (option) => option.textContent,
    );
    expect(options).toEqual([
      "Backlog",
      "Analysis in progress",
      "Analysis done",
      "Development in progress",
      "Development done",
      "Testing in progress",
      "Testing done",
      "Done",
    ]);
    expect(screen.getByText("ID-105 (Development in progress)")).toBeInTheDocument();
  });
});
