import { useEffect, useRef, useState, type FormEvent } from "react";

import { useAction } from "../hooks/useAction";
import { api } from "../services/api";
import type { SessionStatus, TeamState } from "../types/api";
import { asApiError } from "../utils/errors";
import { validateName } from "../utils/validation";
import { CloseDayCheck } from "./CloseDayCheck";
import { CommitSelect } from "./CommitSelect";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";

interface TeamsPanelProps {
  sessionId: string;
  teams: TeamState[];
  status: SessionStatus;
  /** Days of the game. */
  totalDays: number;
  paused?: boolean;
  /** Called after a team was added, a captain set or a day closed. */
  onChanged: () => void;
}

/** "Day 3 of 8", "Finished" or "Waiting to start". */
export function teamDayText(team: TeamState, totalDays: number): string {
  if (team.finished) {
    return "Finished";
  }
  return team.current_day === 0 ? "Waiting to start" : `Day ${team.current_day} of ${totalDays}`;
}

/** Who the captain is and how she was chosen. */
export function captainText(team: TeamState): string {
  if (team.captain_name === null) {
    return "No captain yet";
  }
  return `${team.captain_name} (${team.captain_by_facilitator ? "set by you" : "by vote"})`;
}

/** "Ann 2 · Ben 1", or a note when nobody is in the team. */
export function votesText(team: TeamState): string {
  if (team.votes.length === 0) {
    return "Nobody in the team yet";
  }
  return team.votes.map((member) => `${member.display_name} ${member.votes}`).join(" · ");
}

/** A refusal the facilitator may override with force: an unmet close-day condition (422). */
function isUnmetCondition(error: unknown): boolean {
  const apiError = asApiError(error);
  return apiError.status === 422 && apiError.code === "rule_violation";
}

interface ForceAsk {
  teamId: string;
  day: number;
  reason: string;
}

/**
 * The teams of a Startup Flow session (feedback of 12 December): each team plays at its own
 * pace, so the panel shows each team's day, whether it has finished, its captain and the votes.
 * The facilitator sets a captain (or hands the choice back to the vote) and can close a team's
 * day herself; when a condition is not met she is asked before the day is forced closed.
 */
export function TeamsPanel({
  sessionId,
  teams,
  status,
  totalDays,
  paused = false,
  onChanged,
}: TeamsPanelProps) {
  const action = useAction();
  const [name, setName] = useState("");
  const [nameError, setNameError] = useState<string | undefined>();
  const [force, setForce] = useState<ForceAsk | null>(null);
  const [notice, setNotice] = useState("");
  // The team whose "Close day" button gets the focus back once the question or the action is
  // over (it is disabled meanwhile, which drops the focus; WCAG 2.4.3).
  const refocus = useRef<string | null>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const canAdd = status === "lobby";
  const running = status === "running";

  useEffect(() => {
    const teamId = refocus.current;
    if (teamId === null || force !== null || action.busy) {
      return;
    }
    refocus.current = null;
    const button = listRef.current?.querySelector<HTMLButtonElement>(
      `button[data-close-team="${teamId}"]`,
    );
    if (button !== null && button !== undefined && !button.disabled) {
      button.focus();
    }
  }, [force, action.busy]);

  const handleSubmit = async (event: FormEvent) => {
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

  const setCaptain = async (team: TeamState, participantId: string | null): Promise<boolean> => {
    const result = await action.run(() => api.setCaptain(sessionId, team.id, participantId));
    if (result === undefined) {
      return false;
    }
    setNotice(
      participantId === null
        ? `${team.name}: the vote chooses the captain again`
        : `${team.name}: ${result.captain_name ?? "the chosen player"} is the captain`,
    );
    onChanged();
    return true;
  };

  const closeDay = async (team: TeamState, forced: boolean) => {
    refocus.current = team.id;
    const day = team.current_day;
    let refused: unknown = null;
    const board = await action.run(async () => {
      try {
        return await api.closeTeamDay(team.id, day, forced);
      } catch (caught) {
        refused = caught;
        throw caught;
      }
    });
    if (board !== undefined) {
      setNotice(
        board.finished
          ? `${team.name} closed its last day and has finished`
          : `${team.name} closed day ${day}: day ${board.day} begins`,
      );
      onChanged();
      return;
    }
    if (!forced && isUnmetCondition(refused)) {
      action.clearError();
      setForce({ teamId: team.id, day, reason: asApiError(refused).message });
      return;
    }
    // Closed meanwhile by the captain (409): show the team's new day.
    onChanged();
  };

  return (
    <section className="panel teams-panel" aria-labelledby="teams-title">
      <h2 id="teams-title">Teams</h2>
      {teams.length === 0 ? <p>No teams yet.</p> : null}
      <p className="visually-hidden" role="status">
        {notice}
      </p>
      <ul className="plain-list team-list" ref={listRef}>
        {teams.map((team) => {
          const asking = force !== null && force.teamId === team.id ? force : null;
          const inRetro = team.in_retro === true;
          const canClose = running && !paused && !team.finished && team.current_day > 0 && !inRetro;
          return (
            <li key={team.id} className="team-row">
              <div className="team-row-head">
                <strong className="team-name">{team.name}</strong>
                <span className={`chip${team.finished ? " chip-done" : ""}`}>
                  {teamDayText(team, totalDays)}
                </span>
                {inRetro ? <span className="chip chip-paused">In its retrospective</span> : null}
              </div>
              <p className="card-meta">
                Captain: {captainText(team)}
                <br />
                Votes: {votesText(team)}
              </p>
              {status !== "finished" && team.votes.length > 0 ? (
                <div className="team-row-actions">
                  <CommitSelect
                    label={`Captain of ${team.name}`}
                    value={team.captain_by_facilitator ? (team.captain_id ?? "") : ""}
                    busy={action.busy}
                    commitText="Set captain"
                    commitLabel={`Set captain of ${team.name}`}
                    onCommit={(value) => setCaptain(team, value === "" ? null : value)}
                  >
                    <option value="">Chosen by vote</option>
                    {team.votes.map((member) => (
                      <option key={member.participant_id} value={member.participant_id}>
                        {member.display_name}
                      </option>
                    ))}
                  </CommitSelect>
                  {team.captain_by_facilitator ? (
                    <button
                      type="button"
                      className="secondary"
                      disabled={action.busy}
                      aria-label={`Back to vote for ${team.name}`}
                      onClick={() => void setCaptain(team, null)}
                    >
                      Back to vote
                    </button>
                  ) : null}
                </div>
              ) : null}
              {canClose ? (
                <button
                  type="button"
                  className="secondary"
                  data-close-team={team.id}
                  disabled={action.busy || force !== null}
                  aria-label={`Close day ${team.current_day} for ${team.name}`}
                  onClick={() => void closeDay(team, false)}
                >
                  Close day {team.current_day}
                </button>
              ) : null}
              {asking !== null ? (
                <CloseDayCheck
                  teamName={team.name}
                  day={asking.day}
                  reason={asking.reason}
                  busy={action.busy}
                  onConfirm={() => {
                    setForce(null);
                    void closeDay(team, true);
                  }}
                  onCancel={() => {
                    refocus.current = team.id;
                    setForce(null);
                  }}
                />
              ) : null}
            </li>
          );
        })}
      </ul>
      {canAdd ? (
        <form className="inline-form" onSubmit={handleSubmit} noValidate>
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
