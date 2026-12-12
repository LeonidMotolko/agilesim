import { useCallback } from "react";

import { SAFETY_POLL_MS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { Participant, Team } from "../types/api";
import { CommitSelect } from "./CommitSelect";
import { ErrorBanner } from "./ErrorBanner";

/**
 * Who joined and in which team (US-03). In the lobby the facilitator puts a participant into a
 * team or moves them; the game starts only when nobody is left without a team. While the game
 * runs only a player without a team can be put into one (M1): the server refuses to move a
 * player between teams with 409 "Players change teams only in the lobby". Because that choice
 * is final, a team is chosen with `CommitSelect`: arrow keys only prepare it, Enter or "Assign"
 * saves it.
 */
export function ParticipantsPanel({
  sessionId,
  teams,
  canAssign,
  lobby = true,
  version,
}: {
  sessionId: string;
  teams: Team[];
  canAssign: boolean;
  /** False while the game runs: players who have a team keep it. */
  lobby?: boolean;
  /** The version of the session: the list is fetched again when it changes. */
  version?: string | null;
}) {
  const load = useCallback(
    (signal: AbortSignal) => api.listParticipants(sessionId, signal),
    [sessionId],
  );
  const participants = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const action = useAction();
  const list = participants.data ?? [];
  const withoutTeam = list.filter((participant) => participant.team_id === null).length;

  const assign = async (participant: Participant, teamId: string): Promise<boolean> => {
    const result = await action.run(() =>
      api.assignTeam(sessionId, participant.id, teamId === "" ? null : teamId),
    );
    await participants.reload();
    return result !== undefined;
  };

  return (
    <section className="panel" aria-labelledby="participants-title">
      <h2 id="participants-title">Participants</h2>
      <ErrorBanner error={participants.error} />
      {participants.data !== null && list.length === 0 ? (
        <p>Nobody has joined yet. Share the join code.</p>
      ) : null}
      {withoutTeam > 0 ? (
        <p className="banner banner-warning" role="status">
          {withoutTeam === 1 ? "1 participant has" : `${withoutTeam} participants have`} no team
          yet: {lobby ? "put them in a team before the start." : "put them in a team to play."}
        </p>
      ) : null}
      {!lobby && canAssign && list.length > 0 ? (
        <p className="hint">Players change teams only in the lobby.</p>
      ) : null}
      <ul className="plain-list participants">
        {list.map((participant) => {
          const team = teams.find((item) => item.id === participant.team_id);
          const fixed = !lobby && participant.team_id !== null;
          return (
            <li key={participant.id} className="participant">
              <span>{participant.display_name}</span>
              {fixed ? (
                <span className="participant-team">{team?.name ?? "In a team"}</span>
              ) : (
                <CommitSelect
                  label={`Team of ${participant.display_name}`}
                  value={participant.team_id ?? ""}
                  disabled={!canAssign}
                  busy={action.busy}
                  commitText="Assign"
                  commitLabel={`Assign ${participant.display_name}`}
                  onCommit={(teamId) => assign(participant, teamId)}
                >
                  <option value="">No team</option>
                  {teams.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </CommitSelect>
              )}
            </li>
          );
        })}
      </ul>
      <ErrorBanner error={action.error} />
    </section>
  );
}
