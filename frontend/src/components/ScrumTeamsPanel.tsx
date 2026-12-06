import { useState, type FormEvent } from "react";

import { useAction } from "../hooks/useAction";
import { api } from "../services/api";
import type { ScrumTeam } from "../types/api";
import { validateName } from "../utils/validation";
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

  return (
    <section className="panel" aria-labelledby="scrum-teams-title">
      <h2 id="scrum-teams-title">Teams and capacity</h2>
      <p className="hint">
        Capacity: how many backlog items the team commits to in a sprint. Each team picks its Scrum
        Master.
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
