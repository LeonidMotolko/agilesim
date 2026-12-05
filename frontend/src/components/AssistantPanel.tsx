import { useCallback, useState, type FormEvent } from "react";

import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type {
  ChatMessage,
  EventProposal,
  GameEvent,
  RetroContent,
  RetroDraft,
  SessionStatus,
  Team,
  ToolUse,
} from "../types/api";
import { asApiError, describeError } from "../utils/errors";
import { LoadingState } from "./LoadingState";

/** A ready question; like typed text, it is sent only with the AI opt-in on (US-23). */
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

function Chat({ sessionId, allowed }: { sessionId: string; allowed: boolean }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [message, setMessage] = useState("");
  const action = useAction();

  const send = async (text: string) => {
    const question = text.trim();
    if (!allowed || question === "" || question.length > MAX_MESSAGE) {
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
          Ask about the rules or how a team is doing. The assistant reads the game data; it cannot
          change the boards or create events.
        </p>
      ) : null}
      {!allowed ? (
        <p className="banner" id="assistant-chat-off" role="status">
          The chat is off: switch on “Send my typed text to the AI” above. Without it nothing you
          type leaves AgileSim.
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
          disabled={!allowed}
          aria-describedby={allowed ? undefined : "assistant-chat-off"}
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          placeholder="For example: Which team should limit its work in progress?"
        />
        <div className="card-actions">
          <button type="submit" disabled={!allowed || action.busy || message.trim() === ""}>
            Send
          </button>
          <button
            type="button"
            className="secondary"
            disabled={!allowed || action.busy}
            onClick={() => void send(DAY_SUMMARY_PROMPT)}
          >
            Summary of the day
          </button>
        </div>
      </form>
    </div>
  );
}

const ACTION_TEXT: Record<string, string> = {
  pull_cards: "every team pulls more cards",
  block_top_card: "blocks the best card in Development",
  emergency_card: "adds the emergency card",
  dev_roll_bonus: "teams may refactor (Development bonus)",
};

/**
 * US-24: the AI words today's scheduled event. Its effect stays the scenario's; the facilitator
 * edits the text, approves or rejects it, and then applies the event in the Events panel.
 */
function EventIdea({
  sessionId,
  event,
  hintAllowed,
  onApproved,
}: {
  sessionId: string;
  event: GameEvent;
  hintAllowed: boolean;
  onApproved: () => void;
}) {
  const [hint, setHint] = useState("");
  const [proposal, setProposal] = useState<EventProposal | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [review, setReview] = useState<"approved" | "rejected" | null>(null);
  const action = useAction();

  const propose = async () => {
    // The wish is typed text: it goes to the AI only with the opt-in on.
    const result = await action.run(() =>
      api.proposeEvent(sessionId, hintAllowed ? hint.trim() : ""),
    );
    if (result !== undefined) {
      setProposal(result);
      setTitle(result.title);
      setDescription(result.description);
      setReview(null);
    }
  };

  const decide = async (approve: boolean) => {
    if (proposal === null) {
      return;
    }
    const body = approve
      ? { approve, title: title.trim(), description: description.trim() }
      : { approve };
    const result = await action.run(() => api.reviewDraft(sessionId, proposal.draft_id, body));
    if (result !== undefined && result.status !== "draft") {
      setReview(result.status);
      if (result.status === "approved") {
        onApproved();
      }
    }
  };

  const editable = proposal !== null && review === null;

  return (
    <div className="assistant-block">
      <h3>Event of the day</h3>
      <p className="card-meta">
        Today: <strong>{event.title}</strong>. The AI can word it for your group; what the event
        does stays the same.
      </p>
      <label htmlFor="assistant-hint">Your wish (optional)</label>
      <input
        id="assistant-hint"
        maxLength={300}
        value={hint}
        disabled={!hintAllowed}
        onChange={(change) => setHint(change.target.value)}
        placeholder={
          hintAllowed ? "For example: something about testing" : "Needs the AI opt-in above"
        }
      />
      <button type="button" disabled={action.busy} onClick={() => void propose()}>
        Propose event text
      </button>
      {action.busy ? <LoadingState label="Writing the event…" /> : null}
      <Problem error={action.error} />
      {proposal !== null ? (
        <div className="assistant-result">
          <label htmlFor="proposal-title">Title</label>
          <input
            id="proposal-title"
            maxLength={120}
            value={title}
            disabled={!editable}
            onChange={(change) => setTitle(change.target.value)}
          />
          <label htmlFor="proposal-description">What happens</label>
          <textarea
            id="proposal-description"
            rows={3}
            maxLength={2000}
            value={description}
            disabled={!editable}
            onChange={(change) => setDescription(change.target.value)}
          />
          <p className="card-meta">Action: {ACTION_TEXT[proposal.action] ?? proposal.action}</p>
          {proposal.affected.length > 0 ? (
            <ul className="affected" aria-label="Cards the event affects">
              {proposal.affected.map((team) => (
                <li key={team.team_id}>
                  {team.team_name}:{" "}
                  {team.cards.length > 0
                    ? team.cards.map((number) => `ID-${number}`).join(", ")
                    : "no card"}
                </li>
              ))}
            </ul>
          ) : null}
          <p className="card-meta">Why: {proposal.reason}</p>
          {review === null ? (
            <div className="card-actions">
              <button
                type="button"
                disabled={action.busy || title.trim() === "" || description.trim() === ""}
                onClick={() => void decide(true)}
              >
                Approve the text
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
            <p className="card-meta" role="status">
              {review === "approved"
                ? "Approved: the event has the new text. Apply it in Events."
                : "Rejected: the event keeps its text."}
            </p>
          )}
        </div>
      ) : null}
    </div>
  );
}

const MAX_ITEMS: Record<"went_well" | "to_improve" | "experiments", number> = {
  went_well: 4,
  to_improve: 4,
  experiments: 3,
};

/** One item per line; empty lines are dropped. */
export function linesOf(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line !== "");
}

