import { useState } from "react";

import { useAction } from "../hooks/useAction";
import { api } from "../services/api";
import type { BacklogItem, ScrumTeam } from "../types/api";
import { ErrorBanner } from "./ErrorBanner";

function points(items: { story_points: number }[]): number {
  return items.reduce((sum, item) => sum + item.story_points, 0);
}

/** One team's sprint backlog in planning: items in, items out, up to the capacity (US-29). */
function TeamPlan({
  team,
  open,
  editable,
  onChanged,
}: {
  team: ScrumTeam;
  open: BacklogItem[];
  editable: boolean;
  onChanged: () => void;
}) {
  const action = useAction();
  const [chosen, setChosen] = useState("");
  const selected = open.some((item) => item.id === chosen) ? chosen : (open[0]?.id ?? "");
  const selectId = `plan-${team.team_id}`;

  const run = async (work: () => Promise<unknown>) => {
    await action.run(work);
    onChanged();
  };

  return (
    <article className="team-plan" aria-labelledby={`${selectId}-title`}>
      <h3 id={`${selectId}-title`}>{team.team_name}</h3>
      <p className="card-meta">
        {team.items.length} of {team.capacity ?? "?"} items, {points(team.items)} points
      </p>
      {team.items.length === 0 ? (
        <p className="muted">Nothing planned yet.</p>
      ) : (
        <ul className="plain-list sprint-items">
          {team.items.map((item) => (
            <li key={item.id}>
              <span>
                {item.title} <span className="points">{item.story_points} pt</span>
              </span>
              {editable ? (
                <button
                  type="button"
                  className="secondary"
                  aria-label={`Remove ${item.title} from ${team.team_name}`}
                  disabled={action.busy}
                  onClick={() => void run(() => api.unplanItem(team.team_id, item.item_id))}
                >
                  Remove
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {editable ? (
        <div className="plan-form">
          <label htmlFor={selectId}>Backlog item for {team.team_name}</label>
          <select
            id={selectId}
            value={selected}
            disabled={open.length === 0 || action.busy}
            onChange={(event) => setChosen(event.target.value)}
          >
            {open.length === 0 ? <option value="">No open items</option> : null}
            {open.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title} ({item.story_points} pt)
              </option>
            ))}
          </select>
          <button
            type="button"
            aria-label={`Add to the sprint of ${team.team_name}`}
            disabled={selected === "" || action.busy}
            onClick={() => void run(() => api.planItem(team.team_id, selected))}
          >
            Add to sprint
          </button>
        </div>
      ) : null}
      <ErrorBanner error={action.error} />
    </article>
  );
}

/**
 * Sprint planning (US-29, UC-03 step 1): the Product Owner moves open items of the product
 * backlog into each team's sprint, most important first, up to the team's capacity; the server
 * refuses one more with "Capacity N reached". Outside planning the sprint backlogs are read-only.
 */
export function SprintPlanningPanel({
  sprint,
  backlog,
  teams,
  editable,
  onChanged,
}: {
  sprint: number;
  backlog: BacklogItem[];
  teams: ScrumTeam[];
  editable: boolean;
  onChanged: () => void;
}) {
  const open = backlog.filter((item) => item.status === "open");
  return (
    <section className="panel" aria-labelledby="planning-title">
      <h2 id="planning-title">Sprint {sprint} backlogs</h2>
      {editable ? (
        <p className="hint">
          Move the items each team commits to into its sprint, up to its capacity. Teams build on
          the whiteboard once sprinting starts.
        </p>
      ) : null}
      <div className="team-plans">
        {teams.map((team) => (
          <TeamPlan
            key={team.team_id}
            team={team}
            open={open}
            editable={editable}
            onChanged={onChanged}
          />
        ))}
      </div>
    </section>
  );
}
