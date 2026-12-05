import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { DashboardPanel, columnText } from "./DashboardPanel";

vi.mock("../services/api", () => ({ api: { dashboard: vi.fn() } }));

describe("DashboardPanel", () => {
  beforeEach(() => {
    vi.mocked(api.dashboard).mockReset();
  });

  it("shows every team's columns against the WIP limits (US-21)", async () => {
    vi.mocked(api.dashboard).mockResolvedValue([
      {
        team_id: "t1",
        team_name: "Rockets",
        backlog_cards: 9,
        columns: [
          { stage: "analysis", count: 2, limit: 2 },
          { stage: "development", count: 4, limit: 3 },
          { stage: "testing", count: 1, limit: 2 },
        ],
        blocked_cards: 1,
        done_cards: 3,
        money_earned: 250,
        avg_lead_time_days: 3.333,
      },
    ]);
    render(<DashboardPanel sessionId="s1" version="1.2" />);

    const row = await screen.findByRole("row", { name: /Rockets/ });
    const cells = within(row)
      .getAllByRole("cell")
      .map((cell) => cell.textContent);
    expect(cells).toEqual(["9", "2/2", "4/3", "1/2", "1", "3", "$250", "3.3"]);
    expect(within(row).getByText("4/3")).toHaveClass("dashboard-over");
    expect(api.dashboard).toHaveBeenCalledWith("s1", expect.anything());
  });

  it("shows plain counts while the limits are off", () => {
    expect(columnText({ stage: "analysis", count: 5, limit: null })).toBe("5");
    expect(columnText(undefined)).toBe("–");
  });
});