interface RetroForm {
  summary: string;
  went_well: string;
  to_improve: string;
  experiments: string;
}

function formOf(content: RetroContent): RetroForm {
  return {
    summary: content.summary,
    went_well: content.went_well.join("\n"),
    to_improve: content.to_improve.join("\n"),
    experiments: content.experiments.join("\n"),
  };
}

function contentOf(form: RetroForm): RetroContent {
  return {
    summary: form.summary.trim(),
    went_well: linesOf(form.went_well),
    to_improve: linesOf(form.to_improve),
    experiments: linesOf(form.experiments),
  };
}

/**
 * US-23: a retrospective draft for one team. Without the AI (or when it is late, fails or gets
 * a number wrong) the server fills a template from the metrics. The facilitator edits it and
 * approves it; the team then sees it on its page. Edited numbers are checked again.
 */
function Retro({ sessionId, teams }: { sessionId: string; teams: Team[] }) {
  const [teamId, setTeamId] = useState("");
  const [draft, setDraft] = useState<RetroDraft | null>(null);
  const [form, setForm] = useState<RetroForm | null>(null);
  const [review, setReview] = useState<"approved" | "rejected" | null>(null);
  const action = useAction();
  const chosen = teamId || (teams[0]?.id ?? "");

  const generate = async () => {
    const result = await action.run(() => api.retroDraft(sessionId, chosen));
    if (result !== undefined) {
      setDraft(result);
      setForm(formOf(result.content));
      setReview(null);
    }
  };

  const decide = async (approve: boolean) => {
    if (draft === null || form === null) {
      return;
    }
    const edited = contentOf(form);
    // The edited text goes along only when it changed; the server checks its numbers again.
    const changed = JSON.stringify(edited) !== JSON.stringify(draft.content);
    const body = approve && changed ? { approve, content: edited } : { approve };
    const result = await action.run(() => api.reviewDraft(sessionId, draft.draft_id, body));
    if (result !== undefined && result.status !== "draft") {
      setReview(result.status);
    }
  };

  const fields: { key: keyof typeof MAX_ITEMS; label: string }[] = [
    { key: "went_well", label: "What went well" },
    { key: "to_improve", label: "What to improve" },
    { key: "experiments", label: "Experiments for next time" },
  ];
  const editable = review === null;
  const tooMany =
    form !== null && fields.some(({ key }) => linesOf(form[key]).length > MAX_ITEMS[key]);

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
      {draft !== null && form !== null ? (
        <article className="assistant-result">
          <p className="card-meta">{draft.team_name}</p>
          {draft.source === "template" ? (
            <p className="banner" role="status">
              <strong>Template text</strong> filled from the game data
              {draft.fallback_reason !== null ? `: ${draft.fallback_reason}` : ""}.
            </p>
          ) : null}
          <label htmlFor="retro-summary">Summary</label>
          <textarea
            id="retro-summary"
            rows={3}
            maxLength={600}
            value={form.summary}
            disabled={!editable}
            onChange={(event) => setForm({ ...form, summary: event.target.value })}
          />
          {fields.map(({ key, label }) => (
            <div key={key}>
              <label htmlFor={`retro-${key}`}>
                {label} (one per line, at most {MAX_ITEMS[key]})
              </label>
              <textarea
                id={`retro-${key}`}
                rows={3}
                value={form[key]}
                disabled={!editable}
                onChange={(event) => setForm({ ...form, [key]: event.target.value })}
              />
            </div>
          ))}
          {draft.source === "ai" && draft.verified ? (
            <p className="badge badge-ok">No mismatch found in the numbers</p>
          ) : null}
          {draft.source === "ai" && !draft.verified ? (
            <p className="banner" role="status">
              Check before using: these numbers do not match the game data:{" "}
              {draft.unverified_numbers.join(", ")}
            </p>
          ) : null}
          {review === null ? (
            <div className="card-actions">
              <button
                type="button"
                disabled={action.busy || form.summary.trim() === "" || tooMany}
                onClick={() => void decide(true)}
              >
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
              {review === "approved" ? ": the team sees it now" : ""}
            </p>
          )}
        </article>
      ) : null}
    </div>
  );
}

