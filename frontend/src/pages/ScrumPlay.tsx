import { useCallback, useEffect, type ReactNode } from "react";

import { BoardLink, teamBoardUrl } from "../components/BoardLinkPanel";
import { itemStatus } from "../components/BacklogEditor";
import { ErrorBanner } from "../components/ErrorBanner";
import { LiveIndicator } from "../components/LiveIndicator";
import { LoadingState } from "../components/LoadingState";
import { ScrumPhaseBar } from "../components/ScrumPhaseBar";
import { SectionLayout, useSection, type SectionItem } from "../components/SectionLayout";
import { SprintItemStatusBadge } from "../components/SprintReviewPanel";
import { VelocityPanel } from "../components/VelocityPanel";
import { SAFETY_POLL_MS, VERSION_POLL_MS } from "../constants";
import { useAsync } from "../hooks/useAsync";
import { useVersion } from "../hooks/useVersion";
import { phaseLabel } from "../scrum";
import { api } from "../services/api";
import { useAuth } from "../state/AuthContext";
import type { ScrumState } from "../types/api";

/** What the team does in this phase, in one sentence. */
export function phaseHint(state: ScrumState): string {
  if (state.status === "finished") {
    return "The game is over. Compare your velocity with the other teams.";
  }
  switch (state.phase) {
    case "planning":
      return "The Product Owner moves the items your team commits to into your sprint.";
    case "sprinting":
      return "Build your sprint items on the team whiteboard before the time is up.";
    case "review":
      return "The Product Owner looks at your build and accepts or rejects every item.";
    case "retrospective":
      return "Talk about the sprint with your Scrum Master: what to keep, what to change.";
    default:
      return "The game has not started yet. Your facilitator writes the product backlog.";
  }
}

/** The sections of a LegoScrum player's page (the sidebar of 13 December). */
export const SCRUM_PLAYER_SECTIONS = ["sprint", "velocity", "backlog", "survey", "help"] as const;
export type ScrumPlayerSection = (typeof SCRUM_PLAYER_SECTIONS)[number];

const SECTION_LABELS: Record<ScrumPlayerSection, string> = {
  sprint: "Sprint",
  velocity: "Velocity",
  backlog: "Backlog",
  survey: "Survey",
  help: "Help",
};

/**
 * A player's page in a LegoScrum session (US-29-31): the sprint and its phase with the countdown,
 * the team's sprint backlog with the review results, the velocity of all teams, the product
 * backlog (read-only) and the link to the whiteboard where the team builds (Q9): the team's own
 * link, else the shared one.
 */
