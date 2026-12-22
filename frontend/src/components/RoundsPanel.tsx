import { useCallback } from "react";

import { SAFETY_POLL_MS } from "../constants";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { GameRound, RoundTeam } from "../types/api";
import { ErrorBanner } from "./ErrorBanner";
import { LoadingState } from "./LoadingState";

const METRICS: { key: string; header: string; value: (team: RoundTeam) => string | number }[] = [
  { key: "done", header: "Done", value: (team) => team.done_cards },
  { key: "stuck", header: "Stuck", value: (team) => team.stuck_cards },
  { key: "money", header: "Money", value: (team) => `$${team.money_earned}` },
  { key: "points", header: "Points", value: (team) => team.points_spent },
  {
    key: "roi",
    header: "Money per point",
    value: (team) => (team.roi === null ? "–" : `$${team.roi.toFixed(2)}`),
  },
];

function roundTitle(round: GameRound): string {
  const days = `days ${round.first_day}–${round.last_day}`;
  return round.complete
    ? `Round ${round.number} (${days})`
    : `Round ${round.number} (${days}, so far)`;
}

/**
 * The final screen (US-22; the retrospectives have their own section): per team, the cards finished in each round, the
 * cards stuck in Development or Testing at its end, the money and the dice points of the round.
 * Rounds are shown side by side, so the effect of the WIP limits of Round 2 can be discussed.
 */
export function RoundsPanel({
  sessionId,
  version,
}: {
  sessionId: string;
  /** The version of the session: the rounds are fetched again when it changes. */
  version?: string | null;
}) {
  const load = useCallback((signal: AbortSignal) => api.rounds(sessionId, signal), [sessionId]);
  const rounds = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const data = rounds.data ?? [];
  const teams = data[0]?.teams ?? [];

  return (
    <section className="panel" aria-labelledby="rounds-title">
      <h2 id="rounds-title">Rounds</h2>
      <p className="hint">
        Stuck: cards in Development or Testing at the end of the round. A team&apos;s Round 2 starts
        on its day when the WIP limits were first switched on.
      </p>
      {rounds.loading && rounds.data === null ? <LoadingState label="Loading rounds…" /> : null}
      <ErrorBanner error={rounds.error} />
      {data.length > 0 ? (
        <div className="table-wrap">
          <table className="rounds-table">
            <thead>
              <tr>
                <th rowSpan={2} scope="col">
                  Team
                </th>
                {data.map((round) => (
                  <th key={round.number} colSpan={METRICS.length} scope="colgroup">
                    {roundTitle(round)}
                  </th>
                ))}
              </tr>
              <tr>
                {data.map((round) =>
                  METRICS.map((metric) => (
                    <th key={`${round.number}-${metric.key}`} scope="col">
                      {metric.header}
                    </th>
                  )),
                )}
              </tr>
            </thead>
            <tbody>
              {teams.map((team) => (
                <tr key={team.team_id}>
                  <th scope="row">{team.team_name}</th>
                  {data.map((round) => {
                    const row = round.teams.find((item) => item.team_id === team.team_id);
                    return METRICS.map((metric) => (
                      <td key={`${round.number}-${metric.key}`}>
                        {row === undefined ? "–" : metric.value(row)}
                      </td>
                    ));
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
