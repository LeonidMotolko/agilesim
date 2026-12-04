import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import type { AssistantStatus, RetroDraft } from "../types/api";
import {
  AssistantPanel,
  DAY_SUMMARY_PROMPT,
  HISTORY_SENT,
  RichText,
  assistantErrorText,
} from "./AssistantPanel";

vi.mock("../services/api", () => ({
  api: {
    assistantStatus: vi.fn(),
    assistantChat: vi.fn(),
    proposeEvent: vi.fn(),
    retroDraft: vi.fn(),
    reviewDraft: vi.fn(),
  },
}));

const ENABLED: AssistantStatus = {
  enabled: true,
  chat_model: "claude-sonnet-5-5",
  fast_model: "claude-haiku-5-5",
  tools: ["get_team_metrics", "search_rules"],
};

const TEAMS = [
  { id: "t1", session_id: "s1", name: "Rockets" },
  { id: "t2", session_id: "s1", name: "Comets" },
];

const DRAFT: RetroDraft = {
  draft_id: "d1",
  team_id: "t2",
  team_name: "Comets",
  content: {
    summary: "Comets finished 3 cards.",
    went_well: ["Card 104 went through without waiting."],
    to_improve: ["Too many cards in Analysis."],
    experiments: ["Keep Analysis at 2 cards."],
  },
  verified: false,
  unverified_numbers: [42],
  model: "claude-sonnet-5-5",
};

function renderPanel(status: "lobby" | "running" | "finished" = "running") {
  return render(<AssistantPanel sessionId="s1" status={status} teams={TEAMS} />);
}

