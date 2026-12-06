import { velocityShown } from "../scrum";
import type { ScrumState, ScrumTeam, Velocity } from "../types/api";

interface Row {
  team: ScrumTeam;
  velocity: Velocity;
}

/**
 * Velocity per team and sprint (US-30, UC-03 step 5): planned story points, the velocity (story
 * points of the accepted items), the accepted items and the review notes for the retrospective.
 * A sprint appears from its review on; the bars compare velocity with the planned points.
 */
export function VelocityPanel({ state }: { state: ScrumState }) {
  const rows: Row[] = state.teams.flatMap((team) =>
    team.velocities
      .filter((velocity) => velocityShown(state, velocity))
      .map((velocity) => ({ team, velocity })),
  );
  const scale = Math.max(1, ...rows.map((row) => row.velocity.planned_points));

  return (
    <section className="panel" aria-labelledby="velocity-title">
      <h2 id="velocity-title">Velocity</h2>
      {rows.length === 0 ? (
        <p className="muted">The velocity of a sprint appears at its review.</p>
      ) : (
        <>
          <div className="table-wrap">
            <table className="velocity-table">
              <thead>
                <tr>
                  <th scope="col">Team</th>
                  <th scope="col">Sprint</th>
                  <th scope="col">Planned points</th>
                  <th scope="col">Velocity</th>
                  <th scope="col">Accepted items</th>
                  <th scope="col">Review notes</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ team, velocity }) => (
                  <tr key={`${team.team_id}-${velocity.sprint}`}>
                    <th scope="row">{team.team_name}</th>
                    <td>{velocity.sprint}</td>
                    <td>{velocity.planned_points}</td>
                    <td>
                      <strong>{velocity.accepted_points}</strong>
                    </td>
                    <td>{velocity.accepted_items}</td>
                    <td>{velocity.notes.length > 0 ? velocity.notes.join("; ") : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="velocity-chart" aria-hidden="true">
            {rows.map(({ team, velocity }) => (
              <div key={`${team.team_id}-${velocity.sprint}`} className="velocity-bar">
                <span className="velocity-label">
                  {team.team_name}, sprint {velocity.sprint}
                </span>
                <span className="velocity-track">
                  <span
                    className="velocity-planned"
                    style={{ width: `${(velocity.planned_points / scale) * 100}%` }}
                  />
                  <span
                    className="velocity-done"
                    style={{ width: `${(velocity.accepted_points / scale) * 100}%` }}
                  />
                </span>
                <span className="velocity-value">
                  {velocity.accepted_points} / {velocity.planned_points}
                </span>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
