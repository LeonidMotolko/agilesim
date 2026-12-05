import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import type { TeamResult } from "../types/api";
import { ResultsPanel } from "./ResultsPanel";

vi.mock("../services/api", () => ({ api: { results: vi.fn(), exportLog: vi.fn() } }));

function result(overrides: Partial<TeamResult> = {}): TeamResult {
  return {
    team_id: "t1",
    team_name: "Rockets",
    done_cards: 4,
    money_earned: 300,
    avg_lead_time_days: 3,
    avg_cycle_time_days: 2,
    money_rank: 1,
    points_spent: 60,
    roi: 5,
    emergency_unresolved: false,
    penalty: 0,
    ...overrides,
  };
}

describe("ResultsPanel", () => {
  beforeEach(() => {
    vi.mocked(api.results).mockReset();
  });

  it("shows no emergency column when every team solved it", async () => {
    vi.mocked(api.results).mockResolvedValue([result()]);
    render(<ResultsPanel sessionId="s1" />);

    expect(await screen.findByRole("cell", { name: "Rockets" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Emergency/ })).not.toBeInTheDocument();
  });

  it("shows the unresolved emergency and its penalty (US-13 AC2)", async () => {
    vi.mocked(api.results).mockResolvedValue([
      result(),
      result({
        team_id: "t2",
        team_name: "Comets",
        money_earned: 50,
        money_rank: 2,
        emergency_unresolved: true,
        penalty: 100,
      }),
    ]);
    render(<ResultsPanel sessionId="s1" />);

    expect(await screen.findByRole("cell", { name: "Unresolved: −$100" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Resolved" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "still open after the last day for Comets",
    );
  });
});
