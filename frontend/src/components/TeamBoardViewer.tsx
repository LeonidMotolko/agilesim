import { useCallback, useState, type FormEvent } from "react";

import { SAFETY_POLL_MS, stageLabel, stateLabel } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { Card, StageCode, Team } from "../types/api";
import { BoardView } from "./BoardView";
import { ErrorBanner } from "./ErrorBanner";
import { LoadingState } from "./LoadingState";
import { useToast } from "./Toasts";

/** Where a correction can put a card: every column, each work stage in progress or done. */
export const CORRECTION_TARGETS: {
  value: string;
  stage: StageCode;
  state: "in_progress" | "ready" | null;
}[] = [
  { value: "backlog", stage: "backlog", state: null },
  { value: "analysis:in_progress", stage: "analysis", state: "in_progress" },
  { value: "analysis:ready", stage: "analysis", state: "ready" },
  { value: "development:in_progress", stage: "development", state: "in_progress" },
  { value: "development:ready", stage: "development", state: "ready" },
  { value: "testing:in_progress", stage: "testing", state: "in_progress" },
  { value: "testing:ready", stage: "testing", state: "ready" },
  { value: "done", stage: "done", state: null },
];

/** "Analysis in progress", "Analysis done" (the API's "ready"), "Backlog", "Done". */
function columnName(stage: string, state: Card["state"]): string {
  const name = stageLabel(stage);
  return state === null ? name : `${name} ${stateLabel(state).toLowerCase()}`;
}

function targetLabel(target: (typeof CORRECTION_TARGETS)[number]): string {
  return columnName(target.stage, target.state);
}

/**
 * A manual correction (US-06): after a wrong drop or a technical fault the facilitator puts a
 * card into any column. The rules are not checked; the log keeps a manual row with the comment.
 */
export function CorrectionForm({
  teamId,
  cards,
  onDone,
}: {
  teamId: string;
  cards: Card[];
  onDone: () => void;
}) {
  const action = useAction();
  const { notify } = useToast();
  const [cardId, setCardId] = useState("");
  const [target, setTarget] = useState("backlog");
  const [comment, setComment] = useState("");
  const sorted = [...cards].sort((a, b) => a.number - b.number);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const chosen = CORRECTION_TARGETS.find((item) => item.value === target);
    if (cardId === "" || chosen === undefined || comment.trim() === "") {
      return;
    }
    const card = await action.run(() =>
      api.correctCard(teamId, cardId, {
        to_stage: chosen.stage,
        to_state: chosen.state,
        comment: comment.trim(),
      }),
    );
    if (card !== undefined) {
      notify(`ID-${card.number} moved to ${targetLabel(chosen)} (logged as manual)`);
      setComment("");
      onDone();
    }
  };

  return (
    <details className="correction">
      <summary>Correct a card by hand</summary>
      <form className="correction-form" onSubmit={handleSubmit} noValidate>
        <div className="field">
          <label htmlFor="correction-card">Card</label>
          <select
            id="correction-card"
            value={cardId}
            onChange={(event) => setCardId(event.target.value)}
          >
            <option value="">Choose a card</option>
            {sorted.map((card) => (
              <option key={card.id} value={card.id}>
                ID-{card.number} ({columnName(card.stage, card.state)})
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="correction-target">Move to</label>
          <select
            id="correction-target"
            value={target}
            onChange={(event) => setTarget(event.target.value)}
          >
            {CORRECTION_TARGETS.map((item) => (
              <option key={item.value} value={item.value}>
                {targetLabel(item)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="correction-comment">Why (kept in the log)</label>
          <input
            id="correction-comment"
            value={comment}
            maxLength={500}
            onChange={(event) => setComment(event.target.value)}
          />
        </div>
        <button type="submit" disabled={action.busy || cardId === "" || comment.trim() === ""}>
          Move the card
        </button>
        <ErrorBanner error={action.error} />
      </form>
    </details>
  );
}

function SelectedBoard({
  teamId,
  canCorrect,
  version,
}: {
  teamId: string;
  canCorrect: boolean;
  version?: string | null;
}) {
  const load = useCallback((signal: AbortSignal) => api.board(teamId, signal), [teamId]);
  const board = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  return (
    <>
      {board.loading && board.data === null ? <LoadingState label="Loading board…" /> : null}
      <ErrorBanner error={board.error} />
      {board.data !== null && canCorrect ? (
        <CorrectionForm teamId={teamId} cards={board.data.cards} onDone={board.reload} />
      ) : null}
      {board.data !== null ? <BoardView board={board.data} /> : null}
    </>
  );
}

/** The facilitator watches any team's board and can correct a card by hand. */
export function TeamBoardViewer({
  teams,
  canCorrect,
  version,
}: {
  teams: Team[];
  canCorrect: boolean;
  /** The version of the session (it covers the boards): the board is fetched again on change. */
  version?: string | null;
}) {
  const [selected, setSelected] = useState("");
  const teamId = selected !== "" ? selected : (teams[0]?.id ?? "");

  if (teams.length === 0) {
    return null;
  }
  return (
    <section className="panel">
      <h2>Team boards</h2>
      <div className="field">
        <label htmlFor="team-select">Team</label>
        <select
          id="team-select"
          value={teamId}
          onChange={(event) => setSelected(event.target.value)}
        >
          {teams.map((team) => (
            <option key={team.id} value={team.id}>
              {team.name}
            </option>
          ))}
        </select>
      </div>
      <SelectedBoard teamId={teamId} canCorrect={canCorrect} version={version} />
    </section>
  );
}
