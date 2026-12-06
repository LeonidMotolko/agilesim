import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import { backlogItem, scrumTeam, sprintItem } from "../testing/scrumFixtures";
import { SprintPlanningPanel } from "./SprintPlanningPanel";

vi.mock("../services/api", () => ({ api: { planItem: vi.fn(), unplanItem: vi.fn() } }));

const BACKLOG = [
  backlogItem({ id: "b1", title: "Tower", status: "planned", team_id: "t1", sprint: 1 }),
  backlogItem({ id: "b2", title: "Bridge", story_points: 8, priority: 2 }),
  backlogItem({ id: "b3", title: "Garden", story_points: 2, priority: 3 }),
];
const TEAM = scrumTeam({ capacity: 2, items: [sprintItem({ item_id: "b1", title: "Tower" })] });

function renderPanel(editable = true, onChanged = vi.fn()) {
  render(
    <SprintPlanningPanel
      sprint={1}
      backlog={BACKLOG}
      teams={[TEAM]}
      editable={editable}
      onChanged={onChanged}
    />,
  );
  return onChanged;
}

describe("SprintPlanningPanel (US-29)", () => {
  beforeEach(() => {
    vi.mocked(api.planItem).mockReset().mockResolvedValue(null);
    vi.mocked(api.unplanItem).mockReset().mockResolvedValue(null);
  });

  it("moves the chosen open item into the team's sprint", async () => {
    const onChanged = renderPanel();
    expect(screen.getByText("1 of 2 items, 3 points")).toBeInTheDocument();
    const select = screen.getByLabelText("Backlog item for Builders");
    expect(select).toHaveValue("b2"); // the most important open item first
    fireEvent.change(select, { target: { value: "b3" } });
    fireEvent.click(screen.getByRole("button", { name: "Add to the sprint of Builders" }));

    await waitFor(() => expect(api.planItem).toHaveBeenCalledWith("t1", "b3"));
    expect(onChanged).toHaveBeenCalled();
  });

  it("shows the capacity message of the server", async () => {
    vi.mocked(api.planItem).mockRejectedValue(
      new ApiError(422, "rule_violation", "Capacity 2 reached"),
    );
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Add to the sprint of Builders" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Capacity 2 reached");
  });

  it("takes an item out of the sprint again", async () => {
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Remove Tower from Builders" }));

    await waitFor(() => expect(api.unplanItem).toHaveBeenCalledWith("t1", "b1"));
  });

  it("shows the sprint backlogs read-only while the teams build", () => {
    renderPanel(false);

    expect(screen.getByText("Tower")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
