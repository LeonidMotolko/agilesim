import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { SAFETY_POLL_MS, WORK_STAGES, stageLabel } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { CardBody, CardProposals, SessionCard, TeamState, WorkStage } from "../types/api";
import { asApiError } from "../utils/errors";
import { assistantErrorText } from "./AssistantPanel";
import { ConfirmButton } from "./ConfirmButton";
import { ErrorBanner } from "./ErrorBanner";
import { LoadingState } from "./LoadingState";
import { TeamPicker, teamChoiceProblem, teamIdsOf, type TeamChoice } from "./TeamPicker";

// Same ranges as the card body of the API (POST /sessions/{id}/cards).
export const TITLE_MAX = 120;
export const VALUE_MAX = 1000;
export const WORK_MAX = 12;
export const INSTRUCTION_MAX = 1000;
export const PROPOSALS_MAX = 30;
/** Cards one bulk request may save. */
export const BULK_MAX = 50;

/** A card as the form holds it: numbers stay text while they are typed. */
export interface CardForm {
  title: string;
  value: string;
  analysis: string;
  development: string;
  testing: string;
}

export const EMPTY_CARD: CardForm = {
  title: "",
  value: "",
  analysis: "0",
  development: "0",
  testing: "0",
};

/** A typed number; NaN when the field is empty. */
function typedNumber(text: string): number {
  return text.trim() === "" ? Number.NaN : Number(text);
}

function inRange(value: number, low: number, high: number): boolean {
  return Number.isInteger(value) && value >= low && value <= high;
}

/** Why the card cannot be saved, or undefined when it can (the API's own limits). */
export function cardProblem(form: CardForm): string | undefined {
  const title = form.title.trim();
  if (title === "") {
    return "Enter the card title";
  }
  if (title.length > TITLE_MAX) {
    return `The title has at most ${TITLE_MAX} characters`;
  }
  // The value may have cents (the API stores a number); the work is whole squares.
  const value = typedNumber(form.value);
  if (!Number.isFinite(value) || value < 0 || value > VALUE_MAX) {
    return `The value is a number from 0 to ${VALUE_MAX}`;
  }
  const work = WORK_STAGES.map((stage) => typedNumber(form[stage]));
  if (!work.every((squares) => inRange(squares, 0, WORK_MAX))) {
    return `The work of a stage is a whole number from 0 to ${WORK_MAX}`;
  }
  if (work.every((squares) => squares === 0)) {
    return "Give the card work in at least one stage";
  }
  return undefined;
}

/** The request body of a checked form. */
export function cardBody(form: CardForm): CardBody {
  return {
    title: form.title.trim(),
    value: Number(form.value),
    work: {
      analysis: Number(form.analysis),
      development: Number(form.development),
      testing: Number(form.testing),
    },
  };
}

export function formOfCard(card: CardBody): CardForm {
  return {
    title: card.title,
    value: String(card.value),
    analysis: String(card.work.analysis),
    development: String(card.work.development),
    testing: String(card.work.testing),
  };
}

/** "A 2 · D 3 · T 1": the work of a card in a short line. */
export function workText(card: CardBody): string {
  return WORK_STAGES.map((stage) => `${stageLabel(stage)} ${card.work[stage]}`).join(" · ");
}

/** Title, value and the work per stage; `prefix` keeps the ids unique on the page. */
function CardFields({
  prefix,
  form,
  onChange,
}: {
  prefix: string;
  form: CardForm;
  onChange: (patch: Partial<CardForm>) => void;
}) {
  const number = (key: "value" | WorkStage, label: string, max: number) => (
    <div className="field card-number-field">
      <label htmlFor={`${prefix}-${key}`}>{label}</label>
      <input
        id={`${prefix}-${key}`}
        type="number"
        min={0}
        max={max}
        step={key === "value" ? "any" : 1}
        value={form[key]}
        onChange={(event) => onChange({ [key]: event.target.value })}
      />
    </div>
  );
  return (
    <div className="card-fields">
      <div className="field card-title-field">
        <label htmlFor={`${prefix}-title`}>Card title</label>
        <input
          id={`${prefix}-title`}
          maxLength={TITLE_MAX}
          value={form.title}
          onChange={(event) => onChange({ title: event.target.value })}
        />
      </div>
      {number("value", "Value ($)", VALUE_MAX)}
      {WORK_STAGES.map((stage) => number(stage, `${stageLabel(stage)} work`, WORK_MAX))}
    </div>
  );
}

