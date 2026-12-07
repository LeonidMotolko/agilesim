import { useState } from "react";

import { useAction } from "../hooks/useAction";
import { api } from "../services/api";
import type { ScrumTeam, SprintItem } from "../types/api";
import { BoardLink } from "./BoardLinkPanel";
import { ErrorBanner } from "./ErrorBanner";

const NOTE_MAX = 500;

const STATUS_LABEL: Record<SprintItem["status"], string> = {
  planned: "Not reviewed",
  accepted: "Accepted",
  rejected: "Not accepted",
};

export function SprintItemStatusBadge({ status }: { status: SprintItem["status"] }) {
  const tone = status === "accepted" ? " badge-ok" : status === "rejected" ? " badge-danger" : "";
  return <span className={`badge${tone}`}>{STATUS_LABEL[status]}</span>;
}

function ReviewItem({
  sessionId,
  item,
  editable,
  onChanged,
}: {
  sessionId: string;
  item: SprintItem;
  editable: boolean;
  onChanged: () => void;
}) {
  const action = useAction();
  const [note, setNote] = useState(item.note ?? "");

  const review = async (accepted: boolean) => {
    const text = note.trim();
    await action.run(() => api.reviewItem(sessionId, item.id, accepted, text === "" ? null : text));
    onChanged();
  };

  return (
    <li className="review-item">
      <div className="review-head">
        <span>
          {item.title} <span className="points">{item.story_points} pt</span>
        </span>
        <SprintItemStatusBadge status={item.status} />
      </div>
      {editable ? (
        <div className="review-actions">
          <input
            type="text"
            aria-label={`Note for ${item.title}`}
            placeholder="Note for the retrospective (optional)"
            maxLength={NOTE_MAX}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
          <button
            type="button"
            aria-label={`Accept ${item.title}`}
            disabled={action.busy}
            onClick={() => void review(true)}
          >
            Accept
          </button>
          <button
            type="button"
            className="secondary"
            aria-label={`Reject ${item.title}`}
            disabled={action.busy}
            onClick={() => void review(false)}
          >
            Reject
          </button>
        </div>
      ) : item.note !== null ? (
        <p className="card-meta">Note: {item.note}</p>
      ) : null}
      <ErrorBanner error={action.error} />
    </li>
  );
}

/**
 * The sprint review (UC-03 step 4): the Product Owner accepts or rejects every item of the
 * sprint, with an optional note for the retrospective. Rejected items go back to the product
 * backlog; items left unreviewed count as not accepted when the review ends (UC-03 4a).
 */
export function SprintReviewPanel({
  sessionId,
  sprint,
  teams,
  boardUrl = null,
  editable,
  onChanged,
}: {
  sessionId: string;
  sprint: number;
  teams: ScrumTeam[];
  /** The shared whiteboard, for the teams without their own link. */
  boardUrl?: string | null;
  editable: boolean;
  onChanged: () => void;
}) {
  return (
    <section className="panel" aria-labelledby="review-title">
      <h2 id="review-title">Sprint {sprint} review</h2>
      {editable ? (
        <p className="hint">
          Look at each team&apos;s build on the whiteboard and accept or reject every item. Items
          you do not review count as not accepted.
        </p>
      ) : null}
      <div className="team-plans">
        {teams.map((team) => {
          const accepted = team.items
            .filter((item) => item.status === "accepted")
            .reduce((sum, item) => sum + item.story_points, 0);
          return (
            <article
              key={team.team_id}
              className="team-plan"
              aria-label={`Review of ${team.team_name}`}
            >
              <h3>{team.team_name}</h3>
              <BoardLink
                url={team.board_url ?? boardUrl}
                label={
                  team.board_url !== null
                    ? `Open the whiteboard of ${team.team_name}`
                    : "Open the shared whiteboard"
                }
                className="team-link-open"
              />
              <p className="card-meta">Accepted so far: {accepted} points</p>
              {team.items.length === 0 ? (
                <p className="muted">No items in this sprint.</p>
              ) : (
                <ul className="plain-list">
                  {team.items.map((item) => (
                    <ReviewItem
                      key={item.id}
                      sessionId={sessionId}
                      item={item}
                      editable={editable}
                      onChanged={onChanged}
                    />
                  ))}
                </ul>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
