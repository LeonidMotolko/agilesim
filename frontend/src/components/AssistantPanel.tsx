import { useCallback, useState, type FormEvent } from "react";

import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type {
  ChatMessage,
  EventProposal,
  RetroDraft,
  SessionStatus,
  Team,
  ToolUse,
} from "../types/api";
import { asApiError, describeError } from "../utils/errors";
import { LoadingState } from "./LoadingState";

/** Same text as DAY_SUMMARY_TEMPLATE in backend/agilesim/assistant/prompts.py. */
export const DAY_SUMMARY_PROMPT =
  "Give me a short summary of the current day: for each team the cards done, the money, the " +
  "cards in progress per stage against the WIP limits, and blocked cards. End with one thing I " +
  "should point out to the teams.";

const MAX_MESSAGE = 1000;
/** Same as MAX_HISTORY in backend/agilesim/schemas/assistant.py. */
export const HISTORY_SENT = 12;

const TOOL_LABELS: Record<string, string> = {
  get_game_overview: "read the session",
  get_team_metrics: "read team numbers",
  get_card_flow: "read card flow",
  search_rules: "searched the rules",
  propose_event: "proposed an event",
};

/** The server's own words for the assistant's errors; the usual texts for everything else. */
export function assistantErrorText(error: unknown): string {
  const apiError = asApiError(error);
  if (
    apiError.code.startsWith("assistant_") ||
    apiError.code === "too_many_requests" ||
    apiError.code === "conflict"
  ) {
    return apiError.message;
  }
  return describeError(error);
}

/** Shows **bold** as bold; everything else stays plain text (no HTML is injected). */
export function RichText({ text }: { text: string }) {
  const parts = text.split(/\*\*(.+?)\*\*/g);
  return (
    <>
      {parts.map((part, index) => (index % 2 === 1 ? <strong key={index}>{part}</strong> : part))}
    </>
  );
}

interface Turn extends ChatMessage {
  tools?: ToolUse[];
}

function ToolChips({ tools }: { tools: ToolUse[] }) {
  if (tools.length === 0) {
    return null;
  }
  return (
    <ul className="tool-chips" aria-label="Tools the assistant used">
      {tools.map((tool, index) => (
        <li key={`${tool.name}-${index}`} className={tool.is_error ? "tool-error" : undefined}>
          {TOOL_LABELS[tool.name] ?? tool.name}
          {typeof tool.arguments.team === "string" ? `: ${tool.arguments.team}` : ""}
        </li>
      ))}
    </ul>
  );
}

function Problem({ error }: { error: unknown }) {
  if (error === null || error === undefined) {
    return null;
  }
  return (
    <p className="banner banner-error" role="alert">
      {assistantErrorText(error)}
    </p>
  );
}

function Chat({ sessionId }: { sessionId: string }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [message, setMessage] = useState("");
  const action = useAction();

  const send = async (text: string) => {
    const question = text.trim();
    if (question === "" || question.length > MAX_MESSAGE) {
      return;
    }
    // The server reads only the last turns; sending all of them would hit its size limit
    // after a long conversation.
    const history: ChatMessage[] = turns
      .slice(-HISTORY_SENT)
      .map(({ role, content }) => ({ role, content }));
    setTurns((current) => [...current, { role: "user", content: question }]);
    setMessage("");
    const reply = await action.run(() =>
      api.assistantChat(sessionId, { message: question, history }),
    );
    if (reply === undefined) {
      // Keep the conversation consistent: the unanswered question is taken back.
      setTurns((current) => current.slice(0, -1));
      setMessage(question);
      return;
    }
    setTurns((current) => [
      ...current,
      { role: "assistant", content: reply.reply, tools: reply.tools_used },
    ]);
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void send(message);
  };

  return (
    <div className="assistant-chat">
      {turns.length === 0 ? (
        <p className="card-meta">
          Ask about the rules, how a team is doing, or ask for an event idea. The assistant reads
          the game data; it cannot change the boards.
        </p>
      ) : null}
      <ol className="chat-log" aria-live="polite">
        {turns.map((turn, index) => (
          <li key={index} className={`chat-turn chat-${turn.role}`}>
            <span className="chat-who">{turn.role === "user" ? "You" : "Assistant"}</span>
            <p>
              <RichText text={turn.content} />
            </p>
            {turn.tools !== undefined ? <ToolChips tools={turn.tools} /> : null}
          </li>
        ))}
      </ol>
      {action.busy ? <LoadingState label="The assistant is thinking…" /> : null}
      <Problem error={action.error} />
      <form onSubmit={handleSubmit} className="chat-form" noValidate>
        <label htmlFor="assistant-message">Message to the assistant</label>
        <textarea
          id="assistant-message"
          rows={2}
          maxLength={MAX_MESSAGE}
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          placeholder="For example: Which team should limit its work in progress?"
        />
        <div className="card-actions">
          <button type="submit" disabled={action.busy || message.trim() === ""}>
            Send
          </button>
          <button
            type="button"
            className="secondary"
            disabled={action.busy}
            onClick={() => void send(DAY_SUMMARY_PROMPT)}
          >
            Summary of the day
          </button>
        </div>
      </form>
    </div>
  );
}

