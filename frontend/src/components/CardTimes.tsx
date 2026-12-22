import { useCallback, useState } from "react";

import { SAFETY_POLL_MS } from "../constants";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { CardFlow, Team } from "../types/api";
import { ErrorBanner } from "./ErrorBanner";
import { LoadingState } from "./LoadingState";

function days(value: number | null): string | number {
  return value ?? "–";
}

/** The times of one team's cards that left the backlog. */
function TeamCardTimes({ teamId, version }: { teamId: string; version?: string | null }) {
  const load = useCallback((signal: AbortSignal) => api.flow(teamId, signal), [teamId]);
  const flow = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const pulled = (flow.data ?? []).filter((card: CardFlow) => card.pulled_day !== null);

  if (flow.data === null) {
    return flow.error !== null ? (
      <ErrorBanner error={flow.error} />
    ) : (
      <LoadingState label="Loading the card times…" />
    );
  }
  if (pulled.length === 0) {
    return <p className="muted">No card has left the backlog yet.</p>;
  }
  return (
    <div className="table-wrap" role="region" aria-label="Times of every card" tabIndex={0}>
      <table>
        <thead>
          <tr>
            <th scope="col">Card</th>
            <th scope="col">Pulled (day)</th>
            <th scope="col">Done (day)</th>
            <th scope="col">Lead Time</th>
            <th scope="col">Cycle Time</th>
            <th scope="col">Elapsed (Kanban Guide)</th>
          </tr>
        </thead>
        <tbody>
          {pulled.map((card) => (
            <tr key={card.card_number}>
              <th scope="row">
                ID-{card.card_number} {card.title}
              </th>
              <td>{days(card.pulled_day)}</td>
              <td>{days(card.done_day)}</td>
              <td>{days(card.lead_time_days)}</td>
              <td>{days(card.cycle_time_days)}</td>
              <td>{days(card.elapsed_days)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Lead and Cycle Time of every card (US-19), one team at a time, for the debrief. The elapsed
 * time of the Kanban Guide stands next to the Cycle Time of the session, so both definitions can
 * be compared on the same card: the difference is the time the card waited.
 */
export function CardTimes({ teams, version }: { teams: Team[]; version?: string | null }) {
  const [chosen, setChosen] = useState("");
  const team = teams.find((item) => item.id === chosen) ?? teams[0];
  if (team === undefined) {
    return null;
  }
  return (
    <section className="panel" aria-labelledby="card-times-title">
      <h2 id="card-times-title">Card times</h2>
      <p className="hint">
        In days. Elapsed counts from the pull to Done, waiting included; where the Cycle Time is
        shorter, the card waited.
      </p>
      <div className="field">
        <label htmlFor="card-times-team">Team</label>
        <select
          id="card-times-team"
          value={team.id}
          onChange={(event) => setChosen(event.target.value)}
        >
          {teams.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </div>
      <TeamCardTimes key={team.id} teamId={team.id} version={version} />
    </section>
  );
}
