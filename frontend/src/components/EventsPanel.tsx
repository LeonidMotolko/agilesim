import { useCallback, useState, type FormEvent } from "react";

import { SAFETY_POLL_MS, WORK_STAGES, stageLabel } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type {
  CustomEffect,
  EventCreate,
  EventEffectProposal,
  EventProposal,
  GameEvent,
  LibraryEvent,
  TeamState,
  WorkStage,
} from "../types/api";
import { assistantErrorText } from "./AssistantPanel";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";
import { LoadingState } from "./LoadingState";
import { TeamPicker, teamChoiceProblem, teamIdsOf, type TeamChoice } from "./TeamPicker";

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
    hint: "Blocks the most valuable cards of the stage (in progress or done) in each chosen team; only points of that stage unblock them.",
  },
  {
    value: "skip_roll",
    label: "No roll for a stage",
    hint: "On their current day the chosen teams cannot roll the die of the stage.",
  },
  {
    value: "roll_modifier",
    label: "Change a roll",
    hint: "On their current day every roll of the stage gives more or fewer points (never less than 0).",
  },
  {
    value: "pull_cards",
    label: "Pull cards",
    hint: "The most valuable backlog cards enter Analysis in each chosen team (they count as entered today).",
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

/**
 * The request body: only the parameters the effect uses (the server drops the rest anyway),
 * and `team_ids` only when the facilitator chose some teams (default: every team playing).
 */
export function eventBody(form: EventForm, fromAi: boolean, teams: TeamChoice = null): EventCreate {
  const fields = effectFields(form.effect);
  const body: EventCreate = {
    title: form.title.trim(),
    description: form.description.trim(),
    effect: form.effect,
    stage: fields.stage && form.stage !== "" ? form.stage : null,
    amount: fields.amount ? wholeNumber(form.amount) : null,
    points: fields.points ? wholeNumber(form.points) : null,
    from_ai: fromAi,
  };
  const teamIds = teamIdsOf(teams);
  return teamIds === undefined ? body : { ...body, team_ids: teamIds };
}

/**
 * When the event hit which team: "Rockets day 3, Comets day 4". Each team plays at its own
 * pace, so the server records the team day per team; without that, the event's own day.
 */
export function eventDaysText(event: GameEvent, teams: TeamState[]): string {
  const days = Object.entries(event.team_days);
  if (days.length === 0) {
    return `Day ${event.day}`;
  }
  return days
    .map(([teamId, day]) => {
      const name = teams.find((team) => team.id === teamId)?.name ?? "A team";
      return `${name} day ${day}`;
    })
    .join(", ");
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
  teams,
  canAct,
  busy,
  onApply,
  onDismiss,
}: {
  event: GameEvent;
  teams: TeamState[];
  canAct: boolean;
  busy: boolean;
  onApply: (event: GameEvent) => void;
  onDismiss: (event: GameEvent) => void;
}) {
  // Only a draft (the AI's proposal, US-24) still waits; any other event applied at once.
  const waiting = event.status === "proposed" || event.status === "confirmed";
  return (
    <li className="event">
      <div className="event-head">
        <strong>{event.title}</strong>
        <span className={`badge badge-${event.status}`}>{event.status}</span>
      </div>
      <p className="card-meta">{eventDaysText(event, teams)}</p>
      <p>{event.description}</p>
      <p className="card-meta event-effect">
        {event.effect_text}
        {event.source === "ai" ? " · effect set with the AI" : ""}
      </p>
      {canAct && waiting ? (
        <div className="card-actions">
          <button
            type="button"
            disabled={busy}
            aria-label={`Apply ${event.title}`}
            onClick={() => onApply(event)}
          >
            Apply
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            aria-label={`Dismiss ${event.title}`}
            onClick={() => onDismiss(event)}
          >
            Dismiss
          </button>
        </div>
      ) : null}
    </li>
  );
}