/** The card form of the lobby: a new card, or the changes of one card. */
function CardEditForm({
  prefix,
  heading,
  initial,
  submitText,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  prefix: string;
  heading: string;
  initial: CardForm;
  submitText: string;
  busy: boolean;
  error: unknown;
  /** Resolves to true when the card was saved (the form then empties). */
  onSubmit: (body: CardBody) => Promise<boolean>;
  onCancel?: () => void;
}) {
  const [form, setForm] = useState(initial);
  const [problem, setProblem] = useState<string | undefined>();
  const formRef = useRef<HTMLFormElement>(null);
  // Read once: the edit form (the one that can be cancelled) takes the focus when it opens.
  const focusOnOpen = useRef(onCancel !== undefined);

  useEffect(() => {
    // "Edit" opens the form below the table: its first field takes the focus (WCAG 2.4.3).
    if (focusOnOpen.current) {
      formRef.current?.querySelector("input")?.focus();
    }
  }, []);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const found = cardProblem(form);
    setProblem(found);
    if (found === undefined && (await onSubmit(cardBody(form)))) {
      setForm(EMPTY_CARD);
    }
  };

  return (
    <form ref={formRef} className="card-form-box" onSubmit={handleSubmit} noValidate>
      <h3>{heading}</h3>
      <CardFields
        prefix={prefix}
        form={form}
        onChange={(patch) => {
          setForm((current) => ({ ...current, ...patch }));
          setProblem(undefined);
        }}
      />
      <ErrorBanner error={problem ?? null} />
      <ErrorBanner error={error} />
      <div className="card-actions">
        <button type="submit" disabled={busy}>
          {submitText}
        </button>
        {onCancel !== undefined ? (
          <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        ) : null}
      </div>
    </form>
  );
}

type Decision = "accepted" | "dropped" | null;

/**
 * "Generate with AI": the AI writes cards from the facilitator's instruction (a template set
 * when the AI is off or fails); she accepts or drops each card, then saves the accepted ones.
 * Nothing is saved before "Add accepted cards".
 */