export function ScrumPlay({
  sessionId,
  teamId,
  playerName,
  rejoinToken,
  survey,
}: {
  sessionId: string;
  teamId: string;
  playerName: string;
  rejoinToken: string | null;
  /** The confidence question (US-25) of the play page, refreshed with the team's version. */
  survey?: (refreshKey: string | null) => ReactNode;
}) {
  const { updateParticipant } = useAuth();
  const loadVersion = useCallback(
    (signal: AbortSignal) => api.teamVersion(teamId, signal),
    [teamId],
  );
  const loadScrum = useCallback(
    (signal: AbortSignal) => api.scrumState(sessionId, signal),
    [sessionId],
  );
  const openLive = useCallback(
    (signal: AbortSignal) => api.sessionLive(sessionId, signal),
    [sessionId],
  );
  // Live updates: the server pushes the team's and the session's changes over one stream and
  // the team's version (it includes the session's) is checked at once, every second while the
  // stream is down; the data is fetched again on a change.
  const live = useVersion(loadVersion, VERSION_POLL_MS, { stream: openLive });
  const scrum = useAsync(loadScrum, { pollMs: SAFETY_POLL_MS, refreshKey: live.version });
  const section = useSection(SCRUM_PLAYER_SECTIONS, "sprint");

  // The facilitator moved the player to another team in the lobby (M1): read her record again.
  const forbidden = live.error?.status === 403;
  useEffect(() => {
    if (!forbidden) {
      return undefined;
    }
    const controller = new AbortController();
    api
      .me(controller.signal)
      .then((me) => {
        if (me.team_id !== teamId) {
          updateParticipant(me);
        }
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [forbidden, teamId, updateParticipant]);

  const state = scrum.data;
  if (state === null) {
    return scrum.error !== null ? (
      <ErrorBanner error={scrum.error} />
    ) : (
      <LoadingState label="Loading your sprint…" />
    );
  }

  const team = state.teams.find((entry) => entry.team_id === teamId);
  const finished = state.status === "finished";
  const planned = (team?.items ?? []).reduce((sum, item) => sum + item.story_points, 0);

  const items: SectionItem<ScrumPlayerSection>[] = SCRUM_PLAYER_SECTIONS.map((id) => ({
    id,
    label: SECTION_LABELS[id],
  }));

  const top = (
    <header className="status-bar play-top">
      <div className="status-bar-title">
        <h1>Your sprint</h1>
        <div className="status-line">
          <p className="muted">
            Playing as {playerName}
            {team !== undefined ? ` in ${team.team_name}` : ""}
          </p>
          <LiveIndicator status={live.live} />
        </div>
      </div>
      <ScrumPhaseBar state={state} />
      <div className="status-bar-alerts" aria-live="polite">
        {state.paused && !finished ? (
          <p className="banner banner-warning" role="status">
            <strong>Game paused.</strong> Your facilitator stopped the timer for a moment.
          </p>
        ) : null}
      </div>
    </header>
  );

  return (
    <SectionLayout items={items} active={section} top={top} variant="tabs">
      {section === "sprint" ? (
        <>
          <section className="panel" aria-labelledby="my-sprint-title">
            <h2 id="my-sprint-title">
              {state.current_sprint === null
                ? "Your sprint backlog"
                : `Sprint ${state.current_sprint} backlog`}
            </h2>
            <p className="hint">{phaseHint(state)}</p>
            {team !== undefined ? (
              <p className="card-meta">
                {team.items.length} of {team.capacity ?? "?"} items, {planned} points
                {state.phase !== null ? ` · ${phaseLabel(state.phase)}` : ""}
              </p>
            ) : null}
            {team === undefined || team.items.length === 0 ? (
              <p className="muted">No items in your sprint yet.</p>
            ) : (
              <ul className="plain-list sprint-items">
                {team.items.map((item) => (
                  <li key={item.id}>
                    <span>
                      {item.title} <span className="points">{item.story_points} pt</span>
                      {item.note !== null ? (
                        <span className="card-meta"> · {item.note}</span>
                      ) : null}
                    </span>
                    <SprintItemStatusBadge status={item.status} />
                  </li>
                ))}
              </ul>
            )}
          </section>
          <BoardLink url={teamBoardUrl(team, state.board_url)} />
        </>
      ) : null}

      {section === "velocity" ? <VelocityPanel state={state} /> : null}

      {section === "backlog" ? (
        <section className="panel" aria-labelledby="product-backlog-title">
          <h2 id="product-backlog-title">Product backlog</h2>
          {state.backlog.length === 0 ? (
            <p className="muted">The Product Owner has not written the backlog yet.</p>
          ) : (
            <div className="table-wrap">
              <table className="backlog-table">
                <thead>
                  <tr>
                    <th scope="col">#</th>
                    <th scope="col">Item</th>
                    <th scope="col">Points</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {state.backlog.map((item, index) => (
                    <tr key={item.id} className={`backlog-${item.status}`}>
                      <td>{index + 1}</td>
                      <th scope="row">{item.title}</th>
                      <td>{item.story_points}</td>
                      <td>{itemStatus(item, state.teams)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      {section === "survey" ? survey?.(live.version) : null}

      {section === "help" ? (
        <section className="panel rules-help" aria-labelledby="scrum-help-title">
          <h2 id="scrum-help-title">How to play</h2>
          <ul className="rules-list">
            <li>
              Planning: the Product Owner moves the items your team commits to into your sprint.
            </li>
            <li>
              Sprinting: build your sprint items on the team whiteboard before the time is up.
            </li>
            <li>
              Review: the Product Owner accepts or rejects every item; accepted points are your
              velocity.
            </li>
            <li>
              Retrospective: talk about the sprint with your Scrum Master: what to keep, what to
              change.
            </li>
          </ul>
          {rejoinToken !== null ? (
            <details className="rejoin">
              <summary>My rejoin code</summary>
              <p>
                Keep this code to return after closing the page: <code>{rejoinToken}</code>
              </p>
            </details>
          ) : null}
        </section>
      ) : null}
    </SectionLayout>
  );
}