/**
 * The scenario's event cards (Marketing push, Integration error, Testing pile-up, Technical
 * debt, Critical bug): the facilitator triggers any of them whenever she wants, for the chosen
 * teams; each applies at once to each team's current day.
 */
function EventLibrary({
  library,
  canTrigger,
  busy,
  onTrigger,
}: {
  library: LibraryEvent[];
  canTrigger: boolean;
  busy: boolean;
  onTrigger: (item: LibraryEvent) => void;
}) {
  return (
    <div className="event-library">
      <h3>Scenario events</h3>
      {library.length === 0 ? <p className="card-meta">This scenario has no event cards.</p> : null}
      <ul className="plain-list">
        {library.map((item) => (
          <li key={item.code} className="event">
            <div className="event-head">
              <strong>{item.title}</strong>
              {canTrigger ? (
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  aria-label={`Trigger ${item.title}`}
                  onClick={() => onTrigger(item)}
                >
                  Trigger
                </button>
              ) : null}
            </div>
            <p>{item.description}</p>
            <p className="card-meta event-effect">{item.effect_text}</p>
          </li>
        ))}
      </ul>
    </div>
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
  teams,
  onCreated,
}: {
  sessionId: string;
  aiEnabled: boolean;
  aiFreeText: boolean;
  /** The teams the event hits (null: every team playing). */
  teams: TeamChoice;
  onCreated: (event: GameEvent) => void;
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
    const found = effectProblem(form) ?? teamChoiceProblem(teams);
    setProblem(found);
    if (found !== undefined) {
      return;
    }
    const created = await create.run(() =>
      api.createEvent(sessionId, eventBody(form, proposal !== null, teams)),
    );
    if (created !== undefined) {
      setForm(EMPTY_FORM);
      setProposal(null);
      onCreated(created);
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

/** The body that triggers the AI's proposal, with the facilitator's edited wording of an own event. */
export function proposalBody(
  proposal: EventProposal,
  title: string,
  description: string,
): EventCreate | { library_code: string; team_ids: string[] } {
  if (proposal.kind === "library" && proposal.library_code !== null) {
    return { library_code: proposal.library_code, team_ids: proposal.team_ids };
  }
  return {
    title: title.trim(),
    description: description.trim(),
    effect: proposal.effect as CustomEffect,
    stage: proposal.stage,
    amount: proposal.amount,
    points: proposal.points,
    from_ai: true,
    team_ids: proposal.team_ids,
  };
}

/**
 * US-24 after the feedback of 12 December: the AI proposes one event for the chosen teams, a
 * scenario event of the library or an own event with an effect. Nothing changes until the
 * facilitator triggers it (an own event's wording can be edited first) or drops it; her
 * decision is recorded on the draft.
 */
function EventProposalBox({
  sessionId,
  teams,
  hintAllowed,
  onTriggered,
}: {
  sessionId: string;
  /** The teams the event would hit (null: every team playing). */
  teams: TeamChoice;
  /** The AI opt-in: the typed wish may go to the AI. */
  hintAllowed: boolean;
  onTriggered: (event: GameEvent) => void;
}) {
  const [hint, setHint] = useState("");
  const [proposal, setProposal] = useState<EventProposal | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [outcome, setOutcome] = useState<"triggered" | "dropped" | null>(null);
  const action = useAction();
  const own = proposal?.kind === "own";
  const open = proposal !== null && outcome === null;
  const noTeam = teamChoiceProblem(teams) !== undefined;

  const propose = async () => {
    // The wish is typed text: it goes to the AI only with the opt-in on.
    const result = await action.run(() =>
      api.proposeEvent(sessionId, hintAllowed ? hint.trim() : "", teamIdsOf(teams)),
    );
    if (result !== undefined) {
      setProposal(result);
      setTitle(result.title);
      setDescription(result.description);
      setOutcome(null);
    }
  };

  const trigger = async () => {
    if (proposal === null) {
      return;
    }
    const created = await action.run(async () => {
      const event = await api.createEvent(sessionId, proposalBody(proposal, title, description));
      // The event is in the game now; recording the decision on the draft is only bookkeeping
      // (US-24 measures), so a failure there must not report the trigger as failed.
      await api
        .reviewDraft(
          sessionId,
          proposal.draft_id,
          own
            ? { approve: true, title: title.trim(), description: description.trim() }
            : { approve: true },
        )
        .catch(() => null);
      return event;
    });
    if (created !== undefined) {
      setOutcome("triggered");
      onTriggered(created);
    }
  };

  const drop = async () => {
    if (proposal === null) {
      return;
    }
    const result = await action.run(() =>
      api.reviewDraft(sessionId, proposal.draft_id, { approve: false }),
    );
    if (result !== undefined) {
      setOutcome("dropped");
    }
  };

  return (
    <div className="event-ai event-proposal">
      <h3>Let the AI propose an event</h3>
      <p className="hint">
        The AI picks a scenario event or an own event that fits the chosen teams now. Nothing
        happens until you trigger it.
      </p>
      <label htmlFor="proposal-hint">Your wish (optional)</label>
      <input
        id="proposal-hint"
        maxLength={300}
        value={hint}
        disabled={!hintAllowed}
        onChange={(change) => setHint(change.target.value)}
        placeholder={
          hintAllowed
            ? "For example: something about testing"
            : "Needs “Send my typed text to the AI”"
        }
      />
      <button
        type="button"
        className="secondary"
        disabled={action.busy || noTeam}
        onClick={() => void propose()}
      >
        Propose an event
      </button>
      {action.busy && !open ? <LoadingState label="The AI is choosing an event…" /> : null}
      {action.error !== null ? (
        <p className="banner banner-error" role="alert">
          {assistantErrorText(action.error)}
        </p>
      ) : null}
      {proposal !== null ? (
        <div className="assistant-result">
          <p>
            <strong>{own ? "Own event" : "Scenario event"}:</strong> {proposal.effect_text}
          </p>
          {own ? (
            <>
              <label htmlFor="proposal-title">Proposed title</label>
              <input
                id="proposal-title"
                maxLength={120}
                value={title}
                disabled={!open}
                onChange={(change) => setTitle(change.target.value)}
              />
              <label htmlFor="proposal-description">Proposed text</label>
              <textarea
                id="proposal-description"
                rows={3}
                maxLength={2000}
                value={description}
                disabled={!open}
                onChange={(change) => setDescription(change.target.value)}
              />
            </>
          ) : (
            <p>
              <strong>{proposal.title}.</strong> {proposal.description}
            </p>
          )}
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
          {open ? (
            <div className="card-actions">
              <button
                type="button"
                disabled={
                  action.busy || (own && (title.trim() === "" || description.trim() === ""))
                }
                onClick={() => void trigger()}
              >
                Trigger the proposed event
              </button>
              <button
                type="button"
                className="secondary"
                disabled={action.busy}
                onClick={() => void drop()}
              >
                Drop it
              </button>
            </div>
          ) : (
            <p className="card-meta" role="status">
              {outcome === "triggered"
                ? "Triggered: the event is in the list below."
                : "Dropped: nothing changed."}
            </p>
          )}
        </div>
      ) : null}
    </div>
  );
}

/** Where an event went, for the announcement after it was added. */
function hitText(teams: TeamChoice, all: TeamState[]): string {
  if (teams === null) {
    return "every team still playing";
  }
  const names = all.filter((team) => teams.includes(team.id)).map((team) => team.name);
  return names.join(", ");
}

export function EventsPanel({
  sessionId,
  teams,
  running,
  aiFreeText = false,
  version,
  onChange,
}: {
  sessionId: string;
  /** The teams of the session, for the team picker and the days in the log. */
  teams: TeamState[];
  running: boolean;
  /** The AI opt-in of the session (SessionOut.ai_free_text): the event text may go to the AI. */
  aiFreeText?: boolean;
  /** The version of the session: the list is fetched again when it changes. */
  version?: string | null;
  /** Called after an event is triggered, applied, dismissed or added (the step bar reloads). */
  onChange?: () => void;
}) {
  const load = useCallback((signal: AbortSignal) => api.listEvents(sessionId, signal), [sessionId]);
  const loadLibrary = useCallback(
    (signal: AbortSignal) => api.eventLibrary(sessionId, signal),
    [sessionId],
  );
  const loadAssistant = useCallback((signal: AbortSignal) => api.assistantStatus(signal), []);
  const events = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const library = useAsync(loadLibrary);
  const assistant = useAsync(loadAssistant);
  const action = useAction();
  const [choice, setChoice] = useState<TeamChoice>(null);
  const [problem, setProblem] = useState<string | undefined>();
  const [notice, setNotice] = useState("");

  const act = async (work: () => Promise<unknown>) => {
    await action.run(work);
    events.reload();
    onChange?.();
  };

  const trigger = async (item: LibraryEvent) => {
    const found = teamChoiceProblem(choice);
    setProblem(found);
    if (found !== undefined) {
      return;
    }
    const teamIds = teamIdsOf(choice);
    const created = await action.run(() =>
      api.createEvent(
        sessionId,
        teamIds === undefined
          ? { library_code: item.code }
          : { library_code: item.code, team_ids: teamIds },
      ),
    );
    if (created !== undefined) {
      setNotice(`${item.title} applied to ${hitText(choice, teams)}`);
    }
    events.reload();
    onChange?.();
  };

  // Newest first: the event just triggered is at the top.
  const log = [...(events.data ?? [])].reverse();

  return (
    <section className="panel events-panel" aria-labelledby="events-title">
      <h2 id="events-title">Events</h2>
      <p className="hint">
        An event applies at once to the current day of each chosen team. Trigger a scenario event or
        add your own.
      </p>
      {running ? (
        <TeamPicker
          legend="Teams the event hits"
          teams={teams}
          value={choice}
          onChange={(next) => {
            setChoice(next);
            setProblem(undefined);
          }}
        />
      ) : null}
      <ErrorBanner error={library.error} />
      {library.data !== null ? (
        <EventLibrary
          library={library.data}
          canTrigger={running}
          busy={action.busy}
          onTrigger={(item) => void trigger(item)}
        />
      ) : null}
      <ErrorBanner error={problem ?? null} />
      <ErrorBanner error={action.error} />
      <p className="visually-hidden" role="status">
        {notice}
      </p>
      {running && assistant.data?.enabled === true ? (
        <EventProposalBox
          sessionId={sessionId}
          teams={choice}
          hintAllowed={aiFreeText}
          onTriggered={(created) => {
            setNotice(`${created.title} applied to ${hitText(choice, teams)}`);
            events.reload();
            onChange?.();
          }}
        />
      ) : null}
      {running ? (
        <OwnEventForm
          sessionId={sessionId}
          aiEnabled={assistant.data?.enabled === true}
          aiFreeText={aiFreeText}
          teams={choice}
          onCreated={(created) => {
            setNotice(`${created.title} applied to ${hitText(choice, teams)}`);
            events.reload();
            onChange?.();
          }}
        />
      ) : null}
      <h3>Events so far</h3>
      {events.loading && events.data === null ? <LoadingState label="Loading events…" /> : null}
      <ErrorBanner error={events.error} />
      {events.data !== null && events.data.length === 0 ? (
        <p>No event yet. The events you trigger appear here.</p>
      ) : null}
      <ul className="plain-list" aria-label="Events so far">
        {log.map((event) => (
          <EventItem
            key={event.id}
            event={event}
            teams={teams}
            canAct={running}
            busy={action.busy}
            onApply={(item) => void act(() => api.applyEvent(sessionId, item.id))}
            onDismiss={(item) => void act(() => api.dismissEvent(sessionId, item.id))}
          />
        ))}
      </ul>
    </section>
  );
}
