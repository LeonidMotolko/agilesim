import { useState, type FormEvent } from "react";

import { useAction } from "../hooks/useAction";
import { api } from "../services/api";
import type { ScrumTeam } from "../types/api";
import { validateName } from "../utils/validation";
import { BoardLink, boardUrlProblem } from "./BoardLinkPanel";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";

const CAPACITY_MAX = 50;

/** One team with its capacity: how many items it commits to in a sprint (US-29). */
function CapacityForm({
  team,
  disabled,
  onSave,
}: {
  team: ScrumTeam;
  disabled: boolean;
  onSave: (capacity: number) => void;
}) {
  const [value, setValue] = useState(team.capacity === null ? "" : String(team.capacity));
  const [error, setError] = useState<string | undefined>();
  const inputId = `capacity-${team.team_id}`;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const capacity = Number(value);
    const problem =
      value.trim() === "" || !Number.isInteger(capacity) || capacity < 1
        ? "Enter a whole number from 1"
        : capacity > CAPACITY_MAX
          ? `Enter at most ${CAPACITY_MAX}`
          : undefined;
    setError(problem);
    if (problem === undefined) {
      onSave(capacity);
    }
  };

  return (
    <form className="capacity-form" onSubmit={handleSubmit} noValidate>
      <strong>{team.team_name}</strong>
      <label htmlFor={inputId}>Capacity</label>
      <input
        id={inputId}
        type="number"
        min={1}
        max={CAPACITY_MAX}
        aria-label={`Capacity of ${team.team_name}`}
        aria-invalid={error ? true : undefined}
        value={value}
        disabled={disabled}
        onChange={(event) => setValue(event.target.value)}
      />
      <button type="submit" className="secondary" disabled={disabled}>
        Set capacity
      </button>
      {team.capacity === null ? <span className="badge badge-danger">No capacity yet</span> : null}
      {error ? <span className="field-error">{error}</span> : null}
    </form>
  );
}

/**
 * The team's own whiteboard link (https only): Save, Remove and Open. Without it the team sees
 * the shared link of the session.
 */
function TeamBoardLinkForm({
  team,
  disabled,
  onSave,
}: {
  team: ScrumTeam;
  disabled: boolean;
  onSave: (url: string | null) => void;
}) {
  const [value, setValue] = useState(team.board_url ?? "");
  const [error, setError] = useState<string | undefined>();
  const inputId = `board-url-${team.team_id}`;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const problem = boardUrlProblem(value);
    setError(problem);
    if (problem === undefined) {
      onSave(value.trim());
    }
  };

  return (
    <form className="team-link-form" onSubmit={handleSubmit} noValidate>
      <label htmlFor={inputId}>Whiteboard</label>
      <input
        id={inputId}
        type="url"
        placeholder="https://"
        maxLength={500}
        aria-label={`Whiteboard link of ${team.team_name}`}
        aria-invalid={error ? true : undefined}
        value={value}
        disabled={disabled}
        onChange={(event) => setValue(event.target.value)}
      />
      <button
        type="submit"
        className="secondary"
        aria-label={`Save the whiteboard link of ${team.team_name}`}
        disabled={disabled}
      >
        Save
      </button>
      {team.board_url !== null ? (
        <>
          <button
            type="button"
            className="secondary"
            aria-label={`Remove the whiteboard link of ${team.team_name}`}
            disabled={disabled}
            onClick={() => onSave(null)}
          >
            Remove
          </button>
          <BoardLink
            url={team.board_url}
            label={`Open the whiteboard of ${team.team_name}`}
            className="team-link-open"
          />
        </>
      ) : (
        <span className="card-meta">Uses the shared whiteboard</span>
      )}
      {error ? <span className="field-error">{error}</span> : null}
    </form>
  );
}

/**
 * The teams of a LegoScrum session: added in the lobby, each with the capacity it commits to in a
 * sprint (US-29). Every team needs a capacity before the start.
 */
export function ScrumTeamsPanel({
  sessionId,
  teams,
  canAdd,
  canEdit,
  onChanged,
}: {
  sessionId: string;
  teams: ScrumTeam[];
  canAdd: boolean;
  canEdit: boolean;
  onChanged: () => void;
}) {
  const action = useAction();
  const [name, setName] = useState("");
  const [nameError, setNameError] = useState<string | undefined>();

  const handleAdd = async (event: FormEvent) => {
    event.preventDefault();
    const problem = validateName(name, "team name");
    setNameError(problem);
    if (problem !== undefined) {
      return;
    }
    const created = await action.run(() => api.createTeam(sessionId, name.trim()));
    if (created !== undefined) {
      setName("");
      onChanged();
    }
  };

  const save = async (team: ScrumTeam, capacity: number) => {
    await action.run(() => api.setCapacity(team.team_id, capacity));
    onChanged();
  };

  const saveLink = async (team: ScrumTeam, url: string | null) => {
    await action.run(() => api.setTeamBoardUrl(team.team_id, url));
    onChanged();
  };

  return (
    <section className="panel" aria-labelledby="scrum-teams-title">
      <h2 id="scrum-teams-title">Teams and capacity</h2>
      <p className="hint">
        Capacity: how many backlog items the team commits to in a sprint. Each team picks its Scrum
        Master. Whiteboard: the team&apos;s own board (https); without it the team sees the shared
        whiteboard.
      </p>
      {teams.length === 0 ? (
        <p>No teams yet.</p>
      ) : (
        <ul className="plain-list">
          {teams.map((team) => (
            <li key={team.team_id}>
              <CapacityForm
                key={`${team.team_id}-${team.capacity ?? "none"}`}
                team={team}
                disabled={!canEdit || action.busy}
                onSave={(capacity) => void save(team, capacity)}
              />
              <TeamBoardLinkForm
                key={`link-${team.team_id}-${team.board_url ?? "none"}`}
                team={team}
                disabled={action.busy}
                onSave={(url) => void saveLink(team, url)}
              />
            </li>
          ))}
        </ul>
      )}
      {canAdd ? (
        <form className="inline-form" onSubmit={handleAdd} noValidate>
          <FormField
            label="Team name"
            value={name}
            error={nameError}
            onChange={(event) => setName(event.target.value)}
          />
          <button type="submit" disabled={action.busy}>
            Add team
          </button>
        </form>
      ) : null}
      <ErrorBanner error={action.error} />
    </section>
  );
}