export function CardGenerator({
  sessionId,
  onAdded,
  onClose,
}: {
  sessionId: string;
  /** Called with the number of cards saved. */
  onAdded: (count: number) => void;
  onClose: () => void;
}) {
  const [instruction, setInstruction] = useState("");
  const [count, setCount] = useState("10");
  const [problem, setProblem] = useState<string | undefined>();
  const [proposals, setProposals] = useState<CardProposals | null>(null);
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const generate = useAction();
  const save = useAction();
  const regionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    regionRef.current?.focus();
  }, []);

  const accepted = (proposals?.cards ?? []).filter((_, index) => decisions[index] === "accepted");
  const dropped = decisions.filter((decision) => decision === "dropped").length;
  const open = decisions.length - accepted.length - dropped;

  const handleGenerate = async (event: FormEvent) => {
    event.preventDefault();
    const wanted = Number(count);
    const found =
      instruction.trim() === ""
        ? "Write what cards you want"
        : !inRange(wanted, 1, PROPOSALS_MAX)
          ? `Ask for 1 to ${PROPOSALS_MAX} cards`
          : undefined;
    setProblem(found);
    if (found !== undefined) {
      return;
    }
    const result = await generate.run(() =>
      api.proposeCards(sessionId, instruction.trim().slice(0, INSTRUCTION_MAX), wanted),
    );
    if (result !== undefined) {
      setProposals(result);
      setDecisions(result.cards.map(() => null));
    }
  };

  const decide = (index: number, decision: Decision) => {
    setDecisions((current) => current.map((item, at) => (at === index ? decision : item)));
  };

  const decideAll = (decision: Decision) => setDecisions((current) => current.map(() => decision));

  const addAccepted = async () => {
    const cards = accepted.slice(0, BULK_MAX);
    const result = await save.run(() => api.addCards(sessionId, cards));
    if (result !== undefined) {
      onAdded(cards.length);
    }
  };

  return (
    <section
      ref={regionRef}
      tabIndex={-1}
      id="card-generator"
      className="card-generator"
      aria-labelledby="card-generator-title"
    >
      <h3 id="card-generator-title">Generate cards with AI</h3>
      <form className="stack" onSubmit={handleGenerate} noValidate>
        <div className="field">
          <label htmlFor="card-instruction">What cards do you want?</label>
          <textarea
            id="card-instruction"
            rows={2}
            maxLength={INSTRUCTION_MAX}
            aria-describedby="card-instruction-hint"
            placeholder="For example: 20 cards for a fintech startup, values 10-120"
            value={instruction}
            onChange={(event) => {
              setInstruction(event.target.value);
              setProblem(undefined);
            }}
          />
          <p className="hint" id="card-instruction-hint">
            Your instruction is sent to the AI service when you press Generate. Do not type the
            players&apos; names. Without the AI you get a template set to choose from.
          </p>
        </div>
        <div className="field card-number-field">
          <label htmlFor="card-count">Number of cards</label>
          <input
            id="card-count"
            type="number"
            min={1}
            max={PROPOSALS_MAX}
            step={1}
            value={count}
            onChange={(event) => {
              setCount(event.target.value);
              setProblem(undefined);
            }}
          />
        </div>
        <ErrorBanner error={problem ?? null} />
        <div className="card-actions">
          <button type="submit" disabled={generate.busy || save.busy}>
            Generate
          </button>
          <button type="button" className="secondary" onClick={onClose}>
            Close
          </button>
        </div>
      </form>
      {generate.busy ? <LoadingState label="Writing the cards…" /> : null}
      {generate.error !== null ? (
        <p className="banner banner-error" role="alert">
          {assistantErrorText(generate.error)}
        </p>
      ) : null}
      {proposals !== null ? (
        <>
          {proposals.source === "template" ? (
            <p className="banner" role="status">
              <strong>Template cards</strong>
              {proposals.fallback_reason !== null ? ` (${proposals.fallback_reason})` : ""}: these
              are generic cards. Accept the ones you want; you can edit them afterwards.
            </p>
          ) : null}
          {proposals.dropped > 0 ? (
            <p className="card-meta">
              {proposals.dropped} of the AI&apos;s cards broke the card rules and were left out.
            </p>
          ) : null}
          {proposals.cards.length === 0 ? (
            <p>No card could be used. Change the instruction and try again.</p>
          ) : (
            <ol className="proposals" aria-label="Proposed cards">
              {proposals.cards.map((card, index) => {
                const decision = decisions[index] ?? null;
                const name = `card ${index + 1}, ${card.title}`;
                return (
                  <li
                    key={`${index}-${card.title}`}
                    className={`proposal${decision === null ? "" : ` proposal-${decision}`}`}
                  >
                    <div className="proposal-text">
                      <strong>{card.title}</strong>{" "}
                      <span className="card-meta">
                        ${card.value} · {workText(card)}
                      </span>
                    </div>
                    <div className="card-actions">
                      <button
                        type="button"
                        className="secondary"
                        aria-pressed={decision === "accepted"}
                        aria-label={`Accept ${name}`}
                        onClick={() => decide(index, decision === "accepted" ? null : "accepted")}
                      >
                        Accept
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        aria-pressed={decision === "dropped"}
                        aria-label={`Drop ${name}`}
                        onClick={() => decide(index, decision === "dropped" ? null : "dropped")}
                      >
                        Drop
                      </button>
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
          <ErrorBanner error={save.error} />
          {/* In sight while the list scrolls by: 30 proposals are longer than any window. */}
          <div className="proposal-bar">
            <p className="hint" role="status">
              {accepted.length} accepted, {dropped} dropped, {open} to decide.
            </p>
            <div className="card-actions">
              <button
                type="button"
                className="secondary"
                disabled={save.busy || accepted.length === decisions.length}
                onClick={() => decideAll("accepted")}
              >
                Accept all
              </button>
              <button
                type="button"
                className="secondary"
                disabled={save.busy || dropped === decisions.length}
                onClick={() => decideAll("dropped")}
              >
                Drop all
              </button>
              <button
                type="button"
                disabled={save.busy || accepted.length === 0}
                onClick={() => void addAccepted()}
              >
                Add accepted cards ({accepted.length})
              </button>
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}

/** The game pulls this many cards into Analysis on day 1 (DAY_ONE_PULL on the server). */
const CARDS_TO_START = 5;

/** A session made before card editing (migration 0017) answers 409 to the card list. */
function isOldSession(error: unknown): boolean {
  return error !== null && asApiError(error).status === 409;
}

/**
 * The facilitator's card list in the lobby (feedback of 12 December): every card of the
 * session's backlog with its value and work per stage; add, edit and remove cards, or let the
 * AI write some.
 */
export function CardsEditor({
  sessionId,
  version,
}: {
  sessionId: string;
  version?: string | null;
}) {
  const load = useCallback((signal: AbortSignal) => api.listCards(sessionId, signal), [sessionId]);
  const cards = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const action = useAction();
  const [editing, setEditing] = useState<SessionCard | null>(null);
  const [generating, setGenerating] = useState(false);
  const [notice, setNotice] = useState("");
  const headingRef = useRef<HTMLHeadingElement>(null);
  const tableRef = useRef<HTMLDivElement>(null);
  const generateRef = useRef<HTMLButtonElement>(null);
  // Where the focus goes once the action is over (WCAG 2.4.3): the row's "Edit" button after an
  // edit (a card id), or the heading after a removal, when the pressed button is gone.
  const focusTarget = useRef<string | null>(null);
  const list = [...(cards.data ?? [])].sort((a, b) => a.number - b.number);

  useEffect(() => {
    const target = focusTarget.current;
    if (target === null || action.busy) {
      return;
    }
    const element =
      target === "heading"
        ? headingRef.current
        : (tableRef.current?.querySelector<HTMLButtonElement>(
            `button[data-edit-card="${target}"]`,
          ) ?? null);
    if (element !== null && !(element instanceof HTMLButtonElement && element.disabled)) {
      focusTarget.current = null;
      element.focus();
    }
  });

  const focusEditButton = (cardId: string) => {
    focusTarget.current = cardId;
  };

  const add = async (body: CardBody): Promise<boolean> => {
    const created = await action.run(() => api.addCard(sessionId, body));
    if (created === undefined) {
      return false;
    }
    setNotice(`Added ID-${created.number} ${created.title}`);
    await cards.reload();
    return true;
  };

  const update = async (card: SessionCard, body: CardBody): Promise<boolean> => {
    const saved = await action.run(() => api.updateCard(sessionId, card.id, body));
    if (saved === undefined) {
      return false;
    }
    focusEditButton(card.id);
    setEditing(null);
    setNotice(`Saved ID-${card.number}`);
    await cards.reload();
    return true;
  };

  const removeCard = async (card: SessionCard) => {
    const done = await action.run(async () => {
      await api.deleteCard(sessionId, card.id);
      return true;
    });
    if (done === true) {
      if (editing?.id === card.id) {
        setEditing(null);
      }
      // The row and its button are gone: the heading of the list takes the focus.
      focusTarget.current = "heading";
      setNotice(`Removed ID-${card.number}`);
      await cards.reload();
    }
  };

  const removeAll = async () => {
    const done = await action.run(async () => {
      await api.deleteAllCards(sessionId);
      return true;
    });
    if (done === true) {
      setEditing(null);
      focusTarget.current = "heading";
      setNotice("Removed all cards");
      await cards.reload();
    }
  };

  // The emergency card is no backlog card: it comes with the Critical bug event.
  const backlogSize = list.filter((card) => !card.is_emergency).length;

  if (isOldSession(cards.error)) {
    return (
      <section className="panel" aria-labelledby="cards-title">
        <h2 id="cards-title">Cards</h2>
        <p className="banner" role="status">
          {cards.error?.message ??
            "This session was created before card editing; create a new session"}
        </p>
      </section>
    );
  }

  return (
    <section className="panel cards-editor" aria-labelledby="cards-title">
      <h2 id="cards-title" ref={headingRef} tabIndex={-1}>
        Cards
      </h2>
      <p className="hint">
        The backlog of this session. The teams start with these cards; the five most valuable go
        into Analysis on day 1.
      </p>
      {cards.loading && cards.data === null ? <LoadingState label="Loading cards…" /> : null}
      <ErrorBanner error={cards.error} />
      <p className="visually-hidden" role="status">
        {notice}
      </p>
      {cards.data !== null ? (
        <div className="table-wrap" ref={tableRef}>
          <table className="cards-table">
            <caption className="visually-hidden">Cards of the session</caption>
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">Title</th>
                <th scope="col">Value</th>
                {WORK_STAGES.map((stage) => (
                  <th key={stage} scope="col">
                    {stageLabel(stage)}
                  </th>
                ))}
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {list.map((card) => (
                <tr key={card.id}>
                  <th scope="row">ID-{card.number}</th>
                  <td>
                    {card.title}
                    {card.is_emergency ? (
                      <span className="badge badge-danger">Emergency</span>
                    ) : null}
                  </td>
                  <td>${card.value}</td>
                  {WORK_STAGES.map((stage) => (
                    <td key={stage}>{card.work[stage]}</td>
                  ))}
                  <td>
                    {card.is_emergency ? (
                      <span className="card-meta">Used by the Critical bug event</span>
                    ) : (
                      <span className="row-actions">
                        <button
                          type="button"
                          className="secondary"
                          data-edit-card={card.id}
                          aria-label={`Edit ID-${card.number}`}
                          disabled={action.busy}
                          onClick={() => setEditing(card)}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="secondary"
                          aria-label={`Remove ID-${card.number}`}
                          disabled={action.busy}
                          onClick={() => void removeCard(card)}
                        >
                          Remove
                        </button>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {cards.data !== null ? (
        <div className="cards-total">
          <p className="card-meta">
            {list.length} {list.length === 1 ? "card" : "cards"}
          </p>
          {backlogSize > 0 ? (
            <ConfirmButton
              label="Remove all cards"
              question={`Remove all ${backlogSize} cards of this session?`}
              busy={action.busy}
              onConfirm={() => void removeAll()}
            />
          ) : null}
        </div>
      ) : null}
      {cards.data !== null && backlogSize < CARDS_TO_START ? (
        <p className="banner banner-warning" role="status">
          The game needs at least {CARDS_TO_START} cards to start: write them below or let the AI
          propose some.
        </p>
      ) : null}
      {editing !== null ? (
        <CardEditForm
          key={editing.id}
          prefix="edit-card"
          heading={`Edit ID-${editing.number}`}
          initial={formOfCard(editing)}
          submitText="Save card"
          busy={action.busy}
          error={action.error}
          onSubmit={(body) => update(editing, body)}
          onCancel={() => {
            const id = editing.id;
            setEditing(null);
            focusEditButton(id);
          }}
        />
      ) : (
        <CardEditForm
          prefix="new-card"
          heading="Add a card"
          initial={EMPTY_CARD}
          submitText="Add card"
          busy={action.busy}
          error={action.error}
          onSubmit={add}
        />
      )}
      <div className="card-generator-open">
        <button
          ref={generateRef}
          type="button"
          className="secondary"
          aria-expanded={generating}
          aria-controls={generating ? "card-generator" : undefined}
          onClick={() => setGenerating(!generating)}
        >
          Generate with AI
        </button>
      </div>
      {generating ? (
        <CardGenerator
          sessionId={sessionId}
          onAdded={(count) => {
            setGenerating(false);
            setNotice(`Added ${count} ${count === 1 ? "card" : "cards"}`);
            void cards.reload();
            generateRef.current?.focus();
          }}
          onClose={() => {
            setGenerating(false);
            generateRef.current?.focus();
          }}
        />
      ) : null}
    </section>
  );
}

/**
 * "Add a card" during the game: the card appears at once on the boards of the chosen teams
 * (all by default), in the backlog or in Analysis (where the team can work on it at once).
 */
export function AddCardForm({ sessionId, teams }: { sessionId: string; teams: TeamState[] }) {
  const action = useAction();
  const [form, setForm] = useState(EMPTY_CARD);
  const [choice, setChoice] = useState<TeamChoice>(null);
  const [column, setColumn] = useState<"backlog" | "analysis">("backlog");
  const [problem, setProblem] = useState<string | undefined>();
  const [notice, setNotice] = useState("");

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const found = cardProblem(form) ?? teamChoiceProblem(choice);
    setProblem(found);
    if (found !== undefined) {
      return;
    }
    const created = await action.run(() =>
      api.addCard(sessionId, { ...cardBody(form), team_ids: teamIdsOf(choice), column }),
    );
    if (created !== undefined) {
      const where = column === "analysis" ? "Analysis" : "the backlog";
      const whom = choice === null ? "every team" : `${choice.length} of the teams`;
      setNotice(`ID-${created.number} ${created.title} is in ${where} of ${whom}`);
      setForm(EMPTY_CARD);
    }
  };

  return (
    <section className="panel" aria-labelledby="add-card-title">
      <h2 id="add-card-title">Add a card</h2>
      <p className="hint">The card appears at once on the boards of the chosen teams.</p>
      <form className="stack card-form-box" onSubmit={handleSubmit} noValidate>
        <CardFields
          prefix="game-card"
          form={form}
          onChange={(patch) => {
            setForm((current) => ({ ...current, ...patch }));
            setProblem(undefined);
          }}
        />
        <TeamPicker
          legend="Teams that get the card"
          teams={teams}
          value={choice}
          onChange={(next) => {
            setChoice(next);
            setProblem(undefined);
          }}
        />
        <div className="field">
          <label htmlFor="game-card-column">Column</label>
          <select
            id="game-card-column"
            value={column}
            aria-describedby="game-card-column-hint"
            onChange={(event) => setColumn(event.target.value as "backlog" | "analysis")}
          >
            <option value="backlog">Backlog</option>
            <option value="analysis">Analysis (in progress)</option>
          </select>
          <p className="hint" id="game-card-column-hint">
            {column === "analysis"
              ? "In Analysis the team can work on it at once."
              : "In the backlog the team pulls it when it wants."}
          </p>
        </div>
        <ErrorBanner error={problem ?? null} />
        <ErrorBanner error={action.error} />
        <button type="submit" disabled={action.busy}>
          Add the card
        </button>
        <p className="hint" role="status">
          {notice}
        </p>
      </form>
    </section>
  );
}
