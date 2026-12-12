import { useState, type FormEvent } from "react";

import { useAction } from "../hooks/useAction";
import { STORY_POINTS } from "../scrum";
import { api } from "../services/api";
import type { BacklogItem, ScrumTeam } from "../types/api";
import { CommitSelect } from "./CommitSelect";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";

const TITLE_MAX = 200;

/** Where an item is: in the product backlog, in a team's sprint or accepted. */
export function itemStatus(item: BacklogItem, teams: ScrumTeam[]): string {
  const team = teams.find((entry) => entry.team_id === item.team_id)?.team_name ?? "a team";
  if (item.status === "accepted") {
    return `Accepted (${team}, sprint ${item.sprint ?? "?"})`;
  }
  if (item.status === "planned") {
    return `In the sprint of ${team}`;
  }
  return "Open";
}

/**
 * The product backlog the Product Owner (the facilitator) writes (US-29): items with an
 * estimate from 1 to 12 story points in priority order. She adds items, changes an estimate,
 * moves an item up or down and deletes an item that was never in a sprint. The backlog changes
 * in the lobby and during planning; otherwise it is shown read-only.
 */
export function BacklogEditor({
  sessionId,
  backlog,
  teams,
  editable,
  onChanged,
}: {
  sessionId: string;
  backlog: BacklogItem[];
  teams: ScrumTeam[];
  editable: boolean;
  onChanged: () => void;
}) {
  const action = useAction();
  const [title, setTitle] = useState("");
  const [points, setPoints] = useState(3);
  const [titleError, setTitleError] = useState<string | undefined>();

  const run = async (work: () => Promise<unknown>) => {
    const result = await action.run(work);
    onChanged();
    return result;
  };

  const handleAdd = async (event: FormEvent) => {
    event.preventDefault();
    const text = title.trim();
    const problem =
      text === ""
        ? "Enter the item title"
        : text.length > TITLE_MAX
          ? `Use at most ${TITLE_MAX} characters`
          : undefined;
    setTitleError(problem);
    if (problem !== undefined) {
      return;
    }
    const added = await run(() =>
      api.addBacklogItem(sessionId, { title: text, story_points: points }),
    );
    if (added !== undefined) {
      setTitle("");
    }
  };

  // Moving swaps the priorities of two neighbours (lower is more important).
  const move = (index: number, step: -1 | 1) => {
    const item = backlog[index];
    const other = backlog[index + step];
    if (item === undefined || other === undefined) {
      return;
    }
    const target =
      other.priority === item.priority ? Math.max(0, other.priority + step) : other.priority;
    void run(async () => {
      await api.updateBacklogItem(sessionId, item.id, { priority: target });
      await api.updateBacklogItem(sessionId, other.id, { priority: item.priority });
    });
  };

  const total = backlog
    .filter((item) => item.status !== "accepted")
    .reduce((sum, item) => sum + item.story_points, 0);

  return (
    <section className="panel" aria-labelledby="backlog-title">
      <h2 id="backlog-title">Product backlog</h2>
      <p className="hint">
        {editable
          ? "Most important first. Estimates are story points from 1 to 12; the backlog changes in the lobby and during planning."
          : "The backlog changes in the lobby and during planning."}{" "}
        {backlog.length > 0 ? `Not yet accepted: ${total} points.` : null}
      </p>
      {editable ? (
        <form className="inline-form" onSubmit={handleAdd} noValidate>
          <FormField
            label="Item title"
            value={title}
            maxLength={TITLE_MAX}
            error={titleError}
            onChange={(event) => setTitle(event.target.value)}
          />
          <div className="field">
            <label htmlFor="new-item-points">Story points</label>
            <select
              id="new-item-points"
              value={points}
              onChange={(event) => setPoints(Number(event.target.value))}
            >
              {STORY_POINTS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>
          <button type="submit" disabled={action.busy}>
            Add item
          </button>
        </form>
      ) : null}
      <ErrorBanner error={action.error} />
      {backlog.length === 0 ? (
        <p>No items yet. Write the product backlog before the start.</p>
      ) : (
        <div className="table-wrap">
          <table className="backlog-table">
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">Item</th>
                <th scope="col">Points</th>
                <th scope="col">Status</th>
                {editable ? <th scope="col">Actions</th> : null}
              </tr>
            </thead>
            <tbody>
              {backlog.map((item, index) => (
                <tr key={item.id} className={`backlog-${item.status}`}>
                  <td>{index + 1}</td>
                  <th scope="row">{item.title}</th>
                  <td>
                    {editable && item.status !== "accepted" ? (
                      // Arrow keys only prepare a new estimate; Enter or "Save" sends it.
                      <CommitSelect
                        label={`Story points of ${item.title}`}
                        value={String(item.story_points)}
                        busy={action.busy}
                        commitText="Save"
                        commitLabel={`Save the story points of ${item.title}`}
                        onCommit={async (value) => {
                          const updated = await run(() =>
                            api.updateBacklogItem(sessionId, item.id, {
                              story_points: Number(value),
                            }),
                          );
                          return updated !== undefined;
                        }}
                      >
                        {STORY_POINTS.map((value) => (
                          <option key={value} value={value}>
                            {value}
                          </option>
                        ))}
                      </CommitSelect>
                    ) : (
                      item.story_points
                    )}
                  </td>
                  <td>{itemStatus(item, teams)}</td>
                  {editable ? (
                    <td className="row-actions">
                      <button
                        type="button"
                        className="secondary"
                        aria-label={`Move ${item.title} up`}
                        disabled={action.busy || index === 0}
                        onClick={() => move(index, -1)}
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        aria-label={`Move ${item.title} down`}
                        disabled={action.busy || index === backlog.length - 1}
                        onClick={() => move(index, 1)}
                      >
                        ↓
                      </button>
                      {item.status === "open" ? (
                        <button
                          type="button"
                          className="secondary"
                          aria-label={`Delete ${item.title}`}
                          disabled={action.busy}
                          onClick={() => void run(() => api.deleteBacklogItem(sessionId, item.id))}
                        >
                          Delete
                        </button>
                      ) : null}
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
