import { useCallback } from "react";

import { SAFETY_POLL_MS, WORK_STAGES, stageLabel } from "../constants";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { DashboardColumn, DashboardTeam } from "../types/api";
import { ErrorBanner } from "./ErrorBanner";
import { LoadingState } from "./LoadingState";

/** "2/3" with the WIP limit on, "2" without it. */
export function columnText(column: DashboardColumn | undefined): string {
  if (column === undefined) {
    return "–";
  }
  return column.limit === null ? String(column.count) : `${column.count}/${column.limit}`;
}

function ColumnCell({ team, stage }: { team: DashboardTeam; stage: string }) {
  const column = team.columns.find((item) => item.stage === stage);
  const over = column !== undefined && column.limit !== null && column.count > column.limit;
  return <td className={over ? "dashboard-over" : undefined}>{columnText(column)}</td>;
}

/**
 * All teams at a glance (US-21 AC2): the cards per column against the WIP limits, the backlog,
 * blocked cards, Done, the money and the average Lead Time. It follows the live version of the
 * session, so a move on any board shows here within about two seconds.
 */
export function DashboardPanel({
  sessionId,
  version,
}: {
  sessionId: string;
  /** The version of the session: the dashboard is fetched again when it changes. */
  version?: string | null;
}) {
  const load = useCallback((signal: AbortSignal) => api.dashboard(sessionId, signal), [sessionId]);
  const dashboard = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const teams = dashboard.data ?? [];

  return (
    <section className="panel" aria-labelledby="dashboard-title">
      <h2 id="dashboard-title">Dashboard</h2>
      {dashboard.loading && dashboard.data === null ? (
        <LoadingState label="Loading the dashboard…" />
      ) : null}
      <ErrorBanner error={dashboard.error} />
      {dashboard.data !== null && teams.length === 0 ? <p>No teams yet.</p> : null}
      {teams.length > 0 ? (
        <div className="table-wrap">
          <table className="dashboard-table">
            <thead>
              <tr>
                <th scope="col">Team</th>
                <th scope="col">Backlog</th>
                {WORK_STAGES.map((stage) => (
                  <th key={stage} scope="col">
                    {stageLabel(stage)}
                  </th>
                ))}
                <th scope="col">Blocked</th>
                <th scope="col">Done</th>
                <th scope="col">Money</th>
                <th scope="col">Avg Lead Time (days)</th>
              </tr>
            </thead>
            <tbody>
              {teams.map((team) => (
                <tr key={team.team_id}>
                  <th scope="row">{team.team_name}</th>
                  <td>{team.backlog_cards}</td>
                  {WORK_STAGES.map((stage) => (
                    <ColumnCell key={stage} team={team} stage={stage} />
                  ))}
                  <td>{team.blocked_cards}</td>
                  <td>{team.done_cards}</td>
                  <td>${team.money_earned}</td>
                  <td>
                    {team.avg_lead_time_days === null
                      ? "–"
                      : Number(team.avg_lead_time_days.toFixed(1))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
