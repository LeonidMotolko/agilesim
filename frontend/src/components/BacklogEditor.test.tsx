import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import { backlogItem, scrumState, scrumTeam } from "../testing/scrumFixtures";
import { BacklogEditor, itemStatus } from "./BacklogEditor";

vi.mock("../services/api", () => ({
  api: { addBacklogItem: vi.fn(), updateBacklogItem: vi.fn(), deleteBacklogItem: vi.fn() },
}));

const TEAMS = [scrumTeam()];
const ITEMS = [
  backlogItem({ id: "b1", title: "Tower", story_points: 3, priority: 1 }),
  backlogItem({ id: "b2", title: "Bridge", story_points: 8, priority: 2 }),
];

function renderEditor(editable = true, onChanged = vi.fn()) {
  render(
    <BacklogEditor
      sessionId="s1"
      backlog={ITEMS}
      teams={TEAMS}
      editable={editable}
      onChanged={onChanged}
    />,
  );
  return onChanged;
}

describe("BacklogEditor", () => {
  beforeEach(() => {
    vi.mocked(api.addBacklogItem).mockReset().mockResolvedValue(scrumState());
    vi.mocked(api.updateBacklogItem).mockReset().mockResolvedValue(scrumState());
    vi.mocked(api.deleteBacklogItem).mockReset().mockResolvedValue(null);
  });

  it("adds an item with its estimate", async () => {
    const onChanged = renderEditor();
    fireEvent.change(screen.getByLabelText("Item title"), { target: { value: " House " } });
    fireEvent.change(screen.getByLabelText("Story points"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "Add item" }));

    await waitFor(() =>
      expect(api.addBacklogItem).toHaveBeenCalledWith("s1", { title: "House", story_points: 12 }),
    );
    expect(onChanged).toHaveBeenCalled();
    await waitFor(() => expect(screen.getByLabelText("Item title")).toHaveValue(""));
  });

  it("asks for a title before adding", async () => {
    renderEditor();
    fireEvent.click(screen.getByRole("button", { name: "Add item" }));

    expect(await screen.findByText("Enter the item title")).toBeInTheDocument();
    expect(api.addBacklogItem).not.toHaveBeenCalled();
  });

  it("changes an estimate and moves an item up by swapping priorities", async () => {
    renderEditor();
    fireEvent.change(screen.getByRole("combobox", { name: "Story points of Bridge" }), {
      target: { value: "5" },
    });
    await waitFor(() =>
      expect(api.updateBacklogItem).toHaveBeenCalledWith("s1", "b2", { story_points: 5 }),
    );

    vi.mocked(api.updateBacklogItem).mockClear();
    expect(screen.getByRole("button", { name: "Move Tower up" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Move Bridge up" }));
    await waitFor(() => expect(api.updateBacklogItem).toHaveBeenCalledTimes(2));
    expect(api.updateBacklogItem).toHaveBeenNthCalledWith(1, "s1", "b2", { priority: 1 });
    expect(api.updateBacklogItem).toHaveBeenNthCalledWith(2, "s1", "b1", { priority: 2 });
  });

  it("sends a new estimate chosen with the arrow keys only on Save (V2-05)", async () => {
    renderEditor();
    const select = screen.getByRole("combobox", { name: "Story points of Bridge" });
    fireEvent.keyDown(select, { key: "ArrowUp" });
    fireEvent.change(select, { target: { value: "7" } });
    fireEvent.keyDown(select, { key: "ArrowUp" });
    fireEvent.change(select, { target: { value: "6" } });

    expect(api.updateBacklogItem).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Save the story points of Bridge" }));

    await waitFor(() =>
      expect(api.updateBacklogItem).toHaveBeenCalledWith("s1", "b2", { story_points: 6 }),
    );
    expect(api.updateBacklogItem).toHaveBeenCalledTimes(1);
  });

  it("shows why an item cannot be deleted", async () => {
    vi.mocked(api.deleteBacklogItem).mockRejectedValue(
      new ApiError(409, "conflict", "An item that was in a sprint stays in the backlog"),
    );
    renderEditor();
    fireEvent.click(screen.getByRole("button", { name: "Delete Tower" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "An item that was in a sprint stays in the backlog",
    );
  });

  it("is read-only outside the lobby and planning", () => {
    renderEditor(false);

    expect(screen.queryByLabelText("Item title")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Move/ })).not.toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "Bridge" })).toBeInTheDocument();
  });

  it("names where an item is", () => {
    expect(itemStatus(backlogItem(), TEAMS)).toBe("Open");
    expect(itemStatus(backlogItem({ status: "planned", team_id: "t1", sprint: 1 }), TEAMS)).toBe(
      "In the sprint of Builders",
    );
    expect(itemStatus(backlogItem({ status: "accepted", team_id: "t1", sprint: 2 }), TEAMS)).toBe(
      "Accepted (Builders, sprint 2)",
    );
  });
});
