import { useCallback, useState, type FormEvent } from "react";

import { SAFETY_POLL_MS, WORK_STAGES, stageLabel } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type {
  CustomEffect,
  EventCreate,
  EventEffectProposal,
  GameEvent,
  WorkStage,
} from "../types/api";
import { assistantErrorText } from "./AssistantPanel";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";
import { LoadingState } from "./LoadingState";

// Same ranges as backend/agilesim/rules/events.py.
export const BLOCK_CARDS_MAX = 3;
export const BLOCK_POINTS_MAX = 6;
export const PULL_CARDS_MAX = 5;
export const ROLL_CHANGE_MAX = 3;
/** The AI reads at most this much of the typed text (EventEffectRequest.text). */
const AI_TEXT_MAX = 2000;

/** The effects of an own event, as the form offers them, with what each one does. */
export const EFFECTS: { value: CustomEffect; label: string; hint: string }[] = [
  {
    value: "none",
    label: "No effect",
    hint: "Only informs the teams: nothing changes on the boards.",
  },
  {
    value: "block_top_card",
    label: "Block cards",
    hint: "Blocks the most valuable cards of the stage (in progress or ready) in every team; only points of that stage unblock them.",
  },
  {
    value: "skip_roll",
    label: "No roll for a stage",
    hint: "Today no team can roll the die of the stage.",
  },
  {
    value: "roll_modifier",
    label: "Change a roll",
    hint: "Today every roll of the stage gives more or fewer points (never less than 0).",
  },
  {
    value: "pull_cards",
    label: "Pull cards",
    hint: "The most valuable backlog cards enter Analysis in every team.",
  },
];

/** The "Add your own event" form; numbers stay text while they are typed. */
export interface EventForm {
  title: string;
  description: string;
  effect: CustomEffect;
  stage: WorkStage | "";
  amount: string;
  points: string;
}

const EMPTY_FORM: EventForm = {
  title: "",
  description: "",
  effect: "none",
  stage: "",
  amount: "",
  points: "",
};

/** Which parameters an effect uses. */
export function effectFields(effect: CustomEffect): {
  stage: boolean;
  amount: boolean;
  points: boolean;
} {
  return {
    stage: effect === "block_top_card" || effect === "skip_roll" || effect === "roll_modifier",
    amount: effect === "block_top_card" || effect === "pull_cards",
    points: effect === "block_top_card" || effect === "roll_modifier",
  };
}

/** The form after a new effect is chosen: the server's defaults for its parameters. */
function withEffect(form: EventForm, effect: CustomEffect): EventForm {
  switch (effect) {
    case "block_top_card":
      return { ...form, effect, stage: form.stage || "development", amount: "1", points: "3" };
    case "roll_modifier":
      return { ...form, effect, points: "-1" };
    case "pull_cards":
      return { ...form, effect, amount: "1" };
    default:
      return { ...form, effect };
  }
}

/** A typed number: null when empty, NaN when it is not a whole number. */
function wholeNumber(text: string): number | null {
  if (text.trim() === "") {
    return null;
  }
  const value = Number(text);
  return Number.isInteger(value) ? value : Number.NaN;
}

function within(value: number | null, low: number, high: number): boolean {
  return value !== null && !Number.isNaN(value) && value >= low && value <= high;
}

/**
 * Why the effect cannot be added, with the server's own words (rules/events.py check_effect),
 * or undefined when it can. Empty block parameters take the server's defaults.
 */
export function effectProblem(form: EventForm): string | undefined {
  const amount = wholeNumber(form.amount);
  const points = wholeNumber(form.points);
  switch (form.effect) {
    case "block_top_card":
      if (amount !== null && !within(amount, 1, BLOCK_CARDS_MAX)) {
        return `Block 1 to ${BLOCK_CARDS_MAX} cards`;
      }
      if (points !== null && !within(points, 1, BLOCK_POINTS_MAX)) {
        return `Unblocking needs 1 to ${BLOCK_POINTS_MAX} points`;
      }
      return undefined;
    case "skip_roll":
      return form.stage === "" ? "Choose the stage whose die is not rolled" : undefined;
    case "roll_modifier":
      if (form.stage === "") {
        return "Choose the stage whose rolls change";
      }
      return within(points, -ROLL_CHANGE_MAX, ROLL_CHANGE_MAX) && points !== 0
        ? undefined
        : `A roll changes by -${ROLL_CHANGE_MAX} to +${ROLL_CHANGE_MAX} points, not 0`;
    case "pull_cards":
      return within(amount, 1, PULL_CARDS_MAX) ? undefined : `Pull 1 to ${PULL_CARDS_MAX} cards`;
    default:
      return undefined;
  }
}

/** The request body: only the parameters the effect uses (the server drops the rest anyway). */
export function eventBody(form: EventForm, fromAi: boolean): EventCreate {
  const fields = effectFields(form.effect);
  return {
    title: form.title.trim(),
    description: form.description.trim(),
    effect: form.effect,
    stage: fields.stage && form.stage !== "" ? form.stage : null,
    amount: fields.amount ? wholeNumber(form.amount) : null,
    points: fields.points ? wholeNumber(form.points) : null,
    from_ai: fromAi,
  };
}

