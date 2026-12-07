import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import { scrumTeam, sprintItem } from "../testing/scrumFixtures";
import { SprintReviewPanel } from "./SprintReviewPanel";

vi.mock("../services/api", () => ({ api: { reviewItem: vi.fn() } }));

const TEAM = scrumTeam({
  items: [
    sprintItem({ id: "si1", title: "Tower", story_points: 2, status: "accepted" }),
    sprintItem({ id: "si2", item_id: "b2", title: "Bridge", story_points: 8 }),
  ],
});

describe("SprintReviewPanel (UC-03 step 4)", () => {
  beforeEach(() => {
    vi.mocked(api.reviewItem).mockReset().mockResolvedValue(null);
  });

  it("accepts and rejects items with an optional note", async () => {
    const onChanged = vi.fn();
    render(
      <SprintReviewPanel sessionId="s1" sprint={1} teams={[TEAM]} editable onChanged={onChanged} />,
    );

    expect(screen.getByText("Accepted so far: 2 points")).toBeInTheDocument();
    expect(screen.getByText("Not reviewed")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Note for Bridge"), {
      target: { value: " The roof is missing " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reject Bridge" }));
    await waitFor(() =>
      expect(api.reviewItem).toHaveBeenCalledWith("s1", "si2", false, "The roof is missing"),
    );
    expect(onChanged).toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Accept Tower" }));
    await waitFor(() => expect(api.reviewItem).toHaveBeenCalledWith("s1", "si1", true, null));
  });

  it("shows the message of the server", async () => {
    vi.mocked(api.reviewItem).mockRejectedValue(
      new ApiError(409, "conflict", "This is done during review"),
    );
    render(
      <SprintReviewPanel sessionId="s1" sprint={1} teams={[TEAM]} editable onChanged={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Accept Bridge" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("This is done during review");
  });

  it("shows each team's whiteboard next to its items, else the shared one", () => {
    const masons = scrumTeam({
      team_id: "t2",
      team_name: "Masons",
      board_url: "https://miro.com/masons",
    });
    render(
      <SprintReviewPanel
        sessionId="s1"
        sprint={1}
        teams={[TEAM, masons]}
        boardUrl="https://miro.com/shared"
        editable
        onChanged={vi.fn()}
      />,
    );

    expect(screen.getByRole("link", { name: "Open the whiteboard of Masons" })).toHaveAttribute(
      "href",
      "https://miro.com/masons",
    );
    expect(screen.getByRole("link", { name: "Open the shared whiteboard" })).toHaveAttribute(
      "href",
      "https://miro.com/shared",
    );
  });

  it("lists the results and notes read-only in the retrospective", () => {
    const reviewed = scrumTeam({
      items: [sprintItem({ status: "rejected", note: "Too small" })],
    });
    render(
      <SprintReviewPanel
        sessionId="s1"
        sprint={1}
        teams={[reviewed]}
        editable={false}
        onChanged={vi.fn()}
      />,
    );

    expect(screen.getByText("Not accepted")).toBeInTheDocument();
    expect(screen.getByText("Note: Too small")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
