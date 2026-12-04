import { useCallback } from "react";

import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { Participant, Team } from "../types/api";
import { ErrorBanner } from "./ErrorBanner";

/**
 * Who joined and in which team (US-03). The facilitator puts a participant into a team or moves
 * them; the game starts only when nobody is left without a team.
 */
export function ParticipantsPanel({
  sessionId,
  teams,
  canAssign,
}: {
  sessionId: string;
  teams: Team[];
  canAssign: boolean;
}) {
  const load = useCallback(
    (signal: AbortSignal) => api.listParticipants(sessionId, signal),
    [sessionId],
  );
  const participants = useAsync(load, { pollMs: 4000 });
  const action = useAction();
  const list = participants.data ?? [];
  const withoutTeam = list.filter((participant) => participant.team_id === null).length;

  const assign = async (participant: Participant, teamId: string) => {
    await action.run(() =>
      api.assignTeam(sessionId, participant.id, teamId === "" ? null : teamId),
    );
    participants.reload();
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
          yet: put them in a team before the start.
        </p>
      ) : null}
      <ul className="plain-list participants">
        {list.map((participant) => (
          <li key={participant.id} className="participant">
            <span>{participant.display_name}</span>
            <select
              aria-label={`Team of ${participant.display_name}`}
              value={participant.team_id ?? ""}
              disabled={!canAssign || action.busy}
              onChange={(event) => void assign(participant, event.target.value)}
            >
              <option value="">No team</option>
              {teams.map((team) => (
                <option key={team.id} value={team.id}>
                  {team.name}
                </option>
              ))}
            </select>
          </li>
        ))}
      </ul>
      <ErrorBanner error={action.error} />
    </section>
  );
}