/** The form filled from the AI's proposal; the facilitator can still change every field. */
export function formOfProposal(proposal: EventEffectProposal): EventForm {
  return {
    title: proposal.title,
    description: proposal.description,
    effect: proposal.effect,
    stage: proposal.stage ?? "",
    amount: proposal.amount === null ? "" : String(proposal.amount),
    points: proposal.points === null ? "" : String(proposal.points),
  };
}

function EventItem({
  event,
  canAct,
  currentDay,
  busy,
  onApply,
  onDismiss,
}: {
  event: GameEvent;
  canAct: boolean;
  currentDay: number;
  busy: boolean;
  onApply: (event: GameEvent) => void;
  onDismiss: (event: GameEvent) => void;
}) {
  const waiting = event.status === "proposed" || event.status === "confirmed";
  return (
    <li className="event">
      <div className="event-head">
        <strong>
          Day {event.day}: {event.title}
        </strong>
        <span className={`badge badge-${event.status}`}>{event.status}</span>
      </div>
      <p>{event.description}</p>
      <p className="card-meta event-effect">
        {event.effect_text}
        {event.source === "ai" ? " · effect set with the AI" : ""}
      </p>
      {canAct && waiting ? (
        <div className="card-actions">
          {event.day === currentDay ? (
            <button type="button" disabled={busy} onClick={() => onApply(event)}>
              Apply
            </button>
          ) : (
            <span className="card-meta">Its day has passed: it can only be dismissed.</span>
          )}
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => onDismiss(event)}
          >
            Dismiss
          </button>
        </div>
      ) : null}
    </li>
  );
}

/** A whole-number field of the effect, with its allowed range under it. */
function NumberField({
  id,
  label,
  hint,
  min,
  max,
  value,
  onChange,
}: {
  id: string;
  label: string;
  hint: string;
  min: number;
  max: number;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        step={1}
        min={min}
        max={max}
        aria-describedby={`${id}-hint`}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      <p className="hint" id={`${id}-hint`}>
        {hint}
      </p>
    </div>
  );
}

/**
 * "Add your own event" (an extension after the supervisor's feedback): a title, a text and an
 * effect the server enforces. The AI can propose the effect from the typed text (only with the
 * AI opt-in on); the facilitator checks and changes the fields before she adds the event.
 */
