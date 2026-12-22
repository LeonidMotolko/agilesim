import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import type { CardFlow, Team } from "../types/api";
import { CardTimes } from "./CardTimes";

vi.mock("../services/api", () => ({ api: { flow: vi.fn() } }));

const TEAMS: Team[] = [
  { id: "t1", session_id: "s1", name: "Rockets" },
  { id: "t2", session_id: "s1", name: "Comets" },
];

function card(overrides: Partial<CardFlow> = {}): CardFlow {
  return {
    card_number: 104,
    title: "Pitch deck upload",
    value: 100,
    pulled_day: 1,
    done_day: 6,
    lead_time_days: 5,
    cycle_time_days: 3,
    elapsed_days: 5,
    ...overrides,
  };
}

describe("CardTimes", () => {
  it("shows the elapsed time of the Kanban Guide next to the Cycle Time (US-19)", async () => {
    vi.mocked(api.flow).mockResolvedValue([
      card(),
      card({
        card_number: 105,
        done_day: null,
        lead_time_days: null,
        cycle_time_days: null,
        elapsed_days: null,
      }),
      card({ card_number: 113, pulled_day: null }),
    ]);
    render(<CardTimes teams={TEAMS} />);

    const row = (await screen.findByRole("rowheader", { name: /ID-104/ })).closest("tr");
    expect(row).toHaveTextContent(/16535$/); // pulled 1, Done 6, Lead 5, Cycle 3, elapsed 5
    // A card that is not Done has no times; one that was never pulled is left out.
    expect(screen.getByRole("rowheader", { name: /ID-105/ }).closest("tr")).toHaveTextContent(
      /1––––$/,
    );
    expect(screen.queryByRole("rowheader", { name: /ID-113/ })).not.toBeInTheDocument();
  });

  it("loads the cards of the chosen team", async () => {
    vi.mocked(api.flow).mockResolvedValue([]);
    render(<CardTimes teams={TEAMS} />);

    fireEvent.change(screen.getByLabelText("Team"), { target: { value: "t2" } });

    await waitFor(() => expect(api.flow).toHaveBeenLastCalledWith("t2", expect.anything()));
    expect(await screen.findByText("No card has left the backlog yet.")).toBeInTheDocument();
  });
});