function EventIdea({ sessionId }: { sessionId: string }) {
  const [hint, setHint] = useState("");
  const [proposal, setProposal] = useState<EventProposal | null>(null);
  const action = useAction();

  const propose = async () => {
    const result = await action.run(() => api.proposeEvent(sessionId, hint.trim()));
    if (result !== undefined) {
      setProposal(result);
    }
  };

  return (
    <div className="assistant-block">
      <h3>Event of the day</h3>
      <label htmlFor="assistant-hint">Your wish (optional)</label>
      <input
        id="assistant-hint"
        maxLength={300}
        value={hint}
        onChange={(event) => setHint(event.target.value)}
        placeholder="For example: something about testing"
      />
      <button type="button" disabled={action.busy} onClick={() => void propose()}>
        Propose an event
      </button>
      {action.busy ? <LoadingState label="Writing an event…" /> : null}
      <Problem error={action.error} />
      {proposal !== null ? (
        <div className="assistant-result">
          <strong>{proposal.event.title}</strong>
          <p>{proposal.event.description}</p>
          <p className="card-meta">Why: {proposal.reason}</p>
          <p className="card-meta">Waiting in Events as proposed: apply it there or dismiss it.</p>
        </div>
      ) : null}
    </div>
  );
}

function Retro({ sessionId, teams }: { sessionId: string; teams: Team[] }) {
  const [teamId, setTeamId] = useState("");
  const [draft, setDraft] = useState<RetroDraft | null>(null);
  const [review, setReview] = useState<"approved" | "rejected" | null>(null);
  const action = useAction();
  const chosen = teamId || (teams[0]?.id ?? "");

  const generate = async () => {
    const result = await action.run(() => api.retroDraft(sessionId, chosen));
    if (result !== undefined) {
      setDraft(result);
      setReview(null);
    }
  };

  const decide = async (approve: boolean) => {
    if (draft === null) {
      return;
    }
    const result = await action.run(() => api.reviewDraft(sessionId, draft.draft_id, approve));
    if (result !== undefined && result.status !== "draft") {
      setReview(result.status);
    }
  };

  const lists: [string, string[]][] =
    draft === null
      ? []
      : [
          ["What went well", draft.content.went_well],
          ["What to improve", draft.content.to_improve],
          ["Experiments for next time", draft.content.experiments],
        ];

  return (
    <div className="assistant-block">
      <h3>Retrospective draft</h3>
      <label htmlFor="assistant-team">Team</label>
      <select
        id="assistant-team"
        value={chosen}
        onChange={(event) => setTeamId(event.target.value)}
      >
        {teams.map((team) => (
          <option key={team.id} value={team.id}>
            {team.name}
          </option>
        ))}
      </select>
      <button type="button" disabled={action.busy || chosen === ""} onClick={() => void generate()}>
        Draft feedback
      </button>
      {action.busy ? <LoadingState label="Reading the game data…" /> : null}
      <Problem error={action.error} />
      {draft !== null ? (
        <article className="assistant-result">
          <p className="card-meta">{draft.team_name}</p>
          <p>{draft.content.summary}</p>
          {lists.map(([title, items]) =>
            items.length > 0 ? (
              <div key={title}>
                <h4>{title}</h4>
                <ul>
                  {items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            ) : null,
          )}
          {draft.verified ? (
            <p className="badge badge-ok">No mismatch found in the numbers</p>
          ) : (
            <p className="banner" role="status">
              Check before using: these numbers do not match the game data:{" "}
              {draft.unverified_numbers.join(", ")}
            </p>
          )}
          {review === null ? (
            <div className="card-actions">
              <button type="button" disabled={action.busy} onClick={() => void decide(true)}>
                Approve
              </button>
              <button
                type="button"
                className="secondary"
                disabled={action.busy}
                onClick={() => void decide(false)}
              >
                Reject
              </button>
            </div>
          ) : (
            <p className={`badge badge-${review === "approved" ? "applied" : "dismissed"}`}>
              Draft {review}
            </p>
          )}
        </article>
      ) : null}
    </div>
  );
}

export function AssistantPanel({
  sessionId,
  status,
  teams,
}: {
  sessionId: string;
  status: SessionStatus;
  teams: Team[];
}) {
  const load = useCallback((signal: AbortSignal) => api.assistantStatus(signal), []);
  const assistant = useAsync(load);

  return (
    <section className="panel assistant" aria-labelledby="assistant-title">
      <h2 id="assistant-title">AI assistant</h2>
      {assistant.data === null && assistant.error === null ? (
        <LoadingState label="Checking the assistant…" />
      ) : null}
      <Problem error={assistant.error} />
      {assistant.data !== null && !assistant.data.enabled ? (
        <p className="card-meta">
          The AI assistant is switched off on this server. The game works without it.
        </p>
      ) : null}
      {assistant.data?.enabled ? (
        <div className="assistant-grid">
          <Chat sessionId={sessionId} />
          <div>
            {status === "running" ? <EventIdea sessionId={sessionId} /> : null}
            {status !== "lobby" && teams.length > 0 ? (
              <Retro sessionId={sessionId} teams={teams} />
            ) : null}
            <p className="card-meta">
              Drafts are suggestions: you decide what the teams see. Models:{" "}
              {assistant.data.chat_model}, {assistant.data.fast_model}.
            </p>
          </div>
        </div>
      ) : null}
    </section>
  );
}