function OwnEventForm({
  sessionId,
  aiEnabled,
  aiFreeText,
  onCreated,
}: {
  sessionId: string;
  aiEnabled: boolean;
  aiFreeText: boolean;
  onCreated: () => void;
}) {
  const [form, setForm] = useState<EventForm>(EMPTY_FORM);
  const [problem, setProblem] = useState<string | undefined>();
  const [proposal, setProposal] = useState<EventEffectProposal | null>(null);
  const create = useAction();
  const ai = useAction();
  const fields = effectFields(form.effect);
  const effectHint = EFFECTS.find((item) => item.value === form.effect)?.hint ?? "";
  const typed = [form.title.trim(), form.description.trim()]
    .filter((part) => part !== "")
    .join("\n");

  const change = (patch: Partial<EventForm>) => {
    setForm((current) => ({ ...current, ...patch }));
    setProblem(undefined);
  };

  const askAi = async () => {
    if (!aiFreeText || typed === "") {
      return;
    }
    const result = await ai.run(() => api.eventEffect(sessionId, typed.slice(0, AI_TEXT_MAX)));
    if (result !== undefined) {
      setProposal(result);
      setForm(formOfProposal(result));
      setProblem(undefined);
    }
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (form.title.trim() === "" || form.description.trim() === "") {
      setProblem("Enter a title and what happens");
      return;
    }
    const found = effectProblem(form);
    setProblem(found);
    if (found !== undefined) {
      return;
    }
    const created = await create.run(() =>
      api.createEvent(sessionId, eventBody(form, proposal !== null)),
    );
    if (created !== undefined) {
      setForm(EMPTY_FORM);
      setProposal(null);
      onCreated();
    }
  };

  return (
    <form onSubmit={handleSubmit} className="stack event-form" noValidate>
      <h3>Add your own event</h3>
      <FormField
        label="Event title"
        maxLength={120}
        value={form.title}
        onChange={(e) => change({ title: e.target.value })}
      />
      <FormField
        label="What happens"
        maxLength={2000}
        value={form.description}
        onChange={(e) => change({ description: e.target.value })}
      />
      {aiEnabled ? (
        <div className="event-ai">
          <button
            type="button"
            className="secondary"
            disabled={!aiFreeText || ai.busy || create.busy || typed === ""}
            aria-describedby="event-ai-hint"
            onClick={() => void askAi()}
          >
            Let the AI set the effect
          </button>
          <p className="hint" id="event-ai-hint">
            {aiFreeText
              ? "The AI reads your title and text and picks an allowed effect; you can change every field before adding the event."
              : "To let the AI set the effect, switch on “Send my typed text to the AI” in the AI assistant panel."}
          </p>
          {ai.busy ? <LoadingState label="The AI is choosing the effect…" /> : null}
          {ai.error !== null ? (
            <p className="banner banner-error" role="alert">
              {assistantErrorText(ai.error)}
            </p>
          ) : null}
          {proposal !== null ? (
            <div className="assistant-result" role="status">
              <p>
                <strong>The AI proposes:</strong> {proposal.effect_text}
              </p>
              <p className="card-meta">Why: {proposal.reason}</p>
            </div>
          ) : null}
        </div>
      ) : null}
      <div className="field">
        <label htmlFor="event-effect">Effect</label>
        <select
          id="event-effect"
          value={form.effect}
          aria-describedby="event-effect-hint"
          onChange={(e) => {
            setForm((current) => withEffect(current, e.target.value as CustomEffect));
            setProblem(undefined);
          }}
        >
          {EFFECTS.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
        <p className="hint" id="event-effect-hint">
          {effectHint}
        </p>
      </div>
      {fields.stage ? (
        <div className="field">
          <label htmlFor="event-stage">Stage</label>
          <select
            id="event-stage"
            value={form.stage}
            onChange={(e) => change({ stage: e.target.value as WorkStage | "" })}
          >
            {form.effect !== "block_top_card" ? <option value="">Choose a stage</option> : null}
            {WORK_STAGES.map((stage) => (
              <option key={stage} value={stage}>
                {stageLabel(stage)}
              </option>
            ))}
          </select>
        </div>
      ) : null}
      {fields.amount ? (
        <NumberField
          id="event-amount"
          label="Number of cards"
          hint={
            form.effect === "pull_cards"
              ? `1 to ${PULL_CARDS_MAX} cards`
              : `1 to ${BLOCK_CARDS_MAX} cards`
          }
          min={1}
          max={form.effect === "pull_cards" ? PULL_CARDS_MAX : BLOCK_CARDS_MAX}
          value={form.amount}
          onChange={(value) => change({ amount: value })}
        />
      ) : null}
      {fields.points ? (
        form.effect === "roll_modifier" ? (
          <NumberField
            id="event-points"
            label="Points per roll"
            hint={`-${ROLL_CHANGE_MAX} to +${ROLL_CHANGE_MAX}, not 0: added to every roll of the stage today`}
            min={-ROLL_CHANGE_MAX}
            max={ROLL_CHANGE_MAX}
            value={form.points}
            onChange={(value) => change({ points: value })}
          />
        ) : (
          <NumberField
            id="event-points"
            label="Points to unblock"
            hint={`1 to ${BLOCK_POINTS_MAX} points of the stage unblock a card`}
            min={1}
            max={BLOCK_POINTS_MAX}
            value={form.points}
            onChange={(value) => change({ points: value })}
          />
        )
      ) : null}
      <ErrorBanner error={problem ?? null} />
      <ErrorBanner error={create.error} />
      <button type="submit" disabled={create.busy || ai.busy}>
        Add event
      </button>
    </form>
  );
}

export function EventsPanel({
  sessionId,
  running,
  currentDay,
  aiFreeText = false,
  version,
  onChange,
}: {
  sessionId: string;
  running: boolean;
  currentDay: number;
  /** The AI opt-in of the session (SessionOut.ai_free_text): the event text may go to the AI. */
  aiFreeText?: boolean;
  /** The version of the session: the list is fetched again when it changes. */
  version?: string | null;
  /** Called after an event is applied, dismissed or added (the step bar reloads). */
  onChange?: () => void;
}) {
  const load = useCallback((signal: AbortSignal) => api.listEvents(sessionId, signal), [sessionId]);
  const loadAssistant = useCallback((signal: AbortSignal) => api.assistantStatus(signal), []);
  const events = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const assistant = useAsync(loadAssistant);
  const action = useAction();

  const act = async (work: () => Promise<unknown>) => {
    await action.run(work);
    events.reload();
    onChange?.();
  };

  return (
    <section className="panel">
      <h2>Events</h2>
      {events.loading && events.data === null ? <LoadingState label="Loading events…" /> : null}
      <ErrorBanner error={events.error} />
      {events.data !== null && events.data.length === 0 ? (
        <p>Events appear here on their day.</p>
      ) : null}
      <ul className="plain-list">
        {(events.data ?? []).map((event) => (
          <EventItem
            key={event.id}
            event={event}
            canAct={running}
            currentDay={currentDay}
            busy={action.busy}
            onApply={(item) => void act(() => api.applyEvent(sessionId, item.id))}
            onDismiss={(item) => void act(() => api.dismissEvent(sessionId, item.id))}
          />
        ))}
      </ul>
      <ErrorBanner error={action.error} />
      {running ? (
        <OwnEventForm
          sessionId={sessionId}
          aiEnabled={assistant.data?.enabled === true}
          aiFreeText={aiFreeText}
          onCreated={() => {
            events.reload();
            onChange?.();
          }}
        />
      ) : null}
    </section>
  );
}
