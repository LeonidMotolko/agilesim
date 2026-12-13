import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import type { AiDraft, AssistantStatus, RetroDraft } from "../types/api";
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
    retroDraft: vi.fn(),
    reviewDraft: vi.fn(),
    updateSettings: vi.fn(),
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
  source: "ai",
  fallback_reason: null,
};

function reviewed(status: "approved" | "rejected", kind: AiDraft["kind"] = "retro_feedback") {
  return {
    id: "d1",
    kind,
    team_id: "t2",
    content: "{}",
    model: "claude-sonnet-5-5",
    status,
    created_at: "2026-12-03T10:00:00Z",
    reviewed_at: "2026-12-03T10:01:00Z",
  } satisfies AiDraft;
}

function renderPanel(
  status: "lobby" | "running" | "finished" = "running",
  {
    aiFreeText = true,
    onSessionChanged = vi.fn(),
    onFeedbackPublished = vi.fn(),
  }: {
    aiFreeText?: boolean;
    onSessionChanged?: () => void;
    onFeedbackPublished?: () => void;
  } = {},
) {
  return render(
    <AssistantPanel
      sessionId="s1"
      status={status}
      teams={TEAMS}
      aiFreeText={aiFreeText}
      onSessionChanged={onSessionChanged}
      onFeedbackPublished={onFeedbackPublished}
    />,
  );
}

describe("AssistantPanel", () => {
  beforeEach(() => {
    vi.mocked(api.assistantStatus).mockReset().mockResolvedValue(ENABLED);
    vi.mocked(api.assistantChat).mockReset();
    vi.mocked(api.retroDraft).mockReset();
    vi.mocked(api.reviewDraft).mockReset();
    vi.mocked(api.updateSettings).mockReset();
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

  it("points to the Events panel for event proposals while the game runs (US-24)", async () => {
    renderPanel("running");

    expect(
      await screen.findByText("The AI proposes events in the Events panel."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Propose/ })).not.toBeInTheDocument();
  });

  it("keeps the chat off until the facilitator opts in to send typed text (US-23)", async () => {
    const onSessionChanged = vi.fn();
    vi.mocked(api.updateSettings).mockResolvedValue({} as never);
    renderPanel("running", { aiFreeText: false, onSessionChanged });

    expect(await screen.findByLabelText("Message to the assistant")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Summary of the day" })).toBeDisabled();
    const optIn = screen.getByRole("checkbox", { name: "Send my typed text to the AI" });
    expect(optIn).not.toBeChecked();
    fireEvent.click(optIn);

    await waitFor(() => expect(onSessionChanged).toHaveBeenCalled());
    expect(api.updateSettings).toHaveBeenCalledWith("s1", { ai_free_text: true });
    expect(api.assistantChat).not.toHaveBeenCalled();
  });

  it("drafts retrospective feedback, warns about unchecked numbers and records the review", async () => {
    vi.mocked(api.retroDraft).mockResolvedValue(DRAFT);
    vi.mocked(api.reviewDraft).mockResolvedValue(reviewed("approved"));
    const onFeedbackPublished = vi.fn();
    renderPanel("finished", { onFeedbackPublished });

    fireEvent.change(await screen.findByLabelText("Team"), { target: { value: "t2" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft feedback" }));

    expect(await screen.findByLabelText("Summary")).toHaveValue("Comets finished 3 cards.");
    expect(screen.getByRole("status")).toHaveTextContent("42");
    expect(api.retroDraft).toHaveBeenCalledWith("s1", "t2");

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.getByText(/Draft approved/)).toBeInTheDocument());
    // Not edited: the draft is approved as it is.
    expect(api.reviewDraft).toHaveBeenCalledWith("s1", "d1", { approve: true });
    // The published history next to the tool reloads at once.
    expect(onFeedbackPublished).toHaveBeenCalledTimes(1);
  });

  it("sends the edited retrospective and shows why edited numbers were refused", async () => {
    vi.mocked(api.retroDraft).mockResolvedValue({
      ...DRAFT,
      verified: true,
      unverified_numbers: [],
    });
    vi.mocked(api.reviewDraft).mockRejectedValue(
      new ApiError(422, "rule_violation", "These numbers do not match the game data: 5 cards"),
    );
    renderPanel("finished");

    fireEvent.click(await screen.findByRole("button", { name: "Draft feedback" }));
    fireEvent.change(await screen.findByLabelText("Summary"), {
      target: { value: "Rockets finished 5 cards." },
    });
    fireEvent.change(screen.getByLabelText(/What went well/), {
      target: { value: "Fast flow\n\nGood focus" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("5 cards");
    expect(api.reviewDraft).toHaveBeenCalledWith("s1", "d1", {
      approve: true,
      content: {
        summary: "Rockets finished 5 cards.",
        went_well: ["Fast flow", "Good focus"],
        to_improve: ["Too many cards in Analysis."],
        experiments: ["Keep Analysis at 2 cards."],
      },
    });
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("offers the template retrospective even without the AI on the server", async () => {
    vi.mocked(api.assistantStatus).mockResolvedValue({
      enabled: false,
      chat_model: null,
      fast_model: null,
      tools: [],
    });
    vi.mocked(api.retroDraft).mockResolvedValue({
      ...DRAFT,
      verified: true,
      unverified_numbers: [],
      model: "template",
      source: "template",
      fallback_reason: "The AI assistant is not configured",
    });
    renderPanel("finished");

    fireEvent.click(await screen.findByRole("button", { name: "Draft feedback" }));

    expect(await screen.findByText("Template text")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("The AI assistant is not configured");
    expect(screen.queryByText(/No mismatch found/)).not.toBeInTheDocument();
  });

  it("does not offer retrospectives before the game starts", async () => {
    renderPanel("lobby");

    expect(await screen.findByLabelText("Message to the assistant")).toBeInTheDocument();
    expect(
      screen.queryByText("The AI proposes events in the Events panel."),
    ).not.toBeInTheDocument();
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