/** The AI opt-in of the session (US-23 AC1): typed text goes to the AI only when it is on. */
function FreeTextSwitch({
  sessionId,
  checked,
  onChanged,
}: {
  sessionId: string;
  checked: boolean;
  onChanged: () => void;
}) {
  const action = useAction();
  const toggle = async (next: boolean) => {
    const result = await action.run(() => api.updateSettings(sessionId, { ai_free_text: next }));
    if (result !== undefined) {
      onChanged();
    }
  };
  return (
    <div className="assistant-optin">
      <label className="choice">
        <input
          type="checkbox"
          checked={checked}
          disabled={action.busy}
          onChange={(event) => void toggle(event.target.checked)}
        />
        Send my typed text to the AI
      </label>
      <p className="card-meta">
        Off: only game numbers go to the AI service, never what you type. Do not type the
        players&apos; names.
      </p>
      <Problem error={action.error} />
    </div>
  );
}

export function AssistantPanel({
  sessionId,
  status,
  teams,
  aiFreeText,
  scheduledEvent,
  onSessionChanged,
}: {
  sessionId: string;
  status: SessionStatus;
  teams: Team[];
  /** The AI opt-in of the session (SessionOut.ai_free_text). */
  aiFreeText: boolean;
  /** Today's scheduled event while it still waits, or null (US-24). */
  scheduledEvent: GameEvent | null;
  /** The session or its events changed (opt-in switched, event text approved). */
  onSessionChanged: () => void;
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
        <>
          <p className="card-meta">
            The AI assistant is switched off on this server. The game works without it; the
            retrospective draft is then a template filled from the game data.
          </p>
          {status !== "lobby" && teams.length > 0 ? (
            <Retro sessionId={sessionId} teams={teams} />
          ) : null}
        </>
      ) : null}
      {assistant.data?.enabled ? (
        <>
          <FreeTextSwitch sessionId={sessionId} checked={aiFreeText} onChanged={onSessionChanged} />
          <div className="assistant-grid">
            <Chat sessionId={sessionId} allowed={aiFreeText} />
            <div>
              {status === "running" && scheduledEvent !== null ? (
                <EventIdea
                  key={scheduledEvent.id}
                  sessionId={sessionId}
                  event={scheduledEvent}
                  hintAllowed={aiFreeText}
                  onApproved={onSessionChanged}
                />
              ) : null}
              {status !== "lobby" && teams.length > 0 ? (
                <Retro sessionId={sessionId} teams={teams} />
              ) : null}
              <p className="card-meta">
                Drafts are suggestions: you decide what the teams see. Models:{" "}
                {assistant.data.chat_model}, {assistant.data.fast_model}.
              </p>
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}
