import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { MAX_DAYS, MAX_RETRO_MINUTES, MIN_DAYS, RETRO_MINUTES } from "../constants";
import { useAction } from "../hooks/useAction";
import { api } from "../services/api";
import type { GameSession, Retro, TeamState } from "../types/api";
import { validateRetroDay, validateRetroMinutes } from "../utils/validation";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";
import { RetroTimer } from "./RetroTimer";
import { VIEW_PARAM } from "./SectionLayout";
import { retroDays } from "./TeamRetro";

/** The retrospectives that run now. */
export function runningRetros(retros: Retro[]): Retro[] {
  return retros.filter((retro) => retro.ended_at === null);
}

/** "Rockets is in its retrospective after day 4 (it started by itself)". */
export function retroNotice(retro: Retro): string {
  const how = retro.automatic ? "it started by itself" : "you started it";
  return `${retro.team_name} is in its retrospective after day ${retro.after_day} (${how})`;
}

/** When retrospectives start by themselves and how long they take; changeable at any time. */
function RetroSettings({ game, onSaved }: { game: GameSession; onSaved: () => void }) {
  const action = useAction();
  const [day, setDay] = useState(String(game.retro_after_day ?? ""));
  const [minutes, setMinutes] = useState(String(game.retro_minutes ?? RETRO_MINUTES));
  const [errors, setErrors] = useState<{ day?: string; minutes?: string }>({});
  const [saved, setSaved] = useState("");

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const found = { day: validateRetroDay(day), minutes: validateRetroMinutes(minutes) };
    setErrors(found);
    if (found.day !== undefined || found.minutes !== undefined) {
      return;
    }
    const result = await action.run(() =>
      api.updateSettings(game.id, {
        retro_after_day: day.trim() === "" ? null : Number(day),
        retro_minutes: Number(minutes),
      }),
    );
    if (result !== undefined) {
      setSaved("Saved");
      onSaved();
    }
  };

  const after = game.retro_after_day ?? null;
  let note = "Retrospectives start only when you press the button.";
  if (after !== null) {
    note =
      after < game.total_days
        ? `Each team stops by itself when it closes day ${after}; you get a message here.`
        : `The game has ${game.total_days} days, so none starts by itself: the last day ends the game.`;
  }

  return (
    <form className="inline-form" onSubmit={handleSubmit} noValidate>
      <FormField
        label="Starts by itself after day"
        id="retro-after-day"
        type="number"
        min={MIN_DAYS}
        max={MAX_DAYS}
        step={1}
        placeholder="by hand"
        value={day}
        error={errors.day}
        onChange={(event) => {
          setDay(event.target.value);
          setSaved("");
        }}
      />
      <FormField
        label="Length in minutes"
        id="retro-minutes"
        type="number"
        min={1}
        max={MAX_RETRO_MINUTES}
        step={1}
        value={minutes}
        error={errors.minutes}
        onChange={(event) => {
          setMinutes(event.target.value);
          setSaved("");
        }}
      />
      <button type="submit" className="secondary" disabled={action.busy}>
        Save
      </button>
      <ErrorBanner error={action.error} />
      <p className="hint">{note} Leave the day empty to start them only by hand.</p>
      <p className="hint" role="status">
        {saved}
      </p>
    </form>
  );
}

/**
 * The facilitator's retrospectives (feedback of 22 December, US-22): every team has its own. One
 * starts by itself after the chosen day, or at any time with the team's button and the length she
 * gives; the team waits until she ends it. The WIP limits never go on by themselves.
 */
export function RetroPanel({
  game,
  teams,
  retros,
  onChanged,
}: {
  game: GameSession;
  teams: TeamState[];
  /** Every retrospective of the session, the newest of each team first. */
  retros: Retro[];
  onChanged: () => void;
}) {
  const action = useAction();
  const sessionMinutes = String(game.retro_minutes ?? RETRO_MINUTES);
  // Null until she types: the field then follows the length set for the session.
  const [typed, setTyped] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | undefined>();
  const minutes = typed ?? sessionMinutes;
  const running = game.status === "running";
  const open = runningRetros(retros);

  const start = async (team: TeamState) => {
    const found = validateRetroMinutes(minutes);
    setProblem(found);
    if (found === undefined) {
      await action.run(() => api.startRetro(team.id, Number(minutes)));
      onChanged();
    }
  };

  const end = async (team: TeamState) => {
    await action.run(() => api.endRetro(team.id));
    onChanged();
  };

  return (
    <section className="panel retro-panel" aria-labelledby="retro-title">
      <h2 id="retro-title">Retrospective</h2>
      <p className="hint">
        Every team has its own retrospective and does not play while it runs; the other teams go on.
        WIP limits never go on by themselves: switch them on or off under Overview.
      </p>
      {game.status === "finished" ? null : <RetroSettings game={game} onSaved={onChanged} />}
      {running ? (
        <>
          <h3>Teams</h3>
          <div className="inline-form">
            <FormField
              label="Minutes for the next one"
              id="retro-next-minutes"
              type="number"
              min={1}
              max={MAX_RETRO_MINUTES}
              step={1}
              value={minutes}
              error={problem}
              onChange={(event) => {
                setTyped(event.target.value);
                setProblem(undefined);
              }}
            />
          </div>
          <ul className="plain-list team-list">
            {teams.map((team) => {
              const retro = open.find((item) => item.team_id === team.id);
              return (
                <li key={team.id} className="team-row">
                  <div className="team-row-head">
                    <strong className="team-name">{team.name}</strong>
                    {retro !== undefined ? (
                      <RetroTimer secondsLeft={retro.seconds_left} />
                    ) : (
                      <span className="chip">
                        {team.finished ? "Finished" : `Day ${team.current_day}`}
                      </span>
                    )}
                  </div>
                  {retro !== undefined ? (
                    <button
                      type="button"
                      disabled={action.busy}
                      aria-label={`End the retrospective of ${team.name}`}
                      onClick={() => void end(team)}
                    >
                      End retrospective
                    </button>
                  ) : team.finished ? null : (
                    <button
                      type="button"
                      className="secondary"
                      disabled={action.busy || game.paused}
                      aria-label={`Start the retrospective of ${team.name}`}
                      onClick={() => void start(team)}
                    >
                      Start retrospective
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      ) : null}
      <ErrorBanner error={action.error} />
      {retros.length > 0 ? (
        <>
          <h3>Numbers</h3>
          <div className="table-wrap" role="region" aria-label="Retrospective numbers" tabIndex={0}>
            <table>
              <thead>
                <tr>
                  <th scope="col">Team</th>
                  <th scope="col">Looks back on</th>
                  <th scope="col">Done</th>
                  <th scope="col">Stuck</th>
                  <th scope="col">Money</th>
                  <th scope="col">Points</th>
                  <th scope="col">Money per point</th>
                </tr>
              </thead>
              <tbody>
                {retros.map((retro) => (
                  <tr key={retro.id}>
                    <th scope="row">{retro.team_name}</th>
                    <td>{retroDays(retro)}</td>
                    <td>{retro.done_cards}</td>
                    <td>{retro.stuck_cards}</td>
                    <td>${retro.money_earned}</td>
                    <td>{retro.points_spent}</td>
                    <td>{retro.roi === null ? "–" : `$${retro.roi.toFixed(2)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            <Link to={{ search: `?${VIEW_PARAM}=assistant` }}>Draft feedback for a team</Link>
          </p>
        </>
      ) : null}
    </section>
  );
}
