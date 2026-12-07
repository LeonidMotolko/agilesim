import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { scrumState, scrumTeam } from "../testing/scrumFixtures";
import { ScrumTeamsPanel } from "./ScrumTeamsPanel";

vi.mock("../services/api", () => ({
  api: { createTeam: vi.fn(), setCapacity: vi.fn(), setTeamBoardUrl: vi.fn() },
}));

describe("ScrumTeamsPanel", () => {
  beforeEach(() => {
    vi.mocked(api.createTeam)
      .mockReset()
      .mockResolvedValue({ id: "t2", session_id: "s1", name: "Masons" });
    vi.mocked(api.setCapacity).mockReset().mockResolvedValue(null);
    vi.mocked(api.setTeamBoardUrl).mockReset().mockResolvedValue(scrumState());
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

  it("saves a team's own whiteboard link and refuses a link without https", async () => {
    const onChanged = vi.fn();
    render(
      <ScrumTeamsPanel sessionId="s1" teams={[scrumTeam()]} canAdd canEdit onChanged={onChanged} />,
    );

    expect(screen.getByText("Uses the shared whiteboard")).toBeInTheDocument();
    const input = screen.getByRole("textbox", { name: "Whiteboard link of Builders" });
    const save = screen.getByRole("button", { name: "Save the whiteboard link of Builders" });
    fireEvent.change(input, { target: { value: "http://miro.com/builders" } });
    fireEvent.click(save);
    expect(screen.getByText("Enter a link that starts with https://")).toBeInTheDocument();
    expect(api.setTeamBoardUrl).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: " https://miro.com/builders " } });
    fireEvent.click(save);
    await waitFor(() =>
      expect(api.setTeamBoardUrl).toHaveBeenCalledWith("t1", "https://miro.com/builders"),
    );
    expect(onChanged).toHaveBeenCalled();
  });

  it("opens and removes a team's whiteboard link", async () => {
    render(
      <ScrumTeamsPanel
        sessionId="s1"
        teams={[scrumTeam({ board_url: "https://miro.com/builders" })]}
        canAdd={false}
        canEdit
        onChanged={vi.fn()}
      />,
    );

    const open = screen.getByRole("link", { name: "Open the whiteboard of Builders" });
    expect(open).toHaveAttribute("href", "https://miro.com/builders");
    expect(open).toHaveAttribute("target", "_blank");
    expect(screen.getByRole("textbox", { name: "Whiteboard link of Builders" })).toHaveValue(
      "https://miro.com/builders",
    );
    fireEvent.click(screen.getByRole("button", { name: "Remove the whiteboard link of Builders" }));
    await waitFor(() => expect(api.setTeamBoardUrl).toHaveBeenCalledWith("t1", null));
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
