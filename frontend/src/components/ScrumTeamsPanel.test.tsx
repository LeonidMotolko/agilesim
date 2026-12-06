import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { scrumTeam } from "../testing/scrumFixtures";
import { ScrumTeamsPanel } from "./ScrumTeamsPanel";

vi.mock("../services/api", () => ({ api: { createTeam: vi.fn(), setCapacity: vi.fn() } }));

describe("ScrumTeamsPanel", () => {
  beforeEach(() => {
    vi.mocked(api.createTeam)
      .mockReset()
      .mockResolvedValue({ id: "t2", session_id: "s1", name: "Masons" });
    vi.mocked(api.setCapacity).mockReset().mockResolvedValue(null);
  });

  it("sets the capacity of a team (US-29)", async () => {
    const onChanged = vi.fn();
    render(
      <ScrumTeamsPanel
        sessionId="s1"
        teams={[scrumTeam({ capacity: null })]}
        canAdd
        canEdit
        onChanged={onChanged}
      />,
    );

    expect(screen.getByText("No capacity yet")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("spinbutton", { name: "Capacity of Builders" }), {
      target: { value: "4" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Set capacity" }));

    await waitFor(() => expect(api.setCapacity).toHaveBeenCalledWith("t1", 4));
    expect(onChanged).toHaveBeenCalled();
  });

  it("refuses a capacity below 1", () => {
    render(
      <ScrumTeamsPanel sessionId="s1" teams={[scrumTeam()]} canAdd canEdit onChanged={vi.fn()} />,
    );
    fireEvent.change(screen.getByRole("spinbutton", { name: "Capacity of Builders" }), {
      target: { value: "0" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Set capacity" }));

    expect(screen.getByText("Enter a whole number from 1")).toBeInTheDocument();
    expect(api.setCapacity).not.toHaveBeenCalled();
  });

  it("adds a team in the lobby only", async () => {
    const onChanged = vi.fn();
    const { rerender } = render(
      <ScrumTeamsPanel sessionId="s1" teams={[]} canAdd canEdit onChanged={onChanged} />,
    );
    fireEvent.change(screen.getByLabelText("Team name"), { target: { value: "Masons" } });
    fireEvent.click(screen.getByRole("button", { name: "Add team" }));
    await waitFor(() => expect(api.createTeam).toHaveBeenCalledWith("s1", "Masons"));
    expect(onChanged).toHaveBeenCalled();

    rerender(
      <ScrumTeamsPanel sessionId="s1" teams={[]} canAdd={false} canEdit onChanged={onChanged} />,
    );
    expect(screen.queryByRole("button", { name: "Add team" })).not.toBeInTheDocument();
  });
});
