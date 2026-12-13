import type { TeamState } from "../types/api";

/** The teams chosen: null means every team (still playing). */
export type TeamChoice = string[] | null;

/** The request field for a choice: omitted for every team, as the API's default. */
export function teamIdsOf(choice: TeamChoice): string[] | undefined {
  return choice === null ? undefined : choice;
}

/** Why the choice cannot be sent, or undefined when it can. */
export function teamChoiceProblem(choice: TeamChoice): string | undefined {
  return choice !== null && choice.length === 0 ? "Choose at least one team" : undefined;
}

/**
 * Which teams an action hits (a card added during the game, an event): "All teams" by default,
 * or the teams ticked one by one. Finished teams cannot be chosen.
 */
export function TeamPicker({
  legend,
  teams,
  value,
  disabled = false,
  onChange,
}: {
  legend: string;
  teams: TeamState[];
  value: TeamChoice;
  disabled?: boolean;
  onChange: (value: TeamChoice) => void;
}) {
  const playing = teams.filter((team) => !team.finished);
  const toggle = (teamId: string, checked: boolean) => {
    const current = value ?? [];
    onChange(checked ? [...current, teamId] : current.filter((item) => item !== teamId));
  };

  return (
    <fieldset className="team-picker" disabled={disabled}>
      <legend>{legend}</legend>
      <label className="choice">
        <input
          type="checkbox"
          checked={value === null}
          // Unticking "All teams" starts from every team still playing, ticked one by one.
          onChange={(event) => onChange(event.target.checked ? null : playing.map((t) => t.id))}
        />
        All teams
      </label>
      {value !== null ? (
        <div className="team-picker-teams">
          {teams.map((team) => (
            <label key={team.id} className="choice">
              <input
                type="checkbox"
                checked={value.includes(team.id)}
                disabled={team.finished}
                onChange={(event) => toggle(team.id, event.target.checked)}
              />
              {team.name}
              {team.finished ? " (finished)" : ""}
            </label>
          ))}
        </div>
      ) : null}
    </fieldset>
  );
}
