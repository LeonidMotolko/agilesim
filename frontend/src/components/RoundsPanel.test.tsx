import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import type { GameRound, RoundTeam } from "../types/api";
import { RoundsPanel } from "./RoundsPanel";

vi.mock("../services/api", () => ({ api: { rounds: vi.fn() } }));

function team(overrides: Partial<RoundTeam> = {}): RoundTeam {
  return {
    team_id: "t1",
    team_name: "Rockets",
    done_cards: 1,
    money_earned: 60,
    stuck_cards: 3,
    points_spent: 14,
    roi: 4.29,
    ...overrides,
  };
}

const ROUND_ONE: GameRound = {
  number: 1,
  first_day: 1,
  last_day: 4,
  complete: true,
  teams: [team(), team({ team_id: "t2", team_name: "Comets", stuck_cards: 0 })],
};

describe("RoundsPanel", () => {
  beforeEach(() => {
    vi.mocked(api.rounds).mockReset();
  });

  it("shows Retrospective 1 figures for every team", async () => {
    vi.mocked(api.rounds).mockResolvedValue([ROUND_ONE]);
    render(<RoundsPanel sessionId="s1" />);

    const rockets = await screen.findByRole("row", { name: /Rockets/ });
    expect(screen.getByRole("columnheader", { name: "Round 1 (days 1–4)" })).toBeInTheDocument();
    expect(
      within(rockets)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["1", "3", "$60", "14", "$4.29"]);
    expect(api.rounds).toHaveBeenCalledWith("s1", expect.any(AbortSignal));
  });

  it("puts the rounds side by side and marks an unfinished round", async () => {
    const roundTwo: GameRound = {
      number: 2,
      first_day: 5,
      last_day: 8,
      complete: false,
      teams: [
        team({ done_cards: 0, money_earned: 0, stuck_cards: 1, points_spent: 0, roi: null }),
        team({ team_id: "t2", team_name: "Comets" }),
      ],
    };
    vi.mocked(api.rounds).mockResolvedValue([ROUND_ONE, roundTwo]);
    render(<RoundsPanel sessionId="s1" />);

    const rockets = await screen.findByRole("row", { name: /Rockets/ });
    expect(screen.getByRole("columnheader", { name: "Round 2 (days 5–8, so far)" })).toBeVisible();
    const cells = within(rockets).getAllByRole("cell");
    expect(cells).toHaveLength(10);
    expect(cells.slice(5).map((cell) => cell.textContent)).toEqual(["0", "1", "$0", "0", "–"]);
  });
});