describe("AssistantPanel", () => {
  beforeEach(() => {
    vi.mocked(api.assistantStatus).mockReset().mockResolvedValue(ENABLED);
    vi.mocked(api.assistantChat).mockReset();
    vi.mocked(api.proposeEvent).mockReset();
    vi.mocked(api.retroDraft).mockReset();
    vi.mocked(api.reviewDraft).mockReset();
  });

  it("says that the assistant is off when the server has no key", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue({
      enabled: false,
      chat_model: null,
      fast_model: null,
      tools: [],
    });
    renderPanel();

    expect(await screen.findByText(/switched off on this server/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Message to the assistant")).not.toBeInTheDocument();
  });

  it("sends a question with the history and shows the answer and the tools used", async () => {
    vi.mocked(api.assistantChat)
      .mockResolvedValueOnce({
        reply: "Rockets have 2 cards done.",
        tools_used: [{ name: "get_team_metrics", arguments: { team: "Rockets" }, is_error: false }],
        created_events: [],
        model: "claude-sonnet-5-5",
        input_tokens: 500,
        output_tokens: 40,
      })
      .mockResolvedValueOnce({
        reply: "Here is the day.",
        tools_used: [],
        created_events: [],
        model: "claude-sonnet-5-5",
        input_tokens: 600,
        output_tokens: 80,
      });
    renderPanel();

    const box = await screen.findByLabelText("Message to the assistant");
    fireEvent.change(box, { target: { value: "How are the Rockets?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText("Rockets have 2 cards done.")).toBeInTheDocument();
    expect(screen.getByText("read team numbers: Rockets")).toBeInTheDocument();
    expect(api.assistantChat).toHaveBeenCalledWith("s1", {
      message: "How are the Rockets?",
      history: [],
    });

    fireEvent.click(screen.getByRole("button", { name: "Summary of the day" }));
    expect(await screen.findByText("Here is the day.")).toBeInTheDocument();
    expect(api.assistantChat).toHaveBeenLastCalledWith("s1", {
      message: DAY_SUMMARY_PROMPT,
      history: [
        { role: "user", content: "How are the Rockets?" },
        { role: "assistant", content: "Rockets have 2 cards done." },
      ],
    });
  });

  it("sends only the last turns of a long conversation", async () => {
    vi.mocked(api.assistantChat).mockImplementation(async (_id, body) => ({
      reply: `answer to ${body.message}`,
      tools_used: [],
      created_events: [],
      model: "claude-sonnet-5-5",
      input_tokens: 1,
      output_tokens: 1,
    }));
    renderPanel();
    const box = await screen.findByLabelText("Message to the assistant");

    for (let index = 1; index <= 8; index += 1) {
      fireEvent.change(box, { target: { value: `question ${index}` } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      expect(await screen.findByText(`answer to question ${index}`)).toBeInTheDocument();
    }

    const last = vi.mocked(api.assistantChat).mock.calls.at(-1)?.[1];
    expect(last?.history).toHaveLength(HISTORY_SENT);
    expect(last?.history[0]).toEqual({ role: "user", content: "question 2" });
  });

  it("gives the question back and shows the server's reason when the model fails", async () => {
    vi.mocked(api.assistantChat).mockRejectedValue(
      new ApiError(503, "assistant_unavailable", "The AI service is busy, try again in a moment"),
    );
    renderPanel();

    const box = await screen.findByLabelText("Message to the assistant");
    fireEvent.change(box, { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The AI service is busy");
    expect(box).toHaveValue("Hello");
  });

  it("proposes an event that waits in the Events panel", async () => {
    vi.mocked(api.proposeEvent).mockResolvedValue({
      event: {
        id: "e1",
        day: 3,
        title: "Investor call",
        description: "Finish one card before lunch.",
        source: "ai",
        status: "proposed",
        effect: null,
        effect_amount: null,
        applied_at: null,
      },
      reason: "Five cards are in Analysis.",
      draft_id: "d0",
      model: "claude-haiku-5-5",
    });
    renderPanel();

    fireEvent.change(await screen.findByLabelText("Your wish (optional)"), {
      target: { value: "about focus" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Propose an event" }));

    expect(await screen.findByText("Investor call")).toBeInTheDocument();
    expect(screen.getByText("Why: Five cards are in Analysis.")).toBeInTheDocument();
    expect(api.proposeEvent).toHaveBeenCalledWith("s1", "about focus");
  });

  it("drafts retrospective feedback, warns about unchecked numbers and records the review", async () => {
    vi.mocked(api.retroDraft).mockResolvedValue(DRAFT);
    vi.mocked(api.reviewDraft).mockResolvedValue({
      id: "d1",
      kind: "retro_feedback",
      team_id: "t2",
      content: "{}",
      model: "claude-sonnet-5-5",
      status: "approved",
      created_at: "2026-12-03T10:00:00Z",
      reviewed_at: "2026-12-03T10:01:00Z",
    });
    renderPanel("finished");

    fireEvent.change(await screen.findByLabelText("Team"), { target: { value: "t2" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft feedback" }));

    expect(await screen.findByText("Comets finished 3 cards.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("42");
    expect(api.retroDraft).toHaveBeenCalledWith("s1", "t2");

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.getByText("Draft approved")).toBeInTheDocument());
    expect(api.reviewDraft).toHaveBeenCalledWith("s1", "d1", true);
  });

  it("does not offer events or retrospectives before the game starts", async () => {
    renderPanel("lobby");

    expect(await screen.findByLabelText("Message to the assistant")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Propose an event" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Draft feedback" })).not.toBeInTheDocument();
  });
});

describe("assistantErrorText", () => {
  it("uses the server's message for assistant errors and the usual text otherwise", () => {
    expect(assistantErrorText(new ApiError(429, "too_many_requests", "Wait 30 seconds"))).toBe(
      "Wait 30 seconds",
    );
    expect(assistantErrorText(new ApiError(500, "internal_error", "boom"))).toBe(
      "Something went wrong on the server. Please try again in a moment.",
    );
  });
});

describe("RichText", () => {
  it("shows **bold** as bold and keeps markup out of the text", () => {
    const { container } = render(<RichText text={"**Why:** 7 cards <b>in</b> Analysis"} />);

    expect(container.querySelector("strong")).toHaveTextContent("Why:");
    expect(container).toHaveTextContent("Why: 7 cards <b>in</b> Analysis");
    expect(container.querySelector("b")).toBeNull();
  });
});
