import { render, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { TeamFeedback } from "../types/api";
import { FeedbackBlocks, clockTime, feedbackLabel, newestFirst } from "./FeedbackList";

function item(overrides: Partial<TeamFeedback> = {}): TeamFeedback {
  return {
    draft_id: "d1",
    number: 1,
    team_day: 4,
    created_at: "2026-12-13T09:00:00Z",
    approved_at: "2026-12-13T09:05:00Z",
    content: { summary: "Summary 1", went_well: ["Fast"], to_improve: [], experiments: [] },
    ...overrides,
  };
}

/** The local clock time of an ISO moment, as the label shows it (the test runs in any zone). */
function local(iso: string): string {
  const date = new Date(iso);
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

describe("feedbackLabel", () => {
  it("names the feedback, the team's day and the time it was published", () => {
    expect(feedbackLabel(item())).toBe(`Feedback 1 · day 4 · ${local("2026-12-13T09:05:00Z")}`);
  });

  it("leaves out a day it does not know and falls back to the draft's time", () => {
    expect(feedbackLabel(item({ team_day: null, approved_at: null, number: 3 }))).toBe(
      `Feedback 3 · ${local("2026-12-13T09:00:00Z")}`,
    );
  });

  it("writes the time with 24 hours and drops a broken one", () => {
    expect(clockTime("not a date")).toBe("");
    expect(clockTime("2026-12-13T09:05:00Z")).toMatch(/^\d{2}:\d{2}$/);
  });
});

describe("FeedbackBlocks", () => {
  it("orders the newest first, opens only it and names the lists one level down", () => {
    const items = newestFirst([item(), item({ draft_id: "d2", number: 2 })]);
    expect(items.map((entry) => entry.number)).toEqual([2, 1]);

    const { container } = render(
      <FeedbackBlocks
        items={[
          item(),
          item({
            draft_id: "d2",
            number: 2,
            content: { summary: "Summary 2", went_well: ["Calm"], to_improve: [], experiments: [] },
          }),
        ]}
        level={3}
      />,
    );

    const blocks = container.querySelectorAll("details");
    expect(blocks[0]).toHaveAttribute("open");
    expect(blocks[0]).toHaveTextContent("Summary 2");
    expect(blocks[0]).toHaveTextContent("Latest");
    expect(blocks[1]).not.toHaveAttribute("open");
    expect(
      within(blocks[0] as HTMLElement).getByRole("heading", { level: 3, name: "What went well" }),
    ).toBeInTheDocument();
  });
});
